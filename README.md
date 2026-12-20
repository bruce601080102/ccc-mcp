# ccc-mcp

**English** · [繁體中文](README_ZH.md) · [Quick start](#quick-start) · [Compare](#four-ways-to-run-the-same-brief) · [Slides](#where-did-march-come-from) · [Game](#darkroom-game) · [112 runs](docs/assets/field-test/RESULTS.md) · [Docs](docs/en/README.md)

**Keep one project moving across ChatGPT, Codex and Claude Code.** See which files changed and which tests passed in a local console. Switch tools and pick up where you left off.

[![All 28 ccc-mcp outputs passed their checks, using 10.1% fewer total tokens including cache than using Codex or Claude Code directly. Actual site, game and slide on the right.](docs/assets/field-test/cover-en.jpg)](docs/assets/field-test/RESULTS.md)

## Four ways to run the same brief

We gave the same prompt to Codex or Claude Code directly and through ccc-mcp, Orca and Vibe Kanban. Each route ran 28 times across seven briefs, two models and two Skill settings. Token totals include cache reads.

| Route | Pass | Tokens | Seconds |
|---|---:|---:|---:|
| **ccc-mcp** | **28/28** | **3,795,382** | 2,978.77 |
| Codex or Claude Code used directly | 27/28 | 4,221,772 | **2,809.78** |
| Orca | 27/28 | 7,077,992 | 3,280.21 |
| Vibe Kanban | **28/28** | 10,307,973 | 3,344.43 |

All 28 outputs passed their checks with both ccc-mcp and Vibe Kanban. The ccc-mcp runs used **63.2% fewer total tokens** than Vibe Kanban. Compared with using Codex or Claude Code directly, ccc-mcp used **10.1% fewer total tokens**, used 15.2% more after excluding cache reads and took 168.99 seconds longer.

[Rankings](docs/assets/field-test/comparison-en.png) · [Results by model and Skill setting](docs/assets/field-test/RESULTS.md) · [Raw CSV](docs/assets/field-test/metrics.csv)

## Where did March come from?

> 第一頁說明 2026 年 10 月 32 人、11 月 48 人、12 月 60 人，視覺比較三月人次與變化。

The brief gave attendance for October, November and December. In Chinese, “三月” can also mean March. With the same Claude Code model and slide Skill, Claude Code on its own added an empty March column. The ccc-mcp version plotted just the three supplied months and called out the slowing growth rate.

| Claude Code on its own | Via ccc-mcp |
|:---|:---|
| [![An extra March column](docs/assets/field-test/direct-1.png)](docs/assets/field-test/direct-1.png) | [![October through December with growth rates](docs/assets/field-test/ccc-1.png)](docs/assets/field-test/ccc-1.png) |
| [Original deck](docs/assets/field-test/direct.pptx) | [Original deck](docs/assets/field-test/ccc.pptx) |

The ccc-mcp deck took 124 seconds longer. [Compare slide two and token use](docs/assets/field-test/RESULTS.md#examples)

## Darkroom game

**The first shot landed. The second missed. Can you tell from the film alone?**

All four runs used `claude-haiku-5-5` on `high` with the same `design` Skill. Press Space when the moving light enters the target. You get three shots. Each strip shows one point after two shots. Open it for the full screen.

| Claude Code on its own | ccc-mcp |
|:---|:---|
| [![Claude Code on its own · A mountain appears on a hit. A miss leaves a blank frame.](docs/assets/field-test/darkroom/direct-film.png)](docs/assets/field-test/darkroom/direct-desktop.png) | [![ccc-mcp · The sunset fills with color. The lighthouse stays hazy.](docs/assets/field-test/darkroom/ccc-film.png)](docs/assets/field-test/darkroom/ccc-desktop.png) |
| A mountain appears on a hit. A miss leaves a blank frame. | The sunset fills with color. The lighthouse stays hazy. |
| **Orca** | **Vibe Kanban** |
| [![Orca · A bright halo fills the first frame. The second barely glows.](docs/assets/field-test/darkroom/orca-film.png)](docs/assets/field-test/darkroom/orca-desktop.png) | [![Vibe Kanban · Light sweeps over blue hills. The score and miss appear below.](docs/assets/field-test/darkroom/vk-film.png)](docs/assets/field-test/darkroom/vk-desktop.png) |
| A bright halo fills the first frame. The second barely glows. | Light sweeps over blue hills. The score and miss appear below. |

**The ccc-mcp version stands out most for its film development effect and interactive feedback.** The sunset slowly develops in color, the lighthouse clouds over and the bamboo grove stays in negative. You can tell which shot landed, which missed and how many you have left without checking the score.

All four passed 16 desktop and mobile checks. On this brief, ccc-mcp took the longest, Claude Code on its own finished fastest and Vibe Kanban used the fewest tokens.

[Download all four offline games](docs/assets/field-test/darkroom.zip) · [Mobile views, tokens and timing](docs/assets/field-test/RESULTS.md#darkroom-game)

## How it works

[![ccc-mcp architecture. Requests enter through the console or MCP. Project chat, single tasks and multi-stage GOALs share relevant decisions, fixes and tools. The console tracks progress and verification results.](docs/assets/readme/architecture-en.svg)](docs/assets/readme/architecture-en.svg)

- **Find the working directory.** When nested Git repositories share a filename, the requested path tells development and verification which repository to use.
- **Load relevant instructions.** Long Skills can start with a section index. Point to a project guide and ccc-mcp avoids adding another copy from your global library.
- **Reuse evidence.** The host checks files, working directory, commands, environment and dependencies before reusing a passing test result.

## Quick start

Install [Python 3.11+](https://www.python.org/downloads/) and [Git](https://git-scm.com/downloads/). Open a terminal and choose your system. These commands keep ccc-mcp in its own environment, separate from your project dependencies.

**macOS / Linux**

```bash
git --version
python3 --version
python3 -m venv ~/.venvs/ccc-mcp
source ~/.venvs/ccc-mcp/bin/activate
python -m pip install -U ccc-mcp
ccc-mcp ui
```

**Windows PowerShell**

```powershell
git --version
py -3 --version
py -3 -m venv "$HOME\ccc-env"
& "$HOME\ccc-env\Scripts\python.exe" -m pip install -U ccc-mcp
& "$HOME\ccc-env\Scripts\ccc-mcp.exe" ui
```

Keep the terminal open and visit the local URL it prints. Look for **Projects** and **Settings**. Next time, run the `source` line and `ccc-mcp ui` on macOS or Linux. On Windows, repeat just the last line.

> This installs the PyPI release. This page shows the current source. For features missing from your release, use **Code → Download ZIP** on GitHub and extract the archive. From the folder containing `pyproject.toml`, follow the same steps with `-e .` in place of `-U ccc-mcp`. Restart the console after updates. [Installation guide](docs/en/1-install-and-sign-in.md)

### 1. Create a practice project

Under **Projects**, create an empty project called `hello-demo` or add an existing folder. To let AI edit files and run commands, select **Enable write**, check the path and type the confirmation shown. Only grant access to trusted projects. Tool restrictions in Claude Code and Gemini CLI do not fully isolate it from your system. [Security boundaries](docs/en/7-reliability-and-security.md)

### 2. Choose one connection

**Codex, Claude Code or Gemini CLI (optional beta)** — Install and sign in to one tool under **Settings → Local CLI**. In **Chat**, pick `hello-demo`, start a chat and choose the tool and model. Gemini CLI manages its own thinking level. [Chat guide](docs/en/18-chat.md)

**Only using ChatGPT?** You can skip installing a local CLI. Check that your account supports Tunnels and custom MCP connections.

1. Create a Tunnel on [OpenAI Platform](https://platform.openai.com/settings/organization/tunnels). Copy its ID and prepare a [runtime API key](https://platform.openai.com/settings/organization/api-keys).
2. In local **Settings**, choose `chatgpt-only`, enter the Tunnel ID and key, and press **Connect**. Keep the key out of chats and repositories.
3. In [ChatGPT Plugins](https://chatgpt.com/plugins), add a custom MCP server named `ccc-mcp`. Select **Tunnel**, choose the same ID, set authentication to none, then create and install it.
4. Start a new chat and select `@ccc-mcp`. Your providers' plan limits apply. [Connection and troubleshooting](docs/en/2-connect-chatgpt.md)

**Claude Desktop, Claude.ai, Gemini or another MCP client?** [Connect to the same projects](docs/en/mcp-clients.md) locally or through HTTPS and OAuth. Web access depends on your account and region.

### 3. Make your first file

Paste this into the chat you chose. No extra Skill is required.

> In hello-demo, create hello.py that prints only Hello, World! Run it once and show me the actual output.

Open the project folder and check for `hello.py` and the expected output. If you only see a reply, check the project path, write access and connection. [First project](docs/en/3-first-project.md)

## Web console

Select **Tasks → New task** and describe the work. The console suggests project chat, a single task or a full GOAL and explains why. You can switch before starting without retyping. The suggestion runs locally and uses no AI quota.

Project chat also suggests a mode as you type. “Go ahead with that plan” uses the recent discussion. Tasks and GOALs carry over relevant decisions and show progress and open issues in the conversation. Extra checks can take more time and tokens. Unsent drafts on the Tasks page stay in this browser.

![Local console with a demo membership project and a separate search task](docs/assets/readme/tasks-en.png)

- **One quick edit** · Use Chat to follow commands and file changes. Type `/` to pick a [Skill](docs/en/6-skills.md). Chat skips the multi-role review process.
- **A change that needs review** · Create a task, configure the project test command and follow the [team](docs/en/14-ai-team-and-roles.md). Check host results and diffs, and add a security review when needed.
- **A larger project** · Review the phases and acceptance criteria of a [Goal](docs/en/15-goal-planner.md) before approving it locally. Track blockers on issue cards and resume with project memory or a [handoff](docs/en/4-workflow.md).

[Selected SWE-bench cases](benchmarks/swebench-verified/README.md) · [Built-in assistant](docs/en/20-built-in-agent.md) · [CLI](docs/en/8-cli-reference.md) · [Changes](CHANGELOG.md) · [MIT](LICENSE)
