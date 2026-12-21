# ccc-mcp

**Start a change with Claude Code and pick it up with Codex.** Open the local console to see what changed, which tests passed and what still needs attention. The built-in MCP server lets compatible clients work with the same project records.

[English guide](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/en/README.md) · [繁體中文使用手冊](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/ch/README.md) · [GitHub](https://github.com/bruce601080102/ccc-mcp)

## Install and start

You need Python 3.11 or newer and Git. Run these commands in a terminal.

**macOS or Linux**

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

Keep the terminal open and visit the local URL it prints. To start again, repeat the activation and launch commands on macOS or Linux, or just the last command on Windows.

## Try it in a project

1. In **Projects**, add a trusted project or create a practice folder. To use project chat, choose **Enable write**, check the path and type the confirmation shown.
2. In **Settings → Local CLI**, install and sign in to Codex or Claude Code. Gemini CLI is an optional beta.
3. In **Chat**, select the project and a tool. Try asking “How do I run this project's tests? Show me where you found the command.”

Already using [ChatGPT](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/en/2-connect-chatgpt.md) or [another MCP client](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/en/mcp-clients.md)? You can connect it to your project and ask the same question there.

The console suggests **project chat** for questions, a **single task** for a specific change or a **GOAL** for work that needs several stages. You can switch before sending. The suggestion runs locally. The AI tool you choose may send project content to its provider and use your quota.

![Local console showing tasks and their progress](https://raw.githubusercontent.com/bruce601080102/ccc-mcp/main/docs/assets/readme/tasks-en.png)

AI tools can edit files and run commands. Review the [permission guide](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/en/7-reliability-and-security.md) before using them in a sensitive project.

## See what it produces

[Compare 112 runs across seven tasks](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/assets/field-test/RESULTS.md) with the original prompts, finished files, test results, token counts and timings. Or [try the four darkroom games](https://github.com/bruce601080102/ccc-mcp#darkroom-game) without installing ccc-mcp.

If ccc-mcp helps you finish a project, [give it a star on GitHub](https://github.com/bruce601080102/ccc-mcp). You'll find the source code and documentation there too.
