"""
Vision tool: look at an image asset and say what it shows — read-only.

`describe-image` (an AI operation) writes its description back to the asset, which is a write and so
is off-limits to read-only agents. Chat needs the *looking* without the writing: a user attaches a
photo and asks "what is this?". This tool answers from the pixels and persists nothing except the
execution row (so the vision tokens still show up in AI executions with their cost).
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime

from marvin.services.ai.operations.base import ROLE_VIEWER

from .base import ToolContext, register_tool

_SYSTEM = "You are a vision assistant. Describe images accurately from what you can actually see; do not guess at what is not visible."


@register_tool(
    name="view_image",
    uses_ai=True,
    description=(
        "Look at an image asset and describe what it shows — objects, text, colours, setting — without "
        "changing anything. Use when the user attaches or points at an image and asks what it is or what's "
        "in it. Pass an optional `question` to focus the look (e.g. 'what fabric is this?')."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "asset": {"type": "string", "description": "asset id or slug"},
            "question": {"type": "string", "description": "optional focus for the description"},
        },
        "required": ["asset"],
    },
    min_role=ROLE_VIEWER,
    read_only=True,
)
def view_image(ctx: ToolContext, args: dict) -> str:
    from marvin.db.models.groups.ai_executions import AIExecutionModel
    from marvin.db.models.groups.ai_providers import AIModelModel
    from marvin.services.ai.base import CompletionOptions, ImagePart, Message
    from marvin.services.ai.budget import max_output_tokens
    from marvin.services.ai.context import ContextBuilder
    from marvin.services.ai.entity_resolve import resolve_entity_id
    from marvin.services.ai.executions import announce_crossing, logging_policy, record_failure, record_usage
    from marvin.services.ai.factory import default_model

    ref = str(args.get("asset") or "").strip()
    if not ref:
        return json.dumps({"error": "asset is required (id or slug)"})
    try:
        asset_id = resolve_entity_id(ctx.session, ctx.group_id, "asset", ref)
    except Exception as e:  # noqa: BLE001 — surface to the model
        return json.dumps({"error": f"could not resolve asset '{ref}': {e}"})
    if not asset_id:
        return json.dumps({"error": f"no asset '{ref}' in this workspace (try list_assets)"})

    built = ContextBuilder(ctx.session, ctx.group_id).with_asset(asset_id).with_asset_images(limit=1).build()
    asset = (getattr(built, "assets", None) or [None])[0]
    if not asset:
        return json.dumps({"error": f"no asset '{ref}' in this workspace (try list_assets)"})
    if not asset.get("image_data"):
        return json.dumps(
            {
                "error": "that asset is not an image, or its file is unavailable",
                "asset": {"id": str(asset_id), "name": asset.get("name"), "mimeType": asset.get("mime_type")},
            }
        )

    provider = ctx.provider
    if provider is None:
        return json.dumps({"error": "no AI provider configured for this workspace"})
    model = default_model(ctx.session, ctx.group_id)
    if not model:
        return json.dumps({"error": "no model configured — set a default model on the provider"})
    row = ctx.session.query(AIModelModel).filter_by(group_id=ctx.group_id, model_id=model).first()
    if row is not None and not getattr(row, "supports_vision", True):
        return json.dumps({"error": f"the workspace model '{model}' cannot see images; configure a vision-capable model"})

    question = str(args.get("question") or "").strip()
    instruction = f"Describe the image '{asset.get('name') or 'this image'}' in detail: the main objects, any text, colours, and setting." + (
        f" Focus on: {question}" if question else ""
    )
    messages = [
        Message(role="system", content=_SYSTEM),
        Message(role="user", content=[instruction, ImagePart(data=asset["image_data"], mime_type=asset.get("mime_type") or "image/png")]),
    ]

    log_inputs, log_outputs = logging_policy(ctx.session, ctx.group_id)
    execution = AIExecutionModel(
        session=ctx.session,
        group_id=ctx.group_id,
        operation_slug="tool:view_image",
        provider_type=provider.provider_type,
        model_id=model,
        status="running",
        triggered_by=getattr(ctx.user, "id", None),
        trigger_type="agent",
        entity_type="asset",
        entity_id=asset_id,
        input_json={"asset": str(asset_id), "question": question or None} if log_inputs else None,
    )
    execution.started_at = datetime.now(UTC)
    ctx.session.add(execution)
    ctx.session.commit()
    start = time.monotonic()
    try:
        res = provider.complete(messages, model, CompletionOptions(max_tokens=max_output_tokens(ctx.session, ctx.group_id)))
    except Exception as e:  # noqa: BLE001 — a vision failure is data for the model, never an exception in the loop
        record_failure(ctx.session, execution, str(e), start)
        return json.dumps({"error": f"vision call failed: {e}"})

    execution.status = "completed"
    execution.completed_at = datetime.now(UTC)
    execution.duration_ms = int((time.monotonic() - start) * 1000)
    record_usage(execution, provider.provider_type, model, res)
    execution.output_json = {"description": res.content} if log_outputs else None
    ctx.session.commit()
    announce_crossing(ctx.session, ctx.group_id, execution.estimated_cost_usd, user_id=getattr(ctx.user, "id", None))
    return json.dumps(
        {
            "asset": {"id": str(asset_id), "name": asset.get("name"), "slug": asset.get("slug"), "mimeType": asset.get("mime_type")},
            "description": res.content,
            "model": model,
            "executionId": str(execution.id),
        }
    )
