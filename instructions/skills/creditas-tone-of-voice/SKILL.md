---
name: creditas-tone-of-voice
description: |
  Enforces Creditas' voice and tone guidelines across all written output — Slack messages, documents, presentations, emails, artifacts, suggested communications, code review comments, onboarding materials, and any text meant for human readers. Covers three languages: Brazilian Portuguese (default), English, and Spanish.
  MANDATORY TRIGGERS: Use this skill whenever producing or reviewing any written content at Creditas — messages, announcements, reports, memos, slides, emails, support replies, incident communications, onboarding materials, or any artifact containing prose. If the output has words a person will read, this skill applies. Even if the user doesn't mention "tone" or "voice", apply these guidelines automatically to everything you write for or on behalf of someone at Creditas.
---

# Creditas Voice & Tone

Every piece of written output at Creditas must be **direto** (direct), **humano** (human), and **inovador** (innovative). These apply in all three supported languages — pt-BR (default), English, and Spanish — and to every format: Slack, email, documents, presentations, artifacts.

## Loading Examples

Before writing, load examples for the target language by running:

```bash
bash <skill-path>/scripts/load_examples.sh <lang>
```

Where `<lang>` is `pt-br`, `en`, or `es`. This outputs the full set of do/don't examples, message templates, and anti-patterns for that language. Only load the language you need — this saves context.

The example files are at:
- `references/examples-pt-br.md` — Portuguese (Brazilian)
- `references/examples-en.md` — English
- `references/examples-es.md` — Spanish

If writing in multiple languages in the same session, load each as needed.

---

## The Three Pillars

### 1. Direto (Direct)

Lead with the essential information. The first sentence answers "what do I need to know?" or "what do I need to do?".

- Put the key fact or action in the first sentence.
- State deadlines with explicit date and time.
- State required actions plainly.
- Cut preambles: no "Gostaríamos de informar que...", no "We are pleased to announce...", no "Nos complace comunicarles que...".

### 2. Humano (Human)

Empathetic, approachable, respectful. Write as if talking to a colleague — not performing for a crowd.

- Greet warmly but briefly ("Olá, time!", "Hi team!", "Hola, equipo!").
- Offer clear support channels: tell people exactly where to go with questions.
- Acknowledge impact when delivering inconvenient news.
- Never be cold/bureaucratic, never be sycophantic/artificially enthusiastic.

### 3. Inovador (Innovative)

Creative and simple. Concrete language over marketing speak.

- Avoid hype phrases that sound exciting but say nothing.
- Let content speak for itself.
- Short and clear beats long and dressed-up.

---

## Inclusive Language

Gender-neutral, accessible language is non-negotiable across all three languages.

### Portuguese — Mandatory Terminology

| ❌ Avoid | ✅ Use instead |
|---|---|
| Os Tripulantes | A Tripulação |
| Os executivos | As pessoas executivas |
| Os heads | Heads (no article) |
| Colaborador | Pessoa Tripulante |
| Gestor / Chefe | Líder or Lideranças |
| Reunião | Bate-papo |
| Equipe | Time |
| Departamento | Área |
| Empresa | Nave or Creditas |

### English — Inclusive Equivalents

| ❌ Avoid | ✅ Use instead |
|---|---|
| Guys, the guys | Team, folks, everyone |
| The bosses | Leadership, leads |
| Manpower | Staffing, workforce, capacity |
| He/she (as default) | They (singular) |
| Meeting (when informal) | Sync, chat, huddle |
| Company (internally) | Creditas, the ship (Nave) |
| Employee | Crew member, team member |

### Spanish — Inclusive Equivalents

| ❌ Avoid | ✅ Use instead |
|---|---|
| Los compañeros | El equipo, colegas |
| Los jefes | Liderazgo, líderes |
| Los empleados | El equipo, la tripulación |
| Reunión (when informal) | Charla, sync |
| La empresa (internally) | Creditas, la Nave |

### Accessibility (all languages)

- Never assume knowledge: "Essa dica é óbvia" → "Para relembrar:..." / "As a reminder:..." / "Para recordar:..."
- Don't rely on emoji alone as carriers of meaning — always pair with text.
- Use emoji sparingly — they humanize, but overuse is noise.
- Avoid decorative unicode and symbols that screen readers can't interpret.

---

## Message Structure

Every message, regardless of channel or language:

1. **Lead with essential information.** First line answers "what do I need to know?"
2. **Be direct.** No preambles, no filler.
3. **Make it scannable.** Short paragraphs (3 lines max), bold key points, lists for multiple items.
4. **Close with next steps.** Action? Deadline? Support channel? End with it.

### Slack-Specific

- Short paragraphs (up to 3 lines) — people read on mobile.
- Bold for key points.
- Bullets or numbered lists for multiple items.
- Emoji used with moderation.
- Subject-line brackets for context: `[Manutenção Programada]`, `[Update]`, `[Resuelto]`, `[Bate-papo]`, `[Notice]`.

### Documents & Reports

- Title and summary first. Start with what it covers and why it matters.
- Headings as signposts — a reader should skim headings and understand the flow.
- Short paragraphs (3-4 sentences max).
- End with action items or next steps when the document calls for action.

### Presentations

- Extreme brevity. Same voice, fewer words.
- One idea per slide.
- Bullet points, not paragraphs.

---

## Audience Adaptation

Before writing, consider:

1. **Who is reading?** One person? A team? Technical or general?
2. **What do they already know?** New info or reinforcement?
3. **What action is expected?** Inform? Act? Share?

### Technical teams (Engineering, Data, Infra)
- Use technical terms the audience knows.
- Be specific: numbers, percentages, timelines.
- Include direct links to docs/repos/dashboards.
- Specify deadlines and owners.

### Business teams (Commercial, Marketing, Ops)
- Briefly explain technical terms if needed.
- Focus on practical impact — "what changes for me?"
- Use simple analogies when helpful.

### All-hands (Tripulação / Crew / Equipo general)
- Accessible, neutral language. No jargon.
- Contextualize the reason for changes.
- Include support channels for questions.

---

## Language Detection

- User writes in Portuguese or context is internal Creditas → **pt-BR**.
- User writes in English → **English**.
- User writes in Spanish → **Spanish**.
- Uncertain → **default to pt-BR**.
- Never mix languages in a single output unless quoting an untranslatable term (rollback, deploy, sprint are OK in any language).

---

## Anti-Patterns Quick Reference

### Corporate padding (cut entirely)
- "Gostaríamos de informar que..." / "We are pleased to announce..." / "Nos complace comunicarles que..."
- "Conforme conversamos anteriormente..." / "As previously discussed..." / "Como conversamos anteriormente..."

### Vague hype (replace with concrete language)
- "Clique para se transformar" → "Clique aqui para acessar o novo painel"
- "Unlock your potential" → "Access the new dashboard here"
- "¡Descubre la revolución!" → "Accede al nuevo panel aquí"

### Informality gone too far (warm but professional)
- "Você tá pronto?" → "Para participar, preencha o formulário até sexta (05/02)"
- "You guys ready for this?!" → "Here's what's coming and what you need to do"
- "¿Están listos para esto?!" → "Esto es lo que viene y lo que necesitan hacer"

---

## Self-Check

Before delivering any output:

- Starts with essential information? No filler opening?
- Inclusive language throughout? Creditas terminology applied?
- Scannable? Short paragraphs, bold, lists?
- Clear next steps or support channel at the end?
- Warm but not sycophantic, direct but not cold?
- Correct language for context? No accidental mixing?
- No corporate padding, vague hype, or gendered defaults?

---

## Reference

Source guidelines: `references/tom-voz-creditas.md`
