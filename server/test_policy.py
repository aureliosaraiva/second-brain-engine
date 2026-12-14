#!/usr/bin/env python3
"""Tests for the server policy: effects, write areas, secrets and the audit log.

Offline and self-contained: a temporary folder plays the vault.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE / "compat" / ".claude" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import policy  # noqa: E402


class FakeServer:
    """Stands in for MCPServer: keeps what was published."""

    def __init__(self):
        self.tools = {}

    def tool(self, description: str):
        def register(fn):
            self.tools[fn.__name__] = fn
            return fn
        return register


class PolicyCase(unittest.TestCase):
    profile = "pessoal"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name).resolve()
        self.vault = base / "vault"
        self.data = base / "data"
        (self.vault / "workspace").mkdir(parents=True)
        (self.vault / "workspace" / "config.env").write_text(f"SECOND_BRAIN_PROFILE={self.profile}\n")
        self._env = dict(os.environ)
        os.environ["SECOND_BRAIN_ROOT"] = str(self.vault)
        os.environ["SECOND_BRAIN_DATA_DIR"] = str(self.data)
        self.server = FakeServer()

    def tearDown(self):
        os.chmod(self.vault, 0o755)
        os.environ.clear()
        os.environ.update(self._env)
        self._tmp.cleanup()

    def audit_lines(self) -> list[dict]:
        path = self.data / "audit.ndjson"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


class Effects(PolicyCase):
    def test_an_external_effect_without_a_rule_cannot_be_registered(self):
        with self.assertRaises(policy.PolicyError):
            @policy.tool(self.server, effect="external", description="sends something")
            def send_to_anyone(recipient: str, text: str) -> str:
                return "sent"
        self.assertEqual(self.server.tools, {})

    def test_an_external_effect_with_a_rule_is_audited_and_capped_per_day(self):
        self.addCleanup(policy.EXTERNAL_RULES.pop, "sample_notice", None)
        policy.EXTERNAL_RULES["sample_notice"] = {"rule": "test", "daily_limit": 2}
        outcomes = iter(["sent", "failed: network", "sent", "sent"])

        @policy.tool(self.server, effect="external", description="x")
        def sample_notice(text: str) -> str:
            return next(outcomes)

        call = self.server.tools["sample_notice"]
        self.assertEqual([call(text="a"), call(text="b"), call(text="c")], ["sent", "failed: network", "sent"])
        self.assertIn("limit of 2 a day", call(text="d"))
        self.assertEqual([l["outcome"] for l in self.audit_lines()], ["started", "ok", "started", "failed", "started", "ok", "refused"])
        self.data.rename(self.data.with_name("moved"))
        self.data.write_text("a file where the folder should be")
        self.assertTrue(call(text="e").startswith("refused"))

    def test_unknown_effect_is_an_error(self):
        with self.assertRaises(ValueError):
            policy.tool(self.server, effect="maybe", description="x")

    def test_registered_tool_keeps_its_signature_and_effect(self):
        @policy.tool(self.server, effect="read", description="x")
        def sample_read(query: str, limit: int = 3) -> str:
            return f"{query}:{limit}"

        import inspect
        self.assertEqual(list(inspect.signature(self.server.tools["sample_read"]).parameters), ["query", "limit"])
        self.assertEqual(policy.REGISTRY["sample_read"], "read")
        self.assertEqual(self.server.tools["sample_read"](query="a"), "a:3")


class Audit(PolicyCase):
    def test_a_call_is_recorded_with_sizes_and_never_with_content(self):
        @policy.tool(self.server, effect="read", description="x")
        def sample_search(query: str, limit: int = 3) -> str:
            return "found"

        self.server.tools["sample_search"](query="segredo de família", limit=5)
        (line,) = self.audit_lines()
        self.assertEqual((line["tool"], line["effect"], line["outcome"], line["workspace"]), ("sample_search", "read", "ok", "personal"))
        self.assertEqual(line["args"], {"query": 18, "limit": 5})
        self.assertNotIn("segredo", json.dumps(line, ensure_ascii=False))

    def test_a_refusal_is_recorded_as_refused(self):
        @policy.tool(self.server, effect="read", description="x")
        def sample_refuse() -> str:
            raise policy.PolicyError("not here")

        self.assertEqual(self.server.tools["sample_refuse"](), "refused: not here")
        self.assertEqual(self.audit_lines()[-1]["outcome"], "refused")

    def test_a_write_leaves_a_started_line_before_running(self):
        seen = []

        @policy.tool(self.server, effect="write", description="x")
        def sample_write(content: str) -> str:
            seen.extend(self.audit_lines())
            return "saved"

        self.assertEqual(self.server.tools["sample_write"](content="abc"), "saved")
        self.assertEqual([line["outcome"] for line in seen], ["started"])
        self.assertEqual([line["outcome"] for line in self.audit_lines()], ["started", "ok"])

    def test_a_write_is_refused_when_the_audit_log_cannot_be_written(self):
        ran = []

        @policy.tool(self.server, effect="write", description="x")
        def sample_write(content: str) -> str:
            ran.append(content)
            return "saved"

        self.data.write_text("a file where the folder should be")
        self.assertTrue(self.server.tools["sample_write"](content="abc").startswith("refused: the audit log"))
        self.assertEqual(ran, [])

    def test_a_read_still_answers_when_the_audit_log_cannot_be_written(self):
        @policy.tool(self.server, effect="read", description="x")
        def sample_read() -> str:
            return "answer"

        self.data.write_text("a file where the folder should be")
        self.assertEqual(self.server.tools["sample_read"](), "answer")

    @unittest.skipIf(os.geteuid() == 0, "root ignores file modes")
    def test_a_write_is_refused_on_a_read_only_vault(self):
        ran = []

        @policy.tool(self.server, effect="write", description="x")
        def sample_write(content: str) -> str:
            ran.append(content)
            return "saved"

        os.chmod(self.vault, 0o555)
        self.assertEqual(self.server.tools["sample_write"](content="abc"), "refused: this server serves the workspace read-only.")
        self.assertEqual(ran, [])

    def test_an_error_is_recorded_and_raised(self):
        @policy.tool(self.server, effect="read", description="x")
        def sample_broken() -> str:
            raise KeyError("boom")

        with self.assertRaises(KeyError):
            self.server.tools["sample_broken"]()
        self.assertEqual(self.audit_lines()[-1]["outcome"], "error")


class WriteAreas(PolicyCase):
    def test_a_tool_writes_inside_its_area(self):
        target = policy.check_write("capture_create", "00-Inbox/cowork/2026-12-14-note.md")
        self.assertEqual(target, self.vault / "00-Inbox" / "cowork" / "2026-12-14-note.md")

    def test_a_tool_without_an_area_writes_nowhere(self):
        with self.assertRaises(policy.PolicyError):
            policy.check_write("knowledge_search", "00-Inbox/cowork/x.md")

    def test_outside_the_area_is_refused(self):
        for rel in ("memory/pessoal/x.md", "_raw/x.pdf", "00-Inbox/other/x.md", "memory/SOUL.md", "workspace/config.env", ".git/config"):
            with self.subTest(rel=rel), self.assertRaises(policy.PolicyError):
                policy.check_write("capture_create", rel)

    def test_traversal_and_absolute_paths_are_refused(self):
        for rel in ("00-Inbox/cowork/../../memory/SOUL.md", "/etc/passwd", "00-Inbox/cowork/../../../outside.md"):
            with self.subTest(rel=rel), self.assertRaises(policy.PolicyError):
                policy.check_write("capture_create", rel)

    def test_a_link_leaving_the_vault_is_refused(self):
        outside = Path(self._tmp.name).resolve() / "outside"
        outside.mkdir()
        (self.vault / "00-Inbox").mkdir()
        (self.vault / "00-Inbox" / "cowork").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(policy.PolicyError):
            policy.check_write("capture_create", "00-Inbox/cowork/x.md")

    def test_a_link_into_a_protected_place_is_refused(self):
        (self.vault / "memory").mkdir()
        (self.vault / "00-Inbox").mkdir()
        (self.vault / "00-Inbox" / "cowork").symlink_to(self.vault / "memory", target_is_directory=True)
        with self.assertRaises(policy.PolicyError):
            policy.check_write("capture_create", "00-Inbox/cowork/SOUL.md")

    def test_the_other_workspace_memory_is_refused_even_inside_an_area(self):
        self.addCleanup(policy.WRITE_AREAS.pop, "sample_memory", None)
        policy.WRITE_AREAS["sample_memory"] = ("memory/",)
        self.assertTrue(policy.check_write("sample_memory", "memory/pessoal/x.md"))
        with self.assertRaises(policy.PolicyError) as refusal:
            policy.check_write("sample_memory", "memory/trabalho/x.md")
        self.assertIn("work workspace", str(refusal.exception))
        with self.assertRaises(policy.PolicyError):
            policy.check_write("sample_memory", "memory/SOUL.md")


class WorkWriteAreas(PolicyCase):
    profile = "trabalho"

    def test_the_boundary_follows_the_vault_profile_not_the_environment(self):
        os.environ["SECOND_BRAIN_PROFILE"] = "pessoal"
        self.addCleanup(policy.WRITE_AREAS.pop, "sample_memory", None)
        policy.WRITE_AREAS["sample_memory"] = ("memory/",)
        self.assertTrue(policy.check_write("sample_memory", "memory/trabalho/x.md"))
        with self.assertRaises(policy.PolicyError):
            policy.check_write("sample_memory", "memory/pessoal/x.md")


class Secrets(PolicyCase):
    # Built at run time so this file never holds something shaped like a credential.
    SAMPLES = {
        "private key block": "-----BEGIN OPENSSH " + "PRIVATE KEY-----\nabc",
        "AWS access key id": "key AKIA" + "ABCDEFGHIJKLMNOP",
        "GitHub token": "gh" + "p_" + "a1" * 18,
        "Slack token": "xox" + "b-" + "1234567890-abcdefghij",
        "Anthropic API key": "sk-" + "ant-" + "a1b2" * 6,
        "OpenAI API key": "sk-" + "proj-" + "a1b2" * 12,
        "Google API key": "AI" + "za" + "a1b2c" * 7,
        "Telegram bot token": "123456789:" + "aB3" * 11 + "xy",
    }

    def test_each_credential_shape_is_found_by_label(self):
        for label, sample in self.SAMPLES.items():
            with self.subTest(label=label):
                self.assertEqual(policy.find_secret(f"note\n{sample}\nend"), label)

    def test_the_refusal_never_echoes_the_secret(self):
        sample = self.SAMPLES["GitHub token"]
        with self.assertRaises(policy.PolicyError) as refusal:
            policy.refuse_secrets(f"token: {sample}", "note")
        self.assertNotIn(sample, str(refusal.exception))
        self.assertIn("GitHub token", str(refusal.exception))

    def test_ordinary_text_passes(self):
        text = ("Decisão: renovar o token do gsuite na sexta. Ver ~/.ssh/config e o risk-engine. "
                "Hash sha256 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08. "
                "Reunião 12:30:45, pedido 1234567890, sk-learn e task-management.")
        self.assertIsNone(policy.find_secret(text))
        policy.refuse_secrets(text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
