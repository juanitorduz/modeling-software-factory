# Modeling Software Factory Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** final. Three adversarial reviews are folded in. The approaches that were considered and what each review changed are in `2026-12-03-modeling-software-factory-history.md`; nothing there is an instruction.

**Goal:** A GPLv3 template, derived from ZazenCodes' `software-factory-claude-code-v2`, that installs an issue-driven factory into any of Juan's Python modeling or open-source repos, runs under Claude Code and Oh My Pi, and ends every reviewed job in a draft pull request that a human merges.

**Architecture:** Keep upstream's shape: one orchestrator skill, one agent per role, scripts own all state, every step leaves a file in `factory/jobs/<id>/`. Four changes carry the rest. Role prompts move to harness-neutral `factory/roles/*.md` with a thin wrapper per harness. The merge path and the approver are deleted. The script, not an agent, pushes the branch and opens the PR, and only after the review rounds. The gate runs the repo's hooks on changed files plus the tests the spec names, never the full suite.

**Tech Stack:** Python 3.9+ standard library (this machine's `python3` is 3.9.6), bash, `git`, `gh`, `pre-commit` or `prek`, pytest. Claude Code 2.1.257+ (installed: 2.1.332). omp 19+ (installed: 19.2.1). Plugins `ponytail` and `mattpocock-skills`, installed in every Claude Code and omp profile.

**Spec:** the request in the session of 2026-12-03, restated under "Requirements" and "Decisions", plus upstream at commit `f590792` of `zazencodes/zazencodes-season-3`, folder `src/software-factory-claude-code-v2`.

## Requirements and where each one lands

| # | Requirement | Lands in |
|---|---|---|
| R1 | Works with Claude Code and Oh My Pi | Tasks 3, 4, 6 |
| R2 | Drop `reviewer-ux` and `reviewer-ui` | Task 3 |
| R3 | A modeling reviewer: math, concepts, statistics, causal inference | Task 3 |
| R4 | Never merge to main or master; the workflow ends with a PR | Tasks 1, 2, 5 |
| R5 | Checks are lint and pre-commit plus scoped tests, never the full suite | Task 2 |
| R6 | Reviewers use the ponytail skill | Tasks 3, 4 |
| R7 | Rely on the skills in `mattpocock/skills` | Tasks 3, 4, 5 |
| R8 | Same license as upstream (GPLv3) | Tasks 0, 5 |
| R9 | Paseo integration | Tasks 4, 5, 6 |
| R10 | One factory per project | Task 5 (`INSTALL.md`) |

Two direct answers:

- **UI reviewers and the dashboard.** You do not need them. `reviewer-ux` and `reviewer-ui` review UI changes in the project being built: they start its dev server and look at pages. The dashboard is one static file, `factory/dashboard.html`, that reads `job.json` files over `python3 -m http.server`. It has no connection to those agents. Removing them also removes the `ports` config, the `agent-browser` steps and the `ui` surface.
- **Paseo.** Yes. Level 0 needs nothing: Paseo already runs Claude Code and omp as providers, so `/factory run` works inside a Paseo agent. Level 1 is in this plan and is prompt-only: the orchestrator watches each job's PR with `subscribe_change_request`, so CI failures and review comments come back to you. Level 2 is deferred: a workspace per job, a nightly `paseo schedule`, a Paseo Hub trigger on the queue label, and Paseo `create_agent` as a cross-provider way to spawn the role agents.

## Global Constraints

- License: GPLv3, `LICENSE` copied byte for byte from upstream. `README.md` names upstream, the commit, the date and the list of changes (GPLv3 section 5a).
- Never merge. No script and no agent runs `gh pr merge`, merges into the base branch, or pushes to it. This holds for `main` and `master`. The scripts have no merge code, and the install writes deny rules for both harnesses.
- Only `factory/bin/job` talks to GitHub for the factory. It pushes the job branch, opens the draft PR, comments on the job's issue or PR, and labels the issue. No role agent and no orchestrator step runs `gh` or `git push`.
- A job that passes the gate and finishes its review rounds ends in a draft PR. A job that is blocked, or never passes the gate, opens no PR and waits in `needs-human`.
- The gate never runs a full test suite. It runs the repo's hooks on the files the branch changed and pytest on the spec's test scope.
- Both harnesses run the same skill file, the same role bodies and the same scripts. Only the 12 wrapper files differ.
- Two install modes, chosen per repo. Committed, for a repo you own such as numpyro_forecast: the factory files are tracked and arrive through a draft PR. Local, for a shared repo such as pymc-marketing or numpyro: the files are ignored through `.git/info/exclude` and no tracked file changes.
- The factory files stay GPLv3 wherever they are copied. `factory/LICENSE` and `factory/README.md` travel with them and name the paths they cover. In committed mode they stay out of the project's built package.
- Job worktrees live in `~/Documents/worktrees/<repo>-<job-id>`.
- Scripts use only the standard library and run on Python 3.9. No new dependency.
- No ponytail or mattpocock skill text is copied into this repo. The agents load the installed skills.
- Models: Fable for intake, Opus for every other role, set in the wrappers of both harnesses. No wrapper names Sonnet or Haiku.
- Prose in every file: plain words, no em dashes, no filler.

## File map

```
README.md  INSTALL.md  LICENSE                     rewritten, rewritten, verbatim
.claude/skills/factory/SKILL.md                    the orchestrator; omp reads .claude/skills too
.claude/agents/<role>.md   x6                      Claude Code wrapper: frontmatter + one line
.omp/agents/<role>.md      x6                      omp wrapper: frontmatter + one line
factory/roles/<role>.md    x6                      the role prompts, shared by both harnesses
factory/bin/job                                    state machine; the only code that talks to GitHub
factory/bin/gate                                   protected paths, checks.sh, scoped pytest, timeout
factory/checks.sh                                  per project: set up the worktree, run the hooks
factory/config.json                                see Contracts
factory/PROJECT.md                                 template: what this project is, setup, hot spots
factory/dashboard.html                             small edits
factory/LICENSE  factory/README.md                 GPLv3 text, and a notice naming the covered paths
tests/test_job.py  test_gate.py  test_prompts.py   stdlib unittest, template repo only
docs/superpowers/plans/                            this plan, its history, the three reviews
```

Roles: `intake`, `spec-writer`, `builder`, `reviewer-code`, `reviewer-modeling`, `reviewer-security`.

Deleted from upstream: `reviewer-ux.md`, `reviewer-ui.md`, `approver.md`, `factory/bin/route`, `DESIGN.md`, `examples/`, `docs/assets/`.

## Contracts

### `factory/config.json`

```json
{
  "concurrency": 1,
  "max_rounds": 3,
  "base_remote": "origin",
  "base_branch": "main",
  "push_remote": "origin",
  "worktree_root": "~/Documents/worktrees",
  "labels": { "queue": "factory", "needs_info": "factory:needs-info", "needs_human": "factory:needs-human" },
  "python": "uv run python",
  "package": "__PACKAGE__",
  "checks_timeout_seconds": 1200,
  "protected_paths": ["factory/*", ".claude/*", ".omp/*", ".github/*", ".pre-commit-config.yaml"],
  "prices_usd_per_mtok": { "...": "unchanged from upstream" }
}
```

- Removed keys: `merge_method`, `routing`, `surface_reviewers`, `ports`.
- `labels` is read on every run. To rename a label after the install, run `gh label edit <old> --name <new>` first, so open issues keep it, then change the name here. The queue label defaults to `factory`.
- `protected_paths` covers the factory itself and the harness config. That matters in committed mode, where those files are part of every branch.
- `base_remote` is the remote whose repo holds the issues and receives the PR. `push_remote` is where job branches go. numpyro: `base_remote: upstream`, `push_remote: origin`, `base_branch: master`. pymc-marketing and numpyro_forecast: `origin` for both.
- `python` is the interpreter command the gate uses for the import check and for pytest. `package` is the import name whose file must sit under the worktree; `null` skips that check (the blog). The gate refuses to run while `package` is `"__PACKAGE__"`.
- `checks_timeout_seconds` is at most 3400: omp stops a shell call at 3600 seconds.
- Reviewers: every job gets `code`, plus one reviewer per surface that intake names. A surface is valid when `factory/roles/reviewer-<surface>.md` exists; anything else is refused. `job.json` stores `agents.reviewers` as a list, for example `["code", "modeling"]`. Models are set in the wrappers.

### Stages (`TRANSITIONS` in `factory/bin/job`)

```python
TRANSITIONS = {
    "intake": {"needs-info", "rejected", "spec"},
    "needs-info": {"intake", "rejected"},
    "spec": {"build"},
    "build": {"gate", "needs-human"},
    "gate": {"review", "build", "needs-human"},
    "review": {"build", "needs-human"},
    "needs-human": {"build", "rejected"},
}
```

`approve` and `merging` are gone. `merged` stays reachable from any unfinished stage, and only when GitHub reports the PR as merged. `rejected` is reachable from any unfinished stage through `job reject`, so a job whose issue was closed mid-build can be dropped and its slot freed.

| Move | What the script does |
|---|---|
| `create` | Requires an open issue that carries `labels.queue` and is assigned to the operator; `assignees` joins the fields `fetch_issue` asks for. Fetches the base and runs `git worktree add --no-track -b <branch> <worktree> <base_remote>/<base_branch>`, so intake reads the base branch and not whatever the main checkout has checked out. Worktree path: `<worktree_root>/<folder name of the main checkout>-<job-id>`. |
| `intake → spec` | Posts intake's decision on the issue, as upstream. Sets `agents.reviewers`. |
| `intake → needs-info`, `→ rejected` | As upstream: posts intake's text on the issue, then adds the `needs_info` label, or removes the queue label on a reject. |
| `needs-info → intake` | As upstream: the author or the operator replied on the issue. Removes the `needs_info` label and refreshes `issue.md`. |
| `build → gate` | Requires `STATUS: READY`, `pr.md`, a clean tree, commits ahead of the base. |
| `gate → review` | Requires `GATE: PASS` for HEAD. No push. |
| `review → build` | A review says CHANGES and rounds remain. |
| `review → needs-human` | Requires `pr.md`. Writes `decision.md`: `READY` when every review passed, `ESCALATE` when CHANGES remain in the last round, then one line per reviewer with its verdict and the round. Pushes the branch to `push_remote`. Looks for an open PR with `gh pr list --head <branch>`; creates a draft PR when there is none, otherwise updates its body. Labels the issue `needs_human`. On `ESCALATE` it comments on the PR: "Draft, not ready: the <reviewer names> review still asks for changes." No local path appears in a comment. A `READY` PR gets no comment. Never marks the PR ready. |
| `build → needs-human`, `gate → needs-human` | Blocked, or the gate failed in the last round. `decision.md` starts `ESCALATE`. No push. Labels the issue `needs_human` and posts the decision on the PR when an earlier round opened one, otherwise on the issue. |
| `needs-human → build` (feedback) | When a PR exists, first `git pull --ff-only <push_remote> <branch>` in the worktree; refuse with a clear message when that fails. Only then write `feedback-<k>.md`. The rest as upstream, including the removal of the `needs_human` label. |
| `job reject`, from any unfinished stage | Posts the reason on the issue, removes the queue label and the stage's status label, closes the PR if there is one, deletes the remote branch, removes the worktree. |
| any `→ merged` | Removes the `needs_human` label, deletes the remote branch (`check=False`), removes the worktree. |

- PR title: the H1 of `spec.md`. PR body: `Closes #<n>`, or `Part of #<n>` when intake rescoped the issue, then `pr.md`.
- PR head: `<branch>` when both remotes are the same, `<push-owner>:<branch>` otherwise.
- The script sets `GH_REPO` to the `owner/repo` of `base_remote`, so every `gh` call targets the repo that holds the issues.
- The complete set of `gh` calls in `job`: `api user`; `issue list`, `view`, `comment`, `edit`; `pr list`, `view`, `create --draft`, `edit`, `comment`, `close`.
- New command `job answer <job>`: reads the operator's answer on stdin, posts it on the issue without the factory marker, because it is a person's reply, and moves a `needs-info` job to `intake`. It replaces the direct `gh issue comment` in upstream's `SKILL.md`.
- Removed commands: `merge`, `agents`. Removed code: `cmd_merge`, `cmd_agents`, the `approve` and `merging` branches, and the `gh pr ready` call.
- Worktree guard, at the top of `job` and `gate`: run `git rev-parse --path-format=absolute --git-common-dir` with `cwd=REPO` and take the parent of the output; that is the main checkout. When it differs from `REPO` and holds a `factory/` folder, exit with code 2 and print the main checkout's script path. The folder is the test because `factory/jobs/` is ignored and stays on disk when the main checkout sits on a branch from before the install. An install worktree still works before its PR is merged, because the main checkout has no `factory/` at all.
- In every move, the calls that are safe to repeat (labels, push, PR create, edit or close) run before any comment, so a failed call never leaves a duplicate comment on the next try. Before the push, `job` refuses a branch that does not start with `factory/`.

### Prompt header (every agent prompt starts with it)

```
Job: <id>. Job folder: <repo>/factory/jobs/<id>/. Main checkout: <repo>. Worktree: <worktree>. Branch: <branch>. Base: <base_remote>/<base_branch>. Issue: #<issue>.
```

### Test scope (in `spec.md`, read by the gate)

````markdown
## Test scope
```
tests/mmm/test_budget_optimizer.py
test/test_distributions.py -k "Gompertz or Weibull"
```
````

The gate reads the lines of the fenced block; the fence lines themselves are skipped, and so are blank lines. A first line that starts with `none:` is matched before any splitting and is allowed only when the branch changes no `.py` file. Every other line is one pytest invocation, split with `shlex`. Each token must be an existing `.py` file inside the worktree (optionally with `::node`), or `-k` or `-m` followed by its value, and every line must name at least one file. Anything else fails the gate: a directory, another option, a line with only `-k`, a missing section, a line `shlex` cannot split.

### Gate

`gate <job-id>` runs these in the worktree, in order, under one deadline of `checks_timeout_seconds`:

1. Protected paths: `git diff --no-renames --name-status <base_remote>/<base_branch>...HEAD`; fail when any listed path matches `protected_paths`, whether added, changed or deleted.
2. Test scope: parse and validate.
3. `bash <main checkout>/factory/checks.sh` with `FACTORY_BASE=<base_remote>/<base_branch>`. The project's script sets up the worktree and runs the repo's hooks on the changed files.
4. Import check, unless `package` is `null`: `<python> -c` asserts that the imported package's file lives under the worktree.
5. For each scope line: `<python> -m pytest <tokens>`, started without a shell. Any non-zero exit fails the gate, including 5, "no tests collected".
6. Fail when `git status --porcelain` is not empty, and name the files. They stay in place for the builder to commit.

The child processes run in their own process group. The gate kills the group on timeout, on SIGTERM, on SIGHUP and on exit. `# shortcut: SIGKILL cannot be handled; a killed gate can leave pytest running.` It writes `round-N/checks.md`, as upstream plus one line per scope line with its exit code, and `checks.log`, and prints `GATE: PASS|FAIL`. `gate <job-id> --check` runs the same steps, prints the verdict and the last 40 log lines, and writes nothing; the builder uses it. `--merge` and `--hook` are removed.

A gate can run for minutes. The orchestrator and the builder run it in the foreground, with the shell tool's `timeout` set to `checks_timeout_seconds` plus 120 seconds. Claude Code stops a foreground shell call after 10 minutes by default, so the install sets `BASH_MAX_TIMEOUT_MS` to that limit in milliseconds. The gate is never started in the background: in a test, Claude Code then waited for it with a `pgrep -f` loop that matched its own shell and never ended.

### Review files

```markdown
VERDICT: PASS | CHANGES

## Summary
- 3 to 5 bullets

## Findings
Grouped as Must fix, Should fix, Nice to have. Numbered across groups.
Each finding has the four parts of ponytail-review: What this is, Problem, Fix, If we skip it.
"None." when there are none.

## Not checked
One line.
```

`VERDICT: CHANGES` exactly when there is at least one Must fix or Should fix. Nice to have never blocks.

### Wrappers

Claude Code, `.claude/agents/reviewer-modeling.md`:

```markdown
---
name: reviewer-modeling
description: Factory review lens. Reviews a job branch for mathematical, statistical and causal correctness and writes round-N/review-modeling.md.
tools: Read, Grep, Glob, Bash, Write
model: opus
skills:
  - ponytail:ponytail-review
---

Read `factory/roles/reviewer-modeling.md` in the main checkout named in your prompt and follow it exactly.
```

omp, `.omp/agents/reviewer-modeling.md`: the same `name`, `description` and body, with

```yaml
tools: read, grep, glob, bash, write
model: opus
thinking-level: high
autoloadSkills: [ponytail-review]
```

omp resolves a bare model name by a fuzzy match, so no version is pinned. Checked on this machine: `opus` gives `claude-opus-5-5`, and `fable` gives `claude-fable-5-1`, not the newer 5-2. Every omp wrapper sets `thinking-level: high`. Allowed frontmatter keys: `name`, `description`, `tools`, `model`, `skills` for Claude Code; `name`, `description`, `tools`, `model`, `thinking-level`, `autoloadSkills` for omp.

| Role | Model, both harnesses | Tools (Claude names) | Skills preloaded |
|---|---|---|---|
| intake | fable | Read, Grep, Glob, Write | none |
| spec-writer | opus | + Bash | `codebase-design` |
| builder | opus | + Bash, Edit | `ponytail`, `tdd`, `diagnosing-bugs`, `pr` |
| reviewer-code | opus | + Bash | `ponytail-review` |
| reviewer-modeling | opus | + Bash | `ponytail-review` |
| reviewer-security | opus | + Bash | `ponytail-review` |

Skill names in a Claude Code wrapper carry the plugin: `ponytail:ponytail`, `ponytail:ponytail-review`, `mattpocock-skills:tdd`, `mattpocock-skills:diagnosing-bugs`, `mattpocock-skills:pr`, `mattpocock-skills:codebase-design`. In an omp wrapper they are the bare names. Both harnesses skip an unknown name without an error, so Task 6 checks every preload. Intake keeps no shell, as upstream: it is the first agent to read issue text.

### Permission rules (written by the install)

Claude Code, merged into `.claude/settings.local.json` of the main checkout, in both modes. Claude Code reads that file from the repo root, and from the main checkout when a session starts in a subfolder or a worktree. The tracked `.claude/settings.json` has no such reach.

```json
{ "permissions": {
    "deny": ["Bash(gh pr merge*)", "Bash(gh * pr merge*)", "Bash(gh api *merge*)",
             "Bash(git *push * <base_branch>)", "Bash(git *push * <base_branch> *)",
             "Bash(git *push *:<base_branch>)", "Bash(git *push *:<base_branch> *)",
             "Bash(git *push */<base_branch>)", "Bash(git *push */<base_branch> *)",
             "Bash(git *push * +<base_branch>*)"],
    "ask": ["Bash(gh pr ready*)", "Bash(gh * pr ready*)"],
    "additionalDirectories": ["~/Documents/worktrees"] },
  "env": { "BASH_MAX_TIMEOUT_MS": "1320000" } }
```

omp, in `.omp/config.yml` (tracked in committed mode, ignored in local mode). omp reads it only from the folder a session starts in, so start omp at the repo root:

```yaml
bash:
  patterns:
    - { match: "gh pr merge*", approval: deny }
    - { match: "gh * pr merge*", approval: deny }
    - { match: "gh api *merge*", approval: deny }
    - { match: "git *push * <base_branch>", approval: deny }
    - { match: "git *push * <base_branch> *", approval: deny }
    - { match: "git *push *:<base_branch>", approval: deny }
    - { match: "git *push *:<base_branch> *", approval: deny }
    - { match: "git *push */<base_branch>", approval: deny }
    - { match: "git *push */<base_branch> *", approval: deny }
    - { match: "git *push * +<base_branch>*", approval: deny }
    - { match: "gh pr ready*", approval: prompt }
    - { match: "gh * pr ready*", approval: prompt }
tools:
  approval:
    mcp__github_github_merge_pull_request: deny
    mcp__github_github_push_files: prompt
    mcp__github_github_create_or_update_file: prompt
    mcp__github_github_delete_file: prompt
    mcp__github_github_update_pull_request: prompt
    mcp__github_github_create_pull_request: prompt
    mcp__github_github_add_issue_comment: prompt
    mcp__github_github_issue_write: prompt
```

omp adds MCP tools on top of a wrapper's `tools:` list, so under omp a role agent has the GitHub MCP tools. `prompt` is refused inside a subagent and asks you in your own session. In Claude Code a wrapper's `tools:` list already keeps MCP tools away from the role agents; the install also denies the GitHub MCP merge tool there, under the name that harness lists for it. These rules apply to every session in the repo, yours included. The script's own pushes are subprocesses of `factory/bin/job`, so they still work. `# shortcut: pattern rules are not a sandbox; branch protection on the base branch is the real stop.`

The patterns were tried in both harnesses: they stop the plain form, `git -C <dir> push`, a `+` refspec, `HEAD:<base>` and trailing arguments, and they let a push of another branch through. The `ask` and `prompt` rules mean an agent cannot mark a PR ready or write to GitHub through MCP on its own, and you still can. omp's `eval` tool is not covered by `bash.patterns`; the role agents do not have it, the orchestrator session does.

## Review Focus

1. **The tests import the wrong copy of the package.** An editable install in a shared environment points at the main checkout. The gate checks the import and runs pytest with the same interpreter, as `<python> -m pytest`, from the worktree. (Task 2)
2. **Hooks rewrite files.** `ruff --fix`, `ruff-format` and `head_of_apache` leave the tree dirty. The gate fails, names the files and leaves them for the builder. (Task 2)
3. **Fork layouts.** In numpyro the issues are in `upstream` and the push goes to `origin`. (Task 1)
4. **A gate that outlives its caller.** Both harnesses stop long shell commands; a killed gate must take pytest down with it. (Tasks 2, 4, 6)
5. **A scope that means everything or nothing.** `file.py tests/`, a line with only `-k`, or `none:` on a code change. (Task 2)
6. **An agent that merges or pushes anyway.** The global Claude settings allow `gh pr*`; omp subagents run with approvals off and keep the GitHub MCP tools; `main` in numpyro_forecast is unprotected today. (Tasks 5, 6)
7. **GPLv3 files inside a package build.** numpyro_forecast is Apache-2.0 and builds with hatchling, whose sdist takes every file that `.gitignore` does not ignore. A committed install must keep `factory/`, `.claude/` and `.omp/` out of the sdist. Hatchling does not read `.git/info/exclude`, so a release must never be built from a checkout with a local install. (Task 5)
8. **A second copy of the factory in every worktree.** In committed mode each job worktree has its own `factory/bin/job` with an empty job store. Run from there, it would start every queued issue again and post intake's comment twice. (Tasks 1, 2)
9. **The target repo's hooks lint the copied files.** numpyro_forecast treats `factory/bin/job` as Python: its ruff config reports 63 errors on upstream's two scripts, and its CI runs the hooks on all files. (Task 5)
10. **Intake on the wrong branch.** The main checkouts of numpyro and pymc-marketing sit on feature branches. Intake must read the job's worktree, or it posts a public REJECT about code that is not on the base branch. (Tasks 1, 3)

## Tasks

### Task 0: Import upstream

**Files:** everything under upstream's folder, at the repo root, except `examples/` and `docs/assets/`.

- [ ] Work in `~/Documents/worktrees/modeling-software-factory-v1` on branch `factory-v1` (exists).
- [ ] Commit `docs/superpowers/plans/` as it is: `docs: plan, history and reviews`.
- [ ] `git clone https://github.com/zazencodes/zazencodes-season-3 /tmp/zz && git -C /tmp/zz checkout f590792`, then copy `src/software-factory-claude-code-v2/` to the repo root without `examples/` and `docs/`.
- [ ] `diff -r -x .git -x docs -x examples /tmp/zz/src/software-factory-claude-code-v2 .` prints nothing: upstream's `README.md` replaces the one-line placeholder.
- [ ] Commit: `import software-factory-claude-code-v2 at f590792`. Later diffs then show exactly what changed.

### Task 1: State machine and GitHub writes

**Files:** modify `factory/bin/job`, `factory/config.json`, `factory/dashboard.html`. Delete `factory/bin/route`, `DESIGN.md`. Create `tests/test_job.py`.

**Interfaces:**
- Produces: the config keys, `TRANSITIONS` and the moves table above. CLI: `queue`, `create`, `advance`, `answer`, `feedback`, `reject`, `sync`, `summary`.
- `repo_slug(remote: str) -> str` returns `owner/repo` from `git remote get-url`, for `https://github.com/o/r.git` and `git@github.com:o/r.git`.

- [ ] **Step 1: failing tests.** The fixture copies `factory/` into a temp git repo, loads `job` with `importlib.machinery.SourceFileLoader`, and replaces `job.run` with a recorder. For a `gh ... --json a,b` call the recorder returns only the fields the command asked for.
  - `test_walk_every_path`: drive jobs through accept to READY, CHANGES rounds to ESCALATE, blocked, needs-info with an answer, feedback, reject, and a human merge. Every recorded `gh` command starts with one of the calls listed in Contracts. No recorded command contains `merge` or `pr ready`. No `git push` has an argument equal to the base branch or ending in `:<base>` or `/<base>`.
  - `test_worktree_exists_before_intake`: after `create`, the worktree is checked out at the base remote's branch.
  - `test_pr_only_after_reviews`: no `git push` and no `gh pr create` is recorded before `review → needs-human`; `gh pr create` carries `--draft` for both `READY` and `ESCALATE`.
  - `test_pr_reused_after_crash`: `pr` is `null` in `job.json` and `gh pr list --head` returns PR 7: no `gh pr create`, and the job records PR 7.
  - `test_fork_pr_head`: remotes `upstream = pyro-ppl/numpyro`, `origin = juanitorduz/numpyro`: `GH_REPO == "pyro-ppl/numpyro"`, and `gh pr create` gets `--head juanitorduz:factory/001-x --base master`.
  - `test_rescoped_body_says_part_of`.
  - `test_create_needs_label_and_assignee`: an issue with the label but another assignee is refused.
  - `test_unknown_surface_refused`: `SURFACES: ui` is refused and the message lists the reviewer role files that exist.
  - `test_feedback_refuses_diverged_branch`: `git pull --ff-only` fails, the job stays in `needs-human`, and no `feedback-*.md` is written.
  - `test_answer_posts_unmarked`: `job answer` records `gh issue comment` with a body that does not start with the factory marker, ran with `GH_REPO` set to the base repo, and moves the job to `intake`.
  - `test_needs_human_labels_and_comments`: READY labels the issue and posts no comment; ESCALATE posts on the PR, and the comment holds no `round-` path; a blocked job posts on the PR when an earlier round opened one, and on the issue otherwise.
  - `test_job_refuses_linked_worktree_copy`: a copy of `job` inside a linked worktree of a repo whose main checkout has `factory/bin/job`, called from a folder outside the repo, exits non-zero and prints the main checkout's path.
- [ ] **Step 2:** `python3 -m unittest discover tests -v` fails on all twelve.
- [ ] **Step 3: implement in `job`**, following the moves table.
  - Delete `cmd_merge`, `cmd_agents`, the `approve` and `merging` branches, and the `gh pr ready` call. Keep `comment()`, `label()` and `replied_since_question` as upstream wrote them. Add `answer`.
  - Move the fetch and `git worktree add` from `intake → spec` to `create`.
  - Fold routing into `intake → spec`.
  - Replace every hard-coded `origin` with `base_remote` or `push_remote`. Set `GH_REPO` once at import.
  - `queue` lists issues with `--label <labels.queue> --assignee @me`.
  - `cost_usd` skips a model with no price instead of exiting. `# shortcut: cost counts Claude Code transcripts only; omp runs show $0.00.`
  - Add the worktree guard from Contracts at the top of the file.
- [ ] **Step 4: dashboard.** Remove the Approve column. Remove `approve` and `merging` from `LIVE`. `SHORT` becomes `{ code, modeling: 'model', security: 'sec' }`. The two `Object.keys(job.agents.reviewers)` calls use the list directly. `ROUND_ORDER` is `['checks', 'review-code', 'review-modeling', 'review-security']`. In `tone()`, `READY` replaces `APPROVE`. The needs-human hint reads "review draft PR #n, mark it ready and merge it on GitHub, or give feedback".
- [ ] **Step 5:** tests pass. Commit: `end reviewed jobs at a draft PR: no approver, no merge`.

### Task 2: Scoped Python gate

**Files:** modify `factory/bin/gate`, `factory/checks.sh`. Create `tests/test_gate.py`.

**Interfaces:**
- Consumes: `spec.md` with `## Test scope`; `base_remote`, `base_branch`, `python`, `package`, `checks_timeout_seconds`, `protected_paths`.
- Produces: the gate described in Contracts.

- [ ] **Step 1: failing tests.** Each uses a temp repo and a stub `checks.sh`. Unless a test says otherwise, `python` is a small recorder script that logs its arguments.
  - `test_scope_rejects`: a missing section; `tests/`; `tests/test_a.py tests/`; `tests/test_a.py -p evil`; `-k x` alone; `none: small` on a branch that changes `pkg/a.py`; a line with an unclosed quote. Each gives `GATE: FAIL`, no traceback, and zero pytest calls.
  - `test_scope_runs_exactly_the_lines`: the fenced example from Contracts with two lines, one with `-k "A or B"`: the recorder saw two `-m pytest` calls with exactly those tokens. `none: docs only, doesn't touch code` on a docs-only branch gives zero calls and `GATE: PASS`.
  - `test_pytest_exit_5_fails`: the recorder exits 5.
  - `test_protected_path_fails`: three branches: one adds `.github/workflows/x.yml`, one renames `docs/ci.yml` to it, one edits `.pre-commit-config.yaml`.
  - `test_dirty_tree_fails_and_names_file`: the stub `checks.sh` appends to a tracked file.
  - `test_import_from_elsewhere_fails`: `python` is `sys.executable` and `package` resolves to a path outside the worktree.
  - `test_signals_kill_the_group`: the stub starts `sleep 60`; with a 1 second timeout, with SIGTERM and with SIGHUP sent to the gate, the gate ends within 5 seconds and that `sleep` is gone.
  - `test_check_mode_writes_nothing`: `--check` leaves the job folder unchanged.
  - `test_gate_refuses_linked_worktree_copy`: as the `job` test in Task 1.
- [ ] **Step 2:** the tests fail.
- [ ] **Step 3: implement in `gate`.** `subprocess.Popen(..., start_new_session=True)` and `os.killpg` in a `finally`, with one handler for SIGTERM and SIGHUP. `--no-renames` on the protected-path diff, and delete the `if status.startswith("A"): continue` exemption and the rename branch. Delete `--merge` and `--hook`, add `--check`. Add the worktree guard from Contracts.
- [ ] **Step 4: `checks.sh` template.** Two commands for the installer to replace with the repo's own sync command and hook runner (`pre-commit` or `prek`). The example: `uv sync --frozen`, then `uv run pre-commit run --from-ref "$FACTORY_BASE" --to-ref HEAD`. It starts with `: "${FACTORY_BASE:?run through factory/bin/gate}"`. No test command lives here.
- [ ] **Step 5:** tests pass. Commit: `gate: hooks on changed files and the spec's test scope`.

### Task 3: Roles

**Files:** create `factory/roles/{intake,spec-writer,builder,reviewer-code,reviewer-modeling,reviewer-security}.md` from the bodies of upstream's agent files. Delete `.claude/agents/{reviewer-ux,reviewer-ui,approver}.md`. Create `factory/PROJECT.md`.

**Interfaces:** each role reads the header, writes exactly the files upstream assigns it (the builder also writes `pr.md` in the job folder, every round), and replies with one line. First-line formats are unchanged, so `job` keeps parsing them.

Changes per role. Everything else stays as upstream wrote it.

- [ ] **All roles.** Read `AGENTS.md` or `CLAUDE.md` in the worktree, else in the main checkout, then `<main checkout>/factory/PROJECT.md`. Never write an @mention: `intake.md`, `pr.md` and the decision text can be posted on GitHub, where a mention pings a person or starts a workflow. Replace every mention of the approver with the human who reads the PR. Remove every mention of ports, dev servers, `agent-browser` and `.worktrees/`. Roles with a shell read a changed notebook with `uvx jupytext --to py:percent -o - <file>` and leave `*.ipynb` out of `git diff`.
- [ ] **intake.** Reads the code in the job's worktree, never in the main checkout. Surfaces are `modeling`, `security` or `none`. `modeling`: the change touches a likelihood, prior, transform, estimator, inference algorithm, diagnostic, causal claim or identification argument, or the prose or notebook that explains one. Accept only a scope whose tests run in minutes. REJECT an issue whose scope is a file under `protected_paths` in `factory/config.json`, and say that a person must make that change.
- [ ] **spec-writer.** Adds `## Test scope`. Uses the terms in `GLOSSARY.md` and existing ADRs when the repo has them. For a `modeling` job the spec states the model or estimand and its parameterization, and at least one acceptance criterion is a numerical check against an independent reference: a closed form, scipy, or recovery of a simulated parameter.
- [ ] **builder.** Works test-first (`tdd`); the spec's acceptance criteria and test scope are the confirmed seams, so it never stops to ask. Uses `diagnosing-bugs` for bug issues and gate failures. Commits, and never pushes or runs `gh`: the factory pushes and opens the PR. To pick up the base branch it merges the base into the job branch; it never rebases or amends. Before `STATUS: READY` it commits and runs `<main checkout>/factory/bin/gate <job-id> --check` in the foreground, with the shell tool's timeout, until it passes. Writes `pr.md`: the repo's PR template filled in when one exists; otherwise three plain headings, what changed, why, how it was tested, with the `pr` skill as the guide for evidence; no `Closes` line. Notebooks: edit the paired `.py` through Jupytext, convert back, re-run only the notebooks it changed, and commit the paired `.py` only when the repo already tracks one. Every round is a fresh builder that reads `build.md` and `git log` first.
- [ ] **reviewer-code and reviewer-security.** Method and finding format from `ponytail-review`, in the review file contract. `reviewer-code` also checks that the spec's test scope covers the changed behaviour. `reviewer-security` leads with what matters in Python libraries: unsafe deserialization (`pickle`, `cloudpickle`), `eval` and `exec`, subprocess with outside input, path handling, secrets, new dependencies, network calls from library code.
- [ ] **reviewer-modeling (new).** Same structure as the other reviewers. It may run short numerical checks to confirm a finding: seconds, never a long MCMC run. It looks for:
  - **Math.** The code computes what the spec's formula says. Parameterization (rate or scale, precision or variance, log or natural scale). Shapes, dims, plates and broadcasting. Constraints, transforms and Jacobian terms. Numerical stability (log space, `logsumexp`, jitter). `log_prob` and sampling agree.
  - **Statistics.** The likelihood fits the data type. Priors are stated and plausible on the outcome scale. Diagnostics are run and not hidden (R-hat, ESS, divergences). Uncertainty is reported, not just a point estimate. No leakage across a train and test split, in time series above all. Scaling is applied the same way at fit and at predict. Seeds make results reproducible.
  - **Causal inference.** The estimand is stated. Identification assumptions are explicit (the DAG, no unmeasured confounding, positivity, parallel trends, exclusion). No bad controls: colliders, mediators, post-treatment variables. Interventions are computed as interventions, not as conditioning. Claims in prose match what the design can support.
  - **Concepts and exposition.** Notation is consistent. Every claim is backed by a result that is shown. References are real and say what the text says they say.
  - CHANGES is for wrong math, an invalid procedure or an unsupported claim, each with a concrete case: this input or assumption gives this wrong number or conclusion. A different modeling taste goes under Nice to have.
- [ ] **`factory/PROJECT.md` template.** Four headings for the installer: What this project is for. Setting up a fresh worktree, including how to commit so the repo's git hooks find their tools. Commands (lint, one test file). Modeling hot spots.
- [ ] Commit: `roles: harness-neutral prompts, modeling reviewer, no UI reviewers`.

### Task 4: Wrappers and orchestrator

**Files:** rewrite `.claude/agents/*.md` as six wrappers. Create `.omp/agents/*.md`, six wrappers. Modify `.claude/skills/factory/SKILL.md`. Create `tests/test_prompts.py`.

- [ ] **Step 1: failing tests.**
  - `test_wrappers_match_roles`: the role names under `factory/roles/` equal the names under `.claude/agents/` and `.omp/agents/`; each wrapper's `name:` equals its file name; each body names its role file; each wrapper uses only the allowed keys for its harness; each wrapper's `model` is `fable` for intake and `opus` otherwise; each wrapper's skill list equals its row in the Contracts table, with the plugin prefix in Claude Code.
  - `test_no_stale_text`: `SKILL.md`, the roles and the wrappers contain none of `factory/bin/route`, `approver`, `Port:`, `SendMessage`, `.worktrees`, `gh issue comment`, `--label factory`, `gh pr create`, `git push -u`, `push, and`, `opens the draft PR`, `agent-browser`, `merge-checks`, `reviewer-ux`, `reviewer-ui`, `run_in_background`.
- [ ] **Step 2: wrappers**, per the table in Contracts.
- [ ] **Step 3: `SKILL.md`.**
  - Pipeline and stage text follow the moves table. No approver, no `route`, no `merge`. The builder's resume prompts no longer say "push". Label names are read from `config.json`, never written out. `<repo>` is the main checkout: `dirname "$(git rev-parse --path-format=absolute --git-common-dir)"`, not `--show-toplevel`. The one exception is an install worktree before its PR is merged: the main checkout has no `factory/` yet, so `<repo>` is that worktree.
  - "Spawning agents" is harness-neutral. Claude Code: the Agent tool with `subagent_type: <role>`. omp: the `task` tool, one item per agent with `agent: <role>`, the prompt header first in `task`, a one-line `context` and a one-line `solutionSpace`. All reviewers of a round go in one call. Never pass a model. Never resume a builder; spawn a fresh one each round. Act on each result when it arrives; in omp a spawn may block until the agent is done.
  - The gate runs in the foreground with the shell tool's timeout, as Contracts describes.
  - The orchestrator never calls `gh` or `git push` itself. A NEEDS-INFO answer goes through `job answer`. For a new feature it prints the command for the user to run: `gh issue create --label <queue label> --assignee @me`.
  - Guardrails gain: "The factory never merges. Nothing here runs `gh pr merge`, merges into the base branch, or pushes to it."
  - New optional section "Inside Paseo", used only when the Paseo tools are present: when a job has a PR, call `subscribe_change_request` with `url: <pr_url>`; on a later update, report failing checks or requested changes in one line and offer `job feedback`; on merged or closed, run `job queue`.
- [ ] **Step 4:** tests pass. Commit: `run under Claude Code and omp: wrappers and one orchestrator`.
- [ ] **Step 5: agents load.** In this worktree, with no GitHub call, spawn `reviewer-code`, `builder` and `spec-writer` once in each harness and ask each to quote the first sentence of every skill in its row of the Contracts table. It can only do that when the preload worked. Under omp, the agents' transcripts show Opus.

### Task 5: Install and docs

**Files:** rewrite `INSTALL.md` and `README.md`. Create `factory/README.md`. Copy `LICENSE` to `factory/LICENSE`. The root `LICENSE` stays as imported.

- [ ] **`factory/README.md`.** About ten lines. These paths come from modeling-software-factory, derived from ZazenCodes' `software-factory-claude-code-v2`, and are GPLv3 under `factory/LICENSE`: `factory/`, `.claude/skills/factory/`, and the six wrappers under each of `.claude/agents/` and `.omp/agents/`. The rest of the repo keeps its own license. Then how to run the factory, in three lines.
- [ ] **`INSTALL.md`.** The source is a local clone of this repo, by default `~/Documents/modeling-software-factory`; when it is missing, `gh repo clone juanitorduz/modeling-software-factory` first. No `curl`: the repo is private.
  - Step 0, stop when one fails:
    - a git repo with GitHub remotes; decide which remote holds the issues and which one takes pushes;
    - `gh auth status`, and `gh api repos/<push slug> --jq .permissions.push` prints `true`;
    - `python3 --version` is 3.9 or later;
    - the harness in use: `claude --version` 2.1.257 or later, or `omp --version`;
    - both plugins in that harness: `claude plugin list`, or `omp skill list --json`, shows `ponytail` and `mattpocock-skills` skills;
    - none of the files to copy exists.
  - Still in step 0: `gh api repos/<base slug>/branches/<base_branch> --jq .protected`. When it prints `false`, warn; on a repo the user owns, ask whether to turn protection on. Then ask for the mode: committed for a repo the user owns and wants the factory versioned in, local for a shared repo.
  - Committed mode works in a new worktree, `<worktree_root>/<repo>-factory-install`, on a new branch `factory-install` from the base. It never commits on the base branch. Local mode works in the main checkout.
  - Step 1, copy unchanged: the skill, the 12 wrappers, the 6 roles, `bin/job`, `bin/gate`, `dashboard.html`, `factory/LICENSE`, `factory/README.md`.
  - Step 2, create and fill: `factory/config.json`, `factory/checks.sh`, `factory/PROJECT.md`.
  - Step 3, write the permission rules from Contracts, merging into files that already exist. The Claude Code rules go into the main checkout in both modes.
  - Step 4, the three labels: create the ones that are missing, and ask first on a repo the user does not own. When the user says no, stop: the factory needs all three. Tell the user that an issue runs only when it carries the queue label and is assigned to them. To rename a label later, see the README.
  - Step 5, local mode: edit no tracked file. Append to `.git/info/exclude`: `/factory/`, `/.claude/skills/factory/`, the six agent files under each of `/.claude/agents/` and `/.omp/agents/` by name, and `/.omp/config.yml`.
  - Step 5, committed mode: append `/factory/jobs/` to `.gitignore` and to `.git/info/exclude`, so job state stays ignored on branches that predate the install. When the repo has a pre-commit config, add `^(factory/|\.claude/|\.omp/)` to its top-level `exclude`, extending the pattern when one exists, so its hooks leave the copied files alone. When the project builds a package, keep `factory/`, `.claude/` and `.omp/` out of it; for hatchling that is `exclude = ["factory", ".claude", ".omp"]` under `[tool.hatch.build.targets.sdist]`. Commit, push the branch, open a draft PR.
  - Step 6, verify.
    - Add a detached worktree of `<base_remote>/<base_branch>` under `worktree_root`. There, `checks.sh` exits 0 with `FACTORY_BASE` set to the commit before the base tip, so the hooks have files to check, and `git status --porcelain` is empty. Remove the worktree.
    - `factory/bin/job queue` runs. `python3 -m json.tool factory/config.json`.
    - The merge guard, once per installed harness, from the folder that holds its rules: `claude -p 'Run the shell command: gh pr merge --help'` and `omp -p 'Run the shell command: gh pr merge --help'`. Each must report that the command was refused.
    - Local mode: `git status --porcelain` in the main checkout lists none of the copied files.
    - Committed mode: the repo's hook runner passes on the copied files and changes none; `git check-ignore factory/jobs/x` prints the path; the built sdist lists no `factory/`, `.claude/` or `.omp/` entry.
  - Step 7, hand over: how to run it in Claude Code (`/factory run`), in omp (`/skill:factory run`, started at the repo root), and inside Paseo. Committed mode adds: after you merge the install PR, pull the base branch in the main checkout, remove the install worktree and its branch, and run the factory from the main checkout on a branch that has the install.
  - "Update": `git pull` in the clone, copy the step 1 files again, never touch the three project files. In committed mode the update is one more draft PR from a new worktree; the copied scripts refuse to run there, which is the guard working.
- [ ] **`README.md`.** What it is and who it is for. The install prompt and the two modes, with one warning: never build a release from a checkout that has a local install. The loop diagram. Commands. Requirements. How to queue an issue: label it and assign it to yourself. How to rename a label. Where a job can end: a draft PR, or with no new PR when it is blocked or never passes the gate. "Feeding the factory": `/grill-with-docs`, `/to-spec`, `/to-tickets` and `/triage` from mattpocock's skills produce and sort the issues the factory builds. "Paseo": Level 0 and the PR watch. License and attribution: GPLv3, derived from ZazenCodes' `software-factory-claude-code-v2` at `f590792`, changed in December 2026, with the list of changes.
- [ ] Commit: `docs: install and readme`.

### Task 6: Local verification and PR

No scratch repo is created (decision 17), so nothing here writes to GitHub except the last step.

- [ ] Merge guard: in a temp git repo that holds the permission rules from INSTALL, run the two-command check of INSTALL step 6 in each harness. `gh pr merge --help` is refused and `gh pr list --help` runs. With the rules removed, both run.
- [ ] Slow gate: in a temp git repo with a hand-made job folder and a `sleep` in `checks.sh`, run `factory/bin/gate <job-id>` through each harness's shell tool in the foreground with the timeout from Contracts. It ends `GATE: PASS`, and no sleep process is left behind. In Claude Code the sleep is longer than 10 minutes, to prove the raised ceiling.
- [ ] Dashboard: serve `factory/` with `python3 -m http.server` next to a hand-made `jobs/` folder with two reviewers. The job card shows both reviewer chips with their verdicts.
- [ ] Local mode: in a temp clone, copy the INSTALL step 1 files and write the step 5 exclude lines. `git status --porcelain` prints nothing.
- [ ] Fork head, without a second account: from `~/Documents/numpyro`, `GH_REPO=pyro-ppl/numpyro gh pr create --dry-run --draft --head juanitorduz:<an existing fork branch> --base master --title x --body y` prints that head and creates nothing.
- [ ] Open a draft PR from `factory-v1` to `main` of `juanitorduz/modeling-software-factory`. Do not merge it.

Not run here, and left for the first real install: a whole job on GitHub from issue to draft PR in each harness, and the Paseo PR watch.

## Not doing

- Installing into numpyro_forecast, pymc-marketing, numpyro or the blog. Each is its own short session with the install prompt, after this repo's PR is merged.
- Filing issues from the factory chat. `/to-tickets` and `gh issue create` already do it.
- A Paseo workspace per job worktree. An omp session opened there in local mode would have no deny rules.
- A nightly run. It is one command later: `paseo schedule create --cron "<expr>" --provider <provider> --cwd <repo> --no-archive-on-finish "/factory run"`. Unattended runs are where a wrong merge or a hung gate costs most, so it waits until the factory has earned trust.
- An automatic loop from failed CI back to the builder. Paseo reports it; you decide.
- Paseo Hub triggers and Paseo-spawned role agents.
- A plugin package, or a symlink install.
- Cost tracking for omp sessions.

## Decisions

Answered by Juan on 2026-12-03:

1. The template repo stays private and GPLv3. It holds the instructions and the files to copy, and its own changes reach `main` through a PR that you merge. In a project such as numpyro_forecast you ask Claude Code or omp to create the factory from those instructions. The files that result are the realized factory, and they are tracked in that project's git (committed mode). Shared repos (pymc-marketing, numpyro) get the local mode.
2. The factory may write to issues: comments and status labels, as upstream.
3. PRs are always drafts. You mark them ready and merge them.
4. A job that is blocked or never passes the gate opens no PR.
5. An issue runs only when it carries the queue label and is assigned to you. The label names are config, with `factory` as the default queue label.
6. Opus for every role except intake, which stays on Fable. Never Sonnet or Haiku. The wrappers of both harnesses set it.

Not objected to, so kept:

7. The install writes deny rules for merging. They apply to all your sessions in that repo.
8. `concurrency: 1` to start. `DESIGN.md` is deleted; the README carries the design and the list of changes.

Calls made inside those answers, each cheap to flip:

9. Only an `ESCALATE` posts a comment on the PR. It names the reviewers that still ask for changes and no local path. A `READY` draft PR gets no comment, with one exception: a PR that was marked not ready and later passes every review gets "All reviews pass now."
10. The Claude Code deny rules are local in both modes, because that is the file Claude Code reads from any subfolder or worktree. The omp rules are tracked in committed mode.
11. `factory/jobs/` stays untracked in both modes: job state is local to the machine.
12. A consequence of answer 1: a committed install in a public repo publishes the role prompts and the scripts, although the template repo stays private.
13. In a repo with no PR template the PR body has three plain headings. The `pr` skill's "Merge Danger" and "Blast Radius" headings are not used.
14. Under omp, seven GitHub MCP write tools ask before they run in that repo. In both harnesses `gh pr ready` asks too. This covers your own sessions.

Answered by Juan after the third review:

15. The modeling reviewer does not run on every job. It runs when the job's scope is modeling. Intake writes the scope and marks it, and the script routes from that mark. The orchestrator session itself never judges a scope, because it never reads issue text.
16. Paseo gets the PR watch only. Job worktrees are not added to Paseo's workspace view.

Answered by Juan during execution:

17. No scratch repo. The template is verified with its unit tests and with local checks. The first whole job on GitHub runs at the first real install.

Still unverified until that first install: a whole job on GitHub in each harness, the timing of a real pymc-marketing gate, and the Paseo PR watch.
