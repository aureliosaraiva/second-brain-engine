"""Read-only domain tools.

Each tool answers a question about the workspace instead of exposing a file or a
command: the agent asks for "the meetings on the 11th", not "run this script".
Underneath they reuse the deterministic CLIs under compat/, which have their own
test suites; arguments are validated here before reaching them.

The legacy CLIs and the vault content are in Portuguese. This module translates
the keys of what it returns; note text, summaries and titles are data and stay
in the language they were written in.

None of these tools writes to the vault or reaches an external service.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import policy
from sb_paths import profile, vault_root

SCRIPTS = Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"
MAX_CHARS = 200_000
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NOTE_NAME = re.compile(r"^[\w .\-/À-ÿ]{1,120}$")

# English section name -> heading used in the generated task board (vault data).
BOARD_SECTIONS = {
    "attention": "Atenção",
    "in_progress": "Em andamento",
    "next": "Próximas",
    "waiting": "Aguardando",
    "inbox": "Inbox",
}

# Keys and enumerated values of the legacy JSON, translated on the way out.
KEYS = {
    "dia": "date", "cobertura": "coverage", "reunioes": "meetings", "cobre_o_dia": "covers_the_day",
    "arquivos": "files", "fontes": "sources", "hora_brt": "time_brt", "hora_madrid": "time_madrid",
    "presenca": "presence", "resumos": "summaries", "titulo": "title",
    "perfil": "profile", "desde": "since", "ate": "until", "faltas": "missing",
    "tarefa": "task", "horario": "scheduled_at", "legivel": "readable",
}
VALUES = {
    "presence": {"presente": "present", "ausente": "absent", "convidado": "invited", "compartilhada": "shared"},
    "profile": {"pessoal": "personal", "trabalho": "work"},
}


def _translate(node, parent: str = ""):
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            new_key = KEYS.get(key, key)
            out[new_key] = _translate(value, new_key)
        return out
    if isinstance(node, list):
        return [_translate(item, parent) for item in node]
    if isinstance(node, str) and parent in VALUES:
        return VALUES[parent].get(node, node)
    return node


def _cli(script: str, *args: str, timeout: int = 90) -> tuple[int, str]:
    """Run an engine CLI against this server's vault. Read-only commands only."""
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        cwd=vault_root(), capture_output=True, text=True, timeout=timeout,
    )
    output = proc.stdout if proc.stdout.strip() else proc.stderr
    return proc.returncode, output[:MAX_CHARS]


def _work_only() -> str | None:
    if profile() != "trabalho":
        return "this tool exists only in the work workspace; this server serves the personal one."
    return None


def _sections(path: Path) -> list[tuple[str, str]]:
    """[(title, body)] for the level-2 sections of a Markdown file."""
    if not path.is_file():
        return []
    parts, title, body = [], None, []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("## "):
            if title is not None:
                parts.append((title, "\n".join(body).strip()))
            title, body = line[3:].strip(), []
        elif title is not None:
            body.append(line)
    if title is not None:
        parts.append((title, "\n".join(body).strip()))
    return parts


def _memory_files() -> list[Path]:
    root, prof = vault_root(), profile()
    return [root / "memory" / "MEMORY.md", root / "memory" / prof / f"MEMORY-{prof}.md"]


def register(server) -> None:
    @policy.tool(
        server, effect="read",
        description=(
            "Meetings of one day (date in the Brasília timezone), with the two "
            "recording sources already merged into one entry each: title, time in "
            "both timezones, whether the owner attended, and the summary from "
            "each source. Also says whether capture for that day is complete. "
            "Work workspace only."
        )
    )
    def meetings_by_day(date: str, max_summary: int = 1200) -> str:
        """
        Args:
            date: the day, as YYYY-MM-DD.
            max_summary: character cap for each source's summary (200 to 6000).
        """
        if (refusal := _work_only()):
            return refusal
        if not DATE.match(date or ""):
            return "invalid date: use YYYY-MM-DD."
        cap = str(max(200, min(int(max_summary), 6000)))
        code, output = _cli("reunioes_dia.py", date, "--json", "--max-resumo", cap)
        if code != 0:
            return f"could not read the meetings of {date}: {output[-400:]}"
        return json.dumps(_translate(json.loads(output)), ensure_ascii=False, indent=1)

    @policy.tool(
        server, effect="read",
        description=(
            "Scheduled runs that should have happened and left no record in this "
            "workspace over the last days, with the time in both timezones. An "
            "empty list means nothing was missed in the period."
        )
    )
    def runs_missing(days: int = 2) -> str:
        """
        Args:
            days: how many days back to look (1 to 14).
        """
        span = str(max(1, min(int(days), 14)))
        code, output = _cli("execucoes.py", "faltas", "--dias", span, "--perfil", profile(), "--json")
        # The CLI exits 1 when something is missing: that is an answer, not an error.
        if code in (0, 1) and output.strip().startswith("{"):
            return json.dumps(_translate(json.loads(output)), ensure_ascii=False, indent=1)
        return f"could not query the runs: {output[-400:]}"

    @policy.tool(
        server, effect="read",
        description=(
            "Lists the sections of this workspace's consolidated memory (the "
            "shared one and the workspace one), with the size of each. Use it "
            "before memory_section."
        )
    )
    def memory_sections() -> str:
        root = vault_root()
        found = []
        for path in _memory_files():
            for title, body in _sections(path):
                found.append({"file": path.relative_to(root).as_posix(), "section": title, "lines": body.count("\n") + 1})
        return json.dumps(found, ensure_ascii=False, indent=1)

    @policy.tool(
        server, effect="read",
        description=(
            "Returns the text of one section of the consolidated memory, by its "
            "title or part of it. This is the curated memory: lessons, "
            "preferences, decisions, projects, facts."
        )
    )
    def memory_section(title: str) -> str:
        wanted = (title or "").strip().lower()
        if not wanted:
            return "give the title (or part of it) of the section; see memory_sections."
        for path in _memory_files():
            for name, body in _sections(path):
                if wanted in name.lower():
                    return f"## {name}\n\n{body}"[:MAX_CHARS]
        return f"no section matching '{title}'. See memory_sections."

    @policy.tool(
        server, effect="read",
        description=(
            "Decisions recorded in this workspace's memory, one per item. 'term' "
            "keeps only those mentioning a word (project, person, system). These "
            "are consolidated decisions, with date and context when the original "
            "record has them; what was only said in a meeting and never promoted "
            "to memory does not show up here."
        )
    )
    def decisions_list(term: str = "", limit: int = 40) -> str:
        """
        Args:
            term: word the decision must mention; empty returns all.
            limit: maximum number of items (1 to 200).
        """
        items: list[str] = []
        for path in _memory_files():
            for name, body in _sections(path):
                if "decis" not in name.lower():
                    continue
                current: list[str] = []
                for line in body.splitlines():
                    if line.startswith("- "):
                        if current:
                            items.append("\n".join(current))
                        current = [line]
                    elif current and (line.startswith(" ") or not line.strip()):
                        current.append(line)
                    elif current:
                        items.append("\n".join(current))
                        current = []
                if current:
                    items.append("\n".join(current))
        if not items:
            return "this workspace's memory has no decisions section."
        wanted = (term or "").strip().lower()
        matches = [item.strip() for item in items if wanted in item.lower()]
        cap = max(1, min(int(limit), 200))
        header = f"{len(matches)} decision(s)" + (f" mentioning '{term}'" if wanted else "") + (f"; showing {cap}" if len(matches) > cap else "")
        return (header + "\n\n" + "\n\n".join(matches[:cap]))[:MAX_CHARS]

    @policy.tool(
        server, effect="read",
        description=(
            "The task board, by section: attention (overdue, due within 48h and "
            "top priority), in_progress, next, waiting, inbox. NOTE: this is a "
            "mirror generated from the task system; the first line of the answer "
            "says when it was generated, and it may be stale."
        )
    )
    def tasks_board(section: str = "attention") -> str:
        key = (section or "").strip().lower()
        if key not in BOARD_SECTIONS:
            return "invalid section. Use: " + ", ".join(BOARD_SECTIONS)
        path = vault_root() / "memory" / "tarefas.md"
        if not path.is_file():
            return "this workspace has no task board mirror."
        text = path.read_text(encoding="utf-8", errors="replace")
        generated = re.search(r"^atualizado:\s*(\S+)", text, re.M)
        summary = re.search(r"^_\d+ aberta\(s\).*$", text, re.M)
        for name, body in _sections(path):
            if BOARD_SECTIONS[key].lower() in name.lower():
                top = f"mirror generated on {generated.group(1) if generated else 'unknown date'}"
                if summary:
                    top += " · " + summary.group(0).strip("_")
                return f"{top}\n\n## {name}\n\n{body}"[:MAX_CHARS]
        return f"the mirror has no '{key}' section."

    @policy.tool(
        server, effect="read",
        description=(
            "For a note in the workspace, which notes link to it and which notes "
            "it links to. Useful to find context around a person, project or "
            "topic starting from the note name."
        )
    )
    def note_links(note: str) -> str:
        """
        Args:
            note: note name, without extension (for example a person or a project).
        """
        if not NOTE_NAME.match(note or "") or ".." in note:
            return "invalid note name."
        code, output = _cli("graph.py", "backlinks", note)
        return output if output.strip() else f"nothing found for '{note}' (exit {code})."

    @policy.tool(
        server, effect="read",
        description=(
            "Inventory of the original documents stored in this workspace: how "
            "many there are by type and source, and how many have not been "
            "distilled into a note yet. Does not return any document content."
        )
    )
    def ingestion_status() -> str:
        code, output = _cli("ingest.py", "status")
        return output if code == 0 else f"could not read the inventory: {output[-400:]}"
