# Personal OS plugin for Claude Code

Bundles the connection to one Personal OS workspace (the engine's MCP server)
and a skill that tells Claude how to use it.

## Install

```sh
claude plugin marketplace add <owner>/second-brain-engine   # or a local path to this repository
claude plugin install personal-os@personal-os
```

Then, inside Claude Code, run `/plugin configure personal-os@personal-os` and fill in:

- **Server address**: the workspace endpoint, ending in `/mcp`.
- **Access token**: the workspace token. It is kept in Claude Code's credential
  store, not in settings files.

Restart Claude Code and check with `/mcp`; asking for `workspace_info` must
answer with the workspace name.

To set the values without typing the token on screen:

```sh
aws ssm get-parameter --with-decryption --name /personal-os/<workspace>/TOKEN \
  --query Parameter.Value --output text \
  | python3 -c 'import json,sys; print(json.dumps({"endpoint": sys.argv[1], "token": sys.stdin.read().strip()}))' https://<host>/mcp \
  | claude plugin configure personal-os@personal-os --values-stdin
```

## Try without installing

```sh
claude --plugin-dir ./plugin
```

One plugin connects to one workspace. On an organization-managed Claude account,
plugins and MCP servers are enabled by the organization's administrators.
