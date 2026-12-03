# Third review: the plan as one document, before building

Reviewed: `2026-12-03-modeling-software-factory.md` (496 lines) as it stands, against upstream at `f590792` (`/tmp/zz-review/src/software-factory-claude-code-v2`), the three target checkouts, the omp and Claude Code docs, and read-only experiments in `/tmp`. "Plan L147" is line 147 of the plan. "job L189" is upstream `factory/bin/job`. Load assumed: one person, `concurrency: 1`, sessions started by hand or from Paseo. Findings the two earlier reviews raised and the plan fixed are not repeated. **[Ask Juan]** marks a finding whose fix would change something Juan decided.

What this change does: The plan turns ZazenCodes' software factory into a GPLv3 template for Python modeling repos. A script moves each labeled issue through intake, spec, build, a gate (pre-commit plus the tests the spec names) and reviews, and ends at a draft pull request that a person merges. The same prompts run under Claude Code and omp, installed per repo either tracked in git or hidden.

## Must fix

1. **A workflow file can still get past the gate, by rename** (plan L171, L331, L336; gate L41-49)
   - **What this is:** The gate fails a branch that touches a protected path such as `.github/*`. The plan removes upstream's free pass for added files.
   - **Problem:** Upstream checks only the old path of a rename (`old = paths[0]`, gate L49). The plan's only code step is "delete the `if status.startswith("A")` exemption", and its test only adds a file. I ran it: `git mv docs/ci-example.yml .github/workflows/ci.yml`, then `git diff --name-status main...HEAD` prints `R100	docs/ci-example.yml	.github/workflows/ci.yml`. The old path is not protected, so the gate passes. Git also reports a deleted file plus a similar new file as a rename, so the builder does not need `git mv`.
   - **Fix:** In `protected_changes`, run the diff with `--no-renames` (it then prints `A .github/workflows/ci.yml`). One flag, and the rename branch in the loop can go. Add the rename case to `test_added_protected_file_fails`.
   - **If we skip it:** A new workflow is pushed to a same-repo branch and runs in CI with the repo's secrets before anyone reads it. This is the first review's finding 2 through another door.

2. **Intake judges the issue against whatever branch the main checkout is on** (plan L128-129, L348; upstream `intake.md` L24-26)
   - **What this is:** Intake reads the code to decide ACCEPT, NEEDS-INFO or REJECT. Its text is posted on the issue. The job's worktree is created only after intake accepts.
   - **Problem:** So intake reads the main checkout ("paths under the repo root"). Today `git branch --show-current` prints `feat/gaussian-hmm-ops` in `~/Documents/numpyro` and `feat/incrementality-path-estimands` in `~/Documents/pymc-marketing`. Case: an issue asks for something that exists only on your unmerged feature branch. Intake finds it, writes "REJECT, this already exists", the script posts that on `pyro-ppl/numpyro` and removes the queue label.
   - **Fix:** Move the three lines that fetch the base and run `git worktree add` from `intake → spec` to `create`. Intake then reads the worktree like every other role. Upstream's cleanup already removes the worktree when a job is rejected (job L500-502). Change L129 and L128, nothing else.
   - **If we skip it:** The most important decision in the factory is made on the wrong code in the two repos where the main checkout is rarely on the base branch.

3. **The install stops at step 0 on this machine: `python3` is 3.9.6** (plan L11, L309, L386)
   - **What this is:** The plan requires "Python 3.10+" and tells the installer to stop when a check fails. The scripts start with `#!/usr/bin/env python3`.
   - **Problem:** `which -a python3` prints only `/usr/bin/python3`, and `python3 --version` prints `Python 3.9.6`. `python3.11` exists in `~/.local/bin`, but not under the name `python3`. So the check fails, or the installer waves it through and the claim is false. Upstream's scripts do run on 3.9: all three parse and `job --help` works under 3.9.6.
   - **Fix:** Write "Python 3.9+" at L11 and L386. The template's tests already run as `python3 -m unittest` (L309), so they will catch 3.10-only syntax on this machine.
   - **If we skip it:** The first real install stops before copying a file, or new code uses 3.10 syntax and every `job` call dies with a SyntaxError.

4. **Under omp the role agents can write to GitHub without `gh`, and numpyro_forecast's `main` is not protected** (plan L46-47, L237, L260-262, L265)
   - **What this is:** The plan says only `factory/bin/job` talks to GitHub, intake has no shell, and the deny rules plus branch protection stop a merge or a push to the base branch.
   - **Problem:** That was reasoned for Claude Code, where a `tools:` list limits an agent to those tools. In omp "MCP, extension, and custom tools remain additive" to an explicit `tools` list (omp://task-agent-discovery.md, section "Agent definition shape"), and subagents run in `yolo` mode where MCP tools are auto-approved (omp://approval-mode.md, "Subagents"). This review ran as an omp subagent and had `mcp__github_github_push_files`, `create_or_update_file`, `delete_file`, `update_pull_request` and `merge_pull_request` available. The plan denies only the last. And the "real stop" is missing where the factory goes first: `gh api repos/juanitorduz/numpyro_forecast/branches/main --jq .protected` printed `false`, and its ruleset `protect main` has `enforcement: disabled`. Case: a builder under omp that is told not to `git push` uses `create_or_update_file` with `branch: main`, or `update_pull_request` to mark the PR ready.
   - **Fix:** Add four names to `tools.approval` in the omp block: `mcp__github_github_push_files`, `mcp__github_github_create_or_update_file`, `mcp__github_github_delete_file`, `mcp__github_github_update_pull_request`, all `deny`. **[Ask Juan]** In step 0, on a repo you own, ask to turn branch protection on instead of only warning (numpyro_forecast already has the ruleset, switched off).
   - **If we skip it:** "Never push to main" and "PRs are always drafts" hold under omp only as long as every agent obeys its prompt.

5. **The test scope has three holes, and one of them runs the whole suite** (plan L165, L329-330)
   - **What this is:** The gate reads `## Test scope` from the spec, splits each line with `shlex`, checks every token, and runs one pytest call per line.
   - **Problem:** (a) "Every token is a `.py` file, or `-k`/`-m` plus its value" accepts a line with no file. `shlex.split('-k x')` gives `['-k', 'x']`; `pytest -k "not slow"` then collects and runs everything. (b) `shlex.split("none: docs only, doesn't touch code")` raises `ValueError: No closing quotation`, so an apostrophe in the reason crashes the gate with a traceback instead of `GATE: FAIL`. (c) The example at L158-162 puts the lines inside a code fence. The fence line splits to the token `` ``` ``, which is not a `.py` file, so the plan's own example fails unless the builder guesses that fences are skipped.
   - **Fix:** One sentence at L165: "Fence lines are skipped; `none:` is matched before `shlex`; every line names at least one `.py` file inside the worktree." Add the `-k`-only line and the apostrophe to `test_scope_rejects` and `test_scope_runs_exactly_the_lines`.
   - **If we skip it:** One careless spec line runs an hours-long suite, which is the thing the gate was built to prevent.

## Should fix

6. **On omp the reviewers do not run on Opus when the session is on Fable** (plan L56, L226, L237, L375) **[Ask Juan]**
   - **What this is:** Juan's answer: every reviewer on Opus, intake on Fable. The omp wrappers set no model, and `SKILL.md` stops only when the session is "not Opus or Fable".
   - **Problem:** omp gives an agent its frontmatter model, else "the parent's active model" (omp://task-agent-discovery.md, "Model and structured-output precedence"). This review session reports model `anthropic/claude-fable-5-2`, while `omp config get modelRoles` prints `{"default":"anthropic/claude-opus-5"}`. So a Fable session passes the check and runs the builder and all three reviewers on Fable. An Opus session runs intake on Opus. L56 ("Fable for intake, Opus for every other role") is true for Claude Code only.
   - **Fix:** omp-native agents keep their `model` selectors (same doc, "Filesystem and plugin discovery"). Give the omp wrappers `model:` with the Opus id for five roles and the Fable id for intake, add `model` to the allowed omp keys in `test_wrappers_match_roles`, and delete the `SKILL.md` rule. If Fable reviewers are fine with Juan, only correct L56 instead.
   - **If we skip it:** The model rule holds on one harness and is a habit on the other, and a Fable session pays Fable prices for six roles.

7. **The worktree guard: the command prints `.git`, and the plan does not say where git runs** (plan L147, L308, L371)
   - **What this is:** `job` and `gate` refuse to run from a linked worktree's copy. They "find the main checkout with `git rev-parse --path-format=absolute --git-common-dir`".
   - **Problem:** I ran it. In the main checkout and in a linked worktree it prints the same `<main>/.git`, so the main checkout is its parent, not the output. The guard works only when git runs in the script's own folder: with the caller's folder, a main-checkout script called from another repo compared `other/.git`, and from a folder outside any repo git exits 128. `test_linked_worktree_copy_refuses` passes for both readings when the test sits inside the worktree. `SKILL.md` has the same gap: plain `--git-common-dir` prints the relative `.git` in a main checkout.
   - **Fix:** L147: "runs git with `cwd=REPO`, takes the parent of the output, compares it with `REPO`". Both sides are already real paths (git and `Path.resolve()` both printed `/private/tmp/...` for `/tmp/...`), so a symlinked script or folder is fine. L371: `dirname "$(git rev-parse --path-format=absolute --git-common-dir)"`. In the test, call the worktree's copy from a folder outside the repo.
   - **If we skip it:** Later work on the template itself happens in a linked worktree whose main checkout holds `factory/bin/job`. A caller-folder guard then refuses every test run.

8. **Closing the terminal leaves pytest running with no deadline** (plan L178, L336)
   - **What this is:** The gate starts its children in a new session and kills that group on timeout, SIGTERM and exit.
   - **Problem:** I built that gate and ran `uv run python` under it. Timeout and SIGTERM killed the child. SIGHUP did not: the gate died and the child printed as still alive, because the new session cut it off from the terminal's own hangup. So did SIGKILL. Before this change a hangup reached the whole group. Case: you close the terminal or archive the Paseo agent during a 20 minute gate; a hung sampler test now runs until reboot, and the gate that held the deadline is gone.
   - **Fix:** Register the same handler for SIGHUP. One line. Add SIGHUP to `test_timeout_and_sigterm_kill_the_group`. SIGKILL cannot be handled; say so in a `shortcut:` comment.
   - **If we skip it:** Orphan test runs pile up on the laptop. omp is fine here (it sends TERM first, omp://bash-tool-runtime.md L219); Claude Code's signal is not documented.

9. **The `tdd` skill tells the builder to wait for a user who is not there** (plan L232, L351)
   - **What this is:** The builder preloads mattpocock's `tdd` and "works test-first".
   - **Problem:** `mattpocock-skills/1.3.1/skills/engineering/tdd/SKILL.md` L22: "Before writing any test, write down the seams under test and confirm them with the user. No test is written at an unconfirmed seam." The builder runs headless. It either ignores a rule of a skill it was told to follow, or stops and writes `STATUS: BLOCKED`, which ends the job with a public "needs a human" comment.
   - **Fix:** One sentence in the builder bullet: "The spec's acceptance criteria and test scope are the confirmed seams; never stop to ask."
   - **If we skip it:** Some jobs block in round 1 for no reason, and which ones depends on how literally the model reads the skill.

10. **Four tests pass with their bug in place** (plan L304, L328, L333, L367-368, L405)
    - **What this is:** The plan's tests are the only check on the script and prompt edits.
    - **Problem:** (a) `test_no_stale_text` bans `push, and` and `gh issue`, but not the builder's own lines: upstream `builder.md` L89-92 says "Push with `git push -u origin <branch>`" and "`gh pr create --draft`", and its description at L3 says "opens the draft PR". A role file that keeps them passes, and the builder opens the PR before review. (b) `test_import_from_elsewhere_fails` uses a recorder script as `python`, so the `-c` assertion is never executed; a wrong assertion passes. (c) `test_wrappers_match_roles` checks which keys a wrapper has, not which skills it names, and Task 6 asks only `reviewer-code` to quote its skill. A misspelt `tdd` or `codebase-design` is silent: omp says "unknown names are ignored". (d) `test_create_needs_label_and_assignee` gets canned JSON that includes `assignees`, while upstream requests only `number,title,body,author,labels,state,url,comments` (job L188-190).
    - **Fix:** (a) add `git push -u`, `gh pr create`, `opens the draft PR` to the list; (b) use `sys.executable` in that one test; (c) assert each wrapper's skill list equals the table at L228-235, and in Task 6 ask `builder` and `spec-writer` too; (d) the recorder returns only the fields the command asked for.
    - **If we skip it:** Requirement 7 (mattpocock's skills) and the "PR only after review" rule can be broken with a green test run.

11. **Three steps cannot be done as written** (plan L308-309, L318, L336; L403-407)
    - **What this is:** Each task ends with "tests pass", and Task 6 lists the smoke run.
    - **Problem:** (a) `test_linked_worktree_copy_refuses` is a Task 1 test and covers `gate`, but the gate gets its guard in Task 2, step 3. Task 1 cannot end green. (b) Task 6 files three issues, then runs `/factory run` in Claude Code, then "runs the third issue under omp". `/factory run` drains every queued issue, so Claude Code has already built the third. (c) The Paseo run has no issue left to run.
    - **Fix:** Move the gate half of that test to Task 2. In Task 6 use `/factory run <n>` for issues 1 and 2, the third under omp, and file a fourth for Paseo.
    - **If we skip it:** The builder of Task 1 patches `gate` early or skips the test, and the omp run in Task 6 has nothing to do.

12. **INSTALL still tells the user that label names can change "at any time", and has no path for "no labels here"** (plan L104, L391)
    - **What this is:** Step 4 creates three labels and "asks first on a repo the user does not own".
    - **Problem:** L391 says the names "can be changed in `factory/config.json` at any time". That is the reading the second review's finding 7 warned about; the fix reached L104 and the README but not this sentence. And when Juan answers "no" for `pyro-ppl/numpyro`, the plan has no next step: `advance needs-info` posts intake's comment and then fails on `--add-label` (job L398-400), and each retry posts the comment again.
    - **Fix:** L391: "to rename one, see README". Add: "If the user says no, stop: the factory needs all three labels."
    - **If we skip it:** A rename hides waiting jobs, or a shared repo gets duplicate public comments.

13. **The slow gate and the dashboard are never run before the first real repo** (plan L180, L317, L402-409)
    - **What this is:** The gate may run 20 minutes, started "with the long-running option" by the orchestrator and by the builder. The dashboard gets seven edits.
    - **Problem:** The scratch repo's gate takes seconds, below Claude Code's 2 minute default and omp's 60 second auto-background mark. So "start in the background, then wait" is first tried on pymc-marketing, inside a builder subagent. No step opens the dashboard, so a wrong reviewer chip (the map-to-list change) ships unseen.
    - **Fix:** Two lines in Task 6: one job runs with `sleep 150` in `checks.sh` under each harness and still ends `GATE: PASS`; open `dashboard.html` once and see the job card with its reviewer chips.
    - **If we skip it:** The first long gate on a real repo is also the first test of the waiting logic.

14. **The plan ends without one real install** (plan L402, L419, L425)
    - **What this is:** Decision 1 names numpyro_forecast as the repo that gets a tracked install.
    - **Problem:** Task 6 uses a scratch repo. "Not doing" lists pymc-marketing, numpyro and the blog. numpyro_forecast is in neither list, so the reader cannot tell whether the plan is done before or after it.
    - **Fix:** One line: add numpyro_forecast to "Not doing", or add a Task 7 "install in numpyro_forecast, committed mode, one issue".
    - **If we skip it:** The work is called finished with a template and no factory in any of Juan's projects.

15. **`surface_reviewers` is a table that maps each name to itself** (plan L97, L108, L312) **[Ask Juan]** for the second half
    - **What this is:** Config: `{ "modeling": ["modeling"], "security": ["security"] }`.
    - **Problem:** Nobody will set it to anything else, and it is one more key to copy, document and validate. It also hides a real choice: the modeling reviewer runs only when intake writes `SURFACES: modeling`. Case: intake rates "refactor the budget optimizer wrapper" as `none`; a change to the allocation math gets a code review only.
    - **Fix:** Delete the key; reviewers are `["code"]` plus the surfaces, checked against the two known names. Ask Juan whether modeling should run on every job in these repos (then only `security` is a surface).
    - **If we skip it:** Dead config, and the reviewer Juan asked for depends on one header line from intake.

16. **`job file` repeats what GitHub and `/to-tickets` already do** (plan L145, L306, L374, L397, L403)
    - **What this is:** A new command that creates an issue with the label and the assignee.
    - **Problem:** The README's own path for new work is mattpocock's `/to-spec` and `/to-tickets`, which create issues themselves. Nobody asked to file issues from the factory chat. The command adds a `gh issue create` call, half a test and a `SKILL.md` branch.
    - **Fix:** Drop `job file` and the "new feature" branch in `SKILL.md`. Task 6 files its test issues with `gh issue create --label … --assignee @me`. Keep `job answer`: it saves a trip to the browser in the middle of a run.
    - **If we skip it:** About 15 lines of code and prompt to maintain for a second way to do one thing. What is lost by cutting: "/factory add X" in chat.

17. **Registering every job worktree as a Paseo workspace invites sessions that have no deny rules** (plan L250, L377)
    - **What this is:** "Inside Paseo" calls `create_workspace` on each job's worktree and `archive_workspace` at the end.
    - **Problem:** omp loads `.omp/config.yml` "only from the current working directory" (omp://settings.md L30, L1253). In local mode a job worktree has no such file. An omp agent opened from that Paseo workspace runs with no merge or push rules. The useful half of the section is the PR watch, which needs no workspace.
    - **Fix:** Keep `subscribe_change_request` and the two follow-ups. Drop `create_workspace` and `archive_workspace`. What is lost: the worktree's entry in the Paseo sidebar.
    - **If we skip it:** The plan builds the door that its own install note ("start omp at the repo root") tells you not to use.

## Nice to have

18. **The ESCALATE comment on a public PR points at files on your disk** (plan L135, L439; job L472) **[Ask Juan]**
    - **What this is:** On ESCALATE the script comments on the draft PR, as upstream.
    - **Problem:** The text is upstream's: "Review rounds exhausted. Outstanding CHANGES in round-3/ from: modeling." On `pyro-ppl/numpyro` nobody else can open `round-3/`.
    - **Fix:** Name the reviewer and drop the path: "Draft, not ready: the modeling review still asks for changes." Or post nothing and let `job queue` tell you.
    - **If we skip it:** Maintainers of shared repos see a bot-like comment that explains nothing.

19. **Without a PR template, PR bodies take the `pr` skill's shape** (plan L232, L351) **[Ask Juan]**
    - **What this is:** The builder writes `pr.md` from the repo's template, else from mattpocock's `pr` skill.
    - **Problem:** That skill's template has the headings "Merge Danger", "Door: one-way or two-way" and "Blast Radius" (`skills/engineering/pr/SKILL.md` L24-30). numpyro and numpyro_forecast have no PR template (`git ls-files | grep -i pull_request_template` is empty), so PRs to `pyro-ppl/numpyro` get those headings.
    - **Fix:** For a repo with no template: "what changed, why, how it was tested", and keep the `pr` skill for its advice on evidence.
    - **If we skip it:** Upstream PRs read as machine-made, against the "no AI-sounding prose" rule.

20. **Intake does not know the protected paths** (plan L98, L349)
    - **What this is:** `.github/*` and `.pre-commit-config.yaml` are protected.
    - **Problem:** Case: "bump the ruff hook" is labeled. Intake accepts, the spec writer and builder run on Opus, the builder reports BLOCKED, and the issue gets a "needs a human" comment.
    - **Fix:** One line in the intake role: REJECT an issue whose scope is a protected path, and say a person must make that change.
    - **If we skip it:** A wasted spec and build per CI or hook issue.

21. **About 75 lines of the plan are history** (plan L35-41, L444-494)
    - **What this is:** "Approaches considered" and the two disposition tables.
    - **Problem:** A builder who has only this file reads rows such as "`quiet` has holes" and "Schedule line dropped" that point at text which is no longer there.
    - **Fix:** Move them to a `-history.md` file next to the reviews. The plan drops to about 420 lines of instructions.
    - **If we skip it:** No bug; slower and noisier reads for every subagent that gets the plan.

Verdict: fix 1 to 5 first.

Lean: about -25 lines of code and prompt possible (15, 16, 17), and -75 lines of plan (21). Do not split the tasks; they are already in dependency order. Do cut the history, and run the Claude Code smoke job right after Task 4, before writing INSTALL and README, because every later task assumes the loop works. The smallest first slice that gives a working factory on one repo: Tasks 0 to 3, the six Claude Code wrappers, `SKILL.md` without the Paseo section, and INSTALL in local mode only, run on numpyro_forecast with one remote. Left for a second slice: the omp wrappers and rules, committed mode with its three extra steps and the worktree guard, the fork remotes (`base_remote`, `push_remote`, `GH_REPO`, the PR head), and Paseo. **[Ask Juan]** before slicing: it delays omp and the tracked install, both of which he asked for; a local install becomes a committed one later by removing the exclude lines and committing.

Not checked: no agent was spawned and no install was run, so the Claude Code preload names (`ponytail:ponytail-review`, `mattpocock-skills:tdd`), `~` in `additionalDirectories`, and how a Claude Code subagent waits on a background Bash command are still unconfirmed; which signal Claude Code sends to a stopped command; the parameters of `subscribe_change_request` (the Paseo docs only confirm a "changeRequests" tool group); the blog repo's layout; the timing of a real pymc-marketing gate.

## Requirement coverage

| Requirement | Status | Gap |
|---|---|---|
| R1 Works with Claude Code and omp | partly | Designed for both. On omp: models follow the session (6), role agents keep GitHub MCP write tools (4), cost shows $0.00, and only one preload is ever checked (10c). |
| R2 No UI reviewers; dashboard question | delivered | Answer given at L32. The edited dashboard is never opened (13). |
| R3 Modeling reviewer: math, concepts, stats, causal | delivered | Runs only when intake writes `SURFACES: modeling` (15). |
| R4 Never merge; always end with a PR | partly | The scripts have no merge code. Agent side: rename door in the gate (1), MCP tools under omp and an unprotected `main` in numpyro_forecast (4). |
| R5 Lint and pre-commit, scoped tests, no full suite | partly | A scope line with only `-k` runs everything (5). |
| R6 Reviewers use ponytail | delivered | Checked in the smoke run for `reviewer-code` only. |
| R7 Rely on mattpocock's skills | partly | `tdd`, `diagnosing-bugs`, `pr`, `codebase-design` are preloaded but never verified (10c); `tdd` asks for a user (9); `pr` sets the PR shape (19). |
| R8 Same license | delivered | GPLv3, `LICENSE` verbatim, 5a notice, `factory/LICENSE` travels; sdist exclusion verified below. |
| R9 Paseo integration | partly | Level 0 plus a prompt-only PR watch, one smoke step. Schedule and Hub deferred. Workspace step should go (17). |
| R10 One factory per project | partly | Template and INSTALL exist; no project gets a factory in this plan (14). |
| Template private, GPLv3 | delivered | Install from a local clone. |
| numpyro_forecast: created files tracked | partly | Committed mode is designed and smoke-tested on a scratch repo; step 0 fails on this machine (3). |
| Factory may write to issues | delivered | As upstream; wording on shared repos (12, 18). |
| PRs are always drafts | partly | The script never marks ready. Under omp an agent can, through `update_pull_request` (4). |
| A blocked job opens no PR | delivered | L48, L136; L428 and L397 still say "ends with no PR", which is wrong after a feedback round. |
| Labeled and assigned; names configurable, default `factory` | delivered | One stale sentence in INSTALL (12). `job file` and `queue` both use `@me`; they agree. |
| Every reviewer on Opus, never Sonnet or Haiku | partly | True for Claude Code. On omp a Fable session runs the reviewers on Fable (6). |
| Worktrees in `~/Documents/worktrees` | delivered | Job and install worktrees. |
| Notebooks through Jupytext | partly | In the roles; nothing makes `jupytext` available in the worktree's environment (appendix D). |
| No AI-sounding prose | partly | A stated constraint with no check; see 18 and 19. |

## Appendix A: claims that entered after the first review, now run

| Claim | Result | Evidence |
|---|---|---|
| `git rev-parse --path-format=absolute --git-common-dir` tells a main checkout from a linked worktree | Yes, with care (7) | Main and worktree both print `/private/tmp/…/main/.git`. Bare repo prints `bare.git`; `--separate-git-dir` prints the separate dir; in both the parent holds no `factory/bin/job`, so the guard lets them run. |
| `gh label edit <old> --name <new>` | Correct | `gh label edit --help`: "A label can be renamed using the `--name` flag." gh 2.105.0. |
| Top-level `exclude` in the pre-commit config | Works in both runners | Temp repo, local hook that prints its files: `prek 0.5.12` and `pre-commit 4.7.0` both printed only `.pre-commit-config.yaml` and `pkg/a.py`. A second top-level `exclude` key fails in prek with "duplicate mapping key", so step 5 must extend an existing one. None of the three repos has one today. |
| Hatchling sdist `exclude` | Correct | `uv build --sdist` on a toy package: without it the sdist lists `factory/bin/job`, `factory/jobs/001/job.json`, `.claude/…`, `.omp/…`; with `exclude = ["factory", ".claude", ".omp"]` none. With only `.git/info/exclude` they are all packed, so the README warning is right. |
| `--assignee @me` in `issue list`, `issue create`, and the assignee check | Agree | `gh issue list --help` and `gh issue create --help` both document `@me`. The check needs `assignees` in the `--json` list (10d). |
| `git worktree add --no-track`, then push and `pull --ff-only <remote> <branch>` | Correct | No upstream is set; bare `git push` refuses; `git push origin <branch>` works and still sets no upstream; `git pull --ff-only origin <branch>` fast-forwards; with one local and one remote commit it prints "Not possible to fast-forward". |
| `shlex` matches the examples | The examples, yes | See 5 for the three inputs that do not work. |
| `start_new_session=True` plus `os.killpg` stops `uv run` children | Yes for timeout, SIGTERM, SIGINT | The `uv run` child had the same process group and session as `bash`, and was gone after each. Not for SIGHUP or SIGKILL (8). |
| `.claude/settings.local.json` is read from the main checkout in subfolders and worktrees | Correct | Claude Code settings docs: "it reads and writes that file at the repository root… In a worktree, it uses the file at the main checkout's root." `~/.config/git/ignore` holds `**/.claude/settings.local.json`. |
| omp `deny` rules bind subagents | Correct | omp://approval-mode.md, "Subagents": "user `deny` remains absolute". `bash.patterns` match per segment, so `cd <worktree> && gh pr merge 7` is denied. They do not cover `eval` (not in any wrapper) or MCP tools (4). |
| omp loads `.claude/skills/factory` and `/skill:factory` | Correct | `omp config get skills.enableClaudeProject` and `skills.enableSkillCommands` both print `true`. |
| `paseo schedule create --cron … --provider … --cwd … --no-archive-on-finish` (L414) | Flags exist | `paseo schedule create --help`. |
| Plugins present in every profile | Yes | `~/.claude`, `~/.claude-work`, omp `personal` and `work` all list `ponytail` and `mattpocock-skills`. None of the six preloaded skills sets `disable-model-invocation`. |

## Appendix B: three jobs walked

**(a) Committed install into numpyro_forecast, first job from the main checkout.** Step 0 stops on Python 3.9.6 (3) and warns that `main` is unprotected (4). After that the install holds: no top-level `exclude` and no sdist table exist yet, `uv.lock` and `.venv/` are ignored, `no-commit-to-branch` passes on `factory-install`. Step 6's check of `checks.sh` in a detached worktree proves little about the hooks: with the same commit on both sides the runner prints "(no files to check) Skipped". After the merge and pull, the first job runs as designed: worktree from `origin/main`, gate from the main checkout, draft PR, label. It breaks only if the main checkout moves to a branch from before the install (step 7 says so), and intake reads whatever branch is checked out (2).

**(b) numpyro, local mode, fork layout.** Install: the main checkout is on `feat/gaussian-hmm-ops`; local mode does not care. Labels on `pyro-ppl/numpyro` need a "yes" (12). Intake reads the feature branch (2). NEEDS-INFO: comment and label on the upstream issue. `job answer`: posted without the marker, job back to intake; if the slot is taken the move is refused and `queue` later shows "author replied", which is fine. ACCEPT: worktree from `upstream/master` with `--no-track`. Build round 1, gate FAIL, round 2, gate PASS, review CHANGES, round 3, review CHANGES: `review → needs-human` writes ESCALATE, pushes to `origin`, opens a draft PR with `--head juanitorduz:factory/001-x --base master`, comments with a local path (18). Feedback: `git pull --ff-only origin factory/001-x`, round 4 with a fresh limit, READY, the PR body is updated, no comment. No step fails. What you may not want: three public factory comments and three labels on a repo you do not own, a PR body in the `pr` skill's shape (19), and `git push origin master` to sync your fork is now denied in your own Claude Code sessions there (decision 7).

**(c) The same run under omp.** Works as planned: the skill loads, `.omp/agents` are found, `task` with `agent: <role>` spawns in the background (`async.enabled` is `true`) and results arrive on their own, `bash` with `timeout: 1320` moves to the background after 60 seconds and reports back, deny rules reach subagents. Only reasoned about for Claude Code, or with no omp equivalent:
- The model per role (6). There is no check that a wrapper can make.
- "An agent's tool list is all it has" (4). False in omp for MCP tools.
- The call shape. omp's `task` needs `context`, `task` and `solutionSpace` per item; the plan says only "spawn by agent name". Say that the header goes first in `task`.
- Cost. `job summary` and the dashboard show $0.00.
- Deny rules in a session started in a worktree or subfolder (17). Claude Code falls back to the main checkout; omp does not.
- `additionalDirectories` has no omp counterpart and needs none.
- INSTALL step 6 asks for "a new session of each installed harness" with a spawned agent, but gives no command for either harness.
- Preload: `autoloadSkills` drops unknown names without a word, and only `reviewer-code` is checked (10c).
- The 3600 second cap on omp's `bash` timeout: a `checks_timeout_seconds` above 3480 is cut short by omp, not by the gate.

## Appendix C: earlier fixes that are partial

All other rows of the two disposition tables hold in the plan text.

| Finding | State | See |
|---|---|---|
| Review 1 #2, added workflow files | Partial: rename and copy paths | 1 |
| Review 1 #4, scope check | Partial: a line with no file | 5 |
| Review 1 #6, gate outlives its caller | Partial: SIGHUP; the long path is never run | 8, 13 |
| Review 1 #19b, quote the skill | Partial: one role of six | 10c |
| Review 1 #20, `SKILL.md` and roles stale text | Partial: the list misses the builder's push and PR lines | 10a |
| Review 2 #3, second copy in every worktree | Holds, but the wording yields a guard that never fires or fires wrongly | 7 |
| Review 2 #5, "opens no PR" | L48 fixed; L428 and L397 keep "ends with no PR" | coverage table |
| Review 2 #7, renaming labels | Partial: L391 still says "at any time" | 12 |
| Review 2 #11, model rule on omp | Partial: the check lets Fable through | 6 |

Other places where two parts disagree: L47 says the script labels "the job's issue and PR", the moves table labels only the issue. L41 says everything project-specific sits in three files; `.omp/config.yml` and `settings.local.json` also carry `<base_branch>`. L470 says the schedule line was dropped; it is still at L414, now under "Not doing" (its flags are real, appendix A). L386 warns when the base branch is unprotected "on either remote"; in the fork layout the fork's `master` is never protected, so the warning always fires.

## Appendix D: where a builder would have to guess

| Task | Open point |
|---|---|
| 0 | `docs/superpowers/` is untracked in the worktree and hidden by `-x docs`. Commit it or not? |
| 1 | `<repo-name>` in the worktree path: the folder name or the GitHub name. The body of `decision.md` on READY. Whether `job feedback` writes `feedback-<k>.md` before or after the pull (before means a failed pull leaves a stray file). The guard (7). |
| 2 | Fences and `none:` (5). Whether pytest exit code 5, no tests collected, fails the gate. The shape of `checks.md` now that pytest output joins it. No test for "`--check` writes nothing". |
| 3 | Whether `pr.md` is rewritten every round. How `jupytext` is found in a repo that does not depend on it. "All roles" tells intake to run a shell command it has no tool for. `approver` appears twice in upstream's spec-writer and is not in the Task 3 bullets; only Task 4's test catches it. |
| 4 | The Claude Code names of four mattpocock skills and of `ponytail` (one example is given). `thinking-level` for the five other omp wrappers. The omp `task` call shape. |
| 5 | The commands for: plugin check per harness, push access, branch protection, the merge-guard session in each harness. The Claude Code name of the GitHub MCP merge tool (L265). "Update" in committed mode cannot run `job queue` from its worktree, because the guard refuses. "Add `exclude:`" must become "add or extend". |
| 6 | Issue order (11). No check of the slow gate or the dashboard (13). |

No interface is used before a task defines it, except the gate guard (11a). Files named but made by no task: none besides `docs/superpowers/` above; `.omp/config.yml` and `settings.local.json` are written by the install, as the plan says.
