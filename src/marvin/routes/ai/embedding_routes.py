"""Routes: embeddings."""

from fastapi import HTTPException, status

from marvin.schemas.group.ai_execution import AIReindexRequest
from marvin.services.ai.runs.access import RunAccess

from .operations_router import router


class EmbeddingRoutes(RunAccess):
    """The search index."""

    # ── Embeddings (RAG) ───────────────────────────────────────────────

    @router.post("/embeddings/reindex", summary="Reindex embeddings for semantic search / RAG")
    def reindex_embeddings(self, body: AIReindexRequest) -> dict:
        from marvin.services.ai.addresses import AddressRefusedError
        from marvin.services.ai.embeddings import embedder_for, index_entity
        from marvin.services.ai.factory import AIDisabledError, get_workspace_ai_provider
        from marvin.services.ai.operations.base import ROLE_EDITOR

        # Workspace maintenance — require EDITOR or higher.
        self._require_role(ROLE_EDITOR, "EDITOR role or higher required.")

        try:
            provider = get_workspace_ai_provider(self.session, self.group_id)
        except AIDisabledError:
            provider = None  # Marvin's built-in embedding model needs none
        except AddressRefusedError as e:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"AI provider error: {e}") from e
        embedder, model = embedder_for(provider)
        if not model:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(f"No embedding model: provider '{provider.provider_type}' has none" if provider else "No embedding model: AI is off")
                + " and Marvin's built-in one is off.",
            )

        if body.scope == "workspace":
            # A whole workspace takes minutes — longer than a request may last behind the tunnel — so
            # it runs in the background and reports through ai_embeddings_reindexed (toast + event log).
            from marvin.services.ai import reindex_jobs

            if not reindex_jobs.start(self.group_id, self.user.id if self.user else None, force=bool(body.force)):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A reindex is already running for this workspace.")
            return {"status": "started", "model": model}

        entities = chunks = 0
        for entity_type, entity_id, text in self._reindex_targets(body):
            try:
                chunks += index_entity(self.session, self.group_id, entity_type, entity_id, text, embedder, model)
                entities += 1
            except Exception as e:
                self.logger.warning("reindex failed for %s %s: %s", entity_type, entity_id, e)
        self._emit_reindex_event(model, entities, chunks)
        return {"model": model, "entities_indexed": entities, "chunks_indexed": chunks}

    @router.get("/embeddings/status", summary="Search index status for this workspace")
    def embeddings_status(self) -> dict:
        """What the search index holds (chunks, items, models), the run in progress if any, and the last run."""
        from sqlalchemy import func

        from marvin.db.models.groups.ai_embeddings import AIEmbeddingModel
        from marvin.db.models.platform.event_log import EventLogModel
        from marvin.services.ai import reindex_jobs
        from marvin.services.ai.embeddings_registry import REGISTRY

        base = self.session.query(AIEmbeddingModel).filter(AIEmbeddingModel.group_id == self.group_id)
        chunks = base.count()
        items = base.with_entities(AIEmbeddingModel.entity_type, AIEmbeddingModel.entity_id).distinct().count()
        models = [m for (m,) in base.with_entities(AIEmbeddingModel.model_id).distinct().all()]
        indexable = sum(self.session.query(func.count(d.model.id)).filter(d.model.group_id == self.group_id).scalar() or 0 for d in REGISTRY.values())
        last = (
            self.session.query(EventLogModel)
            .filter(EventLogModel.workspace_id == self.group_id, EventLogModel.event_type == "ai_embeddings_reindexed")
            .order_by(EventLogModel.occurred_at.desc())
            .first()
        )
        return {
            "chunks": chunks,
            "items_indexed": items,
            "indexable": indexable,
            "models": models,
            "running": reindex_jobs.status(self.group_id),
            "last_run": {"at": last.occurred_at.isoformat(), "summary": last.message_body} if last else None,
        }

    def _reindex_targets(self, body: AIReindexRequest) -> list[tuple[str, object, str]]:
        # Derives targets from the indexable-type registry, so a newly registered type is covered
        # by workspace reindex and single-entity reindex with no change here.
        # Single-entity reindex only; a workspace reindex runs in the background (services/ai/reindex_jobs).
        from marvin.services.ai.embeddings import purge_embeddings
        from marvin.services.ai.embeddings_registry import REGISTRY

        targets: list[tuple[str, object, str]] = []
        if body.entity_type and body.entity_id:
            desc = REGISTRY.get(body.entity_type)
            if desc:
                obj = self.session.get(desc.model, body.entity_id)
                if obj and obj.group_id == self.group_id:
                    if desc.content_ok(obj):
                        targets.append((desc.entity_type, obj.id, desc.text(obj)))
                    else:  # what a full reindex would leave out (a draft, trash, an Ask file) comes out of search
                        purge_embeddings(self.session, self.group_id, desc.entity_type, obj.id)
        return targets
