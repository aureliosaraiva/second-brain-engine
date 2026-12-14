# Everyday commands for the engine. The legacy code keeps its own Makefile under compat/.

SHELL := /bin/bash
.DEFAULT_GOAL := help
PY := compat/.claude/scripts/.venv/bin/python

.PHONY: help test deploy verify local plugin plugin-chatgpt

help: ## Lists the targets
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

test: ## Runs the server test suites, offline
	@for suite in server/test_*.py; do printf '%s ' "$$suite"; $(PY) "$$suite" >/dev/null 2>&1 && echo ok || { echo FAILED; exit 1; }; done

deploy: ## The whole process: tests, build, push to ECR, roll out on the instance, verify from outside
	tools/deploy.sh
	tools/verify.sh

verify: ## Checks the remote server: health, authentication and the smoke test
	tools/verify.sh

plugin: ## Packs the Claude plugin as dist/personal-os.plugin (skill + MCP connection)
	@mkdir -p dist && rm -f dist/personal-os.plugin
	@cd plugin && zip -qr ../dist/personal-os.plugin . -x "*.DS_Store"
	@echo dist/personal-os.plugin

plugin-chatgpt: ## Packs the ChatGPT plugin into dist/chatgpt (needs ORIGIN=https://<public host>, OAuth on)
	@tools/pack-chatgpt.sh "$(ORIGIN)"

local: ## Rebuilds and restarts the local containers
	git rev-parse --short HEAD > VERSION
	docker build -q -t personal-os-engine .
	docker-compose up -d --force-recreate
