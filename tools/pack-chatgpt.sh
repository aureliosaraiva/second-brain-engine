#!/usr/bin/env bash
# Packs the ChatGPT (Codex) plugin: the same skill as the Claude plugin plus the
# MCP connection, authenticated with the server's OAuth.
#
#   tools/pack-chatgpt.sh https://os.example.com
#
# The address is baked into the package, so the result goes to dist/ and is not
# committed. Output: dist/chatgpt/ is a marketplace with one plugin in it.
set -euo pipefail
cd "$(dirname "$0")/.."

ORIGIN="${1:-}"; ORIGIN="${ORIGIN%/}"; ORIGIN="${ORIGIN%/mcp}"
case "$ORIGIN" in https://*) ;; *) echo "usage: tools/pack-chatgpt.sh https://<public host>"; exit 2 ;; esac

OUT=dist/chatgpt
mkdir -p "$OUT/personal-os/skills" "$OUT/.agents/plugins"
cp -R plugin/skills/. "$OUT/personal-os/skills/"
VERSION="$(python3 -c 'import json; print(json.load(open("plugin/.claude-plugin/plugin.json"))["version"])')"

cat > "$OUT/personal-os/plugin.json" <<EOF
{
  "\$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
  "name": "personal-os",
  "version": "$VERSION",
  "description": "Connects the assistant to a Personal OS workspace: knowledge, memory, tasks and records served by the engine over MCP.",
  "author": { "name": "Personal OS" }
}
EOF

cat > "$OUT/personal-os/mcp.json" <<EOF
{
  "\$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
  "mcpServers": {
    "personal-os": {
      "type": "streamable-http",
      "url": "$ORIGIN/mcp",
      "extensions": {
        "com.openai": {
          "auth": {
            "type": "oauth",
            "authorizationUrl": "$ORIGIN/authorize",
            "tokenUrl": "$ORIGIN/token",
            "client": { "mode": "dcr", "registrationUrl": "$ORIGIN/register" }
          }
        }
      }
    }
  }
}
EOF

cat > "$OUT/.agents/plugins/marketplace.json" <<EOF
{
  "name": "personal-os",
  "plugins": [
    {
      "name": "personal-os",
      "source": { "source": "local", "path": "./personal-os" },
      "policy": { "installation": "AVAILABLE", "authentication": "ON_INSTALL" },
      "category": "Productivity"
    }
  ]
}
EOF

python3 -c 'import json,sys; [json.load(open(p)) for p in sys.argv[1:]]' \
  "$OUT/personal-os/plugin.json" "$OUT/personal-os/mcp.json" "$OUT/.agents/plugins/marketplace.json"
(cd "$OUT/personal-os" && rm -f ../personal-os-chatgpt.zip && zip -qr ../personal-os-chatgpt.zip . -x "*.DS_Store")
echo "$OUT (marketplace), $OUT/personal-os (plugin), $OUT/personal-os-chatgpt.zip"
