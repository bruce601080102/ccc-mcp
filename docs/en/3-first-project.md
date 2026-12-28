# 3. Create a first project

After [installation](1-install-and-sign-in.md), create a small project that can be verified locally.

```bash
memowagon project create hello-demo --write
```

`--write` creates the project and grants it continuous write authorization in the same step. It is a local, explicit grant to modify that one project and run its configured test command — it does not grant access outside the project — confirmed once, interactively, with the full consequences spelled out before you type `hello-demo` back. Prefer the two-step form, or already have the project registered read-only? `memowagon project authorize hello-demo` still works on its own.

Projects are created under `~/MemoWagon-projects/` by default. If you already have `~/MemoWagonProjects/`, that folder is still used. A custom projects folder takes precedence. Use `--path` for one project in another directory, or register an existing directory instead:

```bash
memowagon project add "/path/to/existing-project" --id hello-demo --write
```

`project add` takes the same `--write` flag. Omit it to register the project read-only and decide about write access later — nothing is granted until you explicitly ask for it, whether that is a later `project authorize` call, `project add --write`, or the web console's "Enable write" button (see [Web console](#web-console) below).

With the MemoWagon ChatGPT connection selected, ask for a small task such as:

> Create `hello.py` in `hello-demo`; it should print `Hello, World!`, with a test that verifies the output.

Verify from the owning machine:

```bash
memowagon --project hello-demo task status
memowagon --project hello-demo task usage
memowagon --project hello-demo context show
```

`cli_invoked: true` is evidence that a native Codex or Claude CLI actually ran. A chat response alone is not completion evidence.

Continue with [Run and resume the workflow](4-workflow.md).

## ChatGPT-only 15-minute smoke test

To try the whole loop with ChatGPT alone, without installing Codex or Claude Code. Before starting, `memowagon doctor` lists whether Git/Codex/Claude are currently installed and exactly what each workflow needs (`workflows.chatgpt_only`/`workflows.best_model`), so "no Codex/Claude Code CLI needed" isn't just taken on faith.

```bash
memowagon project create hello-demo-chatgpt --profile chatgpt-only --write
```

`--profile chatgpt-only` sets `SA`, `SD`, `RD`, `SD/RD`, and `REVIEW` all to ChatGPT in the same step as creation (for an existing project, use `memowagon --project hello-demo-chatgpt config profile chatgpt-only` instead — same effect). Confirm it actually took before going further:

```bash
memowagon --project hello-demo-chatgpt config show
```

The output's `profile` should be `"chatgpt-only"`, with every role under `roles` showing `"provider": "chatgpt"`.

Connect the Tunnel per [Connect ChatGPT](2-connect-chatgpt.md) (`memowagon connect <tunnel_id>`) and confirm MemoWagon shows up in ChatGPT's connected tools. With that connection selected, ask for:

> Create `hello.py` in `hello-demo-chatgpt`; it should print `Hello, World!`, with a test that verifies the output.

ChatGPT itself performs all three automatic roles (SA, SD/RD, REVIEW) through MCP tools (`read_workspace`/`write_task_file`/`submit_agent_report`) — no background CLI subprocess ever runs. Verify from the owning machine, not just the chat reply:

```bash
memowagon --project hello-demo-chatgpt task handoff
memowagon --project hello-demo-chatgpt task status
memowagon --project hello-demo-chatgpt task usage
memowagon --project hello-demo-chatgpt context show
```

- `task handoff`: the most direct answer to "whose turn is it, and what do I do now." When this ChatGPT conversation itself is what's being waited on (`waiting_on: "CHATGPT_HANDOFF_PENDING"`), it includes a ready-to-paste `chatgpt_prompt` plus `expected_report_fields`; otherwise it reports what's actually being waited on (a background agent still running, the PM needing to refine a report, an interrupted dispatch needing resume, etc.) — all derived from the same task status/context, never a separately tracked state.
- `task status`/`brief.waiting_on`: `CHATGPT_HANDOFF_PENDING` means this ChatGPT conversation itself must act now, not a background worker; `brief.tests` shows whether the host actually ran the configured test command and whether it passed.
- `task usage`: a ChatGPT execution is marked `"interactive": true` with `invocation.source: "chatgpt_web"` — `cli_invoked: false` there means "never invokes a CLI by design," not a failure; MemoWagon never fakes a CLI call.
- `context show`: the current Context version, next action, and whether this round has been refined yet.

Finally, confirm the host actually ran the test command and it passed (see `brief.tests` from `task status`, or run `memowagon --project hello-demo-chatgpt task test` manually). ChatGPT claiming "tests passed" in chat never substitutes for this record.

## Web console

**Lights.** Each project on the Projects page shows how much work it has: green is running, orange is waiting (for you, not started, paused, or for ChatGPT), red is failed. The number counts pieces of work (a goal or a single task); press it to open the project's tasks. Finished and cancelled work is not counted. A red light stays until that work is deleted or redone successfully.

**Project groups.** On the Projects page, **New group** names a group and ticks the projects in it; you can also drag a project onto another group (onto a project to put it before that one, onto "Not in a group" to take it out; on a touch screen use Edit group); **Edit group** renames it, changes its projects or deletes it. Switch between **Cards** and **List** at any time. A project belongs to one group; the rest appear under "Not in a group". Groups only change how this page looks: no folder is moved, and they are not part of a project backup.

Open the full address printed by `memowagon ui`. When you create a new empty folder, the console uses the project ID you type to confirm write access. Clear the checkbox before creating the project to keep it read-only. Adding an existing folder starts read-only and requires a separate confirmation to enable writing.

New projects use locally signed-in tools first. If none are signed in, the team defaults to ChatGPT. Connect it before starting a task or change the team in project settings. Automatic planning needs a local tool. See the [README](../../README.md#web-console) and [console permissions](7-reliability-and-security.md#web-console).
