#!/usr/bin/env python3
"""Tests for the meeting capture cursor. Offline, on a temporary work vault."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture  # noqa: E402
import meetings  # noqa: E402
import policy  # noqa: E402
import versioning  # noqa: E402
from test_meetings import DRIVE_ID, GEMINI, GEMINI_TITLE, NOTION, PAGE_ID, MeetingCase, git  # noqa: E402

OTHER_ID = DRIVE_ID[:-4] + "ZZZZ"
LISTED = {"source_id": DRIVE_ID, "title": GEMINI_TITLE, "created_at": "2026-12-10T18:33:00Z"}
OTHER = {"source_id": OTHER_ID, "title": "Daily - 2026/12/11 10:00 GMT-03:00 - Notes by Gemini", "created_at": "2026-12-11T13:20:00Z"}


class CaptureCase(MeetingCase):
    def setUp(self):
        super().setUp()
        state = self.vault / "state" / "trabalho" / "ciclo.json"
        state.parent.mkdir(parents=True)
        self.original = {"schema_version": 1, "profile": "trabalho", "last_run": "2026-12-11T18:39:28Z",
                         "last_checked": {"slack": "1797014368.000000", "reunioes_gemini": "2026-12-09T04:00:00Z", "reunioes_notion": "2026-12-09T05:00:00Z"},
                         "seen": {"calendar": {"é": "2026-11-23"}}}
        state.write_text(json.dumps(self.original, ensure_ascii=False, indent=2), encoding="utf-8")
        versioning.commit(self.vault, ["state/trabalho/ciclo.json"], "chore: state")
        self.state = state

    def store(self, source_id=DRIVE_ID, title=GEMINI_TITLE, content=GEMINI):
        self.gemini(content, source_id=source_id, title=title)
        return self.gemini(content, source_id=source_id, title=title)

    def refused(self, call, **kwargs) -> str:
        with self.assertRaises(policy.PolicyError) as refusal:
            call(**kwargs)
        return str(refusal.exception)


class Cursor(CaptureCase):
    def test_begin_says_since_when_to_search_with_an_hour_of_margin(self):
        opened = capture.begin("gemini")
        self.assertEqual((opened["checkpoint"], opened["search_since"]), ("2026-12-09T04:00:00Z", "2026-12-09T03:00:00Z"))
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")

    def test_without_a_checkpoint_the_window_is_a_week(self):
        self.state.write_text(json.dumps({"last_checked": {}}), encoding="utf-8")
        opened = capture.begin("gemini")
        self.assertIsNone(opened["checkpoint"])
        window = datetime.fromisoformat(opened["started_at"].replace("Z", "+00:00")) - datetime.fromisoformat(opened["search_since"].replace("Z", "+00:00"))
        self.assertEqual(window, timedelta(days=7))

    def test_candidates_says_what_is_missing_oldest_first(self):
        self.store()
        capture.begin("gemini")
        status = capture.candidates("gemini", [OTHER, LISTED, LISTED])
        self.assertEqual((status["listed"], status["stored"], status["deferred_to_next_capture"]), (2, 1, 0))
        self.assertEqual([(c["source_id"], c["state"]) for c in status["to_ingest"]], [(OTHER_ID, "missing")])
        self.gemini(GEMINI + "x", source_id=OTHER_ID, title=OTHER["title"])
        self.assertEqual(capture.candidates("gemini", [OTHER, LISTED])["to_ingest"][0]["state"], "awaiting_confirmation")

    def test_finish_is_refused_while_a_listed_meeting_is_not_stored(self):
        capture.begin("gemini")
        capture.candidates("gemini", [LISTED])
        self.gemini()  # delivered once only
        head = git(self.vault, "rev-parse", "HEAD")
        self.assertIn("not stored yet, so the checkpoint stays", self.refused(capture.finish, source="gemini"))
        self.assertEqual(capture.checkpoint("gemini"), "2026-12-09T04:00:00Z")
        self.assertEqual(git(self.vault, "rev-parse", "HEAD"), head)

    def test_finish_advances_the_checkpoint_regenerates_the_index_and_commits(self):
        opened = capture.begin("gemini")
        capture.candidates("gemini", [LISTED])
        self.store()
        result = capture.finish("gemini", client="test-client 1.0")
        self.assertEqual((result["checkpoint"], result["previous_checkpoint"], result["stored"], result["index"]),
                         (opened["started_at"], "2026-12-09T04:00:00Z", 1, "regenerated"))
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(state["last_checked"]["reunioes_gemini"], opened["started_at"])
        # Only that key changed, and the file kept its format.
        state["last_checked"]["reunioes_gemini"] = "2026-12-09T04:00:00Z"
        self.assertEqual(state, self.original)
        self.assertEqual(self.state.read_text(encoding="utf-8"), json.dumps({**self.original, "last_checked": {**self.original["last_checked"], "reunioes_gemini": opened["started_at"]}}, ensure_ascii=False, indent=2))
        self.assertIn("Weekly Plataforma", (self.vault / "memory/trabalho/reunioes/indice-gemini.md").read_text(encoding="utf-8"))
        self.assertEqual(sorted(git(self.vault, "show", "--name-only", "--format=", "HEAD").splitlines()),
                         ["memory/trabalho/reunioes/indice-gemini.md", "state/trabalho/ciclo.json"])
        self.assertIn("Engine-Tool: meeting_capture_finish", git(self.vault, "log", "-1", "--format=%B"))
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")
        self.assertIn("no open capture", self.refused(capture.finish, source="gemini"))

    def test_an_empty_capture_still_advances_the_checkpoint(self):
        opened = capture.begin("notion")
        self.assertIn("has no list yet", self.refused(capture.finish, source="notion"))
        capture.candidates("notion", [])
        result = capture.finish("notion")
        self.assertEqual((result["checkpoint"], result["listed"], result["index"]), (opened["started_at"], 0, "not regenerated: nothing new"))
        self.assertEqual(capture.checkpoint("gemini"), "2026-12-09T04:00:00Z")

    def test_unreadable_meetings_do_not_block_and_are_recorded(self):
        capture.begin("gemini")
        capture.candidates("gemini", [LISTED, OTHER])
        self.store()
        self.assertIn("not waiting in this capture", self.refused(capture.finish, source="gemini", unreadable=[OTHER_ID, "x" * 30]))
        result = capture.finish("gemini", unreadable=[OTHER_ID])
        self.assertEqual(result["unreadable"], [OTHER_ID])
        logged = json.loads((self.data / "meetings" / "captures.ndjson").read_text().splitlines()[-1])
        self.assertEqual(logged["unreadable"], [OTHER_ID])

    def test_a_backlog_stops_the_checkpoint_at_the_oldest_meeting_left_behind(self):
        capture.BATCH, keep = 1, capture.BATCH
        self.addCleanup(setattr, capture, "BATCH", keep)
        capture.begin("gemini")
        status = capture.candidates("gemini", [OTHER, LISTED])
        self.assertEqual(([c["source_id"] for c in status["to_ingest"]], status["deferred_to_next_capture"]), ([DRIVE_ID], 1))
        self.store()
        result = capture.finish("gemini")
        self.assertEqual((result["checkpoint"], result["deferred_to_next_capture"]), ("2026-12-11T13:20:00Z", 1))
        self.assertEqual(capture.begin("gemini")["search_since"], "2026-12-11T12:20:00Z")

    def test_notion_ids_are_normalized_from_urls(self):
        capture.begin("notion")
        status = capture.candidates("notion", [{"source_id": f"https://www.notion.so/x-{PAGE_ID}", "title": "Ana / Bruno", "created_at": "2026-12-10T18:00:00.000Z"}])
        self.assertEqual(status["to_ingest"][0]["source_id"], PAGE_ID)
        self.notion(); self.notion()
        self.assertEqual(capture.finish("notion")["stored"], 1)
        self.assertTrue((self.vault / "memory/trabalho/reunioes/indice.md").is_file())

    def test_invalid_lists_are_refused(self):
        capture.begin("gemini")
        for expected, listed in (("invalid source_id", [{**LISTED, "source_id": "../x"}]), ("'title' is required", [{**LISTED, "title": ""}]),
                                 ("'created_at' must be", [{**LISTED, "created_at": "ontem"}]), ("each meeting is an object", ["abc"]),
                                 ("at most", [LISTED] * (capture.MAX_CANDIDATES + 1))):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.refused(capture.candidates, source="gemini", listed=listed))
        self.assertIn("unknown source", self.refused(capture.begin, source="zoom"))
        self.assertIn("no open capture", self.refused(capture.candidates, source="notion", listed=[]))


class PersonalCapture(CaptureCase):
    profile = "pessoal"

    def test_there_is_no_meeting_capture_in_the_personal_workspace(self):
        self.assertIn("belong to the work workspace", self.refused(capture.begin, source="gemini"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
