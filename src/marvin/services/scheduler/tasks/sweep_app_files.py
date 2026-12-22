"""Remove people's abandoned private uploads (services/app_users/private_files.py).

Runs hourly (leader only). A file uploaded and never named in a record goes after a day; bytes on disk with no row go once they are older than
an hour (younger ones may belong to an upload still arriving or a row not yet committed). Never raises.
"""

from marvin.core import root_logger
from marvin.db.db_setup import session_context

logger = root_logger.get_logger(__name__)


def sweep_app_files() -> None:
    from marvin.services.app_users import private_files

    try:
        with session_context() as session:
            gone = private_files.sweep(session)
        if gone:
            logger.info(f"private files: {gone} abandoned file(s) removed")
    except Exception as e:  # noqa: BLE001 - the scheduler must keep ticking
        logger.error(f"private file sweep failed: {e}", exc_info=True)
