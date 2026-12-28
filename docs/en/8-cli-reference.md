# 8. CLI reference

Use `memowagon --help` for the installed version's complete command list. Set `MEMOWAGON_LANG=en` before invoking MemoWagon for English CLI help; this is separate from the project report language.

## Common commands

```bash
memowagon setup all
memowagon uninstall codex|claude|all   # npm-installed copies only; same install/uninstall/sign-in is also in `memowagon ui`'s Settings page
memowagon connect tunnel_...
memowagon project create <id> [--path <path>] [--profile chatgpt-only|best-model] [--write]
memowagon project add <path> --id <id> [--write]
memowagon project authorize <id>   # deprecated; prefer --write above
memowagon project export <id> --out project-backup.json
memowagon project import project-backup.json --path /existing/repository
memowagon ui [--port <n>] [--no-browser]
memowagon --project <id> task --oneline
memowagon --project <id> task TASK-0001 --oneline
memowagon --project <id> task TASK-0001 --oneline id=8f0bc17
memowagon --project <id> task handoff
memowagon --project <id> task preflight
memowagon --project <id> task status
memowagon --project <id> task usage
memowagon --project <id> task resume
memowagon --project <id> context show
memowagon --project <id> clear history
```

`project add`/`project create` both take `--write`, which grants continuous write authorization in the same step as registration — one interactive confirmation instead of a separate `project authorize` call afterward. It is the same underlying grant either way (same event, same audit row); `--write` is purely a combined entry point. `project authorize` keeps working standalone and prints a one-line deprecation hint to stderr (never mixed into the JSON on stdout) pointing at `--write`. An existing read-only project is never silently upgraded — `--write` only applies at the moment of `add`/`create`; authorizing it later is always its own explicit `project authorize` call (or the web console's "Enable write").

`project export` saves one project's settings, Context versions, tasks, conversation, execution reports, review and test evidence as JSON. It requires no running agent or pending dispatch. `project import` restores those records into an existing, unregistered source folder; it refuses an existing registration or `.memowagon` folder. The web console offers **Export backup** on the project overview and **Import backup** on Projects. Source code, Git history, managed worktrees, global Skills, Tunnel credentials, the complete provider text stored for each run and executable MCP server registrations are excluded. Version 3 includes goals, phase evidence, host tests, security exceptions, relative repository paths, chats and sent attachments. Versions 1 and 2 remain readable. Pause work and wait for tests and chats to finish. Prepare the matching checkout and nested repositories on the destination before importing. Backups are limited to 256 MiB with a 512 MiB expansion budget for compressed fields. The console no longer creates or confirms roles, so an imported role stays unconfirmed and is never used. Imported write authorization is always reset to read-only and unfinished tasks start paused. The backup can contain requirements, reports and code excerpts; handle it as project data.

Project storage lists local document sizes and estimated history payloads. Select individual records, all eligible records or keep the newest N by creation date. Clearing copies preserves exportable history. Permanent deletion removes selected records including associated phases and chats from future exports. Shared memory, quotations in other work and previous backups may retain details. SQLite can reuse freed space without shrinking its file.

`memowagon ui` starts a local web console in the same process (binds `127.0.0.1` only, no separate frontend to build or run). See the [README](../../README.md#web-console) to start it and [7-reliability-and-security.md](7-reliability-and-security.md#web-console) for how it replaces the terminal's TTY confirmation for `authorize`/`delete`/`clear-history`.

Use `config show`, `config providers` before changing roles. Role values include `SA`, `SD`, `RD`, `SD/RD`, `REVIEW` (shown as CR in the chat room), `SR`, `AR`, `SEC`, `QA`, and `SW`; automatic workflow advancement uses `SA`, `SD/RD`, and `REVIEW`. `SR`, `AR`, `SEC`, and `QA` can be configured but are not part of a workflow yet, so they cannot be dispatched. `config role-name ROLE [NAME]` gives a role (`PM` included) a chat-room display name of up to 24 characters; omit `NAME` to restore the default (the role's abbreviation). It changes display only.

`config profile chatgpt-only` sets every role (`SA`, `SD`, `RD`, `SD/RD`, `REVIEW`, `SR`, `AR`, `SEC`, `QA`) to `chatgpt` in one call, clearing any leftover Codex/Claude `model`/`effort`/`quota-fallback` — including the standalone `SD`/`RD` slots that automatic advancement never dispatches, so `config show` never still looks like a Codex/Claude mix. `config profile best-model` switches back, resolved dynamically from whichever native CLIs are actually installed here: both installed keeps the Codex/Claude split, only one installed assigns every role to it, neither installed is rejected. `config show`/`config providers` report the resulting `profile` (`chatgpt-only`, `best-model`, or `custom`) as a read-only, derived field.

`config workflow ID` (`classic`, `standard`, `full`, or one of your own) picks the workflow new tasks run, and `config workflows` lists them, `config workflow-save --steps SA,SD,RD,REVIEW [--name N] [--id flow-2]` creates or changes your own, `config workflow-delete ID` removes one, and `config workflow-selection fixed|pm|auto` sets who picks a new task's workflow (see [your own workflows](4-workflow.md#your-own-workflows-and-who-picks-one)). `config review-gate [--ar normal|strict|extreme] [--max-rounds 1-5] [--escalation ask-user|auto-pm]` sets how hard the review gates push back; both are described in [step 4](4-workflow.md#workflows-and-review-gates). Omitted `review-gate` options keep their current value. A gate decision is made with the `resolve_flow_gate` MCP tool or the task page, not the CLI.


`task handoff` reads whose turn it is right now and what to do about it — purely derived from `task status`/context/pending ChatGPT handoffs, never a second tracked state. When an interactive ChatGPT execution is what's blocking progress, it also includes `chatgpt_prompt` (paste-ready text for that role) and `expected_report_fields`.

`task --oneline` lists every task as `TASK-ID STATE`, one per line. `task TASK-0001 --oneline` drills into that task and lists SA, PM refinement, SD/RD, host tests, and REVIEW. Real Agent execution IDs are displayed as Git-like seven-character hexadecimal prefixes; append `id=8f0bc17` for the selected workflow's full record. A prefix is accepted only when unique, otherwise the CLI asks for more characters. Selectors may also be `SA`, `PM-REFINEMENT`, `SD-RD`, `HOST-TEST`, or `REVIEW`; role selectors return the latest matching execution. All views are read-only and derived from existing task/execution/test data.

To start the workflow over without retiring the project ID, run `memowagon --project <id> clear history` (or the `clear-history` alias) in a local terminal. Do not use `project delete` for this: deletion permanently retires the ID. The clear command requires typing `CLEAR HISTORY <id>`, refuses while an Agent execution is queued or running, archives the full database plus generated project metadata and managed task worktrees, clears workflow records, and recreates Context v1. The project directory and source, ID, settings, authorization, and direct-write audit remain intact; the next task starts again at `TASK-0001`. The command returns the local archive path, normally below `~/.memowagon/archives/`.

To remove a project from the registered list instead, run `memowagon project remove <id>`. It keeps the original folder and clears MemoWagon records and generated metadata by default; re-registering the same ID starts with empty records. Add `--delete-files` to permanently delete the folder too. Add `--keep-records` to either mode to retain the old records in an archive; re-registering does not restore them automatically. Archives created by earlier operations are left untouched. The folder modes require distinct typed confirmations (`REMOVE <id>` or `REMOVE FILES <id>`), and both refuse while an Agent execution is queued or running. Neither mode is the same as `project delete`, which permanently retires the ID.

`task preflight` is a read-only pre-dispatch check — it installs nothing, never runs the test command, never touches Git, never dispatches or commits anything. The output is a leveled `checks[]` list (each `ready`/`warning`/`blocker`, with a `remediation` for anything short of `ready`) plus a `summary` tally; `ready` means there is no `blocker`:

```jsonc
{
  "ready": false,
  "summary": {"ready": 7, "warning": 1, "blocker": 1},
  "checks": [
    {"id": "authorization", "status": "blocker", "message": "...", "remediation": "memowagon project authorize demo-app"}
  ]
}
```

The top level also carries `next_role` (which role `advance_project` would actually dispatch next for this task — one of `SA`/`SD/RD`/`REVIEW`, or `null` once the task is done) and `profile` (the current five-role combination read as `chatgpt-only`/`best-model`/`custom`, the same derivation `config show`'s `profile` field uses).

Checks covered today:

- `authorization`: whether the project is continuously authorized (a read-only project can still use the manual-approval flow, but this is still a `blocker` here since the automatic Agent workflow genuinely needs it).
- `role_SA`/`role_SD`/`role_RD`/`role_SD/RD`/`role_REVIEW`: whether all five roles' configured providers are actually usable — `chatgpt` is always usable (its connection state is covered separately by `tunnel`); a native CLI (`codex`/`claude`) is checked for real. **Only `next_role`** being unavailable is a `blocker`; the other four roles aren't needed by this task yet, so a missing CLI there is only a `warning` (the message says whether it's this task's next role).
- `tunnel`: only present when some role is configured for `chatgpt`, and can only confirm tunnel-client was downloaded, never that it is connected right now. Missing entirely while `next_role` needs it is a `blocker` (ChatGPT cannot reach MemoWagon at all); missing while only some other role needs it is a `warning`; even once installed, since live connection can't be confirmed, it still tops out at `warning`, never `ready`.
- `live_execution`/`pending_dispatch`/`pm_refinement`/`pending_approval`: whether an Agent execution is already running, a prior round's dispatch was interrupted and never confirmed, PM-unrefined reports exist, or a plan is awaiting local approval — each a reason a fresh dispatch would be rejected (or close to it) right now; `pm_refinement` is a `blocker` under continuous authorization, the rest are `blocker` or `warning` depending on the situation.
- `skills`: whether installed Skill files are readable.
- `context_budget`: only present when `context_token_budget` is configured; calls `build_handoff` itself to check whether the PM package is over budget — the same calculation a real dispatch uses, never a separate estimate.
- `test_command`, `dependencies`, `git`: the original three environment checks (also kept at the top level under `test_command`/`dependencies`/`git`, unchanged, for backward compatibility). `test_command` now carries two deliberately separate path fields:
  - `cwd`/`cwd_exists`: where the test command **actually (or will) run**. In `workspace_mode: worktree` this is always this task's own worktree path (`task_worktree(project_id, task_id)`) — **even before that worktree exists** — never silently substituted with the project root; `cwd_exists` says whether that real workspace exists right now. In `workspace_mode: project`, `cwd` is the project root.
  - `inspection_path`: only differs from `cwd` while the worktree doesn't exist yet — at that point the real workspace has nothing in it, so dependency-manifest detection **previews** the project root instead (the worktree will be created from its HEAD). Once the worktree exists, `inspection_path` equals `cwd`. `dependencies.checked_path` uses this same path.

  In short: **`cwd` answers "where will the test actually run"; `inspection_path` answers "what am I previewing dependencies from right now"** — they only diverge before a worktree exists.

Every check is evaluated fresh; nothing here is a separately tracked state, and a real dispatch moments later can still differ if something changes in between — this is a snapshot, not a lock.

For Skill management, see [step 6](6-skills.md). For public MCP contracts rather than CLI usage, see [step 9](9-protocol.md).
