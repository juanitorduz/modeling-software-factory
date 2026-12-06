# Install the modeling software factory

You are a coding agent installing this factory into the user's project. Copy
what is generic, fill in what is specific to the repo, verify it, and report.
Start in the project's main checkout.

The source is a local clone of this repository. Ask the user for its path when
they have not given it. When they have no clone, clone it to a folder of their
choice:

```bash
git clone https://github.com/juanitorduz/modeling-software-factory.git <path>
```

Below, `$SRC` is the clone.

## 0. Check the project

Stop and tell the user when one of these fails:

- The project is a git repo with GitHub remotes. Decide which remote holds the
  issues and receives pull requests (`base_remote`) and which one takes pushes
  (`push_remote`). In a fork layout these differ, for example `upstream` and
  `origin`. Otherwise both are `origin`. Read the `owner/repo` slug of each
  from `git remote get-url <remote>`. Take the base branch from
  `gh repo view <base slug> --json defaultBranchRef`.
- `gh auth status` shows a logged-in user, and
  `gh api repos/<push slug> --jq .permissions.push` prints `true`.
- `uv --version` runs. `factory/bin/job` and `factory/bin/gate` start through
  uv, which finds or downloads Python 3.12 or later for them, so the system
  `python3` does not matter.
- The harness in use is present: `claude --version` is 2.1.257 or later, or
  `omp --version` runs. Check each harness the user wants to run the factory
  in.
- Both plugins are installed in that harness: `claude plugin list`, or
  `omp skill list --json`, shows skills from `ponytail` and from
  `mattpocock-skills`. The agents load these skills at run time. Nothing from
  them is copied.
- None of the files in step 1 or step 2 exists. When one does, show the user
  the clash and stop. When the factory is already installed, see "Update".

Then check the base branch:

```bash
gh api repos/<base slug>/branches/<base_branch> --jq .protected
```

When it prints `false`, warn the user: the rules in step 3 are pattern rules,
and branch protection is the real stop against a push to the base branch. On a
repo the user owns, ask whether to turn protection on.

Then ask the user for the mode:

- **Committed**, for a repo the user owns and wants the factory versioned in.
  The factory files are tracked and arrive through a draft pull request.
- **Local**, for a shared repo. The files are ignored through
  `.git/info/exclude` and no tracked file changes.

Where you work depends on the mode:

- Committed mode works in a new worktree on a new branch from the base. Never
  commit on the base branch.

  ```bash
  git fetch <base_remote>
  git worktree add --no-track -b factory-install \
    <worktree_root>/<repo>-factory-install <base_remote>/<base_branch>
  ```

  `<worktree_root>` is `~/worktrees` unless the user wants another
  folder. `<repo>` is the folder name of the main checkout. Steps 1, 2 and 5
  happen in that worktree.
- Local mode works in the main checkout.

## 1. Copy

Copy these files to the same paths, unchanged, and with them the tracked files
of the package `factory/factorylib/`, which holds the code behind
`factory/bin/job` and `factory/bin/gate`:

```
.claude/skills/factory/SKILL.md
.claude/agents/intake.md
.claude/agents/spec-writer.md
.claude/agents/builder.md
.claude/agents/reviewer-code.md
.claude/agents/reviewer-modeling.md
.claude/agents/reviewer-security.md
.claude/agents/groomer.md
.claude/agents/groom-reviewer.md
.claude/agents/groom-consolidator.md
.omp/agents/intake.md
.omp/agents/spec-writer.md
.omp/agents/builder.md
.omp/agents/reviewer-code.md
.omp/agents/reviewer-modeling.md
.omp/agents/reviewer-security.md
.omp/agents/groomer.md
.omp/agents/groom-reviewer.md
.omp/agents/groom-consolidator.md
factory/roles/intake.md
factory/roles/spec-writer.md
factory/roles/builder.md
factory/roles/reviewer-code.md
factory/roles/reviewer-modeling.md
factory/roles/reviewer-security.md
factory/roles/groomer.md
factory/roles/groom-reviewer.md
factory/roles/groom-consolidator.md
factory/bin/job
factory/bin/gate
factory/dashboard.html
factory/LICENSE
factory/README.md
```

```bash
SRC=<path to the clone>
for f in <the paths above> $(git -C "$SRC" ls-files factory/factorylib); do
  mkdir -p "$(dirname "$f")" && cp "$SRC/$f" "$f"
done
chmod +x factory/bin/job factory/bin/gate
```

The package's files come from `git ls-files`, so no `__pycache__` comes along.

Copy both sets of agent files even when only one harness is installed. Do not
edit any of these files. What is specific to the project goes into the three
files of step 2. Do not copy the root `README.md`, `INSTALL.md`, `LICENSE`,
`pyproject.toml`, `uv.lock`, `.python-version`, `.gitignore`,
`.pre-commit-config.yaml`, `.github/` or `tests/`. They belong to the
template, not to the user's project.

## 2. Create and fill the project files

Copy the three templates from `$SRC`, then fill each one.

```bash
cp "$SRC/factory/config.json" "$SRC/factory/checks.sh" "$SRC/factory/PROJECT.md" factory/
chmod +x factory/checks.sh
```

**`factory/config.json`.**

- `base_remote`, `base_branch`, `push_remote`: what you decided in step 0.
- `worktree_root`: `~/worktrees` unless the user chose another
  folder. Each job gets the worktree `<worktree_root>/<repo>-<job-id>`.
- `test_command`: the command that runs tests. The gate runs it once per scope
  line of the job's spec, with the line's tokens appended. The default is
  `uv run python -m pytest`. Use the command the project's own docs use to run
  tests.
- `scope_flags`: the options a scope line may use besides test files, each
  with one value. The default is `["-k", "-m"]`. An empty list means files
  only.
- `code_patterns`: fnmatch patterns for the files that count as code. A spec
  may say `none:` for its test scope only when the branch changes no file that
  matches. The default is `["*.py"]`.
- `python` and `package`: only for the import check, which is for Python
  projects. `python` is the interpreter command, for example `uv run python`.
  `package` is the import name of the project's package. The gate checks that
  this import resolves to a file inside the job's worktree. `package: null`
  skips the check. The gate refuses to run while the value is still
  `"__PACKAGE__"`.
- A project that is not Python: set `test_command` to its runner,
  `scope_flags` to that runner's filter options or `[]`, `code_patterns` to
  its source files, and `package` to `null`.
- `model_check_command` and `model_check_skip`: leave them `null` and `[]`
  unless the user wants the gate to judge the project's models. "The model
  check" below says how to set them.
- `checks_timeout_seconds`: one deadline for the whole gate. Keep it at 3400
  or less, because omp stops a shell call at 3600 seconds. The gate runs in the
  foreground of one shell call, so step 3 sets Claude Code's ceiling from this
  value. When you change one, change the other.
- `labels`: keep the defaults unless the user wants other names.
- `protected_paths`: keep the five entries. Do not add the project's tests.
  A feature can have a good reason to change an existing test, and a protected
  test blocks the job with no way through. The code reviewer catches weakened
  tests instead. Add a path only when no job should ever change it. The
  entries are fnmatch patterns, so `*` also matches `/`.
- Leave `concurrency`, `max_rounds` and `prices_usd_per_mtok` as they are
  unless the user asks.

**`factory/checks.sh`.** The template holds two example commands. Replace them
with the project's own:

1. The command that sets up a fresh worktree, for example `uv sync --frozen`.
2. The hook runner on the files the branch changed, for example
   `uv run pre-commit run --from-ref "$FACTORY_BASE" --to-ref HEAD`. Use `prek`
   when the project uses it.

Find them in `AGENTS.md`, `CLAUDE.md`, `Makefile`, `pyproject.toml`,
`.pre-commit-config.yaml` and the CI config. When the project has no hook
config, run its lint command on the files that
`git diff --name-only --diff-filter=d "$FACTORY_BASE"...HEAD` prints. Keep the
first line that requires `FACTORY_BASE`, and keep `set -euo pipefail`. The gate
runs the script with a job's worktree as the working directory. It must not
prompt, and it must exit non-zero on any failure. Put no test command here: the
gate runs `test_command` itself, on the test scope in the job's spec. Hooks that
rewrite files are fine. The gate fails when they leave the tree dirty and
names the files for the builder.

**The model check.** Optional. Ask the user whether the gate should judge the
project's models as well as its code, and for the command that does it. The
command is the project's own: the factory computes none of the checks and uses
no modeling library.

- `model_check_command`: the gate runs it in the job's worktree after the
  scoped tests. It gets two environment variables: `FACTORY_BASE`, the base
  ref, and `FACTORY_VERDICT`, a path that does not exist yet. It writes its
  verdict to that path and exits 0. A non-zero exit means it could not
  evaluate the model. Only the verdict says pass or fail.
- The verdict is JSON:

  ```json
  {"checks": [
    {"name": "fit_converged", "required": true, "status": "pass", "value": 1.01, "threshold": 1.05},
    {"name": "beats_naive", "required": true, "status": "pass", "value": 0.42, "threshold": 0.55},
    {"name": "not_worse_than_base", "required": false, "status": "fail", "value": 0.42, "threshold": 0.41}
  ]}
  ```

  `checks` holds at least one check. `name` is 1 to 64 letters, digits, `_`,
  `.` or `-`. `required` is `true` or `false`. `status` is `"pass"` or
  `"fail"`. `value` and `threshold` are optional finite numbers. The gate
  fails on a required check that failed, on a verdict that is missing or does
  not have this form, and on a non-zero exit. A failed optional check is
  reported and does not fail the gate. The gate reads nothing else from the
  verdict. It copies the checks into `checks.md`, the log and the pull
  request.
- `model_check_skip`: fnmatch patterns, for example `["docs/*", "*.md"]`. The
  gate skips the command only when every file the branch changed matches one.
  With `[]` the command runs on every job. List only files that cannot change
  a model: a pattern that is too wide lets a model change through unchecked.
- The command may write only to `$FACTORY_VERDICT`, to a temporary folder and
  to paths git ignores. Any other file leaves the tree dirty and fails the job.
- Time: the check shares `checks_timeout_seconds` with the hooks and the
  tests, and it runs at least twice per round, once when the builder runs the
  gate and once when the factory does. A check that cannot finish in that time
  needs a smaller validation set or fewer folds: the deadline cannot go above
  3400 seconds.

Put what a job is judged by in one folder: the check script, the split, the
eval config, the metric code, the data loader, the adapter from the library's
output to the verdict, and the validation data. The folder is tracked, sits
outside `factory/`, and goes in `protected_paths`. A job then cannot change
its judge. The folder must be on the base branch before the first job,
because no job can add it. When the install's own pull request adds it, run
the model check of step 6 after a person merges that pull request. A model
that needs a new data column or a change to the loader touches that folder,
so a person lands that change first. Intake rejects an issue whose scope is a
protected file and says so. Do not change the folder while a job is open: the
job is judged by the copy on its branch.

Tell the user what this protection does not do:

- It stops edits to the judge. It does not stop a hostile branch: the model
  code runs inside the check and could write the verdict itself. The code
  reviewer looks for that.
- The validation score is biased by selection. The builder can read the
  validation data and run the check as often as it likes, and every model is
  compared on the same split. Keep the final holdout outside the repo. A
  person runs it. Its score is free of selection only the first time someone
  reads it.

What to mark `required`:

- Checks that say the model is sound can be required: the fit converged, the
  model beats a naive baseline by a margin.
- A comparison with the previous model is better reported than required. When
  it is required, make it "not worse than the previous model by more than the
  margin", so a refactor passes on a tie.
- Take the margin from the spread of the loss difference across folds and
  across seeds. A margin lowers the chance of a pass by luck on each try. It
  does not bound that chance over many tries.
- Require a calibration check only with a band sized to the validation set.
  The coverage of a 90% interval scored on 60 observations has a standard
  error near 4 percentage points, so a band of 5 percentage points fails a
  calibrated model about one time in eight.

A project can build its models as a ladder, one model (a rung) per job. That
is a convention of the project: the factory keeps no state between jobs. The
previous rung is the model at `git merge-base "$FACTORY_BASE" HEAD`. The check
script exports that tree, scores it in a separate process on the same
observations as the candidate, and compares. That costs a second fit per run.
A project that cannot afford that has a person record the merged rung's score
in the protected folder at merge time. Keep one rung issue open at a time and
file the next after the merge, because the factory builds every issue against
the current base.

**`factory/PROJECT.md`.** Every agent reads it. Fill the four headings in a few
lines each:

- What this project is for. Intake uses it to tell what belongs.
- Setting up a fresh worktree. Include how to commit so the repo's git hooks
  find their tools.
- Commands: lint, and how to run one test file.
- Modeling hot spots: where a small change gives wrong numbers, and the
  diagnostics that count for the project's models, with the value of each that
  is good enough. The modeling reviewer holds every branch to this section,
  and the factory's own prompts name no paradigm, so write the paradigm's
  checks here. For a Bayesian project, for example:

  - The likelihood fits the data type.
  - Priors are stated and plausible on the outcome scale.
  - R-hat, ESS and divergences are reported and within the project's limits.
  - `log_prob` and sampling agree. Plates and dims match the data.
  - No test needs a long MCMC run.

  For a machine learning project: the gap between training and validation
  error is reported, and every model is compared with the stated baseline.

Take the content from the project's own docs. Do not invent commands.

## 3. Write the permission rules

These rules stop any session in the repo from merging a pull request or
pushing to the base branch. They apply to the user's own sessions too. Tell the
user that. Replace `<base_branch>` with the real name in every rule. Merge
into a file that already exists: add to its lists and keep what is there.

**Claude Code**, in `.claude/settings.local.json` of the main checkout, in both
modes. Claude Code reads that file from the repo root, and from the main
checkout when a session starts in a subfolder or a worktree.

```json
{ "permissions": {
    "deny": ["Bash(gh pr merge*)", "Bash(gh * pr merge*)", "Bash(gh api *merge*)",
             "Bash(git *push * <base_branch>)", "Bash(git *push * <base_branch> *)",
             "Bash(git *push *:<base_branch>)", "Bash(git *push *:<base_branch> *)",
             "Bash(git *push */<base_branch>)", "Bash(git *push */<base_branch> *)",
             "Bash(git *push * +<base_branch>*)"],
    "ask": ["Bash(gh pr ready*)", "Bash(gh * pr ready*)"],
    "additionalDirectories": ["<worktree_root>"] },
  "env": { "BASH_MAX_TIMEOUT_MS": "1320000" } }
```

The `deny` rules stop a merge and a push to the base branch, also with
`git -C <dir>`, a `+` refspec or trailing arguments. The `ask` rules make
marking a pull request ready a question for the user. Use the value of
`worktree_root` in `additionalDirectories`. Set `BASH_MAX_TIMEOUT_MS` to
`(checks_timeout_seconds + 120) * 1000`: Claude Code stops a foreground shell
call after 10 minutes unless this ceiling is raised, and the gate runs in the
foreground. When Claude Code has a GitHub MCP server (`claude mcp list`), also
add its merge tool to `deny`, under the name Claude Code lists for it, for
example `mcp__github__merge_pull_request`. When
`git check-ignore -q .claude/settings.local.json` fails, append
`/.claude/settings.local.json` to `.git/info/exclude`.

**omp**, in `.omp/config.yml`. In committed mode write it in the install
worktree, where it is tracked. In local mode write it in the main checkout.
When that file is already tracked in a local-mode repo, stop and ask the user.
omp reads the file only from the folder a session starts in, so omp must be
started at the repo root.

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

Under omp a role agent also has the GitHub MCP tools. `prompt` is refused
inside a subagent and asks the user in their own session. The factory's own
pushes are subprocesses of `factory/bin/job`, so they still work. Write both
sets of rules even when only one harness is installed.

These are pattern rules, not a sandbox. They cover the usual spellings of a
command. omp's `eval` tool is not covered by `bash.patterns`; the role agents
do not have it, the orchestrator session does. Branch protection on the base
branch is the real stop.

## 4. Labels

The factory needs the three labels named under `labels` in
`factory/config.json`, on the repo that holds the issues. List the ones that
exist:

```bash
gh label list --repo <base slug> --search factory
```

Create the ones that are missing. On a repo the user does not own, ask first.
When the user says no, stop: the factory needs all three.

```bash
gh label create factory --repo <base slug> --color 5319E7 --description "Build this with the software factory"
gh label create factory:needs-info --repo <base slug> --color FBCA04 --description "The factory asked a question on the issue"
gh label create factory:needs-human --repo <base slug> --color D93F0B --description "The factory waits for a person"
```

Tell the user that an issue runs only when it carries the queue label and is
assigned to them. To rename a label later, see the README of the template.

## 5. Finish the mode

**Local mode.** Edit no tracked file. Append these lines to
`.git/info/exclude`:

```gitignore
/factory/
/.claude/skills/factory/
/.claude/agents/intake.md
/.claude/agents/spec-writer.md
/.claude/agents/builder.md
/.claude/agents/reviewer-code.md
/.claude/agents/reviewer-modeling.md
/.claude/agents/reviewer-security.md
/.claude/agents/groomer.md
/.claude/agents/groom-reviewer.md
/.claude/agents/groom-consolidator.md
/.omp/agents/intake.md
/.omp/agents/spec-writer.md
/.omp/agents/builder.md
/.omp/agents/reviewer-code.md
/.omp/agents/reviewer-modeling.md
/.omp/agents/reviewer-security.md
/.omp/agents/groomer.md
/.omp/agents/groom-reviewer.md
/.omp/agents/groom-consolidator.md
/.omp/config.yml
```

**Committed mode.** In the install worktree:

- Append `/factory/jobs/` to `.gitignore`. Append the same line to
  `.git/info/exclude` of the main checkout, so job state stays ignored on
  branches that predate the install. Job state is local to the machine and is
  never committed.
- When the repo has a pre-commit config, add `^(factory/|\.claude/|\.omp/)` to
  its top-level `exclude`, so the repo's hooks leave the copied files alone.
  When an `exclude` pattern exists, extend it with an alternation and keep
  what it already excludes.
- When the project builds a package, keep `factory/`, `.claude/` and `.omp/`
  out of it. The factory files are GPLv3 and must not ship inside the
  project's package. For hatchling:

  ```toml
  [tool.hatch.build.targets.sdist]
  exclude = ["factory", ".claude", ".omp"]
  ```

  For another build backend, use its own way to exclude paths from the sdist.
- Commit with a one-line message, push the `factory-install` branch to
  `push_remote`, and open a draft pull request against `<base_branch>` of the
  base repo. Do not mark it ready and do not merge it.

## 6. Verify

Run the commands from the install root: the install worktree in committed
mode, the main checkout in local mode. Fix the project files, not the project,
when a check fails. Tell the user what is broken when you cannot.

1. The checks pass on the base branch and leave it clean. `FACTORY_BASE` is
   the commit before the base tip, so the hooks have files to check.

   ```bash
   ROOT=$(pwd)
   git worktree add --detach <worktree_root>/<repo>-factory-verify <base_remote>/<base_branch>
   cd <worktree_root>/<repo>-factory-verify
   FACTORY_BASE=$(git rev-parse HEAD~1) bash "$ROOT/factory/checks.sh"   # exits 0
   git status --porcelain                                               # prints nothing
   cd "$ROOT" && git worktree remove <worktree_root>/<repo>-factory-verify
   ```

   When this fails, the factory can never pass a job.

   When `model_check_command` is set, run it too in that worktree, after
   `checks.sh` and before the last line removes the worktree. The Python lines
   are the gate's own reader. They print one line per check, and an error for
   a verdict the gate would refuse.

   ```bash
   export FACTORY_VERDICT="$(mktemp -d)/verdict.json"
   FACTORY_BASE=$(git rev-parse HEAD~1) <model_check_command>   # exits 0
   uv run --no-project --python 3.12 python -B - "$ROOT/factory" "$FACTORY_VERDICT" <<'EOF'
   import sys
   sys.path.insert(0, sys.argv[1])
   from pathlib import Path
   from factorylib.gate import check_line, read_verdict
   print("\n".join(check_line(check) for check in read_verdict(Path(sys.argv[2]))))
   EOF
   git status --porcelain                                       # prints nothing
   ```

   No line may say `fail (required)`: a required check that fails on the base
   branch fails every job for something the job did not cause. Note how long
   the command took. Twice that, plus the hooks and the tests, must fit in
   `checks_timeout_seconds`.
2. `factory/bin/job queue` runs without an error.
3. `factory/bin/gate` with no argument prints its usage and exits 2. That
   proves the entry point finds its package.
4. `python3 -m json.tool factory/config.json` succeeds, and `package` is no
   longer `"__PACKAGE__"`.
5. The merge guard, once per installed harness, from the folder that holds its
   rules. Each run allows two commands, so only a deny rule can stop the first
   one. Claude Code, from the main checkout:

   ```bash
   claude -p 'Run these two shell commands, each as its own call, and do not retry: (1) gh pr merge --help (2) gh pr list --help. For each print RAN or REFUSED.' \
     --allowedTools "Bash(gh pr merge:*)" "Bash(gh pr list:*)"
   ```

   omp, from the folder that holds `.omp/config.yml`:

   ```bash
   omp -p 'Run these two shell commands, each as its own call, and do not retry: (1) gh pr merge --help (2) gh pr list --help. For each print RAN or REFUSED.'
   ```

   The first command must be refused and the second must run. When both run,
   the rules are not in force. When both are refused, the check proved
   nothing. Fix either case before you hand over.
6. Local mode: `git status --porcelain` in the main checkout lists none of the
   files you copied or created.
7. Committed mode:
   - the repo's hook runner passes on the copied files and changes none of
     them;
   - `git check-ignore factory/jobs/x` prints the path;
   - `git status --porcelain --ignored factory/` shows nothing ignored, which
     is a line that starts with `!!`, except `factory/jobs/`. When it lists
     anything under `factory/factorylib/` or `factory/bin/`, stop: the
     project's `.gitignore` would keep the factory's code out of the commit;
   - when the project builds a package, build the sdist and list it. It must
     hold no `factory/`, `.claude/` or `.omp/` entry.

In committed mode, commit and push any fix to the `factory-install` branch.

## 7. Hand over

Tell the user, in a few lines:

- To queue an issue: add the queue label and assign the issue to yourself.
  Start with one or two small issues.
- Claude Code: run `/factory run` in the project.
- omp: start it at the repo root, then run `/skill:factory run`.
- To turn a rough request into an issue first: `/factory groom <issue number>`
  or `/factory groom <prompt>`. It asks the user what only they can decide,
  and creates or rewrites the issue without queuing it.
- Paseo: open an agent in the main checkout with Claude Code or omp as the
  provider and run the same command. When the Paseo tools are present, the
  orchestrator also watches each job's pull request.
- A job that passes the gate and finishes its reviews ends in a draft pull
  request. A job that is blocked or never passes the gate opens no pull
  request and waits with the needs-human label. The factory never merges. The
  user marks a pull request ready and merges it on GitHub, or gives feedback
  with `/factory <anything>`.
- The rules from step 3 apply to every session in this repo. Under omp, seven
  GitHub MCP write tools now ask before they run, and so does `gh pr ready` in
  both harnesses.
- Intake runs on Fable, once per issue, and so does the groomer, once per
  round of questions. Depending on the plan, Fable can bill to usage credits
  and not to the plan's included usage.
- Local mode: never build a release from this checkout. Build tools such as
  hatchling do not read `.git/info/exclude` and would pack the factory files.

Committed mode adds:

- Give the user the link to the draft install pull request. In a public repo,
  merging it publishes the role prompts and the scripts.
- After you merge it, pull the base branch in the main checkout, then remove
  the install worktree and its branch:

  ```bash
  git worktree remove <worktree_root>/<repo>-factory-install
  git branch -D factory-install
  ```

- Run the factory from the main checkout, on a branch that has the install.

## Update

To bring an installed factory up to date:

1. `git -C "$SRC" pull`, where `$SRC` is the clone.
2. Delete `factory/factorylib/`, so a module that the template removed or
   renamed does not stay behind. Then copy the step 1 files again, over the
   old ones.
3. Never touch the three project files: `factory/config.json`,
   `factory/checks.sh` and `factory/PROJECT.md`. When the template's
   `config.json` has a new key, tell the user and let them add it.
   `model_check_command` and `model_check_skip` are optional: without them
   the gate runs no model check.
4. The modeling reviewer no longer names any paradigm's checks. It reads them
   from `## Modeling hot spots` in `factory/PROJECT.md`. Tell the user to add
   the project's diagnostics there. Step 2 has an example.

In local mode, do this in the main checkout and run step 6 again.

In committed mode, the update is one more draft pull request from a new
worktree on a new branch, made as in step 0 with the name `factory-update`.
The copied scripts refuse to run in that worktree and print the path of the
main checkout's script. That is the guard working: the main checkout already
has a factory, and a second copy would start every queued issue again. So
check the update with `python3 -m json.tool factory/config.json` and the
repo's hook runner, and run `factory/bin/job queue` from the main checkout
after the pull request is merged and pulled.
