#!/usr/bin/env python3
"""Tests for document ingestion through the engine.

Offline and self-contained: a temporary Git repository plays the vault and a
bare one plays the remote. Each test gets a fresh vault of the profile it needs.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE / "compat" / ".claude" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ingestion  # noqa: E402
import policy  # noqa: E402
import versioning  # noqa: E402

PDF = b"%PDF-1.4\n" + bytes(range(256)) * 4  # binary, not valid UTF-8


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout.strip()


class IngestionCase(unittest.TestCase):
    profile = "pessoal"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name).resolve()
        self.remote, self.vault, self.data = base / "remote.git", base / "vault", base / "data"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.vault)], check=True)
        git(self.vault, "remote", "add", "origin", str(self.remote))
        (self.vault / "workspace").mkdir()
        (self.vault / "workspace" / "config.env").write_text(f"SECOND_BRAIN_PROFILE={self.profile}\n")
        versioning.commit(self.vault, ["workspace/config.env"], "chore: seed")
        self._env = dict(os.environ)
        os.environ.update(SECOND_BRAIN_ROOT=str(self.vault), SECOND_BRAIN_DATA_DIR=str(self.data), PERSONAL_OS_PUSH="1")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        self._tmp.cleanup()

    def statement(self, data: bytes = PDF, **overrides) -> dict:
        args = dict(filename="Extrato Dezembro.PDF", kind="account-statement", source="Banco Exemplo",
                    content_base64=base64.b64encode(data).decode(), period="2026-11", client="test-client 1.0")
        args.update(overrides)
        return ingestion.ingest_document(**args)

    def refused(self, **overrides) -> str:
        with self.assertRaises(policy.PolicyError) as refusal:
            self.statement(**overrides)
        return str(refusal.exception)

    def assert_nothing_stored(self):
        self.assertFalse((self.vault / "_raw").exists())
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        self.assertEqual(git(self.vault, "rev-list", "--count", "HEAD"), "1")


class Storing(IngestionCase):
    def test_the_document_is_stored_unchanged_registered_committed_and_pushed(self):
        receipt = self.statement()
        self.assertEqual(receipt["path"], "_raw/financas/banco-exemplo/2026-11.pdf")
        self.assertEqual((receipt["id"], receipt["kind"], receipt["source"]), ("fin-2026-11-banco-exemplo", "account-statement", "banco-exemplo"))
        self.assertEqual((self.vault / receipt["path"]).read_bytes(), PDF)
        self.assertEqual(receipt["sha256"], hashlib.sha256(PDF).hexdigest())
        self.assertEqual((receipt["bytes"], receipt["duplicate"], receipt["push"]), (len(PDF), False, "pushed"))
        event = json.loads((self.vault / "_raw" / "manifest.ndjson").read_text().splitlines()[-1])
        self.assertEqual((event["evento"], event["sha256"], event["nome_original"]), ("ingestao", receipt["sha256"], "Extrato Dezembro.PDF"))
        self.assertEqual(sorted(git(self.vault, "show", "--name-only", "--format=", "HEAD").splitlines()),
                         ["_raw/financas/banco-exemplo/2026-11.pdf", "_raw/manifest.ndjson"])
        self.assertEqual(git(self.vault, "rev-parse", "--short", "HEAD"), receipt["commit"])
        self.assertEqual(git(self.remote, "rev-parse", "main"), git(self.vault, "rev-parse", "HEAD"))
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")

    def test_the_commit_says_it_came_from_an_agent_session(self):
        self.statement()
        body = git(self.vault, "log", "-1", "--format=%B")
        for trailer in ("Agentic-Session: yes", "Agent-Client: test-client 1.0", "Engine-Tool: document_ingest", "Workspace: personal", "AI-Assisted: yes"):
            self.assertIn(trailer, body)
        self.assertTrue(body.startswith("feat(raw): ingest account-statement from banco-exemplo"))

    def test_the_committed_bytes_are_the_original_even_with_crlf(self):
        data = b"Date;Amount\r\n2026-11-02;10,00\r\n"
        receipt = self.statement(data, filename="extrato.csv")
        self.assertEqual(subprocess.run(["git", "-C", str(self.vault), "show", f"HEAD:{receipt['path']}"], capture_output=True, check=True).stdout, data)

    def test_plain_text_can_be_given_as_text(self):
        receipt = self.statement(content_base64="", text="linha um\nlinha dois\n", filename="notas.txt", kind="document", period="", slug="Casa Nova")
        self.assertEqual(receipt["path"], "_raw/documentos/casa-nova/notas.txt")
        self.assertEqual((self.vault / receipt["path"]).read_text(), "linha um\nlinha dois\n")

    def test_the_same_content_twice_returns_the_first_receipt_and_writes_nothing(self):
        first = self.statement()
        head = git(self.vault, "rev-parse", "HEAD")
        again = self.statement(filename="outro-nome.pdf", period="2026-12")
        self.assertEqual((again["duplicate"], again["id"], again["path"], again["commit"]), (True, first["id"], first["path"], ""))
        self.assertEqual(git(self.vault, "rev-parse", "HEAD"), head)
        self.assertEqual(len((self.vault / "_raw" / "manifest.ndjson").read_text().splitlines()), 1)

    def test_a_different_document_for_the_same_period_does_not_overwrite(self):
        first = self.statement()
        second = self.statement(PDF + b"second")
        self.assertNotEqual(first["path"], second["path"])
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual((self.vault / first["path"]).read_bytes(), PDF)

    def test_the_staging_copy_is_removed(self):
        self.statement()
        self.assertEqual(list((self.data / "staging").iterdir()), [])

    def test_pending_lists_what_was_not_distilled(self):
        self.assertEqual(ingestion.pending(), {"pending": 0, "showing": 0, "documents": []})
        receipt = self.statement()
        self.statement(PDF + b"second")
        listing = ingestion.pending(limit=1)
        self.assertEqual((listing["pending"], listing["showing"]), (2, 1))
        self.assertEqual(listing["documents"][0]["id"], receipt["id"])
        self.assertNotIn("content", json.dumps(listing))


class Refusing(IngestionCase):
    def test_a_declared_hash_that_does_not_match_stores_nothing(self):
        self.assertIn("does not match the declared sha256", self.refused(sha256="0" * 64))
        self.assert_nothing_stored()

    def test_a_matching_declared_hash_is_accepted(self):
        self.assertFalse(self.statement(sha256=hashlib.sha256(PDF).hexdigest().upper())["duplicate"])

    def test_cut_base64_is_refused(self):
        self.assertIn("not valid base64", self.refused(content_base64=base64.b64encode(PDF).decode()[:-3]))
        self.assert_nothing_stored()

    def test_invalid_envelopes_are_refused(self):
        cases = {
            "unknown kind": dict(kind="invoice"),
            "invalid filename": dict(filename="../../memory/SOUL.md"),
            "invalid filename ": dict(filename="sem-extensao"),
            "invalid filename  ": dict(filename=".env"),
            "'source' is required": dict(source="!!!"),
            "at most 60": dict(source="x" * 61),
            "invalid period": dict(period="2026-13"),
            "needs 'period'": dict(period=""),
            "invalid date": dict(date="14/12/2026"),
            "invalid sha256": dict(sha256="abc"),
            "exactly one of": dict(text="also text"),
            "exactly one of ": dict(content_base64=""),
            "limit is": dict(content_base64=base64.b64encode(b"x" * (ingestion.MAX_BYTES + 1)).decode()),
        }
        for expected, overrides in cases.items():
            with self.subTest(expected=expected):
                self.assertIn(expected.strip(), self.refused(**overrides))
        self.assert_nothing_stored()

    def test_a_document_carrying_a_credential_is_refused(self):
        secret = "-----BEGIN RSA " + "PRIVATE KEY-----\nabc\n"
        self.assertIn("credential (private key block)", self.refused(content_base64="", text=secret, filename="chave.txt"))
        self.assert_nothing_stored()

    def test_meeting_documents_do_not_enter_the_personal_workspace(self):
        self.assertIn("belong to the work workspace", self.refused(kind="meeting-transcript", date="2026-12-11"))
        self.assert_nothing_stored()

    def test_purchase_tickets_need_a_date(self):
        self.assertIn("needs 'date'", self.refused(kind="purchase-ticket", period=""))
        receipt = self.statement(kind="purchase-ticket", period="", date="2026-12-03", source="Mercado", filename="ticket.pdf")
        self.assertEqual(receipt["path"], "_raw/financas/mercado/2026-12/2026-12-03_mercado.pdf")


class WorkWorkspace(IngestionCase):
    profile = "trabalho"

    def test_finance_documents_do_not_enter_the_work_workspace(self):
        self.assertIn("belong to the personal workspace", self.refused())
        self.assert_nothing_stored()

    def test_a_meeting_transcript_is_filed_by_date(self):
        receipt = self.statement(content_base64="", text="Fulano: bom dia.\n", filename="transcript.txt",
                                 kind="meeting-transcript", period="", date="2026-12-11", source="notion", slug="Weekly Plataforma")
        self.assertEqual(receipt["path"], "_raw/reunioes/2026-12-11_weekly-plataforma/transcript.txt")
        self.assertIn("Workspace: work", git(self.vault, "log", "-1", "--format=%B"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
