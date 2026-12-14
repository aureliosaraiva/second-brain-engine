#!/usr/bin/env python3
"""Tests for tasks, the ledger hand-off and the owner notification. Offline: nothing here reaches a network."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import effects  # noqa: E402
import policy  # noqa: E402
import uploads  # noqa: E402
import versioning  # noqa: E402
from test_ingestion import PDF, IngestionCase, git  # noqa: E402


class Case(IngestionCase):
    def setUp(self):
        super().setUp()
        config = self.vault / "workspace" / "config.env"
        config.write_text(config.read_text() + "SECOND_BRAIN_TASKS_REPO=example/tasks\nSECOND_BRAIN_LEDGER_ID=sheet123\n")
        versioning.commit(self.vault, ["workspace/config.env"], "chore: config")
        os.environ.pop("TELEGRAM_BOT", None)
        os.environ.pop("TELEGRAM_CHAT_ID", None)

    def refused(self, call, *args, **kwargs) -> str:
        with self.assertRaises(policy.PolicyError) as refusal:
            call(*args, **kwargs)
        return str(refusal.exception)


class Tasks(Case):
    def draft(self, **overrides) -> dict:
        fields = dict(title="Renovar o seguro da casa", area="pessoal", kind="tarefa", status="Próximas", priority="P1", due="2027-01-15")
        fields.update(overrides)
        return effects.task_draft(**fields)

    def test_a_draft_is_the_issue_to_create_with_the_field_block(self):
        draft = self.draft(origin="briefing", context="A apólice vence em janeiro.", expected="Renovar ou trocar de seguradora.", links=["https://example.com/apolice"])
        self.assertEqual((draft["repository"], draft["title"], draft["labels"]), ("example/tasks", "Renovar o seguro da casa", ["area:pessoal", "tipo:tarefa"]))
        self.assertIn("## Contexto\n\nA apólice vence em janeiro.", draft["body"])
        self.assertIn("## O que se espera de você", draft["body"])
        self.assertTrue(draft["body"].rstrip().endswith("-->"))
        block = json.loads(draft["body"].split("<!-- sb:campos ", 1)[1].rsplit(" -->", 1)[0])
        self.assertEqual(block, {"Área": "Pessoal", "Status": "Próximas", "Prioridade": "P1", "Prazo": "2027-01-15", "Origem": "briefing"})
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")

    def test_bad_drafts_are_refused(self):
        for expected, overrides in (("is not an area", dict(area="casa")), ("is not a kind", dict(kind="epic")), ("'title' is required", dict(title=" ")),
                                    ("não é opção", dict(priority="P9")), ("needs 'context'", dict(origin="jira:ABC-1")),
                                    ("needs 'format'", dict(area="conteudo")), ("is not a marker", dict(markers=["urgente"]))):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.refused(self.draft, **overrides))
        self.assertEqual(self.draft(area="conteudo", format="post")["labels"], ["area:conteudo", "tipo:tarefa", "formato:post"])
        self.assertEqual(self.draft(kind="ideia", origin="conversa", priority="", due="")["labels"], ["area:pessoal", "tipo:ideia"])

    def test_an_update_changes_only_the_block(self):
        body = self.draft()["body"]
        updated = effects.task_update_draft(body, {"status": "Concluído", "due": ""})
        self.assertEqual((updated["fields"], updated["close_issue"]), ({"Área": "Pessoal", "Status": "Concluído", "Prioridade": "P1"}, True))
        self.assertEqual(updated["body"].count("<!-- sb:campos"), 1)
        self.assertFalse(effects.task_update_draft("texto sem bloco", {"priority": "P0"})["close_issue"])
        self.assertIn("is not a field", self.refused(effects.task_update_draft, body, {"owner": "x"}))
        self.assertIn("give 'changes'", self.refused(effects.task_update_draft, body, {}))

    def test_the_board_is_rebuilt_from_the_issues_and_committed(self):
        issues = [
            {"number": 12, "title": "Renovar o seguro da casa", "state": "open", "html_url": "https://github.com/example/tasks/issues/12",
             "labels": ["area:pessoal", {"name": "tipo:tarefa"}], "body": self.draft(priority="P0")["body"], "created_at": "2026-12-01T10:00:00Z"},
            {"number": 13, "title": "Ler o relatório", "state": "open", "html_url": "https://github.com/example/tasks/issues/13", "labels": ["area:creditas"], "body": ""},
        ]
        result = effects.tasks_board_refresh(issues, client="test-client 1.0")
        self.assertEqual((result["path"], result["open"]), ("memory/tarefas.md", 2))
        board = (self.vault / "memory/tarefas.md").read_text(encoding="utf-8")
        self.assertIn("Renovar o seguro da casa", board)
        self.assertRegex(board, r"(?m)^atualizado: ")
        self.assertEqual(git(self.vault, "show", "--name-only", "--format=", "HEAD"), "memory/tarefas.md")
        self.assertIn("Engine-Tool: tasks_board_refresh", git(self.vault, "log", "-1", "--format=%B"))
        import domain
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        self.assertIn("each issue needs", self.refused(effects.tasks_board_refresh, [{"title": "sem número"}]))


class Ledger(Case):
    def test_the_queue_starts_empty_and_nothing_touches_the_vault(self):
        outbox = effects.ledger_outbox()
        self.assertEqual((outbox["spreadsheet_id"], outbox["writes"], outbox["next"]), ("sheet123", [], "the queue is empty."))
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        self.assertFalse((self.vault / ".claude").exists())

    def test_a_file_that_is_not_a_spreadsheet_is_not_a_snapshot(self):
        meta = uploads.save("ledger.xlsx", PDF)
        answer = effects.ledger_snapshot_load(meta["upload_id"], after_write=True)
        self.assertNotEqual(answer["exit_code"], 0)
        self.assertFalse(answer["verified"])
        self.assertIn("unknown upload id", self.refused(uploads.get, meta["upload_id"]))

    def test_bad_requests_are_refused(self):
        self.assertIn("unknown source", self.refused(effects.ledger_queue, "itau"))
        self.assertIn("unknown upload id", self.refused(effects.ledger_snapshot_load, "f" * 32))
        self.assertIn("unknown source", self.refused(effects.finance_summary, "wise"))


class LedgerInWork(Case):
    profile = "trabalho"

    def test_the_ledger_does_not_exist_in_the_work_workspace(self):
        for call, args in ((effects.ledger_outbox, ()), (effects.ledger_queue, ("nubank",)), (effects.finance_summary, ("nubank",))):
            with self.subTest(call=call.__name__):
                self.assertIn("personal workspace", self.refused(call, *args))


class Notification(Case):
    def test_without_a_token_nothing_is_sent(self):
        self.assertEqual(effects.notify_owner("Finanças: 2 tickets novos."), "refused: notifications are not configured: this server has no bot token in its environment.")

    def test_the_preview_formats_without_sending(self):
        preview = effects.notify_preview("## Finanças\n- 2 tickets novos\n- **nubank** em dia", title="💶 Finanças")
        self.assertIn("<b>", preview)
        self.assertIn("• 2 tickets novos", preview)

    def test_bad_messages_are_refused(self):
        os.environ["TELEGRAM_BOT"] = "not-a-real-token"  # the message is refused before any attempt to send
        secret = "gh" + "p_" + "a1" * 18
        for expected, text in (("empty message", " "), ("the limit is", "x" * 3501), ("credential", f"token {secret}")):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.refused(effects.notify_owner, text))

    def test_the_tool_has_no_recipient_and_is_the_only_external_one(self):
        import inspect
        self.assertEqual(list(inspect.signature(effects.notify_owner).parameters), ["text", "title", "silent"])
        self.assertEqual(list(policy.EXTERNAL_RULES), ["notify_owner"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
