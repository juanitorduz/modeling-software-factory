"""Tests for factorylib.jobs: the job store, its locks, and the readers of agent files."""

import fcntl
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "factory"))

from factorylib.jobs import JobStore, first_line, header, section
from factorylib.shell import Refused


class TempDirTest(unittest.TestCase):
    """A test with a temp folder, `self.tmp`, that is deleted afterwards."""

    def setUp(self) -> None:
        """Make the temp folder."""
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, name: str, text: str) -> Path:
        """Write a file in the temp folder and return its path."""
        path = self.tmp / name
        path.write_text(text)
        return path


class JobStoreTest(TempDirTest):
    """`JobStore` on a temp ``jobs/`` folder."""

    def setUp(self) -> None:
        """Name the store's folder; it does not exist yet."""
        super().setUp()
        self.root = self.tmp / "jobs"

    def put(self, job_id: str, issue: int) -> None:
        """Write a minimal ``job.json`` for a job."""
        (self.root / job_id).mkdir(parents=True)
        (self.root / job_id / "job.json").write_text(json.dumps({"id": job_id, "issue": issue, "round": 2}))

    def test_a_store_without_a_folder_has_no_jobs(self) -> None:
        with JobStore(self.root) as store:
            self.assertEqual(store.all(), [])

    def test_all_reads_in_folder_order_and_skips_an_unfinished_folder(self) -> None:
        self.put("002-b", 7)
        self.put("001-a", 9)
        (self.root / "003-c").mkdir()  # `create` was killed before it wrote job.json
        with JobStore(self.root) as store:
            self.assertEqual([j["id"] for j in store.all()], ["001-a", "002-b"])

    def test_load_refuses_a_job_that_does_not_exist(self) -> None:
        with JobStore(self.root) as store, self.assertRaisesRegex(Refused, "^no job 001-a$"):
            store.load("001-a")

    def test_load_refuses_a_job_json_that_names_another_job(self) -> None:
        self.put("001-a", 9)
        self.put("002-b", 7)
        for content, named in (({"id": "002-b", "issue": 9}, "'002-b'"), ({"issue": 9}, "None")):
            with self.subTest(content=content):
                (self.root / "001-a" / "job.json").write_text(json.dumps(content))
                with JobStore(self.root) as store, \
                        self.assertRaisesRegex(Refused, f"^001-a: job.json names the job {named}$"):
                    store.all()

    def test_resolve_takes_a_job_id_or_an_issue_number(self) -> None:
        self.put("001-a", 9)
        self.put("002-b", 7)
        with JobStore(self.root) as store:
            self.assertEqual(store.resolve("002-b")["issue"], 7)
            self.assertEqual(store.resolve("9")["id"], "001-a")
            with self.assertRaisesRegex(Refused, "^no job 003-c$"):
                store.resolve("003-c")
            with self.assertRaisesRegex(Refused, "^no job for issue #12$"):
                store.resolve("12")

    def test_save_replaces_job_json_and_leaves_no_other_file(self) -> None:
        self.put("001-a", 9)
        with JobStore(self.root) as store:
            job = store.load("001-a")
            job["stage"] = "build"
            store.save(job)
            self.assertEqual(store.load("001-a")["stage"], "build")
        self.assertEqual(sorted(p.name for p in (self.root / "001-a").iterdir()), [".lock", "job.json"])
        self.assertTrue((self.root / "001-a" / "job.json").read_text().endswith("}\n"))

    def test_a_loaded_job_stays_locked_until_the_store_is_left(self) -> None:
        self.put("001-a", 9)
        with JobStore(self.root) as store:
            store.load("001-a")
            store.load("001-a")  # a second load in the same store does not wait for the first
            with open(self.root / "001-a" / ".lock", "w") as other, self.assertRaises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with open(self.root / "001-a" / ".lock", "w") as other:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_job_and_round_folders(self) -> None:
        store = JobStore(self.root)
        job = {"id": "001-a", "round": 2}
        self.assertEqual(store.job_dir("001-a"), self.root / "001-a")
        self.assertEqual(store.round_dir(job), self.root / "001-a" / "round-2")
        self.assertEqual(store.round_dir(job, 1), self.root / "001-a" / "round-1")


class AgentFilesTest(TempDirTest):
    """`first_line`, `header` and `section` on files as the agents write them."""

    def test_first_line_is_stripped_and_none_without_a_file(self) -> None:
        self.assertEqual(first_line(self.write("build.md", "STATUS: READY  \n\nmore\n")), "STATUS: READY")
        self.assertEqual(first_line(self.write("empty.md", "")), "")
        self.assertIsNone(first_line(self.tmp / "missing.md"))

    def test_header_reads_up_to_the_first_blank_line(self) -> None:
        path = self.write("intake.md", "decision: ACCEPT\nSurfaces : modeling, security\nURL: https://x.org/a\n\nRISK: high\n")
        self.assertEqual(header(path), {"DECISION": "ACCEPT", "SURFACES": "modeling, security", "URL": "https://x.org/a"})

    def test_header_of_a_file_that_starts_blank_is_empty(self) -> None:
        self.assertEqual(header(self.write("checks.md", "\nGATE: PASS\n")), {})

    def test_section_ends_at_the_next_heading_or_the_end(self) -> None:
        path = self.write("build.md", "STATUS: BLOCKED\n\n## Blocked\nNeeds a decision.\n\n### Detail\nx\n\n## Notes (a+b)\nlast\n")
        self.assertEqual(section(path, "Blocked"), "Needs a decision.\n\n### Detail\nx")
        self.assertEqual(section(path, "Notes (a+b)"), "last")

    def test_section_that_is_missing_is_none(self) -> None:
        path = self.write("build.md", "## Blocked reasons\nx\n")
        self.assertIsNone(section(path, "Blocked"))
        self.assertIsNone(section(path, "Notes"))


if __name__ == "__main__":
    unittest.main()
