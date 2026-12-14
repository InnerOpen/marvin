"""Flavor B — user-configurable orchestration (event → conditions → actions).

An automation is a DB row (`WorkspaceAutomationModel`) an admin authored, run by a generic event
listener (`AutomationReactionListener`) rather than a hardcoded reaction class. This package holds
the pure engine pieces:

- `matcher`  — condition evaluation + `$event.*`/`$previous.*` interpolation (no I/O).
- `runner`   — execute one ``operation`` action (an AI operation such as `generate-summary`) against a workspace.
- `engine`   — glue: for a matched event, run an automation's action pipeline in order.
"""
