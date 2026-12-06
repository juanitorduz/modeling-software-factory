"""Tests for the job command line, end to end. No network: gh and remote git are faked."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "factory"))

from factorylib import commands, shell
from factorylib.gate import Check, Result, checks_md
from factorylib.github import MARKER, repo_slug
from factorylib.jobs import JobStore
from factorylib.stages import TRANSITIONS

type Json = dict[str, Any]  # an issue, a PR or a job, as JSON data

ROOT = Path(__file__).resolve().parents[1]
# The complete set of gh calls job may make (Contracts).
GH_ALLOWED = {
    ("api", "user"),
    ("issue", "list"), ("issue", "view"), ("issue", "comment"), ("issue", "edit"), ("issue", "create"),
    ("pr", "list"), ("pr", "view"), ("pr", "create"), ("pr", "edit"), ("pr", "comment"), ("pr", "close"),
}
REMOTE_GIT = {"fetch", "push", "pull"}


def sh(*cmd: str, cwd: str | Path) -> str:
    """Run a command in `cwd`, raise when it fails, and return its stripped stdout."""
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Sandbox:
    """A temp git repo with a copy of ``factory/``, a fake GitHub and a recorder.

    The job code runs in process, through ``commands.main``. Every command it
    starts goes to `run`, which records it, answers ``gh`` and remote git from
    memory, and lets local git run for real.

    Parameters
    ----------
    test : unittest.TestCase
        The test that owns the sandbox. `close` runs when the test ends.
    remotes : dict[str, str] or None
        Remote names and URLs. None means ``origin`` at ``o/r``.
    **config : str or int
        Values to change in the copy of ``config.json``.
    """

    def __init__(self, test: unittest.TestCase, remotes: dict[str, str] | None = None, **config: str | int) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        test.addCleanup(self.close)
        self.repo = self.tmp / "proj"
        self.script = self.repo / "factory" / "bin" / "job"
        shutil.copytree(ROOT / "factory", self.repo / "factory", ignore=shutil.ignore_patterns("jobs", "__pycache__"))
        roles = self.repo / "factory" / "roles"
        roles.mkdir(exist_ok=True)
        for name in ("code", "modeling", "security"):
            (roles / f"reviewer-{name}.md").write_text("role\n")
        (self.repo / ".gitignore").write_text("factory/jobs/\n")
        path = self.repo / "factory" / "config.json"
        cfg = json.loads(path.read_text())
        cfg.update({"worktree_root": str(self.tmp / "wt"), "concurrency": 3}, **config)
        path.write_text(json.dumps(cfg))
        self.base = cfg["base_branch"]
        base_ref = f"refs/remotes/{cfg['base_remote']}/{self.base}"
        sh("git", "init", "-q", "-b", self.base, cwd=self.repo)
        for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            sh("git", "config", key, value, cwd=self.repo)
        for name, url in (remotes or {"origin": "https://github.com/o/r.git"}).items():
            sh("git", "remote", "add", name, url, cwd=self.repo)
        sh("git", "add", "-A", cwd=self.repo)
        sh("git", "commit", "-q", "-m", "base", cwd=self.repo)
        # The fetch is faked, so the remote-tracking ref is made by hand.
        sh("git", "update-ref", base_ref, "HEAD", cwd=self.repo)

        # `main` sets GH_REPO and, under `uv run`, takes the virtual environment out of the process environment.
        self.env = {key: os.environ.get(key) for key in ("GH_REPO", "VIRTUAL_ENV", "PATH")}

        self.user = "juan"
        self.calls: list[tuple[list[str], str | None]] = []  # (argv, GH_REPO at the time)
        self.issues: dict[int, Json] = {}
        self.prs: dict[int, Json] = {}
        self.pull_ok = True
        self.clock = 0
        self.fail: list[tuple[str, ...]] = []  # argv prefixes; each makes the next matching call fail once

    def close(self) -> None:
        """Put the environment back and delete the temp folder."""
        for key, value in self.env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.tmp)

    # ---- The recorder ----

    def run(self, cmd: list[str], cwd: str | Path, check: bool = True) -> subprocess.CompletedProcess[str]:
        """Record a command, check its folder, then fake it or run it; the `shell.Run` the job code gets."""
        self.calls.append((list(cmd), os.environ.get("GH_REPO")))
        # What reads or moves the job's branch runs in its worktree. Everything else runs in the
        # main checkout: every gh call, and the git commands that make, remove or name a branch.
        in_worktree = cmd[0] == "git" and (cmd[1] in {"status", "rev-list", "rev-parse", "pull"}
                                           or (cmd[1] == "push" and "--delete" not in cmd))
        if in_worktree:
            assert Path(cwd).parent == self.tmp / "wt", f"{cmd} ran in {cwd}, not in a job worktree"
        else:
            assert Path(cwd) == self.repo, f"{cmd} ran in {cwd}, not in the main checkout"
        for prefix in self.fail:
            if tuple(cmd[:len(prefix)]) == prefix:
                self.fail.remove(prefix)
                if check:
                    raise shell.Refused(f"`{' '.join(cmd)}` failed: no network")
                return subprocess.CompletedProcess(cmd, 1, "", "no network")
        if cmd[0] == "gh":
            return subprocess.CompletedProcess(cmd, 0, self.gh(cmd[1:]), "")
        if cmd[0] == "git" and cmd[1] in REMOTE_GIT:
            code = 0 if cmd[1] != "pull" or self.pull_ok else 1
            if code and check:
                raise shell.Refused("pull failed")
            return subprocess.CompletedProcess(cmd, code, "", "fatal: Not possible to fast-forward" if code else "")
        return shell.run(cmd, cwd=cwd, check=check)

    def gh(self, a: list[str]) -> str:
        """Answer one `gh` call, given its arguments, from the issues and PRs in memory."""

        def opt(name: str) -> str | None:
            """Return the value after an option, or None when the option is absent."""
            return a[a.index(name) + 1] if name in a else None

        def arg(name: str) -> str:
            """Return the value after an option the call must have."""
            return a[a.index(name) + 1]

        def pick(obj: Json) -> Json:
            """Keep only the fields the command asked for with ``--json``."""
            return {k: obj[k] for k in arg("--json").split(",")}

        key = tuple(a[:2])
        if key == ("api", "user"):
            return self.user + "\n"
        if key == ("issue", "list"):
            assert opt("--assignee") in {None, "@me"}, a
            return json.dumps([pick(i) for i in sorted(self.issues.values(), key=lambda i: -i["number"])  # newest first
                               if i["state"] == "OPEN"
                               and opt("--label") in {lab["name"] for lab in i["labels"]} | {None}
                               and (opt("--assignee") is None or self.user in {x["login"] for x in i["assignees"]})])
        if key == ("issue", "view"):
            return json.dumps(pick(self.issues[int(a[2])]))
        if key == ("issue", "comment"):
            self.clock += 1
            self.issues[int(a[2])]["comments"].append(
                {"author": {"login": self.user}, "body": opt("--body"), "createdAt": f"2026-01-01T00:00:{self.clock:02d}Z"})
            return ""
        if key == ("issue", "edit"):
            issue = self.issues[int(a[2])]
            gone = set((opt("--remove-label") or "").split(","))
            issue["labels"] = [lab for lab in issue["labels"] if lab["name"] not in gone]
            if opt("--add-label"):
                issue["labels"].append({"name": opt("--add-label")})
            issue["title"] = opt("--title") or issue["title"]
            issue["body"] = opt("--body") or issue["body"]
            return ""
        if key == ("issue", "create"):
            n = max(self.issues, default=0) + 1
            self.add_issue(n, arg("--title"), labels=tuple(filter(None, [opt("--label")])),
                           assignees=tuple(filter(None, [opt("--assignee")])))
            self.issues[n]["author"] = {"login": self.user}
            self.issues[n]["body"] = arg("--body")
            return self.issues[n]["url"] + "\n"
        if key == ("pr", "list"):
            return json.dumps([pick(p) for p in self.prs.values()
                               if p["head"] == opt("--head") and p["state"] == "OPEN"])
        if key == ("pr", "view"):
            return json.dumps(pick(self.prs[int(a[2])]))
        if key == ("pr", "create"):
            n = self.add_pr(max(self.prs, default=40) + 1, arg("--head").split(":")[-1], arg("--body"))
            return self.prs[n]["url"] + "\n"
        if key == ("pr", "edit"):
            self.prs[int(a[2])]["body"] = opt("--body")
            return ""
        if key == ("pr", "comment"):
            self.prs[int(a[2])]["comments"].append(opt("--body"))
            return ""
        if key == ("pr", "close"):
            self.prs[int(a[2])]["state"] = "CLOSED"
            return ""
        raise AssertionError(f"gh call outside the contract: {a!r}")

    def add_pr(self, n: int, head: str, body: str = "") -> int:
        """Put an open draft PR on the fake GitHub and return its number."""
        self.prs[n] = {"number": n, "url": f"https://github.com/o/r/pull/{n}", "state": "OPEN",
                       "isDraft": True, "head": head, "body": body, "comments": []}
        return n

    def add_issue(self, n: int, title: str = "X", labels: tuple[str, ...] = ("factory",),
                  assignees: tuple[str, ...] = ("juan",)) -> None:
        """Put an open issue on the fake GitHub, by default one the factory accepts."""
        self.issues[n] = {
            "number": n, "title": title, "body": "Please add it.", "author": {"login": "ann"},
            "labels": [{"name": lab} for lab in labels], "state": "OPEN",
            "url": f"https://github.com/o/r/issues/{n}", "comments": [],
            "assignees": [{"login": a} for a in assignees],
        }

    # ---- Reading the record ----

    def cmds(self, *prefix: str, since: int = 0) -> list[list[str]]:
        """Return the recorded commands that start with `prefix`, from call number `since` on."""
        return [c for c, _ in self.calls[since:] if tuple(c[:len(prefix)]) == prefix]

    def labels(self, n: int) -> set[str]:
        """Return the names of the labels on an issue."""
        return {lab["name"] for lab in self.issues[n]["labels"]}

    def queue(self) -> dict[int, list[str]]:
        """`job queue` as {issue number: row}."""
        rows = [line.split("\t") for line in self.ok("queue").splitlines()]
        return {int(r[1]): r for r in rows}

    def state(self, job_id: str) -> Json:
        """Return a job's ``job.json`` as it is on disk."""
        return json.loads((self.dir(job_id) / "job.json").read_text())

    def dir(self, job_id: str) -> Path:
        """Return a job's folder."""
        return self.repo / "factory" / "jobs" / job_id

    # ---- Driving a job ----

    def cli(self, *args: str, stdin: str = "") -> tuple[str | int | None, str, str]:
        """Run a job command. Returns (exit code, stdout, stderr).

        Also checks the rule that makes a move safe to repeat: a comment of
        the factory is the last call of its command.
        """
        out, err = io.StringIO(), io.StringIO()
        code: str | int | None = 0
        start = len(self.calls)
        old_stdin, sys.stdin = sys.stdin, io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                commands.main(list(args), self.script, run=self.run)
        except SystemExit as e:
            code = e.code
        finally:
            sys.stdin = old_stdin
        marked = [i for i, (cmd, _) in enumerate(self.calls)
                  if i >= start and cmd[0] == "gh" and cmd[2] == "comment"
                  and cmd[cmd.index("--body") + 1].startswith(MARKER)]
        assert marked in ([], [len(self.calls) - 1]), \
            f"`job {' '.join(args)}` made calls after its comment: {self.calls[marked[0] + 1:]}"
        return code, out.getvalue(), err.getvalue()

    def ok(self, *args: str, stdin: str = "") -> str:
        """Run a job command that must succeed, and return its stdout."""
        code, out, err = self.cli(*args, stdin=stdin)
        assert code == 0, f"job {' '.join(args)} failed: {err}"
        return out

    def create(self, n: int, title: str = "X") -> str:
        """Add an issue and create its job. Returns the job id."""
        self.add_issue(n, title)
        return self.ok("create", str(n)).strip()

    def intake(self, job_id: str, decision: str = "ACCEPT", surfaces: str = "modeling", rescoped: str = "no") -> None:
        """Write the job's ``intake.md``, as the intake agent does."""
        (self.dir(job_id) / "intake.md").write_text(
            f"DECISION: {decision}\nRESCOPED: {rescoped}\nRISK: low\nSURFACES: {surfaces}\n\nWhat intake says.\n")

    def build(self, job_id: str, status: str = "STATUS: READY") -> None:
        """Commit a change and write ``build.md`` and ``pr.md``, as the builder does."""
        wt = self.state(job_id)["worktree"]
        self.clock += 1
        (Path(wt) / "change.txt").write_text(f"{self.clock}\n")
        sh("git", "add", "-A", cwd=wt)
        sh("git", "commit", "-q", "-m", "work", cwd=wt)
        (self.dir(job_id) / "build.md").write_text(status + "\n\n## Blocked\nNeeds a decision.\n")
        (self.dir(job_id) / "pr.md").write_text("## What changed\nThe thing.\n")

    def gate(self, job_id: str, verdict: str = "PASS") -> None:
        """Write ``checks.md`` for the job's HEAD, as the gate does."""
        j = self.state(job_id)
        head = sh("git", "rev-parse", "HEAD", cwd=j["worktree"])
        (self.dir(job_id) / f"round-{j['round']}" / "checks.md").write_text(
            f"GATE: {verdict}\nCOMMIT: {head}\n\nlog\n")

    def review(self, job_id: str, **verdicts: str) -> None:
        """Write one review per reviewer of the round; PASS unless `verdicts` says otherwise."""
        j = self.state(job_id)
        for r in j["agents"]["reviewers"]:
            (self.dir(job_id) / f"round-{j['round']}" / f"review-{r}.md").write_text(
                f"VERDICT: {verdicts.get(r, 'PASS')}\n\n## Summary\n- fine\n")

    def to_build(self, n: int, title: str = "X", **intake: str) -> str:
        """Take a new issue through intake and spec. Returns the job id, in ``build``."""
        job_id = self.create(n, title)
        self.intake(job_id, **intake)
        self.ok("advance", job_id, "spec")
        (self.dir(job_id) / "spec.md").write_text("# Add the thing\n\n## Test scope\n```\nnone: docs only\n```\n")
        self.ok("advance", job_id, "build")
        return job_id

    def round(self, job_id: str, **verdicts: str) -> None:
        """Take the job from build through the gate to review, with the reviews written."""
        self.build(job_id)
        self.ok("advance", job_id, "gate")
        self.gate(job_id)
        self.ok("advance", job_id, "review")
        self.review(job_id, **verdicts)

    def to_review(self, n: int, title: str = "X", **verdicts: str) -> str:
        """Take a new issue to ``review``, with the reviews written. Returns the job id."""
        job_id = self.to_build(n, title)
        self.round(job_id, **verdicts)
        return job_id

    def to_merged(self, n: int, title: str = "X") -> str:
        """Take a new issue to ``merged``: every review passes and a person merges the PR. Returns the job id."""
        job_id = self.to_review(n, title)
        self.ok("advance", job_id, "needs-human")
        self.prs[self.state(job_id)["pr"]]["state"] = "MERGED"
        self.issues[n]["state"] = "CLOSED"  # the PR says "Closes #n"
        self.ok("advance", job_id, "merged")
        return job_id

    def groom_dir(self, groom_id: str) -> Path:
        """Return a groom's folder."""
        return self.repo / "factory" / "jobs" / "grooms" / groom_id

    def groomed(self, groom_id: str, title: str = "Weekly seasonality") -> None:
        """Write what the groomer, the groom-reviewer and the groom-consolidator write, ready to publish."""
        d = self.groom_dir(groom_id)
        (d / "design.md").write_text("STATUS: READY\n\n## Design\nA weekly term.\n")
        (d / "review.md").write_text("VERDICT: PASS\n")
        (d / "groomed.md").write_text(f"# {title}\n\n## Problem\nNo weekly term.\n")


class JobTest(unittest.TestCase):
    """The job command line on a `Sandbox`, one path or rule per test."""

    def test_walk_every_path(self) -> None:
        f = Sandbox(self, max_rounds=3)

        # Accept to READY, then a person merges the PR on GitHub.
        a = f.to_review(1, "Alpha")
        f.ok("advance", a, "needs-human")
        self.assertEqual(f.state(a)["agents"]["reviewers"], ["code", "modeling"])
        self.assertTrue((f.dir(a) / "decision.md").read_text().startswith("READY\n"))
        f.prs[f.state(a)["pr"]]["state"] = "MERGED"
        f.ok("queue")
        self.assertEqual(f.state(a)["stage"], "merged")
        self.assertFalse(Path(f.state(a)["worktree"]).exists())
        self.assertNotIn("factory:needs-human", f.labels(1))
        self.assertIn(["git", "push", "origin", "--delete", "factory/" + a], f.cmds("git", "push"))

        # A failed gate, then CHANGES rounds to ESCALATE, feedback, READY, reject.
        b = f.to_build(2, "Beta")
        f.build(b)
        f.ok("advance", b, "gate")
        f.gate(b, "FAIL")
        f.ok("advance", b, "build")
        f.round(b, modeling="CHANGES")
        self.assertNotEqual(f.cli("advance", b, "needs-human")[0], 0)  # rounds remain
        f.ok("advance", b, "build")
        f.round(b, modeling="CHANGES")
        self.assertNotEqual(f.cli("advance", b, "build")[0], 0)  # last round
        f.ok("advance", b, "needs-human")
        decision = (f.dir(b) / "decision.md").read_text()
        self.assertTrue(decision.startswith("ESCALATE\n"))
        self.assertIn("- code: PASS, round 3", decision)
        self.assertIn("- modeling: CHANGES, round 3", decision)
        f.ok("feedback", b, stdin="Use the other prior.")
        self.assertEqual(f.state(b)["stage"], "build")
        self.assertTrue((f.dir(b) / "feedback-1.md").exists())
        self.assertNotIn("factory:needs-human", f.labels(2))
        f.round(b)
        f.ok("advance", b, "needs-human")
        f.ok("reject", b, stdin="Not this way.")
        self.assertEqual(f.state(b)["stage"], "rejected")
        self.assertEqual(f.prs[f.state(b)["pr"]]["state"], "CLOSED")
        self.assertEqual(f.labels(2), set())

        # Needs-info with an answer, then a blocked build.
        c = f.create(3, "Gamma")
        f.intake(c, "NEEDS-INFO")
        f.ok("advance", c, "needs-info")
        self.assertIn("factory:needs-info", f.labels(3))
        f.ok("answer", c, stdin="Weekly data.")
        self.assertNotIn("factory:needs-info", f.labels(3))
        self.assertIn("Weekly data.", (f.dir(c) / "issue.md").read_text())
        f.intake(c, surfaces="none")
        f.ok("advance", c, "spec")
        self.assertEqual(f.state(c)["agents"]["reviewers"], ["code"])
        (f.dir(c) / "spec.md").write_text("# Gamma\n")
        f.ok("advance", c, "build")
        f.build(c, "STATUS: BLOCKED")
        f.ok("advance", c, "needs-human")
        self.assertTrue((f.dir(c) / "decision.md").read_text().startswith("ESCALATE\n"))
        self.assertIsNone(f.state(c)["pr"])

        # Intake rejects.
        d = f.create(4, "Delta")
        f.intake(d, "REJECT")
        f.ok("advance", d, "rejected")
        self.assertFalse(Path(f.state(d)["worktree"]).exists())

        self.assertEqual(set(TRANSITIONS["review"]), {"build", "needs-human"})
        for cmd, _ in f.calls:
            self.assertNotIn("merge", cmd)
            self.assertNotIn("pr ready", " ".join(cmd[:3]))
            if cmd[0] == "gh":
                self.assertIn(tuple(cmd[1:3]), GH_ALLOWED, cmd)
        for cmd in f.cmds("gh", "pr", "create"):
            self.assertIn("--draft", cmd)
        pushes = f.cmds("git", "push")
        self.assertTrue(pushes)
        for cmd in pushes:
            for arg in cmd[2:]:
                self.assertFalse(arg == f.base or arg.endswith(":" + f.base) or arg.endswith("/" + f.base), cmd)

    def test_worktree_exists_before_intake(self) -> None:
        f = Sandbox(self)
        # The main checkout sits on a feature branch, ahead of the base.
        base = sh("git", "rev-parse", "origin/main", cwd=f.repo)
        sh("git", "checkout", "-q", "-b", "feature", cwd=f.repo)
        sh("git", "commit", "-q", "--allow-empty", "-m", "feature work", cwd=f.repo)
        job_id = f.create(1)
        j = f.state(job_id)
        self.assertEqual(j["stage"], "intake")
        self.assertEqual(j["worktree"], str(f.tmp / "wt" / ("proj-" + job_id)))
        self.assertEqual(sh("git", "rev-parse", "HEAD", cwd=j["worktree"]), base)
        self.assertNotEqual(sh("git", "rev-parse", "HEAD", cwd=f.repo), base)
        self.assertEqual(sh("git", "branch", "--show-current", cwd=j["worktree"]), "factory/" + job_id)
        self.assertEqual(f.cmds("git", "fetch"), [["git", "fetch", "origin", "main"]])
        self.assertIn("--no-track", f.cmds("git", "worktree", "add")[0])

    def test_pr_only_after_reviews(self) -> None:
        for verdict, first in (("PASS", "READY"), ("CHANGES", "ESCALATE")):
            with self.subTest(first):
                f = Sandbox(self, max_rounds=1)
                job_id = f.to_review(1, modeling=verdict)
                self.assertEqual(f.cmds("git", "push"), [])
                self.assertEqual(f.cmds("gh", "pr"), [])
                f.ok("advance", job_id, "needs-human")
                self.assertEqual(f.cmds("git", "push"), [["git", "push", "origin", "factory/" + job_id]])
                (create,) = f.cmds("gh", "pr", "create")
                self.assertIn("--draft", create)
                self.assertEqual(create[create.index("--title") + 1], "Add the thing")
                self.assertEqual(create[create.index("--head") + 1], "factory/" + job_id)
                self.assertEqual(first_line(f.dir(job_id) / "decision.md"), first)
                j = f.state(job_id)
                self.assertEqual((j["stage"], j["pr"]), ("needs-human", 41))
                self.assertTrue(f.prs[41]["isDraft"])

    def test_pr_reused_after_crash(self) -> None:
        f = Sandbox(self)
        job_id = f.to_review(1)
        self.assertIsNone(f.state(job_id)["pr"])
        f.add_pr(7, "factory/" + job_id, "old body")
        f.ok("advance", job_id, "needs-human")
        self.assertEqual(f.cmds("gh", "pr", "create"), [])
        self.assertEqual(f.state(job_id)["pr"], 7)
        self.assertEqual(f.state(job_id)["pr_url"], "https://github.com/o/r/pull/7")
        self.assertTrue(f.prs[7]["body"].startswith("Closes #1\n"))

    def test_fork_pr_head(self) -> None:
        f = Sandbox(self, remotes={"upstream": "https://github.com/pyro-ppl/numpyro.git",
                                   "origin": "git@github.com:alice/numpyro.git"},
                    base_remote="upstream", push_remote="origin", base_branch="master")
        f.ok("--help")  # the start-up sets GH_REPO, whatever the command
        self.assertEqual(os.environ["GH_REPO"], "pyro-ppl/numpyro")
        self.assertEqual(repo_slug("upstream", f.repo, f.run), "pyro-ppl/numpyro")
        self.assertEqual(repo_slug("origin", f.repo, f.run), "alice/numpyro")
        job_id = f.to_review(1)
        self.assertEqual(job_id, "001-x")
        f.ok("advance", job_id, "needs-human")
        (create,) = f.cmds("gh", "pr", "create")
        self.assertEqual(create[create.index("--head") + 1], "alice:factory/001-x")
        self.assertEqual(create[create.index("--base") + 1], "master")
        self.assertEqual(f.cmds("git", "fetch"), [["git", "fetch", "upstream", "master"]])
        self.assertEqual(f.cmds("git", "push"), [["git", "push", "origin", "factory/001-x"]])
        self.assertTrue(all(repo == "pyro-ppl/numpyro" for cmd, repo in f.calls if cmd[0] == "gh"))

    def test_rescoped_body_says_part_of(self) -> None:
        f = Sandbox(self)
        for n, rescoped, start in ((1, "yes", "Part of #1\n\n"), (2, "no", "Closes #2\n\n")):
            job_id = f.to_build(n, rescoped=rescoped)
            f.round(job_id)
            f.ok("advance", job_id, "needs-human")
            body = f.prs[f.state(job_id)["pr"]]["body"]
            self.assertTrue(body.startswith(start), body)
            self.assertIn("## What changed", body)

    def model_checks_body(self, f: Sandbox, n: int, model: str) -> str:
        """Open the PR of issue `n` after a gate whose model check ended as `model`, and return its body.

        ``checks.md`` is the text the gate writes: 60 checks when the model
        check ran. Its log part holds the same heading, because a test on the
        branch could print it.
        """
        job_id = f.to_build(n)
        f.build(job_id)
        f.ok("advance", job_id, "gate")
        result = Result(
            job_id=job_id, round=1, commit=sh("git", "rev-parse", "HEAD", cwd=f.state(job_id)["worktree"]),
            seconds=1, package=None, protected=[], scope=[], steps={"checks.sh": 0, "model check": 0},
            dirty=[], problems=[], log="## Model checks\n- `forged`: pass (required)\n", model=model,
            checks=[Check(f"c{i}", True, True, None, None) for i in range(60)] if model == "run" else [],
        )
        (f.dir(job_id) / "round-1" / "checks.md").write_text(checks_md(result))
        f.ok("advance", job_id, "review")
        f.review(job_id)
        f.ok("advance", job_id, "needs-human")
        return f.prs[f.state(job_id)["pr"]]["body"]

    def test_pr_body_carries_the_model_checks_of_the_gate(self) -> None:
        f = Sandbox(self, model_check_command="uv run python eval/check.py")
        body = self.model_checks_body(f, 1, "run")
        head = sh("git", "rev-parse", "--short=7", "HEAD", cwd=f.state("001-x")["worktree"])
        self.assertIn(f"## What changed\nThe thing.\n\n## Model checks (gate, commit {head})\n\n- `c0`: pass (required)\n", body)
        # The first 50, and a count of the rest.
        self.assertTrue(body.endswith("- `c49`: pass (required)\n- and 10 more\n"), body[-200:])
        self.assertNotIn("forged", body)

    def test_pr_body_says_when_the_model_check_was_skipped(self) -> None:
        f = Sandbox(self, model_check_command="uv run python eval/check.py")
        body = self.model_checks_body(f, 1, "skipped")
        self.assertTrue(body.endswith(")\n\nSkipped: every changed file matches `model_check_skip`.\n"), body)

    def test_pr_body_has_no_model_checks_without_a_command(self) -> None:
        # Without a command the gate writes no such section, so one in the log is the branch's own text.
        body = self.model_checks_body(Sandbox(self), 1, "off")
        self.assertEqual(body, "Closes #1\n\n## What changed\nThe thing.\n")

    def test_create_needs_label_and_assignee(self) -> None:
        f = Sandbox(self)
        f.add_issue(1, assignees=("someone-else",))
        f.add_issue(2, labels=())
        for n, why in ((1, "assigned"), (2, "labeled")):
            code, _, err = f.cli("create", str(n))
            self.assertNotEqual(code, 0)
            self.assertIn(why, err)
        with JobStore(f.repo / "factory" / "jobs") as store:
            self.assertEqual(store.all(), [])
        self.assertEqual(f.cmds("git", "worktree"), [])
        f.ok("queue")
        (listing,) = f.cmds("gh", "issue", "list")
        self.assertEqual(listing[listing.index("--assignee") + 1], "@me")
        self.assertEqual(listing[listing.index("--label") + 1], "factory")

    def test_unknown_surface_refused(self) -> None:
        f = Sandbox(self)
        job_id = f.create(1)
        f.intake(job_id, surfaces="ui")
        code, _, err = f.cli("advance", job_id, "spec")
        self.assertNotEqual(code, 0)
        for name in ("code", "modeling", "security"):
            self.assertIn(f"reviewer-{name}.md", err)
        self.assertEqual(f.state(job_id)["stage"], "intake")
        self.assertEqual(f.cmds("gh", "issue", "comment"), [])
        # A capital letter still names the role file, in lower case.
        f.intake(job_id, surfaces="Modeling, Security")
        f.ok("advance", job_id, "spec")
        self.assertEqual(f.state(job_id)["agents"]["reviewers"], ["code", "modeling", "security"])

    def test_feedback_refuses_diverged_branch(self) -> None:
        f = Sandbox(self)
        job_id = f.to_review(1)
        f.ok("advance", job_id, "needs-human")
        f.pull_ok = False
        code, _, err = f.cli("feedback", job_id, stdin="Try again.")
        self.assertNotEqual(code, 0)
        self.assertIn("fast-forward", err)
        self.assertEqual(f.cmds("git", "pull"), [["git", "pull", "--ff-only", "origin", "factory/" + job_id]])
        self.assertEqual(f.state(job_id)["stage"], "needs-human")
        self.assertEqual(list(f.dir(job_id).glob("feedback-*.md")), [])
        f.pull_ok = True
        f.ok("feedback", job_id, stdin="Try again.")
        self.assertEqual(f.state(job_id)["stage"], "build")

    def test_answer_posts_unmarked(self) -> None:
        f = Sandbox(self)
        job_id = f.create(1)
        f.intake(job_id, "NEEDS-INFO")
        f.ok("advance", job_id, "needs-info")
        mark = len(f.calls)
        f.ok("answer", job_id, stdin="Use weekly data.\n")
        ((cmd, repo),) = [(c, r) for c, r in f.calls[mark:] if c[:3] == ["gh", "issue", "comment"]]
        body = cmd[cmd.index("--body") + 1]
        self.assertEqual(body, "Use weekly data.")
        self.assertFalse(body.startswith(MARKER))
        self.assertEqual(repo, "o/r")
        self.assertEqual(f.state(job_id)["stage"], "intake")

    def test_needs_human_labels_and_comments(self) -> None:
        f = Sandbox(self, max_rounds=1)

        ready = f.to_review(1, "Ready")
        mark = len(f.calls)
        f.ok("advance", ready, "needs-human")
        self.assertIn("factory:needs-human", f.labels(1))
        self.assertEqual(f.cmds("gh", "pr", "comment", since=mark), [])
        self.assertEqual(f.cmds("gh", "issue", "comment", since=mark), [])

        esc = f.to_review(2, "Escalate", code="CHANGES", modeling="CHANGES")
        mark = len(f.calls)
        f.ok("advance", esc, "needs-human")
        self.assertIn("factory:needs-human", f.labels(2))
        self.assertEqual(f.cmds("gh", "issue", "comment", since=mark), [])
        (text,) = f.prs[f.state(esc)["pr"]]["comments"]
        self.assertIn("Draft, not ready: the code, modeling review still asks for changes.", text)
        self.assertNotIn("round-", text)
        self.assertNotIn(str(f.tmp), text)

        # Blocked with no PR: the decision goes on the issue.
        blocked = f.to_build(3, "Blocked")
        f.build(blocked, "STATUS: BLOCKED")
        mark = len(f.calls)
        f.ok("advance", blocked, "needs-human")
        self.assertIn("factory:needs-human", f.labels(3))
        self.assertEqual(f.cmds("gh", "pr", since=mark), [])
        self.assertEqual(f.cmds("git", "push", since=mark), [])
        self.assertIn("Needs a decision.", f.issues[3]["comments"][-1]["body"])

        # Blocked after an earlier round opened a PR: the decision goes on the PR.
        f.ok("feedback", ready, stdin="One more thing.")
        f.build(ready, "STATUS: BLOCKED")
        mark = len(f.calls)
        f.ok("advance", ready, "needs-human")
        self.assertEqual(f.cmds("gh", "issue", "comment", since=mark), [])
        self.assertEqual(f.cmds("git", "push", since=mark), [])
        self.assertIn("Needs a decision.", f.prs[f.state(ready)["pr"]]["comments"][-1])
        self.assertIn("factory:needs-human", f.labels(1))

        # The gate failed in the last round: the decision goes on the issue, with no push and no PR.
        failed = f.to_build(4, "Failed")
        f.build(failed)
        f.ok("advance", failed, "gate")
        f.gate(failed, "FAIL")
        mark = len(f.calls)
        f.ok("advance", failed, "needs-human")
        self.assertEqual(f.cmds("git", "push", since=mark), [])
        self.assertEqual(f.cmds("gh", "pr", since=mark), [])
        self.assertIsNone(f.state(failed)["pr"])
        self.assertIn("The gate failed", f.issues[4]["comments"][-1]["body"])
        self.assertIn("factory:needs-human", f.labels(4))

    def test_job_refuses_linked_worktree_copy(self) -> None:
        f = Sandbox(self)
        linked = f.tmp / "linked"
        sh("git", "worktree", "add", "-q", "-b", "side", str(linked), cwd=f.repo)
        outside = f.tmp / "outside"
        outside.mkdir()
        res = subprocess.run([sys.executable, str(linked / "factory" / "bin" / "job"), "--help"],
                             cwd=outside, capture_output=True, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn(str(f.repo / "factory" / "bin" / "job"), res.stdout + res.stderr)
        res = subprocess.run([sys.executable, str(f.repo / "factory" / "bin" / "job"), "--help"],
                             cwd=outside, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("job answer", res.stdout)
        # The main checkout switches to a branch from before the install: only the folder stays.
        (f.repo / "factory" / "bin" / "job").unlink()
        res = subprocess.run([sys.executable, str(linked / "factory" / "bin" / "job"), "queue"],
                             cwd=outside, capture_output=True, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("linked worktree", res.stderr)

    def test_queue_holds_and_answer_waits_for_a_slot(self) -> None:
        f = Sandbox(self, concurrency=1)
        asked = f.create(1, "Asked")
        f.intake(asked, "NEEDS-INFO")
        f.ok("advance", asked, "needs-info")
        busy = f.create(2, "Busy")
        f.add_issue(3, "Later")
        self.assertEqual({n: r[0] for n, r in f.queue().items()}, {1: "wait", 2: "resume", 3: "hold"})

        mark = len(f.calls)
        code, _, err = f.cli("answer", asked, stdin="Weekly data.")
        self.assertNotEqual(code, 0)
        self.assertIn("concurrency 1 reached", err)
        self.assertEqual(f.cmds("gh", "issue", "comment", since=mark), [])
        self.assertEqual(f.state(asked)["stage"], "needs-info")

        # The author replied, but the slot is still taken.
        f.issues[1]["comments"].append({"author": {"login": "ann"}, "body": "Weekly.", "createdAt": "2026-01-02T00:00:00Z"})
        self.assertEqual({n: r[0] for n, r in f.queue().items()}, {1: "hold", 2: "resume", 3: "hold"})
        f.ok("reject", busy, stdin="Not now.")
        self.assertEqual({n: r[0] for n, r in f.queue().items()}, {1: "resume", 3: "hold"})
        f.ok("answer", asked, stdin="Weekly data.")
        self.assertEqual(f.state(asked)["stage"], "intake")

    def test_gh_failure_leaves_needs_info_movable(self) -> None:
        f = Sandbox(self)
        job_id = f.create(1)
        f.intake(job_id, "NEEDS-INFO")
        # The label call fails: no comment went out, so the next try posts only one.
        f.fail.append(("gh", "issue", "edit"))
        self.assertNotEqual(f.cli("advance", job_id, "needs-info")[0], 0)
        self.assertEqual(f.cmds("gh", "issue", "comment"), [])
        f.ok("advance", job_id, "needs-info")
        self.assertEqual(len(f.cmds("gh", "issue", "comment")), 1)
        # The issue fetch fails on the way back: intake.md is still in place.
        f.fail.append(("gh", "issue", "view"))
        self.assertNotEqual(f.cli("advance", job_id, "intake")[0], 0)
        self.assertEqual(f.state(job_id)["stage"], "needs-info")
        self.assertTrue((f.dir(job_id) / "intake.md").exists())
        f.ok("advance", job_id, "intake")
        self.assertEqual(f.state(job_id)["stage"], "intake")
        self.assertEqual([p.name for p in f.dir(job_id).glob("intake*.md")], ["intake-1.md"])

    def test_reject_from_build_frees_the_slot(self) -> None:
        f = Sandbox(self, concurrency=1)
        job_id = f.to_build(1, "Stuck")
        worktree = f.state(job_id)["worktree"]
        f.add_issue(2, "Next")
        self.assertNotEqual(f.cli("create", "2")[0], 0)
        f.issues[1]["state"] = "CLOSED"
        rows = f.queue()
        self.assertEqual((rows[1][0], rows[2][0]), ("skip", "hold"))
        self.assertIn("job reject", rows[1][4])

        f.ok("reject", job_id, stdin="The issue was closed.")
        self.assertEqual(f.state(job_id)["stage"], "rejected")
        self.assertFalse(Path(worktree).exists())
        self.assertNotIn("factory", f.labels(1))
        self.assertIn("The issue was closed.", f.issues[1]["comments"][-1]["body"])
        self.assertIn(["git", "push", "origin", "--delete", "factory/" + job_id], f.cmds("git", "push"))
        self.assertEqual(f.queue()[2][0], "new")
        f.ok("create", "2")

    def test_base_branch_in_job_json_is_refused(self) -> None:
        f = Sandbox(self)
        job_id = f.to_review(1)
        path = f.dir(job_id) / "job.json"
        for branch in ("main", "feature"):
            path.write_text(json.dumps(dict(f.state(job_id), branch=branch)))
            for args in (("advance", job_id, "needs-human"), ("reject", job_id)):
                code, _, err = f.cli(*args, stdin="No.")
                self.assertNotEqual(code, 0)
                self.assertIn("not a job branch", err)
        self.assertEqual(f.cmds("git", "push"), [])
        self.assertEqual(f.cmds("gh", "pr"), [])
        self.assertEqual(f.state(job_id)["stage"], "review")

    def test_all_reviews_pass_comment_after_escalate(self) -> None:
        f = Sandbox(self, max_rounds=1)
        job_id = f.to_review(1, modeling="CHANGES")
        f.ok("advance", job_id, "needs-human")
        comments = f.prs[f.state(job_id)["pr"]]["comments"]
        self.assertEqual(len(comments), 1)
        for _ in range(2):  # the second READY in a row adds nothing
            f.ok("feedback", job_id, stdin="Fix it.")
            f.round(job_id)
            f.ok("advance", job_id, "needs-human")
            self.assertEqual(comments[1:], [MARKER + "\nAll reviews pass now."])
        self.assertEqual(first_line(f.dir(job_id) / "decision.md"), "READY")

        # A PR that never got "Draft, not ready" gets no comment.
        quiet = f.to_review(2)
        for _ in range(2):
            f.ok("advance", quiet, "needs-human")
            self.assertEqual(f.prs[f.state(quiet)["pr"]]["comments"], [])
            f.ok("feedback", quiet, stdin="One more.")
            f.round(quiet)

    def test_job_runs_through_its_shebang(self) -> None:
        f = Sandbox(self)
        res = subprocess.run([str(f.script), "--help"], cwd=f.tmp, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Usage:", res.stdout)
        self.assertIn("job answer <job>", res.stdout)
        self.assertEqual(list((f.repo / "factory").rglob("__pycache__")), [])

    def test_merged_needs_a_merged_pr_and_then_ends_the_job(self) -> None:
        f = Sandbox(self)
        job_id = f.to_review(1)
        self.assertIsNone(f.state(job_id)["ended"])
        f.ok("advance", job_id, "needs-human")
        worktree, branch = Path(f.state(job_id)["worktree"]), "factory/" + job_id
        mark = len(f.calls)
        code, _, err = f.cli("advance", job_id, "merged")
        self.assertEqual(code, 1)
        self.assertIn("the PR isn't merged", err)
        self.assertEqual(f.cmds("git", since=mark), [])
        self.assertTrue(worktree.exists())
        self.assertEqual(f.state(job_id)["stage"], "needs-human")

        f.prs[f.state(job_id)["pr"]]["state"] = "MERGED"
        mark = len(f.calls)
        f.ok("advance", job_id, "merged")
        self.assertEqual(f.cmds("git", since=mark), [
            ["git", "push", "origin", "--delete", branch],
            ["git", "worktree", "remove", "--force", str(worktree)],
            ["git", "branch", "-D", branch],
        ])
        self.assertFalse(worktree.exists())
        self.assertEqual(sh("git", "branch", "--list", branch, cwd=f.repo), "")
        job = f.state(job_id)
        self.assertEqual(job["stage"], "merged")
        self.assertRegex(job["ended"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_prune_deletes_merged_jobs_and_keeps_the_rest(self) -> None:
        f = Sandbox(self)
        part = f.to_merged(1, "Alpha")
        f.issues[1]["state"] = "OPEN"  # its PR said "Part of #1", so the merge left the issue open and labeled
        merged = f.to_merged(2, "Beta")
        worktree = f.state(merged)["worktree"]
        waiting = f.to_review(3, "Gamma")
        f.ok("advance", waiting, "needs-human")
        rejected = f.create(4, "Delta")
        f.ok("reject", rejected, stdin="Not now.")

        code, out, err = f.cli("prune", merged)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("bad arguments", err)

        mark = len(f.calls)
        self.assertEqual(f.ok("prune"),
                         f"{part}: kept, issue #1 is still open and labeled factory\n{merged}: pruned\n")
        # One read of the queue and nothing else on GitHub: no other gh call and no push.
        self.assertEqual([c[:3] for c in f.cmds("gh", since=mark)], [["gh", "issue", "list"]])
        self.assertEqual(f.cmds("git", since=mark), [
            ["git", "worktree", "remove", worktree],
            ["git", "branch", "-D", "factory/" + merged],
            ["git", "show-ref", "--verify", "--quiet", "refs/heads/factory/" + merged],
        ])
        self.assertEqual(sorted(p.name for p in (f.repo / "factory" / "jobs").iterdir()), [part, waiting, rejected])
        self.assertTrue(Path(f.state(waiting)["worktree"]).exists())
        self.assertNotIn(merged, f.ok("summary"))
        # The kept folder is what makes the next run skip issue #1.
        self.assertEqual(f.queue()[1][0], "skip")

        f.issues[1]["state"] = "CLOSED"
        self.assertEqual(f.ok("prune"), f"{part}: pruned\n")
        mark = len(f.calls)
        self.assertEqual(f.ok("prune"), "")
        self.assertEqual(f.calls[mark:], [])

    def test_prune_deletes_the_branch_of_a_worktree_folder_deleted_by_hand(self) -> None:
        f = Sandbox(self)
        job_id = f.to_review(1, "Alpha")
        f.ok("advance", job_id, "needs-human")
        shutil.rmtree(f.state(job_id)["worktree"])
        f.prs[f.state(job_id)["pr"]]["state"] = "MERGED"
        f.issues[1]["state"] = "CLOSED"
        f.ok("advance", job_id, "merged")
        # The folder was gone, so the move to merged left the branch, and git still lists the worktree.
        self.assertNotEqual(sh("git", "branch", "--list", "factory/" + job_id, cwd=f.repo), "")

        self.assertEqual(f.ok("prune"), f"{job_id}: pruned\n")
        self.assertEqual(sh("git", "branch", "--list", "factory/*", cwd=f.repo), "")
        self.assertNotIn("refs/heads/factory/", sh("git", "worktree", "list", "--porcelain", cwd=f.repo))
        self.assertFalse(f.dir(job_id).exists())

    def test_prune_refuses_what_it_cannot_safely_delete(self) -> None:
        f = Sandbox(self)
        job_id = f.to_merged(1, "Alpha")
        live = f.to_build(2, "Beta")
        f.issues[2]["state"] = "CLOSED"
        path, job = f.dir(job_id) / "job.json", f.state(job_id)
        live_path, live_job = f.dir(live) / "job.json", f.state(live)
        worktree = Path(live_job["worktree"])
        # job.json sits in a folder every agent can write to.
        for change in ({"id": ".."}, {"id": live, "branch": "factory/" + live},
                       {"branch": "main"}, {"branch": "factory/" + live}):
            with self.subTest(change=change):
                path.write_text(json.dumps(job | change))
                mark = len(f.calls)
                code, out, err = f.cli("prune")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("job.json names", err)
                self.assertEqual(f.cmds("git", since=mark), [])
                self.assertTrue(path.exists())

        # A relative worktree path: git would match it against the end of the live job's worktree path.
        path.write_text(json.dumps(job | {"worktree": worktree.name}))
        # A job that never merged keeps its work, whatever its job.json says.
        live_path.write_text(json.dumps(live_job | {"stage": "merged"}))
        code, out, err = f.cli("prune")
        self.assertEqual((code, out), (1, f"{job_id}: pruned\n"))
        self.assertIn(f"the worktree {worktree} exists", err)
        live_path.write_text(json.dumps(live_job | {"stage": "merged", "worktree": "/nonexistent/x"}))
        code, out, err = f.cli("prune")
        self.assertEqual((code, out), (1, ""))
        self.assertIn(f"can't delete the branch factory/{live}", err)
        self.assertTrue(live_path.exists())
        self.assertTrue(worktree.exists())
        self.assertNotEqual(sh("git", "branch", "--list", "factory/" + live, cwd=f.repo), "")

    def test_summary_runs_from_a_folder_outside_the_repo(self) -> None:
        f = Sandbox(self)
        job_id = f.create(1)
        outside = f.tmp / "outside"
        outside.mkdir()
        res = subprocess.run([sys.executable, str(f.script), "summary"], cwd=outside, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(job_id, res.stdout)
        self.assertIn("total $0.00", res.stdout)

    def test_no_base_remote_refuses_every_command_but_help(self) -> None:
        f = Sandbox(self, remotes={"fork": "https://github.com/o/r.git"})
        code, out, _ = f.cli("--help")
        self.assertEqual((code, out), (0, commands.USAGE + "\n"))
        for args in (("summary",), ("no-such-command",)):
            code, _, err = f.cli(*args)
            self.assertEqual(code, 1)
            self.assertIn("git remote get-url origin", err)
        self.assertEqual(f.calls, [])

    def test_groom_a_prompt_creates_an_issue_nobody_queued(self) -> None:
        f = Sandbox(self)
        groom_id = f.ok("groom", stdin="Add weekly seasonality\nto the model.\n").strip()
        self.assertEqual(groom_id, "001-add-weekly-seasonality")
        d = f.groom_dir(groom_id)
        self.assertIn("> to the model.", (d / "input.md").read_text())
        worktree = Path(json.loads((d / "groom.json").read_text())["worktree"])
        self.assertEqual(sh("git", "status", "--porcelain", cwd=worktree), "")

        (d / "design.md").write_text("STATUS: QUESTIONS\n\n## Questions\n1. Weekly only?\n")
        self.assertEqual(f.ok("groom-answer", groom_id, stdin="yes\n").strip(), f"{groom_id}: answers-1.md")
        self.assertFalse((d / "design.md").exists())
        self.assertIn("1. Weekly only?", (d / "design-1.md").read_text())
        self.assertIn("yes", (d / "answers-1.md").read_text())

        f.groomed(groom_id)
        out = f.ok("groom-publish", groom_id)
        ((n, issue),) = f.issues.items()
        token = json.loads((d / "groom.json").read_text())["token"]
        self.assertEqual((issue["title"], issue["body"]), ("Weekly seasonality",
                         f"## Problem\nNo weekly term.\n\n<!-- factory groom {groom_id} {token} -->\n"))
        self.assertEqual((f.labels(n), issue["assignees"]), (set(), []))
        self.assertEqual(out.strip(), f"{groom_id}: {issue['url']}")
        self.assertFalse(worktree.exists())

        mark = len(f.calls)
        code, _, err = f.cli("groom-publish", groom_id)
        self.assertEqual(code, 1)
        self.assertIn("already published", err)
        self.assertEqual(f.cmds("gh", since=mark), [])
        self.assertEqual(f.create(9), "001-x")  # a groom takes no job number

    def test_groom_an_issue_rewrites_it_and_keeps_the_original(self) -> None:
        f = Sandbox(self)
        f.add_issue(5, "Seasonality pls")
        groom_id = f.ok("groom", "5").strip()
        self.assertEqual(f.ok("groom", "5").strip(), groom_id)  # resumes the open groom
        self.assertIn("> Please add it.", (f.groom_dir(groom_id) / "input.md").read_text())
        f.groomed(groom_id)
        # A marker without the groom's token is anyone's text: the publish still writes.
        f.issues[5]["body"] = f"Please add it.\n<!-- factory groom {groom_id} -->"
        f.ok("groom-publish", groom_id)
        issue = f.issues[5]
        self.assertEqual(issue["title"], "Weekly seasonality")
        self.assertTrue(issue["body"].startswith(
            "## Problem\nNo weekly term.\n\n<details><summary>Original issue</summary>\n\nPlease add it.\n"))
        self.assertEqual(f.labels(5), {"factory"})
        self.assertNotEqual(f.ok("groom", "5").strip(), groom_id)  # a published groom is not resumed

    def test_groom_refusals(self) -> None:
        f = Sandbox(self)

        def refused(*args: str, msg: str, stdin: str = "") -> None:
            """Run a job command that must fail with `msg` on stderr."""
            code, _, err = f.cli(*args, stdin=stdin)
            self.assertEqual(code, 1, args)
            self.assertIn(msg, err)

        f.add_issue(1)
        f.issues[1]["state"] = "CLOSED"
        refused("groom", "1", msg="closed")
        f.to_build(2)
        refused("groom", "2", msg="has job 001-x")
        refused("groom", stdin=" \n", msg="no prompt on stdin")
        refused("groom-answer", "../x", stdin="yes", msg="no groom ../x")

        f.add_issue(3)
        groom_id = f.ok("groom", "3").strip()
        d = f.groom_dir(groom_id)
        (d / "design.md").write_text("STATUS: READY\n")
        refused("groom-answer", groom_id, stdin="yes", msg="no open questions")
        refused("groom-publish", groom_id, msg="review.md")
        f.groomed(groom_id)
        (d / "groomed.md").write_text("Weekly seasonality\n\nbody\n")
        refused("groom-publish", groom_id, msg="# <title>")
        f.groomed(groom_id)
        refused("create", "3", msg=f"issue #3 is being groomed (groom {groom_id})")  # /factory run waits for it
        (d / "design.md").write_text("**STATUS: READY**\n")
        refused("groom-publish", groom_id, msg="STATUS: READY")  # no review can be skipped by a broken first line
        f.groomed(groom_id)

        # A job that waited for its author when the groom started, and went back to intake since.
        job_id = f.create(4)
        f.intake(job_id, "NEEDS-INFO")
        f.ok("advance", job_id, "needs-info")
        other = f.ok("groom", "4").strip()
        f.groomed(other)
        f.ok("advance", job_id, "intake")
        mark = len(f.calls)
        refused("groom-publish", other, msg=f"has job {job_id}")
        self.assertEqual(f.cmds("gh", "issue", "edit", since=mark), [])

    def test_groom_an_issue_whose_job_waits_for_its_author(self) -> None:
        f = Sandbox(self)
        job_id = f.create(5)
        f.intake(job_id, "NEEDS-INFO")
        f.ok("advance", job_id, "needs-info")
        groom_id = f.ok("groom", "5").strip()
        f.groomed(groom_id)
        code, _, err = f.cli("answer", "5", stdin="Weekly.")
        self.assertEqual(code, 1)
        self.assertIn(f"being groomed (groom {groom_id})", err)  # intake would read the request being replaced
        self.assertEqual(f.ok("groom-publish", groom_id).splitlines()[1],
                         f"{job_id}: needs-info; send it back to intake with `job answer 5`")
        self.assertEqual(f.issues[5]["title"], "Weekly seasonality")
        f.ok("answer", "5", stdin="The description now holds the groomed request.")
        self.assertEqual(f.state(job_id)["stage"], "intake")

    def test_groom_answers_the_consolidators_open_questions(self) -> None:
        f = Sandbox(self)
        groom_id = f.ok("groom", stdin="Weekly seasonality\n").strip()
        f.groomed(groom_id)
        d = f.groom_dir(groom_id)
        code, _, err = f.cli("groom-answer", groom_id, stdin="yes")
        self.assertEqual(code, 1)
        self.assertIn("no open questions", err)
        (d / "groomed.md").write_text("# Weekly seasonality\n\n## Problem\nNo weekly term.\n\n"
                                      "## Open questions\n1. Daily too?\n")
        self.assertEqual(f.ok("groom-answer", groom_id, stdin="No, weekly only.\n").strip(), f"{groom_id}: answers-1.md")
        # design.md and review.md stay, so the consolidator runs again, with the answers.
        self.assertEqual(sorted(p.name for p in d.glob("*.md")),
                         ["answers-1.md", "design.md", "groomed-1.md", "input.md", "review.md"])
        # The user chose to publish with a question still open; later answers have nowhere to go.
        (d / "groomed.md").write_text("# Weekly seasonality\n\n## Problem\nNo weekly term.\n\n"
                                      "## Open questions\n2. Hourly too?\n")
        f.ok("groom-publish", groom_id)
        code, _, err = f.cli("groom-answer", groom_id, stdin="No.")
        self.assertEqual(code, 1)
        self.assertIn("already published", err)

    def test_groom_publish_again_after_a_lost_record_writes_nothing(self) -> None:
        f = Sandbox(self)
        job_id = f.create(5)
        f.intake(job_id, "NEEDS-INFO")
        f.ok("advance", job_id, "needs-info")
        from_issue, from_prompt = f.ok("groom", "5").strip(), f.ok("groom", stdin="Monthly seasonality\n").strip()
        for groom_id in (from_issue, from_prompt):
            f.groomed(groom_id, title=groom_id)
            url = f.ok("groom-publish", groom_id).splitlines()[0].split(": ", 1)[1]
            # gh wrote the issue, then failed, so groom.json never got the URL.
            path = f.groom_dir(groom_id) / "groom.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), "url": None}))
            if groom_id == from_issue:
                f.ok("advance", job_id, "intake")  # the author replied before the retry: the job runs again
            else:
                f.add_issue(9)  # someone else's, newer, with the marker copied from the real one
                f.issues[9]["body"] = f.issues[6]["body"]
            mark = len(f.calls)
            self.assertEqual(f.ok("groom-publish", groom_id).strip(), f"{groom_id}: {url}")
            self.assertEqual([c for c in f.cmds("gh", since=mark) if c[2] in {"create", "edit"}], [])
        self.assertEqual(sorted(f.issues), [5, 6, 9])
        self.assertEqual(f.issues[5]["body"].count("Original issue"), 1)

    def test_groom_publish_asks_before_a_same_title_issue(self) -> None:
        f = Sandbox(self)
        f.add_issue(7, "weekly  Seasonality", labels=(), assignees=())  # someone else's
        merged = f.ok("groom", stdin="Weekly seasonality\n").strip()
        f.groomed(merged)
        mark = len(f.calls)
        code, _, err = f.cli("groom-publish", merged)
        self.assertEqual(code, 1)
        self.assertIn("#7 https://github.com/o/r/issues/7", err)
        self.assertNotIn("weekly  Seasonality", err)  # titles are anyone's text
        self.assertEqual(f.cmds("gh", "issue", "create", since=mark), [])

        self.assertEqual(f.ok("groom-publish", merged, "7").strip(), f"{merged}: https://github.com/o/r/issues/7")
        self.assertEqual(f.issues[7]["title"], "Weekly seasonality")
        self.assertIn("<details><summary>Original issue</summary>\n\nPlease add it.", f.issues[7]["body"])

        anyway = f.ok("groom", stdin="Weekly seasonality, again\n").strip()
        f.groomed(anyway)
        f.ok("groom-publish", anyway, "new")
        self.assertEqual(len(f.issues), 2)

        from_issue = f.ok("groom", "7").strip()
        f.groomed(from_issue)
        code, _, err = f.cli("groom-publish", from_issue, "new")
        self.assertEqual(code, 1)
        self.assertIn("publishes there", err)

    def test_prune_deletes_grooms_whose_issue_is_closed(self) -> None:
        f = Sandbox(self)
        done, still_open = (f.ok("groom", stdin=f"{t}\n").strip() for t in ("Alpha", "Beta"))
        for groom_id in (done, still_open):
            f.groomed(groom_id, title=groom_id)
            f.ok("groom-publish", groom_id)
        unpublished = f.ok("groom", stdin="Gamma\n").strip()
        worktree = Path(json.loads((f.groom_dir(unpublished) / "groom.json").read_text())["worktree"])
        self.assertEqual(f.ok("prune"), "")

        f.issues[1]["state"] = "CLOSED"  # built, and the merged PR closed it
        mark = len(f.calls)
        self.assertEqual(f.ok("prune"), f"groom {done}: pruned\n")
        self.assertEqual({tuple(c[1:3]) for c in f.cmds("gh", since=mark)}, {("issue", "view")})  # reads only
        self.assertEqual(sorted(p.name for p in (f.repo / "factory" / "jobs" / "grooms").iterdir()),
                         [still_open, unpublished])
        self.assertTrue(worktree.exists())


def first_line(path: Path) -> str:
    """Return the first line of a file."""
    return path.read_text().split("\n", 1)[0]


if __name__ == "__main__":
    unittest.main()
