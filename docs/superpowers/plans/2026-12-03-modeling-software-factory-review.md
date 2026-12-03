# Review of the Modeling Software Factory plan

Reviewed: `2026-12-03-modeling-software-factory.md` (DRAFT 1), against upstream `software-factory-claude-code-v2` at `f590792`, the two target repos, and the docs and commands named in each finding. "Plan L123" means line 123 of the plan. "job L432" means `factory/bin/job` upstream. Load assumed: one person, `concurrency: 1`, public repos with other maintainers, runs that may be unattended.

What this change does: The plan turns an issue-driven agent pipeline (intake, spec, build, checks, review) into a template for Python modeling repos. It removes the automatic merge, adds a modeling reviewer, runs pre-commit plus a named set of tests instead of the full suite, and wraps each role once for Claude Code and once for Oh My Pi. The scripts push the branch and open the pull request; a human merges.

## Must fix

1. **Agents can still merge, and your own settings pre-approve it** (plan L46 Global Constraints, L238 `test_no_merge_path`, L310 guardrail)
   - **What this is:** The promise that nothing ever merges into `main` or `master`.
   - **Problem:** The scripts lose their merge code, but five roles keep a shell with your `gh` and `git` logins, and only a sentence in a prompt stops them. `~/.claude/settings.json` allows `Bash(gh pr*)` and `Bash(git merge*)` with no prompt, and numpyro's `.claude/settings.local.json` allows `Bash(gh api:*)`. On pymc-marketing you are admin and `allow_auto_merge` is true (`gh api repos/pymc-labs/pymc-marketing`), so one `gh pr merge --auto` from a builder queues the merge, and GitHub completes it once a co-maintainer approves and the checks pass. In omp every subagent runs with approvals off (omp://approval-mode.md, "Subagents"), and `master` on your numpyro fork is unprotected (`gh api repos/juanitorduz/numpyro/branches/master` gives `"protected":false`).
   - **Fix:** In INSTALL, write two local rules and test them. Claude Code: add `Bash(gh pr merge*)` to `permissions.deny` in `.claude/settings.local.json`; deny rules hold in every mode and inside subagents (permission-modes.md L30, sub-agents.md L519). omp: in an untracked `.omp/config.yml`, `bash.patterns` with `gh pr merge*` as `deny` and `git push*` as `prompt`; a prompt is refused inside a subagent (omp://tools/bash.md, omp://approval-mode.md). The script's own push is a subprocess, so it still works. Replace the text search in `test_no_merge_path` with one test that walks every transition with the recorder and asserts no command contains `merge` and no `git push` names the base branch.
   - **If we skip it:** "Never merge" holds for the scripts only. One confused or prompt-injected agent can merge or queue a merge under your name.

2. **A new workflow file passes the protected-path check and is pushed before anyone reviews it** (plan L93 `protected_paths`, L123 `gate → review`)
   - **What this is:** The gate refuses a branch that changes `.github/*`, so a job cannot touch CI.
   - **Problem:** Upstream's check skips added files (gate L47-48: `if status.startswith("A"): continue`), and the plan keeps that code. On pymc-marketing the script pushes the branch to the org repo itself. A builder that adds `.github/workflows/x.yml` with `on: push` passes the gate, and the push in `gate → review` runs that workflow inside pymc-labs, where it can read the repo's secrets, before any reviewer starts.
   - **Fix:** Delete the added-file exemption (two lines). No pattern in this config needs it. Add one test: a branch that adds `.github/workflows/x.yml` gets `GATE: FAIL`.
   - **If we skip it:** Issue text that steers the builder can run code in the org's CI.

3. **The second pytest run undoes the test scope, and can run the whole suite** (plan L48, L274)
   - **What this is:** After the scoped tests, `checks.sh` runs pytest "once for the test files the branch touched".
   - **Problem:** Two cases. In numpyro every distribution job edits `test/test_distributions.py` (6735 lines, all distributions), so the spec's `-k "Gompertz or Weibull"` is followed by the whole file. And the plan does not say what happens when the branch touched no test file: `pytest` with no path runs `testpaths = "tests"` in pymc-marketing (`pyproject.toml` L209), which is the hours-long suite.
   - **Fix:** Delete the second run. The spec scope is the contract and `reviewer-code` already checks that it covers the change (plan L290). If you want to keep it, run only touched test files that the scope does not already name, and skip the run when that list is empty.
   - **If we skip it:** Requirement 5 breaks on the first numpyro job. The 30 minute timeout then fails good branches until the rounds run out.

4. **The scope check reads only the first word of each line** (plan L146)
   - **What this is:** The gate refuses a test scope that names a directory or is missing.
   - **Problem:** `tests/mmm/test_budget_optimizer.py tests/` is valid under the rule, because the first token is a `.py` file, and it runs the full suite. `none: small change` on a branch that edits library code is also valid and runs no test at all. On Linux, a blank scope line piped into GNU `xargs pytest` runs pytest with no arguments.
   - **Fix:** State the rule as: every token is an existing `.py` file (with optional `::node`) or the value of `-k` or `-m`; no other option is allowed. Refuse `none:` when the branch changes a `.py` file. Skip blank lines before `xargs`. Add the two bad lines above to `test_scope_directory_fails`.
   - **If we skip it:** "Scoped tests" can silently mean all tests or no tests, and the gate still prints PASS.

5. **The import check can pass while pytest tests the main checkout** (plan L213 Review Focus 1, L273)
   - **What this is:** `checks.sh` asserts that the imported package comes from the job's worktree.
   - **Problem:** The plan does not say how to assert it. The natural `python -c "import numpyro"` puts the current directory first, so it finds the worktree copy and passes. The `pytest` command does not: numpyro has no `test/__init__.py`, so pytest adds only `test/` to the path, and `import numpyro` falls through to the editable install. I ran this with `~/Documents/numpyro/.venv/bin/python` from `/tmp`: `numpyro` resolves to `/Users/juanitorduz/Documents/numpyro/numpyro/__init__.py` through `_EditableFinder`. With any shared environment (you also have a micromamba `numpyro-env`), the gate passes on code the branch did not change.
   - **Fix:** One sentence in Task 2 Step 4: run tests as `python -m pytest`, and make the assertion with that same `python`. Both then put the worktree first. Never call bare `pytest`.
   - **If we skip it:** The plan's own top risk stays open, hidden behind a check that looks like it covers it.

6. **The gate can run longer than either harness lets a shell command run** (plan L90, L269, L289, L309)
   - **What this is:** The orchestrator runs `factory/bin/gate`, and the builder runs `gate --check`, as plain shell commands that may take up to 30 minutes.
   - **Problem:** omp stops a shell command after 300 seconds unless the call sets `timeout` (omp://tools/bash.md, "Limits"). Claude Code allows 2 minutes by default and 10 at most, then moves the command to the background, where an unattended session stops it after 30 minutes, or 10 in `-p` text mode (tools-reference.md L164-213). A pymc-marketing gate (`uv sync`, mypy, coverage tests) past 5 minutes is killed in omp with no `checks.md`; `job advance review` then refuses with "run the gate first", and the run loops. Because the plan starts `checks.sh` in its own session, killing the gate leaves pytest running.
   - **Fix:** In `SKILL.md` and the builder role: start the gate with the harness's long-run option and a limit of `checks_timeout_minutes` plus two (omp `timeout`, Claude Code `run_in_background` with `timeout`), then wait for the result. In `gate`, kill the process group in a `finally` and on SIGTERM. Add a test that sends SIGTERM to the gate and checks the child is gone.
   - **If we skip it:** Under omp, every job in a repo with slow checks dead-ends at the gate.

7. **The PR opens before any review, and the factory comments on it in public** (plan L100, L123-126)
   - **What this is:** After the first passing gate the script pushes the branch and opens a draft PR. Later it posts the decision as a PR comment.
   - **Problem:** On numpyro this puts unreviewed agent code on `pyro-ppl/numpyro` as a draft PR that links the issue, pushes again each round, and ends with a "Factory: needs a human" comment that carries the AI reviewers' summaries. A rejected job leaves a closed PR there. On pymc-marketing every push to an open PR starts `test.yml`, 12 jobs (two configs, six groups), plus the labeler and first-PR workflows. `quiet` covers issues only.
   - **Fix:** Push and open the PR in `review → needs-human` only: ready when every review passed, draft when changes remain. Reviewers already read the local worktree. This deletes the `gh pr ready --undo` step, the body update on later rounds and the missing-PR case in `needs-human → build`. Let `quiet` cover PR comments too; the decision is in `decision.md` and on the dashboard.
   - **If we skip it:** Co-maintainers see half-done agent work and bot comments, and the org pays for CI on every round.

8. **`quiet` has two holes, and a quiet question to the author has no way forward** (plan L100, L250, L307-311)
   - **What this is:** With `quiet: true` the factory writes nothing to issues.
   - **Problem:** Only `comment()` and `label()` in `job` go quiet. Upstream's `SKILL.md` tells the orchestrator itself to run `gh issue comment <n> --body "<their answer>"` (L230) and `gh issue create --label factory` (L236), and Task 4 Step 4 does not change those lines. From the numpyro checkout plain `gh` targets pyro-ppl (I ran `gh issue list --limit 1` there and got upstream issue 2458). So a NEEDS-INFO answer or a "new feature" typed in chat lands on the public tracker. And since intake's question is never posted, the author cannot answer it.
   - **Fix:** In `SKILL.md`: when `quiet` is on, never call `gh` directly. Take the NEEDS-INFO answer on stdin in `job` and save it as `answer-<k>.md`, the same shape as `job feedback`; intake reads it. For a new feature, ask the user to file the issue.
   - **If we skip it:** Your chat text is posted verbatim on a public issue while the config says nothing is posted.

## Should fix

9. **A crash between "PR created" and "state saved" blocks the job** (plan L123, L248)
   - **What this is:** `gate → review` opens a PR "if none exists".
   - **Problem:** The plan drops upstream's lookup (job L432) and does not say how existence is known. If it is `job.json`, a session that dies after `gh pr create` leaves `pr: null`; the retry calls `gh pr create` again, GitHub answers that a PR already exists, and the job is stuck in `gate`.
   - **Fix:** Look it up first with `gh pr list --head <branch> --state open --json number,url`. This works across forks: with `GH_REPO=pyro-ppl/numpyro` it returned PR 1902 with `isCrossRepository: true` for a branch on your fork. One recorder test.
   - **If we skip it:** Resume, which upstream promises, fails at the one step with side effects.

10. **A feedback round fails to push when the branch moved on GitHub** (plan L126, L289)
    - **What this is:** After feedback, a fresh builder commits and the script pushes.
    - **Problem:** The script pushes without force, the builder may not push, and upstream's sync with the base lived in `cmd_merge` (job L611-612), which is deleted. If a co-maintainer clicks "Update branch" on the PR, or the builder rebases to fix a conflict, the push is refused as non-fast-forward and nothing in the plan recovers.
    - **Fix:** In `needs-human → build`, run `git pull --ff-only <push_remote> <branch>` in the worktree and refuse with a clear message if it fails. One line in the builder role: to pick up the base, merge it; never rebase or amend.
    - **If we skip it:** The first PR that someone else touches cannot take feedback.

11. **The dashboard reads reviewers as a map; the plan makes them a list** (plan L92, L121, L253)
    - **What this is:** The dashboard draws one chip per reviewer and fetches each review file.
    - **Problem:** `dashboard.html` L336 and L354 call `Object.keys(job.agents.reviewers)`. With `["code", "modeling"]` that gives `"0"` and `"1"`, so it fetches `review-0.md` and shows empty chips. Step 4 does not mention it, and the plan never states the shape of `agents.reviewers`.
    - **Fix:** State that it is a list and change those two lines to use it directly. In the same step drop `merge-checks` from `ROUND_ORDER` (L478) and `APPROVE` from the "good" pattern (L495).
    - **If we skip it:** The review column is blank for every job.

12. **In Claude Code the worktrees are outside the project, so file edits ask for permission** (plan L51, L88, L319-326)
    - **What this is:** Worktrees move from `.worktrees/` inside the repo to `~/Documents/worktrees`, your standing rule.
    - **Problem:** Claude Code approves reads and edits without asking only inside the working directory and `additionalDirectories` (permissions.md L17, L77, L698-704). Your global list has two other folders. A background subagent's prompt shows up in the main session and waits (sub-agents.md L951). An unattended run stops at the builder's first edit. omp is not affected: its subagents run with approvals off.
    - **Fix:** INSTALL adds the `worktree_root` path to `permissions.additionalDirectories` in `.claude/settings.local.json` and confirms it with one read.
    - **If we skip it:** Requirement 1 holds in Claude Code only while someone watches and clicks.

13. **Install verification cannot pass on pymc-marketing, and the sample setup command dirties the tree** (plan L271, L324)
    - **What this is:** INSTALL step 5 runs `checks.sh` "on the base branch".
    - **Problem:** pymc-marketing has `no-commit-to-branch --branch main`, a hook that always runs and fails on `main` (`.pre-commit-hooks.yaml` in your pre-commit cache: `always_run: true`). You are also on a feature branch and the installer must not switch it. Separately, `uv.lock` is tracked there, and a bare `uv sync` may rewrite it; the gate then fails every job for a dirty tree.
    - **Fix:** Verify in a throwaway detached worktree of `<base_remote>/<base_branch>` under `worktree_root`: `checks.sh` exits 0 and `git status --porcelain` is empty; then remove it. Make the template example `uv sync --frozen`.
    - **If we skip it:** The installer either gets stuck or weakens the checks to get past this step.

14. **The install prompt points at a private repo** (plan L327)
    - **What this is:** README gives a prompt that reads files from `github.com/juanitorduz/modeling-software-factory`.
    - **Problem:** `gh repo view` reports `"visibility":"PRIVATE"`. Upstream's INSTALL fetches with `curl` from `raw.githubusercontent.com` (INSTALL L7-8, L47-50), which returns 404 without a token.
    - **Fix:** INSTALL copies from a local clone, and runs `gh repo clone` first when the path is missing. No curl.
    - **If we skip it:** Install fails at step 1 in every project.

15. **Notebooks: reviewers get raw `.ipynb` diffs, and the builder may commit the paired `.py`** (plan L289, L291)
    - **What this is:** The builder edits notebooks through Jupytext; reviewers read `git diff <base>...HEAD`.
    - **Problem:** A re-run notebook diff is megabytes of output JSON and images, which fills a reviewer's context before it reaches the math. And upstream tells the builder to stage explicit paths; nothing says the new `x.py` stays out of the commit. In numpyro your paired file is local only (`git status` shows `?? notebooks/source/changepoint_detection.py`).
    - **Fix:** Two lines. All roles: read a changed notebook with `jupytext --to py:percent -o - <file>`, and leave `*.ipynb` out of the diff. Builder: commit the paired `.py` only if the repo already tracks one for that notebook.
    - **If we skip it:** The modeling review is weakest on the notebook work you do most, and stray `.py` files reach upstream PRs.

16. **The PR body ignores the repo's own PR template** (plan L289)
    - **What this is:** The builder writes `pr.md` in the shape of the `pr` skill.
    - **Problem:** That shape is Summary, Evidence, "Merge Danger", "Door" and "Blast Radius" (`skills/engineering/pr/SKILL.md`). pymc-marketing has `.github/pull_request_template.md` with a Description, a Related Issue block and a checklist that maintainers expect.
    - **Fix:** One line in the builder role: when the repo has a PR template, fill it in; use the `pr` skill's shape only when it has none.
    - **If we skip it:** Factory PRs look foreign in the repos where you most want them to blend in.

17. **`Closes #n` on a rescoped job closes an issue that is not done** (plan L123)
    - **What this is:** The script puts `Closes #<n>` first in the PR body.
    - **Problem:** Intake may accept "a smaller first slice" and mark `RESCOPED: yes` (job L312 keeps the flag). When you merge that PR, GitHub closes the issue with the rest unbuilt.
    - **Fix:** Write `Part of #<n>` when `job["intake"]["rescoped"]` is true.
    - **If we skip it:** Large issues close quietly after their first slice.

18. **The queue label is the only trust check, and the plan suggests sharing it** (plan L323)
    - **What this is:** Only labeled issues run. Upstream calls the label "the trust boundary".
    - **Problem:** That fits a private repo. On pymc-marketing and numpyro other maintainers can label too, and the plan proposes reusing a shared triage label such as `ready-for-agent`. If someone else labels an issue written by an outsider, your next run builds it and opens a PR as you.
    - **Fix:** `job create` also requires the issue to be assigned to the operator (add `assignees` to the fields `fetch_issue` asks for; one `require`). Drop the "reuse the shared label" sentence.
    - **If we skip it:** Other people decide what your machine and account build.

19. **Six planned tests would not catch the bug they are for** (plan L238-242, L265-267, L304, L306)
    - **What this is:** The checks that say the plan worked.
    - **Problem:** (a) `test_no_merge_path` searches source text, which misses `git push <remote> HEAD:master`. (b) Task 4 Step 3 passes when the review "follows the four-part format", but that format is written in the role file, so it passes with no skill loaded; omp ignores unknown `autoloadSkills` names (omp://task-agent-discovery.md) and Claude Code only writes a debug log line (sub-agents.md, "Preload skills"). (c) Every scope test uses a stub `checks.sh`, so the template's loop is never run. (d) `test_timeout_kills_process_group` needs 1 second, but the key is whole minutes. (e) `test_quiet_writes_nothing_to_issues` covers one of six transitions that comment or label. (f) `test_wrappers_match_roles` does not check frontmatter keys; Claude Code ignores an unknown key without an error (sub-agents.md L291), and upstream's check for that (INSTALL L147-149) is dropped.
    - **Fix:** (a) as in finding 1. (b) ask the spawned reviewer to quote the first sentence of the skill body. (c) one test that runs the real template with a fake `pytest` on PATH and checks its arguments, including zero calls for an empty scope. (d) name the key `checks_timeout_seconds`. (e) walk all transitions and assert no `gh issue comment` or `gh issue edit`. (f) assert each wrapper uses only keys from a fixed set per harness.
    - **If we skip it:** The suite is green while the gate loop, the skill preload or a mistyped key is broken.

20. **The `SKILL.md` rewrite is four bullets for a file with many stale lines** (plan L307-311)
    - **What this is:** The orchestrator's instructions, 247 lines upstream.
    - **Problem:** The bullets do not list the lines that must change. Upstream tells the builder to "push" in three resume prompts (L126, L140, L214), passes `Port:` (L111), resumes with `SendMessage` (L89), and says "nothing pushed, no PR" is a refusal to fix (L116). Any leftover tells the builder to push while its role says never.
    - **Fix:** Add one test: `SKILL.md`, the roles and the wrappers contain none of `route`, `approver`, `port`, `SendMessage`, `.worktrees`, `push, and`, `gh issue`.
    - **If we skip it:** The two prompt layers disagree, and which one the agent follows is luck.

21. **The Paseo section and the nightly schedule line are never run** (plan L33, L311, L327)
    - **What this is:** An "Inside Paseo" section in `SKILL.md` and a `paseo schedule create` line in README.
    - **Problem:** The schedule flags exist (`paseo schedule create --help` lists `--cron`, `--cwd`, `--no-archive-on-finish`). `subscribe_change_request` exists in the installed app (string found in `Paseo.app` 0.18.2, "requires an agent-scoped session"), but the public MCP page lists no tool for the change-request group, so its parameters are a guess. Task 6 never runs inside Paseo. A nightly unattended run is also the mode where findings 1, 6, 7 and 12 hurt most.
    - **Fix:** Drop the schedule line; it was not asked for. Keep the Paseo section only if Task 6 gains one step that runs a job inside a Paseo agent and sees a PR update arrive. Otherwise ship the Level 0 sentence and `create_workspace` with `isolation: "local"`, which is documented.
    - **If we skip it:** The answer to your Paseo question rests on instructions nobody tried.

## Nice to have

22. **Make quiet the only mode** (plan L89, L100, L250, L323)
    - **What this is:** A `quiet` switch with two behaviours.
    - **Problem:** Every target you named is public or shared, so the loud path would never run, yet it needs its own code, labels and tests. The plan tests one mode only.
    - **Fix:** Delete issue comments, the `needs_info` and `needs_human` labels, and the marker logic in `replied_since_question`. Keep the queue label.
    - **If we skip it:** About 40 lines stay that only a mode nobody runs can reach.

23. **Leftovers with no reader** (plan L93, L287, L297, L306, L328)
    - **What this is:** Small parts that nothing uses after the other changes.
    - **Problem:** `factory/checks.sh` and `factory/config.json` in `protected_paths` can never match, because the install is untracked. The PROJECT.md heading "What a human must always see" fed the approver, which is gone. The new text for `RISK: high` has no consumer once routing by risk is removed. The fallback line "load it now" doubles the preload. Updating `DESIGN.md` is rework of a 151 line file.
    - **Fix:** Drop the two entries, the heading, the extra risk text and the fallback line. Delete `DESIGN.md` and keep "what changed from upstream" in README, which GPLv3 section 5a needs anyway.
    - **If we skip it:** No harm, only more to read and keep in step.

24. **Pushed branches are never cleaned up, and job branches track the base** (plan L121, L245)
    - **What this is:** What is left behind after a merge.
    - **Problem:** Upstream deleted the remote branch in `cmd_merge` (job L628), which is removed, so `factory/*` branches pile up on your fork. `git worktree add -b ... upstream/master` also sets the job branch to track the base branch.
    - **Fix:** On `merged`, run `git push <push_remote> --delete <branch>` with `check=False`. Add `--no-track` to the worktree command.
    - **If we skip it:** A slowly growing branch list, and one less guard if `push.default` ever changes.

25. **Agents are told to read AGENTS.md in the worktree, where it may not exist** (plan L286)
    - **What this is:** The first read of every role.
    - **Problem:** In pymc-marketing the root `AGENTS.md` and `CLAUDE.md` are untracked (`git status` shows `?? AGENTS.md`, `?? CLAUDE.md`), so a fresh worktree has neither.
    - **Fix:** "In the worktree, else in the main checkout."
    - **If we skip it:** Roles depend on the harness loading the main checkout's file for them.

26. **Task 0 cannot be followed from the plan alone** (plan L221-227)
    - **What this is:** The import of upstream.
    - **Problem:** It says "the clone" without a path or command; the clone I was given sits in a temp folder. `diff -r` will also list `docs/` and `.git`.
    - **Fix:** Give the `git clone` and `git checkout f590792` commands and the exact `diff -r -x .git -x docs` line.
    - **If we skip it:** The first step starts with a guess.

27. **The smoke run may not reach the modeling reviewer or the fork path** (plan L333-336)
    - **What this is:** Task 6, the end-to-end check.
    - **Problem:** "Add a `logit` function" may be rated `SURFACES: none`, and then no `review-modeling.md` exists to check. The scratch repo has one remote, so the fork head is never tried before the first real numpyro run.
    - **Fix:** Word the issue so it must be modeling ("add a logit transform with its log-abs-det Jacobian"). Add one line that needs no second account: `GH_REPO=pyro-ppl/numpyro gh pr create --dry-run --draft --head juanitorduz:<branch> --base master --title x --body y`. I ran it; it printed `head: juanitorduz:allow-callable-svi-vectorization` and created nothing.
    - **If we skip it:** The first real test of the modeling review and of the fork layout happens in public.

Verdict: fix 1 to 8 first.

Lean: about -60 lines of script and prompt possible (22, 23, the second pytest run in 3, the PR draft and undo steps in 7), and -151 more if `DESIGN.md` is deleted instead of updated.

Not checked: no agent was spawned, so the Claude Code preload names (`ponytail:ponytail-review`, `mattpocock-skills:tdd`) and omp `autoloadSkills` are unconfirmed in practice; I did not time `test/test_distributions.py` or a pymc-marketing gate, did not see how Paseo passes `/factory run` to a provider or the parameters of `subscribe_change_request`, and did not test how Claude Code's auto mode treats edits outside the project or what `gh pr ready --undo` does on a PR that is already a draft.

## Appendix A: claims I checked and found correct

| Claim in the plan | Evidence |
|---|---|
| omp loads project skills from `.claude/skills` | omp://skills.md: `claude` provider, project roots load by default. `omp skill list` in numpyro shows `ponytail-review`, `tdd`, `pr`, `codebase-design`, `diagnosing-bugs` under bare names. |
| omp loads project agents only from `.omp/agents` | omp://task-agent-discovery.md: `.claude/agents` is "intentionally skipped". |
| omp keys `tools`, `thinking-level`, `autoloadSkills`; no `model` means the session model | Same doc, "Agent definition shape" and "Model precedence". |
| omp `task` spawns by `agent` on each item, in the background | omp://tools/task.md. Background needs `async.enabled`; otherwise the call blocks, which also works. |
| Claude Code frontmatter accepts `skills`; plugin skills are `plugin:skill` | sub-agents.md L224, L306; skills.md L168, L479. |
| `GH_REPO` steers `gh issue` and `gh pr` | `gh help environment` L14; dry run in finding 27. |
| `gh pr create --head owner:branch` from a fork | `gh pr create --help` L10; dry run. `gh pr list --head` takes the branch name only (help L24). |
| `.git/info/exclude` covers linked worktrees | `git rev-parse --git-path info/exclude` inside this worktree prints the main repo's file. numpyro's exclude file already lists `AGENTS.md`, `CLAUDE.md`, `review.md`. |
| `pre-commit run --from-ref A --to-ref B` uses the merge base | `pre_commit/git.py` L158-161: `git diff --name-only A...B`. Both repos use fixing hooks (`ruff --fix`, `head_of_apache`), so the dirty-tree rule is needed. |
| The four mattpocock skills and the four README commands exist | `skills/engineering/{codebase-design,tdd,diagnosing-bugs,pr,grill-with-docs,to-spec,to-tickets,triage}` in the installed plugin. |
| Upstream license is GPLv3 | `LICENSE` L1-2. |
| Paseo runs Claude Code and omp; adopts an existing worktree | paseo.sh/llms.txt provider list; workspaces.md L50, worktrees.md L87-94. |

## Appendix B: one job on each repo

numpyro (issues on `upstream` = pyro-ppl, push to `origin` = your fork, base `master`):

1. `job queue`, `job create`: `GH_REPO=pyro-ppl/numpyro`. Works.
2. Intake. NEEDS-INFO has no way forward under `quiet` (8).
3. `intake → spec`: worktree `~/Documents/worktrees/numpyro-001-...` from `upstream/master`. Works. In Claude Code the folder is outside the project (12).
4. Spec with `test/test_distributions.py -k "..."`. Works.
5. Build. `git commit` fires the repo's pre-commit hook, whose `ruff` hooks are `language: system`; the builder needs the environment on PATH. `gate --check`: wrong copy of the package possible (5), whole test file after the scoped run (3), shell limit (6).
6. `gate → review`: push to the fork, draft PR on pyro-ppl with head `juanitorduz:factory/001-...`. Correct target, too early (7). A crash here blocks the job (9).
7. Review by `code` and `modeling`. Notebook diffs are unreadable (15).
8. `needs-human`, READY: PR marked ready, public comment (7). An agent can still merge or push to the fork's `master` (1).
9. You merge on GitHub. The next `job queue` sets `merged` and removes the worktree. The branch stays on the fork (24).
10. Feedback instead of merge: push refused if the branch moved (10).

pymc-marketing (`origin` = pymc-labs for both, eight remotes, base `main`):

1. `job queue`: `GH_REPO` pins pymc-labs. Works. Anyone with triage rights can queue work (18).
2. Roles look for a root `AGENTS.md` that is untracked (25).
3. Build. The hook in `.git/hooks/pre-commit` uses the main checkout's `.venv` and works from a worktree. `uv sync` can rewrite the tracked `uv.lock` (13). No test file touched means the full suite (3).
4. `gate → review`: the script pushes a branch into the org repo. A new workflow file runs there (2). The draft PR starts 12 CI jobs per round (7). The body does not match the repo template (16).
5. `needs-human`, READY: `gh pr merge --auto` is pre-approved in your settings (1).
6. Install itself: verification on `main` fails on `no-commit-to-branch` (13); the template repo is private (14).

## Appendix C: lean pass

| Added or removed by the plan | Verdict | Reason |
|---|---|---|
| `quiet` | Keep, as the only mode | Public and shared repos need it. Close the holes (7, 8), drop the switch (22). |
| Script-owned push and PR | Keep, move to the end | It gets the fork head right in code, and it is what lets agents be denied `git push` and `gh` (1). One place instead of three (7). |
| `.github/*` and `.pre-commit-config.yaml` protected | Keep | pymc-marketing pushes into the org repo; the gate runs the worktree's pre-commit config. Fix added files (2). |
| `factory/*` in `protected_paths` | Drop | Never matches an untracked install (23). |
| `factory/PROJECT.md` | Keep, four headings | No tracked file may be edited, and numpyro's `AGENTS.md` belongs to upstream. |
| `base_remote`, `push_remote` | Keep | numpyro cannot work without them. |
| `worktree_root` | Keep | Your standing rule. |
| Checks timeout | Keep | One hung sampler blocks the queue at `concurrency: 1`. Fix the unit and the kill (6, 19d). |
| Local-only install through `.git/info/exclude` | Keep | GPLv3 files stay out of Apache-2.0 repos, and you already work this way in numpyro. |
| Removing the approver | Keep | With no merge, its choice decides nothing. |
| Removing per-risk model routing | Keep | omp refuses a per-call model by default (`task.perCallModel: off`). Then leave the RISK text alone (23). |
| Folding `route` into `job` | Keep | Removes 51 lines and one command. |
| Twelve wrappers plus shared role files | Keep | `tools` and `model` mean different things in each harness, so one file cannot serve both. |
| Fresh builder each round | Keep | Removes a harness-specific resume path. |
| Second pytest run | Drop | Finding 3. |
| Draft, ready, undo and body-update steps | Shrink to one push and create | Finding 7. |
| Paseo section, nightly schedule line | Cut to what is tested | Finding 21. |
| `DESIGN.md` update | Drop | Finding 23. |

Cut or deferred, but needed by the request: a hard block on merging for agents (1), permission for worktrees outside the repo in Claude Code (12), a gate that survives shell limits in both harnesses (6), notebook reading for reviewers (15). The items under "Not doing" are fine to defer.

Steps with more than one reasonable reading: the shape of `agents.reviewers` (11); where `pr.md` lives and what happens when it is missing; how "PR exists" is decided (9); what counts as a "test file the branch touched" (3); how the import assertion is made (5); whether untracked files count as a dirty tree (13); the timeout unit (19d); which `SKILL.md` lines change (20); who may answer in `replied_since_question` when nothing was posted (8).

## Requirement coverage

| Requirement | Delivered | Gap |
|---|---|---|
| 1. Works with Claude Code and Oh My Pi | Partly | Gate killed by shell limits, worst in omp (6). Edit prompts in Claude Code (12). Skill preload check proves nothing (19b). Stale orchestrator lines (20). |
| 2. No UX or UI reviewers; dashboard question | Yes | Answered at plan L32. The dashboard edit misses the reviewer list (11). |
| 3. Modeling reviewer | Yes | Checklist at L291-296 covers math, statistics, causal inference and exposition. Weak on notebooks (15); smoke run may skip it (27). |
| 4. Never merge; always end with a PR | Partly | Scripts: yes. Agents: prompt only, and your settings pre-approve `gh pr*` (1). Unreviewed workflow files reach the org repo (2). By design, a job that is blocked or never passes the gate ends with no PR; say so in README. |
| 5. Lint, pre-commit, scoped tests, never the full suite | Partly | Full suite or whole file through the second run (3) or a loose scope line (4). No tests at all through `none:` (4). Wrong copy tested (5). |
| 6. Reviewers use ponytail | Yes | Preloaded in both harnesses and written into the review contract. A failed preload goes unnoticed (19b). |
| 7. Rely on mattpocock skills | Yes | `codebase-design`, `tdd`, `diagnosing-bugs`, `pr` preloaded; four more in README. The `pr` shape clashes with repo templates (16). |
| 8. Same license | Yes | `LICENSE` copied byte for byte, change notice in README, nothing committed into Apache-2.0 repos. |
| 9. Paseo integration | Partly | Question answered; Level 0 is sound. Level 1 and the schedule are untested (21). |
| Rule: worktrees in `~/Documents/worktrees` | Yes | L51, L251. Needs the Claude Code permission entry (12). |
| Rule: notebooks through Jupytext | Partly | Builder only. Reviewers read raw `.ipynb`; the paired `.py` may be committed (15). |
| Rule: no AI-sounding prose | Yes | Global constraint at L54. PR comments are fixed script text, and go away with finding 7. |
