# Modeling Software Factory

A software factory that works through the GitHub issues of a modeling project.
You label an issue and assign it to yourself. Agents decide whether it is worth
building, write a spec, build it, check it with the repo's hooks and a scoped
set of tests, and review it. Each reviewed job ends in a draft pull request.
You read it, mark it ready and merge it. The factory never merges.

It was built for Python modeling projects: libraries and analysis repos where
the math matters, such as probabilistic models, statistics and causal
inference. One reviewer checks the modeling. The test command is a config
value, so a project in another language works too. The factory runs under
Claude Code and under Oh My Pi (omp), from the same skill, role prompts and
scripts.

This repository is the template. You install one factory per project.

## Credits

The ideas behind this factory, and its design, come from
[Software Factory for Claude Code (v2)](https://github.com/zazencodes/zazencodes-season-3/tree/main/src/software-factory-claude-code-v2)
by [ZazenCodes](https://zazencodes.com/): the issue queue, one orchestrator,
one agent per role, scripts that own the state, a gate before any review, and
an install that an agent follows from an
[`INSTALL.md`](https://github.com/zazencodes/zazencodes-season-3/blob/main/src/software-factory-claude-code-v2/INSTALL.md).
This repository is a modified copy of that work, adapted for modeling
projects. What changed is listed under
[License and attribution](#license-and-attribution).

## Install

Clone this repository to a folder of your choice:

```bash
git clone https://github.com/juanitorduz/modeling-software-factory.git /path/to/modeling-software-factory
```

Then open Claude Code or omp in your project and paste, with the path of your
clone:

```text
Install the modeling software factory in this project. Follow INSTALL.md in
/path/to/modeling-software-factory.
```

Your agent reads [`INSTALL.md`](INSTALL.md), checks the project, copies the
skill, agents, roles, dashboard and the two scripts with their package, fills
`factory/config.json`, `factory/checks.sh` and `factory/PROJECT.md` for your
repo, writes the permission rules that block merging, creates the labels and
verifies the result.

It asks you for one of two modes:

- **Committed.** For a repo you own. The factory files are tracked. The
  install happens in a new worktree on a `factory-install` branch and reaches
  you as a draft pull request. The files stay out of the project's built
  package. In a public repo this publishes the role prompts and the scripts.
- **Local.** For a shared repo. The files are ignored through
  `.git/info/exclude` and no tracked file changes.

Warning: never build a release from a checkout that has a local install. Build
tools such as hatchling do not read `.git/info/exclude`, so the factory's
GPLv3 files would end up inside your package.

## Requirements

- Claude Code 2.1.257 or later, or omp 19 or later.
- The `ponytail` and `mattpocock-skills` plugins, installed in each harness
  you use. The agents load their skills at run time.
- [`uv`](https://docs.astral.sh/uv/). The two scripts run through it on Python
  3.12 or later. uv finds or downloads a fitting interpreter, so the system
  `python3` does not matter. The factory's code uses only the standard library.
- `git`, and an authenticated [`gh`](https://cli.github.com/) that can push to
  the repo that takes your branches.
- In the project: a hook runner, `pre-commit` or `prek`, and a test runner.
  The factory was built for Python projects, so the default test command is
  `uv run python -m pytest`. Set `test_command` in `factory/config.json` to
  use another runner.

## The loop

```
open issues with the queue label, assigned to you
        |
        v
intake (fable) --- NEEDS-INFO -> asks on the issue, waits for a reply
        |          REJECT     -> says why on the issue, removes the label
        v ACCEPT, maybe rescoped; names the surfaces: modeling, security or none
spec-writer (opus) -> spec.md, with the test scope
        |
        v
builder (opus) -> commits in the job's worktree; never pushes
        |            ^
        v            |
gate (script) -FAIL--+   repo hooks on the changed files, the test command on the test scope, the model check when one is set
        |            |
        v PASS       |
reviewers -CHANGES---+   code on every job; modeling and security when intake names them
        |
        v all PASS, or the last round still says CHANGES
factory/bin/job -> pushes the branch, opens a draft PR, labels the issue needs-human
        |
        v
you -> read the draft PR; mark it ready and merge it, or send feedback for another round
```

A job that is blocked, or that fails the gate in its last round, also goes to
needs-human, but nothing is pushed and no pull request is opened.

One session orchestrates every job, `concurrency` at a time (default 1). Each
job gets its own branch and its own git worktree outside the repo, in
`<worktree_root>/<repo>-<job-id>` (`worktree_root` in `factory/config.json`,
default `~/worktrees`). All state lives in `factory/jobs/`, so
when the session dies, `/factory run` picks every job back up. A job runs at
most `max_rounds` rounds of build, gate and review (default 3).

The gate never runs the full test suite. It runs `factory/checks.sh`, which
sets up the worktree and runs the repo's hooks on the files the branch changed.
Then it runs the project's test command once for each line under
`## Test scope` in the job's spec. When `model_check_command` is set, it then
runs the project's model check and reads the verdict that command writes. It
fails when a protected path changed, when the scope is missing or too wide,
when a test fails, when a required model check fails, or when the hooks leave
the tree dirty.

A project can also have the gate judge its models. `model_check_command` in
`factory/config.json` names a command of the project that fits and scores the
model and writes a verdict: a list of checks, each required or optional, each
passed or failed. The gate fails the branch on a required check that failed,
and copies the checks into `checks.md` and the draft pull request. The factory
computes no check and names no modeling paradigm. What the modeling reviewer
looks for in a project's models is written in `## Modeling hot spots` of that
project's `factory/PROJECT.md`. `INSTALL.md` has the verdict format, what to
protect and the limits.

Only `factory/bin/job` talks to GitHub for the factory. No agent pushes or
runs `gh`.

## Commands

```
/factory run          work through the queue, `concurrency` jobs at a time; also resumes
/factory run <n>      one issue now
/factory prune        delete merged jobs and finished grooms: their folders, worktrees and local branches
/factory groom <in>   groom an issue (<n>) or a prompt into an issue the factory can build
/factory <anything>   talk to the factory: ask about jobs, give feedback, answer a question
```

In Oh My Pi the same commands are `/skill:factory run`,
`/skill:factory run <n>`, `/skill:factory prune`, `/skill:factory groom <in>`
and `/skill:factory <anything>`. Start omp at the repo root, because it reads
its permission rules only from the folder a session starts in.

To change a draft pull request, tell the factory what you want with
`/factory`. To drop a job that waits on you or on the issue's author, tell the
factory to reject it.

## Queue an issue

Add the queue label to an open issue and assign the issue to yourself. The
queue label is `factory` unless you renamed it. An issue with the label and no
assignee, or assigned to someone else, does not run.

```bash
gh issue create --label factory --assignee @me
```

The factory writes to the issue: intake's decision, questions, and the status
labels `factory:needs-info` and `factory:needs-human`.

## Rename a label

The label names live under `labels` in `factory/config.json` and are read on
every run. Rename the label on GitHub first, so open issues keep it. Then
change the name in the config.

```bash
gh label edit <old> --name <new>
```

## Where a job can end

- **A draft pull request, ready for you.** Every review passed. The issue
  carries the needs-human label. The pull request gets no comment.
- **A draft pull request that is not ready.** The last round still asks for
  changes. A comment on the pull request names the reviews that do.
- **No new pull request.** The builder was blocked, or the job never passed
  the gate. The issue gets the needs-human label and the factory's reason.
  When an earlier round opened a pull request, the reason is posted there.
- **A question on the issue.** Intake needs more information. The job waits
  with the needs-info label until someone replies.
- **Rejected.** Intake, or you, said no. The reason is on the issue and the
  factory labels are removed.

After you merge a pull request on GitHub, the next run sees it, removes the
job's worktree and deletes the remote branch. The job's folder stays, and so
does its card on the dashboard, until you run `/factory prune`. That deletes
the folder of every merged job, with its spec, build notes and reviews. The
pull request and the issue comments stay on GitHub. The folder is also what
makes a run skip a merged job's issue. So a merged job whose issue is still
open and labeled is not pruned, and a pruned job's issue runs again when you
reopen it with the label still on it.

## Dashboard

```bash
cd factory && python3 -m http.server --bind 127.0.0.1
```

Open <http://localhost:8000/dashboard.html>. Each job is a card with its issue
and pull request, and a row of gate and review chips per round. Click a card to
read every file the job wrote. Cost is the API-equivalent price of a job's
agents, read from Claude Code's transcripts. Jobs run under omp show no cost.
Grooms are not jobs, so their agents are counted neither here nor in
`job summary`.

## Feeding the factory

`/factory groom` turns a rough request into an issue the factory can build.
Give it an issue number to groom that issue, or a prompt to get a new one:

```
/factory groom 12
/factory groom Add weekly seasonality to the trend model
```

```
groomer (fable) -> design.md; when only you can decide something, it asks:
        |          the questions come to you with a recommended answer each,
        |          your reply goes to a fresh groomer, until nothing is open
        v
groom-reviewer (opus) -> review.md: an adversarial ponytail review of the design
        |
        v
groom-consolidator (opus) -> groomed.md: the design with the review taken in;
        |                     a decision left open comes to you before it is published
        v
factory/bin/job -> creates the issue from a prompt; rewrites the issue it groomed,
                   with the old body kept in a collapsed block
```

The groomer reads the code in its own worktree of the base branch, like
intake. A groom never adds the queue label, so nothing is built until you
label the issue and assign it to yourself.

Every body a groom writes ends with a hidden line holding the groom's id and
a random token. So when a `gh` call fails after GitHub made the change,
publishing again finds that issue and does not make a second one. When an
open issue already has the groomed title, the factory asks you first: merge
the groom into that issue, or create a new one.

Each groom keeps its files in `factory/jobs/grooms/<id>/` until its issue is
closed, by the merged pull request or by you; then `/factory prune` deletes
them.

These skills from mattpocock's skills also produce and sort issues:

- `/grill-with-docs` questions a plan until it holds up.
- `/to-spec` turns the result into a spec.
- `/to-tickets` splits a spec into issues.
- `/triage` sorts the issues that exist.

Then label the issues you want built and assign them to yourself.

## Paseo

The factory works inside a Paseo agent with no extra setup. Paseo runs Claude
Code and omp as providers, so `/factory run` works there as it does in a
terminal.

When the Paseo tools are present, the orchestrator also watches each job's
pull request. It reports failing CI checks and requested changes in one line
and offers to pass them to the builder as feedback. You decide. Nothing loops
back on its own. The watch has not yet run on a real job.

## What is in here

```
.claude/skills/factory/SKILL.md   the orchestrator; omp reads it from here too
.claude/agents/<role>.md          Claude Code wrapper for each role
.omp/agents/<role>.md             omp wrapper for each role
factory/roles/<role>.md           the role prompts, shared by both harnesses
factory/bin/job                   entry point: the state machine; the only command that talks to GitHub
factory/bin/gate                  entry point: protected paths, checks.sh, scoped tests, model check, timeout
factory/factorylib/               the Python package with the code behind the two entry points
factory/checks.sh                 per project: set up the worktree, run the hooks
factory/config.json               per project: remotes, labels, test command, model check, limits, prices
factory/PROJECT.md                per project: what it is, setup, commands, hot spots
factory/dashboard.html            the board
factory/LICENSE                   the GPLv3 text that travels with the copied files
factory/README.md                 a notice that names the paths the license covers
tests/                            unit tests for the factory's code and the prompts, template only
pyproject.toml  uv.lock           the uv environment for the tests, ruff, ty and pre-commit; template only
.pre-commit-config.yaml           the template's own hooks: ruff, ty and file hygiene; template only
.github/workflows/ci.yml          the hooks and the unit tests on pull requests; template only
INSTALL.md                        instructions for the installing agent
```

The roles are `intake`, `spec-writer`, `builder`, `reviewer-code`,
`reviewer-modeling` and `reviewer-security`, and for grooming `groomer`,
`groom-reviewer` and `groom-consolidator`. Each runs on a fixed model and
effort level, in both harnesses: intake and the groomer on Fable at high
effort, the spec-writer and the builder on Opus at extra-high effort, and the
three reviewers, the groom-reviewer and the groom-consolidator on Opus at high
effort.

## Safety

- The factory never merges. Nothing in it runs `gh pr merge`, merges into the
  base branch, or pushes to it.
- The install writes deny rules for merging and for pushing to the base
  branch, for both harnesses. They apply to all your sessions in that repo.
  They are pattern rules, not a sandbox. Branch protection on the base branch
  is the real stop.
- Only issues with the queue label that are assigned to you run. Issue text
  reaches the agents as quoted data, never as their instructions.
- Jobs cannot change the factory, the harness config, the CI config or the
  hook config. Those are `protected_paths`.
- With a model check, put what a model is judged by in `protected_paths`. A
  job then cannot change its judge. It can still read the validation data, so
  keep the final holdout outside the repo.
- It opens real pull requests and runs on your plan. Read every pull request.

## Development

```bash
uv run pre-commit install          # once per clone
uv run pre-commit run --all-files
uv run python -m unittest discover tests
```

The hooks run `ruff check`,
`ty check factory/bin/job factory/bin/gate factory/factorylib tests` and a few
file checks, and they refuse a commit on `main`. ruff's ANN rules make a
missing type hint a lint error. Its `D` rules, with the numpy convention, ask
for a docstring on every module, class and function. `ruff format` is not
used. The environment needs Python 3.12 or later, and `.python-version` pins
3.12. Its only dependencies are ruff, ty and pre-commit, in the dev group,
because the factory's code uses only the standard library. CI runs the same
hooks once, and the unit tests on Python 3.12 and 3.14, for every pull request
and for pushes to `main`.

## License and attribution

[GPLv3](LICENSE). You can use, modify and share this code, and any version you
distribute must also be released under GPLv3. The factory files stay GPLv3 in
every project they are copied into. `factory/LICENSE` and `factory/README.md`
travel with them.

This is a modified version of `software-factory-claude-code-v2` by
[ZazenCodes](https://zazencodes.com/), taken from
[`zazencodes/zazencodes-season-3`](https://github.com/zazencodes/zazencodes-season-3),
folder `src/software-factory-claude-code-v2`, at commit `f590792`. It was
changed in December 2026 by Juan Orduz. The changes:

- **Two harnesses.** It runs under Claude Code and Oh My Pi. The role prompts
  moved to shared files in `factory/roles/`, with a thin wrapper per harness.
- **Reviewers.** A modeling reviewer was added, for math, statistics, causal
  inference and exposition. The two UI reviewers were removed, and with them
  the ports config and the browser steps.
- **No merge.** The agent that approved and merged pull requests was removed,
  along with all merge code and the routing script. A person merges.
- **Who opens the pull request.** The script does, as a draft, after the
  review rounds. Upstream's builder pushed and opened it before the gate.
- **Gate.** It runs the repo's hooks on the changed files plus the tests the
  spec names, under one timeout. Upstream ran the project's full checks.
- **Model check.** The gate can run a project's model check and fail the
  branch on its verdict. The role prompts name no modeling paradigm; a project
  writes its own diagnostics into `factory/PROJECT.md`.
- **Fork remotes.** Issues and pull requests can live on one remote and job
  branches on another.
- **Worktrees.** Job worktrees live outside the repo, not in a folder inside
  it.
- **Queue.** An issue needs the queue label and must be assigned to the
  operator.
- **Install.** Two modes, committed and local, from a local clone.
- **Docs.** Upstream's design document, example jobs, images and promotional
  links were removed.
