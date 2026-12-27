![ccc-mcp night train](https://raw.githubusercontent.com/bruce601080102/ccc-mcp/main/docs/assets/readme/express.png)

# ccc-mcp

**Switch AI tools without repeating yourself.** Set a rule in Claude Code, change it in Codex and ask about it in a fresh chat. ccc-mcp keeps a shared project history on your computer, retrieves relevant decisions and shows which records came along.

You can also use a [local model in Ollama or LM Studio](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/en/1-install-and-sign-in.md) through Codex. The built-in MCP server lets other compatible clients query the same project.

[繁體中文介紹與安裝方式](https://github.com/bruce601080102/ccc-mcp/blob/main/README_ZH.md)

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

## Try it in three fresh chats

In **Settings → Local CLI**, sign in to Codex or Claude Code. Add a trusted practice folder in **Projects**, choose **Enable write** and confirm the path. In **Chat**, pick the project. Start a new chat for each prompt. If you use both tools, switch for the second chat and switch back for the third.

1. “The refund fee is $17. Refunds cannot go below zero. Remember this without editing files.”
2. “Change the fee to $23. Keep the other refund rules. Don't edit files.”
3. “How much should we refund on a $70 ticket and a $19 ticket? Show the math.”

Look for **$47 and $0**. Check the references above the reply to see where the updated fee came from.

## What carried over when we switched twice?

In a separate [cross-chat test](https://github.com/bruce601080102/ccc-mcp#cross-chat-memory), we changed a shipping day and a report recipient. We checked eight facts and one calculation immediately after switching. Each direction ran once with Codex Terra and Claude Haiku 5.5, with built-in memory enabled.

| Three fresh chats in one project | Direct switch | ccc-mcp |
| --- | ---: | ---: |
| Codex → Claude → Codex | 0/9 | **9/9** |
| Claude → Codex → Claude | 6/9 | **9/9** |

## From a quick edit to a complete project

- **Project chat** keeps decisions close to the code. Type `/` to choose a Skill.
- **Single task** adds independent review and verification. For a refund change, check what happens if someone clicks twice.
- **Staged Goal** plans a larger delivery. Follow a booking from the first screen through ticket pickup and refund.

![Local console showing tasks and their progress](https://raw.githubusercontent.com/bruce601080102/ccc-mcp/main/docs/assets/readme/tasks-en.png)

Review file changes, test results and token use in one console. For visual work, inspect screenshots from desktop and phone workflows, review rendered document pages or compare two designs.

In our [billing benchmark](https://github.com/bruce601080102/ccc-mcp#development-benchmarks), project chat used **37.8% fewer tokens** and took **11.7% less time** than Claude Code directly across four conditions. All submissions passed the same 34 checks.

## Connect your tools

Follow the [English guide](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/en/README.md) to set up your project, connect [ChatGPT](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/en/2-connect-chatgpt.md) or add [another MCP client](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/en/mcp-clients.md).

AI tools can edit files and run commands. The selected provider may receive project content and charge your account. Review [permissions and data access](https://github.com/bruce601080102/ccc-mcp/blob/main/docs/en/7-reliability-and-security.md) before working with sensitive files.
