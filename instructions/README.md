# Instructions

Procedures that agents follow. They are served by the engine (tools `instructions_list` and `instruction_read`), not read from inside a vault.

- `skills/`: one folder per procedure, with `SKILL.md` and supporting files.
- `index.json`: which workspaces see each procedure, and the legacy name each folder was renamed from.
- `legacy/`: `CLAUDE.md` and `COWORK.md` from the legacy repository, kept as source material. They describe the old system (an agent inside the repository, Claude Code hooks) and are not served to agents.

Folder names are in English. The text of the procedures came from the legacy repository unchanged and is still in Portuguese; it also still refers to other procedures by their old Portuguese names and to paths of the legacy layout. Rewriting the procedures for an agent that talks to the engine over MCP is pending work. The exceptions are `task-management`, rewritten for the task list the engine keeps, and `meeting-capture`, written for the MCP model: it replaces the legacy scheduled prompt for meeting capture and names engine tools only.
