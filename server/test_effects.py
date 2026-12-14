#!/usr/bin/env python3
"""Tests for the ledger hand-off and the owner notification. Offline: nothing here reaches a network."""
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
        self.assertEqual(sorted(policy.EXTERNAL_RULES), ["notify_link_confirm", "notify_owner"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
