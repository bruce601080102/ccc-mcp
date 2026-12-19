# ccc-mcp

**English** · [繁體中文](README_ZH.md) · [Quick start](#quick-start) · [How it works](#how-it-works) · [Gallery](SHOWCASE.md) · [Benchmark](BENCHMARK.md) · [Docs](docs/en/README.md)

**Pick up the same project in ChatGPT, Codex or Claude Code.** Review the plan, follow file changes and check test results in a local console. When you switch tools, the next one can see what you asked for, what passed and what still needs work.

[![Island Darkroom workshop selector, film exposure game and quarterly attendance slide](docs/assets/studio/cover.jpg)](SHOWCASE.md)

*What would it take to run a weekend photography studio?* We gave two tools seven briefs, from a booking page to a month-end spreadsheet. Each tool tackled each brief four ways. [See the work](SHOWCASE.md) · [Read the original prompts](BENCHMARK.md#casebook-題目與逐筆結果)

| Same briefs | Direct | ccc-mcp |
|---|---:|---:|
| Passed the specified checks | 27 / 28 | **28 / 28** |
| Total tokens including cache | 3,364,717 | **2,213,239** (34.2% fewer) |
| Sum of run times | 1,804.11 s | **1,750.16 s** (3.0% less) |

## How it works

1. **Find the right file.** When two repositories contain a file with the same name, ccc-mcp checks the requested path for nested Git roots and tells the agent where to look.
2. **Reuse instructions.** ccc-mcp can select relevant Skill sections and reuse unchanged guidance in the same session while keeping the original request and constraints.
3. **Check before repeating work.** The host can reuse a passing test result only when the files, command, working directory, environment and dependencies still match.

**Almost all the token savings came from fewer cached reads.** Output volume barely changed, and total run time fell just 3%.

![Cached reads fell 43.1%, uncached input fell 3.0% and output rose 0.9%.](docs/assets/studio/tokens-en.svg)

## Seven briefs

On Dec 19, 2026, we tested Codex and Claude Code with and without Skills, once per combination. Negative values mean fewer tokens or less time than direct runs.

| Brief & gallery | Tokens | Time |
|---|---:|---:|
| [Booking page](SHOWCASE.md#ui) | -58.2% | -5.1% |
| [Darkroom game](SHOWCASE.md#game) | -11.1% | -16.7% |
| [Slide deck](SHOWCASE.md#slides) | +17.8% | +16.8% |
| [Word & Excel](SHOWCASE.md#office) | -48.3% | +14.4% |
| [Invitation & flowchart](SHOWCASE.md#creative) | -5.2% | +4.7% |
| [Python function](SHOWCASE.md#code) | -33.6% | +0.9% |
| [Nested Git project](SHOWCASE.md#project) | -23.7% | -12.8% |

Open a brief to compare all four outputs. These runs cannot isolate each feature’s contribution, measure general reasoning ability or predict your bill. [Method and data](BENCHMARK.md)

**Giving a demo?** Show the web designs before revealing [the four Codex token counts](BENCHMARK.md#ui). Then open [the slide decks](SHOWCASE.md#slides) and ask why one missed the brief even though the bars were correct.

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

Under **Projects**, create an empty project called `hello-demo` or add an existing folder. To let AI edit files and run commands, select **Enable write**, check the path and type the confirmation shown. Only grant access to trusted projects. Claude Code's tool restrictions do not fully isolate it from your system. [Security boundaries](docs/en/7-reliability-and-security.md)

### 2. Choose one connection

**Already use Codex or Claude Code?** Open **Settings** and check that one is installed and signed in. In **Chat**, pick `hello-demo`, start a chat and choose the tool and model. Leave reasoning at its default and move to step 3. [Chat guide](docs/en/18-chat.md)

**Only using ChatGPT?** You can skip both CLIs. Check that your account supports Tunnels and custom MCP connections.

1. Create a Tunnel on [OpenAI Platform](https://platform.openai.com/settings/organization/tunnels). Copy its ID and prepare a [runtime API key](https://platform.openai.com/settings/organization/api-keys).
2. In local **Settings**, choose `chatgpt-only`, enter the Tunnel ID and key, and press **Connect**. Keep the key out of chats and repositories.
3. In [ChatGPT Plugins](https://chatgpt.com/plugins), add a custom MCP server named `ccc-mcp`. Select **Tunnel**, choose the same ID, set authentication to none, then create and install it.
4. Start a new chat and select `@ccc-mcp`. Your providers' plan limits apply. [Connection and troubleshooting](docs/en/2-connect-chatgpt.md)

### 3. Make your first file

Paste this into the chat you chose. No extra Skill is required.

> In hello-demo, create hello.py that prints only Hello, World! Run it once and show me the actual output.

Open the project folder and check for `hello.py` and the expected output. If you only see a reply, check the project path, write access and connection. [First project](docs/en/3-first-project.md)

## Web console

![Local console with a demo membership project and a separate search task](docs/assets/readme/tasks-en.png)

- **One quick edit** · Use Chat to follow commands and file changes. Type `/` to pick a [Skill](docs/en/6-skills.md). Chat skips the multi-role review process.
- **A change that needs review** · Create a task, configure the project test command and follow the [team](docs/en/14-ai-team-and-roles.md). Check host results and diffs, and add a security review when needed.
- **A larger project** · Review the phases and acceptance criteria of a [Goal](docs/en/15-goal-planner.md) before approving it locally. Track blockers on issue cards and resume with project memory or a [handoff](docs/en/4-workflow.md).

[Selected SWE-bench cases](benchmarks/swebench-verified/README.md) · [Built-in assistant](docs/en/20-built-in-agent.md) · [CLI](docs/en/8-cli-reference.md) · [Changes](CHANGELOG.md) · [MIT](LICENSE)
