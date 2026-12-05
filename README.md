<p align="center">
  <img src="docs/assets/logo.jpg" alt="ccc-mcp logo" width="120">
</p>

# ccc-mcp

**English** | [繁體中文](README_ZH.md)

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

### Give one request to a whole AI development team.

Start work in ChatGPT. Let an analyst, designer, developer, and reviewer take it from there. Follow the work, test results, and open issues in your local console. Roles can run on ChatGPT, Codex, or Claude Code.

- **Build a project from scratch.** “Build a member management app” becomes a Goal. See the phases, deliverables, and acceptance criteria before approving the plan.
- **Ship a focused change.** “Add name search to the member list” becomes a single task. The team turns the request into requirements it can implement and review, updating shared Context as it works.
- **See what needs fixing before launch.** The host runs the project's tests. Add a security review to flag code risks and surface findings that need attention as issue cards on the Goal.

[Quick start](#quick-start) · [Release status](#release-status) · [Documentation](docs/en/README.md)

![Local Tasks page showing a member management Goal with three phases and a standalone member search task](docs/assets/readme/tasks-en.png)

*Screenshots show the current local console with a scripted demo project.*

## At a glance

| What you need | How ccc-mcp handles it |
| --- | --- |
| Take a large request from plan to acceptance | A [Goal](#goals-one-request-many-verified-phases) breaks it into phases and runs them in dependency order. |
| Hand off a focused change | A [single task](#an-ai-team-that-sharpens-the-requirement) gives the team a place to clarify, build, and review. Follow it in the [meeting room](#the-meeting-room). |
| See what shipped and what's still open | [Host tests, Git diffs, and issue cards](#host-evidence-and-strict-review) record the evidence and the remaining work. |
| Pick up in another chat or tool | [Shared Context and handoffs](#hand-over-across-chats-and-agents) carry the approved plan, evidence, and next step. |

## Quick start

1. **Install and open the console.**

   ```bash
   pip install -U ccc-mcp
   ccc-mcp ui
   ```

2. **Add a project.** Create one or add an existing folder on the Projects page. Enable write access when you're ready to allow changes and host tests. [Project setup guide](docs/en/3-first-project.md)
3. **Connect ChatGPT.** Create a Tunnel on the OpenAI Platform and connect it from Settings. [Connection guide](docs/en/2-connect-chatgpt.md)
4. **Send a request.** In the connected ChatGPT conversation, try “Add name search to the member list, limited to members I can already see.” Open Tasks to follow it. Approve the plan locally for multi-phase Goals.

Start with the `chatgpt-only` profile, or install and sign in to Codex or Claude Code in Settings or with `ccc-mcp setup all`. ChatGPT, the Tunnel runtime key, and the optional CLIs follow their respective plan and usage terms. [Installation and sign-in](docs/en/1-install-and-sign-in.md)

## Structured shared Context

Each task keeps its requirement, acceptance criteria, original role reports, and the version and approval record for its plan. Every role receives the same project Context. Work updates it through patches that cite their sources.

SQLite stores the history, and `.ccc-mcp/` provides readable Markdown in the project. A handoff identifies the approved plan, host test results, current Git state, and next step. [Context reference](docs/en/10-technical-reference.md#context)

## An AI team that sharpens the requirement

For “Add name search to the member list,” ChatGPT can open a **single task**. The analyst can spell out partial matches, empty searches, and whose records should be visible. The developer implements those criteria and the reviewer checks the result. With **Meeting Mode** enabled, the developer can ask the analyst before writing code and bring decisions back to you.

Customize the roles, order, AI tools, and review gates. [Teams and roles](docs/en/14-ai-team-and-roles.md) · [Meeting Mode](docs/en/13-meeting-mode-walkthrough.md)

### A recorded run

In `hello-demo`, “Turn this sum function into a service” went through analysis, design, review, and specification writing. The team produced a `SPEC.md` with API contracts, 18 requirements, and 12 open questions. The deliverable was a specification.

## Goals: one request, many verified phases

ChatGPT opens a **Goal** for larger work or work that takes multiple rounds of testing. A new member management app could have three phases: set up the data model and sign-in, build member management, then verify permissions and launch criteria. Each phase shows deliverables, dependencies, and acceptance criteria before work starts.

**Plan → approve locally → run and test each phase → verify the whole Goal.** A software Goal needs write authorization, a Git baseline, and a configured test command. A phase can use a team that includes security review. [Goal planning](docs/en/15-goal-planner.md) · [Whole-Goal execution](docs/en/17-goal-run.md)

### When a stage stops

When tests or reviews flag a problem, the Delivery PM can send it back for repair within the run's budget. In the current source, findings that need a decision appear as **issue cards**. Add your instructions, let the team handle a fix, or move eligible items to that project's list to solve later. [Phases and repair](docs/en/16-phase-runner.md)

![Security review findings for the member management app, shown as issue cards with follow-up actions](docs/assets/readme/goal-en.png)

## Chat: ask Codex or Claude Code directly

*Current source.* Use the Chat tab for a direct conversation with Codex or Claude Code in your project, with support for file attachments, Skills, and local MCP tools. File changes update shared Context. Use a task when you want a team workflow with review and host verification. [Chat guide](docs/en/18-chat.md)

## Your own harness, portable

*Current source.* Export your Skills, MCP settings, and a team template from Settings, then import them on another computer. The bundle excludes project data, sign-in details, and keys. [Configuration guide](docs/en/5-configuration.md)

## Skills and local MCP servers

Use `ccc-mcp skill install` to give roles a `SKILL.md`. The current source also lets you search and install Skills from the console, let ChatGPT delegate a Skill to a local CLI, or enable local MCP tools such as Codebase Memory. [Skills and MCP guide](docs/en/6-skills.md)

## The meeting room

Open a task to see each role's reply, the current step, and what's holding it up. Pause, send a correction, or ask a particular role to redo its step before the rest of the workflow continues.

![Meeting room for a standalone task, showing the role sequence, the user's request, and the analyst's reply](docs/assets/readme/chat-en.png)

## Host evidence and strict review

- **Tests and changes.** Results include the host's test output and Git diffs, so you can inspect what actually ran and what changed.
- **Security review.** A workflow with a Security Reviewer can examine risks such as authentication and permissions before delivery. Findings backed by evidence can send work back for a fix or go to the operator for a decision. Coverage depends on the workflow and project settings. [Built-in workflows](docs/en/14-ai-team-and-roles.md)

## Hand-over across chats and agents

A fresh ChatGPT conversation can read saved work through MCP. To hand off to another tool, run `ccc-mcp task continue --target codex` and share the approved plan, existing changes, and next step. You can also configure a fallback tool for CLI quota exhaustion. [Workflow and recovery](docs/en/4-workflow.md)

### A real cross-session test

Claude Code implemented `slugify`. The user brought the handoff prompt to a new Codex conversation, which implemented `count_words` in the same repo and preserved the existing change. The user's local pytest run reported **2 passed**.

## Web console

Run `ccc-mcp ui` to follow Goals, single tasks, and open issues on the Tasks page. Use Projects to configure the team, permissions, and tests. The CLI works with the same project state. [CLI reference](docs/en/8-cli-reference.md)

## Release status

| Version | Included |
| --- | --- |
| [PyPI 0.5.0](https://pypi.org/project/ccc-mcp/0.5.0/) | Multi-role workflows, meeting room, shared Context, handoffs, host tests, and multi-phase Goal planning and execution. |
| Current source | Also includes direct Chat, issue cards and deferral, automatic test repair, mid-run tool changes, the Skills & MCP console, and harness import/export. Run `pip install -e .` from a clone. |

## Proof: three selected SWE-bench Verified cases

In ChatGPT-only mode, ccc-mcp resolved three selected Astropy cases through iterative repair, verified by local runs of the official evaluation harness. [Method and evidence](benchmarks/swebench-verified/README.md) · [12907](benchmarks/swebench-verified/12907-report.json) · [13236](benchmarks/swebench-verified/13236-report.json) · [13398](benchmarks/swebench-verified/13398-report.json)

## Security boundary

Local write authorization lets ccc-mcp modify the project and run its configured tests. Codex uses its configured sandbox. Claude Code's tool restrictions do not provide equivalent OS isolation. [Reliability and security](docs/en/7-reliability-and-security.md)

## Documentation

[English documentation](docs/en/README.md) · [繁體中文文件](docs/ch/README.md)

## Roadmap

Run single-task workflows through a standalone entry point and record a complete Goal run with real models.

## Development

Requires Python 3.11 or newer. Real-agent tests are opt-in and require locally installed, signed-in CLIs. [Installation and testing](docs/en/1-install-and-sign-in.md)

```bash
python3.11 -m pytest -q
python3.11 -m pytest -q -m "not integration and not real_agents"
```

## Releasing

Start **Release** manually from `main` and enter the version in the form without a `v` prefix. The workflow runs tests and package checks before tagging and publishing to GitHub Releases and PyPI.
