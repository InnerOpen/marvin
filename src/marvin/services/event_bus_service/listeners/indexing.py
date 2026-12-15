"""Keeps the search index fresh."""

from pydantic import UUID4
from sqlalchemy.orm.session import Session

from marvin.services.event_bus_service.event_types import Event, EventTypes

from .base import BuiltinReaction


class IndexingReactionListener(BuiltinReaction):
    """
    Reaction listener that keeps the RAG index fresh for every registered indexable type.

    Driven entirely by the indexable-type registry (``embeddings_registry``): it reacts to each
    type's index/delete events, (re)embeds on index events (gated per-type via ``should_index``),
    and purges embeddings on delete events. Adding a new indexable type needs NO change here — just
    a ``register_indexable(...)``.

    Deliberately:
      - best-effort: any failure is logged and swallowed, so it can never break a write;
      - a no-op when the workspace has AI disabled or a provider without embeddings;
      - acyclic: it only emits ai_embeddings_reindexed, which re-triggers nothing here.
    """

    def __init__(self, group_id: UUID4) -> None:
        from ..publisher import ConsolePublisher  # We act on the event; we don't publish through it.

        super().__init__(group_id, ConsolePublisher())

    label = "Refreshes AI search"
    subscriber = "ai_index"

    @classmethod
    def reacts_to(cls) -> frozenset[EventTypes]:
        """Every registered indexable type's index and delete events."""
        from marvin.services.ai.embeddings_registry import trigger_events

        return frozenset(trigger_events())

    def publish_to_subscribers(self, event: Event, subscribers: list[str]) -> None:
        from marvin.services.ai.embeddings_registry import delete_descriptor_for, index_descriptor_for

        del_desc = delete_descriptor_for(event.event_type)
        idx_desc = index_descriptor_for(event.event_type)
        desc = idx_desc or del_desc
        if desc is None:
            return
        entity_id = getattr(event.document_data, desc.id_field, None) or event.entity_id
        if not entity_id:
            self.logger.error(f"IndexingReactionListener: {event.event_type} carried no {desc.id_field}")
            return

        from marvin.services.ai.embeddings import embedder_for, index_entity, purge_embeddings

        # Delete → purge the entity's embeddings; no provider needed.
        if del_desc is not None:
            with self.ensure_session() as session:
                n = purge_embeddings(session, self.group_id, del_desc.entity_type, entity_id)
            self.logger.info(f"Purged {n} embedding chunk(s) for deleted {del_desc.entity_type} {entity_id}")
            return

        # Index → (re)embed, gated by the type's should_index.
        # del_desc handled and returned above; `desc = idx_desc or del_desc` was non-None, so idx_desc holds here.
        assert idx_desc is not None
        from marvin.services.ai.factory import AIDisabledError, get_workspace_ai_provider

        with self.ensure_session() as session:
            # Marvin's built-in embedding model needs no AI provider, so indexing goes on with AI off or unavailable.
            try:
                provider = get_workspace_ai_provider(session, self.group_id)
            except AIDisabledError:
                provider = None
            except Exception as e:
                self.logger.warning(f"IndexingReactionListener: provider unavailable: {e}")
                provider = None
            embedder, model = embedder_for(provider)
            if not model:
                return

            obj = session.get(idx_desc.model, entity_id)
            if not obj or obj.group_id != self.group_id:
                self.logger.warning(f"IndexingReactionListener: {idx_desc.entity_type} {entity_id} not found for this workspace")
                return
            # Read now: index_entity commits, which expires `obj`, and the session is closed by the time the
            # reindexed event is emitted — a detached, expired row can't be read there.
            obj_id = obj.id
            has_index = self._has_index(session, idx_desc.entity_type, entity_id, model)
            if not idx_desc.should_index(obj, event.event_type, has_index):
                return
            # Content gate: a too-thin object (e.g. a bare icon/logo asset) doesn't belong in the
            # semantic index. Skip it — and purge any stale embedding if it just lost its content.
            if not idx_desc.content_ok(obj):
                if has_index:
                    from marvin.services.ai.embeddings import purge_embeddings

                    purge_embeddings(session, self.group_id, idx_desc.entity_type, entity_id, model)
                    session.commit()
                return

            from marvin.services.ai.embeddings import chunks_unchanged, entity_chunks

            text = idx_desc.text(obj)
            # Most saves of a published item don't change what's indexed (a workflow writing metadata,
            # a status flag): skip the embedding call — and the event — when the chunks are identical.
            if chunks_unchanged(session, self.group_id, idx_desc.entity_type, obj_id, model, entity_chunks(text)):
                return
            try:
                chunks = index_entity(session, self.group_id, idx_desc.entity_type, obj_id, text, embedder, model)
            except Exception as e:
                self.logger.warning(f"IndexingReactionListener: embed failed for {idx_desc.entity_type} {entity_id}: {e}")
                return

        verb = "on " + event.event_type.name.split("_", 1)[-1]  # e.g. "on published", "on updated"
        self.logger.info(f"Auto-indexed {idx_desc.entity_type} {entity_id} ({chunks} chunk(s)) {verb}")
        self._emit_reindexed(model, chunks, idx_desc.entity_type, verb, entity_id=obj_id)

    def _has_index(self, session: Session, entity_type: str, entity_id: UUID4, model: str) -> bool:
        """True if this entity already has embedding chunks for the given model."""
        from marvin.db.models.groups.ai_embeddings import AIEmbeddingModel

        return (
            session.query(AIEmbeddingModel).filter_by(group_id=self.group_id, entity_type=entity_type, entity_id=entity_id, model_id=model).first()
            is not None
        )

    def _emit_reindexed(self, model: str, chunks: int, entity_type: str = "entry", verb: str = "on publish", entity_id: UUID4 | None = None) -> None:
        """Surface the auto-index as an ai_embeddings_reindexed event (audit log + notifications), about
        the one item it indexed."""
        from marvin.services.event_bus_service.event_bus_service import EventBusService

        from ..event_types import EventAIEmbeddingsData

        try:
            workspace_name = None
            with self.ensure_repos(self.group_id) as repos:
                grp = repos.groups.get_one(self.group_id)
                workspace_name = getattr(grp, "name", None) if grp else None
            EventBusService(bg_tasks=None).dispatch(
                integration_id="ai_operations",
                group_id=self.group_id,
                event_type=EventTypes.ai_embeddings_reindexed,
                document_data=EventAIEmbeddingsData(
                    model_id=model,
                    entities_indexed=1,
                    chunks_indexed=chunks,
                    workspace_id=self.group_id,
                    workspace_name=workspace_name,
                ),
                message=f"Auto-indexed 1 {entity_type} ({chunks} chunks) {verb}",
                entity_id=entity_id,
                entity_type=entity_type if entity_id else None,
            )
        except Exception as e:
            self.logger.error(f"IndexingReactionListener: failed to emit reindexed event: {e}")
