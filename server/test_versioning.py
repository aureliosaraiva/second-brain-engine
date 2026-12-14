#!/usr/bin/env python3
"""Tests for versioning: commits with agent-session trailers and push rules.

Offline and self-contained: a temporary bare repository plays the remote.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import versioning  # noqa: E402


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout.strip()


class Versioning(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.remote = base / "remote.git"
        self.vault = base / "vault"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.vault)], check=True)
        git(self.vault, "remote", "add", "origin", str(self.remote))
        (self.vault / "seed.md").write_text("seed\n")
        versioning.commit(self.vault, ["seed.md"], "chore: seed")
        self._env = dict(os.environ)
        os.environ.pop("PERSONAL_OS_PUSH", None)
        os.environ["PERSONAL_OS_DEPLOY_KEY"] = str(base / "no-such-key")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        self._tmp.cleanup()

    def _note(self, name: str) -> str:
        (self.vault / name).write_text("note\n")
        message = versioning.message_with_trailers(
            "chore(inbox): capture note from test",
            {"Agentic-Session": "yes", "Agent-Client": "test-client 1.0", "Empty": "", "Multi": "a\nb"},
        )
        return versioning.commit(self.vault, [name], message)

    def test_commit_carries_agent_session_trailers(self):
        self._note("a.md")
        body = git(self.vault, "log", "-1", "--format=%B")
        self.assertIn("Agentic-Session: yes", body)
        self.assertIn("Agent-Client: test-client 1.0", body)
        self.assertNotIn("Empty:", body)
        self.assertIn("Multi: a b", body)  # a trailer never spans lines
        self.assertEqual(git(self.vault, "log", "-1", "--format=%an <%ae>"), "Personal OS Engine <engine@personal-os.invalid>")

    def test_commit_touches_only_the_given_path(self):
        (self.vault / "other.md").write_text("untracked\n")
        self._note("a.md")
        self.assertEqual(git(self.vault, "show", "--name-only", "--format=", "HEAD"), "a.md")
        self.assertIn("other.md", git(self.vault, "status", "--porcelain"))

    def test_nothing_to_commit_returns_empty(self):
        self._note("a.md")
        self.assertEqual(versioning.commit(self.vault, ["a.md"], "chore: again"), "")

    def test_push_is_off_by_default(self):
        self._note("a.md")
        self.assertEqual(versioning.push(self.vault), "push disabled")

    def test_push_sends_the_commit(self):
        os.environ["PERSONAL_OS_PUSH"] = "1"
        self._note("a.md")
        self.assertEqual(versioning.push(self.vault), "pushed")
        self.assertEqual(git(self.remote, "rev-parse", "main"), git(self.vault, "rev-parse", "HEAD"))

    def test_push_does_not_force_when_the_remote_moved(self):
        os.environ["PERSONAL_OS_PUSH"] = "1"
        self._note("a.md")
        versioning.push(self.vault)
        other = Path(self._tmp.name) / "other"
        subprocess.run(["git", "clone", "-q", str(self.remote), str(other)], check=True)
        (other / "b.md").write_text("from elsewhere\n")
        versioning.commit(other, ["b.md"], "chore: elsewhere")
        git(other, "push", "-q", "origin", "main")
        remote_head = git(self.remote, "rev-parse", "main")
        self._note("c.md")
        self.assertTrue(versioning.push(self.vault).startswith("push failed (the commit is saved locally)"))
        self.assertEqual(git(self.remote, "rev-parse", "main"), remote_head)

    def test_ssh_remote_without_key_is_skipped(self):
        os.environ["PERSONAL_OS_PUSH"] = "1"
        git(self.vault, "remote", "set-url", "origin", "git@github.com:example/none.git")
        self._note("a.md")
        self.assertEqual(versioning.push(self.vault), "push skipped: no deploy key at /runtime/deploy_key")


if __name__ == "__main__":
    unittest.main(verbosity=2)
