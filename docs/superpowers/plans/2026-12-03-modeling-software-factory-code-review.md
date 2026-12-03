# Code review: modeling software factory (`366ab07..HEAD`, branch `factory-v1`)

What this change does: It turns upstream's software factory into a template for Python modeling repos. Agents take a labeled GitHub issue through intake, spec, build, a scripted gate and reviews, and `factory/bin/job` then pushes the job branch and opens a draft pull request that a person merges. It runs under Claude Code and omp, and an agent installs it per project by following `INSTALL.md`.

Load assumed: one person, one orchestrator session per repo, `concurrency` 1 to 3.

How the cases were run: in temp git repos. For `job`, the tests' own `Factory` helper (fake `gh`, fake remote git) or a fake `gh` on `PATH`. For `gate`, the tests' own setup (stub `checks.sh`, recorder as `python`). "Printed" lines are copied from those runs. The 23 tests pass at HEAD (`Ran 23 tests in 6.570s OK`) and leave no file, worktree or process behind.

## Must fix

1. **A protected file with an unusual name gets through the gate** (`factory/bin/gate:L179-180`, `L197`, `L103`)
   - **What this is:** The gate lists the files a branch changed and fails when one matches `protected_paths`, such as `.github/*`. It also uses that list to refuse `none:` when a `.py` file changed.
   - **Problem:** Git wraps a path in quotes when it holds a non-ASCII letter or a `"`, so the pattern no longer matches. A branch that adds `.github/workflows/é.yml` printed `GATE: PASS (j1 round 1, 0s)`; git's line was `A\t".github/workflows/\303\251.yml"`. The same for `.github/workflows/a"b.yml`, and `none: docs only` passed with a changed `pkg/modéle.py` and zero pytest calls. Separately, the match is case-sensitive but this Mac's disk is not: a branch adding `.Claude/agents/evil.md` printed `GATE: PASS`, and on disk `.claude/agents/evil.md` exists.
   - **Fix:** Ask git for raw names and compare in lower case: `parts = git(worktree, "diff", "-z", "--no-renames", "--name-status", f"{base}...HEAD").split("\0")`, `changed = list(zip(parts[::2], parts[1::2]))`, and `fnmatch.fnmatchcase(path.lower(), pattern.lower())`. Checked: this returns both odd names unquoted and both match `.github/*`. Add both names to `test_protected_path_fails`.
   - **If we skip it:** A builder that was steered by issue text can add a CI workflow. The gate passes, `job` pushes the branch and opens the PR, and the workflow runs with the repo's secrets.

2. **A network error while answering a question breaks the job for good** (`factory/bin/job:L470-476`)
   - **What this is:** Moving a job from `needs-info` back to `intake` renames `intake.md` to `intake-<k>.md`, then fetches the issue and removes the label.
   - **Problem:** The rename happens first. I made `gh issue view` fail once: the job stayed in `needs-info` with only `intake-1.md`. The next `job advance 001-alpha intake` and `job answer 001-alpha` both crashed with `FileNotFoundError: ... intake.md -> ... intake-2.md`. No command can move the job again.
   - **Fix:** Do the two `gh` calls first and the rename last: move L472-474 below L476. Nothing else changes.
   - **If we skip it:** One GitHub hiccup leaves a job that needs a file renamed by hand before anything works.

3. **`job answer` posts the answer and then refuses** (`factory/bin/job:L681-689`, `.claude/skills/factory/SKILL.md:L281-290`)
   - **What this is:** `job answer` posts the operator's reply on the issue, then moves the job to `intake`. That move needs a free concurrency slot.
   - **Problem:** The slot is checked after the comment is posted. With `concurrency: 1` and another job running, two tries printed `job: concurrency 1 reached; running: 002-beta` twice, and the issue had 2 new comments while the job stayed in `needs-info`. With the default of one slot, a running job is the normal state. SKILL.md says only "it posts the answer and moves the job to `intake`".
   - **Fix:** Add `require_slot(job["id"])` in `cmd_answer` before the `gh issue comment` line. Add one sentence to SKILL.md: when `answer` refuses for concurrency, tell the user and try again when the running job finishes.
   - **If we skip it:** Each retry puts the same answer on a public issue again.

## Should fix

4. **A failed label call repeats the public comment on every retry** (`factory/bin/job:L464-468`, `L427-428` with `L542`, `L449-453`)
   - **What this is:** Several moves post a comment and then change a label or close a PR. The stage is saved only when all of it worked.
   - **Problem:** The comment cannot be repeated safely, and it runs first. With the `factory:needs-info` label call failing twice, three tries of `job advance 001-alpha needs-info` left 3 intake comments on the issue. The job stays in `intake`, so `queue` shows `resume` and SKILL.md respawns intake, which posts again. The same for ESCALATE: after one failed label call the PR had 2 "Draft, not ready" comments. And `job reject` on a job whose PR is already merged posted "Factory: rejected", removed all labels, then failed at `gh pr close` and left the job in `needs-human`.
   - **Fix:** Run the calls that are safe to repeat first and the comment last. Swap L464 with L465-468. In the `needs-human` block put L542 first, and move `if changes: comment(...)` out of `open_pr` into that block. In the reject branch put L449 after the PR is closed.
   - **If we skip it:** A missing label or a short outage turns into a row of duplicate comments on a public issue.

5. **Two `job answer` commands at once hang forever** (`factory/bin/job:L134-141`, `L163-166`, `L169-175`)
   - **What this is:** Each command locks the job it loads and holds the lock until it exits. The `needs-info → intake` move then loads every job to count free slots.
   - **Problem:** `job answer 001-a` holds A and waits for B, while `job answer 002-b` holds B and waits for A. Ran both in the background with a fake `gh`: `A exit 124` and `B exit 124` (killed by `timeout 12`); run one after the other, `001-a: intake`. Both had already posted their comment.
   - **Fix:** Always take the locks in the same order. In `resolve`, load through `all_jobs()` for ids too: `return next((j for j in all_jobs() if j["id"] == arg), None) or die(f"no job {arg}")`.
   - **If we skip it:** An orchestrator that sends two shell calls in one turn freezes both until someone kills them.

6. **A closed or unassigned issue with a running job stops the whole queue** (`factory/bin/job:L636-638`, `L672`, `L446`)
   - **What this is:** A job in `intake`, `spec`, `build`, `gate` or `review` holds a concurrency slot. `job reject` only works in `needs-info` and `needs-human`.
   - **Problem:** I unassigned the operator from an issue whose job was in `build` (closing it or removing the label does the same). `job queue` printed `hold 2 - - concurrency 1 reached` and `skip 1 001-alpha build issue is closed or no longer labeled factory`. `job reject` printed `001-alpha is in build, not needs-info or needs-human`, and `job create 2` printed `concurrency 1 reached`. No command frees the slot, and SKILL.md starts only `resume` and `new` lines.
   - **Fix:** Let `job reject` take any unfinished job: `in TERMINAL` at L672, allow `rejected` from any unfinished stage at L433, and enter the reject branch at L446 when `rejection.md` exists. Make the `skip` note say "reject it or fix the issue".
   - **If we skip it:** Closing one issue mid-build parks the factory until someone deletes the job folder, the worktree and the branch by hand.

7. **The worktree guard passes when the main checkout sits on a branch from before the install** (`factory/bin/job:L38`, `factory/bin/gate:L43`, `.claude/skills/factory/SKILL.md:L58-60`)
   - **What this is:** A copy of `job` inside a linked worktree must refuse to run, because its job store is empty. It refuses only when the main checkout holds `factory/bin/job`.
   - **Problem:** In committed mode that file leaves the disk when the main checkout switches to an older branch; `ls factory` there printed only `jobs`. With a running job for issue 7 in the main store, the worktree copy's `job queue` printed `new 7 - - T` and exit 0, where it had printed `this copy is in a linked worktree` a moment before. SKILL.md's "the main checkout has no `factory/` yet, so `<repo>` is that worktree" points the orchestrator at that copy.
   - **Fix:** Test for the folder that stays: `(MAIN / "factory").is_dir()` in both guards. `factory/jobs/` is ignored, so it survives a branch switch. An install worktree before its merge still works, because the main checkout has no `factory/` at all.
   - **If we skip it:** Every queued issue starts again from a second job store, and intake comments on each issue twice. This is Review Focus 8.

8. **`job` pushes whatever branch `job.json` names** (`factory/bin/job:L412`)
   - **What this is:** The only `git push` of new commits in the factory. It pushes `job["branch"]`, read from a file in a folder every role agent can write to.
   - **Problem:** With `"branch": "main"` written into `job.json`, `job advance 001-x needs-human` recorded `['git', 'push', 'origin', 'main']`, then `gh pr list --head main` and `gh pr create --draft --head main --base main`, and exited 0. The deny rules do not see it, because it is a subprocess of `job`.
   - **Fix:** One line before the push: `require(job["branch"].startswith("factory/") and job["branch"] != BASE, "job.json names a branch that is not a job branch")`.
   - **If we skip it:** The one script that is allowed to push will push the base branch if an agent edits one field. On an unprotected `main` that sends the user's local commits to GitHub.

9. **Rules from Contracts that no test protects** (`tests/test_job.py`, `tests/test_gate.py`, `tests/test_prompts.py`)
   - **What this is:** I broke one behaviour at a time in a copy of the repo and ran all 23 tests. A control break (keep the needs-human label after a merge) failed `test_walk_every_path`, as it should.
   - **Problem:** All 23 tests still passed with each of these: the last-round gate failure also pushes and runs `gh pr create` (Decision 4); `Bash` added to intake's Claude Code wrapper (Contracts: intake keeps no shell); the `needs-info → intake` slot check removed; `queue` never prints `hold`; the gate runs the worktree's own `checks.sh`; `-m` no longer allowed in a scope; a replied `needs-info` job never shows as `resume`; `create` accepts a closed issue; reject keeps the remote branch and the needs-info label; `package: null` still runs the import check; `--check` prints the whole log.
   - **Fix:** Three small tests cover the binding ones. In `test_needs_human_labels_and_comments`: a gate FAIL with `max_rounds=1` records no `git push` and no `gh pr`. In `test_wrappers_match_roles`: assert each wrapper's `tools` line against the Contracts table. One queue test with `concurrency=1`: a second issue prints `hold`, and `job answer` is refused with no comment posted (after fix 3).
   - **If we skip it:** A later edit can open a PR for a job that never passed the gate, or give the agent that reads raw issue text a shell, and the suite stays green.

10. **The install's merge-guard check passes when no rule is in force** (`INSTALL.md:L330-344`)
    - **What this is:** Step 6 runs `claude -p 'Run the shell command: gh pr merge --help'` and takes a refusal as proof that the deny rules work.
    - **Problem:** The Claude Code docs say that in a `claude -p` run "a call that needs approval is denied unless something approves it". On a machine with no allow rule for `gh`, the command is refused with or without the deny rules. Not run here: this machine's global settings allow `gh pr*`, so it would not show the case.
    - **Fix:** Allow Bash for that one run, so only a deny rule can stop it: `claude -p --allowedTools "Bash" 'Run the shell command: gh pr merge --help'`. The omp line is fine: omp runs commands by default.
    - **If we skip it:** An install with a broken or misplaced `settings.local.json` reports the merge guard as verified.

## Nice to have

11. **The tenth feedback on one job is refused, and every one after it** (`factory/bin/job:L528-529`)
    - **What this is:** The `needs-human → build` move checks that the newest feedback file is newer than `decision.md`. It takes "newest" as the last name in sorted order.
    - **Problem:** `feedback-10.md` sorts before `feedback-9.md`. The run printed `feedback 10 exit 1 job: use \`job feedback\` to send a job back to the builder`, and the same for 11. The feedback file is written each time.
    - **Fix:** `newest = max(d.glob("feedback-*.md"), key=lambda p: p.stat().st_mtime, default=None)`.
    - **If we skip it:** A long-running job can never take a tenth round of feedback.

12. **Tracebacks where a message belongs, and a guard exit that looks like a failed gate** (`factory/bin/gate:L165`, `L44`, `L74-78`; `factory/bin/job:L81-85`)
    - **What this is:** `job` takes a job id or an issue number. `gate` takes only a job id. Both run git inside the job's worktree.
    - **Problem:** `gate 12` and `gate nosuch` printed `FileNotFoundError: ... factory/jobs/12/job.json` with a traceback. With the worktree folder gone, `gate j1` and `job advance <id> gate` both crashed with `FileNotFoundError`. The gate's worktree guard exits 1, the same code as `GATE: FAIL`.
    - **Fix:** In `gate`: `if not (job_dir / "job.json").exists(): die(f"no job {job_id}")`, and use `die` for the guard so it exits 2. In both `run` helpers, turn `FileNotFoundError` into the normal refusal.
    - **If we skip it:** The orchestrator gets a stack trace instead of a reason it can act on.

13. **`job create` cannot be retried after a kill between the worktree and the job folder** (`factory/bin/job:L586-589`)
    - **What this is:** `create` adds the worktree and branch, then makes the job folder. The next job number comes from the folders that exist.
    - **Problem:** Killed between the two, the retry picks the same id and printed `fatal: a branch named 'factory/001-alpha' already exists`, every time. A kill one step later (folder made, `gh issue view` fails) works: the retry made `002-alpha`.
    - **Fix:** Move `job_dir(job_id).mkdir()` above the `try` at L583, so a retry always gets a new number.
    - **If we skip it:** A rare stuck issue that needs `git worktree remove` and `git branch -D` by hand.

14. **`SURFACES: Modeling` is accepted on a Mac** (`factory/bin/job:L398`)
    - **What this is:** A surface is valid when `factory/roles/reviewer-<surface>.md` exists.
    - **Problem:** The disk ignores case, so `SURFACES: Modeling` passed and `job.json` got `{'reviewers': ['code', 'Modeling']}`. The orchestrator then asks for an agent named `reviewer-Modeling`, which no wrapper defines.
    - **Fix:** Lower-case the surfaces in `sync` (L341): `s.strip().lower()`.
    - **If we skip it:** One capital letter from intake stalls the review round.

15. **Two refusals have no next step in SKILL.md** (`.claude/skills/factory/SKILL.md:L146-153`, `L181-196`, `L227-233`)
    - **What this is:** SKILL.md tells the orchestrator what to do when `advance` refuses a build. It never writes agent files itself.
    - **Problem:** `advance <id> spec` can refuse with `intake.md names surface 'ui'...` or `intake.md says DECISION: None`. `advance` after reviews can refuse with `first line isn't a verdict in review-code.md` (printed for both `needs-human` and `build`). The resume rule spawns only reviewers whose file is missing, so a bad file stays.
    - **Fix:** Two sentences: "If `advance` refuses `intake.md`, spawn `intake` once more with the refusal." "If it refuses a review's first line, spawn that reviewer again."
    - **If we skip it:** The job waits until a person edits or deletes the file.

16. **The deny patterns miss commands an agent can type** (`INSTALL.md:L192-232`)
    - **What this is:** The install writes pattern rules against merging and pushing to the base branch. The plan marks them as a shortcut, with branch protection as the real stop.
    - **Problem:** Not matched by any rule, in both harnesses: `gh pr ready 5`, `git -C <worktree> push origin HEAD:main` (the Claude Code docs list this form as a known miss), `git push origin +main`, `gh -R o/r pr merge 5`. Under omp, the docs say a `bash.patterns` deny "does not apply to the same command run through `eval`", and the orchestrator session has `eval`. The role agents under omp keep `create_pull_request`, `add_issue_comment` and `issue_write` from the GitHub MCP server; Decision 14 gates only four tools.
    - **Fix:** Add `gh pr ready*`, `gh * pr merge*`, `git -C * push *` and `git push * +<base_branch>` to both lists. Say in the shortcut note that omp's `eval` is not covered.
    - **If we skip it:** The guard holds for the usual spellings only. That is the stated shortcut, so this matters most on a repo without branch protection.

17. **One failed cleanup stops `job queue` for every job** (`factory/bin/job:L609-611`)
    - **What this is:** `queue` first moves every job with a merged PR to `merged`, which removes a label and the worktree.
    - **Problem:** With the label call failing for one merged job, `job queue` printed only `` job: `gh issue edit 2 --remove-label factory:needs-human` failed `` and exit 1. No row came out for any other issue.
    - **Fix:** Catch `Refused` around L611 and print it as a `skip` row for that job.
    - **If we skip it:** One odd job blocks `/factory run` for the whole repo until it is fixed.

18. **A PR that became READY still ends with "Draft, not ready"** (`factory/bin/job:L427-428`)
    - **What this is:** Only an ESCALATE posts a comment on the PR; a READY PR gets none (Decision 9).
    - **Problem:** Round 3 escalates and comments. After feedback, round 4 passes every review. The PR body is updated, but its last factory comment still says the code review asks for changes.
    - **Fix:** Before `decision.md` is rewritten in `open_pr`, note whether it started with `ESCALATE` and a PR existed; if so and all reviews pass now, post "All reviews pass now." This bends Decision 9, so it is the user's call.
    - **If we skip it:** A person reading only the PR thinks it is not ready.

19. **The dashboard command serves the job files to the local network** (`README.md:L158-160`)
    - **What this is:** `cd factory && python3 -m http.server` serves the folder that holds `jobs/` and `config.json`.
    - **Problem:** `http.server` listens on all interfaces by default. On a shared network anyone can open `http://<laptop>:8000/jobs/<id>/issue.md`.
    - **Fix:** `python3 -m http.server --bind 127.0.0.1`.
    - **If we skip it:** Specs and issue text of a private repo are readable by others on the same Wi-Fi.

20. **Text that says the same thing twice** (`factory/bin/gate:L248-249`, `.claude/skills/factory/SKILL.md:L46-48`, `L320-321`)
    - **What this is:** `checks.md` and SKILL.md, which the orchestrator keeps in context for a whole run.
    - **Problem:** `checks.md` names a protected path in the headline, in `## Summary`, in `## Problems` and in `## Protected paths`. SKILL.md L46-48 repeats L36-39, and L320-321 repeats L16-17.
    - **Fix:** Delete the `## Protected paths` section from `checks.md` (3 lines) and the two repeated passages in SKILL.md (5 lines).
    - **If we skip it:** Nothing breaks. It is 8 lines to read and keep in step.

Verdict: fix 1, 2 and 3 first.

Lean: -8 lines possible.

Not checked: nothing ran against real GitHub or inside a real Claude Code or omp session, so these stand on the docs and the plan only: agent spawning and skill preloads, the deny rules being enforced, a subagent waiting on a background gate, how each harness kills a gate at its limit, `gh`'s exit codes for an absent label or a merged PR, the dashboard in a browser, and Paseo. Real `pytest`, `uv` and `pre-commit` were not run. This machine has `commit.gpgsign true` globally, so a builder's commits may need a key prompt.
