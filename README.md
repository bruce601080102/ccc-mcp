<p align="center">
  <img src="docs/assets/logo.jpg" alt="ccc-mcp logo" width="120">
</p>

# ccc-mcp

**English** | [繁體中文](README_ZH.md)

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

### One request. One AI team. Verified delivery.

Start work in ChatGPT, and let ChatGPT, Codex, and Claude Code work together as analyst, designer, developer, and reviewer. Every role shares the same persistent Context, the host runs the project's own tests, and an optional security reviewer can flag risks before delivery. Follow the work, test results, and open issues in your local console.

- **Build a project from scratch.** “Build a member management app” becomes a Goal. See the phases, deliverables, and acceptance criteria before approving the plan.
- **Ship a focused change.** “Add name search to the member list” becomes a single task. The team turns the request into requirements it can implement and review, updating shared Context as it works.
- **See what needs fixing before launch.** The host runs the project's tests. Add a security review to flag code risks and surface findings that need attention as issue cards on the Goal. *(Issue cards are part of the current source; see [Release status](#release-status).)*

[Quick start](#quick-start) · [Release status](#release-status) · [Documentation](docs/en/README.md)

```bash
pip install -U ccc-mcp
ccc-mcp ui
```

ChatGPT alone is enough to get started; Codex and Claude Code are optional additions. Follow [Quick start](#quick-start) below to connect ChatGPT before sending a request — installing gets you the latest PyPI release, and [Release status](#release-status) lists what each version includes.

![Local Tasks page showing a member management Goal with three phases and a standalone member search task](docs/assets/readme/tasks-en.png)

*Screenshots show the current local console with a scripted demo project.*

## At a glance

| What you need | How ccc-mcp handles it |
| --- | --- |
| Take a large request from plan to acceptance | A [Goal](#goals-one-request-many-verified-phases) breaks it into phases and runs them in dependency order. |
| Hand off a focused change | A [single task](#an-ai-team-that-sharpens-the-requirement) gives the team a place to clarify, build, and review. Follow it in the [meeting room](#the-meeting-room). |
| See what shipped and what's still open | [Host tests, Git diffs, and issue cards](#host-evidence-and-strict-review) record the evidence and the remaining work. |
| Pick up in another chat or tool | [Shared Context and handoffs](#hand-over-across-chats-and-agents) carry the approved plan, evidence, and next step. |
| Look back at what a project has saved | The [Project memory](#structured-shared-context) page shows each task's saved requirement, reports, and test results, plus the shared handoff every AI reads next. |

## Real outcomes

### What the author has shipped

I've shipped three usable projects with ccc-mcp so far, some built from scratch. On one, a security review flagged a potential data-leak risk — my own experience, not an independent verification; it doesn't mean a leak happened, and it's not a security guarantee.

### An anonymized Go CLI Goal, end to end

I ran one anonymized Go CLI project through ccc-mcp from start to finish. The local Goal record shows all 16 planned phases done, the approved plan reaching version 13, and the Goal's final status marked PASSED. The closing record shows the host running `go test` and passing, plus a step where I checked the result myself — a summary of the whole run, not proof that every phase has its own separate test evidence. I also ran the CLI it produced on Windows myself and it worked; that was a manual check, separate from the Goal's automated test record.

### Three selected SWE-bench Verified cases

In ChatGPT-only mode, ccc-mcp resolved three selected Astropy cases through iterative repair, verified by local runs of the official evaluation harness. This is not a full-suite result, not a one-shot score, and not an official leaderboard submission. [Method and evidence](benchmarks/swebench-verified/README.md) · [12907](benchmarks/swebench-verified/12907-report.json) · [13236](benchmarks/swebench-verified/13236-report.json) · [13398](benchmarks/swebench-verified/13398-report.json)

## Why ccc-mcp

Many tools can point a single AI agent at a request. ccc-mcp focuses on the governance around that work: a requirement is sharpened into an approved, versioned plan; phases run against a Git baseline with host-run tests; findings that need a decision become issue cards instead of silent fixes; a failed check can trigger a repair loop inside the same run; and a handoff package lets a different model resume with the approved plan, the evidence, and the next step attached — for ChatGPT, Codex, and Claude Code working on one project together. Issue cards and the repair loop are part of the current source; see [Release status](#release-status) for what ships in the latest PyPI release.

## Structured shared Context

Each task keeps its requirement, acceptance criteria, original role reports, and the version and approval record for its plan. Every role receives the same project Context. Work updates it through patches that cite their sources.

In the current source, the console's **Project memory** tab for a project shows this Context in three ways:

- **Browse what's saved.** Read-only records of each task's saved requirement, approved plan, role reports, and test results (shown once something has been saved), plus the project's purpose, past decisions, architecture notes, and who changed the memory and when. The page shows the most recent 30 tasks, 20 memory versions, and 20 decisions — not a complete history, and not every task a project has ever had.
- **Preview the shared handoff.** A **What the next AI is given** button previews the shared session handoff that any AI reads at the start of a session. It is not the exact, role- or task-specific package a running step assembles for itself.
- **Manage the memory.** When no task is running and editing is allowed, you can edit the status, summary, and next step, and add, edit, or delete rules and open questions. Built-in rules can neither be edited nor deleted. Saving writes a new version for the next AI to read; it does not let you edit history or the original role reports.

See [Release status](#release-status) for what "current source" covers.

SQLite stores the history, and `.ccc-mcp/` provides readable Markdown in the project. A handoff identifies the approved plan, host test results, current Git state, and next step. [Context reference](docs/en/10-technical-reference.md#context)

## Goals: one request, many verified phases

ChatGPT opens a **Goal** for larger work or work that takes multiple rounds of testing. A new member management app could have three phases: set up the data model and sign-in, build member management, then verify permissions and launch criteria. Each phase shows deliverables, dependencies, and acceptance criteria before work starts.

**Plan → approve locally → run and test each phase → verify the whole Goal.** A software Goal needs write authorization and a Git baseline. The AI selects relevant checks per phase. A review-only phase does not run the parent project’s suite. A phase can use a team that includes security review. [Goal planning](docs/en/15-goal-planner.md) · [Whole-Goal execution](docs/en/17-goal-run.md)

### Shorter phases and local tools

Choose Smart or Quick on the goal page, even after starting. Changes apply to phases that have not started. Keeping the existing team is the default. Smart uses a developer alone for low-risk phases with up to two criteria and keeps a reviewer for other ordinary phases. Quick uses a developer alone for low- and medium-risk phases. Only the built-in Standard and Classic teams are shortened. High-risk phases, custom teams and host verification stay in place. After planning, you can choose one local AI for the team.

**Enable local tools only for a trusted project.** You can allow the AI to prepare dependencies, build files and run checks. This permission applies to one goal on this machine from the next developer run. Saving does not interrupt or resume work. Claude developers can run shell commands as your account, including access outside the project. Codex developers gain network access in the workspace sandbox. Dependency installation can run package scripts. Review the plan and sources first.

For a ZIP, name the archive, source and target platform in the phase outputs. The host checks the output record, ZIP structure and CRC. Include installation and offline checks to verify that the contents actually work.

### When a stage stops

When tests or reviews flag a problem, the Delivery PM can send it back for repair within the run's budget. In the current source, findings that need a decision appear as **issue cards**. Add your instructions, let the team handle a fix, or move eligible items to that project's list to solve later. [Phases and repair](docs/en/16-phase-runner.md)

![Security review findings for the member management app, shown as issue cards with follow-up actions](docs/assets/readme/goal-en.png)

## Hand-over across chats and agents

A fresh ChatGPT conversation can read saved work through MCP. To hand off to another tool, run `ccc-mcp task continue --target codex` and share the approved plan, existing changes, and next step. You can also configure a fallback tool for CLI quota exhaustion. [Workflow and recovery](docs/en/4-workflow.md)

### A real cross-session test

Claude Code implemented `slugify`. The user brought the handoff prompt to a new Codex conversation, which implemented `count_words` in the same repo and preserved the existing change. The user's local pytest run reported **2 passed**.

## Host evidence and strict review

- **Tests and changes.** Results include the host's test output and Git diffs, so you can inspect what actually ran and what changed.
- **Security review.** A workflow with a Security Reviewer can examine risks such as authentication and permissions before delivery. Findings backed by evidence can send work back for a fix or go to the operator for a decision. Coverage depends on the workflow and project settings. [Built-in workflows](docs/en/14-ai-team-and-roles.md)

## Quick start

1. **Install and open the console.**

   ```bash
   pip install -U ccc-mcp
   ccc-mcp ui
   ```

2. **Add a project.** Create one or add an existing folder on the Projects page. Enable write access when you're ready to allow changes and host tests. [Project setup guide](docs/en/3-first-project.md)
3. **Connect ChatGPT (both sides need setting up).** [Connection guide](docs/en/2-connect-chatgpt.md)
   1. On the [OpenAI Platform](https://platform.openai.com/settings/organization/tunnels), create a Tunnel, copy its `tunnel_...` ID, and get a [runtime API key](https://platform.openai.com/settings/organization/api-keys).
   2. In the console, open Settings (its "Where do I start?" card points you to this step), paste both and press Connect. Keep the terminal running `ccc-mcp ui` open.
   3. In [ChatGPT Plugins](https://chatgpt.com/plugins), add a custom MCP server named `ccc-mcp`: set Connection to **Tunnel**, pick the same ID, choose no authentication, create it, then install it.
   4. Start a **new conversation** and pick it with `@ccc-mcp`.
4. **Send a request.** In the connected ChatGPT conversation, try “Add name search to the member list, limited to members I can already see.” Open Tasks to follow it. Approve the plan locally for multi-phase Goals.

Start with the `chatgpt-only` profile, or install and sign in to Codex or Claude Code in Settings or with `ccc-mcp setup all`. ChatGPT, the Tunnel runtime key, and the optional CLIs follow their respective plan and usage terms. [Installation and sign-in](docs/en/1-install-and-sign-in.md)

## An AI team that sharpens the requirement

For “Add name search to the member list,” ChatGPT can open a **single task**. The analyst can spell out partial matches, empty searches, and whose records should be visible. The developer implements those criteria and the reviewer checks the result.

Customize the roles, order, AI tools, and review gates. [Teams and roles](docs/en/14-ai-team-and-roles.md)

### A recorded run

In `hello-demo`, “Turn this sum function into a service” went through analysis, design, review, and specification writing. The team produced a `SPEC.md` with API contracts, 18 requirements, and 12 open questions. The deliverable was a specification.

## Chat: ask Codex or Claude Code directly

*Current source.* Use the Chat tab for a direct conversation with Codex or Claude Code in your project, with support for file attachments, Skills, and local MCP tools. File changes update shared Context. Use a task when you want a team workflow with review and host verification. [Chat guide](docs/en/18-chat.md)

## Built-in assistant, if you have no Codex or Claude Code

*Current source.* Settings can install an agent that ccc-mcp runs itself, using the GitHub Copilot SDK. Give it a GitHub Copilot model or any model you reach with your own address and key (Ollama, LM Studio, OpenAI, Anthropic, Azure OpenAI). Keys go to the operating system's secure storage, and each kind of action (read, write, terminal, network, Git and others) is set to ask, allow or deny. It appears in Chat, listed as Copilot SDK, next to Codex and Claude Code. [Built-in assistant guide](docs/en/20-built-in-agent.md)

## Your own harness, portable

*Current source.* Export your Skills, MCP settings, and a team template from Settings, then import them on another computer. The bundle excludes project data, sign-in details, and keys. [Configuration guide](docs/en/5-configuration.md)

## Skills and local MCP servers

Use `ccc-mcp skill install` to give roles a `SKILL.md`. The current source also lets you search and install Skills from the console, let ChatGPT delegate a Skill to a local CLI, or enable local MCP tools such as Codebase Memory. [Skills and MCP guide](docs/en/6-skills.md)

## The meeting room

Open a task to see each role's reply, the current step, and what's holding it up. Pause, send a correction, or ask a particular role to redo its step before the rest of the workflow continues.

![Meeting room for a standalone task, showing the role sequence, the user's request, and the analyst's reply](docs/assets/readme/chat-en.png)

## Web console

Run `ccc-mcp ui` to follow Goals, single tasks, and open issues on the Tasks page. Use Projects to configure the team, permissions, and tests, and the [Project memory](#structured-shared-context) tab to read or edit shared Context. The CLI works with the same project state. [CLI reference](docs/en/8-cli-reference.md)

Settings is one page in four parts: ChatGPT, the AI tools on this computer, the optional built-in assistant, and backup. A short "Where do I start?" guide at the top sends a first-time user to the right part and shows which ones are already set up. [Settings guide](docs/en/19-settings-page.md)

![Settings page with the start guide, the jump bar and the ChatGPT connection part](docs/assets/readme/settings-en.png)

## Release status

| Version | Included |
| --- | --- |
| [PyPI 0.5.0](https://pypi.org/project/ccc-mcp/0.5.0/) | Multi-role workflows, meeting room, shared Context, handoffs, host tests, and multi-phase Goal planning and execution. |
| Current source | Also includes direct Chat, issue cards and deferral, automatic test repair, mid-run tool changes, the Skills & MCP console, the Project memory UI, harness import/export, CLI update checks, the built-in assistant, and the guided Settings page. Run `pip install -e .` from a clone. |

## Security boundary

Local write authorization lets ccc-mcp modify the project and run its configured tests. Codex uses its configured sandbox. Claude Code's tool restrictions do not provide equivalent OS isolation. [Reliability and security](docs/en/7-reliability-and-security.md)

## Documentation

[English documentation](docs/en/README.md) · [繁體中文文件](docs/ch/README.md)

## Roadmap

Run single-task workflows through a standalone entry point, and publish more anonymized, checkable end-to-end Goal records — in the style of the Go CLI case above — covering different project types.

## Development

Requires Python 3.11 or newer. Real-agent tests are opt-in and require locally installed, signed-in CLIs. [Installation and testing](docs/en/1-install-and-sign-in.md)

```bash
python3.11 -m pytest -q
python3.11 -m pytest -q -m "not integration and not real_agents"
```

## Releasing

Start **Release** manually from `main` and enter the version in the form without a `v` prefix. The workflow runs tests and package checks before tagging and publishing to GitHub Releases and PyPI.
