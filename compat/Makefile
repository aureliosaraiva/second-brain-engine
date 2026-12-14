# Atalhos do segundo cérebro.
#
# Isto é conveniência, não fonte da verdade: a tabela "Build Commands" do
# CLAUDE.md continua sendo o inventário completo, com todas as flags. O que
# entra aqui é o que se digita toda semana.
#
# `make` sozinho lista os alvos.

SHELL := /bin/bash
UV    := uv run --project .claude/scripts python

.DEFAULT_GOAL := help
.PHONY: help index index-full search doctor doctor-quick test \
        test-security test-data test-gsuite test-graph heartbeat fechamento \
        gsuite-status gsuite-login \
        verify nubank-pendente relatorio mercado agents-status logs \
        grafo grafo-orfaos grafo-sugerir grafo-links grafo-derivar \
        tarefas tarefas-hoje tarefas-ver tarefas-add tarefas-fechar tarefas-doctor \
        tarefas-resumo test-tarefas tiques \
        browser-login browser-status browser-verificar linkedin test-browser

help: ## Lista os alvos
	@awk 'BEGIN {FS = ":.*?## "} \
	     /^##@/ {printf "\n\033[1m%s\033[0m\n", substr($$0, 5)} \
	     /^[a-zA-Z0-9_-]+:.*?## / {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}' \
	     $(MAKEFILE_LIST)
	@echo ""

##@ Memória e busca

index: ## Reindexa só o que mudou — este é o do dia a dia
	@$(UV) .claude/scripts/memory_index.py --incremental

index-full: ## Reindexa o cofre inteiro do zero
	@$(UV) .claude/scripts/memory_index.py

search: ## Busca híbrida no cofre — make search Q="sua pergunta"
	@test -n "$(Q)" || { echo 'uso: make search Q="sua pergunta"' >&2; exit 1; }
	@$(UV) .claude/scripts/memory_search.py "$(Q)"

##@ Grafo

grafo: ## Nós, arestas, órfãos e o delta desde a última medição
	@$(UV) .claude/scripts/graph.py status

grafo-orfaos: ## Notas sem nenhuma aresta — a fila de trabalho
	@$(UV) .claude/scripts/graph.py orfaos

grafo-sugerir: ## Arestas que o índice semântico acha que faltam nos órfãos
	@$(UV) .claude/scripts/graph.py sugerir --orfaos

grafo-links: ## Quem aponta para uma nota — make grafo-links N=eduardo-macan
	@test -n "$(N)" || { echo 'uso: make grafo-links N=<nota>' >&2; exit 1; }
	@$(UV) .claude/scripts/graph.py backlinks "$(N)"

grafo-derivar: ## Regera os nós de pessoa, time, série e tema a partir das reuniões
	@$(UV) .claude/scripts/graph.py derivar

##@ Tarefas

tarefas: ## O painel — tudo que está aberto, agrupado por área
	@$(UV) .claude/scripts/tarefas.py listar --agrupar area

tarefas-hoje: ## O que exige decisão hoje — vencido, 48h, em andamento, P0
	@$(UV) .claude/scripts/tarefas.py hoje

tarefas-ver: ## Detalhe com a orientação dele — make tarefas-ver N=42 [TUDO=1]
	@test -n "$(N)" || { echo 'uso: make tarefas-ver N=<número>' >&2; exit 1; }
	@$(UV) .claude/scripts/tarefas.py ver $(N) $(if $(TUDO),--tudo,)

tarefas-add: ## Nova tarefa — make tarefas-add T="título" A=creditas [TIPO=tarefa]
	@test -n "$(T)" || { echo 'uso: make tarefas-add T="título" A=<área>' >&2; exit 1; }
	@test -n "$(A)" || { echo 'uso: make tarefas-add T="título" A=<área>' >&2; exit 1; }
	@$(UV) .claude/scripts/tarefas.py add "$(T)" --area "$(A)" --tipo "$(or $(TIPO),tarefa)"

tarefas-fechar: ## Fecha uma tarefa — make tarefas-fechar N=42 [C="porquê"]
	@test -n "$(N)" || { echo 'uso: make tarefas-fechar N=<número>' >&2; exit 1; }
	@$(UV) .claude/scripts/tarefas.py fechar $(N) $(if $(C),--comentario "$(C)",)

tarefas-doctor: ## Repo × projeto × taxonomia — sai 1 se algo pede decisão
	@$(UV) .claude/scripts/tarefas.py doctor

tarefas-resumo: ## Regera o espelho de leitura em memory/tarefas.md
	@$(UV) .claude/scripts/tarefas.py resumo --saida memory/tarefas.md

##@ Saúde

doctor: ## Health check completo (15 blocos; sai 1 se houve falha)
	@.claude/scripts/doctor.sh

doctor-quick: ## Health check sem o que vai à rede
	@.claude/scripts/doctor.sh --quick

logs: ## Tamanho dos logs e o que a rotação faria
	@.claude/hooks/rotate-logs.sh --status

agents-status: ## Estado dos LaunchAgents (heartbeat, fechamento, logrotate)
	@.claude/deploy/install_agents.sh status

##@ Testes

test: test-security test-data test-gsuite test-graph test-tarefas test-browser ## Roda as seis suítes

test-security: ## Suíte dos hooks de segurança (sem rede, sem credencial)
	@.claude/scripts/test_security.sh

test-data: ## Suíte da camada de dados (ingest, ledger, parsers)
	@$(UV) .claude/scripts/test_data_layer.py

test-gsuite: ## Suíte do CLI da conta Google pessoal
	@$(UV) .claude/scripts/gsuite/test_gsuite.py

test-graph: ## Suíte do grafo do cofre (sem rede, sem tocar no vault real)
	@$(UV) .claude/scripts/test_graph.py

test-tarefas: ## Suíte da gestão de tarefas (sem rede, sem tocar no projeto real)
	@$(UV) .claude/scripts/test_tarefas.py

test-browser: ## Suíte do navegador (sem rede, sem Chrome, sem tocar no perfil)
	@$(UV) .claude/scripts/browser/test_browser.py

##@ Navegador

browser-login: ## Abre a janela para logar numa plataforma — make browser-login P=linkedin
	@$(UV) .claude/scripts/browser/cli.py login $(P)

browser-status: ## O que o perfil dedicado já tem, sem tocar na rede
	@$(UV) .claude/scripts/browser/cli.py status

browser-verificar: ## As sessões ainda valem? (navega; sai 1 se alguma caiu)
	@$(UV) .claude/scripts/browser/cli.py verificar

##@ Conteúdo

linkedin: ## Métricas dos posts recentes — make linkedin [N=10] [SALVAR=1]
	@$(UV) .claude/scripts/browser/cli.py linkedin posts --limite $(or $(N),10) \
	    --detalhar $(if $(SALVAR),--salvar,)

tiques: ## Calibra a humanizer — tiques por mil palavras, corpus dele × rascunho do agente
	@$(UV) .claude/scripts/medir_tiques.py

##@ Ciclos

heartbeat: ## Um ciclo de heartbeat headless
	@.claude/hooks/heartbeat-run.sh

fechamento: ## Fecha o dia (lê os dois perfis, publica no Notion, rascunha no Slack)
	@.claude/hooks/fechamento-run.sh

##@ Dados

verify: ## Manifest × disco — sumiço, adulteração e órfão em _raw/
	@$(UV) .claude/scripts/ingest.py verify

nubank-pendente: ## Falta algum extrato do Nubank? (sem rede; sai 1 se faltar)
	@$(UV) .claude/scripts/nubank.py pendente

relatorio: ## Regera _reports/financeiro.html
	@$(UV) .claude/scripts/relatorio_financeiro.py

mercado: ## Regera _reports/mercado.html (tickets da Mercadona, item a item)
	@$(UV) .claude/scripts/dashboard_mercado.py

gsuite-status: ## Qual conta Google pessoal está autenticada, escopos e validade
	@$(UV) .claude/scripts/gsuite/cli.py auth status

gsuite-login: ## Reautoriza a conta Google pessoal (abre o navegador; publique o app antes)
	@$(UV) .claude/scripts/gsuite/cli.py auth login
