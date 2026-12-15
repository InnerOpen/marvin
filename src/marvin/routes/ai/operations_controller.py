"""Routes under /api/ai: operations, executions, embeddings, compose, agents, threads and chat.

``AIOperationsController`` is put together here. Its handlers are in the ``*_routes`` modules beside this one, one
subject each, and the run engine they share is in ``services/ai/runs``. Every method is still reached as a method of
the controller.
"""

from marvin.routes._base.base_controllers import BaseUserController
from marvin.routes._base.controller import controller
from marvin.services.ai.runs.access import RunAccess
from marvin.services.ai.runs.bookkeeping import RunBookkeeping, _with_run_trace  # noqa: F401 — re-exported
from marvin.services.ai.runs.constants import DELEGATED_MAX_STEPS, DELEGATED_MAX_STEPS_CAP, NEW_THREAD, PERSON_SOURCES  # noqa: F401 — re-exported
from marvin.services.ai.runs.delegation import Delegation
from marvin.services.ai.runs.entity_context import EntityContext, _human_size  # noqa: F401 — re-exported
from marvin.services.ai.runs.events import RunEvents
from marvin.services.ai.runs.loop import PARKED_THREAD_ON_NEW_MESSAGE, AgentLoop  # noqa: F401 — re-exported
from marvin.services.ai.runs.mood import RunMood
from marvin.services.ai.runs.parked import ParkedRuns
from marvin.services.ai.runs.prompting import RunPrompt, _always_warning, _own_character  # noqa: F401 — re-exported
from marvin.services.ai.runs.providers import RunModels
from marvin.services.ai.runs.specs import AgentSpecs
from marvin.services.ai.runs.thread_book import ThreadBook
from marvin.services.ai.runs.tool_binding import ToolBinding
from marvin.services.ai.runs.write_back import WriteBack

from .operations_router import router  # noqa: F401 — re-exported

# The order of these imports is the order the routes are registered in (and listed in the OpenAPI spec): keep it.
# isort: off
from .operation_routes import OperationRoutes
from .execution_routes import ExecutionRoutes
from .embedding_routes import EmbeddingRoutes
from .compose_routes import ComposeRoutes
from .agent_routes import AgentRoutes, _agent_columns, _check_playbook_settings  # noqa: F401 — re-exported
from .character_routes import CharacterRoutes
from .preview_routes import PromptPreviewRoutes
from .run_routes import RunRoutes
from .chat_routes import ChatRoutes

# isort: on
from marvin.services.ai.parked_runs import ABANDONED_ERROR, ABANDONED_MESSAGE, EXECUTION_STATUS_AWAITING  # noqa: F401 — re-exported


@controller(router)
class AIOperationsController(
    OperationRoutes,
    ExecutionRoutes,
    EmbeddingRoutes,
    ComposeRoutes,
    AgentRoutes,
    CharacterRoutes,
    PromptPreviewRoutes,
    RunRoutes,
    ChatRoutes,
    RunModels,
    RunEvents,
    AgentSpecs,
    ToolBinding,
    RunPrompt,
    RunMood,
    EntityContext,
    WriteBack,
    ThreadBook,
    RunBookkeeping,
    AgentLoop,
    Delegation,
    ParkedRuns,
    RunAccess,
    BaseUserController,
):
    """The AI routes under /api/ai. Each route module adds its handlers; the run engine they share is in services/ai/runs."""
