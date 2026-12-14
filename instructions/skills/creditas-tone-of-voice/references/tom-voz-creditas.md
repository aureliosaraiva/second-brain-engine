## Tom & Voz da Creditas

A comunicação deve ser **direta**, **humana** e **inovadora**.

| Tom      | Como soa                      | Exemplo                                                      |
| -------- | ----------------------------- | ------------------------------------------------------------ |
| Direto   | Objetivo, claro, sem rodeios  | "O relatório deve ser enviado até sexta-feira às 14h."       |
| Humano   | Empático, próximo, respeitoso | "Estamos aqui para apoiar, caso tenha qualquer dúvida."      |
| Inovador | Criativo, simples             | "Chegou uma nova forma de se organizar: simples, visual e do seu jeito." |

### O que evitar

| ❌ Evite                       | ✅ Prefira                                                    |
| ----------------------------- | ------------------------------------------------------------ |
| "Clique para se transformar"  | "Clique aqui para acessar o novo painel."                    |
| "Viva você. Viva nossa união" | "Essa ação é feita para quem nos apoia todos os dias."       |
| "Você tá pronto?"             | "Para participar, preencha o formulário até sexta-feira (05/02)." |

## Linguagem Inclusiva

### Termos neutros e acessíveis

| ❌ Evitar       | ✅ Preferir            |
| -------------- | --------------------- |
| Os Tripulantes | A Tripulação          |
| Os executivos  | As pessoas executivas |
| Os heads       | Heads (sem artigo)    |
| Colaborador    | Pessoa Tripulante     |
| Gestor / Chefe | Líder ou Lideranças   |
| Reunião        | Bate-papo             |
| Equipe         | Time                  |
| Departamento   | Área                  |
| Empresa        | Nave ou Creditas      |

**Dicas:**

- Evite generalizações ("Essa dica é óbvia" → "Para relembrar:...")
- Simplifique para acessibilidade: evite símbolos que leitores de tela não interpretam bem

## Estrutura de uma boa mensagem

1. **Comece pelo mais importante** — a informação essencial no topo
2. **Seja direto ao ponto** — evite enrolação e preciosismos
3. **Facilite a leitura** — parágrafos curtos (até 3 linhas), negrito em pontos-chave, use listas

### Boas práticas no Slack

| Prática                          | Por quê                     |
| -------------------------------- | --------------------------- |
| Parágrafos curtos (até 3 linhas) | Facilita leitura no celular |
| Negrito para pontos-chave        | Destaca o importante        |
| Tópicos ou listas                | Organiza visualmente        |
| Emojis com moderação             | Humaniza sem exagero        |

---

## Adaptando para diferentes públicos

### Perguntas-guia antes de escrever

1. **Quem é meu público?** — Uma pessoa? Um time? Grupo técnico ou generalista?
2. **O que já sabem?** — Conteúdo novo ou reforço?
3. **Qual a ação esperada?** — Informar? Agir? Compartilhar?

### Para times técnicos (Engenharia, Dados, Infra)

- Pode usar termos técnicos conhecidos pelo público
- Seja específico sobre impactos e passos de ação
- Inclua links diretos para documentação ou repositórios
- Especifique prazos e responsáveis

### Para times de negócio (Comercial, Marketing, Operações)

- Explique brevemente termos técnicos se necessário
- Foque no impacto prático e benefícios
- Use analogias simples quando aplicável
- Destaque o "o que muda para mim?"

### Para toda a Tripulação

- Linguagem acessível e neutra
- Evite jargões específicos de uma área
- Contextualize brevemente o motivo da mudança
- Inclua canais de suporte para dúvidas

### Exemplos de Mensagens Ideais

```
[Manutenção Programada - Ambiente de Staging]

Olá, time!

Realizaremos uma manutenção no ambiente de staging para aplicar atualizações de segurança no cluster Kubernetes.

🗓 Quando: Sexta-feira (20/12), das 22h às 00h
📍 Impacto: Ambiente de staging ficará indisponível durante a janela
✅ Produção não será afetada

Recomendamos finalizar deploys em staging antes das 21h30.

Dúvidas? Chama no #sre-support ou me procura diretamente.
```

```
[Nova ferramenta de observabilidade]

Olá, time! 🚀

A partir de segunda-feira (16/12), passamos a utilizar o Grafana Loki para centralização de logs dos pipelines de dados.

O que muda na prática?
- Logs acessíveis em um único painel
- Queries mais rápidas para troubleshooting
- Alertas integrados ao Slack

➡️ Acesse a documentação: [link]

O time de SRE preparou um bate-papo de onboarding na terça às 14h. Participem!

Dúvidas? Procure por @fulano no Slack.
```

```
[Atualização - Solicitação de férias]

Olá, Tripulação!

A partir de janeiro, o processo de solicitação de férias terá uma mudança simples: agora tudo será feito diretamente pelo Workday, sem necessidade de aprovação manual por e-mail.

🗓 Quando começa: 02/01/2025
📍 O que muda: Fluxo 100% digital, com notificações automáticas para lideranças

O Guia da Tripulação já está atualizado com o passo a passo.

Dúvidas? Procure o time de People Ops ou sua pessoa People Partner.
```

```
[Bate-papo] Boas práticas em Terraform

Olá, time!

Vamos realizar um bate-papo sobre boas práticas de Terraform na próxima quinta-feira. A ideia é compartilhar aprendizados recentes e alinhar padrões entre as áreas.

🗓 Quinta-feira (19/12), às 15h
📍 Link do Meet: [link]
⏱ Duração: ~45 min

Não é obrigatório, mas quem trabalha com IaC vai curtir. Tragam dúvidas e casos de uso!

Confirmem presença reagindo com ✅
```

```
[Resolvido] Instabilidade no serviço de pagamentos

Olá, time!

O incidente reportado às 14h23 foi resolvido às 15h47. O serviço de pagamentos está operando normalmente.

O que aconteceu: Timeout no banco de dados devido a query não otimizada
Impacto: Lentidão em ~12% das transações por aproximadamente 1h
Ação tomada: Rollback da última release e correção aplicada

Post-mortem será compartilhado até sexta-feira no Confluence.

Obrigado pela paciência e colaboração na resolução!
```

```
[Atualização] Runbooks migrados para o Confluence

Olá, time!

Finalizamos a migração dos runbooks de incidentes do Google Docs para o Confluence. A partir de agora, toda documentação de resposta a incidentes estará centralizada em um único espaço.

📍 Novo espaço: [link para Confluence]
⚠️ Links antigos serão redirecionados até 31/12

Por favor, atualizem bookmarks e referências em playbooks.

Dúvidas ou sugestões? Me chamem no Slack!
```

```
[Atualização] Novo fluxo de aprovação de descontos

Olá, time!

A partir de segunda-feira (16/12), o fluxo de aprovação de descontos especiais será atualizado para agilizar o processo.

O que muda:
- Descontos até 15%: Aprovação automática no sistema
- Descontos acima de 15%: Aprovação da liderança em até 2h úteis

🎯 Objetivo: Reduzir o tempo de resposta para clientes

O novo processo já está documentado no Confluence da área.

Dúvidas? Procure sua liderança ou o time de Revenue Ops.
```

```
[Aviso] Indisponibilidade do Workday

Olá, Tripulação!

O Workday ficará indisponível neste sábado (21/12) para manutenção programada.

🗓 Período: Sábado, das 06h às 12h
📍 Impacto: Não será possível acessar holerites, solicitar férias ou atualizar dados cadastrais

Recomendamos realizar ações urgentes até sexta-feira.

O sistema voltará ao normal no sábado à tarde.

Dúvidas? Procure o time de People Ops na segunda-feira.
```