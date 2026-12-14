#!/usr/bin/env python3
"""Tests for the graph, reports, triage state, chat linking and the root memory files. Offline."""
from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import extras  # noqa: E402
import knowledge  # noqa: E402
import policy  # noqa: E402
import telegram_link  # noqa: E402
import versioning  # noqa: E402
from test_ingestion import IngestionCase, git  # noqa: E402


class Case(IngestionCase):
    def setUp(self):
        super().setUp()
        memory = self.vault / "memory"
        (memory / self.profile / "projetos").mkdir(parents=True)
        for name in ("SOUL", "MEMORY", "USER", "HABITS"):
            (memory / f"{name}.md").write_text(f"# {name}\n\n## Hábitos\n\n- dormir cedo\n")
        (memory / self.profile / "projetos" / "casa.md").write_text("---\ntype: projeto\n---\n# Casa\n\nVer [[seguro]].\n")
        (memory / self.profile / "projetos" / "seguro.md").write_text("---\ntype: projeto\n---\n# Seguro\n")
        (memory / self.profile / "HEARTBEAT.md").write_text("# Regras\n\nVer `memory/" + self.profile + "/projetos/casa.md`.\n")
        (memory / self.profile / "projetos" / "solta.md").write_text("# Solta\n\nVer `memory/" + self.profile + "/projetos/casa.md`.\n")
        versioning.commit(self.vault, ["memory"], "chore: content")
        os.environ.pop("TELEGRAM_BOT", None)

    def refused(self, call, *args, **kwargs) -> str:
        with self.assertRaises(policy.PolicyError) as refusal:
            call(*args, **kwargs)
        return str(refusal.exception)


class RootFiles(Case):
    def test_the_workspace_copy_of_the_root_files_can_be_edited_but_not_the_identity(self):
        for name in ("MEMORY", "USER", "HABITS"):
            result = knowledge.note_edit(f"memory/{name}.md", "- dormir cedo\n- treinar 3x", old_text="- dormir cedo")
            self.assertEqual(result["change"], "replaced one passage")
        self.assertIn("treinar 3x", (self.vault / "memory/HABITS.md").read_text())
        with self.assertRaises(policy.PolicyError):
            knowledge.note_edit("memory/SOUL.md", "x")
        with self.assertRaises(policy.PolicyError):
            knowledge.note_create("memory/MEMORY.md", "x")
        self.assertEqual((self.vault / "memory/SOUL.md").read_text(), "# SOUL\n\n## Hábitos\n\n- dormir cedo\n")


class Triage(Case):
    def test_filter_then_mark_then_nothing_is_new(self):
        self.assertEqual(extras.triage_state("gmail_pessoal")["cursor"], None)
        self.assertEqual(extras.triage_filter("gmail_pessoal", ["m1", "m2", "m1"])["new"], ["m1", "m2"])
        marked = extras.triage_mark("gmail_pessoal", ["m1", "m2"], cursor="2026-12-14T10:00:00Z", client="test-client 1.0")
        self.assertEqual((marked["marked"], marked["cursor"], marked["handled_items"]), (2, "2026-12-14T10:00:00Z", 2))
        again = extras.triage_filter("gmail_pessoal", ["m2", "m3"])
        self.assertEqual((again["new"], again["already_handled"]), (["m3"], 1))
        self.assertEqual(extras.triage_filter("calendar", ["m1"])["new"], ["m1"])  # each source has its own set
        state = extras.triage_state("gmail_pessoal")
        self.assertEqual((state["cursor"], state["handled_items"]), ("2026-12-14T10:00:00Z", 2))
        self.assertEqual(git(self.vault, "show", "--name-only", "--format=", "HEAD"), "state/pessoal/ciclo.json")
        self.assertIn("Engine-Tool: triage_mark", git(self.vault, "log", "-1", "--format=%B"))

    def test_the_state_file_keeps_its_other_content_and_format_and_forgets_old_items(self):
        path = self.vault / "state/pessoal/ciclo.json"
        path.parent.mkdir(parents=True)
        old = (datetime.now(extras.HOME).date() - timedelta(days=120)).isoformat()
        original = {"schema_version": 1, "profile": "pessoal", "last_checked": {"calendar": "x", "reunioes_gemini": "2026-12-01T00:00:00Z"},
                    "seen": {"gmail_pessoal": {"antigo": old, "recente": "2026-12-10"}}, "buckets": {"é": 1}}
        path.write_text(json.dumps(original, ensure_ascii=False, indent=2), encoding="utf-8")
        extras.triage_mark("gmail_pessoal", ["novo"], cursor="c1")
        state = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(sorted(state["seen"]["gmail_pessoal"]), ["novo", "recente"])
        self.assertEqual(state["last_checked"], {"calendar": "x", "reunioes_gemini": "2026-12-01T00:00:00Z", "gmail_pessoal": "c1"})
        self.assertEqual(state["buckets"], {"é": 1})
        self.assertEqual(path.read_text(encoding="utf-8"), json.dumps(state, ensure_ascii=False, indent=2))

    def test_bad_requests_are_refused(self):
        for expected, call, args in (("invalid source", extras.triage_state, ("Gmail!",)), ("belong to the meeting capture", extras.triage_mark, ("reunioes_gemini", ["x"])),
                                     ("invalid item id", extras.triage_filter, ("slack", ["tem espaço"])), ("as a list", extras.triage_filter, ("slack", "m1")),
                                     ("at most 80", extras.triage_mark, ("slack", ["m1"], "x" * 81))):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.refused(call, *args))
        self.assertFalse((self.vault / "state").exists())


class Graph(Case):
    def test_the_graph_is_measured_without_writing(self):
        status = json.loads(extras.graph_status())
        self.assertGreaterEqual(status["nos"], 3)
        self.assertIn("orfaos", status)
        self.assertIn("casa", extras.graph_vocabulary())
        self.assertNotIn("failed", extras.graph_orphans())
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        self.assertFalse((self.vault / "state").exists())

    def test_linking_paths_previews_first_and_commits_when_applied(self):
        preview = extras.graph_change("graph_link_paths", apply=False, client="t")
        self.assertEqual((preview["applied"], git(self.vault, "status", "--porcelain")), (False, ""))
        applied = extras.graph_change("graph_link_paths", apply=True, client="test-client 1.0")
        self.assertEqual(applied["files"], ["memory/pessoal/projetos/solta.md"])
        self.assertIn("[[casa]]", (self.vault / "memory/pessoal/projetos/solta.md").read_text())
        self.assertNotIn("[[casa]]", (self.vault / "memory/pessoal/HEARTBEAT.md").read_text())  # rules files are left as they are
        self.assertIn("Engine-Tool: graph_link_paths", git(self.vault, "log", "-1", "--format=%B"))
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")

    def test_bad_names_are_refused(self):
        self.assertIn("invalid note name", self.refused(extras.graph_suggest, "../../etc/passwd"))
        self.assertIn("invalid type", self.refused(extras.graph_vocabulary, "x; ls"))


class Reports(Case):
    def test_reports_are_personal_and_named(self):
        self.assertIn("unknown report", self.refused(extras.report_generate, "taxes"))

    def test_a_report_with_no_data_fails_without_leaving_files(self):
        with self.assertRaises(RuntimeError):
            extras.report_generate("finance")
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")


class ReportsInWork(Case):
    profile = "trabalho"

    def test_reports_do_not_exist_in_the_work_workspace(self):
        self.assertIn("personal workspace", self.refused(extras.report_generate, "finance"))


class Linking(Case):
    UPDATES = [
        {"message": {"text": "12345678", "chat": {"id": 111, "type": "private", "username": "dono"}}},
        {"message": {"text": "12345678", "chat": {"id": -500, "type": "group", "title": "grupo"}}},
        {"message": {"text": "oi 12345678", "chat": {"id": 222, "type": "private", "username": "outro"}}},
        {"edited_message": {"text": "99999999", "chat": {"id": 333, "type": "private", "first_name": "Terceiro"}}},
    ]

    def test_only_the_private_chat_that_sent_exactly_the_code_is_picked(self):
        self.assertEqual(telegram_link.pick_chat(self.UPDATES, "12345678"), {"chat_id": "111", "user": "dono"})
        self.assertEqual(telegram_link.pick_chat(self.UPDATES, "99999999"), {"chat_id": "333", "user": "Terceiro"})
        self.assertIn("no private chat", telegram_link.pick_chat(self.UPDATES, "00000000")["error"])
        both = self.UPDATES + [{"message": {"text": "12345678", "chat": {"id": 444, "type": "private"}}}]
        self.assertIn("more than one chat", telegram_link.pick_chat(both, "12345678")["error"])

    def test_without_a_token_or_a_pairing_nothing_happens(self):
        self.assertIn("not configured", self.refused(extras.notify_link_begin))
        self.assertEqual(extras.notify_link_confirm(), "refused: no pairing in progress. Start with notify_link_begin.")

    def test_a_code_is_eight_digits_and_expires(self):
        os.environ["TELEGRAM_BOT"] = "not-a-real-token"  # no request is made before the expiry check
        begun = extras.notify_link_begin()
        self.assertRegex(begun["code"], r"^\d{8}$")
        self.assertNotEqual(begun["code"], extras.notify_link_begin()["code"])
        path = self.data / "notify-link.json"
        pairing = json.loads(path.read_text())
        path.write_text(json.dumps({**pairing, "expires": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()}))
        self.assertEqual(extras.notify_link_confirm(), "refused: the code expired. Start again with notify_link_begin.")
        self.assertFalse(path.exists())
        self.assertFalse((self.vault / "state").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
