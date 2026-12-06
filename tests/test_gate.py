"""Tests for the gate: ``factory/bin/gate`` end to end, and the parts of ``factorylib.gate``.

The end-to-end tests build a temp repo and start the entry point as a
subprocess. Nothing touches the network.
"""

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "factory"))

from factorylib.gate import USAGE, Check, Result, check_line, checks_md, headline, read_verdict, run_child

type ConfigValue = str | int | list[str] | None

FACTORY = Path(__file__).resolve().parents[1] / "factory"

RECORDER = """\
import json, os, sys
with open(os.environ["RECORD_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
sys.exit(int(os.environ.get("RECORD_EXIT", "0")))
"""

CHECKS_OK = ': "${FACTORY_BASE:?}"\necho "checks ran, base=$FACTORY_BASE"\n'

MODEL_CHECK = """\
import os, sys
path = os.environ["FACTORY_VERDICT"]
print("model check ran, base=" + os.environ["FACTORY_BASE"], "verdict=" + path, "exists=" + str(os.path.exists(path)))
if "VERDICT" in os.environ:
    with open(path, "w") as f:
        f.write(os.environ["VERDICT"])
sys.exit(int(os.environ.get("MODEL_EXIT", "0")))
"""

FIT_OK: dict[str, object] = {"name": "fit_ok", "required": True, "status": "pass", "value": 1.01, "threshold": 1.05}

SCOPE_EXAMPLE = (
    "# Add things\n\n## Test scope\n```\n"
    "tests/mmm/test_budget_optimizer.py\n"
    "\n"
    'test/test_distributions.py -k "Gompertz or Weibull"\n'
    "```\n\n## Notes\nNone.\n"
)

BASE_FILES = {
    "README.md": "readme\n",
    "pkg/__init__.py": "",
    "pkg/a.py": "A = 1\n",
    "tests/test_a.py": "",
    "tests/test_a.R": "",
    "tests/mmm/test_budget_optimizer.py": "",
    "test/test_distributions.py": "",
    "docs/ci.yml": "on: push\n",
    ".pre-commit-config.yaml": "repos: []\n",
}


def scope(*lines: str) -> str:
    """Write a spec whose test scope holds `lines`."""
    return "# Title\n\n## Test scope\n```\n" + "\n".join(lines) + "\n```\n"


def verdict_json(*checks: Mapping[str, object]) -> str:
    """Write a verdict that holds `checks`, as a model check command does."""
    return json.dumps({"checks": list(checks)})


def install_gate(root: Path) -> Path:
    """Copy the gate's entry point and the package into ``root/factory``.

    Parameters
    ----------
    root : Path
        A checkout that has no ``factory/bin`` yet.

    Returns
    -------
    Path
        The copied entry point, ``root/factory/bin/gate``.
    """
    entry = root / "factory" / "bin" / "gate"
    entry.parent.mkdir(parents=True)
    shutil.copy(FACTORY / "bin" / "gate", entry)
    # This repo's own package can hold bytecode, because the tests import it.
    shutil.copytree(FACTORY / "factorylib", root / "factory" / "factorylib",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return entry


def gone(pid: int) -> bool:
    """Wait up to three seconds for a process to end, and tell whether it did."""
    end = time.monotonic() + 3
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


class GateTest(unittest.TestCase):
    """The entry point, started as a subprocess on a temp repo with one job."""

    def setUp(self) -> None:
        """Make a repo, a linked worktree for job ``j1``, and an untracked factory."""
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.main = self.tmp / "repo"
        self.wt = self.tmp / "wt"
        self.record = self.tmp / "record.jsonl"
        self.job_dir = self.main / "factory" / "jobs" / "j1"
        self.env = {
            # A caller that turns bytecode off, or moves it, would hide a __pycache__ in the temp factory.
            **{k: v for k, v in os.environ.items()
               if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")},
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
            "RECORD_LOG": str(self.record),
        }
        (self.tmp / "recorder.py").write_text(RECORDER)

        self.main.mkdir()
        self.git(self.main, "init", "-q", "-b", "main")
        self.write(self.main, BASE_FILES)
        self.git(self.main, "add", "-A")
        self.git(self.main, "commit", "-q", "-m", "base")
        # A remote-tracking ref stands in for the remote; the gate never fetches.
        self.git(self.main, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.git(self.main, "worktree", "add", "-q", "--no-track", "-b", "job-j1",
                 str(self.wt), "origin/main")

        # The factory is untracked in the main checkout, as in a local install.
        install_gate(self.main)
        (self.job_dir / "round-1").mkdir(parents=True)
        (self.job_dir / "job.json").write_text(json.dumps({"worktree": str(self.wt), "round": 1}))
        self.spec(scope("tests/test_a.py"))
        self.checks(CHECKS_OK)
        self.config()

    # helpers

    def git(self, cwd: Path, *args: str) -> str:
        """Run git in `cwd` and return what it printed. Raise when it fails."""
        return subprocess.run(["git", *args], cwd=str(cwd), env=self.env, check=True,
                              capture_output=True, text=True).stdout

    def write(self, root: Path, files: dict[str, str]) -> None:
        """Write `files`, a mapping of relative path to content, under `root`."""
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def commit(self, files: dict[str, str]) -> None:
        """Write `files` into the job's worktree and commit them on the job branch."""
        self.write(self.wt, files)
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-q", "-m", "change")

    def reset(self) -> None:
        """Put the job branch back on the base, and forget the recorded test runs."""
        self.git(self.wt, "reset", "-q", "--hard", "origin/main")
        self.git(self.wt, "clean", "-fdq")
        if self.record.exists():
            self.record.unlink()

    def config(self, **over: ConfigValue) -> None:
        """Write the factory's ``config.json``: the defaults below, then `over`."""
        cfg: dict[str, ConfigValue] = {
            "base_remote": "origin",
            "base_branch": "main",
            "test_command": f"{shlex.quote(sys.executable)} {shlex.quote(str(self.tmp / 'recorder.py'))}",
            "scope_flags": ["-k", "-m"],
            "code_patterns": ["*.py"],
            "python": shlex.quote(sys.executable),
            "package": "pkg",
            "checks_timeout_seconds": 30,
            "protected_paths": ["factory/*", ".claude/*", ".omp/*", ".github/*",
                                ".pre-commit-config.yaml"],
        }
        cfg.update(over)
        (self.main / "factory" / "config.json").write_text(json.dumps(cfg))

    def drop_config(self, key: str) -> None:
        """Take one key out of the factory's ``config.json``."""
        path = self.main / "factory" / "config.json"
        cfg = json.loads(path.read_text())
        del cfg[key]
        path.write_text(json.dumps(cfg))

    def spec(self, text: str) -> None:
        """Write the job's ``spec.md``."""
        (self.job_dir / "spec.md").write_text(text)

    def checks(self, body: str) -> None:
        """Write the stub ``checks.sh`` of the main checkout."""
        (self.main / "factory" / "checks.sh").write_text("#!/usr/bin/env bash\n" + body)

    def model_check(self, **over: ConfigValue) -> None:
        """Set the model check to a stub that writes ``$VERDICT`` where the gate says, then apply `over`."""
        stub = self.tmp / "model.py"
        stub.write_text(MODEL_CHECK)
        self.config(**{"model_check_command": f"{shlex.quote(sys.executable)} {shlex.quote(str(stub))}", **over})

    def round_file(self, name: str) -> str:
        """Read a file the gate wrote for round 1."""
        return (self.job_dir / "round-1" / name).read_text()

    def gate_cmd(self, *args: str) -> list[str]:
        """Build the command that starts the gate on job ``j1`` with this interpreter."""
        return [sys.executable, str(self.main / "factory" / "bin" / "gate"), "j1", *args]

    def run_gate(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        """Run the gate on job ``j1``, with `env` added to the test environment."""
        return subprocess.run(self.gate_cmd(*args), env={**self.env, **env}, cwd=str(self.tmp),
                              capture_output=True, text=True, timeout=30)

    def command_calls(self) -> list[list[str]]:
        """Return the arguments of every run of the test command."""
        if not self.record.exists():
            return []
        return [json.loads(line) for line in self.record.read_text().splitlines()]

    def assert_verdict(self, res: subprocess.CompletedProcess[str], verdict: str) -> None:
        """Assert that the gate printed `verdict`, with its exit code and no traceback."""
        self.assertNotIn("Traceback", res.stdout + res.stderr)
        self.assertIn("GATE: " + verdict, res.stdout, res.stderr)
        self.assertEqual(res.returncode, 0 if verdict == "PASS" else 1)

    def snapshot(self) -> dict[str, bytes | None]:
        """Read every file of the job folder, to show that a run wrote nothing."""
        return {str(p.relative_to(self.job_dir)): p.read_bytes() if p.is_file() else None
                for p in sorted(self.job_dir.rglob("*"))}

    def assert_gone(self, pid: int) -> None:
        """Fail, and kill the process, when it is still there after three seconds."""
        if not gone(pid):
            os.kill(pid, signal.SIGKILL)
            self.fail("the sleep started by checks.sh is still running")

    # tests

    def test_scope_rejects(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        cases = {
            "missing section": "# Title\n\nNo scope here.\n",
            "directory": scope("tests/"),
            "file and directory": scope("tests/test_a.py tests/"),
            "other option": scope("tests/test_a.py -p evil"),
            "only -k": scope("-k x"),
            "none on a code change": scope("none: small"),
            "unclosed quote": scope('tests/test_a.py -k "unclosed'),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.spec(text)
                res = self.run_gate()
                self.assert_verdict(res, "FAIL")
                self.assertEqual(self.command_calls(), [])

        # Git quotes a name with a non-ASCII letter unless asked for raw names.
        self.reset()
        self.commit({"pkg/mod\u00e9le.py": "B = 1\n"})
        self.spec(scope("none: docs only"))
        res = self.run_gate()
        self.assert_verdict(res, "FAIL")
        self.assertIn("none:", res.stdout)
        self.assertEqual(self.command_calls(), [])

    def test_scope_runs_exactly_the_lines(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        self.spec(SCOPE_EXAMPLE)
        res = self.run_gate()
        self.assert_verdict(res, "PASS")
        self.assertEqual(self.command_calls(), [
            ["tests/mmm/test_budget_optimizer.py"],
            ["test/test_distributions.py", "-k", "Gompertz or Weibull"],
        ])
        checks_md = (self.job_dir / "round-1" / "checks.md").read_text()
        head = self.git(self.wt, "rev-parse", "HEAD").strip()
        self.assertTrue(checks_md.startswith(f"GATE: PASS\nCOMMIT: {head}\n"))
        self.assertIn("- `tests/mmm/test_budget_optimizer.py`: exit 0", checks_md)
        self.assertIn('- `test/test_distributions.py -k "Gompertz or Weibull"`: exit 0', checks_md)
        self.assertIn("base=origin/main", (self.job_dir / "round-1" / "checks.log").read_text())

        self.reset()
        self.commit({"docs/notes.md": "notes\n"})
        self.spec(scope("none: docs only, doesn't touch code"))
        res = self.run_gate()
        self.assert_verdict(res, "PASS")
        self.assertEqual(self.command_calls(), [])

        self.reset()
        self.commit({"pkg/a.py": "A = 2\n"})
        self.spec(scope("tests/test_a.py -m slow"))
        res = self.run_gate()
        self.assert_verdict(res, "PASS")
        self.assertEqual(self.command_calls(), [["tests/test_a.py", "-m", "slow"]])

        # A file of any type is passed on unchanged.
        self.record.unlink()
        self.spec(scope("tests/test_a.R"))
        res = self.run_gate()
        self.assert_verdict(res, "PASS")
        self.assertEqual(self.command_calls(), [["tests/test_a.R"]])

    def test_pytest_exit_5_fails(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        res = self.run_gate(RECORD_EXIT="5")
        self.assert_verdict(res, "FAIL")
        self.assertEqual(self.command_calls(), [["tests/test_a.py"]])
        checks_md = (self.job_dir / "round-1" / "checks.md").read_text()
        self.assertTrue(checks_md.startswith("GATE: FAIL\n"))
        self.assertIn("- `tests/test_a.py`: exit 5", checks_md)
        log = (self.job_dir / "round-1" / "checks.log").read_text()
        self.assertTrue(log.endswith("gate: test command on tests/test_a.py failed with exit 5\n"), log)

    def test_protected_path_fails(self) -> None:
        def add() -> None:
            """Add a new file under a protected folder."""
            self.commit({".github/workflows/x.yml": "on: push\n"})

        def rename() -> None:
            """Rename a file into a protected folder, which git could report as a rename."""
            (self.wt / ".github" / "workflows").mkdir(parents=True)
            self.git(self.wt, "mv", "docs/ci.yml", ".github/workflows/x.yml")
            self.git(self.wt, "commit", "-q", "-m", "rename")

        def edit() -> None:
            """Change a protected file."""
            self.commit({".pre-commit-config.yaml": "repos: [evil]\n"})

        def non_ascii() -> None:
            """Add a file whose name git quotes unless asked for raw names."""
            self.commit({".github/workflows/\u00e9.yml": "on: push\n"})

        def double_quote() -> None:
            """Add a file with a quote in its name."""
            self.commit({'.github/workflows/a"b.yml': "on: push\n"})

        def other_case() -> None:
            """Add a file in a folder that differs from a protected one only by case."""
            self.commit({".Claude/agents/evil.md": "evil\n"})

        cases = [(add, ".github/workflows/x.yml"), (rename, ".github/workflows/x.yml"),
                 (edit, ".pre-commit-config.yaml"),
                 (non_ascii, ".github/workflows/\u00e9.yml"),
                 (double_quote, '.github/workflows/a"b.yml'),
                 (other_case, ".Claude/agents/evil.md")]
        for change, path in cases:
            with self.subTest(change.__name__):
                self.reset()
                change()
                res = self.run_gate()
                self.assert_verdict(res, "FAIL")
                self.assertIn("protected paths changed", res.stdout)
                self.assertIn(path, unicodedata.normalize("NFC", res.stdout))
                self.assertEqual(self.command_calls(), [])
                # Nothing of the branch runs once it has touched a protected path.
                self.assertIn("- checks.sh: not run\n", (self.job_dir / "round-1" / "checks.md").read_text())

    def test_dirty_tree_fails_and_names_file(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        self.checks("echo rewritten >> README.md\n")
        res = self.run_gate()
        self.assert_verdict(res, "FAIL")
        self.assertIn("README.md", res.stdout)
        problem = "uncommitted files after the checks, commit or remove them: README.md"
        self.assertTrue(res.stdout.rstrip().endswith(f"; {problem})"), res.stdout)
        self.assertTrue((self.job_dir / "round-1" / "checks.log").read_text().endswith(f"gate: {problem}\n"))
        # The rewritten file stays in place for the builder to commit.
        self.assertIn("README.md", self.git(self.wt, "status", "--porcelain"))

    def test_import_from_elsewhere_fails(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        # json imports from the standard library, outside the worktree.
        self.config(package="json")
        res = self.run_gate()
        self.assert_verdict(res, "FAIL")
        self.assertIn("import check", res.stdout)
        log = (self.job_dir / "round-1" / "checks.log").read_text()
        self.assertIn("not from the worktree", log)
        self.assertEqual(self.command_calls(), [])

        self.config(package="__PACKAGE__")
        res = self.run_gate()
        self.assertEqual(res.returncode, 2)
        self.assertNotIn("GATE:", res.stdout)
        self.assertIn("__PACKAGE__", res.stderr)

    def test_signals_kill_the_group(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        pidfile = self.tmp / "sleep.pid"
        self.checks('sleep 60 &\necho $! > "$PIDFILE"\nwait\n')
        env = {**self.env, "PIDFILE": str(pidfile)}

        with self.subTest("timeout"):
            self.config(checks_timeout_seconds=1)
            start = time.monotonic()
            res = subprocess.run(self.gate_cmd(), env=env, capture_output=True, text=True,
                                 timeout=30)
            self.assertLess(time.monotonic() - start, 5)
            self.assert_verdict(res, "FAIL")
            self.assertIn("timed out", res.stdout)
            self.assertIn("; checks.sh timed out, the limit is 1s for the whole gate)", res.stdout)
            self.assert_gone(int(pidfile.read_text()))

        self.config(checks_timeout_seconds=30)
        for sig in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(sig.name):
                pidfile.unlink()
                proc = subprocess.Popen(self.gate_cmd(), env=env, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
                try:
                    end = time.monotonic() + 10
                    while not (pidfile.exists() and pidfile.read_text().strip()):
                        self.assertLess(time.monotonic(), end, "checks.sh never started")
                        time.sleep(0.05)
                    proc.send_signal(sig)
                    self.assertEqual(proc.wait(timeout=5), 128 + sig)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                self.assert_gone(int(pidfile.read_text()))

    def test_check_mode_writes_nothing(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        before = self.snapshot()
        res = self.run_gate("--check")
        self.assert_verdict(res, "PASS")
        self.assertIn("checks ran, base=origin/main", res.stdout)
        self.assertEqual(self.command_calls(), [["tests/test_a.py"]])
        self.assertEqual(self.snapshot(), before)

        res = self.run_gate("--check", RECORD_EXIT="1")
        self.assert_verdict(res, "FAIL")
        self.assertEqual(self.snapshot(), before)

        self.checks('for i in $(seq 1 100); do echo "line $i"; done\n')
        self.config(package=None)
        res = self.run_gate("--check")
        self.assert_verdict(res, "PASS")
        lines = res.stdout.splitlines()
        self.assertEqual(len(lines), 41)  # the verdict and the last 40 log lines
        self.assertIn("line 100", lines)
        self.assertNotIn("line 50", lines)
        self.assertEqual(self.snapshot(), before)

    def test_gate_refuses_linked_worktree_copy(self) -> None:
        # The main checkout holds factory/ but not factory/bin/job, as on a branch
        # from before a committed install. The job store is still there.
        copy = install_gate(self.wt)
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside, True)
        res = subprocess.run([sys.executable, str(copy), "j1"], env=self.env, cwd=outside,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 2)
        self.assertNotIn("Traceback", res.stderr)
        self.assertNotIn("GATE:", res.stdout)
        self.assertIn(str(self.main / "factory" / "bin" / "gate"), res.stdout + res.stderr)

    def test_runs_the_main_checkout_checks(self) -> None:
        self.config(protected_paths=[])
        self.commit({"pkg/a.py": "A = 2\n",
                     "factory/checks.sh": "echo from the worktree copy\nexit 1\n"})
        res = self.run_gate()
        self.assert_verdict(res, "PASS")
        log = (self.job_dir / "round-1" / "checks.log").read_text()
        self.assertIn("checks ran, base=origin/main", log)
        self.assertNotIn("from the worktree copy", log)

    def test_null_package_skips_the_import_check(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        # `false` as the interpreter: the gate passes only when it never starts it.
        self.config(python="false")
        res = self.run_gate()
        self.assert_verdict(res, "FAIL")
        self.assertIn("import check", res.stdout)
        self.assertEqual(self.command_calls(), [])

        self.config(python="false", package=None)
        self.assert_verdict(self.run_gate(), "PASS")
        self.assertEqual(self.command_calls(), [["tests/test_a.py"]])

    def test_code_patterns_decide_none(self) -> None:
        self.config(code_patterns=["*.R"])
        self.spec(scope("none: no code changed"))
        self.commit({"pkg/a.R": "a <- 1\n"})
        res = self.run_gate()
        self.assert_verdict(res, "FAIL")
        self.assertIn("pkg/a.R", res.stdout)
        self.assertEqual(self.command_calls(), [])

        self.reset()
        self.commit({"pkg/a.py": "A = 2\n"})
        res = self.run_gate()
        self.assert_verdict(res, "PASS")
        self.assertEqual(self.command_calls(), [])

    def test_scope_flags_come_from_config(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        cases = [  # scope_flags, scope line, the tokens the test command gets or None for a FAIL
            (["-k"], "tests/test_a.py -m slow", None),
            (["-k"], "tests/test_a.py -k x", ["tests/test_a.py", "-k", "x"]),
            ([], "tests/test_a.py -k x", None),
            ([], "tests/test_a.py", ["tests/test_a.py"]),
            (["--grep"], 'tests/test_a.R --grep "a b"', ["tests/test_a.R", "--grep", "a b"]),
            (["--grep"], "tests/test_a.R --grep", None),
        ]
        for flags, line, tokens in cases:
            with self.subTest(flags=flags, line=line):
                if self.record.exists():
                    self.record.unlink()
                self.config(scope_flags=flags)
                self.spec(scope(line))
                res = self.run_gate()
                self.assert_verdict(res, "PASS" if tokens else "FAIL")
                self.assertEqual(self.command_calls(), [tokens] if tokens else [])

    def test_bad_job_exits_2_without_traceback(self) -> None:
        def assert_refused(res: subprocess.CompletedProcess[str]) -> None:
            """Assert exit 2 with one line on stderr: the gate could not run."""
            self.assertEqual(res.returncode, 2)
            self.assertNotIn("Traceback", res.stderr)
            self.assertEqual(len(res.stderr.strip().splitlines()), 1, res.stderr)
            self.assertNotIn("GATE:", res.stdout)

        gate = str(self.main / "factory" / "bin" / "gate")
        for job_id in ("12", "nosuch"):
            with self.subTest(job_id):
                res = subprocess.run([sys.executable, gate, job_id], env=self.env,
                                     cwd=str(self.tmp), capture_output=True, text=True, timeout=30)
                assert_refused(res)
                self.assertIn("no job " + job_id, res.stderr)

        with self.subTest("worktree gone"):
            gone = str(self.tmp / "gone")
            (self.job_dir / "job.json").write_text(json.dumps({"worktree": gone, "round": 1}))
            res = self.run_gate()
            assert_refused(res)
            self.assertIn(gone, res.stderr)

        with self.subTest("round 0"):
            (self.job_dir / "job.json").write_text(json.dumps({"worktree": str(self.wt), "round": 0}))
            res = self.run_gate()
            assert_refused(res)
            self.assertEqual(res.stderr, "gate: j1 hasn't started a build round\n")

    def test_wrong_arguments_print_the_usage(self) -> None:
        gate = str(self.main / "factory" / "bin" / "gate")
        for args in ([], ["--check"], ["--check", "j1"], ["j1", "--bogus"], ["j1", "--check", "more"]):
            with self.subTest(args=args):
                res = subprocess.run([sys.executable, gate, *args], env=self.env, cwd=str(self.tmp),
                                     capture_output=True, text=True, timeout=30)
                self.assertEqual((res.returncode, res.stdout, res.stderr), (2, "", "gate: " + USAGE + "\n"))

    def test_a_failed_step_stops_the_later_ones_but_not_the_dirty_check(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        self.checks("echo rewritten >> README.md\nexit 1\n")
        # `false` as the interpreter: an import check that ran would add its own problem.
        self.config(python="false")
        res = self.run_gate()
        self.assert_verdict(res, "FAIL")
        self.assertIn("checks.sh failed with exit 1", res.stdout)
        self.assertIn("README.md", res.stdout)
        self.assertNotIn("import check", res.stdout)
        checks_md = (self.job_dir / "round-1" / "checks.md").read_text()
        self.assertIn("- checks.sh: exit 1\n", checks_md)
        self.assertIn("- Import check: not run\n", checks_md)
        self.assertIn("- `tests/test_a.py`: not run\n", checks_md)
        self.assertEqual(self.command_calls(), [])

    def test_all_steps_share_one_deadline(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        # Each step alone fits in two seconds. Together they do not.
        self.checks("sleep 1.2\n")
        self.config(checks_timeout_seconds=2, package=None, test_command='bash -c "sleep 1.6" sh')
        res = self.run_gate()
        self.assert_verdict(res, "FAIL")
        self.assertIn("; test command on tests/test_a.py timed out, the limit is 2s for the whole gate)", res.stdout)
        checks_md = (self.job_dir / "round-1" / "checks.md").read_text()
        self.assertIn("- checks.sh: exit 0\n", checks_md)
        self.assertIn("- `tests/test_a.py`: timed out\n", checks_md)

    def test_a_config_key_is_read_only_when_it_is_needed(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        self.drop_config("code_patterns")
        self.assert_verdict(self.run_gate(), "PASS")
        self.assertEqual(self.command_calls(), [["tests/test_a.py"]])

        self.reset()
        self.commit({"docs/notes.md": "notes\n"})
        self.spec(scope("none: docs only"))
        self.config()
        self.drop_config("scope_flags")
        self.assert_verdict(self.run_gate(), "PASS")
        self.assertEqual(self.command_calls(), [])

    def test_shebang_runs_with_the_callers_environment(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        self.checks('echo "VIRTUAL_ENV=${VIRTUAL_ENV:-unset}"\necho "PATH0=${PATH%%:*}"\n')
        first = self.tmp / "bin"
        first.mkdir()
        cache = self.tmp / "uv-cache"  # uv builds the script's environment in its cache
        env = {k: v for k, v in self.env.items() if k != "VIRTUAL_ENV"}
        env.update(PATH=str(first) + os.pathsep + env["PATH"], UV_CACHE_DIR=str(cache),
                   UV_OFFLINE="1", UV_PYTHON_DOWNLOADS="never")
        # Started through the shebang, so uv picks the interpreter.
        res = subprocess.run([str(self.main / "factory" / "bin" / "gate"), "j1"], env=env,
                             cwd=str(self.tmp), capture_output=True, text=True, timeout=60)
        self.assert_verdict(res, "PASS")
        log = (self.job_dir / "round-1" / "checks.log").read_text()
        self.assertIn("VIRTUAL_ENV=unset", log)
        path0 = next(line for line in log.splitlines() if line.startswith("PATH0=")).removeprefix("PATH0=")
        self.assertEqual(path0, str(first))
        self.assertFalse(path0.startswith(str(cache) + os.sep), path0)
        self.assertEqual(list((self.main / "factory").rglob("__pycache__")), [])

    def test_model_check_passes_and_lists_the_checks(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        self.model_check()
        optional: dict[str, object] = {"name": "beats_previous", "required": False, "status": "fail"}
        res = self.run_gate(VERDICT=verdict_json(FIT_OK, optional))
        self.assert_verdict(res, "PASS")
        checks_md = self.round_file("checks.md")
        self.assertIn("- Model check: exit 0\n", checks_md)
        self.assertIn("## Model checks\n"
                      "- `fit_ok`: pass (required), value 1.01, threshold 1.05\n"
                      "- `beats_previous`: fail (optional)\n\n## Log\n", checks_md)
        log = self.round_file("checks.log")
        self.assertIn("gate: model check: `fit_ok`: pass (required), value 1.01, threshold 1.05\n", log)
        # It ran after the tests, with the base ref and a verdict path that did not exist yet.
        self.assertLess(log.index("recorder.py"), log.index("model.py"))
        ran = re.search(r"model check ran, base=origin/main verdict=(.+) exists=False", log)
        assert ran is not None, log
        # The path is outside the worktree and the job folder, and it is gone after the gate.
        # Real paths: the temp folder of macOS is reached through a symlink.
        path = Path(os.path.realpath(ran.group(1)))
        self.assertFalse(path.exists())
        self.assertFalse(path.is_relative_to(self.wt) or path.is_relative_to(self.main), path)

    def test_check_mode_prints_every_model_check_and_writes_nothing(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        self.model_check()
        before = self.snapshot()
        many = verdict_json(*({"name": f"c{i}", "required": True, "status": "pass"} for i in range(60)))
        res = self.run_gate("--check", VERDICT=many)
        self.assert_verdict(res, "PASS")
        # More checks than the 40 log lines that --check prints, and the first one is still there.
        self.assertIn("gate: model check: `c0`: pass (required)\n", res.stdout)
        self.assertIn("gate: model check: `c59`: pass (required)\n", res.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_model_check_fails_and_names_the_reason(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        self.model_check()
        failed = verdict_json({**FIT_OK, "status": "fail", "value": 1.2},
                              {"name": "calibrated", "required": True, "status": "fail"},
                              {"name": "beats_previous", "required": False, "status": "fail"})
        cases = {
            "non-zero exit": ({"MODEL_EXIT": "3", "VERDICT": verdict_json(FIT_OK)}, "model check failed with exit 3"),
            "no file": ({}, "model check: the command wrote no verdict to $FACTORY_VERDICT"),
            "not JSON": ({"VERDICT": "{"}, "model check: the verdict could not be read as JSON"),
            "required checks": ({"VERDICT": failed}, "model check: required checks failed: fit_ok, calibrated"),
        }
        for name, (env, problem) in cases.items():
            with self.subTest(name):
                res = self.run_gate(**env)
                self.assert_verdict(res, "FAIL")
                self.assertIn(problem, res.stdout)
                self.assertIn(f"- {problem}\n", self.round_file("checks.md"))
        # The builder gets the numbers of a check that failed.
        self.assertIn("- `fit_ok`: fail (required), value 1.2, threshold 1.05\n", self.round_file("checks.md"))

        self.config(model_check_command='bash -c "sleep 5" sh', checks_timeout_seconds=2)
        res = self.run_gate()
        self.assert_verdict(res, "FAIL")
        self.assertIn("model check timed out, the limit is 2s for the whole gate", res.stdout)
        self.assertIn("- Model check: timed out\n", self.round_file("checks.md"))

    def test_model_check_does_not_run_after_a_failed_step(self) -> None:
        def protected() -> dict[str, str]:
            """Change a protected path. Nothing of the branch runs after that."""
            self.commit({".github/workflows/x.yml": "on: push\n"})
            return {}

        def failing_test() -> dict[str, str]:
            """Make the test command fail."""
            self.commit({"pkg/a.py": "A = 2\n"})
            return {"RECORD_EXIT": "1"}

        for change in (protected, failing_test):
            with self.subTest(change.__name__):
                self.reset()
                self.model_check()
                res = self.run_gate(VERDICT=verdict_json(FIT_OK), **change())
                self.assert_verdict(res, "FAIL")
                checks_md = self.round_file("checks.md")
                self.assertIn("- Model check: not run\n", checks_md)
                self.assertIn("## Model checks\nNo verdict was read.\n\n## Log\n", checks_md)
                self.assertNotIn("model check ran", self.round_file("checks.log"))

    def test_model_check_is_skipped_only_when_every_changed_file_matches(self) -> None:
        ok = verdict_json(FIT_OK)
        self.model_check(model_check_skip=["docs/*", "*.md"])
        self.commit({"docs/notes.md": "notes\n", "README.md": "more\n"})
        self.spec(scope("none: docs only"))
        res = self.run_gate(VERDICT=ok)
        self.assert_verdict(res, "PASS")
        checks_md = self.round_file("checks.md")
        self.assertIn("- Model check: skipped, every changed file matches `model_check_skip`\n", checks_md)
        # The builder sees the skip in the output of --check too, which is the end of the log.
        self.assertIn("gate: model check skipped, every changed file matches `model_check_skip`\n",
                      self.round_file("checks.log"))
        self.assertIn("## Model checks\nSkipped: every changed file matches `model_check_skip`.\n\n## Log\n", checks_md)
        self.assertNotIn("model check ran", self.round_file("checks.log"))

        # One file outside the patterns is enough to run it.
        self.commit({"pkg/a.py": "A = 2\n"})
        self.spec(scope("tests/test_a.py"))
        self.assert_verdict(self.run_gate(VERDICT=ok), "PASS")
        self.assertIn("model check ran", self.round_file("checks.log"))

        # With no pattern it runs on every job.
        self.reset()
        self.model_check(model_check_skip=[])
        self.commit({"docs/notes.md": "notes\n"})
        self.spec(scope("none: docs only"))
        self.assert_verdict(self.run_gate(VERDICT=ok), "PASS")
        self.assertIn("model check ran", self.round_file("checks.log"))

    def test_no_model_check_without_a_command(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        for command in (None, ""):
            with self.subTest(command=command):
                # The skip patterns are not read either.
                self.config(model_check_command=command, model_check_skip="not read")
                self.assert_verdict(self.run_gate(), "PASS")
                self.assertNotIn("Model check", self.round_file("checks.md"))

    def test_model_check_config_of_the_wrong_type_stops_the_gate(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        # A string would be read as one pattern per letter, and its `*` would skip every job.
        # A command that is blank, or has a quote that never closes, cannot be started.
        for over in ({"model_check_skip": "docs/*"}, {"model_check_command": ["true"]},
                     {"model_check_command": "   "}, {"model_check_command": "python 'x"}):
            with self.subTest(over):
                self.model_check(**over)
                res = self.run_gate()
                self.assertEqual((res.returncode, res.stdout), (2, ""))
                self.assertTrue(res.stderr.startswith("gate: "), res.stderr)
                self.assertNotIn("Traceback", res.stderr)
                self.assertEqual(self.command_calls(), [])


PASSED = Result(
    job_id="j1", round=2, commit="0123456789abcdef0123456789abcdef01234567", seconds=7,
    package="pkg", protected=[],
    scope=[("tests/test_a.py", ["tests/test_a.py"]),
           ('tests/test_b.py -k "x or y"', ["tests/test_b.py", "-k", "x or y"])],
    steps={"checks.sh": 0, "import check": 0, "test command on tests/test_a.py": 0,
           'test command on tests/test_b.py -k "x or y"': 0},
    dirty=[], problems=[], log="$ bash checks.sh\nok\n\n",
)

PASSED_MD = (
    "GATE: PASS\n"
    "COMMIT: 0123456789abcdef0123456789abcdef01234567\n"
    "\n"
    "## Summary\n"
    "- Protected paths: none changed\n"
    "- checks.sh: exit 0\n"
    "- Import check: exit 0\n"
    "- Uncommitted files: none\n"
    "- Commit 0123456, 7s\n"
    "\n"
    "## Problems\n"
    "None.\n"
    "\n"
    "## Test scope\n"
    "- `tests/test_a.py`: exit 0\n"
    '- `tests/test_b.py -k "x or y"`: exit 0\n'
    "\n"
    "## Log\n"
    "Last 80 lines of checks.log:\n"
    "\n"
    "```\n"
    "$ bash checks.sh\n"
    "ok\n"
    "```\n"
)


class TextTest(unittest.TestCase):
    """`headline` and `checks_md` on hand-made results, with no repo and no child."""

    def test_headline_of_a_pass(self) -> None:
        self.assertEqual(headline(PASSED), "GATE: PASS (j1 round 2, 7s)")

    def test_headline_names_every_problem(self) -> None:
        failed = replace(PASSED, problems=["checks.sh failed with exit 1", "uncommitted files: a.py"])
        self.assertEqual(headline(failed),
                         "GATE: FAIL (j1 round 2, 7s; checks.sh failed with exit 1; uncommitted files: a.py)")

    def test_checks_md_of_a_pass(self) -> None:
        self.assertEqual(checks_md(PASSED), PASSED_MD)

    def test_checks_md_of_a_fail(self) -> None:
        failed = replace(
            PASSED,
            steps={"checks.sh": 0, "import check": 0, "test command on tests/test_a.py": 5},
            dirty=["README.md", "pkg/a.py"],
            problems=["test command on tests/test_a.py failed with exit 5", "uncommitted files: README.md"],
        )
        text = checks_md(failed)
        self.assertTrue(text.startswith("GATE: FAIL\nCOMMIT: 0123456789abcdef0123456789abcdef01234567\n\n"))
        self.assertIn("- Uncommitted files: README.md, pkg/a.py\n", text)
        self.assertIn("## Problems\n"
                      "- test command on tests/test_a.py failed with exit 5\n"
                      "- uncommitted files: README.md\n\n", text)
        # A scope line after the one that failed never ran.
        self.assertIn("## Test scope\n"
                      "- `tests/test_a.py`: exit 5\n"
                      '- `tests/test_b.py -k "x or y"`: not run\n\n', text)

    def test_checks_md_says_how_each_step_ended(self) -> None:
        timed_out = replace(PASSED, scope=[], steps={"checks.sh": None},
                            problems=["checks.sh timed out, the limit is 1s for the whole gate"])
        text = checks_md(timed_out)
        self.assertIn("- checks.sh: timed out\n", text)
        self.assertIn("- Import check: not run\n", text)
        self.assertIn("## Test scope\nNo tests run.\n\n", text)

    def test_checks_md_names_the_protected_paths(self) -> None:
        protected = ["A .github/workflows/x.yml", "M .pre-commit-config.yaml"]
        blocked = replace(PASSED, protected=protected, scope=[], steps={},
                          problems=["protected paths changed: " + ", ".join(protected)])
        text = checks_md(blocked)
        self.assertIn("- Protected paths: changed: A .github/workflows/x.yml, M .pre-commit-config.yaml\n", text)
        self.assertIn("- checks.sh: not run\n", text)

    def test_checks_md_says_when_the_import_check_is_skipped(self) -> None:
        skipped = replace(PASSED, package=None, steps={"checks.sh": 0})
        self.assertIn("- Import check: skipped, `package` is null\n", checks_md(skipped))

    def test_checks_md_keeps_the_last_80_log_lines(self) -> None:
        long = replace(PASSED, log="".join(f"line {i}\n" for i in range(1, 101)) + "\n\n")
        text = checks_md(long)
        self.assertIn("```\nline 21\n", text)
        self.assertNotIn("line 20\n", text)
        self.assertTrue(text.endswith("line 100\n```\n"))

    def test_checks_md_lists_the_model_checks(self) -> None:
        ran = replace(PASSED, model="run", steps={**PASSED.steps, "model check": 0},
                      checks=[Check("fit_ok", True, True, 1.01, 1.05), Check("beats_previous", False, False, None, None)])
        text = checks_md(ran)
        self.assertIn("- Import check: exit 0\n- Model check: exit 0\n- Uncommitted files: none\n", text)
        self.assertIn('- `tests/test_b.py -k "x or y"`: exit 0\n\n'
                      "## Model checks\n"
                      "- `fit_ok`: pass (required), value 1.01, threshold 1.05\n"
                      "- `beats_previous`: fail (optional)\n\n"
                      "## Log\n", text)
        # The log part grows with the checks, so their lines do not push the commands' output out.
        self.assertIn("## Log\nLast 82 lines of checks.log:\n", text)

    def test_checks_md_says_when_the_model_check_gave_no_verdict(self) -> None:
        skipped = checks_md(replace(PASSED, model="skipped"))
        self.assertIn("- Model check: skipped, every changed file matches `model_check_skip`\n", skipped)
        self.assertIn("## Model checks\nSkipped: every changed file matches `model_check_skip`.\n\n## Log\n", skipped)
        failed = checks_md(replace(PASSED, model="run", steps={**PASSED.steps, "model check": 3},
                                   problems=["model check failed with exit 3"]))
        self.assertIn("- Model check: exit 3\n", failed)
        self.assertIn("## Model checks\nNo verdict was read.\n\n## Log\n", failed)


class VerdictTest(unittest.TestCase):
    """`read_verdict` and `check_line` on files in a temp folder."""

    def setUp(self) -> None:
        """Make the folder the verdict is written to."""
        self.path = Path(tempfile.mkdtemp()) / "verdict.json"
        self.addCleanup(shutil.rmtree, self.path.parent, True)

    def reason(self, text: str) -> str:
        """Write `text` as the verdict and return why `read_verdict` refuses it."""
        self.path.write_text(text)
        with self.assertRaises(ValueError) as refused:
            read_verdict(self.path)
        return str(refused.exception)

    def test_a_valid_verdict(self) -> None:
        self.path.write_text(json.dumps({
            "checks": [{**FIT_OK, "name": "fit.ok-1", "value": 1, "note": "other keys are ignored"},
                       {"name": "beats_previous", "required": False, "status": "fail", "value": None}],
            "metrics": {"primary": 0.42},
        }))
        checks = read_verdict(self.path)
        self.assertEqual(checks, [Check("fit.ok-1", True, True, 1, 1.05),
                                  Check("beats_previous", False, False, None, None)])
        self.assertEqual([check_line(c) for c in checks],
                         ["`fit.ok-1`: pass (required), value 1, threshold 1.05", "`beats_previous`: fail (optional)"])
        # Twelve significant digits: enough to show a value that missed its threshold by little.
        self.assertEqual(check_line(Check("a", True, False, 0.5500004, 0.55)),
                         "`a`: fail (required), value 0.5500004, threshold 0.55")
        self.assertEqual(check_line(Check("b", True, True, 1250001, 1 / 3)),
                         "`b`: pass (required), value 1250001, threshold 0.333333333333")

    def test_no_file_and_a_folder_are_no_verdict(self) -> None:
        with self.assertRaises(ValueError) as refused:
            read_verdict(self.path)
        self.assertEqual(str(refused.exception), "the command wrote no verdict to $FACTORY_VERDICT")
        self.path.mkdir()
        with self.assertRaises(ValueError):
            read_verdict(self.path)

    def test_a_verdict_that_is_not_one(self) -> None:
        not_json = "the verdict could not be read as JSON"
        no_list = "the verdict needs a non-empty `checks` list"
        cases = {"{": not_json, "[" * 100_000: not_json, "": not_json,
                 "[]": no_list, "{}": no_list, '{"checks": []}': no_list, '{"checks": {"a": 1}}': no_list,
                 '{"checks": [1]}': "check 1 is not an object"}
        for text, reason in cases.items():
            with self.subTest(text[:20]):
                self.assertEqual(self.reason(text), reason)

    def test_a_check_with_a_bad_field(self) -> None:
        def one(**over: object) -> str:
            """Write a verdict with one check: a valid one, changed by `over`."""
            return json.dumps({"checks": [{**FIT_OK, **over}]})

        def without(key: str) -> str:
            """Write a verdict with one check that lacks `key`."""
            return json.dumps({"checks": [{k: v for k, v in FIT_OK.items() if k != key}]})

        name = "check 1: `name` must be 1 to 64 letters, digits, `_`, `.` or `-`"
        required = "check 1: `required` must be true or false"
        status = 'check 1: `status` must be "pass" or "fail"'
        value = "check 1: `value` must be a finite number"
        cases = [
            (without("name"), name), (one(name=1), name), (one(name=""), name), (one(name="a b"), name),
            (one(name="@team"), name), (one(name="a\n"), name), (one(name="x" * 65), name),
            (without("required"), required), (one(required="false"), required), (one(required=1), required),
            (without("status"), status), (one(status="warn"), status), (one(status=True), status),
            (one(value=True), value), (one(value="1.0"), value), (one(value=10**400), value),
            (one().replace("1.01", "NaN"), value), (one().replace("1.01", "Infinity"), value),
            (one().replace("1.01", "1e999"), value),
            (one(threshold=[1]), "check 1: `threshold` must be a finite number"),
        ]
        for text, reason in cases:
            with self.subTest(text):
                self.assertEqual(self.reason(text), reason)
        # The number in the reason is the place of the check in the list.
        second = json.dumps({"checks": [FIT_OK, {**FIT_OK, "status": "skip"}]})
        self.assertEqual(self.reason(second), 'check 2: `status` must be "pass" or "fail"')


class ChildTest(unittest.TestCase):
    """`run_child` on real commands in a temp folder."""

    def setUp(self) -> None:
        """Make the folder the commands run in."""
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.log: list[str] = []

    def run_child(self, cmd: list[str], seconds: float = 30, env: dict[str, str] | None = None) -> int | None:
        """Run `cmd` in the temp folder with a deadline `seconds` from now."""
        return run_child(cmd, str(self.tmp), time.monotonic() + seconds, self.log, env)

    def test_the_exit_code_and_the_output_come_back(self) -> None:
        code = self.run_child(["bash", "-c", "pwd; echo to stderr >&2; exit 3"])
        self.assertEqual(code, 3)
        self.assertEqual(self.log, ["$ bash -c 'pwd; echo to stderr >&2; exit 3'\n",
                                    f"{self.tmp}\nto stderr\n\n"])

    def test_a_command_that_cannot_start_is_exit_127(self) -> None:
        self.assertEqual(self.run_child(["no-such-command-for-the-gate"]), 127)
        self.assertIn("gate: cannot start", self.log[1])

    def test_the_environment_is_inherited_unless_one_is_given(self) -> None:
        self.assertEqual(self.run_child(["bash", "-c", 'echo "home=$HOME"']), 0)
        self.assertEqual(self.log[1], f"home={os.environ['HOME']}\n\n")
        self.assertEqual(self.run_child(["bash", "-c", 'echo "home=$HOME"'], env={"HOME": "/given"}), 0)
        self.assertEqual(self.log[3], "home=/given\n\n")

    def test_a_timeout_kills_the_whole_group(self) -> None:
        pidfile = self.tmp / "sleep.pid"
        start = time.monotonic()
        code = self.run_child(["bash", "-c", f"sleep 60 & echo $! > {shlex.quote(str(pidfile))}; wait"], 0.5)
        self.assertIsNone(code)
        self.assertLess(time.monotonic() - start, 5)
        self.assertTrue(gone(int(pidfile.read_text())), "the sleep outlived its group")

    def test_a_background_process_does_not_outlive_its_command(self) -> None:
        pidfile = self.tmp / "sleep.pid"
        code = self.run_child(["bash", "-c", f"sleep 60 & echo $! > {shlex.quote(str(pidfile))}"])
        self.assertEqual(code, 0)
        self.assertTrue(gone(int(pidfile.read_text())), "the sleep outlived its command")


if __name__ == "__main__":
    unittest.main()
