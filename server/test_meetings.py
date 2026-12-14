#!/usr/bin/env python3
"""Tests for meeting ingestion: two identical deliveries before anything is stored.

Offline and self-contained: a temporary Git repository plays the work vault.
The content is synthetic, in the shape each source returns.
"""
from __future__ import annotations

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
import meetings  # noqa: E402
import policy  # noqa: E402
import versioning  # noqa: E402

DRIVE_ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdEF"
GEMINI_TITLE = "Weekly Plataforma - 2026/12/10 15:00 GMT-03:00 - Notes by Gemini"
GEMINI = (
    "# 📝 Notes\n\nDec 10, 2026\n\n## Weekly Plataforma\n\nInvited Ana Souza Bruno Lima\n\n"
    "### Summary\n\nO time decidiu adiar a migração para janeiro.\n\n"
    "### Details\n\n* **Migração:** Ana explicou o risco de fazer em dezembro.\n\n"
    "### Suggested next steps\n\n- [ ] Bruno revisa o plano.\n\n"
    "# 📖 Transcript\n\nDec 10, 2026\n\n## Weekly Plataforma - Transcript\n\n### 00:00:00\n\n"
    "**Ana Souza:** Bom dia, vamos começar.\n\n**Bruno Lima:** Bom dia.\n\n"
    "### Transcription ended after 00:31:10\n"
)
PAGE_ID = "b7054a258fc2f8e0f93f40155f81a3a9"
NOTION = (
    f'Here is the result of "fetch" for the Page with URL https://app.notion.com/p/{PAGE_ID} as of 2026-12-10T19:05:43.607Z:\n'
    f'<page url="https://app.notion.com/p/{PAGE_ID}" icon="icons/calendar_gray">\n'
    '<ancestor-path>\n<parent-data-source url="collection://b7f54a25" name="Minhas reuniões"/>\n</ancestor-path>\n'
    '<properties>\n{"Attendees":[],"Nome da reunião":"Ana / Bruno - alinhamento"}\n</properties>\n<content>\n'
    '<meeting-notes attendees="" view-url="x">\nAna / Bruno - alinhamento\n\n'
    "<meeting-notes-section-summary>\n### Tarefas\n\n- [ ] Revisar o plano de migração até sexta\n</meeting-notes-section-summary>\n"
    "<meeting-notes-section-notes>\n<p />\n</meeting-notes-section-notes>\n"
    "<meeting-notes-section-transcript>\nE aí, beleza?\n\nTudo certo, vamos ao plano.\n</meeting-notes-section-transcript>\n"
    "</meeting-notes>\n</content>\n</page>"
)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout.strip()


class MeetingCase(unittest.TestCase):
    profile = "trabalho"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name).resolve()
        self.vault, self.data = base / "vault", base / "data"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.vault)], check=True)
        (self.vault / "workspace").mkdir()
        (self.vault / "workspace" / "config.env").write_text(f"SECOND_BRAIN_PROFILE={self.profile}\n")
        (self.vault / ".gitattributes").write_text("_raw/** -text\n_normalized/** -text\n")
        versioning.commit(self.vault, ["workspace/config.env", ".gitattributes"], "chore: seed")
        self._env = dict(os.environ)
        os.environ.update(SECOND_BRAIN_ROOT=str(self.vault), SECOND_BRAIN_DATA_DIR=str(self.data))
        os.environ.pop("PERSONAL_OS_PUSH", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        self._tmp.cleanup()

    def gemini(self, content: str = GEMINI, **overrides) -> dict:
        args = dict(source="gemini", source_id=DRIVE_ID, title=GEMINI_TITLE, content=content,
                    created_at="2026-12-10T18:33:00Z", client="test-client 1.0")
        args.update(overrides)
        return meetings.ingest_meeting(**args)

    def notion(self, content: str = NOTION, **overrides) -> dict:
        args = dict(source="notion", source_id=PAGE_ID, title="Ana / Bruno - alinhamento", content=content,
                    created_at="2026-12-10T18:00:00.000Z", client="test-client 1.0")
        args.update(overrides)
        return meetings.ingest_meeting(**args)

    def refused(self, call, **overrides) -> str:
        with self.assertRaises(policy.PolicyError) as refusal:
            call(**overrides)
        return str(refusal.exception)

    def assert_vault_untouched(self):
        self.assertFalse((self.vault / "_raw").exists())
        self.assertFalse((self.vault / "_normalized").exists())
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        self.assertEqual(git(self.vault, "rev-list", "--count", "HEAD"), "1")


class TwoDeliveries(MeetingCase):
    def test_the_first_delivery_waits_outside_the_vault(self):
        answer = self.gemini()
        self.assertEqual(answer["state"], "awaiting_confirmation")
        self.assertEqual(answer["sha256"], hashlib.sha256(GEMINI.encode()).hexdigest())
        self.assert_vault_untouched()
        listing = meetings.awaiting()
        self.assertEqual(listing["awaiting_confirmation"], 1)
        self.assertEqual(listing["meetings"][0]["source_id"], DRIVE_ID)
        self.assertNotIn("content", listing["meetings"][0])

    def test_a_second_identical_delivery_stores_parses_and_commits(self):
        self.gemini()
        receipt = self.gemini()
        self.assertEqual((receipt["state"], receipt["duplicate"], receipt["date"]), ("stored", False, "2026-12-10"))
        self.assertEqual(receipt["path"], f"_raw/reunioes/2026-12-10_weekly-plataforma/gemini-{DRIVE_ID[-8:]}.md")
        self.assertEqual((self.vault / receipt["path"]).read_bytes(), GEMINI.encode())
        self.assertEqual(receipt["sha256"], hashlib.sha256(GEMINI.encode()).hexdigest())
        index = [json.loads(line) for line in (self.vault / "_normalized/reunioes/gemini/reunioes.ndjson").read_text().splitlines()]
        self.assertEqual((index[0]["drive_id"], index[0]["tem_transcricao"], index[0]["tem_resumo"]), (DRIVE_ID, True, True))
        self.assertEqual(index[0]["falantes"], ["Ana Souza", "Bruno Lima"])
        changed = git(self.vault, "show", "--name-only", "--format=", "HEAD").splitlines()
        self.assertIn(receipt["path"], changed)
        self.assertIn("_raw/manifest.ndjson", changed)
        self.assertTrue(all(p.startswith(("_raw/", "_normalized/reunioes/gemini/")) for p in changed), changed)
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        body = git(self.vault, "log", "-1", "--format=%B")
        self.assertTrue(body.startswith("feat(raw): ingest meeting from gemini (2026-12-10)"))
        for trailer in ("Engine-Tool: meeting_ingest", "Agent-Client: test-client 1.0", "Workspace: work"):
            self.assertIn(trailer, body)
        self.assertEqual(meetings.awaiting()["awaiting_confirmation"], 0)
        self.assertEqual(list((self.data / "tmp" / "gemini").iterdir()), [])

    def test_a_different_second_delivery_is_not_stored_and_says_where_it_diverges(self):
        self.gemini()
        retyped = GEMINI.replace("adiar a migração para janeiro", "adiar a migração para fevereiro")
        answer = self.gemini(retyped)
        self.assertEqual(answer["state"], "diverged")
        self.assertEqual(answer["difference"]["first_difference_at_character"], GEMINI.index("janeiro"))
        self.assertEqual(answer["difference"]["line"], GEMINI.count("\n", 0, GEMINI.index("janeiro")) + 1)
        self.assert_vault_untouched()
        # The retyped copy is now the one waiting: the original needs two deliveries again.
        self.assertEqual(self.gemini()["state"], "diverged")
        self.assertEqual(self.gemini()["state"], "stored")

    def test_a_cut_second_delivery_diverges(self):
        self.gemini()
        answer = self.gemini(GEMINI[:-40])
        self.assertEqual((answer["state"], answer["difference"]["this_length"]), ("diverged", len(GEMINI) - 40))
        self.assert_vault_untouched()

    def test_a_meeting_already_stored_returns_its_receipt_at_once(self):
        self.gemini()
        first = self.gemini()
        head = git(self.vault, "rev-parse", "HEAD")
        again = self.gemini()
        self.assertEqual((again["state"], again["duplicate"], again["id"], again["same_content"]), ("stored", True, first["id"], True))
        self.assertFalse(self.gemini(GEMINI + "edited later\n")["same_content"])
        self.assertEqual(git(self.vault, "rev-parse", "HEAD"), head)
        self.assertEqual(meetings.awaiting()["awaiting_confirmation"], 0)

    def test_notion_is_stored_after_two_identical_deliveries(self):
        self.assertEqual(self.notion()["state"], "awaiting_confirmation")
        self.assert_vault_untouched()
        receipt = self.notion(source_id=f"https://www.notion.so/Ana-Bruno-{PAGE_ID}")
        self.assertEqual((receipt["state"], receipt["source_id"], receipt["date"]), ("stored", PAGE_ID, "2026-12-10"))
        self.assertEqual(receipt["path"], f"_raw/reunioes/2026-12-10_ana-bruno-alinhamento/notion-{PAGE_ID[-8:]}.md")
        self.assertEqual((self.vault / receipt["path"]).read_bytes(), NOTION.encode())
        catalogue = json.loads((self.vault / "_normalized/reunioes/notion/catalogo.json").read_text())
        self.assertEqual([item["page_id"] for item in catalogue], [PAGE_ID])
        self.assertTrue((self.vault / "_normalized/reunioes/notion/reunioes.ndjson").is_file())
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        self.assertIn("Engine-Tool: meeting_ingest", git(self.vault, "log", "-1", "--format=%B"))
        self.assertEqual([p.name for p in (self.data / "tmp" / "notion-reunioes").iterdir()], [])
        self.assertTrue(self.notion()["duplicate"])

    def test_the_two_sources_of_the_same_meeting_do_not_collide(self):
        self.gemini(); self.gemini()
        self.notion(); second = self.notion()
        self.assertEqual(second["state"], "stored")
        self.assertEqual(len((self.vault / "_raw" / "manifest.ndjson").read_text().splitlines()), 2)


class Refusing(MeetingCase):
    def test_invalid_envelopes_are_refused_and_nothing_waits(self):
        cases = [
            ("unknown source", self.gemini, dict(source="zoom")),
            ("'title' is required", self.gemini, dict(title="  ")),
            ("'created_at' must be", self.gemini, dict(created_at="10/12/2026")),
            ("'edited_at' must be", self.gemini, dict(edited_at="ontem")),
            ("empty content", self.gemini, dict(content=" \n")),
            ("larger than", self.gemini, dict(content="x" * (meetings.MAX_BYTES + 1))),
            ("Google Drive file id", self.gemini, dict(source_id="../../etc")),
            ("Notion page id", self.notion, dict(source_id="not-an-id")),
            ("names another page", self.notion, dict(source_id="a" * 32)),
            ("names another page", self.notion, dict(content="resumo redigitado pelo agente, sem o retorno do fetch " * 6)),
            ("the fetch was cut", self.notion, dict(content=NOTION[:-12])),
            ("the fetch was cut", self.notion, dict(content=NOTION + "\n<lixo>")),
        ]
        for expected, call, overrides in cases:
            with self.subTest(expected=expected, overrides=list(overrides)):
                self.assertIn(expected, self.refused(call, **overrides))
        self.assert_vault_untouched()
        self.assertEqual(meetings.awaiting()["awaiting_confirmation"], 0)

    def test_content_carrying_a_credential_is_refused(self):
        secret = "-----BEGIN RSA " + "PRIVATE KEY-----"
        self.assertIn("credential", self.refused(self.gemini, content=GEMINI + secret))
        self.assertEqual(meetings.awaiting()["awaiting_confirmation"], 0)


class PersonalWorkspace(MeetingCase):
    profile = "pessoal"

    def test_meetings_do_not_enter_the_personal_workspace(self):
        self.assertIn("belong to the work workspace", self.refused(self.gemini))
        self.assert_vault_untouched()


if __name__ == "__main__":
    unittest.main(verbosity=2)
