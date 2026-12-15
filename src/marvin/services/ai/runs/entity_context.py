"""The context a run is given besides its message."""

from fastapi import HTTPException, status

from marvin.schemas.group.ai_execution import AIAgentRequest


def _human_size(size: int | None) -> str:
    """A file size for the model to read: 812 B, 34 KB, 2.1 MB."""
    size = size or 0
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size // 1024} KB"
    return f"{size / (1024 * 1024):.1f} MB"


class EntityContext:
    """What the run is about: the open entity, the attachments and the conversation so far."""

    def _attached_assets(self, ids) -> list:
        """The run's attachments as asset rows, in the order sent. 422 when one isn't a live asset of this workspace."""
        if not ids:
            return []
        from marvin.db.models.platform.assets import Assets

        wanted = list(dict.fromkeys(ids))
        rows = self.session.query(Assets).filter(Assets.group_id == self.group_id, Assets.id.in_(wanted), Assets.trashed_at.is_(None)).all()
        by_id = {str(r.id): r for r in rows}
        missing = [str(i) for i in wanted if str(i) not in by_id]
        if missing:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Attachment {missing[0]} is not a file in this workspace.")
        return [by_id[str(i)] for i in wanted]

    @staticmethod
    def _attachments_block(assets: list, names: set[str]) -> str:
        """The system-prompt section listing the files attached to the question, and which tools open them."""
        lines = [f'- "{a.name}" ({a.mime_type}, {_human_size(a.file_size)}) — asset id {a.id}' for a in assets]
        how = []
        if "view_image" in names:
            how.append("view_image to look at an image")
        if "read_attachment" in names:
            how.append("read_attachment to read a document (text, PDF, Word)")
        if how:
            use = (
                f"Use {' and '.join(how)}. A question that doesn't name something else is about these files "
                '("what do you think?", "like it?"): look at them before you answer. If you already looked at one '
                "earlier in this conversation, answer from what you saw unless the question needs more detail."
            )
        else:
            use = "Your tools can't open these files: if the question needs their contents, say so."
        # An attached file is an Ask file (services/assets/scope.py): uploaded already, but not in the library.
        keep = "Each is already uploaded as an Ask file — kept with this conversation, not in the Assets library — so there is nothing to import."
        if "move_to_assets" in names:
            keep += " To keep one in the library (the user says to save it, or add it to the assets), use move_to_assets"
            keep += "; attach_asset puts one on an entry, which moves it too." if "attach_asset" in names else "."
        return (
            "\n\n## Files the user attached to the question\n" + "\n".join(lines) + f"\n{use} {keep} "
            'When the user says "this file" or "the attachment", they mean these.'
        )

    def _user_turn_meta(self, body: AIAgentRequest) -> dict | None:
        """The user turn's meta: the files attached to it, so the thread can show them."""
        if not body.attachments:
            return None
        return {"attachments": [{"id": str(a.id), "name": a.name, "mimeType": a.mime_type} for a in self._attached_assets(body.attachments)]}

    # Caps for replayed conversation history. The client sends what it has; the server decides
    # what's affordable. Keeps the newest turns — recency is what "do #2" depends on.
    _HISTORY_MAX_CHARS = 6000
    _HISTORY_TURN_CHARS = 2000

    def _bounded_history(self, turns, max_turns: int) -> "list":
        """Newest-first trim of prior turns, returned oldest-first as provider Messages.

        Bounded three ways: per-turn length, total characters, and turn count (the workspace's "history turns"). Anything not a
        user/assistant turn is dropped — history is a replay of the conversation, not a channel
        for injecting system instructions.
        """
        if not turns:
            return []

        # Imported locally, as elsewhere in this module — marvin.services.ai.base is not a
        # module-level import here, so a class-body annotation referencing it would NameError.
        from marvin.services.ai.base import Message

        out: list = []
        budget = self._HISTORY_MAX_CHARS
        for turn in reversed(turns[-max_turns:]):  # newest first while spending budget
            role = (getattr(turn, "role", "") or "").lower()
            if role not in ("user", "assistant"):
                continue
            content = (getattr(turn, "content", "") or "").strip()
            if not content:
                continue
            if len(content) > self._HISTORY_TURN_CHARS:
                content = content[: self._HISTORY_TURN_CHARS - 1].rstrip() + "…"
            if len(content) > budget:
                break  # older turns beyond the budget are dropped wholesale, not half-quoted
            budget -= len(content)
            out.append(Message(role=role, content=content))
        out.reverse()  # back to chronological order for the model
        return out

    # Caps for the agent's pre-assembled context block. Grounding should orient the model, not
    # dominate the context window (or the token budget) — the tools are there for the long tail.
    _CTX_TEXT_CHARS = 400
    _CTX_FIELD_CHARS = 1200
    _CTX_LIST_CAP = 8

    @staticmethod
    def _ctx_truncate(text: str, limit: int) -> str:
        text = " ".join(str(text).split())  # collapse whitespace so the block stays compact
        return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"

    def _agent_context_block(self, entity_type: str | None, entity_id) -> str | None:  # noqa: C901 — sequential entity-type dispatch; complexity is inherent, not accidental
        """Pre-assemble what the user is looking at, for the agent's system prompt.

        Without this the agent learns only the entity's UUID and must spend a tool call to
        discover anything about it — which weaker models often skip, answering from nothing.
        Bounded on purpose; the agent still has get_entry/get_asset/... for full detail.

        Returns None when there's nothing to assemble (unknown/absent entity), in which case
        the caller falls back to the plain one-line hint.
        """
        if not entity_type or not entity_id:
            return None

        from marvin.services.ai.context import ContextBuilder

        builder = ContextBuilder(self.session, self.group_id)
        if entity_type == "entry":
            builder.with_entry(entity_id).with_assets(entity_id).with_resources(entity_id)
        elif entity_type == "asset":
            builder.with_asset(entity_id)
        elif entity_type == "resource":
            builder.with_resource(entity_id)
        else:
            # collection / entry_type have no ContextBuilder loader yet; the agent's own
            # get_collection / get_entry_type tools cover them.
            return None

        try:
            ctx = builder.build()
        except Exception as e:  # never let grounding break the run — degrade to the hint
            self.logger.warning("agent context assembly failed: %s", e)
            return None

        lines: list[str] = []

        if entity_type == "entry":
            if not ctx.entry:
                return None  # not found, or not this workspace's entry
            entry = ctx.entry
            lines.append(f'The user is looking at the entry "{entry.get("title") or "Untitled"}" (id: {entity_id}).')
            for label, key in (("Type", "entry_type"), ("Status", "status")):
                if val := (entry.get(key) or "").strip():
                    lines.append(f"- {label}: {val}")
            for label, key in (("Summary", "summary"), ("Description", "description")):
                if val := (entry.get(key) or "").strip():
                    lines.append(f"- {label}: {self._ctx_truncate(val, self._CTX_TEXT_CHARS)}")
            content = (entry.get("content") or "").strip()
            if content and content not in ("{}", "None"):
                lines.append(f"- Fields: {self._ctx_truncate(content, self._CTX_FIELD_CHARS)}")

        elif entity_type == "asset":
            if not ctx.assets:
                return None
            a = ctx.assets[0]
            lines.append(f'The user is looking at the asset "{a.get("name") or "Untitled"}" (id: {entity_id}).')
            if a.get("mime_type"):
                lines.append(f"- Type: {a['mime_type']}")
            if a.get("width") and a.get("height"):
                lines.append(f"- Dimensions: {a['width']}×{a['height']}")

        elif entity_type == "resource":
            if not ctx.resources:
                return None
            r = ctx.resources[0]
            lines.append(f'The user is looking at the resource "{r.get("name") or "Untitled"}" (id: {entity_id}).')
            if r.get("type"):
                lines.append(f"- Type: {r['type']}")
            if desc := (r.get("description") or "").strip():
                lines.append(f"- Description: {self._ctx_truncate(desc, self._CTX_TEXT_CHARS)}")
            if r.get("url"):
                lines.append(f"- URL: {r['url']}")

        # Attachments only make sense as "what's on this entry"; for a primary asset/resource
        # the lists above already are the entity itself.
        if entity_type == "entry":
            if ctx.assets:
                shown = ctx.assets[: self._CTX_LIST_CAP]
                names = ", ".join(f"{a.get('name')} ({a.get('mime_type') or 'unknown'})" for a in shown)
                more = f" (+{len(ctx.assets) - len(shown)} more)" if len(ctx.assets) > len(shown) else ""
                lines.append(f"- Attached assets ({len(ctx.assets)}): {names}{more}")
            else:
                lines.append("- Attached assets: none")
            if ctx.resources:
                shown = ctx.resources[: self._CTX_LIST_CAP]
                names = ", ".join(f"{r.get('name')} ({r.get('type') or 'untyped'})" for r in shown)
                more = f" (+{len(ctx.resources) - len(shown)} more)" if len(ctx.resources) > len(shown) else ""
                lines.append(f"- Linked resources ({len(ctx.resources)}): {names}{more}")
            else:
                lines.append("- Linked resources: none")

        return "\n".join(lines)

    def _resolve_entity_id(self, entity_type: str | None, entity_id):
        """Accept a UUID or a slug for entity_id so MCP/CLI callers can work in slugs.

        Thin wrapper over the shared helper (also used by the get_entry tool handler)."""
        from marvin.services.ai.entity_resolve import resolve_entity_id

        return resolve_entity_id(self.session, self.group_id, entity_type, entity_id)
