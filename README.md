# second-brain-engine

The software of the Personal OS: an MCP server that agents talk to, plus the ingestion, parsing, ledger, task, graph and search code it is built on. It holds no knowledge and no data; those live in the vaults `second-brain-personal` and `second-brain-work`.

## Naming

Everything in this repository is named in English: tools, parameters, functions, files, folders, JSON keys, comments and documentation. Two exceptions, both temporary or by design:

- `compat/` is the code extracted from the legacy `second-brain` repository and is still in Portuguese. Modules are translated when they are promoted out of `compat/`, not in bulk.
- Vault content (notes, memory, summaries) and the text of the procedures under `instructions/skills/` are data and stay in Portuguese.

## Layout

- `server/app.py`: the MCP server over HTTP. `server/policy.py`: the rules every tool call goes through. `server/domain.py`: read-only domain tools. `server/ingestion.py`: original documents entering the vault. `server/meetings.py`: meetings from the recording sources. `server/capture.py`: the capture cursor. `server/knowledge.py`: the daily log, notes, inbox and run record. `server/collectors.py` and `server/bridge.py`: Slack releases and finance, over the legacy CLIs. `server/uploads.py`: files sent over HTTP. `server/confirm.py`: confirmation by two identical deliveries. `server/effects.py`: the ledger hand-off and the owner notification. `server/tasks.py`: the task list. `server/extras.py` and `server/telegram_link.py`: graph, reports, triage state and linking the notification chat. `server/versioning.py`: commits made by the engine.
- `server/test_policy.py`, `server/test_ingestion.py`, `server/test_meetings.py`, `server/test_capture.py`, `server/test_knowledge.py`, `server/test_collectors.py`, `server/test_effects.py`, `server/test_tasks.py`, `server/test_extras.py`, `server/test_versioning.py`: offline, on temporary vaults. `server/smoke_test.py`: authentication, tool list, per-workspace instructions, access limits and policy refusals; writes nothing. `server/write_test.py`: the write path, for throwaway clones only.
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
| Daily work | `meetings_by_day` and `meetings_awaiting_confirmation` (work only), `runs_missing` |
| Context and inventory | `note_links`, `ingestion_status`, `ingestion_pending` |
| Writing | `capture_create` (a note for the inbox), `document_ingest` (an original document, unchanged), `meeting_ingest` (a meeting from Gemini or Notion, work only); all committed by the engine |
| Releases (work only) | `release_capture_plan`, `release_channels_register`, `release_messages_ingest` |
| Finance (personal only) | `finance_pending`, `finance_collect` |
| Tasks | `tasks_board`, `tasks_review`, `task_propose`, `task_add`, `task_decide`, `task_update` |
| Ledger (personal only) | `ledger_snapshot_load`, `ledger_queue`, `ledger_outbox`, `ledger_outbox_discard`, `finance_summary` |
| Notification | `notify_preview`, `notify_owner`, `notify_link_begin`, `notify_link_confirm` (the two tools with an external effect are `notify_owner` and `notify_link_confirm`) |
| Graph | `graph_status`, `graph_orphans`, `graph_vocabulary`, `graph_suggest`, `graph_derive`, `graph_link_paths` |
| Reports (personal only) | `report_generate` |
| Triage state | `triage_state`, `triage_filter`, `triage_mark` |
| Knowledge | `daily_log_append`, `note_create`, `note_edit`, `inbox_list`, `inbox_mark_triaged`, `run_record`, `index_refresh` |
| Meeting capture (work only) | `meeting_capture_begin`, `meeting_capture_candidates`, `meeting_capture_finish` |

## Server policy

The rules that used to be Claude Code hooks in the vault are enforced by the server (`server/policy.py`), so they hold for any agent:

- Every tool is published through `policy.tool` with a declared effect: `read`, `write` (the vault) or `external` (anything reaching outside). An `external` tool is refused at registration unless it is listed in `EXTERNAL_RULES` with the rule that makes it acceptable and a daily limit. The list has two entries: `notify_owner`, which reaches only the owner's own chat and has no recipient parameter, and `notify_link_confirm`, which links only the private chat that sent a one-time code to the bot. Sending, publishing, deleting and sharing stay with the agent's own connectors.
- A writing tool only touches the area it owns (`WRITE_AREAS`), never the other workspace's memory, `memory/SOUL.md`, `workspace/` or `.git/`, and never through a link that leaves the vault.
- Notes and text documents are scanned for credentials before being stored; a match is refused and reported by label, never echoed.
- Every call is appended to `<data dir>/audit.ndjson` (outside the vault) with tool, effect, client, outcome, duration and argument sizes, never argument content. A write leaves a `started` line first and is refused when the log cannot be written.
- A refusal is answered as `refused: <reason>`.

## Writing knowledge

`server/knowledge.py`. An agent no longer edits files: it asks the engine, which decides where the text lands and commits.

- `daily_log_append` appends one entry, dated in both timezones, to `memory/<profile>/daily/<date>.md`. Earlier entries are never changed.
- `note_create` writes a curated note under `memory/<profile>/` (the personal workspace also has `memory/conteudo/` and `memory/respostas/`) and refuses a path that exists. `distills` marks original documents as distilled into that note, in the same commit.
- `note_edit` replaces one exact passage that appears once, or appends. It is how the consolidated memory changes: `MEMORY-<profile>.md` and this vault's copy of `memory/MEMORY.md`, `USER.md` and `HABITS.md`. Those three files were duplicated when the legacy vault was split; each copy now belongs to its own workspace and the two diverge. Out of reach: `memory/SOUL.md`, daily logs, `HEARTBEAT.md` and generated indexes.
- `inbox_list` and `inbox_mark_triaged` work the queue `capture_create` fills; triage records the destination and keeps the capture.
- `run_record` appends the line that says a recurring job ran (`state/<profile>/runs.ndjson`, the legacy format `runs_missing` reads).
- `index_refresh` updates the search index, which lives outside the vault.

## Ingesting documents

The agent holding the connector collects the document and hands the content to `document_ingest`; the engine never downloads anything and holds no connector credential. The engine hashes the content, checks it against the `sha256` the agent declares (a cut or retyped copy is refused), returns the first receipt for content it already has, derives the path from kind, source and period, appends to `_raw/manifest.ndjson` and commits both. Limit: 10 MiB per document. Kinds: `card-statement`, `account-statement`, `receipt`, `purchase-ticket` (personal); `meeting-transcript`, `meeting-minutes` (work); `document`, `other` (both).

The engine is the single writer of a vault: each writing operation becomes one commit made by it, authored as "Personal OS Engine", with trailers saying it came from an agent session:

```
Agentic-Session: yes
Agent-Client: <name and version the MCP client declared>
Engine-Tool: capture_create
Engine-Version: <engine commit>
Workspace: personal | work
AI-Assisted: yes
```

With `PERSONAL_OS_PUSH=1` the engine also takes what is on the remote, fast-forward only: when it starts, before every write, and before a read at most every five minutes. If the owner pushed a note from elsewhere, the engine's commit lands on top of it. When the histories have diverged (local commits that never went up and remote commits that are not here) writes are refused until the owner reconciles the vault; reads keep working. A sync that brings commits in refreshes the search index in the background.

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

## Running on a remote machine

The infrastructure is part of the single `infra` stack in `terraform-awsroot` (module `personal-os-host`): one instance, a data disk with the vault clone and `/runtime`, secrets in the Parameter Store, a Cloudflare Tunnel and no inbound port. `make deploy` does the whole process: `tools/deploy.sh` runs the server tests, builds the image for `linux/arm64`, pushes it to ECR tagged with the commit and asks the instance to run it (`personal-os-deploy <tag>` over Session Manager), and `tools/verify.sh` then checks the server from outside: `/healthz`, a 401 without a token, and the smoke test with the token read from the Parameter Store. The previous tag is the rollback. `make verify` runs the check alone. With no argument the check runs for every workspace in `personal_os_endpoints` (personal and work); `tools/verify.sh work` checks only one.

A new machine needs nothing prepared by hand: at start the server syncs the vault and, when there is no search index, builds it in the background, downloading the embeddings model once if the models folder is empty. With `PERSONAL_OS_AUDIT_STDOUT=1` every audit line is also printed to the container log. Authentication is always on there: `PERSONAL_OS_AUTH=off` exists for loopback testing only.

## OAuth for assistants that cannot send a header

A client that can send a fixed header (Claude Code, the plugin, scripts) keeps
using `Authorization: Bearer <PERSONAL_OS_TOKEN>`. The web assistants connect
with the standard MCP authorization flow instead, turned on by setting
`PERSONAL_OS_PUBLIC_URL` to the public origin (`https://os.example.com`, no
path). Without that variable nothing changes and no OAuth endpoint is served.

How it works, in `server/oauth.py`:

- The protocol endpoints (`/.well-known/*`, `/register`, `/authorize`,
  `/token`) come from the MCP SDK. PKCE (S256) is mandatory.
- There are no user accounts. Anyone can register a client, which grants
  nothing. `/authorize` leads to the approval page (`/consent`), where the
  owner types the server's access token; only then is a code issued. The page
  shows the client's name and the address the browser goes back to. Five wrong
  tokens in fifteen minutes lock the page.
- Access tokens last one hour, refresh tokens ninety days and are rotated at
  every use. They are stored as SHA-256 digests in `<data dir>/oauth.json`
  (mode 600); approvals and refusals go to the audit log.
- The owner's view answers only to the server's own token, never to a client's:

```sh
curl -H "Authorization: Bearer $TOKEN" https://os.example.com/oauth/clients
curl -X POST -H "Authorization: Bearer $TOKEN" "https://os.example.com/oauth/revoke?client_id=<id>"
```

To connect: add a custom connector in the assistant with the address
`https://os.example.com/mcp`, no credentials; the browser opens the approval
page. Changing `PERSONAL_OS_TOKEN` does not disconnect approved clients; remove
them with `/oauth/revoke` or delete `oauth.json`.

## How the engine finds the vault

1. `SECOND_BRAIN_ROOT`, when set;
2. the vault containing the current directory (recognised by `workspace/config.env`);
3. the code tree itself, the legacy layout.

## Graph, reports, triage state and the notification chat

`server/extras.py`.

- **Graph.** `graph_status`, `graph_orphans`, `graph_vocabulary` and `graph_suggest` read the graph of notes (the legacy `graph.py`; suggestions use the search index). `graph_derive` generates notes for people, teams, series and themes from the stored meetings, and `graph_link_paths` turns note paths in backticks into links; both only report unless `apply=true`, and when a changed file falls outside the tool's area the vault is put back and the call refused.
- **Reports** (personal). `report_generate` regenerates `_reports/financeiro.html` (reads the ledger snapshot) or `_reports/mercado.html` (grocery tickets) and commits it.
- **Triage state.** For sources an agent reads with its own connectors (mail, calendar, chat, trackers) the engine keeps, in `state/<profile>/ciclo.json`, the cursor and the items already handled: `triage_state`, `triage_filter`, `triage_mark`. Items are forgotten after 90 days. Drafting, labelling and replying to mail stay with the agent's connector; a message worth keeping is stored with `document_ingest`.
- **Notification chat.** `notify_link_begin` answers an eight-digit code valid for ten minutes; the owner sends it to the bot from the Telegram account that should receive the notices; `notify_link_confirm` links the one private chat that sent exactly that code, writes `state/telegram.json`, and tells the previously linked chat that it was replaced.

## Tasks

`server/tasks.py`. The previous system mirrored every GitHub issue of a repository, and the owner stopped reading a list that long. This one lives in the vault, has no GitHub in it, and is built to stay short.

- **Admission.** A task is a `commitment` (someone is waiting; needs `waiting`), a `deadline` (an external date; needs `due`) or a `decision` (only the owner can make it). It must say what done means (`outcome`) and why it matters (`why`). Anything else is refused and belongs in the inbox or a note.
- **Agents propose, the owner decides.** `task_add` is for what the owner asked for in the conversation. What an agent infers goes through `task_propose`, stays out of the list until `task_decide`, and is dropped by itself after seven days.
- **Hard limits.** Focus 3, active 12, waiting 10, proposals 8. A full list refuses and names what has gone longest without change, so adding means deciding about something else.
- **Decay.** An active task with no date and no change in fourteen days is flagged stale; `tasks_review` gathers stale, overdue, proposals and long waits for a review whose goal is a shorter list.

State is an append-only event log, `state/<profile>/tasks.ndjson`, replayed on every call; `memory/tarefas.md` is the board generated from it at each write. Each workspace has its own list. The procedure agents follow is `instructions/skills/task-management`, rewritten for this model.

The legacy task module (`compat/.claude/scripts/tarefas.py`, GitHub issues) is no longer used by the server.

## Effects outside the vault

`server/effects.py`. The engine holds no connector credential, so for the ledger it owns the bookkeeping and the agent performs the write.

- **Ledger** (personal): the agent exports the spreadsheet as xlsx, uploads it and calls `ledger_snapshot_load`; `ledger_queue` queues the writes for a source; `ledger_outbox` answers them, in order, for the agent to execute with its spreadsheet connector; a second snapshot with `after_write=true` checks every touched cell. Snapshot and queue live in `<data dir>/planilha`. `finance_summary` regenerates the aggregate note of a source in the vault. Not proven with the real spreadsheet yet.
- **Notification**: `notify_owner` sends a short notice to the owner's Telegram chat (the chat linked in `state/telegram.json`). It is refused unless `TELEGRAM_BOT` is in the server's environment (`../runtime/<workspace>.env`), is capped at 40 a day and is recorded in the audit log. On a network that inspects TLS, put the gateway's CA certificate at `../runtime/<workspace>/extra-ca.pem`: the server adds it to the system trust store at start (`PERSONAL_OS_EXTRA_CA`); verification is never turned off.

## Uploads

Binary files must not travel as tool arguments: the model would have to emit them byte by byte. A client that can make an HTTP request sends the file to `POST /upload?name=<file name>` (same bearer token, body = the bytes, 25 MiB at most) and gets `{upload_id, name, sha256, bytes}`. `document_ingest` and `finance_collect` take the id. Uploads live in `<data dir>/uploads` until a tool consumes them, or one day. A client with no way to make an HTTP request can only deliver text or base64 through `document_ingest`.

## Collectors bridged from the legacy code

The legacy collectors found their input in Claude Code session transcripts. `server/bridge.py` runs the same CLIs with what the agent delivered in place of the transcript, so parsing, deduplication and checks are still the legacy code (`server/collectors.py`).

- **Slack releases (work):** `release_channels_register` takes the raw return of a channel search; `release_capture_plan` answers which channels to read and from which timestamp; `release_messages_ingest` takes the raw return of reading one channel and stores it after two identical deliveries, then normalizes and regenerates the index.
- **Finance (personal):** `finance_pending` takes the messages a mailbox search returned (`nubank`, `mercadona`) and answers which attachments to download; the agent uploads them; `finance_collect` (`nubank`, `mercadona`, `wise`) ingests and normalizes. Tested here with refusals and unrecognized files only: the first real statement, invoice and ticket are the proof still missing. Publishing to the ledger spreadsheet is an external effect and is not part of it.

Every file a collector changes is checked against the tool's area before the commit.

## Ingesting meetings

`meeting_ingest` takes the raw return of the agent's connector for one meeting: the Google Drive document "Notes by Gemini" (`gemini`) or the Notion AI meeting notes page fetched with its transcript (`notion`). The engine stores it under `_raw/reunioes/`, registers it in the manifest, parses it into `_normalized/reunioes/<source>/` and commits, reusing the legacy parsers.

The content is emitted by the model on its way here and neither source offers a hash, so a meeting is stored only after **two deliveries with identical content**. The first is validated and kept in `<data dir>/meetings/awaiting/`, outside the vault; the agent reads the source again and delivers again. A different second delivery is not stored: it replaces the waiting copy and the answer says where the two diverge. Matching deliveries are strong evidence that nothing was retyped, not proof. A Notion fetch must name the page it claims to be and end in `</page>`; a meeting already stored returns its receipt at once. Limit: 2 MiB.

### The capture cursor

The engine owns the cursor, so an agent can run a whole capture through it and the checkpoint cannot skip a meeting. The procedure agents follow is `instructions/skills/meeting-capture`.

1. `meeting_capture_begin(source)` answers since when to search: the checkpoint minus one hour, or the last seven days when there is none.
2. The agent lists what the source created since then and gives the whole list to `meeting_capture_candidates`, which answers what is missing, oldest first, 40 per capture.
3. Each missing meeting goes through `meeting_ingest`, twice.
4. `meeting_capture_finish` regenerates the meeting index under `memory/trabalho/reunioes/`, sets `last_checked.reunioes_<source>` in `state/trabalho/ciclo.json` (the value `meetings_by_day` reports as coverage) and commits both. It is refused while a listed meeting is not stored, unless the agent names it as unreadable at the source. With a backlog, the checkpoint stops at the oldest meeting left behind.

An open capture lives in `<data dir>/meetings/`; finished ones are logged in `captures.ndjson` there.

## Tests

Fourteen suites under `compat/.claude/scripts` (`test_*.sh`, `test_*.py`, `gsuite/test_gsuite.py`, `browser/test_browser.py`), offline and without credentials, plus the server tests above. The Python environment is created with `uv sync --frozen --no-dev --project compat/.claude/scripts`.
