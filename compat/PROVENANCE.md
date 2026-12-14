# Provenance

This tree is a verbatim copy of the tracked code of the legacy `second-brain` repository.

- Source commit: `02b3b070414f716248dd9d4e90ada152c118bd75` (branch `main`, 2026-12-14)
- Paths copied: `.claude/scripts`, `.claude/hooks`, `.claude/deploy`, `.claude/settings.json`, `Makefile`, `.gitattributes`, `.gitignore` (87 files)
- Not copied yet: prompts, skills, agents, commands, `CLAUDE.md` (pending content triage)
- Layout is kept identical on purpose: scripts resolve the vault root from their own location (`parents[2]`), so `compat/` plays the role of the vault root until roots are parameterised.

## Known state at import

- No changes were made to any file. Behaviour is the legacy behaviour.
- Outside a vault, three tests fail by design of the legacy layout (`test_browser` expects `CLAUDE.md` at the root, `test_graph` needs notes for the entity vocabulary, `test_sync` checks a prompt README that was not copied). Inside the legacy vault the baseline is 11 of 13 suites green; `test_sync.sh` (GNU `sed -i` on macOS) and `test_tarefas.py` (hard-coded past date) fail there too.
- Content triage found no credentials. The code still contains real identifiers (spreadsheet, Slack and Notion IDs, the legacy repository name, owner and company names, one third-party e-mail address in a test fixture). Importing them as-is was an explicit owner decision on 2026-12-14; moving them to workspace configuration or synthetic fixtures is tracked as follow-up work. Keep this repository private until that is done.
