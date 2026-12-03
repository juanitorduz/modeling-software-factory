"""Tests for factorylib.context: finding a factory, the worktree guard, the uv clean-up."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "factory"))

from factorylib.context import Factory, LinkedWorktreeError, main_checkout, use_callers_environment

CONFIG = {"base_remote": "upstream", "base_branch": "dev"}


def git(*args: str, cwd: Path) -> None:
    """Run git in `cwd` with a fixed identity, and raise when it fails."""
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


class LoadTest(unittest.TestCase):
    """`Factory.load` on a temp repo that has a committed ``factory/``."""

    def setUp(self) -> None:
        """Make the repo and commit a minimal factory into it."""
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "proj"
        self.add_factory(self.repo)
        git("init", "-q", "-b", "dev", cwd=self.repo)
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "base", cwd=self.repo)

    def add_factory(self, folder: Path) -> Path:
        """Write a minimal ``factory/`` into `folder` and return its entry point."""
        script = folder / "factory" / "bin" / "job"
        script.parent.mkdir(parents=True)
        script.write_text("")
        (folder / "factory" / "config.json").write_text(json.dumps(CONFIG))
        return script

    def linked_worktree(self) -> Path:
        """Add a linked worktree of the repo and return its folder."""
        worktree = self.tmp / "wt"
        git("worktree", "add", "-q", "-b", "job", str(worktree), cwd=self.repo)
        return worktree

    def test_load_reads_the_config_and_names_the_paths(self) -> None:
        factory = Factory.load(self.repo / "factory" / "bin" / "job")
        self.assertEqual((factory.repo, factory.main), (self.repo, self.repo))
        self.assertEqual(factory.config, CONFIG)
        self.assertEqual(factory.root, self.repo / "factory")
        self.assertEqual(factory.jobs, self.repo / "factory" / "jobs")
        self.assertEqual(factory.base_ref, "upstream/dev")

    def test_a_copy_in_a_linked_worktree_is_refused(self) -> None:
        worktree = self.linked_worktree()
        with self.assertRaises(LinkedWorktreeError) as caught:
            Factory.load(worktree / "factory" / "bin" / "job")
        self.assertEqual(caught.exception.main, self.repo)

    def test_a_linked_worktree_runs_when_the_main_checkout_has_no_factory(self) -> None:
        worktree = self.linked_worktree()
        shutil.rmtree(self.repo / "factory")
        factory = Factory.load(worktree / "factory" / "bin" / "job")
        self.assertEqual((factory.repo, factory.main), (worktree, self.repo))

    def test_a_copy_outside_a_repository_runs(self) -> None:
        plain = self.tmp / "plain"
        script = self.add_factory(plain)
        self.assertIsNone(main_checkout(plain))
        factory = Factory.load(script)
        self.assertEqual((factory.repo, factory.main), (plain, plain))


class EnvironmentTest(unittest.TestCase):
    """`use_callers_environment` on plain dicts."""

    def test_the_scripts_own_environment_is_removed(self) -> None:
        environ = {"VIRTUAL_ENV": "/uv/env", "PATH": "/uv/env/bin:/usr/bin:/bin"}
        use_callers_environment(environ, "/uv/env")
        self.assertEqual(environ, {"PATH": "/usr/bin:/bin"})

    def test_another_virtual_environment_is_left_alone(self) -> None:
        environ = {"VIRTUAL_ENV": "/project/.venv", "PATH": "/project/.venv/bin:/usr/bin"}
        use_callers_environment(environ, "/uv/env")
        self.assertEqual(environ, {"VIRTUAL_ENV": "/project/.venv", "PATH": "/project/.venv/bin:/usr/bin"})

    def test_no_virtual_environment_changes_nothing(self) -> None:
        environ = {"PATH": "/usr/bin"}
        use_callers_environment(environ, "/uv/env")
        self.assertEqual(environ, {"PATH": "/usr/bin"})


if __name__ == "__main__":
    unittest.main()
