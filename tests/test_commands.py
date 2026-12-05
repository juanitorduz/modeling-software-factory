"""Tests for the pure parts of factorylib.commands: the queue rows, job ids, elapsed time."""

import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "factory"))

from factorylib.commands import Row, elapsed, queue_rows, slugify


def job(issue: int, stage: str, pr: int | None = None, round_: int = 1) -> dict[str, Any]:
    """Build the fields of a job that the queue reads."""
    return {"id": f"{issue:03d}-x", "issue": issue, "stage": stage, "pr": pr, "round": round_}


class QueueRowsTest(unittest.TestCase):
    """`queue_rows`: what ``/factory run`` is told to do with each issue and job."""

    def setUp(self) -> None:
        """Start with no answered issue and no call to `replied`."""
        self.answered: set[int] = set()
        self.asked: list[int] = []

    def replied(self, number: int) -> bool:
        """Record the question and say whether the issue is in `self.answered`."""
        self.asked.append(number)
        return number in self.answered

    def rows(self, issues: list[int], jobs: list[dict[str, Any]], concurrency: int = 1,
             failed: dict[int, str] | None = None, grooming: dict[int, str] | None = None) -> list[Row]:
        """Call `queue_rows` with open issues given by number and jobs given as a list."""
        return queue_rows([{"number": n, "title": f"Issue {n}"} for n in issues], {j["issue"]: j for j in jobs},
                          failed or {}, grooming or {}, self.replied, concurrency, "factory")

    def test_new_issues_start_in_number_order_until_the_slots_are_used(self) -> None:
        self.assertEqual(self.rows([3, 1, 2], [], concurrency=2), [
            ("new", 1, "-", "-", "Issue 1"),
            ("new", 2, "-", "-", "Issue 2"),
            ("hold", 3, "-", "-", "concurrency 2 reached"),
        ])

    def test_a_running_job_comes_first_and_holds_its_slot(self) -> None:
        self.assertEqual(self.rows([1, 2], [job(2, "build", round_=3)]), [
            ("resume", 2, "002-x", "build", "round 3"),
            ("hold", 1, "-", "-", "concurrency 1 reached"),
        ])

    def test_an_answered_job_resumes_before_a_new_issue(self) -> None:
        self.answered = {2}
        rows = self.rows([1, 2, 3], [job(2, "needs-info"), job(3, "needs-info")])
        self.assertEqual(rows, [
            ("resume", 2, "002-x", "needs-info", "author replied"),
            ("hold", 1, "-", "-", "concurrency 1 reached"),
            ("wait", 3, "003-x", "needs-info", "waiting for the author"),
        ])
        self.assertEqual(self.asked, [2, 3])  # only the jobs in needs-info cost a look at the issue

    def test_an_answered_job_without_a_slot_is_held_under_its_own_name(self) -> None:
        self.answered = {2}
        rows = self.rows([1, 2], [job(1, "review"), job(2, "needs-info")])
        self.assertEqual(rows[1], ("hold", 2, "002-x", "needs-info", "concurrency 1 reached"))

    def test_waiting_and_finished_jobs_take_no_slot(self) -> None:
        rows = self.rows([1, 2, 3, 4, 5], [job(1, "needs-human", pr=7), job(2, "needs-human"),
                                           job(3, "rejected"), job(4, "merged")])
        self.assertEqual(rows, [
            ("new", 5, "-", "-", "Issue 5"),
            ("wait", 1, "001-x", "needs-human",
             "review draft PR #7, mark it ready and merge it on GitHub, or give feedback"),
            ("wait", 2, "002-x", "needs-human", "give feedback"),
            ("skip", 3, "003-x", "rejected", "rejected; delete factory/jobs/003-x to retry"),
            ("skip", 4, "004-x", "merged", "merged"),
        ])
        self.assertEqual(self.asked, [])

    def test_an_issue_being_groomed_waits_and_takes_no_slot(self) -> None:
        self.assertEqual(self.rows([1, 2], [], grooming={1: "003-x"}), [
            ("new", 2, "-", "-", "Issue 2"),
            ("wait", 1, "-", "-", "being groomed: groom 003-x"),
        ])

    def test_a_job_waiting_for_its_author_waits_while_its_issue_is_groomed(self) -> None:
        self.answered = {1}
        self.assertEqual(self.rows([1], [job(1, "needs-info")], grooming={1: "003-x"}),
                         [("wait", 1, "001-x", "needs-info", "being groomed: groom 003-x")])
        self.assertEqual(self.asked, [])

    def test_a_running_job_whose_issue_left_the_queue_is_skipped_and_keeps_its_slot(self) -> None:
        rows = self.rows([2], [job(1, "build")])
        self.assertEqual(rows[0], ("hold", 2, "-", "-", "concurrency 1 reached"))
        self.assertEqual(rows[1][:4], ("skip", 1, "001-x", "build"))
        self.assertIn("no longer labeled factory", rows[1][4])
        self.assertIn("job reject", rows[1][4])

    def test_a_waiting_or_finished_job_whose_issue_left_the_queue_has_no_row(self) -> None:
        self.assertEqual(self.rows([], [job(1, "needs-human", pr=7), job(2, "merged", pr=8), job(3, "needs-info")]), [])

    def test_a_job_that_could_not_be_closed_out_gets_one_skip_row(self) -> None:
        rows = self.rows([1, 2], [job(1, "needs-human", pr=7)], failed={1: "no network"})
        self.assertEqual(rows, [
            ("new", 2, "-", "-", "Issue 2"),
            ("skip", 1, "001-x", "needs-human", "can't check or close out PR #7: no network"),
        ])


class SmallPartsTest(unittest.TestCase):
    """`slugify` and `elapsed`."""

    def test_slugify_keeps_four_words_of_ascii_letters_and_digits(self) -> None:
        self.assertEqual(slugify("Add a Gompertz prior (v2) to the MMM!"), "add-a-gompertz-prior")
        self.assertEqual(slugify("Größe"), "gr-e")
        self.assertEqual(slugify("¿¡!?"), "issue")

    def test_elapsed_of_a_finished_job(self) -> None:
        self.assertEqual(elapsed({"started": "2026-01-01T10:00:00Z", "ended": "2026-01-01T10:42:59Z"}), "42m")
        self.assertEqual(elapsed({"started": "2026-01-01T10:00:00Z", "ended": "2026-01-01T11:05:00Z"}), "1h05m")

    def test_elapsed_of_a_running_job_counts_up_to_now(self) -> None:
        self.assertRegex(elapsed({"started": "2026-01-01T10:00:00Z", "ended": None}), r"^\d+h\d\dm$")


if __name__ == "__main__":
    unittest.main()
