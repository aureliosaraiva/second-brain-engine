# Everyday commands for the engine. The legacy code keeps its own Makefile under compat/.

SHELL := /bin/bash
.DEFAULT_GOAL := help
PY := compat/.claude/scripts/.venv/bin/python

.PHONY: help test deploy verify local plugin plugin-chatgpt token-rotate token-copy telegram-token deploy-key reload restart connections disconnect

help: ## Lists the targets
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

test: ## Runs the server test suites, offline
	@for suite in server/test_*.py; do printf '%s ' "$$suite"; $(PY) "$$suite" >/dev/null 2>&1 && echo ok || { echo FAILED; exit 1; }; done

deploy: ## The whole process: tests, build, push to ECR, roll out on the instance, verify from outside
	tools/deploy.sh
	tools/verify.sh

verify: ## Checks the remote server: health, authentication and the smoke test
	tools/verify.sh

WS ?= personal
# restart acts on every workspace unless one is named (WS=... or the -work/-personal suffix).
WS_ONLY = $(if $(filter command line,$(origin WS)),$(WS))

# Shortcuts: any target that takes WS also answers with the workspace as a suffix,
# as in "make token-copy-work" or "make connections-personal".
%-work:
	@$(MAKE) --no-print-directory $* WS=work

%-personal:
	@$(MAKE) --no-print-directory $* WS=personal

token-rotate: ## New server token for WS (default personal; or token-rotate-work), then the instance reloads
	@tools/remote.sh token-rotate $(WS)

token-copy: ## Server token of WS to the clipboard (token-copy-work for the work one)
	@tools/remote.sh token-copy $(WS)

telegram-token: ## Asks for the Telegram bot token of WS, stores it, reloads
	@tools/remote.sh telegram $(WS)

deploy-key: ## Stores the vault deploy key of WS (KEY=<private key file>), reloads
	@tools/remote.sh deploy-key "$(KEY)" $(WS)

reload: ## The instance reads the secrets again and recreates the containers
	@tools/remote.sh reload

restart: ## Restarts the engine containers on the instance; WS=<workspace> (or restart-work) restarts only that one
	@tools/remote.sh restart $(WS_ONLY)

connections: ## Clients approved through OAuth on WS
	@tools/remote.sh connections $(WS)

disconnect: ## Removes one approved client (CLIENT=<client id>)
	@tools/remote.sh disconnect "$(CLIENT)" $(WS)

plugin: ## Packs the Claude plugin as dist/personal-os.plugin; ORIGIN="https://<host>" or "personal=https://... work=https://..." signs in by OAuth
	@tools/pack-claude.sh $(ORIGIN)

plugin-chatgpt: ## Packs the ChatGPT plugins into dist/chatgpt; ORIGIN as in plugin, one plugin per workspace
	@tools/pack-chatgpt.sh $(ORIGIN)

local: ## Rebuilds and restarts the local containers
	git rev-parse --short HEAD > VERSION
	docker build -q -t personal-os-engine .
	docker-compose up -d --force-recreate
