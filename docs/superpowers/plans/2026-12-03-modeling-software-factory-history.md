# Modeling Software Factory plan: history

What was considered and what each review changed. The plan itself is `2026-12-03-modeling-software-factory.md`. Nothing here is an instruction.

## Approaches considered

- **A. Copy-in template (chosen).** Same model as upstream: an agent follows `INSTALL.md` and copies files into the project. Smallest change from upstream, and its scripts keep working as written. Cost: about 27 files per project, committed or kept local, updated by re-running the install.
- **B. Install once at user level.** Fewer files per repo and one place to update. Rejected for now: the scripts locate the repo from their own path, there are four config homes (`~/.claude`, `~/.claude-work`, two omp profiles), and the dashboard must sit next to `jobs/`.
- **C. Claude-format plugin installed in both harnesses.** omp discards the `model` of Claude-dialect plugin agents and reads no omp-only fields from them, so skill preloading and thinking level would be lost on omp.

A keeps B and C open: every generic file is identical across projects, and everything project-specific sits in three files.

## Review disposition

All 27 findings were taken, six in a changed form. Juan's answers then reversed part of 7, 8, 22 and 23; the rows say how.

| # | Finding | What changed in the plan |
|---|---|---|
| 1 | Agents can still merge | Deny rules for both harnesses, narrower than proposed so normal pushes keep working, plus the GitHub MCP merge tool. `test_walk_every_path` replaces the text search. |
| 2 | Added workflow files pass the gate | Exemption for added files removed; test added. |
| 3 | Second pytest run undoes the scope | Deleted. The scope lines are the only tests. |
| 4 | Scope check reads one token | Every token is checked; `none:` refused on code changes. |
| 5 | Import check passes on the wrong copy | Import check and pytest use the same `<python> -m` from the worktree. |
| 6 | Gate outlives the shell limit | Long-running option in `SKILL.md` and the builder role; process group killed on SIGTERM and exit. |
| 7 | PR opens before review | Push and PR move to `review → needs-human`. Taken further: the PR is always a draft, so `gh pr ready` is gone. The decision comment on the PR is back, by Juan's answer 2. |
| 8, 22 | `quiet` has holes; make it the only mode | Reversed by Juan's answer 2: issue comments and status labels stay as upstream. What remains: the orchestrator's two direct `gh` calls became `job answer` and `job file`. |
| 9 | Crash between PR create and save | `gh pr list --head` lookup first; test added. |
| 10 | Feedback fails when the branch moved | `git pull --ff-only` before a feedback round; builder never rebases. |
| 11 | Dashboard reads reviewers as a map | `agents.reviewers` is a list; two dashboard lines change. |
| 12 | Worktrees outside the project prompt in Claude Code | `additionalDirectories` in the local settings. |
| 13 | Install verification fails on `main` | Verify in a throwaway detached worktree; example uses `uv sync --frozen`. |
| 14 | Install prompt points at a private repo | Install from a local clone. |
| 15 | Notebook diffs | Roles read notebooks through Jupytext; paired `.py` committed only when tracked. |
| 16 | PR template ignored | Builder fills the repo's template when there is one. |
| 17 | `Closes` on a rescoped job | `Part of #n`. |
| 18 | Label is the only trust check | Label plus assignment to the operator. The label stays configurable. |
| 19 | Tests that miss their bug | (a), (e) one walk over every path; (b) quote the skill; (c) solved by moving the pytest loop from `checks.sh` into the gate, where a recorder tests it; (d) timeout in seconds; (f) allowed keys per harness. |
| 20 | `SKILL.md` rewrite underspecified | `test_no_stale_text`. |
| 21 | Paseo steps never run | Schedule line dropped. The PR watch stays, because `subscribe_change_request` takes one `url` parameter in this session's tool list, and Task 6 now runs a job inside Paseo. |
| 23 | Leftovers | The extra risk text, one PROJECT.md heading, the fallback line and `DESIGN.md` are gone. `factory/*` is protected again, because committed mode tracks those files. |
| 24 | Branches pile up | Remote branch deleted on `merged`; `--no-track`. |
| 25 | `AGENTS.md` may be untracked | Worktree first, else main checkout. |
| 26 | Task 0 unclear | Exact commands. |
| 27 | Smoke run misses paths | Issue worded to force the modeling surface; fork head dry run. |

### Second review, on the changes from Juan's answers

All 12 findings were taken.

| # | Finding | What changed in the plan |
|---|---|---|
| 1 | The install commit fails the repo's own hooks | Top-level `exclude` in the pre-commit config; a hook check in INSTALL step 6. |
| 2 | The merge-guard check runs where the rules are not loaded | The check runs in a new session started in the folder that holds the rules. Step 7 says what to do after the merge. |
| 3 | A second copy of the factory in every worktree | Guard in `job` and `gate`, with a test. `<repo>` in `SKILL.md` is the main checkout. |
| 4 | `job answer` posts as factory text | Posted without the marker; the test checks it. |
| 5 | A blocked job that already has a PR | The comment goes to that PR; the test covers it; the constraint now says "opens no PR". |
| 6 | The READY comment has no content | No comment on READY. |
| 7 | Renaming a label hides waiting jobs | `gh label edit` first. `SKILL.md` reads label names from config. |
| 8 | Tracked Claude Code deny rules miss subfolder sessions | The Claude Code rules are local in both modes. |
| 9 | Local mode is never smoke-tested | One more line in Task 6. |
| 10 | Job state is ignored only on branches with the install | `/factory/jobs/` also goes into `.git/info/exclude`. |
| 11 | The model rule is unchecked on omp | `SKILL.md` stops when the omp session is not on Opus or Fable. |
| 12 | Two stale sentences | Fixed. The README warns about local builds. |

### Third review, on the plan as one document

Review file: `2026-12-03-modeling-software-factory-review-3.md`. All 21 findings were taken, three in a changed form (4, 6, 17). The advice to slice the build was not taken: the tasks are in dependency order, and the early smoke run at the end of Task 4 covers the risk it named.

| # | Finding | What changed in the plan |
|---|---|---|
| 1 | A rename gets a workflow file past the gate | `--no-renames` on the protected-path diff; the rename case is in the test. |
| 2 | Intake reads whatever branch the main checkout is on | The worktree is created at `create`, and intake reads it. |
| 3 | The install stops on Python 3.9.6 | Python 3.9+. |
| 4 | Under omp the role agents keep the GitHub MCP write tools | Four tools are set to `prompt`, not `deny`: refused in a subagent, asked in your own session. The install asks to turn on branch protection on a repo you own. |
| 5 | Three holes in the test scope | Fences skipped, `none:` matched first, every line names a file; tests. |
| 6 | Reviewers are not on Opus under omp | The omp wrappers set `model: opus` or `fable`; omp resolves bare names. The session-model rule in `SKILL.md` is gone. |
| 7 | The worktree guard is underspecified | `cwd=REPO`, parent of the output; the test calls from outside the repo. |
| 8 | SIGHUP leaves pytest running | One handler for SIGTERM and SIGHUP; test; a `shortcut:` note for SIGKILL. |
| 9 | `tdd` tells the builder to ask a user | The spec's criteria and scope are the confirmed seams. |
| 10 | Four tests pass with their bug in place | Longer stale-text list; `sys.executable` in the import test; skill lists checked against the table and three roles quoted in Task 6; the recorder returns only the fields asked for. |
| 11 | Three steps cannot be done as written | The gate half of the guard test moved to Task 2; `/factory run <n>`; a fourth issue for Paseo. |
| 12 | INSTALL says labels can change at any time | Points to the README; stops when the user refuses the labels. |
| 13 | The slow gate and the dashboard are never run | Two more lines in Task 6. |
| 14 | No real install in the plan | "Not doing" names numpyro_forecast, after this repo's PR is merged. |
| 15 | `surface_reviewers` maps each name to itself | Key deleted. Whether modeling runs on every job is open decision 15. |
| 16 | `job file` repeats GitHub and `/to-tickets` | Dropped. The orchestrator prints the `gh issue create` command. |
| 17 | A Paseo workspace per job invites sessions with no deny rules | Dropped from the plan; kept as open decision 16. |
| 18 | The ESCALATE comment cites a local path | The comment names the reviewers only; test. |
| 19 | PR bodies take the `pr` skill's headings | Three plain headings when the repo has no template. |
| 20 | Intake does not know the protected paths | Intake rejects such issues. |
| 21 | The plan carries its history | Moved to this file. |

## Execution

Juan ruled out a scratch repo, so the template was checked with its unit tests and with local checks in temp folders. A whole job on GitHub and the Paseo PR watch were not run.

Found by the local checks, and fixed:

- The first push rules ended at the branch name, so `git push origin main --force` and `git push origin main 2>&1` got through. The rules now also match trailing arguments, `git -C <dir> push`, a `+` refspec and `gh -R <repo> pr merge`.
- Claude Code started the gate in the background and then waited for it with a `pgrep -f` loop that matched its own shell and never ended. The gate now runs in the foreground in both harnesses, and the install raises Claude Code's ceiling with `BASH_MAX_TIMEOUT_MS`. A 630 second gate passed that way.
- Under omp the wrapper model `fable` resolves to `claude-fable-5-1`, not 5-2. `opus` resolves to `claude-opus-5-5`.

### Code review of the implementation

Review file: `2026-12-03-modeling-software-factory-code-review.md`. All 20 findings were taken. The fixes are in the commits "fix the code review's findings in job and gate" and "skill and install: next steps for refusals, wider merge rules". They were tested, and not reviewed a second time.

| # | Finding | Fix |
|---|---|---|
| 1 | A protected file with a non-ASCII or mixed-case name passes the gate | `git diff -z`, case-insensitive match; tests. |
| 2 | A `gh` failure in `needs-info → intake` breaks the job | `gh` calls first, rename last; test. |
| 3 | `job answer` posts and then refuses for concurrency | Slot check before the comment; test. |
| 4 | A failed label call repeats the public comment | Every move posts its comment last. |
| 5 | Two `job answer` commands deadlock | Locks are always taken in one order. |
| 6 | A closed issue with a running job blocks the queue | `job reject` takes any unfinished job; test. |
| 7 | The worktree guard passes on a pre-install branch | The guard looks for the `factory/` folder; tests. |
| 8 | `job` pushes whatever branch `job.json` names | Only `factory/*` branches; test. |
| 9 | Contract rules without a test | Eight tests added, three grown. |
| 10 | The install's merge-guard check passes with no rule | The check allows two commands; only a deny rule can stop the first. Run in both harnesses. |
| 11 | The tenth feedback is refused | Newest file by time. |
| 12 | Tracebacks where a message belongs | One-line errors, exit 2. |
| 13 | `job create` cannot be retried after a kill | The job folder is made first. |
| 14 | `SURFACES: Modeling` is accepted on a Mac | Surfaces are lower-cased. |
| 15 | Two refusals have no next step | Added to `SKILL.md`. |
| 16 | The deny patterns miss commands | Wider patterns; `gh pr ready` and three more MCP tools ask. |
| 17 | One failed cleanup stops the queue | That job becomes a `skip` row. |
| 18 | A PR that became READY still says "not ready" | One comment, "All reviews pass now." This bends decision 9. |
| 19 | The dashboard command serves to the network | `--bind 127.0.0.1`. |
| 20 | Repeated text | Removed from `checks.md` and `SKILL.md`. |

