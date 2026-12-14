#!/usr/bin/env bash
# Packs the Claude plugin as a single .plugin file (Cowork, or any client that
# takes the file).
#
#   tools/pack-claude.sh                          # asks for address and token at install (Claude Code)
#   tools/pack-claude.sh https://os.example.com   # address baked in, OAuth, nothing to fill in
#
# With an address the package carries no credential: the client signs in through
# the server's OAuth and the owner approves it in the browser. That variant is
# for clients that do not ask for the plugin's options. It goes to dist/ and is
# not committed, because it names the server.
set -euo pipefail
cd "$(dirname "$0")/.."

ORIGIN="${1:-}"; ORIGIN="${ORIGIN%/}"; ORIGIN="${ORIGIN%/mcp}"
STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
cp -R plugin/. "$STAGE/"
if [ -n "$ORIGIN" ]; then
  case "$ORIGIN" in https://*) ;; *) echo "usage: tools/pack-claude.sh [https://<public host>]"; exit 2 ;; esac
  python3 - "$STAGE" "$ORIGIN" <<'PY'
import json, sys
stage, origin = sys.argv[1:]
manifest = f"{stage}/.claude-plugin/plugin.json"
data = json.load(open(manifest))
data.pop("userConfig", None)
json.dump(data, open(manifest, "w"), indent=2)
json.dump({"mcpServers": {"personal-os": {"type": "http", "url": origin + "/mcp"}}}, open(f"{stage}/.mcp.json", "w"), indent=2)
PY
  rm -f "$STAGE/README.md"
fi
mkdir -p dist && rm -f dist/personal-os.plugin
(cd "$STAGE" && zip -qr - . -x "*.DS_Store") > dist/personal-os.plugin
echo "dist/personal-os.plugin${ORIGIN:+ (OAuth, $ORIGIN/mcp)}"
