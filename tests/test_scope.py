"""Tests for factorylib.scope: the path matcher and the test scope of a spec.

`read_scope` reads the disk, so its tests build a small folder of files. No
git and no subprocess is needed.
"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "factory"))

from factorylib.scope import Changed, Scope, ScopeError, matches, read_scope, scope_lines

FLAGS = ["-k", "-m"]
CODE = ["*.py"]
DOCS_ONLY: Changed = [("M", "docs/notes.md")]
CONFIG = {"scope_flags": FLAGS, "code_patterns": CODE}


def spec_text(*lines: str) -> str:
    """Write a spec whose test scope holds `lines`."""
    return "# Title\n\n## Test scope\n```\n" + "\n".join(lines) + "\n```\n\n## Notes\nNone.\n"


class MatchesTest(unittest.TestCase):
    """`matches`, the matcher behind ``protected_paths`` and ``code_patterns``."""

    def test_a_star_also_matches_a_slash(self) -> None:
        self.assertTrue(matches(".github/workflows/deep/x.yml", [".github/*"]))
        self.assertTrue(matches("pkg/sub/a.py", ["*.py"]))

    def test_case_is_ignored_on_both_sides(self) -> None:
        self.assertTrue(matches(".Claude/agents/evil.md", [".claude/*"]))
        self.assertTrue(matches("pkg/a.py", ["*.PY"]))

    def test_a_pattern_must_match_the_whole_path(self) -> None:
        self.assertTrue(matches(".pre-commit-config.yaml", [".pre-commit-config.yaml"]))
        self.assertFalse(matches("docs/.pre-commit-config.yaml", [".pre-commit-config.yaml"]))
        self.assertFalse(matches("factory.md", ["factory/*"]))
        self.assertFalse(matches("pkg/a.pyx", ["*.py"]))

    def test_one_matching_pattern_is_enough(self) -> None:
        self.assertTrue(matches("pkg/a.R", ["*.py", "*.R"]))

    def test_no_pattern_matches_nothing(self) -> None:
        self.assertFalse(matches("pkg/a.py", []))


class ScopeLinesTest(unittest.TestCase):
    """`scope_lines`: which lines of a spec are the test scope."""

    def test_a_spec_without_the_section_gives_none(self) -> None:
        self.assertIsNone(scope_lines(""))
        self.assertIsNone(scope_lines("# Title\n\n```\ntests/test_a.py\n```\n"))

    def test_only_the_exact_heading_opens_the_section(self) -> None:
        for heading in ("### Test scope", "## Test scope notes", "Test scope", "# Test scope"):
            with self.subTest(heading):
                self.assertIsNone(scope_lines(f"{heading}\n```\ntests/test_a.py\n```\n"))

    def test_the_heading_may_differ_in_case_and_spacing(self) -> None:
        self.assertEqual(scope_lines("  ## TEST Scope  \n```\ntests/test_a.py\n```\n"), ["tests/test_a.py"])

    def test_fence_lines_and_blank_lines_are_skipped(self) -> None:
        text = "## Test scope\n```text\n\n  tests/test_a.py  \n\n\ttests/test_b.py -k x\n```\n"
        self.assertEqual(scope_lines(text), ["tests/test_a.py", "tests/test_b.py -k x"])

    def test_prose_before_the_fence_is_not_scope(self) -> None:
        text = "## Test scope\nRun these two.\n\n```\ntests/test_a.py\n```\n"
        self.assertEqual(scope_lines(text), ["tests/test_a.py"])

    def test_a_section_without_a_fenced_block_is_empty(self) -> None:
        self.assertEqual(scope_lines("## Test scope\ntests/test_a.py\n"), [])
        self.assertEqual(scope_lines("## Test scope\n```\n\n```\n"), [])

    def test_the_next_heading_ends_the_section(self) -> None:
        text = "## Test scope\nSee below.\n\n## Notes\n```\ntests/test_a.py\n```\n"
        self.assertEqual(scope_lines(text), [])

    def test_only_the_first_fenced_block_counts(self) -> None:
        text = "## Test scope\n```\ntests/test_a.py\n```\n\n```\ntests/test_b.py\n```\n"
        self.assertEqual(scope_lines(text), ["tests/test_a.py"])

    def test_a_fence_that_never_closes_runs_to_the_end(self) -> None:
        self.assertEqual(scope_lines("## Test scope\n```\ntests/test_a.py\n## Notes\n"),
                         ["tests/test_a.py", "## Notes"])


class ReadScopeTest(unittest.TestCase):
    """`read_scope` on a folder that stands in for a job's worktree."""

    def setUp(self) -> None:
        """Make a worktree with a few files, and files outside it."""
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "wt"
        for name in ("pkg/a.py", "tests/test_a.py", "tests/test_a.R", "tests/sub/test_b.py",
                     "tests/with space.py", "../outside.py", "../wt-other/test_c.py"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")
        (self.root / "tests" / "link_inside.py").symlink_to(self.root / "tests" / "test_a.py")
        (self.root / "tests" / "link_outside.py").symlink_to(self.tmp / "outside.py")
        self.spec = self.tmp / "spec.md"

    def read(self, *lines: str, changed: Changed = DOCS_ONLY, flags: list[str] = FLAGS,
             code: list[str] = CODE) -> Scope:
        """Write a spec with `lines` as its scope and read it back."""
        self.spec.write_text(spec_text(*lines))
        return read_scope(self.spec, str(self.root), changed, {"scope_flags": flags, "code_patterns": code})

    def refused(self, *lines: str, changed: Changed = DOCS_ONLY, flags: list[str] = FLAGS,
                code: list[str] = CODE) -> str:
        """Assert that a scope with `lines` is refused, and return the message."""
        with self.assertRaises(ScopeError) as caught:
            self.read(*lines, changed=changed, flags=flags, code=code)
        return str(caught.exception)

    def test_each_line_is_one_run_with_its_tokens(self) -> None:
        self.assertEqual(
            self.read("tests/test_a.py", 'tests/sub/test_b.py -k "Gompertz or Weibull" -m slow'),
            [("tests/test_a.py", ["tests/test_a.py"]),
             ('tests/sub/test_b.py -k "Gompertz or Weibull" -m slow',
              ["tests/sub/test_b.py", "-k", "Gompertz or Weibull", "-m", "slow"])],
        )

    def test_a_line_may_name_several_files_of_any_type(self) -> None:
        self.assertEqual(self.read("tests/test_a.py tests/test_a.R 'tests/with space.py'"),
                         [("tests/test_a.py tests/test_a.R 'tests/with space.py'",
                           ["tests/test_a.py", "tests/test_a.R", "tests/with space.py"])])

    def test_a_node_suffix_is_kept_and_its_file_must_exist(self) -> None:
        self.assertEqual(self.read("tests/test_a.py::TestX::test_y")[0][1], ["tests/test_a.py::TestX::test_y"])
        self.assertIn("not an existing file", self.refused("tests/missing.py::test_y"))

    def test_the_same_line_twice_is_two_runs(self) -> None:
        self.assertEqual(len(self.read("tests/test_a.py", "tests/test_a.py")), 2)

    def test_a_missing_spec_or_section_is_refused(self) -> None:
        with self.assertRaises(ScopeError) as caught:
            read_scope(self.tmp / "no-spec.md", str(self.root), DOCS_ONLY, CONFIG)
        self.assertIn("no `## Test scope` section", str(caught.exception))
        self.spec.write_text("# Title\n\nNo scope here.\n")
        with self.assertRaises(ScopeError) as caught:
            read_scope(self.spec, str(self.root), DOCS_ONLY, CONFIG)
        self.assertIn("no `## Test scope` section", str(caught.exception))

    def test_an_empty_block_is_refused(self) -> None:
        self.assertIn("no lines in a fenced block", self.refused())
        self.assertIn("no lines in a fenced block", self.refused("", "  "))

    def test_what_is_not_a_file_in_the_worktree_is_refused(self) -> None:
        cases = {
            "a directory": "tests/",
            "a file and a directory": "tests/test_a.py tests/",
            "the worktree itself": ".",
            "a missing file": "tests/test_missing.py",
            "an empty token": 'tests/test_a.py ""',
            "a file above the worktree": "../outside.py",
            "a folder whose name starts like the worktree's": "../wt-other/test_c.py",
            "an absolute path outside": str(self.tmp / "outside.py"),
            "a link that leaves the worktree": "tests/link_outside.py",
        }
        for name, line in cases.items():
            with self.subTest(name):
                self.assertIn("is not an existing file in the worktree", self.refused(line))

    def test_a_link_that_stays_inside_is_a_file(self) -> None:
        self.assertEqual(self.read("tests/link_inside.py")[0][1], ["tests/link_inside.py"])

    def test_the_worktree_may_be_reached_through_a_link(self) -> None:
        link = self.tmp / "wt-link"
        link.symlink_to(self.root)
        self.spec.write_text(spec_text("tests/test_a.py"))
        self.assertEqual(read_scope(self.spec, str(link), DOCS_ONLY, CONFIG),
                         [("tests/test_a.py", ["tests/test_a.py"])])

    def test_an_option_outside_the_flags_is_refused(self) -> None:
        for line in ("tests/test_a.py -p evil", "tests/test_a.py --co", "tests/test_a.py -k=x",
                     "tests/test_a.py --", "-x tests/test_a.py"):
            with self.subTest(line):
                self.assertIn("a line may hold only files and the flags -k, -m", self.refused(line))

    def test_a_flag_needs_a_value_and_a_line_needs_a_file(self) -> None:
        self.assertEqual(self.refused("tests/test_a.py -k"), "`-k` has no value in `tests/test_a.py -k`")
        self.assertEqual(self.refused("-k x"), "`-k x` names no test file")
        self.assertEqual(self.refused("-k x -m slow"), "`-k x -m slow` names no test file")

    def test_a_flag_value_is_never_read_as_a_file(self) -> None:
        self.assertEqual(self.read("tests/test_a.py -k tests/")[0][1], ["tests/test_a.py", "-k", "tests/"])
        self.assertEqual(self.refused("-k tests/test_a.py"), "`-k tests/test_a.py` names no test file")

    def test_the_flags_come_from_the_caller(self) -> None:
        self.assertEqual(self.read('tests/test_a.R --grep "a b"', flags=["--grep"])[0][1],
                         ["tests/test_a.R", "--grep", "a b"])
        self.assertIn("a line may hold only files and the flags -k\n",
                      self.refused("tests/test_a.py -m slow", flags=["-k"]) + "\n")
        self.assertIn("a line may hold only files\n", self.refused("tests/test_a.py -k x", flags=[]) + "\n")

    def test_a_line_that_cannot_be_split_is_refused(self) -> None:
        self.assertIn('cannot split `tests/test_a.py -k "unclosed`', self.refused('tests/test_a.py -k "unclosed'))

    def test_one_bad_line_refuses_the_whole_scope(self) -> None:
        self.assertIn("`tests/`", self.refused("tests/test_a.py", "tests/"))

    def test_none_gives_no_runs_when_no_code_changed(self) -> None:
        # The apostrophe shows that the line is matched before any splitting.
        self.assertEqual(self.read("none: docs only, doesn't touch code"), [])
        self.assertEqual(self.read("none: nothing changed at all", changed=[]), [])

    def test_none_is_refused_when_code_changed(self) -> None:
        changed: Changed = [("M", "docs/notes.md"), ("A", "pkg/mod\u00e9le.py"), ("D", "PKG/OLD.PY")]
        self.assertEqual(self.refused("none: small", changed=changed),
                         "`none:` is not allowed, the branch changes pkg/mod\u00e9le.py, PKG/OLD.PY")

    def test_the_code_patterns_come_from_the_caller(self) -> None:
        changed: Changed = [("M", "pkg/a.R")]
        self.assertIn("pkg/a.R", self.refused("none: no code", changed=changed, code=["*.R"]))
        self.assertEqual(self.read("none: no code", changed=changed, code=["*.py"]), [])
        self.assertEqual(self.read("none: no code", changed=[("M", "pkg/a.py")], code=[]), [])

    def test_none_must_be_the_only_line(self) -> None:
        self.assertEqual(self.refused("none: docs only", "tests/test_a.py"), "`none:` must be the only line")

    def test_changed_code_is_reported_before_an_extra_line(self) -> None:
        self.assertEqual(self.refused("none: docs only", "tests/test_a.py", changed=[("M", "pkg/a.py")]),
                         "`none:` is not allowed, the branch changes pkg/a.py")

    def test_each_config_key_is_read_only_where_it_is_needed(self) -> None:
        # A config from before a key existed must still work for the scopes that do not use it.
        self.spec.write_text(spec_text("tests/test_a.py -k x"))
        self.assertEqual(read_scope(self.spec, str(self.root), [("M", "pkg/a.py")], {"scope_flags": FLAGS}),
                         [("tests/test_a.py -k x", ["tests/test_a.py", "-k", "x"])])
        self.spec.write_text(spec_text("none: docs only"))
        self.assertEqual(read_scope(self.spec, str(self.root), DOCS_ONLY, {"code_patterns": CODE}), [])

    def test_none_counts_only_as_the_first_line(self) -> None:
        self.assertIn("`none:` in `none: docs only` is not an existing file",
                      self.refused("tests/test_a.py", "none: docs only"))


if __name__ == "__main__":
    unittest.main()
