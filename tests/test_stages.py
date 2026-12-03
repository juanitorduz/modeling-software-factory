"""Tests for the parts of factorylib.stages that only read and write a job's files."""

import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "factory"))

from factorylib.context import Factory
from factorylib.jobs import JobStore
from factorylib.shell import Refused
from factorylib.stages import check_reviews_done, escalate, next_round, require_slot, role_reviewers, sync

PRICES = {"priced": {"input": 1.0, "output": 2.0, "cache_write_5m": 4.0, "cache_write_1h": 8.0, "cache_read": 0.5}}


class JobFilesTest(unittest.TestCase):
    """One job folder in a temp store, with the files the agents and the gate write."""

    def setUp(self) -> None:
        """Make the store with job ``001-a``, and point the cost at an empty transcript folder."""
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.factory = Factory(self.tmp, self.tmp, {"prices_usd_per_mtok": PRICES, "concurrency": 2})
        self.store = JobStore(self.factory.jobs)
        self.addCleanup(self.store.__exit__)
        self.dir = self.store.job_dir("001-a")
        (self.dir / "round-1").mkdir(parents=True)
        # The cost is read from here and never from the real ~/.claude.
        environ = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.tmp / "claude")})
        environ.start()
        self.addCleanup(environ.stop)

    def job(self, stage: str = "build", round_: int = 1, reviewers: list[str] | None = None) -> dict[str, Any]:
        """Build a job as ``job.json`` holds it, with values that `sync` must replace or keep."""
        return {"id": "001-a", "stage": stage, "round": round_, "intake": None, "gate": "old",
                "reviews": {"old": "PASS"}, "agents": {"reviewers": reviewers} if reviewers else None,
                "cost_usd": 9.0}

    def synced(self, stage: str = "build", round_: int = 1, reviewers: list[str] | None = None) -> dict[str, Any]:
        """Build a job with `job` and return it after `sync`."""
        return sync(self.factory, self.store, self.job(stage, round_, reviewers))

    def review(self, name: str, text: str) -> None:
        """Write a review file of round 1."""
        (self.dir / "round-1" / f"review-{name}.md").write_text(text)


class SyncTest(JobFilesTest):
    """`sync`: the fields of a job that come from its files."""

    def test_the_intake_header_becomes_fields(self) -> None:
        (self.dir / "intake.md").write_text(
            "DECISION: ACCEPT\nRESCOPED: yes\nRISK: high\nSURFACES: Modeling , security\n\nSURFACES: ui\n")
        self.assertEqual(self.synced()["intake"], {"decision": "ACCEPT", "rescoped": True, "risk": "high",
                                                   "surfaces": ["modeling", "security"]})

    def test_surfaces_none_means_no_surface(self) -> None:
        for line in ("SURFACES: none\n", "SURFACES: None\n", "SURFACES:\n", ""):
            with self.subTest(line):
                (self.dir / "intake.md").write_text(f"DECISION: REJECT\nRESCOPED: no\n{line}")
                self.assertEqual(self.synced()["intake"], {"decision": "REJECT", "rescoped": False, "risk": None,
                                                           "surfaces": []})

    def test_without_intake_md_the_field_is_left_alone(self) -> None:
        self.assertIsNone(self.synced()["intake"])

    def test_the_gate_verdict_comes_from_the_rounds_checks_md(self) -> None:
        self.assertIsNone(self.synced()["gate"])  # the gate has not run in this round
        (self.dir / "round-1" / "checks.md").write_text("GATE: FAIL\nCOMMIT: abc\n\nlog\n")
        self.assertEqual(self.synced()["gate"], "FAIL")
        self.assertEqual(self.synced(round_=0)["gate"], "old")  # before the first round nothing is read

    def test_each_review_gives_a_verdict_or_says_why_not(self) -> None:
        self.review("code", "VERDICT: PASS\n\n## Summary\n")
        self.review("modeling", "VERDICT:   CHANGES\n")
        self.review("extra", "Looks good to me.\nVERDICT: PASS\n")
        job = self.synced(stage="review", reviewers=["code", "modeling", "security", "extra"])
        self.assertEqual(job["reviews"], {"code": "PASS", "modeling": "CHANGES", "security": "pending",
                                          "extra": "invalid"})

    def test_reviews_are_left_alone_until_the_job_reaches_review(self) -> None:
        self.review("code", "VERDICT: PASS\n")
        for stage in ("build", "gate"):
            self.assertEqual(self.synced(stage=stage, reviewers=["code"])["reviews"], {"old": "PASS"})
        self.assertEqual(self.synced(stage="needs-human", reviewers=["code"])["reviews"], {"code": "PASS"})

    def test_the_cost_adds_up_the_transcripts_that_name_the_job_folder(self) -> None:
        project = self.tmp / "claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.tmp))

        def transcript(session: str, job_folder: Path, *messages: tuple[str, str, dict[str, Any]]) -> None:
            """Write a subagent transcript: the prompt, then one assistant line per (id, model, usage)."""
            path = project / session / "subagents" / "agent-1.jsonl"
            path.parent.mkdir(parents=True)
            lines: list[dict[str, Any]] = [{"message": {"content": [{"text": f"Job: x. Job folder: {job_folder}/. Go."}]}}]
            lines += [{"type": "assistant", "message": {"id": i, "model": m, "usage": u}} for i, m, u in messages]
            path.write_text("".join(json.dumps(line) + "\n" for line in lines))

        million = 1_000_000
        transcript("s1", self.dir,
                   ("a", "priced", {"input_tokens": 1, "output_tokens": 1}),  # replaced by the next line
                   ("a", "priced", {"input_tokens": million, "output_tokens": million // 2}),
                   ("b", "priced", {"cache_read_input_tokens": million, "cache_creation_input_tokens": million,
                                    "cache_creation": {"ephemeral_1h_input_tokens": million // 4}}),
                   ("c", "no-price", {"input_tokens": million}))
        transcript("s2", self.store.job_dir("002-b"), ("d", "priced", {"input_tokens": million}))
        # a: 1.0 + 1.0; b: 0.5 read + 0.75 * 4.0 for 5 minutes + 0.25 * 8.0 for 1 hour; c has no price.
        self.assertEqual(self.synced()["cost_usd"], 7.5)

    def test_no_transcripts_cost_nothing(self) -> None:
        self.assertEqual(self.synced()["cost_usd"], 0.0)


class RoundTest(JobFilesTest):
    """`check_reviews_done`, `next_round` and `escalate`."""

    def test_reviews_are_done_when_each_reviewer_gave_a_verdict(self) -> None:
        self.review("code", "VERDICT: PASS\n")
        self.review("modeling", "VERDICT: CHANGES\n")
        check_reviews_done(self.store, self.synced(stage="review", reviewers=["code", "modeling"]))

    def test_a_missing_review_is_named(self) -> None:
        self.review("code", "VERDICT: PASS\n")
        job = self.synced(stage="review", reviewers=["code", "modeling", "security"])
        with self.assertRaisesRegex(Refused, "^round 1 is missing reviews from: modeling, security$"):
            check_reviews_done(self.store, job)

    def test_a_review_without_a_verdict_is_named(self) -> None:
        self.review("code", "VERDICT: PASS\n")
        self.review("modeling", "VERDICT: MAYBE\n")
        job = self.synced(stage="review", reviewers=["code", "modeling"])
        with self.assertRaisesRegex(Refused, "^first line isn't a verdict in review-modeling.md$"):
            check_reviews_done(self.store, job)

    def test_next_round_makes_the_folder_and_clears_the_results(self) -> None:
        job = self.job()
        for expected in (2, 3):
            next_round(self.store, job)
            self.assertEqual((job["round"], job["gate"], job["reviews"]), (expected, None, {}))
            self.assertTrue((self.dir / f"round-{expected}").is_dir())
        job["round"] = 1
        next_round(self.store, job)  # the folder of round 2 exists: a refused move that is tried again

    def test_escalate_writes_the_decision(self) -> None:
        escalate(self.store, self.job(), "The builder is blocked:\n\nNeeds a decision.")
        self.assertEqual((self.dir / "decision.md").read_text(),
                         "ESCALATE\n\n## Why\nThe builder is blocked:\n\nNeeds a decision.\n")


class SlotAndReviewerTest(JobFilesTest):
    """`require_slot` and `role_reviewers`."""

    def put(self, job_id: str, stage: str) -> None:
        """Write a job in a stage into the store."""
        self.store.job_dir(job_id).mkdir(exist_ok=True)
        (self.store.job_dir(job_id) / "job.json").write_text(json.dumps({"id": job_id, "stage": stage}))

    def test_a_slot_is_free_while_fewer_jobs_run_than_concurrency(self) -> None:
        for job_id, stage in (("001-a", "build"), ("002-b", "needs-info"), ("003-c", "merged"), ("004-d", "needs-human")):
            self.put(job_id, stage)
        require_slot(self.factory, self.store, None)  # one of two slots is taken
        self.put("005-e", "review")
        with self.assertRaisesRegex(Refused, "^concurrency 2 reached; running: 001-a, 005-e$"):
            require_slot(self.factory, self.store, "002-b")
        require_slot(self.factory, self.store, "005-e")  # a job does not count against itself

    def test_reviewers_are_code_plus_each_surface_with_a_role_file(self) -> None:
        roles = self.tmp / "roles"
        roles.mkdir()
        for name in ("code", "modeling", "security"):
            (roles / f"reviewer-{name}.md").write_text("role\n")
        self.assertEqual(role_reviewers(roles, []), ["code"])
        self.assertEqual(role_reviewers(roles, ["security", "modeling", "security", "code"]),
                         ["code", "security", "modeling"])
        with self.assertRaisesRegex(Refused, r"surface 'ui'.*reviewer-code.md, reviewer-modeling.md, reviewer-security.md"):
            role_reviewers(roles, ["modeling", "ui"])


if __name__ == "__main__":
    unittest.main()
