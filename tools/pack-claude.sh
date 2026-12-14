#!/usr/bin/env bash
# Packs the Claude plugin as a single .plugin file (Cowork, or any client that
# takes the file).
#
#   tools/pack-claude.sh                          # asks for address and token at install (Claude Code)
#   tools/pack-claude.sh https://os.example.com   # address baked in, OAuth, nothing to fill in
#   tools/pack-claude.sh personal=https://os.example.com work=https://os-work.example.com
#                                                 # one plugin, one connection per workspace
#
# With an address the package carries no credential: the client signs in through
# the server's OAuth and the owner approves it in the browser. That variant is
# for clients that do not ask for the plugin's options. It goes to dist/ and is
# not committed, because it names the server.
set -euo pipefail
cd "$(dirname "$0")/.."

STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
cp -R plugin/. "$STAGE/"
if [ $# -gt 0 ]; then
  python3 - "$STAGE" "$@" <<'PY'
import json, re, sys
stage, targets = sys.argv[1], sys.argv[2:]
servers = {}
for target in targets:
    name, _, origin = target.rpartition("=")
    origin = origin.rstrip("/").removesuffix("/mcp")
    if not origin.startswith("https://") or (name and not re.fullmatch(r"[a-z0-9-]+", name)) or (not name and len(targets) > 1):
        sys.exit("usage: tools/pack-claude.sh [https://<public host> | <workspace>=https://<public host> ...]")
    servers["personal-os-" + name if name else "personal-os"] = {"type": "http", "url": origin + "/mcp"}
manifest = f"{stage}/.claude-plugin/plugin.json"
data = json.load(open(manifest))
data.pop("userConfig", None)
json.dump(data, open(manifest, "w"), indent=2)
json.dump({"mcpServers": servers}, open(f"{stage}/.mcp.json", "w"), indent=2)
print("   " + ", ".join(f"{k} -> {v['url']}" for k, v in servers.items()))
PY
  rm -f "$STAGE/README.md"
fi
mkdir -p dist && rm -f dist/personal-os.plugin
(cd "$STAGE" && zip -qr - . -x "*.DS_Store") > dist/personal-os.plugin
echo "dist/personal-os.plugin"
