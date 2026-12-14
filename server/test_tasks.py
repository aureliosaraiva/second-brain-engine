#!/usr/bin/env python3
"""Tests for the task system: admission, proposals, limits and decay. Offline."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compat" / ".claude" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import policy  # noqa: E402
import tasks  # noqa: E402
from test_ingestion import IngestionCase, git  # noqa: E402

LOG = "state/pessoal/tasks.ndjson"


class Case(IngestionCase):
    def fields(self, n: int = 1, **overrides) -> dict:
        base = dict(title=f"Renovar o seguro da casa {n}", outcome="Apólice nova contratada e a antiga cancelada.",
                    why="A cobertura atual acaba em janeiro e a casa fica sem seguro.", kind="deadline", due="2027-01-15", waiting="", source="")
        base.update(overrides)
        return base

    def refused(self, call, *args, **kwargs) -> str:
        with self.assertRaises(policy.PolicyError) as refusal:
            call(*args, **kwargs)
        return str(refusal.exception)

    def age(self, task_id: str, days: int) -> None:
        """Rewrite the log as if every event of a task had happened 'days' ago."""
        path = self.vault / LOG
        then = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines = [json.loads(l) for l in path.read_text().splitlines()]
        path.write_text("".join(json.dumps({**e, "at": then} if e["id"] == task_id else e, ensure_ascii=False, sort_keys=True) + "\n" for e in lines))


class Admission(Case):
    def test_a_task_the_owner_asked_for_enters_the_list_and_is_committed(self):
        created = tasks.add(client="test-client 1.0", **self.fields())
        task = created["task"]
        self.assertEqual((task["id"], task["status"], task["kind"], task["due"]), ("t1", "active", "deadline", "2027-01-15"))
        self.assertEqual(sorted(git(self.vault, "show", "--name-only", "--format=", "HEAD").splitlines()), ["memory/tarefas.md", LOG])
        self.assertIn("Engine-Tool: task_add", git(self.vault, "log", "-1", "--format=%B"))
        board = (self.vault / "memory/tarefas.md").read_text(encoding="utf-8")
        self.assertIn("`t1` **Renovar o seguro da casa 1** — prazo · prazo 2027-01-15", board)
        self.assertIn("Pronto quando: Apólice nova contratada", board)
        self.assertIn("_0/3 em foco · 1/12 ativas · 0/10 aguardando · 0/8 propostas_", board)
        self.assertEqual(git(self.vault, "status", "--porcelain"), "")

    def test_what_is_not_an_obligation_is_not_a_task(self):
        for expected, overrides in (("is not a kind of task", dict(kind="idea")), ("is not a kind of task", dict(kind="leitura")),
                                    ("'outcome' is required", dict(outcome="fazer")), ("'why' is required", dict(why="")),
                                    ("'title' is required", dict(title="x")), ("a deadline needs 'due'", dict(due="")),
                                    ("invalid 'due'", dict(due="15/01/2027")), ("a commitment needs 'waiting'", dict(kind="commitment")),
                                    ("credential", dict(why="a chave é gh" + "p_" + "a1" * 18))):
            with self.subTest(expected=expected, overrides=overrides):
                self.assertIn(expected, self.refused(tasks.add, **self.fields(**overrides)))
        self.assertFalse((self.vault / LOG).exists())
        self.assertEqual(tasks.add(**self.fields(kind="decision", due=""))["task"]["flags"], [])
        self.assertEqual(tasks.add(**self.fields(2, kind="commitment", waiting="Ana"))["task"]["waiting"], "Ana")

    def test_the_same_title_twice_is_refused(self):
        tasks.add(**self.fields())
        self.assertIn("already an open task with this title: t1", self.refused(tasks.propose, **self.fields(title="renovar o SEGURO da casa 1")))


class Proposals(Case):
    def test_an_agent_proposal_waits_for_the_owner(self):
        proposed = tasks.propose(client="Claude 1.0", **self.fields())["task"]
        self.assertEqual((proposed["status"], proposed["proposed_by"], proposed["flags"]), ("proposed", "Claude 1.0", ["expires in 7 day(s)"]))
        view = tasks.board()
        self.assertEqual((view["counts"]["proposed"], view["counts"]["active"], len(view["active"])), ("1/8", "0/12", 0))
        self.assertIn("is 'proposed': decide it", self.refused(tasks.update, "t1", status="focus"))
        accepted = tasks.decide("t1", "accept")["task"]
        self.assertEqual(accepted["status"], "active")
        self.assertIn("is not a proposal", self.refused(tasks.decide, "t1", "drop"))

    def test_a_dropped_proposal_keeps_the_reason(self):
        tasks.propose(**self.fields())
        self.assertEqual(tasks.decide("t1", "drop", reason="já resolvido por telefone")["task"]["reason"], "já resolvido por telefone")
        self.assertEqual(tasks.board()["counts"]["proposed"], "0/8")
        self.assertIn("accept or drop", self.refused(tasks.decide, "t1", "maybe"))

    def test_a_proposal_nobody_accepts_disappears_in_seven_days(self):
        tasks.propose(**self.fields())
        self.age("t1", 6)
        self.assertEqual(tasks.board("proposed")["proposed"][0]["flags"], ["expires in 1 day(s)"])
        self.age("t1", 7)
        self.assertEqual(tasks.board()["proposed"], [])
        self.assertIn("is not a proposal (it is 'dropped': expired", self.refused(tasks.decide, "t1", "accept"))
        tasks.add(**self.fields(2))  # the next write records the expiry
        last = [json.loads(l) for l in (self.vault / LOG).read_text().splitlines()]
        self.assertIn({"id": "t1", "status": "dropped", "reason": "expired: not accepted in seven days"}, [{k: e[k] for k in e if k != "at"} for e in last])
        self.assertEqual(tasks.review()["closed_last_7_days"]["expired_proposals"], 1)

    def test_there_is_room_for_eight_proposals(self):
        for n in range(8):
            tasks.propose(**self.fields(n))
        self.assertIn("the 'proposed' list is full (8)", self.refused(tasks.propose, **self.fields(99)))


class Limits(Case):
    def test_a_full_list_refuses_and_names_what_could_leave(self):
        for n in range(12):
            tasks.add(**self.fields(n))
        refusal = self.refused(tasks.add, **self.fields(99))
        self.assertIn("the 'active' list is full (12)", refusal)
        self.assertIn("t1 Renovar o seguro da casa 0", refusal)
        self.assertIn("do not decide for them", refusal)
        tasks.propose(**self.fields(50))
        self.assertIn("the 'active' list is full", self.refused(tasks.decide, "t13", "accept"))
        tasks.update("t1", status="done")
        self.assertEqual(tasks.decide("t13", "accept")["task"]["status"], "active")

    def test_focus_holds_three(self):
        for n in range(4):
            tasks.add(**self.fields(n))
        for task_id in ("t1", "t2", "t3"):
            tasks.update(task_id, status="focus")
        self.assertIn("the 'focus' list is full (3)", self.refused(tasks.update, "t4", status="focus"))
        self.assertEqual(tasks.board()["counts"]["focus"], "3/3")
        self.assertEqual(tasks.board()["counts"]["active"], "1/12")


class Changes(Case):
    def test_closing_dropping_and_waiting(self):
        for n in range(3):
            tasks.add(**self.fields(n))
        self.assertIn("'reason' is required to drop", self.refused(tasks.update, "t1", status="dropped"))
        self.assertEqual(tasks.update("t1", status="dropped", reason="vendemos a casa")["task"]["status"], "dropped")
        self.assertIn("'waiting' is required", self.refused(tasks.update, "t2", status="waiting"))
        waiting = tasks.update("t2", status="waiting", waiting="corretor mandar a proposta", note="pedi por e-mail")["task"]
        self.assertEqual((waiting["status"], waiting["waiting"]), ("waiting", "corretor mandar a proposta"))
        self.assertEqual(tasks.update("t3", status="done")["task"]["status"], "done")
        self.assertIn("it is closed", self.refused(tasks.update, "t3", note="mais uma coisa"))
        self.assertIn("nothing to change", self.refused(tasks.update, "t2"))
        self.assertIn("unknown task", self.refused(tasks.update, "t99", status="done"))
        self.assertIn("a deadline cannot lose its date", self.refused(tasks.update, "t2", due="none"))
        self.assertIn("status' is one of", self.refused(tasks.update, "t2", status="archived"))
        self.assertEqual(tasks.board()["counts"], {"attention": 0, "focus": "0/3", "active": "0/12", "waiting": "1/10", "proposed": "0/8"})

    def test_attention_is_what_is_due_or_needs_a_decision(self):
        today = datetime.now(tasks.HOME).date()
        tasks.add(**self.fields(1, due=(today - timedelta(days=1)).isoformat()))
        tasks.add(**self.fields(2, due=(today + timedelta(days=2)).isoformat()))
        tasks.add(**self.fields(3, due=(today + timedelta(days=30)).isoformat()))
        tasks.add(**self.fields(4, kind="decision", due=""))
        attention = tasks.board("attention")["attention"]
        self.assertEqual([(t["id"], t["flags"]) for t in attention], [("t1", ["overdue"]), ("t2", ["due within 48h"]), ("t4", [])])
        board = (self.vault / "memory/tarefas.md").read_text(encoding="utf-8")
        self.assertIn("`t1` 🔴", board)
        self.assertIn("invalid section", self.refused(tasks.board, "../x"))

    def test_a_task_without_a_date_goes_stale_after_two_weeks(self):
        tasks.add(**self.fields(1, kind="decision", due=""))
        tasks.add(**self.fields(2))
        self.age("t1", 15)
        self.age("t2", 15)
        review = tasks.review()
        self.assertEqual([t["id"] for t in review["stale"]], ["t1"])  # the one with a date is not stale: the date speaks
        tasks.update("t1", note="ainda vale, decido na sexta")
        self.assertEqual(tasks.review()["stale"], [])


class WorkList(Case):
    profile = "trabalho"

    def test_each_workspace_has_its_own_list(self):
        tasks.add(**self.fields())
        self.assertTrue((self.vault / "state/trabalho/tasks.ndjson").is_file())
        self.assertFalse((self.vault / LOG).exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
