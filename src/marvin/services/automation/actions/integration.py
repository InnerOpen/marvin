"""`integration` action — run one action of a workspace integration (provider) and keep its result.

The step's return value is the provider's result dict, so later steps read it as
`$steps.<id>.output.<key>` — e.g. Square's `create_listing` returns the checkout URL and catalog ids,
and a following `entry` `set_metadata` step stores them on the entry that was published.

Runs with the workspace's stored integration credentials, so it needs the same privilege as calling
a webhook. A provider action that declares `requires_approval` is refused: a workflow runs unattended,
with nobody to approve it.

A step may name a `capability` instead of an `action` — `notify` sends through whichever integration it names,
Slack or Apprise alike (services/integrations/alert_routing.py: capability_action), with the standard `title`
and `body` arguments; the Workflow Library's notification recipes are written that way.

`integration` may be a template (``${event.integration}``) on a capability step, resolved when the step runs: a run that
starts on ``social_comment_received`` answers the comment on the connection it came through. An action step names its slug.

`capability: "social.post"` posts to social networks (services/integrations/social.py): `images` may be library assets
(resolved to their public URLs), `per_network` overrides the arguments for one network, and it runs only after a person
approved the run — an Approval step earlier in the workflow (`approved_in_run`). With no `integration` it posts to every
enabled integration in the workspace that offers it, one after another by slug: output `results` (one entry per
network: integration, network, posted, url, post_id, error), `posted_count`, `failed_count`. One failing doesn't stop
the others; the step fails at the end when any failed, unless `fail_on_error: false`. A dry run asks each plugin what it
would post (`dry_run: true` in its arguments) and sends nothing.

The engagement capabilities (`social.comments`, `social.reply`, `social.like`, `social.hide`, `social.delete_comment`,
`social.repost`, `social.message`; services/integrations/social.py) act on one network's own ids, so they never fan out:
the step names its `integration` (a missing one is refused at save and here). `social.reply`, `social.message`,
`social.repost` and `social.delete_comment` need an Approval step before them, like `social.post`; `social.comments`,
`social.like` and `social.hide` don't. `social.reply` and `social.message` take `dry_run` from the run, as `social.post`
does. The one unattended sender is the engagement engine (services/integrations/social_engagement.py), not a step.

An action that declares ``hands_off`` (marvin_integration_sdk.HandsOff) starts work somewhere else: after the call the step keeps one
result for it (services/automation_results.py) — in flight when the call succeeded, failed when it didn't — and the
``automation_result`` step settles it when the other side reports back. Nothing in the workflow asks for this.

A provider failure is raised as :class:`IntegrationStepError`, carrying the provider's error code and
its resolved error policy, which the engine applies (`services/integrations/errors.py`): review, retry,
notify, or carry on.

`capability: "social.inbox_items"` hands the integration a webhook delivery (`args.payload`, e.g. `${event.payload}`) and keeps
the items it returns in that integration's Social inbox, as a poll's are (deduplicated, the account's own skipped); the output
adds `count` and `kept` (how many were new). For a webhook the integration didn't create — its own webhook's deliveries reach
the inbox without a step. It names its `integration` (one network's delivery) and needs no Approval step: nothing goes out.

An action with an `image.*` capability (OpenAI Images' `generate`) returns pictures: each is kept as an asset and
replaced by a reference (`images: [{asset: {id, slug, url, …}}]`) before the output reaches the run, so a run can wait
for approval after generating and be retried — see media.keep_generated_images. `attach_as` links them to the run's
entry in that role. `references` (a list of asset refs, as `source`) adds more pictures to go by (the cast's masters, a
style sheet): the provider gets them as `reference_images: [{image_b64, image_mime, name}]` for that call only, with or
without a `source`.

An action with a `speech.*` / `audio.*` capability (ElevenLabs' `synthesize`, `dialogue`, `sound_effect`, `music`) returns
audio the same way: kept as an asset, replaced by `asset: {id, slug, url, duration_seconds, …}` — see
media.keep_generated_audio. `speech.transcribe` goes the other way: its `source` is an audio or video asset, handed to
the provider as `audio_b64` / `audio_mime`, and it answers text. `voice.clone` (ElevenLabs' `clone_voice`) is handed its `source`
the same way and answers a `voice_id`; nothing is kept as an asset.

An action with a `video.*` capability (ElevenLabs' `make_video`, video.from_image) returns a video the same way: kept as an
asset, replaced by `asset: {id, slug, url, duration_seconds, …}` — see media.keep_generated_video. Its `source` is the picture
it starts from (handed over as `image_b64` / `image_mime`, as an image.* action's), and the call may download up to what an
asset may hold (media.max_video_bytes), not the 5 MB an API answer may be.
"""

import time

from marvin.services import automation_results
from marvin.services.integrations import usage_log

from ..matcher import interpolate
from .base import AutomationActionError, IntegrationStepError, acting_role, register_action

MAX_REFERENCES = 16  # the most pictures one image call goes by (what OpenAI's edits endpoint takes)


def _declared_action(provider, key: str):
    for declared in getattr(provider, "actions", ()) or ():
        if getattr(declared, "key", None) == key:
            return declared
    return None


def approved_in_run(context: dict, dry_run: bool = False) -> bool:
    """Whether a person has approved this run — what lets an approval-gated action run. The engine resumes a run past an
    Approval step as ``_approved`` (engine.resume_after_approval); a dry run goes on as if approved once it has passed an
    Approval step (``_approval_ahead``, set by the approval step's preview)."""
    return context.get("_approved") is True or bool(dry_run and context.get("_approval_ahead"))


@register_action("integration")
def run_integration_action(session, group_id, action: dict, context: dict, *, user_id=None, authorizer_role=None, dry_run=False) -> dict:
    from ..authz import INTEGRATION_ACTION_MIN_ROLE, require_role

    slug, key, capability = action.get("integration"), action.get("action"), action.get("capability")
    if isinstance(slug, str) and "${" in slug:
        # `integration: "${event.integration}"`: the slug a social_comment_received run carries. Only a capability step may take
        # one (an action key belongs to one provider), and it has to come out as a slug.
        if key:
            raise AutomationActionError("a templated `integration` goes with a `capability` step: an action key belongs to one provider")
        slug = str(interpolate(slug, context) or "").strip()
        if not slug:
            raise AutomationActionError(f"`integration` ({action['integration']}) came out empty: the run carries no connection to act on")
        action = {**action, "integration": slug}
    if not (key or capability) or not (slug or (capability and not key)):
        raise AutomationActionError(
            "integration action needs `integration` (the integration's slug) and `action` (the provider action key) or `capability` "
            "(only a `capability` step may leave `integration` out, to run on every integration that offers it)"
        )
    require_role(
        acting_role(authorizer_role),
        INTEGRATION_ACTION_MIN_ROLE,
        f"integration action '{slug or 'every integration'}.{key or capability}'",
    )

    from marvin.services.integrations import INTEGRATIONS_AVAILABLE

    if not INTEGRATIONS_AVAILABLE:
        raise AutomationActionError("integrations are not available on this install (SDK not installed)")
    from marvin.services.integrations.social import ENGAGEMENT_CAPABILITIES, SOCIAL_INBOX_ITEMS

    if not slug and capability == SOCIAL_INBOX_ITEMS:
        raise AutomationActionError(
            f"'{capability}' keeps one network's delivery in its inbox: name its `integration` (it never runs on every network)"
        )
    if not slug and capability in ENGAGEMENT_CAPABILITIES:
        raise AutomationActionError(
            f"'{capability}' acts on one network's own comment or post: name its `integration` (it never runs on every network)"
        )

    from marvin.db.models.groups.integrations import IntegrationModel

    if not slug:
        return _fan_out(session, group_id, action, context, user_id=user_id, dry_run=dry_run)
    row = session.query(IntegrationModel).filter_by(group_id=group_id, slug=slug).first()
    if row is None:
        raise AutomationActionError(f"integration '{slug}' not found in this workspace")
    if not row.enabled:
        raise AutomationActionError(f"integration '{slug}' is disabled")
    return _run_on(session, group_id, row, action, context, user_id=user_id, dry_run=dry_run)


def _run_on(session, group_id, row, action: dict, context: dict, *, user_id, dry_run) -> dict:
    """The step's action on one integration (a row of this workspace, enabled): its output."""
    from marvin.services.integrations import get_provider
    from marvin.services.integrations.social import DRY_RUN_CAPABILITIES, ENGAGEMENT_CAPABILITIES, SOCIAL_INBOX_ITEMS, SOCIAL_POST

    slug, key, capability = row.slug, action.get("action"), action.get("capability")
    try:
        provider = get_provider(row.provider)
    except KeyError as e:
        raise AutomationActionError(f"provider '{row.provider}' is not installed") from e

    from marvin.services.integrations.arg_secrets import mark_authored

    args = mark_authored(action.get("args"), interpolate(action.get("args") or {}, context))
    if not isinstance(args, dict):
        raise AutomationActionError("integration action `args` must be an object")
    approved = approved_in_run(context, dry_run)
    if not key:  # a capability: this provider's action for it, with the arguments in its terms
        from marvin.services.integrations.alert_routing import capability_action

        found = capability_action(provider, capability, args, approved=approved)
        if found is None:
            if approved is False and capability_action(provider, capability, args, approved=True) is not None:
                raise AutomationActionError(
                    f"'{row.provider}' needs a person's approval to {capability}: put an Approval step before it (it runs once approved)"
                )
            raise AutomationActionError(f"'{slug}' ({row.provider}) can't {capability}: it has no action for that")
        key, args = found
    by_capability = not action.get("action")  # a step that names the action passes that action's own arguments
    social = capability == SOCIAL_POST and by_capability
    engagement = capability in ENGAGEMENT_CAPABILITIES and by_capability
    if social:
        args = _social_args(session, group_id, row, action, args, context, dry_run)
    elif engagement:
        args = _engagement_args(row, capability, args, dry_run)

    declared = _declared_action(provider, key)
    if declared is None:
        raise AutomationActionError(f"provider '{row.provider}' has no action '{key}'")
    # An action that needs a person's approval runs only in a run resumed `approved` at an approval step (a dry run
    # previews it after one) — services/automation/approvals.py.
    from marvin.services.integrations.alert_routing import needs_approval

    if needs_approval(declared) and not approved:
        raise AutomationActionError(f"'{row.provider}.{key}' requires approval: put an Approval step before it (it runs once approved)")
    from .media import returns_images, returns_video, takes_audio

    keeps_images = returns_images(declared)
    src = _source_picture(session, group_id, action, context, keeps_images or returns_video(declared), takes_audio(declared))
    references = _reference_pictures(session, group_id, action, context, keeps_images)
    # An idempotency_key that already made this call within its window: nothing is called, the earlier output is reused.
    from .. import idempotency

    gate = idempotency.open_gate(session, group_id, action, context, destination=f"integration:{slug}.{key}", dry_run=dry_run)
    if gate is not None and gate.duplicate and not dry_run:
        return gate.skipped()
    if dry_run:
        preview = {"dry_run": True, "kind": "integration", "integration": slug, "action": key, "args": args}
        if src is not None:
            preview["source"] = src.slug
        if references:
            preview["references"] = [r.slug for r in references]
        preview.update(_kept_preview(declared, keeps_images, action, context))
        if (social or (engagement and capability in DRY_RUN_CAPABILITIES)) and (gate is None or not gate.duplicate):
            # A social post (or reply, or message): the plugin is asked what it would send (args.dry_run; it sends nothing)
            # so the preview shows its answer — and its refusal, e.g. a text too long for the network.
            answer = _call_provider(
                session,
                group_id,
                row,
                provider,
                key,
                args,
                src,
                keeps_images,
                action,
                context,
                user_id,
                dry_run=True,
                references=references,
                approved=approved,
            )
            preview = {**answer, **preview}
        if gate is None:
            return preview
        return gate.skipped(preview) if gate.duplicate else {**preview, **gate.preview()}
    try:
        out = _call_provider(
            session, group_id, row, provider, key, args, src, keeps_images, action, context, user_id, references=references, approved=approved
        )
    except BaseException:
        if gate is not None:
            gate.release()  # a call that failed is made again by the retry, not skipped as a duplicate
        raise
    if getattr(declared, "capability", None) == SOCIAL_INBOX_ITEMS and isinstance(out, dict):
        out = _keep_in_inbox(session, row, out)
    if gate is not None:
        gate.complete(out)
    return out


def _kept_preview(declared, keeps_images: bool, action: dict, context: dict) -> dict:
    """What a dry run says the step would keep: its pictures, audio or video as assets, and the role it would attach them in."""
    from .media import returns_audio, returns_video

    kept = {"keeps_images_as_assets": keeps_images, "keeps_audio_as_asset": returns_audio(declared), "keeps_video_as_asset": returns_video(declared)}
    preview = {k: True for k, v in kept.items() if v}
    if preview and action.get("attach_as"):
        preview["attach_as"] = interpolate(action["attach_as"], context)
    return preview


def _keep_in_inbox(session, row, out: dict) -> dict:
    """A `social.inbox_items` call's answer: its `items` kept in this integration's Social inbox, deduplicated with what is
    there; `kept` says how many were new. Core never reads the payload — the integration turned it into items."""
    from marvin.services.integrations.social_inbox import keep_items

    items = out.get("items") if isinstance(out.get("items"), list) else []
    return {**out, "count": len(items), "kept": keep_items(session, row, items)}


def _social_args(session, group_id, row, action: dict, args: dict, context: dict, dry_run: bool) -> dict:
    """A social.post call's arguments for this integration: the step's, with its `per_network` entry (matched by the
    provider's name, then the integration's slug) over them, `images` as public URLs, and `dry_run` set by the run alone
    (a `dry_run` typed into the arguments is ignored: it would make a real post a quiet no-op that an idempotency key then remembers)."""
    from marvin.services.integrations.arg_secrets import mark_authored
    from marvin.services.integrations.social import SocialPostError, post_args

    try:
        per_network = mark_authored(action.get("per_network"), interpolate(action.get("per_network"), context))
        merged = post_args(session, group_id, args, per_network, row.provider, row.slug)
    except SocialPostError as e:
        raise AutomationActionError(f"{row.slug}: {e}") from e
    return {**merged, "dry_run": bool(dry_run)}


def _engagement_args(row, capability: str, args: dict, dry_run: bool) -> dict:
    """A social engagement call's arguments: the step's, checked for what the capability needs, `dry_run` set by the run alone."""
    from marvin.services.integrations.social import SocialPostError, engagement_args

    try:
        return engagement_args(capability, args, dry_run)
    except SocialPostError as e:
        raise AutomationActionError(f"{row.slug}: {e}") from e


def _fan_out(session, group_id, action: dict, context: dict, *, user_id, dry_run) -> dict:
    """A capability step with no `integration`: the action on every enabled integration that offers the capability, one
    after another by slug. Each is its own call (its own idempotency claim, its own failure): the output lists them, and
    the step fails at the end if any failed, unless `fail_on_error: false`."""
    from marvin.db.models.groups.integrations import IntegrationModel
    from marvin.services.integrations import get_provider
    from marvin.services.integrations.alert_routing import GATED_CAPABILITIES, capability_action

    capability = action["capability"]
    if capability in GATED_CAPABILITIES and not approved_in_run(context, dry_run):
        # Everything is refused up front, before the first network: a post goes out only once a person approved it.
        raise AutomationActionError(f"'{capability}' needs a person's approval: put an Approval step before it (it runs once approved)")
    rows = []
    for row in session.query(IntegrationModel).filter_by(group_id=group_id, enabled=True).order_by(IntegrationModel.slug).all():
        try:
            provider = get_provider(row.provider)
        except KeyError:
            continue
        if capability_action(provider, capability, {}, approved=True) is not None:
            rows.append((row, provider))
    if not rows:
        raise AutomationActionError(f"no connected integration can {capability}: connect one in Settings → Integrations")
    results = [_fan_out_one(session, group_id, row, provider, action, context, user_id, dry_run) for row, provider in rows]
    failed = [r for r in results if r["error"]]
    out = {
        "results": results,
        "posted_count": sum(1 for r in results if r["posted"]),
        "failed_count": len(failed),
    }
    if dry_run:
        return {"dry_run": True, "kind": "integration", "capability": capability, **out}
    if failed and action.get("fail_on_error", True):
        said = "; ".join(f"{r['integration']}: {r['error']}" for r in failed)
        done = ", ".join(r["integration"] for r in results if r["posted"])
        raise AutomationActionError(
            f"{len(failed)} of {len(results)} failed to {capability} — {said}" + (f" (posted to {done})" if done else " (nothing was posted)"),
            code="partial_failure" if done else None,
        )
    return out


def _fan_out_one(session, group_id, row, provider, action: dict, context: dict, user_id, dry_run) -> dict:
    """One integration's entry in a fan-out's `results`: the call's outcome, or why it failed."""
    entry = {"integration": row.slug, "network": row.provider, "posted": False, "url": None, "post_id": None, "error": None}
    try:
        out = _run_on(session, group_id, row, action, context, user_id=user_id, dry_run=dry_run)
    except Exception as e:  # noqa: BLE001 — one network failing never stops the others; it is this entry's error
        entry["error"] = str(e) or type(e).__name__
        return entry
    entry["network"] = out.get("network") or row.provider
    entry["url"], entry["post_id"] = out.get("url"), out.get("post_id")
    if dry_run:
        entry["would_post"] = out.get("would_post")
        return entry
    entry["posted"] = bool(out.get("posted", True))
    if not entry["posted"]:
        entry["error"] = str(out.get("error") or "the network did not post it")
    if (out.get("idempotency") or {}).get("duplicate"):
        entry["duplicate"] = True
    return entry


def _call_provider(
    session, group_id, row, provider, key, args, src, keeps_images, action, context, user_id, *, approved: bool, dry_run=False, references=()
) -> dict:
    """Make the provider call with the workspace's credentials and keep what it returns (the step's output)."""
    from marvin.services.integrations import build_http
    from marvin.services.integrations.invoke import action_context, connection_secret, run_provider_action

    from .media import keep_generated_audio, keep_generated_images, keep_generated_video, max_video_bytes, returns_audio, returns_video, takes_audio

    slug = row.slug
    makes_video = returns_video(_declared_action(provider, key))
    from marvin.services.integrations.arg_secrets import MissingSecretError, resolve_arg_secrets, resolved_values

    try:
        # {{SLUG}} → the secret, for this call only, and only where the step's author wrote it
        resolved = resolve_arg_secrets(args, group_id, marked_only=True)
    except MissingSecretError as e:
        raise AutomationActionError(str(e)) from e
    # The values {{SLUG}} resolved to — scrubbed from any error the provider raises, like its credential.
    arg_secrets = resolved_values(args, resolved)
    plain_args, args = args, resolved  # what the workflow says (an image's lineage keeps its prompt without secrets)
    if src is not None:  # the picture, for this call only — never in the step's output or the image's lineage
        import base64

        from .media import _read_bytes

        field = "audio" if takes_audio(_declared_action(provider, key)) else "image"
        args = {**args, f"{field}_b64": base64.b64encode(_read_bytes(session, group_id, src)).decode("ascii"), f"{field}_mime": src.mime_type}
    if references:  # more pictures to go by (the cast's masters, a style sheet): for this call only, like the source
        import base64

        from .media import _read_bytes

        args = {
            **args,
            "reference_images": [
                {"image_b64": base64.b64encode(_read_bytes(session, group_id, r)).decode("ascii"), "image_mime": r.mime_type, "name": r.name}
                for r in references
            ],
        }

    from marvin.services.integrations import errors

    secret = connection_secret(row.secret_ref, group_id)
    # A retry resumes from the provider's partial progress with the same idempotency seed (SDK 0.5.0+).
    resume, seed = errors.resume_state(session, group_id, row.id, key, context)
    http = build_http(max_bytes=max_video_bytes() if makes_video else None)  # a clip is bigger than an API answer
    ctx = action_context(row.config, secret, logger=_logger(), http=http, resume=resume, idempotency_seed=seed)
    started = time.monotonic()
    try:
        result = run_provider_action(provider, key, args, ctx, approved=approved)
    except Exception as e:  # noqa: BLE001 — every provider failure becomes a step failure the error policy can handle
        # A provider tags its error with a stable `code` (e.g. "blocked") — what its error policy and
        # on_failure steps branch on; anything untagged is "unknown".
        code = errors.error_code(e)
        detail = errors.redact(str(e), errors.secret_values(secret, *arg_secrets))
        if not dry_run:  # an action that hands work off: the hand-off failed (what Results shows); the redacted message is what is kept
            automation_results.track(session, group_id, row, _declared_action(provider, key), plain_args, context, error=detail)
        raise IntegrationStepError(
            f"{row.provider}.{key} failed: {detail}",
            code=code,
            detail=detail,
            integration_id=row.id,
            integration_slug=slug,
            provider=row.provider,
            provider_name=getattr(provider, "name", None) or row.provider,
            action_key=key,
            policy=errors.policy_for(provider, key, code, row.error_overrides),
            partial=errors.error_partial(e),
            retry_after=errors.error_retry_after(e),
            seed=seed,
        ) from e
    if not dry_run:  # a dry run asked the plugin what it would do: nothing was spent, nothing is proven to work
        errors.action_succeeded(session, group_id, row.id, key, context)
    out = result if isinstance(result, dict) else {}
    if not dry_run:  # what it spent, in AI executions under the provider's name (not in the AI spend total)
        usage_log.record_call(
            session,
            group_id,
            row,
            action.get("capability") or f"{row.provider}.{key}",
            out,
            user_id=user_id,
            elapsed_ms=int((time.monotonic() - started) * 1000),
            args=plain_args,
        )
    if not dry_run:  # an action that hands work off: it is in flight now, until the other side reports back
        automation_results.track(session, group_id, row, _declared_action(provider, key), plain_args, context, out=out)
    if keeps_images:
        made_by = f"{row.provider}.{key}"
        out = keep_generated_images(
            session,
            group_id,
            out,
            generated_by=made_by,
            args=plain_args,
            context=context,
            user_id=user_id,
            attach_as=action.get("attach_as"),
            tags=action.get("tags"),
            source=src,
        )
    elif returns_audio(_declared_action(provider, key)):
        out = keep_generated_audio(
            session,
            group_id,
            out,
            generated_by=f"{row.provider}.{key}",
            args=plain_args,
            context=context,
            user_id=user_id,
            attach_as=action.get("attach_as"),
            tags=action.get("tags"),
        )
    elif makes_video:
        out = keep_generated_video(
            session,
            group_id,
            out,
            generated_by=f"{row.provider}.{key}",
            args=plain_args,
            context=context,
            user_id=user_id,
            attach_as=action.get("attach_as"),
            tags=action.get("tags"),
            source=src,
        )
    return out


def _source_picture(session, group_id, action: dict, context: dict, takes_picture: bool, takes_audio: bool = False):
    """The picture an image.* or video.* action (or the audio or video a speech.transcribe action) works on (`source`, as a
    media step's), or None."""
    if not action.get("source"):
        return None
    if not takes_picture and not takes_audio:
        raise AutomationActionError(
            "source goes with an action that works on a picture (an image.* capability, e.g. image.edit, or a video.* one, e.g. video.from_image)"
        )
    from marvin.services.ai.media import transforms

    from .media import resolve_source

    src = resolve_source(session, group_id, action["source"], context)
    if takes_audio:
        if not str(src.mime_type or "").startswith(("audio/", "video/")):
            raise AutomationActionError(f"“{src.name}” ({src.mime_type or 'unknown type'}) is not audio or video: this action works on a recording")
        return src
    if not transforms.can_transform(src.mime_type):
        raise AutomationActionError(f"“{src.name}” ({src.mime_type or 'unknown type'}) is not an image Marvin can process (jpeg, png or webp)")
    return src


def _reference_list(raw) -> list:
    """`references` as a list of asset refs: a list, or text of refs separated by commas (what a field like `${entry.data.references}` gives). An
    item of the list may itself be a list or comma text (`["${entry.data.references}", "${scene.anchor}"]`: a field's pictures, then one more), so
    they are flattened in order. Blank ones are dropped, so a beat with one character in frame simply lists one master."""
    out: list = []
    for item in raw if isinstance(raw, list) else [raw]:
        if isinstance(item, list):
            out.extend(_reference_list(item))
        elif isinstance(item, str):
            out.extend(part.strip() for part in item.split(",") if part.strip())
        elif item is not None and str(item).strip():
            out.append(item)
    return out


def _reference_pictures(session, group_id, action: dict, context: dict, keeps_images: bool) -> list:
    """The extra pictures an image.* action goes by (`references`: asset refs, each as `source` is), so a still keeps the look
    of the cast's masters. Up to MAX_REFERENCES; none for an action that makes no pictures."""
    raw = interpolate(action.get("references"), context)
    if not raw:
        return []
    if not keeps_images:
        raise AutomationActionError("references goes with an action that makes pictures (an image.* capability, e.g. image.edit)")
    refs = _reference_list(raw)
    if len(refs) > MAX_REFERENCES:
        raise AutomationActionError(f"references takes up to {MAX_REFERENCES} pictures; this lists {len(refs)}")
    from marvin.services.ai.media import transforms

    from .media import resolve_source

    pictures = []
    for ref in refs:
        pic = resolve_source(session, group_id, ref, context)
        if not transforms.can_transform(pic.mime_type):
            raise AutomationActionError(f"“{pic.name}” ({pic.mime_type or 'unknown type'}) is not an image Marvin can process (jpeg, png or webp)")
        pictures.append(pic)
    return pictures


def _logger():
    from marvin.core.root_logger import get_logger

    return get_logger(__name__)
