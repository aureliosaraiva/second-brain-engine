#!/usr/bin/env python3
"""Tests for uploads, Slack releases and the finance collectors. Offline."""
from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import collectors  # noqa: E402
import policy  # noqa: E402
import uploads  # noqa: E402
from test_ingestion import PDF, IngestionCase, git  # noqa: E402

CHANNELS = ("Found 3 channels\n#payments-releases (C0AAA111BBB) - public_channel - 40 members - Not Archived\n"
            "#old-release-notes (C0CCC222DDD) - public_channel - 3 members - Archived\n"
            "#random (C0EEE333FFF) - public_channel - 9 members - Not Archived\n")
READ = ("Channel: #payments-releases (C0AAA111BBB)\n\n"
        "=== Message from Ana Souza <ana@example.com> (U0AAA111) at 2026-12-10 14:00:00 UTC ===\nMessage TS: 1797001200.000100\n"
        "payments-api v2.4.0\n- corrige arredondamento de juros\n\n"
        "=== Message from Bruno Lima (U0BBB222) at 2026-12-11 09:30:00 UTC ===\nMessage TS: 1797071400.000200\n"
        "payments-api v2.4.1\n- rollback do arredondamento\n")


class Case(IngestionCase):
    def refused(self, call, **kwargs) -> str:
        with self.assertRaises(policy.PolicyError) as refusal:
            call(**kwargs)
        return str(refusal.exception)


class Uploads(Case):
    def test_an_upload_is_stored_outside_the_vault_and_ingested_by_id(self):
        meta = uploads.save("Extrato Dezembro.pdf", PDF)
        self.assertEqual((meta["sha256"], meta["bytes"]), (hashlib.sha256(PDF).hexdigest(), len(PDF)))
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        receipt = self.statement(content_base64="", filename="", upload_id=meta["upload_id"])
        self.assertEqual((receipt["path"], receipt["sha256"], receipt["duplicate"]), ("_raw/financas/banco-exemplo/2026-11.pdf", meta["sha256"], False))
        self.assertEqual((self.vault / receipt["path"]).read_bytes(), PDF)
        self.assertIn("unknown upload id", self.refused(uploads.get, upload_id=meta["upload_id"]))

    def test_bad_uploads_and_ids_are_refused(self):
        for name, data in (("../x.pdf", b"x"), ("sem-extensao", b"x"), (".env", b"x"), ("ok.pdf", b"")):
            with self.subTest(name=name), self.assertRaises(policy.PolicyError):
                uploads.save(name, data)
        for upload_id in ("", "../../etc", "a" * 32):
            with self.subTest(upload_id=upload_id), self.assertRaises(policy.PolicyError):
                uploads.get(upload_id)
        meta = uploads.save("a.pdf", PDF)
        self.assertIn("alone", self.refused(self.statement, upload_id=meta["upload_id"]))


class Releases(Case):
    profile = "trabalho"

    def test_the_whole_flow_from_channels_to_stored_messages(self):
        self.assertEqual(collectors.release_capture_plan()["channels"], [])
        registered = collectors.release_channels_register(CHANNELS, client="test-client 1.0")
        self.assertEqual(registered["changed_files"], 1)
        catalogue = json.loads((self.vault / "state/trabalho/releases-canais.json").read_text())["canais"]
        self.assertEqual(sorted(catalogue), ["C0AAA111BBB", "C0CCC222DDD"])  # #random is not a release channel
        plan = collectors.release_capture_plan()["channels"]
        self.assertEqual([c["name"] for c in plan], ["old-release-notes", "payments-releases"])
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")

        first = collectors.release_messages_ingest("C0AAA111BBB", READ)
        self.assertEqual(first["state"], "awaiting_confirmation")
        self.assertFalse((self.vault / "_raw").exists())
        self.assertEqual(collectors.release_messages_ingest("C0AAA111BBB", READ.replace("v2.4.1", "v2.4.2"))["state"], "diverged")
        self.assertEqual(collectors.release_messages_ingest("C0AAA111BBB", READ)["state"], "diverged")
        stored = collectors.release_messages_ingest("C0AAA111BBB", READ, client="test-client 1.0")
        self.assertEqual((stored["state"], stored["new_messages"], stored["channel"]), ("stored", 2, "payments-releases"))
        lines = [json.loads(l) for l in (self.vault / "_raw/releases/payments-releases.ndjson").read_text().splitlines()]
        self.assertEqual([(l["ts"], l["autor"]) for l in lines], [("1797001200.000100", "Ana Souza"), ("1797071400.000200", "Bruno Lima")])
        self.assertIn("corrige arredondamento de juros", lines[0]["texto"])
        changed = git(self.vault, "show", "--name-only", "--format=", "HEAD").splitlines()
        self.assertIn("_raw/releases/payments-releases.ndjson", changed)
        self.assertTrue(all(p.startswith(("_raw/releases/", "_normalized/releases/", "memory/trabalho/releases/", "state/trabalho/releases-canais.json")) for p in changed), changed)
        self.assertIn("Engine-Tool: release_messages_ingest", git(self.vault, "log", "-1", "--format=%B"))
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        next_plan = {c["name"]: c["oldest"] for c in collectors.release_capture_plan()["channels"]}
        self.assertEqual(next_plan["payments-releases"], "1797071400.000200")

    def test_bad_deliveries_are_refused(self):
        collectors.release_channels_register(CHANNELS)
        for expected, kwargs in (("invalid channel_id", dict(channel_id="x", content=READ)), ("not in the release catalogue", dict(channel_id="C0EEE333FFF", content=READ.replace("C0AAA111BBB", "C0EEE333FFF"))),
                                 ("another channel", dict(channel_id="C0CCC222DDD", content=READ)), ("detailed format", dict(channel_id="C0AAA111BBB", content=READ.replace("Message TS:", "TS"))),
                                 ("empty", dict(channel_id="C0AAA111BBB", content=" "))):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.refused(collectors.release_messages_ingest, **kwargs))
        self.assertIn("no channel line", self.refused(collectors.release_channels_register, content="resumo: achei dois canais"))
        self.assertIn("personal workspace", self.refused(collectors.finance_pending, source="nubank", messages=[{"id": "abc123"}]))


class Finance(Case):
    def test_pending_says_which_tickets_to_download(self):
        answer = collectors.finance_pending("mercadona", [
            {"id": "1a1539045d77e86d", "subject": "20261019 Mercadona 86,10 €", "sender": "ticket_digital@mail.mercadona.com", "date": "2026-10-19"},
            {"id": "1a1539045d77e86e", "subject": "20261020 Mercadona 12,00 €"}])
        self.assertEqual([(m["message_id"], m["attachment_index"]) for m in answer["to_download"]], [("1a1539045d77e86d", "0"), ("1a1539045d77e86e", "0")])
        self.assertIn("86,10", answer["to_download"][0]["subject"])
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")

    def test_a_file_the_collector_does_not_recognize_stores_nothing(self):
        meta = uploads.save("qualquer-coisa.pdf", PDF)
        answer = collectors.finance_collect("mercadona", [{"upload_id": meta["upload_id"], "message_id": "1a1539045d77e86d"}])
        self.assertEqual((answer["changed_files"], answer["commit"]), (0, ""))
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        self.assertIn("unknown upload id", self.refused(uploads.get, upload_id=meta["upload_id"]))

    def test_bad_requests_are_refused(self):
        meta = uploads.save("NU_123_01NOV2026_30NOV2026.csv", b"Data,Valor\n")
        for expected, call, kwargs in (
                ("unknown source", collectors.finance_collect, dict(source="itau", attachments=[{}])),
                ("unknown upload id", collectors.finance_collect, dict(source="nubank", attachments=[{"upload_id": "f" * 32, "message_id": "abc123"}])),
                ("'message_id' is required", collectors.finance_collect, dict(source="nubank", attachments=[{"upload_id": meta["upload_id"]}])),
                ("the download was cut", collectors.finance_collect, dict(source="nubank", attachments=[{"upload_id": meta["upload_id"], "message_id": "abc123", "declared_bytes": 999}])),
                ("give the messages", collectors.finance_pending, dict(source="nubank", messages=[])),
                ("valid 'id'", collectors.finance_pending, dict(source="nubank", messages=[{"id": "../x"}])),
                ("unknown source", collectors.finance_pending, dict(source="wise", messages=[{"id": "abc123"}]))):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.refused(call, **kwargs))


class FinanceInWork(Case):
    profile = "trabalho"

    def test_finance_does_not_exist_in_the_work_workspace(self):
        self.assertIn("personal workspace", self.refused(collectors.finance_collect, source="nubank", attachments=[{}]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
