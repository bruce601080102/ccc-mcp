![ccc-mcp. A photographer frames the night train as a passenger waits on the platform.](docs/assets/readme/express.png)

<h1 align="center">Pick up where you left off</h1>

<p align="center"><strong>Codex · Claude Code · GitHub Copilot</strong><br>
One local workspace for your AI team, from handoff to sign-off.</p>
<p align="center">Tests · Security · Design · Usability</p>
<p align="center"><a href="README_ZH.md">繁體中文</a> · <a href="#quick-start">Quick start</a> · <a href="#web-console">Architecture</a> · <a href="docs/en/README.md">Docs</a></p>

## One railway, six designs

Choose a departure and watch the lake change from moonlight to sunset. Pick a party size and collect a souvenir ticket.

We ran [the same brief](docs/assets/rail/brief.txt) through Claude Code directly, ccc-mcp project chat, and a staged Goal, all at medium effort. Read across each row to compare workflows. Click any image to enlarge.

**Top row** · Opus 5.5, four passengers at sunset. **Bottom row** · Haiku 5.5, one passenger by moonlight.

| Direct<br>Claude Code | ccc-mcp<br>Project chat | ccc-mcp<br>Goal |
|:---:|:---:|:---:|
| **Opus 5.5**<br>[![Direct Claude Code · Opus 5.5](docs/assets/rail/opus-native-sunset.webp)](docs/assets/rail/opus-native-sunset.webp) | **Opus 5.5**<br>[![ccc-mcp Project chat · Opus 5.5](docs/assets/rail/opus-ccc-sunset.webp)](docs/assets/rail/opus-ccc-sunset.webp) | **Opus 5.5**<br>[![ccc-mcp Goal · Opus 5.5](docs/assets/rail/opus-goal-sunset.webp)](docs/assets/rail/opus-goal-sunset.webp) |
| **Haiku 5.5**<br>[![Direct Claude Code · Haiku 5.5](docs/assets/rail/haiku-native.webp)](docs/assets/rail/haiku-native.webp) | **Haiku 5.5**<br>[![ccc-mcp Project chat · Haiku 5.5](docs/assets/rail/haiku-ccc.webp)](docs/assets/rail/haiku-ccc.webp) | **Haiku 5.5**<br>[![ccc-mcp Goal · Haiku 5.5](docs/assets/rail/haiku-goal.webp)](docs/assets/rail/haiku-goal.webp) |

[Try all six booking sites offline](docs/assets/rail/rail.zip) · [Mobile views and test notes](docs/assets/rail/README.md)

## Quick start

With [Python 3.11+](https://www.python.org/downloads/) and [Git](https://git-scm.com/downloads/) installed, run these two commands in a Python virtual environment.

```bash
python -m pip install -U ccc-mcp
ccc-mcp ui
```

<details>
<summary>Setup for macOS, Linux, and Windows</summary>

**macOS / Linux**

```bash
python3 -m venv ~/.venvs/ccc-mcp
source ~/.venvs/ccc-mcp/bin/activate
python -m pip install -U ccc-mcp
ccc-mcp ui
```

**Windows PowerShell**

```powershell
py -3 -m venv "$HOME\ccc-env"
& "$HOME\ccc-env\Scripts\python.exe" -m pip install -U ccc-mcp
& "$HOME\ccc-env\Scripts\ccc-mcp.exe" ui
```

Next time on macOS or Linux, run the `source` line and then `ccc-mcp ui`. On Windows, run just the last line.

</details>

Keep the terminal open and follow the full URL it prints. In Settings, sign in to [Codex or Claude Code](docs/en/1-install-and-sign-in.md), or connect [GitHub Copilot](docs/en/20-built-in-agent.md). Create a project and send your first brief in Chat.

<details>
<summary>Try the latest source and set project permissions</summary>

The commands above install the PyPI release. To try the latest features shown here, run `python -m pip install -e .` in the source directory, then start `ccc-mcp ui`.

Only enable writing for projects you trust. Local AI tools can run commands with access beyond the project folder. Model providers receive the content required for the task and apply your account's usage rates. [Permissions and data](docs/en/7-reliability-and-security.md)

</details>

## Web console

**Start today where you stopped yesterday.** Switch AI tools and ccc-mcp brings the relevant decisions and project history along. Inspect file changes, tool calls, tests, and token usage in one place.

[![Architecture. Requests arrive through the local console or MCP. Three modes share project history and tools, then verify and deliver the work.](docs/assets/readme/architecture-en.svg)](docs/assets/readme/architecture-en.svg)

- **[Project chat](docs/en/18-chat.md)** for a first draft and quick edits as you go.
- **[Single task](docs/en/14-ai-team-and-roles.md)** for a team to analyze, build, test, and review one deliverable.
- **[Staged Goal](docs/en/15-goal-planner.md)** for work you want to plan up front, track by phase, and verify as a whole.

The console can suggest a mode locally without a model call. When the conversation is ready to become a task, confirm the proposal to carry the brief forward. [Follow the workflow](docs/en/4-workflow.md)

## Four ways to check a ticket

<img src="docs/assets/readme/engineer.png" width="64" align="left" alt="">

**The engineer runs the tests**<br>
Four sunset tickets should cost NT$2,080. Set a test command for the project and inspect the command, its output, and the actual changes together.

<br clear="left">

<img src="docs/assets/readme/guard.png" width="64" align="left" alt="">

**The guard reviews security**<br>
Could booking details end up in a log? Add a read-only security review to a Goal. Inspect the risks and score, then select which findings to send to a follow-up Goal.

<br clear="left">

<img src="docs/assets/readme/photographer.png" width="64" align="left" alt="">

**The photographer looks at the design**<br>
Do you notice the train or the fare first? Click **Review this work** beside a file in project chat to see six visual scores and [compare versions](docs/assets/readme/review-en.png).

<br clear="left">

<img src="docs/assets/readme/passenger.png" width="64" align="left" alt="">

**The passenger tries it for the first time**<br>
Can a first-time visitor get a ticket on a phone? The first-use check follows the brief at desktop and mobile widths. Each finding comes with a screenshot, steps to reproduce it, and a next action.

<br clear="left">

<details>
<summary>See a visual review in project chat, from the six-axis score to each slide</summary>

![Reviewing a shadow theatre deck in project chat](docs/assets/readme/tour-en.gif)

</details>

<details>
<summary>Which files can I review? What else does the first-use check do?</summary>

**Visual review** works with supported previews of HTML, slides, Word documents, and PDFs. Click to run Haiku 5.5 through Claude Code on desktop and mobile first screens or rendered pages. Each chat keeps the last ten rated versions and leaves your files intact.

**First-use checks** run after verification for single tasks and workflows, and once at final verification for staged Goals. Matching work and check settings can reuse a previous result.

- **Websites** get a desktop and mobile walkthrough, including form defaults and invalid input. Eligible projects can receive one automatic fix and a focused recheck.
- **Slides and documents** get a review of numbers, steps, and layout on up to 30 rendered pages per file. **Spreadsheets** get checks for broken formulas, missing rows in totals, and clipped values. Send the evidence straight to a follow-up task.

Use Chrome or Edge, a signed-in Claude Code or Codex, and a compatible renderer for office files. The report lists the pages reviewed.

</details>

## Take your setup with you

Share a Skill across tools in [Skills & MCP](docs/en/6-skills.md) or turn a VS Code Copilot prompt into a reusable Skill. The [built-in assistant](docs/en/20-built-in-agent.md) can import custom model groups from VS Code Copilot JSON.

In [Settings → Backup](docs/en/5-configuration.md#your-harness-export-and-import), pack Skills, MCP settings, and team templates into one ZIP. On the next computer, preview the contents, import them, then connect your accounts and local tools.

You can also connect [ChatGPT](docs/en/2-connect-chatgpt.md) and [other clients](docs/en/mcp-clients.md) to the same project over MCP.

## One darkroom, seven briefs

Four workflows took on the same jobs, from a class booking site to a darkroom game and a business presentation. Across 112 deliveries, **all 28 ccc-mcp runs passed their assigned checks**.

[Explore the results and artifacts](docs/assets/field-test/RESULTS.md) · [Download the games](docs/assets/field-test/darkroom.zip) · [Try both film calculators](docs/assets/readme/film-demo.zip)

---

[Docs](docs/en/README.md) · [Other MCP clients](docs/en/mcp-clients.md) · [CLI](docs/en/8-cli-reference.md) · [Code benchmarks](benchmarks/swebench-verified/README.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
