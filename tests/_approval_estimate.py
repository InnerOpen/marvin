"""Fixtures and helpers that several test modules share, first written for ``test_approval_estimate``."""

import pytest

pytest.importorskip("marvin_integration_sdk", reason="integrations SDK not installed (optional feature)")

import uuid  # noqa: E402

from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, ProviderAction  # noqa: E402

from tests._workflow_approvals import _install, _published, _waiting  # noqa: F401, E402
from tests._workflow_library import _entry_doc, _fire, ws  # noqa: F401, E402


class _Studio(IntegrationProvider):
    slug = "fakestudio"
    name = "Fake Studio"
    actions = (
        ProviderAction(key="sound_effect", label="Sound", cost_hint="paid"),
        ProviderAction(key="speak", label="Speak", cost_hint="paid"),
        ProviderAction(key="picture", label="Picture", cost_hint="paid", requires_approval=True),
        ProviderAction(key="voices", label="Voices", cost_hint="free"),
        ProviderAction(key="video", label="Video", capability="video.from_image", cost_hint="paid", requires_approval=True),
    )

    def run_action(self, key, args, ctx):
        return {}

    def estimate_cost(self, key, args):
        """A placeholder per-second figure, as the ElevenLabs plugin offers for video (ElevenLabs publishes none)."""
        if key != "video":
            return None
        seconds = float(args.get("duration_seconds") or 8)
        return {"amount": 100 * seconds, "basis": f"for {seconds:g} seconds at {args.get('resolution') or '720p'}"}


@pytest.fixture
def studio(ws, monkeypatch):  # noqa: F811
    from marvin.db.models.groups.integrations import IntegrationModel

    monkeypatch.setitem(INTEGRATION_REGISTRY, "fakestudio", _Studio())
    row = IntegrationModel(session=ws.session, group_id=ws.gid, provider="fakestudio", name="Studio", slug="studio", enabled=True, config={})
    ws.session.add(row)
    ws.session.commit()
    yield row
    from marvin.db.models.groups.ai_executions import AIExecutionModel

    ws.session.query(AIExecutionModel).filter(AIExecutionModel.group_id == ws.gid).delete(synchronize_session=False)
    ws.session.commit()


def _asked(ws, key, args, *, title="Onions", extra=None):  # noqa: F811
    steps = [
        {"kind": "approval", "id": "spend", "message": "Make it?", "fields": [{"name": "prompt", "value": "a knife on a board"}]},
        {"kind": "integration", "id": "make", "integration": "studio", "action": key, "args": args},
        *(extra or []),
    ]
    _install(ws, {"trigger": {"type": "event", "event": "entry_published"}, "actions": steps})
    article = _published(ws, f"{title} {uuid.uuid4().hex[:4]}")
    _fire(ws, "entry_published", _entry_doc(article), entity=article.id, entity_type="entry")
    return _waiting(ws)
