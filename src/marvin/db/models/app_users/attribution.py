"""Fill ``app_account_id`` on a new event-driven run from the ambient scope (core/acting.py).

AI runs are made in about ten places and workflow runs in one; rather than touch each, the person they were done for is read here, when the row
is inserted. A row that already names someone keeps it.
"""

from sqlalchemy import event

from marvin.core.acting import current_app_account
from marvin.db.models.groups.ai_executions import AIExecutionModel
from marvin.db.models.groups.automation_executions import AutomationExecutionModel


def _fill(_mapper, _connection, target) -> None:
    if getattr(target, "app_account_id", None) is None:
        target.app_account_id = current_app_account.get()


for _model in (AIExecutionModel, AutomationExecutionModel):
    event.listen(_model, "before_insert", _fill)


def clear(session, account_id) -> None:
    """Take the attribution off everything done for an account that is going away (privacy over billing). The foreign keys do this too; this
    does not depend on the database enforcing them."""
    from marvin.db.models.platform.event_log import EventLogModel

    for model in (AIExecutionModel, AutomationExecutionModel, EventLogModel):
        session.query(model).filter(model.app_account_id == account_id).update({"app_account_id": None}, synchronize_session=False)
