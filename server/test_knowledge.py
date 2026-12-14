#!/usr/bin/env python3
"""Tests for the knowledge-writing tools. Offline, on temporary vaults."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import knowledge  # noqa: E402
import policy  # noqa: E402
import versioning  # noqa: E402
from test_ingestion import IngestionCase, git  # noqa: E402

CAPTURE = '---\ntitulo: "Decisão sobre o seguro"\norigem: agent\ncapturado_em: 2026-12-14T10:00:00+01:00\ntriado: false\n---\n\n# Decisão sobre o seguro\n\nRenovar em janeiro.\n'


class KnowledgeCase(IngestionCase):
    def setUp(self):
        super().setUp()
        memory = self.vault / "memory"
        (memory / "pessoal" / "projetos").mkdir(parents=True)
        (memory / "trabalho").mkdir()
        (memory / "SOUL.md").write_text("# SOUL\n")
        (memory / "MEMORY.md").write_text("# MEMORY\n")
        (memory / self.profile / f"MEMORY-{self.profile}.md").write_text("# Memória\n\n## Decisões\n\n- 2026-11-01: manter o plano.\n")
        inbox = self.vault / "00-Inbox" / "cowork"
        inbox.mkdir(parents=True)
        (inbox / "README.md").write_text("# A caixa\n")
        (inbox / "2026-12-14-1000-decisao.md").write_text(CAPTURE)
        versioning.commit(self.vault, ["memory", "00-Inbox"], "chore: content")

    def refused(self, call, **kwargs) -> str:
        with self.assertRaises(policy.PolicyError) as refusal:
            call(**kwargs)
        return str(refusal.exception)

    def changed(self) -> list[str]:
        return sorted(git(self.vault, "show", "--name-only", "--format=", "HEAD").splitlines())


class DailyLog(KnowledgeCase):
    def test_entries_are_appended_dated_and_committed(self):
        today = datetime.now(knowledge.HOME).date().isoformat()
        first = knowledge.daily_log_append("Seguro da casa", "Renovar em janeiro.", client="test-client 1.0")
        knowledge.daily_log_append("Escola", "Matrícula confirmada.")
        self.assertEqual(first["path"], f"memory/pessoal/daily/{today}.md")
        text = (self.vault / first["path"]).read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"# {today}\n\n## "))
        self.assertRegex(text, r"## \d\d:\d\d Madrid / \d\d:\d\d BRT — Seguro da casa\n\nRenovar em janeiro\.\n\n## \d\d:\d\d Madrid / \d\d:\d\d BRT — Escola\n\nMatrícula confirmada\.\n$")
        self.assertEqual(self.changed(), [first["path"]])
        self.assertIn("Engine-Tool: daily_log_append", git(self.vault, "log", "-1", "--format=%B"))
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")

    def test_an_existing_log_keeps_what_it_had(self):
        day = (datetime.now(knowledge.HOME).date() - timedelta(days=2)).isoformat()
        path = self.vault / "memory" / "pessoal" / "daily" / f"{day}.md"
        path.parent.mkdir()
        path.write_text(f"# {day} — pessoal\n\n## 09:00 — antes\n\ntexto antigo\n")
        knowledge.daily_log_append("Depois", "texto novo", date=day)
        self.assertTrue(path.read_text().startswith(f"# {day} — pessoal\n\n## 09:00 — antes\n\ntexto antigo\n\n## "))

    def test_bad_entries_are_refused(self):
        secret = "gh" + "p_" + "a1" * 18
        for expected, kwargs in (("'heading' is required", dict(heading=" ", content="x")), ("empty entry", dict(heading="h", content=" ")),
                                 ("invalid date", dict(heading="h", content="x", date="14/12")), ("last seven days", dict(heading="h", content="x", date="2020-01-01")),
                                 ("last seven days", dict(heading="h", content="x", date="2099-01-01")), ("credential", dict(heading="h", content=secret))):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.refused(knowledge.daily_log_append, **kwargs))
        self.assertFalse((self.vault / "memory" / "pessoal" / "daily").exists())


class Notes(KnowledgeCase):
    def test_a_note_is_created_and_marks_what_it_distills(self):
        doc = self.statement()
        result = knowledge.note_create("memory/pessoal/financas/extrato-2026-11.md", "# Extrato de novembro\n\nSaldo fecha.", distills=[doc["id"]], client="test-client 1.0")
        self.assertEqual((self.vault / result["path"]).read_text(), "# Extrato de novembro\n\nSaldo fecha.\n")
        self.assertEqual(self.changed(), ["_raw/manifest.ndjson", "memory/pessoal/financas/extrato-2026-11.md"])
        event = json.loads((self.vault / "_raw" / "manifest.ndjson").read_text().splitlines()[-1])
        self.assertEqual((event["evento"], event["id"], event["nota"]), ("destilacao", doc["id"], result["path"]))
        import ingestion
        self.assertEqual(ingestion.pending()["pending"], 0)
        self.assertIn("Engine-Tool: note_create", git(self.vault, "log", "-1", "--format=%B"))

    def test_an_existing_note_is_never_overwritten(self):
        knowledge.note_create("memory/pessoal/projetos/casa.md", "primeira versão")
        self.assertIn("already exists", self.refused(knowledge.note_create, path="memory/pessoal/projetos/casa.md", content="outra"))
        self.assertEqual((self.vault / "memory/pessoal/projetos/casa.md").read_text(), "primeira versão\n")

    def test_an_unknown_distilled_id_writes_nothing(self):
        self.assertIn("unknown document id", self.refused(knowledge.note_create, path="memory/pessoal/projetos/x.md", content="x", distills=["fin-nada"]))
        self.assertFalse((self.vault / "memory/pessoal/projetos/x.md").exists())

    def test_places_a_note_cannot_go(self):
        for path in ("memory/SOUL.md", "memory/MEMORY.md", "memory/trabalho/projetos/x.md", "memory/pessoal/daily/2026-12-14.md",
                     "memory/pessoal/HEARTBEAT.md", "memory/pessoal/../SOUL.md", "_raw/x.md", "workspace/config.md", "memory/pessoal/x.txt",
                     "/etc/x.md", "memory/pessoal/reunioes/indice.md", "memory/conteudo.md"):
            with self.subTest(path=path), self.assertRaises(policy.PolicyError):
                knowledge.note_create(path, "x")
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")

    def test_the_personal_workspace_also_writes_the_owners_content(self):
        self.assertEqual(knowledge.note_create("memory/conteudo/artigos/rascunho.md", "texto")["path"], "memory/conteudo/artigos/rascunho.md")

    def test_edit_replaces_one_exact_passage(self):
        path = "memory/pessoal/MEMORY-pessoal.md"
        result = knowledge.note_edit(path, "- 2026-11-01: manter o plano.\n- 2026-12-14: renovar o seguro em janeiro.", old_text="- 2026-11-01: manter o plano.")
        self.assertEqual(result["change"], "replaced one passage")
        self.assertEqual((self.vault / path).read_text(), "# Memória\n\n## Decisões\n\n- 2026-11-01: manter o plano.\n- 2026-12-14: renovar o seguro em janeiro.\n")
        self.assertEqual(self.changed(), [path])

    def test_edit_refuses_a_passage_that_is_missing_or_repeated(self):
        knowledge.note_create("memory/pessoal/projetos/casa.md", "linha\nlinha\n")
        self.assertIn("was not found", self.refused(knowledge.note_edit, path="memory/pessoal/projetos/casa.md", new_text="x", old_text="nada"))
        self.assertIn("appears 2 times", self.refused(knowledge.note_edit, path="memory/pessoal/projetos/casa.md", new_text="x", old_text="linha"))
        self.assertIn("does not exist", self.refused(knowledge.note_edit, path="memory/pessoal/projetos/nova.md", new_text="x"))
        self.assertIn("protected", self.refused(knowledge.note_edit, path="memory/SOUL.md", new_text="x") + "protected")

    def test_edit_without_a_passage_appends(self):
        knowledge.note_create("memory/pessoal/projetos/casa.md", "# Casa\n")
        knowledge.note_edit("memory/pessoal/projetos/casa.md", "## Obra\n\nComeça em março.")
        self.assertEqual((self.vault / "memory/pessoal/projetos/casa.md").read_text(), "# Casa\n\n## Obra\n\nComeça em março.\n")

    def test_a_note_carrying_a_credential_is_refused(self):
        self.assertIn("credential", self.refused(knowledge.note_create, path="memory/pessoal/projetos/x.md", content="-----BEGIN RSA " + "PRIVATE KEY-----"))


class Inbox(KnowledgeCase):
    def test_the_queue_lists_what_waits_and_triage_keeps_the_capture(self):
        listing = knowledge.inbox_list()
        self.assertEqual((listing["waiting"], [c["title"] for c in listing["captures"]]), (1, ["Decisão sobre o seguro"]))
        path = listing["captures"][0]["path"]
        knowledge.inbox_mark_triaged(path, 'memory/pessoal/MEMORY-pessoal.md, seção "Decisões"')
        text = (self.vault / path).read_text()
        self.assertIn('triado: true\ndestino: "memory/pessoal/MEMORY-pessoal.md, seção \\"Decisões\\""\n---', text)
        self.assertTrue(text.endswith("Renovar em janeiro.\n"))
        self.assertEqual(self.changed(), [path])
        self.assertEqual(knowledge.inbox_list()["waiting"], 0)
        self.assertEqual(knowledge.inbox_list(include_triaged=True)["captures"][0]["triaged"], True)
        self.assertIn("not waiting for triage", self.refused(knowledge.inbox_mark_triaged, path=path, destination="x"))

    def test_only_inbox_captures_can_be_marked(self):
        for path in ("00-Inbox/cowork/README.md", "memory/SOUL.md", "00-Inbox/cowork/nao-existe.md", "00-Inbox/cowork/../../memory/SOUL.md"):
            with self.subTest(path=path), self.assertRaises(policy.PolicyError):
                knowledge.inbox_mark_triaged(path, "x")


class Runs(KnowledgeCase):
    def test_a_run_is_recorded_in_the_format_the_missing_check_reads(self):
        started = (datetime.now(timezone.utc) - timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        result = knowledge.run_record("financas", "empty", started_at=started, client="Claude Desktop 1.2")
        line = (self.vault / "state/pessoal/runs.ndjson").read_text().splitlines()[-1]
        record = json.loads(line)
        self.assertEqual(list(record), ["tarefa", "perfil", "inicio", "fim", "resultado", "sessao"])
        self.assertEqual((record["tarefa"], record["perfil"], record["inicio"], record["resultado"], record["sessao"]),
                         ("financas", "pessoal", started, "vazio", "engine-claude-desktop-1-2"))
        self.assertNotIn(" ", line)
        self.assertEqual((result["started_at"], self.changed()), (started, ["state/pessoal/runs.ndjson"]))

    def test_bad_runs_are_refused(self):
        for expected, kwargs in (("invalid task", dict(task="Fechamento!", result="ok")), ("invalid result", dict(task="fechamento", result="done")),
                                 ("'started_at' must be", dict(task="fechamento", result="ok", started_at="ontem")),
                                 ("last 24 hours", dict(task="fechamento", result="ok", started_at="2026-01-01T00:00:00Z"))):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.refused(knowledge.run_record, **kwargs))


class WorkNotes(KnowledgeCase):
    profile = "trabalho"

    def test_the_boundary_is_the_work_memory(self):
        self.assertEqual(knowledge.note_create("memory/trabalho/projetos/migracao.md", "x")["path"], "memory/trabalho/projetos/migracao.md")
        for path in ("memory/pessoal/projetos/x.md", "memory/conteudo/artigos/x.md"):
            with self.subTest(path=path), self.assertRaises(policy.PolicyError):
                knowledge.note_create(path, "x")
        self.assertTrue(knowledge.daily_log_append("Daily", "x")["path"].startswith("memory/trabalho/daily/"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
