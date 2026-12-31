"""`image.edit` as a capability step: a connection whose edit action asks for approval (OpenAI Images) runs it once the run is
past an Approval step, as a named action does, and refuses it before one. `size` and `references` reach the provider's edit
action the same way on both paths. The draft check says the same: it wants the Approval step, and doesn't call the capability missing."""

# ruff: noqa: F811 — `ws` is a fixture, not a redefinition
import base64

import pytest
from marvin_integration_sdk import INTEGRATION_REGISTRY, IntegrationProvider, ProviderAction

from marvin.db.models.groups.integrations import IntegrationModel
from marvin.services.automation import approvals
from marvin.services.automation.authoring import draft_issues
from marvin.services.automation.authz import ROLE_EDITOR
from marvin.services.integrations.alert_routing import capabilities_of, capability_action
from tests._workflow_authoring import workspace, ws  # noqa: E402, F401 — fixtures
from tests._workflow_media import _entry, _fire, _last_run, _png, _stored, _workflow, media  # noqa: E402, F401 — fixtures

ON_PUBLISH = {"type": "event", "event": "entry_published"}
APPROVAL = {"kind": "approval", "id": "go", "message": "Edit a picture for ${entry.title}? It spends credits."}
SIZE = "1536x1024"


class _Retoucher(IntegrationProvider):
    """An image connection like OpenAI Images: its edit (and upscale) spend credits, so they ask for approval."""

    slug = "wf_retoucher"
    name = "Retoucher"
    actions = (
        ProviderAction(
            key="edit",
            label="Edit",
            capability="image.edit",
            requires_approval=True,
            input_schema={"properties": {"prompt": {"type": "string"}, "size": {"type": "string"}}},
        ),
        ProviderAction(key="enlarge", label="Enlarge", capability="image.upscale", requires_approval=True),
    )

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def run_action(self, key, args, ctx):
        self.calls.append((key, args))
        return {"image_b64": base64.b64encode(_png((64, 48))).decode()}


@pytest.fixture
def retoucher(media, monkeypatch):
    provider = _Retoucher()
    monkeypatch.setitem(INTEGRATION_REGISTRY, _Retoucher.slug, provider)
    monkeypatch.setattr("marvin.services.secrets.resolver.resolve_secret", lambda ref, gid=None: "tok")
    media.session.add(
        IntegrationModel(session=media.session, group_id=media.gid, provider=_Retoucher.slug, name="Retoucher", slug="retoucher", enabled=True)
    )
    media.session.commit()
    media.retoucher = provider
    return media


def _edit(**extra):
    """The same edit, by named action or (with `capability` in `extra`) by capability: a picture to go by and a size."""
    return {"kind": "integration", "id": "edit", "integration": "retoucher", "args": {"prompt": "Cooler light", "size": SIZE}, **extra}


def _publish(ws, entry):
    _fire(ws, "entry_published", {"entry_id": str(entry.id)}, entity=entry.id, entity_type="entry")


def _approve_the_waiting_run(ws):
    (waiting,) = approvals.pending(ws.session, ws.gid, ROLE_EDITOR)
    approvals.decide(ws.session, ws.gid, waiting.id, "approve", user_id=ws.uid, role=ROLE_EDITOR)
    ws.session.expire_all()


# ── routing: approvable by design, like image.generate ──────────────────────────────────────────────────────────


def test_image_edit_and_upscale_route_only_once_approved_and_an_unlisted_capability_never_does():
    class _Images(IntegrationProvider):
        slug = "imgs"
        name = "Images"
        actions = (
            ProviderAction(key="edit", label="Edit", capability="image.edit", requires_approval=True),
            ProviderAction(key="enlarge", label="Enlarge", capability="image.upscale", requires_approval=True),
            ProviderAction(key="mystery", label="Mystery", capability="image.mystery", requires_approval=True),
        )

    provider = _Images()
    for capability, key in (("image.edit", "edit"), ("image.upscale", "enlarge")):
        assert capability in capabilities_of(provider)
        assert capability_action(provider, capability, {}, approved=False) is None  # no approval: not routed
        assert capability_action(provider, capability, {"size": SIZE}, approved=True) == (key, {"size": SIZE})
    # A capability nobody listed as approvable stays unroutable even once approved: the rule is still there.
    assert "image.mystery" not in capabilities_of(provider)
    assert capability_action(provider, "image.mystery", {}, approved=True) is None


# ── the draft check ─────────────────────────────────────────────────────────────────────────────────────────────


def test_the_draft_check_wants_an_approval_step_before_an_image_edit_capability_step(retoucher):
    step = _edit(capability="image.edit")
    before = draft_issues(retoucher.session, retoucher.gid, {"trigger": ON_PUBLISH, "actions": [step]})
    assert [i["message"] for i in before if i["path"] == "actions[0].capability"] == [
        "“retoucher” needs a person's approval to image.edit: put an Approval step before it (it runs once approved)."
    ]
    assert not any("can't image.edit" in i["message"] for i in before)  # the connection can edit; it just needs a person's yes
    assert draft_issues(retoucher.session, retoucher.gid, {"trigger": ON_PUBLISH, "actions": [APPROVAL, step]}) == []


# ── the run ─────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("by", ["action", "capability"])
def test_an_edit_runs_after_an_approval_step_and_gets_the_size_and_references_either_way(retoucher, by):
    cook = _stored(retoucher, "cook-master", _png((300, 200)))
    captain = _stored(retoucher, "captain-master", _png((200, 300)))
    step = _edit(**({"action": "edit"} if by == "action" else {"capability": "image.edit"}), references=[cook.slug, captain.slug])
    _workflow(retoucher, {"trigger": ON_PUBLISH, "actions": [APPROVAL, step]})

    _publish(retoucher, _entry(retoucher))
    assert retoucher.retoucher.calls == []  # parked at the approval: nothing is spent
    _approve_the_waiting_run(retoucher)

    ((key, args),) = retoucher.retoucher.calls
    assert key == "edit" and args["prompt"] == "Cooler light" and args["size"] == SIZE
    assert [(r["name"], base64.b64decode(r["image_b64"])) for r in args["reference_images"]] == [
        (cook.name, _png((300, 200))),
        (captain.name, _png((200, 300))),
    ]
    assert _last_run(retoucher).status == "success"


def test_a_capability_edit_with_no_approval_step_before_it_is_refused_and_spends_nothing(retoucher):
    _workflow(retoucher, {"trigger": ON_PUBLISH, "actions": [_edit(capability="image.edit")]})  # saved without the draft check

    _publish(retoucher, _entry(retoucher))

    run = _last_run(retoucher)
    assert run.status == "failed" and "needs a person's approval to image.edit" in run.actions[0].error and "Approval step" in run.actions[0].error
    assert retoucher.retoucher.calls == []


def test_the_draft_check_treats_an_image_upscale_capability_step_the_same_way(retoucher):
    step = {"kind": "integration", "id": "big", "integration": "retoucher", "capability": "image.upscale"}
    assert draft_issues(retoucher.session, retoucher.gid, {"trigger": ON_PUBLISH, "actions": [step]})  # wants an Approval step first
    assert draft_issues(retoucher.session, retoucher.gid, {"trigger": ON_PUBLISH, "actions": [APPROVAL, step]}) == []
