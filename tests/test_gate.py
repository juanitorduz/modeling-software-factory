"""Tests for factory/bin/gate. Each test builds a temp repo; nothing touches the network."""

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path

type ConfigValue = str | int | list[str] | None

GATE = Path(__file__).resolve().parents[1] / "factory" / "bin" / "gate"

RECORDER = """\
import json, os, sys
with open(os.environ["RECORD_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
sys.exit(int(os.environ.get("RECORD_EXIT", "0")))
"""

CHECKS_OK = ': "${FACTORY_BASE:?}"\necho "checks ran, base=$FACTORY_BASE"\n'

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
    return "# Title\n\n## Test scope\n```\n" + "\n".join(lines) + "\n```\n"


class GateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.main = self.tmp / "repo"
        self.wt = self.tmp / "wt"
        self.record = self.tmp / "record.jsonl"
        self.job_dir = self.main / "factory" / "jobs" / "j1"
        self.env = {
            **os.environ,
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
        (self.main / "factory" / "bin").mkdir(parents=True)
        shutil.copy(str(GATE), str(self.main / "factory" / "bin" / "gate"))
        (self.job_dir / "round-1").mkdir(parents=True)
        (self.job_dir / "job.json").write_text(json.dumps({"worktree": str(self.wt), "round": 1}))
        self.spec(scope("tests/test_a.py"))
        self.checks(CHECKS_OK)
        self.config()

    # helpers

    def git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=str(cwd), env=self.env, check=True,
                              capture_output=True, text=True).stdout

    def write(self, root: Path, files: dict[str, str]) -> None:
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def commit(self, files: dict[str, str]) -> None:
        self.write(self.wt, files)
        self.git(self.wt, "add", "-A")
        self.git(self.wt, "commit", "-q", "-m", "change")

    def reset(self) -> None:
        self.git(self.wt, "reset", "-q", "--hard", "origin/main")
        self.git(self.wt, "clean", "-fdq")
        if self.record.exists():
            self.record.unlink()

    def config(self, **over: ConfigValue) -> None:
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

    def spec(self, text: str) -> None:
        (self.job_dir / "spec.md").write_text(text)

    def checks(self, body: str) -> None:
        (self.main / "factory" / "checks.sh").write_text("#!/usr/bin/env bash\n" + body)

    def gate_cmd(self, *args: str) -> list[str]:
        return [sys.executable, str(self.main / "factory" / "bin" / "gate"), "j1", *args]

    def run_gate(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(self.gate_cmd(*args), env={**self.env, **env}, cwd=str(self.tmp),
                              capture_output=True, text=True, timeout=30)

    def command_calls(self) -> list[list[str]]:
        """The arguments of every run of the test command."""
        if not self.record.exists():
            return []
        return [json.loads(line) for line in self.record.read_text().splitlines()]

    def assert_verdict(self, res: subprocess.CompletedProcess[str], verdict: str) -> None:
        self.assertNotIn("Traceback", res.stdout + res.stderr)
        self.assertIn("GATE: " + verdict, res.stdout, res.stderr)
        self.assertEqual(res.returncode, 0 if verdict == "PASS" else 1)

    def snapshot(self) -> dict[str, bytes | None]:
        return {str(p.relative_to(self.job_dir)): p.read_bytes() if p.is_file() else None
                for p in sorted(self.job_dir.rglob("*"))}

    def assert_gone(self, pid: int) -> None:
        end = time.monotonic() + 3
        while time.monotonic() < end:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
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

    def test_protected_path_fails(self) -> None:
        def add() -> None:
            self.commit({".github/workflows/x.yml": "on: push\n"})

        def rename() -> None:
            (self.wt / ".github" / "workflows").mkdir(parents=True)
            self.git(self.wt, "mv", "docs/ci.yml", ".github/workflows/x.yml")
            self.git(self.wt, "commit", "-q", "-m", "rename")

        def edit() -> None:
            self.commit({".pre-commit-config.yaml": "repos: [evil]\n"})

        def non_ascii() -> None:
            self.commit({".github/workflows/\u00e9.yml": "on: push\n"})

        def double_quote() -> None:
            self.commit({'.github/workflows/a"b.yml': "on: push\n"})

        def other_case() -> None:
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

    def test_dirty_tree_fails_and_names_file(self) -> None:
        self.commit({"pkg/a.py": "A = 2\n"})
        self.checks("echo rewritten >> README.md\n")
        res = self.run_gate()
        self.assert_verdict(res, "FAIL")
        self.assertIn("README.md", res.stdout)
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
                    self.assertNotEqual(proc.wait(timeout=5), 0)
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
        copy = self.wt / "factory" / "bin" / "gate"
        copy.parent.mkdir(parents=True)
        shutil.copy(str(GATE), str(copy))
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


if __name__ == "__main__":
    unittest.main()
