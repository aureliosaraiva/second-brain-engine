#!/usr/bin/env python3
"""Tests for syncing the vault with its remote before reading and writing. Offline: a bare repository plays the remote."""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import knowledge  # noqa: E402
import policy  # noqa: E402
import versioning  # noqa: E402
from test_ingestion import IngestionCase, git  # noqa: E402
from test_policy import FakeServer  # noqa: E402


class SyncCase(IngestionCase):
    def setUp(self):
        super().setUp()  # PERSONAL_OS_PUSH=1, a bare remote, one seed commit
        (self.vault / "memory" / "pessoal").mkdir(parents=True)
        (self.vault / "memory" / "pessoal" / "nota.md").write_text("# Nota\n")
        versioning.commit(self.vault, ["memory"], "chore: note")
        git(self.vault, "push", "-q", "origin", "main")
        self.other = self.vault.parent / "other"
        subprocess.run(["git", "clone", "-q", str(self.remote), str(self.other)], check=True)
        versioning._last_sync.clear()
        self.updates = []
        versioning.on_update.append(self.updates.append)
        self.addCleanup(versioning.on_update.clear)

    def elsewhere(self, name: str, text: str = "from the owner\n") -> None:
        (self.other / name).write_text(text)
        versioning.commit(self.other, [name], "docs: edit elsewhere")
        git(self.other, "push", "-q", "origin", "main")


class Sync(SyncCase):
    def test_nothing_new_is_up_to_date(self):
        self.assertEqual(versioning.sync(self.vault), "up to date")
        self.assertEqual(self.updates, [])

    def test_a_commit_pushed_elsewhere_is_taken_and_reported(self):
        self.elsewhere("extra.md")
        self.assertEqual(versioning.sync(self.vault), "updated")
        self.assertTrue((self.vault / "extra.md").is_file())
        self.assertEqual(self.updates, [self.vault])
        self.assertEqual(versioning.sync(self.vault), "up to date")

    def test_local_commits_that_never_went_up_are_pushed(self):
        (self.vault / "local.md").write_text("x\n")
        versioning.commit(self.vault, ["local.md"], "docs: local")
        self.assertEqual(versioning.sync(self.vault), "ahead")
        self.assertEqual(git(self.remote, "rev-parse", "main"), git(self.vault, "rev-parse", "HEAD"))

    def test_diverged_history_is_reported_and_left_alone(self):
        self.elsewhere("extra.md")
        (self.vault / "local.md").write_text("x\n")
        versioning.commit(self.vault, ["local.md"], "docs: local")
        head = git(self.vault, "rev-parse", "HEAD")
        self.assertTrue(versioning.sync(self.vault).startswith("diverged: 1 local commit(s)"))
        self.assertEqual(git(self.vault, "rev-parse", "HEAD"), head)

    def test_reads_sync_at_most_every_few_minutes(self):
        self.assertEqual(versioning.sync(self.vault, max_age=300), "up to date")
        self.elsewhere("extra.md")
        self.assertEqual(versioning.sync(self.vault, max_age=300), "fresh")
        self.assertFalse((self.vault / "extra.md").exists())
        self.assertEqual(versioning.sync(self.vault), "updated")

    def test_it_is_off_without_push_and_survives_an_unreachable_remote(self):
        os.environ.pop("PERSONAL_OS_PUSH")
        self.assertEqual(versioning.sync(self.vault), "disabled")
        os.environ["PERSONAL_OS_PUSH"] = "1"
        git(self.vault, "remote", "set-url", "origin", str(self.vault.parent / "gone.git"))
        self.assertTrue(versioning.sync(self.vault).startswith("unreachable"))


class WritesSyncFirst(SyncCase):
    def test_a_write_lands_on_top_of_what_the_owner_pushed(self):
        server = FakeServer()

        @policy.tool(server, effect="write", description="x")
        def sample_edit(text: str) -> str:
            return knowledge.note_edit("memory/pessoal/nota.md", text)["result"]

        self.elsewhere("mais.md")
        answer = server.tools["sample_edit"](text="outra linha")
        self.assertIn("pushed", answer)
        self.assertTrue((self.vault / "mais.md").is_file())
        self.assertEqual(git(self.remote, "rev-parse", "main"), git(self.vault, "rev-parse", "HEAD"))

    def test_a_write_is_refused_while_the_histories_diverge(self):
        server = FakeServer()
        ran = []

        @policy.tool(server, effect="write", description="x")
        def sample_edit(text: str) -> str:
            ran.append(text)
            return "saved"

        self.elsewhere("extra.md")
        (self.vault / "local.md").write_text("x\n")
        versioning.commit(self.vault, ["local.md"], "docs: local")
        answer = server.tools["sample_edit"](text="x")
        self.assertTrue(answer.startswith("refused: the workspace and its remote have diverged"), answer)
        self.assertEqual(ran, [])

        @policy.tool(server, effect="read", description="x")
        def sample_read() -> str:
            return "answer"

        self.assertEqual(server.tools["sample_read"](), "answer")


if __name__ == "__main__":
    unittest.main(verbosity=2)
