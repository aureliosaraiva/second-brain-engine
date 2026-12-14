#!/usr/bin/env python3
"""Runs a legacy CLI with what the agent delivered in place of a session transcript.

The legacy collectors found their input by reading Claude Code session
transcripts on disk: the tool returns and the files the harness downloaded.
Under MCP there is no transcript; the agent hands those same things to the
engine. This runner swaps the transcript readers for the staged delivery and
then calls the CLI unchanged, so parsing, deduplication and checks stay the
tested legacy code.

    python bridge.py <module> <staged.json> [cli arguments...]

staged.json: {"attachments": [{message_id, index, name, mime, bytes, path}],
              "messages": [{id, thread_id, assunto, remetente, data}],
              "returns": {"<tool name>": [{"input": {...}, "text": "..."}]}}
"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"))


def main() -> int:
    module_name, staged_path, *argv = sys.argv[1:]
    staged = json.loads(Path(staged_path).read_text(encoding="utf-8"))

    import anexos_mcp

    def attachments(_transcript=None):
        return [anexos_mcp.Anexo(message_id=a["message_id"], indice=int(a.get("index", 0)), nome=a["name"],
                                 mime=a.get("mime", ""), bytes_declarados=a.get("bytes"), caminho=Path(a["path"]))
                for a in staged.get("attachments", [])]

    def searches(_transcript=None, contem=None):
        return list(staged.get("messages", []))

    anexos_mcp.anexos, anexos_mcp.buscas, anexos_mcp.downloads_drive = attachments, searches, lambda _t=None: []
    module = importlib.import_module(module_name)
    if hasattr(module, "retornos"):
        module.retornos = lambda tool: [(r.get("input") or {}, r["text"]) for r in staged.get("returns", {}).get(tool, [])]
    sys.argv = [f"{module_name}.py", *argv]
    return int(module.main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
