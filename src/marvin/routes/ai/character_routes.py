"""Routes: agent characters."""

from fastapi import File, HTTPException, UploadFile, status

from marvin.db.models.groups.agents import WorkspaceAgentModel
from marvin.schemas.group.agent import AgentLinesRequest, AgentRead
from marvin.schemas.group.ai_settings import (
    AssistantCharacter,
    AssistantCharacterAssign,
    AssistantCharacterLibraryChoice,
    AssistantCharacterUpload,
    BubbleLines,
)
from marvin.services.ai.runs.access import RunAccess

from .operations_router import router


class CharacterRoutes(RunAccess):
    """An agent's bubble character and lines."""

    def _character_admin_row(self, slug: str) -> WorkspaceAgentModel:
        from marvin.services.ai.operations.base import ROLE_ADMIN

        self._require_role(ROLE_ADMIN, "ADMIN role or higher required to edit agents.")
        return self._agent_row_or_404(slug)

    def _save_agent_character(self, row: WorkspaceAgentModel, character: dict | None) -> None:
        from marvin.services.ai.character import save_character

        save_character(self.session, row, "character", character, self._character_store())

    @router.post("/agents/{slug}/character", response_model=AssistantCharacterUpload, summary="Upload an agent's bubble character")
    def upload_agent_character(self, slug: str, files: list[UploadFile] = File(...)) -> AssistantCharacterUpload:
        """The agent's own character, from a .zip or GIF/WebP/PNG files (as the workspace's); replaces its previous one."""
        from marvin.services.ai.character import CharacterError, describe, plan_character, read_upload_files, store_character

        row = self._character_admin_row(slug)
        try:
            plan = plan_character(read_upload_files(files))
        except CharacterError as e:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from None
        character = store_character(self._character_store(), plan)
        self._save_agent_character(row, character)
        return AssistantCharacterUpload(
            **describe(character), ignored=plan.ignored, idle_guessed=plan.idle_guessed, cleared=plan.cleared, built_from=plan.built_from
        )

    @router.put("/agents/{slug}/character/states", response_model=AssistantCharacter, summary="Assign an agent's bubble character state")
    def assign_agent_character_state(self, slug: str, data: AssistantCharacterAssign) -> AssistantCharacter:
        from marvin.services.ai.agents import spec_from_row
        from marvin.services.ai.character import CharacterError, assign_state

        row = self._character_admin_row(slug)
        try:
            character = assign_state(row.character, data.state, data.file)
        except CharacterError as e:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from None
        self._save_agent_character(row, character)
        return AssistantCharacter(**self._agent_character(spec_from_row(row)))

    @router.put("/agents/{slug}/character/library", response_model=AssistantCharacter, summary="Give an agent a library character")
    def use_agent_library_character(self, slug: str, data: AssistantCharacterLibraryChoice) -> AssistantCharacter:
        """The agent plays a library pack and becomes that character: the pack's name, Character, bubble lines,
        tone and icon are copied onto the agent, to edit from there. Its own uploaded character, if any, is deleted."""
        from marvin.services.ai.agents import spec_from_row
        from marvin.services.ai.character import CharacterError
        from marvin.services.ai.character_library import apply_pack_persona, get_pack, library_reference

        row = self._character_admin_row(slug)
        try:
            choice = library_reference(self.session, data.pack)
        except CharacterError as e:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from None
        apply_pack_persona(row, get_pack(self.session, choice["library"]))
        self._save_agent_character(row, choice)
        return AssistantCharacter(**self._agent_character(spec_from_row(row)))

    @router.post("/agents/{slug}/character/reset-persona", response_model=AgentRead, summary="Reset an agent's persona to its library character's")
    def reset_agent_persona(self, slug: str) -> AgentRead:
        """Copy the agent's library pack's persona in again — name, Character, bubble lines, tone and icon —
        replacing the agent's edits. 409 when its character isn't a library pack, or the pack has none."""
        from marvin.services.ai.agents import spec_from_row
        from marvin.services.ai.character import library_ref
        from marvin.services.ai.character_library import apply_pack_persona, get_pack, pack_persona

        row = self._character_admin_row(slug)
        ref = library_ref(row.character)
        pack = get_pack(self.session, ref) if ref else None
        if pack is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="This agent's character isn't from the library: there's nothing to reset to."
            )
        if pack_persona(pack) is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That library character has no persona to reset to.")
        apply_pack_persona(row, pack)
        self.session.commit()
        spec = spec_from_row(row)
        self._record_agent_change([f"agents.{spec.slug}.persona_prompt"], f"Agent reset to its character: {spec.name}")
        return self._agent_read(spec, self._agent_character(spec))

    @router.post("/agents/{slug}/bubble-lines/generate", response_model=BubbleLines, summary="Write an agent's bubble lines")
    def generate_agent_lines(self, slug: str, data: AgentLinesRequest | None = None) -> BubbleLines:
        """Write the agent's bubble lines from its Character with one model call, and return them unsaved — the
        Edit form fills them in to edit and save. `personaPrompt` / `name` stand in for the stored ones."""
        from marvin.services.ai.bubble_lines import NO_CHARACTER, BubbleLinesError, ready_to_write, write_lines

        row = self._character_admin_row(slug)
        sent = data.model_fields_set if data else set()
        persona = (data.persona_prompt if "persona_prompt" in sent else row.persona_prompt) or ""
        name = (data.name if "name" in sent else row.name) or row.name
        if not persona.strip():
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=NO_CHARACTER)
        if reason := ready_to_write(self.session, self.group_id):
            code = status.HTTP_429_TOO_MANY_REQUESTS if reason.startswith("AI budget") else status.HTTP_422_UNPROCESSABLE_ENTITY
            raise HTTPException(status_code=code, detail=reason)
        try:
            lines = write_lines(self.session, self.group_id, name.strip(), persona, self.user.id, source="ai_agents")
        except BubbleLinesError as e:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e)) from None
        return BubbleLines(**lines)

    @router.delete("/agents/{slug}/character", status_code=status.HTTP_204_NO_CONTENT, summary="Remove an agent's bubble character")
    def delete_agent_character(self, slug: str) -> None:
        """The bubble shows the workspace's character for this agent again; its own files are deleted."""
        row = self._character_admin_row(slug)
        if row.character:
            self._save_agent_character(row, None)
