#!/usr/bin/env bash
# Packs the ChatGPT (Codex) plugin: the same skill as the Claude plugin plus the
# MCP connection, authenticated with the server's OAuth.
#
#   tools/pack-chatgpt.sh https://os.example.com
#   tools/pack-chatgpt.sh personal=https://os.example.com work=https://os-work.example.com
#
# A ChatGPT plugin connects to one MCP server, so each workspace becomes its own
# plugin (personal-os-<workspace>) in the same marketplace. The address is baked
# into the package, so the result goes to dist/ and is not committed.
# Output: dist/chatgpt/ is a marketplace; each plugin is a folder and a zip in it.
set -euo pipefail
cd "$(dirname "$0")/.."

[ $# -gt 0 ] || { echo "usage: tools/pack-chatgpt.sh https://<public host> | <workspace>=https://<public host> ..."; exit 2; }
OUT=dist/chatgpt
mkdir -p "$OUT"
python3 - "$OUT" "$@" <<'PY'
import json, re, shutil, sys
from pathlib import Path

out, targets = Path(sys.argv[1]), sys.argv[2:]
version = json.load(open("plugin/.claude-plugin/plugin.json"))["version"]
plugins = []
for target in targets:
    workspace, _, origin = target.rpartition("=")
    origin = origin.rstrip("/").removesuffix("/mcp")
    if not origin.startswith("https://") or (workspace and not re.fullmatch(r"[a-z0-9-]+", workspace)) or (not workspace and len(targets) > 1):
        sys.exit("usage: tools/pack-chatgpt.sh https://<public host> | <workspace>=https://<public host> ...")
    name = "personal-os-" + workspace if workspace else "personal-os"
    folder = out / name
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree("plugin/skills", folder / "skills")
    (folder / "plugin.json").write_text(json.dumps({
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "name": name,
        "version": version,
        "description": "Connects the assistant to a Personal OS workspace"
                       + (f" ({workspace})" if workspace else "")
                       + ": knowledge, memory, tasks and records served by the engine over MCP.",
        "author": {"name": "Personal OS"},
    }, indent=2) + "\n")
    (folder / "mcp.json").write_text(json.dumps({
        "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
        "mcpServers": {name: {
            "type": "streamable-http",
            "url": origin + "/mcp",
            "extensions": {"com.openai": {"auth": {
                "type": "oauth",
                "authorizationUrl": origin + "/authorize",
                "tokenUrl": origin + "/token",
                "client": {"mode": "dcr", "registrationUrl": origin + "/register"},
            }}},
        }},
    }, indent=2) + "\n")
    shutil.make_archive(str(out / f"{name}-chatgpt"), "zip", folder)
    plugins.append({"name": name, "source": {"source": "local", "path": f"./{name}"},
                    "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                    "category": "Productivity"})
    print(f"   {name} -> {origin}/mcp")
catalog = out / ".agents" / "plugins"
catalog.mkdir(parents=True, exist_ok=True)
(catalog / "marketplace.json").write_text(json.dumps({"name": "personal-os", "plugins": plugins}, indent=2) + "\n")
PY
echo "$OUT (marketplace)"
