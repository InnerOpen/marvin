"""Routes: AI executions."""

from fastapi import HTTPException, Query, status
from pydantic import UUID4

from marvin.db.models.groups.ai_executions import AIExecutionModel
from marvin.schemas.group.ai_execution import AIExecutionRead
from marvin.services.ai.runs.access import RunAccess

from .operations_router import router


class ExecutionRoutes(RunAccess):
    """The record of past AI runs."""

    # ── Execution history ──────────────────────────────────────────────

    @router.get("/executions", response_model=list[AIExecutionRead], summary="List Executions")
    def list_executions(
        self,
        operation_slug: str | None = None,
        status: str | None = None,
        entity_id: UUID4 | None = None,
        limit: int = Query(50, ge=1, le=1000, description="At most this many, newest first"),
        offset: int = Query(0, ge=0, description="Skip this many first (with `limit`, one page)"),
    ) -> list[AIExecutionRead]:
        """The workspace's runs for OWNERs/ADMINs; other members see only the runs they triggered."""
        from marvin.services.ai.executions import visible_runs

        q = self.session.query(AIExecutionModel).filter_by(group_id=self.group_id)
        q = visible_runs(q, sees_all=self._sees_all_executions(), user_id=self.user.id)
        if operation_slug:
            q = q.filter(AIExecutionModel.operation_slug == operation_slug)
        if status:
            q = q.filter(AIExecutionModel.status == status)
        if entity_id:
            q = q.filter(AIExecutionModel.entity_id == entity_id)
        rows = q.order_by(AIExecutionModel.created_at.desc()).offset(offset).limit(limit).all()
        return self._labelled(rows)

    @router.get("/executions/{execution_id}", response_model=AIExecutionRead, summary="Get Execution")
    def get_execution(self, execution_id: UUID4) -> AIExecutionRead:
        """One run. Below ADMIN, another member's run (or a system run) is the same 404 as a missing id."""
        from marvin.services.ai.executions import may_see_run

        row = self.session.get(AIExecutionModel, execution_id)
        if not row or row.group_id != self.group_id or not may_see_run(row, sees_all=self._sees_all_executions(), user_id=self.user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")
        return self._labelled([row])[0]

    def _sees_all_executions(self) -> bool:
        from marvin.services.ai.executions import sees_every_run

        return sees_every_run(self.user, self._user_role())

    def _labelled(self, rows: list) -> list[AIExecutionRead]:
        from marvin.services.ai.agents import agent_names, operation_label

        names = agent_names(self.session, self.group_id)
        return [AIExecutionRead.model_validate(r).model_copy(update={"operation_label": operation_label(r.operation_slug, names)}) for r in rows]

    @router.delete("/executions/{execution_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete Execution")
    def delete_execution(self, execution_id: UUID4) -> None:
        from marvin.services.ai.operations.base import ROLE_ADMIN

        self._require_role(ROLE_ADMIN, "ADMIN or OWNER role required.")
        row = self.session.get(AIExecutionModel, execution_id)
        if not row or row.group_id != self.group_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found.")
        self.session.delete(row)
        self.session.commit()
