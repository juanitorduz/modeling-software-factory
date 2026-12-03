"""Tests for factorylib.github with a fake `run`: the remote's slug and the shape of the gh calls."""

import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "factory"))

from factorylib.github import MARKER, GitHub, repo_slug
from factorylib.shell import Refused


class FakeRun:
    """A `shell.Run` that records each command and prints a fixed text.

    Parameters
    ----------
    stdout : str
        What every command prints.
    """

    def __init__(self, stdout: str = "") -> None:
        self.stdout = stdout
        self.calls: list[tuple[list[str], str | Path]] = []

    def __call__(self, cmd: list[str], cwd: str | Path, check: bool = True) -> subprocess.CompletedProcess[str]:
        """Record the command and its folder, and succeed."""
        self.calls.append((cmd, cwd))
        return subprocess.CompletedProcess(cmd, 0, self.stdout, "")


class RepoSlugTest(unittest.TestCase):
    """`repo_slug` on the URL forms a GitHub remote can have."""

    def test_owner_and_repo_are_read_from_every_url_form(self) -> None:
        for url in ("https://github.com/pyro-ppl/numpyro.git", "https://github.com/pyro-ppl/numpyro",
                    "https://github.com/pyro-ppl/numpyro/", "git@github.com:pyro-ppl/numpyro.git",
                    "ssh://git@github.com/pyro-ppl/numpyro.git"):
            with self.subTest(url):
                run = FakeRun(url + "\n")
                self.assertEqual(repo_slug("upstream", Path("/repo"), run), "pyro-ppl/numpyro")
                self.assertEqual(run.calls, [(["git", "remote", "get-url", "upstream"], Path("/repo"))])

    def test_a_url_without_an_owner_is_refused(self) -> None:
        with self.assertRaisesRegex(Refused, "can't read owner/repo from remote origin: repo.git"):
            repo_slug("origin", Path("/repo"), FakeRun("repo.git\n"))


class GitHubTest(unittest.TestCase):
    """The commands `GitHub` starts, and what it makes of their output."""

    def client(self, stdout: str = "") -> tuple[GitHub, FakeRun]:
        """Build a client whose every call prints `stdout`."""
        run = FakeRun(stdout)
        return GitHub(run, Path("/repo"), "o/r"), run

    def test_every_call_runs_gh_in_the_factorys_checkout(self) -> None:
        github, run = self.client()
        github.close_pr(7)
        self.assertEqual(run.calls, [(["gh", "pr", "close", "7"], Path("/repo"))])

    def test_the_operator_is_looked_up_once(self) -> None:
        github, run = self.client("juan\n")
        self.assertEqual((github.operator(), github.operator()), ("juan", "juan"))
        self.assertEqual([cmd for cmd, _ in run.calls], [["gh", "api", "user", "--jq", ".login"]])

    def test_a_factory_comment_carries_the_marker_and_a_reply_does_not(self) -> None:
        github, run = self.client()
        github.comment("pr", 7, "Draft, not ready.")
        github.reply(5, "Weekly data.")
        self.assertEqual([cmd for cmd, _ in run.calls], [
            ["gh", "pr", "comment", "7", "--body", f"{MARKER}\nDraft, not ready."],
            ["gh", "issue", "comment", "5", "--body", "Weekly data."],
        ])

    def test_label_names_only_what_changes(self) -> None:
        github, run = self.client()
        github.label("issue", 5, add="factory:needs-info")
        github.label("issue", 5, remove="factory,factory:needs-human")
        self.assertEqual([cmd[4:] for cmd, _ in run.calls], [
            ["--add-label", "factory:needs-info"],
            ["--remove-label", "factory,factory:needs-human"],
        ])

    def test_a_new_pr_is_a_draft_and_its_url_is_the_last_line_printed(self) -> None:
        github, run = self.client("Creating pull request\nhttps://github.com/o/r/pull/41\n")
        self.assertEqual(github.create_pr("me:factory/001-x", "main", "Add it", "Closes #5\n"),
                         "https://github.com/o/r/pull/41")
        self.assertEqual(run.calls[0][0], ["gh", "pr", "create", "--draft", "--head", "me:factory/001-x",
                                           "--base", "main", "--title", "Add it", "--body", "Closes #5\n"])

    def test_json_answers_are_parsed(self) -> None:
        github, _ = self.client('{"state": "MERGED"}')
        self.assertEqual(github.pr_state(7), "MERGED")
        github, run = self.client('[{"number": 7, "url": "u"}]')
        self.assertEqual(github.open_prs("factory/001-x"), [{"number": 7, "url": "u"}])
        self.assertEqual(github.queued_issues("factory"), [{"number": 7, "url": "u"}])
        self.assertIn("@me", run.calls[1][0])


if __name__ == "__main__":
    unittest.main()
