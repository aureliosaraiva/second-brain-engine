# second-brain-engine

The software of the Personal OS: an MCP server that agents talk to, plus the ingestion, parsing, ledger, task, graph and search code it is built on. It holds no knowledge and no data; those live in the vaults `second-brain-personal` and `second-brain-work`.

## Naming

Everything in this repository is named in English: tools, parameters, functions, files, folders, JSON keys, comments and documentation. Two exceptions, both temporary or by design:

- `compat/` is the code extracted from the legacy `second-brain` repository and is still in Portuguese. Modules are translated when they are promoted out of `compat/`, not in bulk.
- Vault content (notes, memory, summaries) and the text of the procedures under `instructions/skills/` are data and stay in Portuguese.

## Layout

- `server/app.py`: the MCP server over HTTP. `server/domain.py`: read-only domain tools. `server/versioning.py`: commits made by the engine.
- `server/test_versioning.py`: commits, trailers and push rules, offline. `server/smoke_test.py`: authentication, tool list, per-workspace instructions and access limits. `server/write_test.py`: the write path, for throwaway clones only.
- `instructions/`: procedures served to agents and the index of which workspace sees each.
- `compat/`: legacy code, same relative layout as before. See `compat/PROVENANCE.md`.
- `Dockerfile`, `docker-compose.yml`: image and local run, one container per workspace.

## How agents use the engine

Agents are MCP clients and they trigger the work; the engine has no scheduler. No agent runs inside a vault, and vaults contain no code or assistant configuration. Each server instance serves one workspace: it gets the vault mounted at `/vault`, reads the profile from `workspace/config.env` and requires `Authorization: Bearer <token>`. Access rules live in the server, so they hold for any agent.

| Group | Tools |
|---|---|
| Workspace and instructions | `workspace_info`, `instructions_list`, `instruction_read` |
| Search and reading | `index_status`, `knowledge_search`, `note_read`, `memory_context` |
| Consolidated memory | `memory_sections`, `memory_section`, `decisions_list` |
| Daily work | `meetings_by_day` (work only), `tasks_board`, `runs_missing` |
| Context and inventory | `note_links`, `ingestion_status` |
| Writing | `capture_create` (inbox, committed by the engine) |

The engine is the single writer of a vault: each writing operation becomes one commit made by it, authored as "Personal OS Engine", with trailers saying it came from an agent session:

```
Agentic-Session: yes
Agent-Client: <name and version the MCP client declared>
Engine-Tool: capture_create
Engine-Version: <engine commit>
Workspace: personal | work
AI-Assisted: yes
```

With `PERSONAL_OS_PUSH=1` the engine pushes after each commit. For SSH remotes it needs a deploy key with write access to that vault only, at `../runtime/<workspace>/deploy_key` (mounted as `/runtime/deploy_key`). Without the key the commit stays local and the tool answers `push skipped`. The engine never forces and never rebases: if the remote moved, the push fails and the commit stays local.

## Running locally

```sh
git rev-parse --short HEAD > VERSION
docker build -t personal-os-engine .
# ../runtime/<workspace>.env with PERSONAL_OS_TOKEN=<secret, 24+ characters>
# ../runtime/<workspace>/models with the embeddings model cache
docker run --rm -v "$PWD/../second-brain-personal:/vault:ro" -v "$PWD/../runtime/personal:/runtime" personal-os-engine \
  /engine/compat/.claude/scripts/.venv/bin/python /engine/compat/.claude/scripts/memory_index.py
docker-compose up -d
compat/.claude/scripts/.venv/bin/python server/smoke_test.py http://127.0.0.1:8811 --no-auth
```

Personal on `127.0.0.1:8811`, work on `127.0.0.1:8812`, path `/mcp`. `docker-compose.yml` currently sets `PERSONAL_OS_AUTH=off` for local testing; remove it to require the token.

## How the engine finds the vault

1. `SECOND_BRAIN_ROOT`, when set;
2. the vault containing the current directory (recognised by `workspace/config.env`);
3. the code tree itself, the legacy layout.

## Tests

Fourteen suites under `compat/.claude/scripts` (`test_*.sh`, `test_*.py`, `gsuite/test_gsuite.py`, `browser/test_browser.py`), offline and without credentials, plus the two server tests above.
