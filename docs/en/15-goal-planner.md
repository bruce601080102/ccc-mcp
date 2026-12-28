# 15. Tasks and Goals: ask ChatGPT, watch it in one place

You say what you want in ChatGPT. MemoWagon arranges the AI team, runs the tests on your computer, reviews, repairs, and stops only when it is finished or needs a decision from you. The console shows the **same** rows ChatGPT reads and writes, under **Tasks**.

## Work in a nested Git repository

If the registered project `demo` contains an independent Git repository at `tools/sdk`, mention `demo/tools/sdk` in the request for automatic selection or choose `tools/sdk` under **Tasks → New task → Working directory**. This works even when the parent ignores that folder. Planning, development, repairs, Git diffs, host tests and final verification use the selected repository. Write test commands relative to it, such as `python -m pytest tests/test_api.py`. Authorization and shared Context remain with the parent project.

```bash
memowagon --project demo goal create "Fix the API" --working-directory tools/sdk
```

- The same option works with `task create`. Inside a nested checkout, the CLI uses the nearest Git root when you omit both the project and the directory. ChatGPT can pass `working_directory` to `start_goal` or `start_project_request`. Use `.` to explicitly select the parent.
- Automatic detection looks for paths such as `demo/tools/sdk` or `tools/sdk/src` in the request. A test path such as `tests/test_api.py` also selects its unique child checkout when absent from the parent. Multiple matches require a choice. No match uses the parent project. Discovery searches up to six levels and 3,000 entries. Supply deeper paths explicitly.
- Each goal or standalone task uses one repository. Check the working directory on the goal page before approving. Explicit directory choices stay in place. At startup the console checks legacy first-stage goals awaiting a plan revision because pytest could not find a file. When the original request names the parent and child, the file exists there, authorization still matches and work is not paused, the console retries once there with the same goal, plan and command. If the selected repository disappears, execution stops without falling back to the parent.

## Pause a running goal

Select **Pause goal** in the project's Chat page or **Pause** on the goal page. The console stops scheduling new steps and asks the active stage AI to stop. Existing file changes stay in place. Host tests already in progress may take time to finish. Select **Resume** on the goal page to restart the interrupted AI step.

## Manual acceptance and time limits

Include “Manual acceptance” in the stage title, mark all its checks as `manual`, and specify the platform and evidence required. The console shows this computer, the target platform and the instructions. It waits without dispatching agents or charging active time. Record the actual results only when the checks pass. Keep implementation, host tests and reviews in separate stages.

New goals and their AI steps have no default time limit. You can still stop them manually. Imported time limits are preserved. For an existing goal paused at its limit, choose “Continue without a time limit” to keep progress, usage, attempt and dispatch caps and token limits. Running steps keep their original settings.

Once all stages pass, final verification and the selected read-only security review run even after the development deadline. Repairs still use the budget. Missing manual evidence still needs confirmation.

Use “Accept risk as exception” beside a finding to match its exact description or the entire repository-relative file path, including future findings in that file. Exceptions stay local to that project and repository across goals. Matches are still shown but do not lower the score or trigger repairs. Remove a rule under “Project exceptions”. Security exceptions do not waive test failures.

## When design review stalls

After two unsuccessful design revisions before development, the PM automatically compares the design with the original request and drafts a different approach. Console startup checks existing stops too. One draft counts against the existing budget. The replacement stage cannot trigger another automatic draft. Set `CCC_MCP_ASK_BEFORE_DECIDING=1` to decide manually.

Only the stage title, approach and deliverables can change. Other stages and acceptance checks stay in place. A failed draft leaves the original stage available. Choose an answer or type your own when prompted. Approving the new version in the console continues the run without repeating completed stages.

## Choosing when to spend AI quota

In Tasks, **Save without AI** records a draft. **Start** requests a plan immediately. Initial planning uses quota outside the execution budget. Quick and Standard allow one automatic correction of an invalid plan.

All modes default to unlimited attempts, dispatches and execution time. Explicit limits remain in effect. Unfinished work can continue while the files show progress.

In Quick or Standard you can require one MCP server and one Skill for local developer steps. Each such Codex or Claude step must report a successful call to the selected server and receive the required Skill body. Missing proof stops the step. Review changes before retrying as files may already have changed. Planning, review and manual ChatGPT steps are outside this check.

Expand **MCP and Skills by completed step** in the goal usage section. This list excludes tool arguments and results. Missing events leave use unknown. Providing text cannot prove compliance. Token totals only cover reported figures.

## Defaults and recovery

New goals from ChatGPT, the console and the CLI share a local default of Standard. A project override replaces the global default. Automatic selection chooses Quick for small edits using local rules. Existing goals retain their settings. A single goal can lower a configured token threshold. The threshold counts reported planning, repair, role and security usage. It blocks future dispatches once reached. Missing figures and calls in flight can result in overruns.

```sh
memowagon goal defaults standard --global-default
memowagon --project demo goal defaults auto --token-limit 80000
memowagon --project demo goal create "Fix a typo" --mode quick --token-limit 30000
memowagon --project demo goal defaults inherit
memowagon --project demo goal recover-files EXEC-ID NEW-FOLDER
```

Replace the project and execution IDs. Choose a new folder outside the project. Recovery reconstructs changed text from the base commit, saved patch and available new files. It checks hashes before publishing the directory. It leaves the live workspace untouched. Missing content, sensitive data, links or binary changes can prevent recovery. Check the skipped list. The attempt with the fewest named failures still needs verification.

Notifications require browser permission and an open goal page. History shows medians from up to eight successful local goals, with a minimum of three samples. Codebase Memory symbol hints are checked against project file hashes and never count as a live MCP call. An explicitly empty tool response or a reported edit before the required call fails the evidence check. Unreported actions cannot be ordered.

## What ChatGPT decides, and what MemoWagon checks

ChatGPT sorts each message; the server enforces the parts that must not depend on a model's judgement.

| Your message | What ChatGPT does | What MemoWagon guarantees |
|---|---|---|
| A question, or chat | Answers. Nothing is created. | — |
| One small change | `start_project_request` (a single task, no Goal). | The task appears under **Single tasks**. |
| Ongoing or multi-step development, repeated test and review | `start_goal` with a short title it writes. | The Goal is created once: a retry with the same `request_key`, or the same request while that Goal is open, returns the existing Goal. |
| More work on something that exists | `get_work_overview`, then `plan_goal(change_request=...)` on that Goal. | A request that looks like an open Goal is returned as a question (`needs_choice`), never silently started twice. |
| No clear project | Asks you. | With several projects and none named, nothing is written. |

A Goal is real only when a tool result says so; ChatGPT's wording is never the record. The tools read and write the same SQLite rows as the console, under the same permission checks.

## The tools

| Tool | Read or write | Purpose |
|---|---|---|
| `get_work_overview` | read | Everything in progress: groups (a Goal and its steps) and single tasks, with headline, who is working, progress and whether it needs you. |
| `get_goal` | read | One Goal: plan, approval, budget, the task of each step (`evidence_reads`), and the acceptance you still owe. |
| `request_goal_approval` | read | What you must approve, its exact phrase, and where to approve. It approves nothing. |
| `start_goal` | write | Start tracked work. Optional `title`, `request_key`, `confirm_new`, and a `plan` ChatGPT wrote. |
| `plan_goal` | write | Store a plan written in the chat, or ask the planner (Codex or Claude Code) to write or revise one. |
| `control_goal` | write | `start`, `pause`, `resume`, `cancel`, `rename`. Starting needs an approved plan, a read-write project and a test command. |

The write tools are absent from read-only HTTP connections. Long runs are done by MemoWagon's own execution service, so they continue after the chat ends; ChatGPT can only answer when you write, so ask it for status or open **Tasks**.

## What needs you, and what does not

A person must do the parts only a person can: **approve** a plan (at this machine, with the typed phrase), grant write access to a project, and **accept** criteria that no test can decide. Everything inside an approved plan runs by itself: steps, host tests, repairs within the budget, reviews, the final check. Nothing a plan or a model says widens its permissions, raises the budget or approves itself.

## The Tasks page

**Tasks** lists work groups and single tasks. Each group shows its plain-language headline, who is working, progress and a **Needs you** mark; open it to see the steps, each linked to the task that holds the conversation, host test and diff. The page updates in place: nothing reloads, what you are typing, where you scrolled and which groups are open are kept, and a lost connection keeps the last state on screen and retries.

You can describe work in the box at the top of the page. If the project already has a local planning tool, the console asks it to draft a plan. Open the goal and use **Goal planning** to choose a Delivery PM for that goal.

After approval, the top of the goal page shows the run checklist and your next step. You can assign a tool to the remaining roles all at once or choose tools, models and thinking levels individually under **Tools for this goal's phases**. The model and thinking level are optional for both phase roles and the Delivery PM. The choices are saved with the run when it starts. When every check is complete, select **Start execution** in the same panel. Run progress appears on this page.

## Imported roles

Custom roles are no longer created in the console. A role that arrives inside an imported project backup stays off. The project page shows **Imported roles waiting for you**; **Review and trust** shows the role, its base role (which alone decides what it may do), and its source, and trusts it only when you type the phrase for that exact version. Nothing reachable from MCP, the CLI, a worker or a project's write authorization can do this.

---

## Goal plans and approval

A **Goal** is a whole requirement you state once. A Delivery PM turns it into a plan of phases; you review the plan, ask for changes, and approve it. Planning and approving **start no work**: no Task, no Agent, no host test, no change to your files. How the approved plan is run is described in [16. Phases](16-phase-runner.md) and [17. Running a whole goal](17-goal-run.md).

Open a Goal from **Tasks** in the local console (`memowagon ui`), or use `memowagon goal ...`. Traditional Chinese: [docs/ch/15-goal-planner.md](../ch/15-goal-planner.md).

## What a plan contains

The Delivery PM decides how many phases the goal needs. There is no fixed template. Each phase has a scope, what it delivers, the phases it depends on (no cycles), a suggested workflow and risk, and acceptance criteria. Only `host_test` and `host_command` criteria are decided by a command run by the host; `reviewer_check` is advice and `manual` always waits for a person. A command is an argument list, never a shell string, and plans may not propose commit, push, publishing, network tools or other changes to the repository.

A phase with no workflow specified, or with `workflow: "default"`, uses the workflow selected in **AI team and workflow**. Saving a plan version captures the step order, provider settings, review gates and trusted custom role versions. Later edits in project settings apply to new plans and tasks. A phase can run only on a workflow with a developer step (`RD` or `SD/RD`; see [chapter 14](14-ai-team-and-roles.md#6-which-teams-can-run-a-goal)), so a plan that names any other team, or says `default` while one is selected, is refused when it is stored, with the reason. The planner is told which workflows are `goal_ready`.

Everything a model returns is **data**. It must pass strict validation (unique phase ids, every dependency exists, no cycle, bounded sizes, no secrets) before it is stored; otherwise the run is shown as failed and nothing is saved.

## The Delivery PM

The Delivery PM makes one read-only run of the **Codex or Claude Code CLI** per request. Only one planning run may be active per goal. If the project's analyst uses ChatGPT in a browser, choose a local tool on the goal or import a plan written elsewhere with `memowagon goal import`. A goal may also name ChatGPT as its Delivery PM: MemoWagon cannot start ChatGPT, so it never drafts or revises a plan itself (ask ChatGPT in your chat), and when a step fails nothing is analysed — the findings and test output go straight to the writing role. Real agents require an authorized project or `MEMOWAGON_ENABLE_REAL_AGENTS=1`.

## States

| State | Meaning |
|---|---|
| Not planned yet | The goal exists; no plan |
| Planning | A planning run is live |
| Waiting for your approval | A plan exists and the current version is not approved |
| Approved | You approved the current version |
| Cancelled | Final |

A state is worked out from the stored rows and is never stored, so it cannot disagree with them. Asking for changes creates a **new version**; an earlier approval never covers it.

## Approval

Approving is your act, at this machine: an interactive terminal (`memowagon goal approve`) or the console with the typed phrase `APPROVE <goal> v<version>`. It binds to one version and its hash, is recorded with who and when and which project authorization was active, and repeating it changes nothing. A project's `--write` authorization never approves a plan. **Approving a plan does not approve** commit, push, release, deploy, wider access, a larger budget, an untrusted role or a changed contract.

## Budget

A plan can declare limits. Attempts, dispatches and elapsed time are unlimited by default. Planning enforces nothing; a phase run enforces them in code (see chapter 16). The plan's own `enforced` flag stays `false` and cannot be set by a plan.

## Storage and limits

Goals live only in SQLite (`goals`, `goal_plan_versions`, `goal_plan_phases`, `goal_approvals`, `goal_events`, `goal_plan_runs`), append-only. Nothing is written to the shared Context. Removing a project removes its goals; clearing task history does not (and is refused while the project has phase runs). A project bundle that contains goals is refused for now rather than silently dropping them.

Limits inherited from the host-test work (they apply to phase runs): there is no resident executor; a test process left by a killed run can need manual care; Windows is not verified; network file systems and two machines sharing one home are not covered; an older MemoWagon sharing the same home is not covered by the host-test lease.

**Task names.** A single task is listed under one line, like a commit subject. ChatGPT writes it when it starts the change (the `title` of `start_project_request`); a task without one takes the first sentence of its request. **Rename** on the Tasks page changes it, and each new work round gets a new one. The request itself is never changed.

## Reading costs before approval

The goal page shows planning attempts and reported tokens before execution. A restart or continuation gets a fresh allowance. The cumulative figure follows explicit links back to the first goal and identifies steps with missing usage. With a cap, the page warns when the balance is below the median of 3–12 recent calls matching the last step’s provider, role and model among the project's last 120 completed local planning and phase calls. This estimate does not pause work.

After a real goal passes with usage figures available, enter the tokens and seconds of a passing direct run with the same revision, task, model and checks. Negative changes mean MemoWagon used less. Elapsed time includes planning, waiting and restarts from the first goal’s creation. The calculation stays in the tab and starts no AI calls.

With Codebase Memory enabled, Quick and Standard preview the index date and matching symbols before execution. No matches do not establish freshness. Use the refresh instructions to reindex manually. New records distinguish missing or blank content and project listings or index management from substantive calls. A nonempty response alone cannot prove relevance.

The activity breakdown includes plain-language explanations and card translations, including measured failed calls. Cache hits are free. With a token cap, use the explanation button to request a rewrite. Each translation batch checks the cap again. Codex input and output totals take precedence over partial component counts. Estimates are labeled. Incomplete records disable direct comparison. Figures never recorded by older versions cannot be recovered.

Developer tokens cover only the linked execution. The change in pytest failure count compares adjacent attempts of the same phase with matching commands and test totals, complete summaries and matching failure lists. Negative values mean fewer failures. Equal counts can hide changes in which tests failed.

## Reading a goal without additional calls

Opening a goal uses built-in guidance, original text and saved explanations by default. Under **AI reading settings**, each project can opt into automatic explanations, translation of foreign cards and use of another available local AI for reading aids. All three options start off. Capped goals always require a manual request for explanations or translation. Existing work continues independently.

Automatic mode keeps mixed feature and documentation requests, bulk deletes and cross-module edits in Standard. A standalone docs edit or login button typo can use Quick without waiving security review. Each CLI retry checks reported usage from earlier launches against the remaining allowance. Earlier MCP calls remain visible but cannot satisfy the current launch’s required check.

## Smart delivery and visual review

New console, chat, MCP and CLI goals default to Smart delivery, including Quick mode. Environment setup, dependency downloads, packaging and testing start enabled for that goal on this machine. Turning them off persists when reopening the goal. Changing modes while paused preserves started phases. Each phase explains its team. Open **Why this order?** to see responsibilities and planned tool settings. **Check again** refreshes tool discovery and project statistics for unstarted phases. Explicit model and effort settings and custom teams take priority.

- Small low-risk changes can start with implementation. Visual changes and work with more acceptance criteria retain review. Sensitive or irreversible changes retain the original team. Full checks security at design time and again after implementation.
- Discovery sends no model requests. The comparison uses up to 200 recent eligible real executions in this project. It groups by tool, role, risk and target effort, charging measured failures and retries to successful phases. For ordinary work a candidate needs at least three distinct passed phases and a ratio of passed phases to launches of at least 80% to compete. Among the most reliable eligible choices at or above the effort floor, minimize the sum of relative time and token usage per passed phase. Use tokens alone if timing is missing. Otherwise selection uses tool capabilities and risk or keeps the configured settings. This cannot guarantee identical quality or the lowest price.
- **Advanced diagnostics → Try a sample** asks before spending quota. It sends two short expressions in a temporary directory without project content. It reports accuracy, elapsed time and available token counts against the goal. A sample does not change settings or predict project performance.
- UI, slide and document work calls for audience-specific design, brand consistency, hierarchy and legibility. Final goal verification compares image-view events with reported observations, including desktop and narrow sizes for UI and page counts for PPTX. Missing evidence requires confirmation and preserves passed phases. View counts alone cannot prove distinct images or judge aesthetic quality.
