# 17. Running a whole goal: from the approved plan to a verified result

Once a goal's plan is approved you can run **the whole goal** with one start. The goal run starts the phases for you, one at a time, in the order their dependencies allow. Each phase is run the way [chapter 16](16-phase-runner.md) describes (an ordinary Task in the existing workflow engine, the role and provider snapshots saved with the plan, the Review Gate, the host test, the Delivery PM's repair loop). When a phase passes, the goal run writes down what happened, hands the next phase what it needs, and starts it. When every phase has passed, the **whole-project test result is verified** before the goal is called done.

Select **Start execution** on the goal page. Phase roles can use any combination of Codex, Claude Code and ChatGPT. When a ChatGPT role is ready, **Execution progress** shows its handoff prompt. Paste the prompt into a ChatGPT conversation with the MemoWagon connection selected. The goal continues when ChatGPT submits its result. Time spent waiting for a handoff is excluded from the run’s time limit.

If all phase roles use local CLI tools, you can also start with `memowagon goal run GOAL-0001 [--wait]`. [繁體中文](../ch/17-goal-run.md)

## ChatGPT roles and full auto

MemoWagon cannot send messages into a ChatGPT conversation, so every step a ChatGPT role plays needs you to copy its prompt and paste it. The only way to run without pasting is to have those roles played by Codex or Claude Code on this computer.

While a goal that uses ChatGPT is running, or waiting at a ChatGPT step, the page offers **Full auto with Codex**, **Full auto with Claude Code** and, when both are installed, **Full auto (mix Codex and Claude Code)**. One dialog asks:

- **Apply to**: *Only this stage* changes the open stage's team; later stages still use ChatGPT and you can switch again then. *All remaining stages* changes every stage that has not passed, switches off the optional stop after each passed stage, and cannot be taken back.
- **Tool, model and thinking level**: one choice for all the roles that switch, or, in the mix, one for each role (it starts with the building roles on Codex and the reviewing roles on Claude Code). Left on Default, the tool's own settings apply. Roles already run by a local tool keep their own.

It uses that tool's quota. The run still stops for a failure, for files only you can check, and for criteria only a person can accept; a goal that writes documents therefore still asks you to accept each stage. Every switch is written to the goal's history with the settings the run was started with. It is a console action, not a ChatGPT tool.

**Tries per stage.** The default has no fixed limit. An explicitly configured limit still applies.

**Unfinished work.** The developer continues when no decision is required and the files show progress. Repeating an earlier file state stops the loop.

**When the analyst asks before planning.** The card shows the analyst's questions. Answer them, and the analyst redoes the analysis with your words; or choose **Go on without answering**, and the approved stage is designed and built without them: what has no approved answer stays blocked and is listed as a risk.

**A listed test is always run.** A stage with any `host_test` criterion runs the project's test command whatever team does it, and a failing test stops it. A document stage with none runs no code test, and the acceptance text says so. Stages that passed under an earlier version are not tested again by themselves.

**Usage and limits.** Under the goal's card the page shows what the goal's AI steps have used so far (tokens read, how many from cache, tokens written), taken from each step's record, and the limits of the tools it runs on as they last reported them. ChatGPT steps report no figure, and no tool says how many tokens a plan has left. See the Chat page's notes on where the limit figures come from.

**A tool that is signed out.** When a step did not run because Codex or Claude Code says its sign-in expired, the stop card, and the task page of that step, say so instead of showing the tool's own error. The green button is **Go to sign in** (the Settings page) while the tool is signed out; the page checks by itself every few seconds and, once it is signed in, the button becomes the one that does the failed step again (on the goal page, **Do the step again**; on a task, **Redo the … step**). Only that step runs again, and the files it already changed stay as they are. The page cannot sign you in: that happens on the Settings page or with `claude auth login` / `codex login`. The usual "in plain words" rewrite is not asked for here, because it would use the tool that is signed out.

**Is it really running?** While an AI step works in the background, its card shows a line checked against the computer, not the record: whether the background process still holds its lock, whether the AI tool's own process (recorded when it started, matched by its start time) is still there, how long it has run, how much processor time it has used and when this was last checked. The line is looked at again every few seconds, so a time that keeps moving shows it is being checked. When nothing is there any more it says so, in red, and the console's watchdog deals with it as described next. Waiting for ChatGPT shows no such line: nothing runs on this computer then.

**A step whose process died.** While the console runs, it notices an AI step that still reads as running although its process is gone. If it cannot have changed anything (a read-only step, or a developer whose files are exactly as before), it is started once more. If it dies again, or files may have changed, it is closed as interrupted and the stage waits for you. Only steps started in the last six hours are picked up this way; `memowagon goal run-recover` deals with older ones. What each step's process printed when it failed is kept in `logs/<execution id>.log` under the MemoWagon home.

**In plain words.** When a stage waits for you with words from the team (what is missing, why it stopped), the page asks your AI tool, in one extra read-only call at its lowest thinking level, to say it again for someone who is not a programmer: one line on what is going on, then each problem with what it means and what to do. The original is folded beneath so you can check it. It is a reading aid: nothing is decided from it. Each text is rewritten once; it is not done for a ChatGPT-only setup with neither Codex nor Claude Code installed.

**When the test itself is wrong.** The team does not ask before correcting it. It first decides what is wrong: faulty code is fixed and the tests are left alone; a wrong test (invalid input, a wrong expectation, or something this machine cannot do) is corrected, and may be limited to the platform that can run it. It may not delete a test or weaken a check merely to pass, and test configuration and CI files stay protected. Because nothing stops to ask, the host records which test files differ from what they were when the test first did not pass, and a stage that then passes shows them on a card (**Check the tests**) for you to look at. Tests written inside source files are not seen by that comparison.

**When you fixed the cause yourself.** If a stage stopped on a host test and you then resume it, the host runs the test again first when the files changed since it failed, or when the test could not run at all. If it passes, the stage goes on to its review without another developer step and without using a try. If it still does not pass, the Delivery PM reads the new output. With no file changed after a real failure, resuming sends your note to the Delivery PM as before.

**What holds a stage and what does not.** A reviewer tags `[env]` what cannot be fixed or checked from this machine (another system, company network, account, permission, a tool that cannot be installed). Such a finding never holds the stage, however urgent. Everything else is sent back to be fixed, within the tries per stage; then the run asks you. A reviewer's objection is never passed over by itself. The goal page lists what is open in small cards beside the stage, most urgent first (4 highest): red needs a fix, orange is the environment's. The tag is the reviewer's own judgment, so read the orange cards too. Cards can be dragged (or added) into the box beside them; for each you choose to let the AI solve it or write how, then **Solve these** sends them all at once: a stopped stage redoes the work with them, and with no stage to send back a revised plan is asked for, which you approve. A developer's own list of what is missing shows as cards too.

**Pass now, solve later.** **Pass the current problems for now** in the box lets a stopped stage go on and moves its problems to **Problems to be solved later**, reached from the Tasks page. It is a console action only, and never passes a failed host test. Each project's Tasks page shows its own count on that button and opens only that project's cards (the address `#/backlog` lists every project); drag some into the box and send them to create a new task (you plan and approve it as usual), or mark a card as not needing work.

**A test that fails because of this computer.** For a missing tool or package, the stopped card offers **It is this computer's problem: skip this test** (console only). The stage is reviewed as usual and you accept it yourself; the final whole-goal check also asks you instead of passing. In the same goal exactly that failure is not asked about again; a different one still stops. What you skipped is listed under Problems to be solved later.

**After sending.** While the work runs, sent cards are listed under **Being worked on now**, with nothing to drag or press; once it stops and they are not yet checked they are under **Worked on, waiting to be checked**, where they can be sent again.

**Cards are simply done.** A card sent while a stage waits for your acceptance goes straight back to that stage's developer; review and tests run as usual and it returns to you to accept. No new plan, nothing to approve again. A new plan is only needed once the stage has passed for good. When the PM writes a plan whose form is refused, MemoWagon hands it back with the reason by itself (twice at most).

**A new plan that failed.** When cards needed a revised plan and the PM could not write one, they are marked **The last send did not go through** and your answer is kept: press **Send it again as it was** on the top card, or add a card back to the box and its answer returns.

**Your own cards.** When you find a problem that is not listed, press **＋ Write a card of my own** among the open issues and give it a text and an urgency. The card goes straight into the box; **Solve these** sends it to the AI like any other card, and it is listed as solved once the stage it was sent to passes. A card written by mistake can be deleted. While the work is running you can write cards and send them when it stops; once the whole work is over, a new card is kept under “Problems to be solved later”. Only you can write cards, in the console.

**Accept it, no fix needed.** Every card except a failed host test has this button. Example: you decide the old library's `eval` risk stays as it is. After you accept, every later step is told it is settled, a reviewer objecting only to accepted items does not hold the work, and a stage stopped only for that goes on at once. AI tools reword things, so they are told to cite the item's code; a reworded mention without it appears as a new card, which you can accept too. Accepted items sit under “You accepted” and can be taken back (from the next step on). Only you can do this, in the console.

**Solved problems are kept.** Under the open ones, **Solved** (closed until opened) lists what shows as solved and how: a reviewer sent the work back and later passed it, you sent the item and its stage passed, or a task finished it. A chat's report is marked not verified. Nothing is called solved only because it stopped being mentioned. A reviewer's list can contain its minor remarks, and the same point worded twice appears twice.

**Changing which AI does the work.** A live run offers **Change AI tool** at any time, also while a role is working (that step finishes with the old tool): each role can move to ChatGPT, Codex or Claude Code, with a model and thinking level, as often as you need. It applies from the next step on; what the run stopped for stays and still has to be answered. Only you can do this, from the console, and each change is written to the history. The Delivery PM can be changed in the same dialog. With ChatGPT it does no analysis (this program cannot call ChatGPT): the reviewer's findings and the test output go straight to the writing role. When a stage stops because an AI tool failed, for example its usage ran out, the page says so, shows what the tool reported, and offers **Change AI tool**. Saving a tool only saves it: nothing runs until you press the next step yourself. The dialog shows what each role runs on now, and a choice is also saved as the project's team setting for new work (custom roles keep their own definition).

**What "Default" means.** MemoWagon runs Codex and Claude Code without your settings files, so when nothing is chosen it passes the model and thinking level the console shows as Default (from `~/.codex/config.toml` and `~/.claude/settings.json`; if a file does not say, the tool's built-in default applies). A Codex model that belongs to another model provider is not passed. Every phase step is also told that the computer it runs on is the reference: what only another operating system can check is listed as unverified and does not hold the work up.

**Unfinished work.** A developer on Codex or Claude Code that ends its turn unfinished and asks nothing is sent on automatically, once, and not again if it changed no file. Then the run stops and asks you. A step done in ChatGPT is never repeated by itself.

**A stage too big to finish.** When a developer stops making progress, MemoWagon asks the planner to replace that stage with 2 to 5 small ones, one deliverable each, keeping every output and acceptance criterion. That ends the stuck stage; files already written stay, and what you had decided in it reaches the new stages. Nothing continues until you approve the draft, and approving it carries the run on. A small stage made this way is not split again by itself: the console then offers to test and review what is done, split it again, change the tool, or answer. The planner can still keep a stage too large; read the draft before approving.

**Before you accept a stage** the card shows what the approved plan said it delivers, how it was checked, what is yours to judge and what the last reviewer lists as unverified.

## Who keeps it moving (read this before calling it "autonomous")

It is **event driven, not a resident daemon**. Every change wakes a short `ccc_mcp.goal_run_worker` process: an execution ended, a phase changed state, a person acted. The worker takes the goal run's file lock, reads the saved state, makes the next decision, acts, looks again if it was woken meanwhile (or if its own step made a further step possible), and exits.

* **Closing the browser changes nothing.** The chain does not run through the browser. Opening the page again shows the same saved state.
* **One supervisor per goal run.** A second worker finds the lock held and leaves; the wake it carried is noticed by the first before it lets go.
* **If every process dies** (a reboot, `kill -9`), nothing wakes the run by itself. It continues when the web console starts or its watchdog (every 20 seconds) sees the run quiet for 60 seconds, or when you run `memowagon goal run-recover`. Until then the goal run waits in SQLite and says it is *stalled*. The watchdog only wakes; it never answers a question that is a person's.
* **A crash between "phase 1 passed" and "phase 2 created" loses nothing and repeats nothing.** Writing the passed phase down, creating the next phase's run and its Task are each safe to repeat: the next look does what is missing, and a phase can have only one run and one Task.
* **An orphan that cannot be proven gone stops the goal** instead of being redispatched. This reuses the Stage 0/B rules: a host test or a provider CLI left behind by a killed process is stopped only when it is provably the recorded one; otherwise the run waits for a person.

## What has to be true first

Before starting, the console checks approval for the exact plan version and hash, project write access, a Git baseline and an explicit test command. Each phase must use a step workflow with a developer step. Use the goal page to start with ChatGPT roles. The Delivery PM runs on a local CLI for planning and repairs. Only one goal runs in a project at a time (they share the files), and a phase cannot be started by hand while a goal run owns the goal.

## What happens

1. **Pick the next phase from the dependency graph**, not from the phase number. One phase at a time, so two phases never edit the working tree together.
2. **Start it through the Stage B phase runner** with a fixed Task ID (`GOAL-0001-P2`). Starting a phase twice returns the first run; nothing is created twice.
3. **Hand it the context of the phases before it.** When a phase passes, the goal run records (append-only, hashed): the Task, every role's execution with its provider and prompt hash, the attempts and how they failed, the Delivery PM's diagnosis, the host test (command, result, git revision), the files, and a fingerprint of the working tree. The next phase's Task requirement carries a bounded summary of that: what was delivered, which files, how it was verified, and what went wrong on the way. It is reference material; it cannot change the phase's scope or criteria.
4. **A phase that fails, runs out of limits or needs a person stops the whole goal.** Phases that depend on it never start. The reason is in plain words on the page.
5. **When every phase has passed, verify the whole goal** (next section).

## The final verification

Final verification checks the last stage’s host test under the host-test lock. A matching pass for the same plan, command, directory, project files and environment can be reused. The console identifies the source. An AI report alone, incomplete evidence, different coverage or a custom script still requires running the approved command. Acceptance checks and any enabled security review still apply.

| Check | A failure means |
|---|---|
| The configured command passes on the whole project, no tests skipped for being "not collected", not interrupted, not blocked | the goal is **not** passed |
| Final acceptance criteria whose command is the configured one are verified by that run; every other criterion needs **you** | the goal waits for your typed acceptance (`ACCEPT GOAL-0001`) |
| The files are exactly what the last phase left (fingerprint) | tests passing is not enough: you decide |
| Every changed file was reported by some phase | you decide |
| No protected files (git, MemoWagon, CI, test configuration) differ from the last commit | you decide |
| Test files that a phase reported still exist | you decide |
| No unresolved review finding in any phase's Task | you decide |
| No phase was continued after a person acknowledged protected-path changes | you decide |

A model saying "done" is never evidence. The checks can only make a pass need you; they can never turn a failing run into a pass.

### When the final verification fails

* **An ordinary implementation problem** is handled inside its phase by chapter 16's repair loop, before the phase can pass.
* **A cross-phase problem** (every phase passed, the whole fails) gets an integration fix for each distinct failure (`INT-1`, `INT-2`, etc.): a traceable run of the same machinery, with the verification's failing output as its requirement. It cannot rewrite a finished phase's record, the criteria or the plan. The final verification runs again after it. Its attempts and dispatches come out of the same goal budget.
* **A change of requirement or architecture** cannot be decided by a model. If the Delivery PM says the failure cannot be fixed inside the approved scope, or the integration fix did not help, the goal waits for you. **Ask the Delivery PM for a revised plan** drafts a *new, unapproved version*; nothing continues until you read it and approve that exact version. The run continues under it only if every phase that already passed is unchanged and every phase that ended without passing has a new id (a phase id is spent once it has been run).
* **Cannot be established safely** (an unsafe leftover host test, a blocked environment, no improvement) stops the goal and says why.

## Which evidence decides which criterion

A goal can pass **without anyone confirming it**, but only when every criterion is decided by the host. A criterion counts as machine-verified only when its `verify` is a `host_test` whose command is **exactly the project's configured test command** and which expects exit code 0 (or none). Everything else (a different command or selector, another expected exit code, `host_command`, `reviewer_check`, `manual`) is **yours to decide**, however green the suite is: a passing suite is evidence that the suite passes, not that a different requirement holds. The approval screen lists, per criterion, whether the host or you will decide it, before you approve.

When the run ends, the goal run shows the matrix: for each final criterion the host run that decided it (command, exit code, git revision) or the person who accepted it, and for each phase how its criteria were decided. A model's own "done" is never one of those.

## One budget for the whole goal

| Unit | Counted | Default |
|---|---|---|
| Attempts | per phase: developer dispatches of that phase's Task, the first included | Unlimited |
| Agent dispatches | over the **whole goal**: every provider run of every phase's Task (any role, fallbacks and interrupted runs included), every Delivery PM analysis, and every revised plan asked for during the run | Unlimited |
| Time | over the whole goal: time phases were working and the final verification ran. Waiting for a person and a pause do not count. A computer that sleeps while a run is active does (wall-clock) | Unlimited |
| Tokens / money | **unknown**: the providers' command-line tools do not report them, and the page says so | |

The budget is frozen when the run starts; a revised plan cannot raise it, and starting a new phase never gives a new one. It is derived from the database rows, so a crash cannot make a counter wrong, and it is enforced where the work starts: in `dispatch_agent` for every execution, and in the transaction that records a Delivery PM analysis or a revised-plan request (`BEGIN IMMEDIATE`, so two runners cannot both take the last unit).

## States

`RUNNING` → `VERIFYING` → `PASSED`. Along the way: `WAITING_USER` (a phase or the final result needs you; see the reason on the page), `PAUSED` (you did), `EXHAUSTED` (a limit), `FAILED` (a phase was cancelled, or no phase can start), `CANCELLED` (you did). Every change is an event with a reason; finished goal runs, phase records and verifications cannot be changed or deleted (the database refuses). A goal that has a run shows the run's state; before it, `READY`.

Pause stops new work from starting (a step already running finishes, and what it hands on is not lost). Resume carries on from where it stopped and adds no budget; a second resume is refused. Stopping the whole goal ends the open phase and its Task; nothing is dispatched afterwards, because a phase cannot be started once the run is not running. Plans cannot be changed while the goal works; pause it first.

## What it will not do

Commit, push, reset, rebase, release, deploy or publish. Widen a provider's permissions. Use an untrusted custom-role snapshot. Accept an incompatible contract change. Change the requirement or the acceptance criteria. Run a command a model or a plan supplied. Go over a limit. Approve a plan.

## Known limits

* **No real model has been exercised.** Everything above was shown with a scripted CLI standing in for Codex and Claude (the real adapters, the real worker, a real git project and a real host test, but no provider).
* Windows, network file systems and several machines sharing one home are unverified; an older MemoWagon on the same home is not covered by the host-test lease.
* Without a console or `goal run-recover`, a run whose every process died waits.
* Each goal keeps one run record. After a run ends, select **Start again** on its page to prepare a linked draft with the same request, plan and role settings. Approve the draft to start again with the project’s current files. Use **Resume** to continue a paused run. Each plan version allows one integration fix.
* Time is wall-clock: if the supervisor is killed while the final verification runs, that time keeps counting until the run is picked up again.
* The protected-path list and the final checks are guards, not a sandbox: read the diff.
* `clear_project_history` and project-bundle export are refused for projects with goal runs.

## Diagnosing version mismatches

For checksum failures the host checks paths in the test output against the owning Git repository, including ignored nested repositories. Local inspection is read-only and bounded to about three seconds, 800 directories and 12 revisions per file. Missing evidence never turns a failure into a pass.

If the file matches HEAD, a single full SHA-256 pin identifies a historical blob and the difference consists only of spaces or tabs on blank lines, the developer receives the path, pin source and revision. A developer asking which version to use in a locally authorized phase can receive one evidence-based continuation within the existing limits. The original acceptance checks still apply. Conflicting pins, uncommitted changes and scope changes are not permission to overwrite files.

Failing Go packages under Git-ignored paths are identified for investigation. This does not exclude any package or waive a failed test.
