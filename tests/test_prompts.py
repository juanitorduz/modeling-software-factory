"""Checks on the prompt files: the wrappers match the roles, no upstream text is left, no paradigm is named."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROLES = ROOT / "factory" / "roles"
SKILL = ROOT / ".claude" / "skills" / "factory" / "SKILL.md"
# harness folder -> (allowed frontmatter keys, the key that lists skills, the key that sets the effort)
HARNESSES = {
    ".claude": ({"name", "description", "tools", "model", "effort", "skills"}, "skills", "effort"),
    ".omp": (
        {"name", "description", "tools", "model", "thinking-level", "autoloadSkills"},
        "autoloadSkills",
        "thinking-level",
    ),
}
# role -> (model, effort), the same in both harnesses
MODEL_EFFORT = {
    "intake": ("fable", "high"),
    "spec-writer": ("opus", "xhigh"),
    "builder": ("opus", "xhigh"),
    "reviewer-code": ("opus", "high"),
    "reviewer-modeling": ("opus", "high"),
    "reviewer-security": ("opus", "high"),
    "groomer": ("fable", "high"),
    "groom-reviewer": ("opus", "high"),
    "groom-consolidator": ("opus", "high"),
}
SKILLS = {
    "intake": [],
    "spec-writer": ["codebase-design"],
    "builder": ["ponytail", "tdd", "diagnosing-bugs", "pr"],
    "reviewer-code": ["ponytail-review"],
    "reviewer-modeling": ["ponytail-review"],
    "reviewer-security": ["ponytail-review"],
    "groomer": ["grilling"],
    "groom-reviewer": ["ponytail-review"],
    "groom-consolidator": [],
}
# The Claude Code names; omp uses the same names in lower case. Intake and the groom roles have no shell.
TOOLS = {
    "intake": ["Read", "Grep", "Glob", "Write"],
    "spec-writer": ["Read", "Grep", "Glob", "Bash", "Write"],
    "builder": ["Read", "Grep", "Glob", "Bash", "Edit", "Write"],
    "reviewer-code": ["Read", "Grep", "Glob", "Bash", "Write"],
    "reviewer-modeling": ["Read", "Grep", "Glob", "Bash", "Write"],
    "reviewer-security": ["Read", "Grep", "Glob", "Bash", "Write"],
    "groomer": ["Read", "Grep", "Glob", "Write"],
    "groom-reviewer": ["Read", "Grep", "Glob", "Write"],
    "groom-consolidator": ["Read", "Grep", "Glob", "Write"],
}
STALE = [
    "factory/bin/route", "approver", "Port:", "SendMessage", ".worktrees", "gh issue comment",
    "--label factory", "gh pr create", "git push -u", "push, and", "opens the draft PR",
    "agent-browser", "merge-checks", "reviewer-ux", "reviewer-ui", "run_in_background",
]
# Words of one modeling paradigm. The factory's own files name none of them: a project says
# what counts for its models in `## Modeling hot spots` of its PROJECT.md. A match is bounded
# by non-letters, so `rhat_max` is one, and "templates", "priority" and "process" are not.
PARADIGM = re.compile(
    r"(?<![a-z])(likelihoods?|priors?|posteriors?|r-?hat|ess|mcmc|nuts|hmc|divergences?|plates?"
    r"|log_prob|logsumexp|jacobians?)(?![a-z])", re.I)


type Meta = dict[str, str | list[str]]


def names(folder: Path) -> list[str]:
    """Return the names of the Markdown files in `folder`, without the suffix."""
    return sorted(p.stem for p in folder.glob("*.md"))


def prompt_files() -> list[Path]:
    """Return the orchestrator skill, the role prompts and the agent wrappers of both harnesses."""
    files = [SKILL] + sorted(ROLES.glob("*.md"))
    for harness in HARNESSES:
        files += sorted((ROOT / harness / "agents").glob("*.md"))
    return files


def parse(path: Path) -> tuple[Meta, str]:
    """Split an agent file into its frontmatter and its body.

    Parameters
    ----------
    path : Path
        A Markdown file that starts with a ``---`` block.

    Returns
    -------
    tuple[Meta, str]
        The frontmatter and the body. A frontmatter value is a string, or a
        list for ``- item`` lines and for ``[a, b]``.
    """
    lines = path.read_text().splitlines()
    assert lines[0] == "---", path
    end = lines.index("---", 1)
    meta: Meta = {}
    items: list[str] | None = None  # the list that `- item` lines extend
    for line in lines[1:end]:
        if line.startswith("  - "):
            assert items is not None, path
            items.append(line[4:].strip())
            continue
        key, _, value = line.partition(":")
        value = value.strip()
        items = None
        if value.startswith("[") and value.endswith("]"):
            meta[key] = [v.strip() for v in value[1:-1].split(",") if v.strip()]
        elif value:
            meta[key] = value
        else:
            meta[key] = items = []
    return meta, "\n".join(lines[end + 1:])


def claude_skill(name: str) -> str:
    """Return the name Claude Code uses for a skill: its plugin, a colon, the skill."""
    return ("ponytail:" if name.startswith("ponytail") else "mattpocock-skills:") + name


class PromptTests(unittest.TestCase):
    """The agent files of both harnesses agree with the role files and with each other."""

    def test_wrappers_match_roles(self) -> None:
        roles = names(ROLES)
        self.assertEqual(roles, sorted(SKILLS))
        for harness, (allowed, skills_key, effort_key) in HARNESSES.items():
            folder = ROOT / harness / "agents"
            self.assertEqual(names(folder), roles, harness)
            for role in roles:
                with self.subTest(harness=harness, role=role):
                    meta, body = parse(folder / (role + ".md"))
                    self.assertEqual(meta["name"], role)
                    self.assertIn(f"`factory/roles/{role}.md`", body)
                    self.assertLessEqual(set(meta), allowed)
                    self.assertEqual((meta["model"], meta.get(effort_key)), MODEL_EFFORT[role])
                    want, tools = SKILLS[role], TOOLS[role]
                    if harness == ".claude":
                        want = [claude_skill(s) for s in want]
                    else:
                        tools = [t.lower() for t in tools]
                    tools_line = meta["tools"]
                    assert isinstance(tools_line, str), tools_line
                    self.assertEqual([t.strip() for t in tools_line.split(",")], tools)
                    self.assertEqual(meta.get(skills_key, []), want)

    def test_no_stale_text(self) -> None:
        for path in prompt_files():
            text = path.read_text()
            for stale in STALE:
                with self.subTest(file=str(path.relative_to(ROOT)), stale=stale):
                    self.assertNotIn(stale, text)

    def test_no_paradigm_words(self) -> None:
        factory = ROOT / "factory"
        code = sorted((factory / "factorylib").glob("*.py")) + [factory / "bin" / "gate", factory / "bin" / "job"]
        for path in [*prompt_files(), *code, factory / "PROJECT.md"]:
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertEqual(PARADIGM.findall(path.read_text()), [])

    def test_the_paradigm_pattern(self) -> None:
        found = PARADIGM.findall("Priors, the likelihood, R-hat, rhat_max, ess_bulk, ESS, `log_prob`, plates")
        self.assertEqual([word.lower() for word in found],
                         ["priors", "likelihood", "r-hat", "rhat", "ess", "ess", "log_prob", "plates"])
        self.assertEqual(PARADIGM.findall("templates, priority, process, unless"), [])


if __name__ == "__main__":
    unittest.main()
