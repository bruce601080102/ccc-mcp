![MemoWagon night train](https://raw.githubusercontent.com/bruce601080102/MemoWagon/main/docs/assets/readme/express.png)

# MemoWagon

**Switch AI tools without repeating yourself.** Set a rule in Claude Code, change it in Codex and ask about it in a fresh chat. MemoWagon keeps a shared project history on your computer, retrieves relevant decisions and shows which records came along.

New chats start in Project chat. While one chat edits files, use **Ask only** in another. Select **Pause goal** in Chat to interrupt an active goal and resume it later. For a feature, give a single task to separate development, review and testing roles. For a whole project, Goal proposes a plan, works through the stages you approve and verifies the result end to end.

**[What changed in 1.1.1](https://github.com/bruce601080102/MemoWagon/blob/main/docs/releases/1.1.1.md)** · Project chat looks for current rules when earlier decisions change. Inspect cache use in supported Claude Code and Codex replies or see reported Copilot SDK credits. [See the 100-project test and its limits](https://github.com/bruce601080102/MemoWagon/tree/main/benchmarks/performance/rooms100/competition).

Already using Copilot in VS Code? [Connect that window](https://github.com/bruce601080102/MemoWagon/blob/main/docs/en/20-built-in-agent.md#use-copilot-through-vs-code) to use its models in project chats, single tasks and staged goals. The console shows the quota GitHub reports. Browser sign-in and device codes are also available.

You can also use a [local model in Ollama or LM Studio](https://github.com/bruce601080102/MemoWagon/blob/main/docs/en/1-install-and-sign-in.md) through Codex. The built-in MCP server lets other compatible clients query the same project.

[繁體中文介紹與安裝方式](https://github.com/bruce601080102/MemoWagon/blob/main/README_ZH.md)

**Already using an earlier version?** Run `memowagon ui` to open your existing projects and history.

## Install and start

With Python 3.11 or newer and Git installed, run these commands in a Python virtual environment.

```bash
pip install -U memowagon
memowagon ui
```

### Set up a virtual environment

**macOS or Linux**

```bash
python3 -m venv ~/.venvs/memowagon
source ~/.venvs/memowagon/bin/activate
pip install -U memowagon
memowagon ui
```

**Windows PowerShell**

```powershell
py -3 -m venv "$HOME\ccc-env"
& "$HOME\ccc-env\Scripts\python.exe" -m pip install -U memowagon
& "$HOME\ccc-env\Scripts\memowagon.exe" ui
```

Keep the terminal open and visit the local URL it prints. To start again, repeat the activation and launch commands on macOS or Linux, or just the last command on Windows.

## Try it in three fresh chats

In **Settings → Local CLI**, sign in to Codex or Claude Code. Add a trusted practice folder in **Projects**, choose **Enable write** and confirm the path. In **Chat**, pick the project. Start a new chat for each prompt. If you use both tools, switch for the second chat and switch back for the third.

1. “The refund fee is $17. Refunds cannot go below zero. Remember this without editing files.”
2. “Change the fee to $23. Keep the other refund rules. Don't edit files.”
3. “How much should we refund on a $70 ticket and a $19 ticket? Show the math.”

Look for **$47 and $0**. Check the references above the reply to see where the updated fee came from.

## What carried over when we switched twice?

In a separate [cross-chat test](https://github.com/bruce601080102/MemoWagon#cross-chat-memory), we changed a shipping day and a report recipient. We checked eight facts and one calculation immediately after switching. Each direction ran once with Codex Terra and Claude Haiku 5.5, with built-in memory enabled.

| Three fresh chats in one project | Direct switch | MemoWagon |
| --- | ---: | ---: |
| Codex → Claude → Codex | 0/9 | **9/9** |
| Claude → Codex → Claude | 6/9 | **9/9** |

## From a quick edit to a complete project

- **Project chat** keeps decisions close to the code. Type `/` to choose a Skill.
- **Single task** adds independent review and verification. For a refund change, check what happens if someone clicks twice.
- **Staged Goal** plans a larger delivery. Follow a booking from the first screen through ticket pickup and refund.

![Local console showing tasks and their progress](https://raw.githubusercontent.com/bruce601080102/MemoWagon/main/docs/assets/readme/tasks-en.png)

Review file changes, test results and token use in one console. For visual work, inspect screenshots from desktop and phone workflows, review rendered document pages or compare two designs.

In our [billing benchmark](https://github.com/bruce601080102/MemoWagon#development-benchmarks), project chat used **37.8% fewer tokens** and took **11.7% less time** than Claude Code directly across four conditions. All submissions passed the same 34 checks.

## Connect your tools

Already set up VS Code or Copilot? In your project, choose the hooks, MCP servers, Skills and instructions you trust. The [built-in AI assistant](https://github.com/bruce601080102/MemoWagon/blob/main/docs/en/20-built-in-agent.md#reuse-vs-code-and-copilot-settings) can use them in all three modes. Test the connection to Context Hub and see how many documents it can find before sending anything to a model.

Follow the [English guide](https://github.com/bruce601080102/MemoWagon/blob/main/docs/en/README.md) to set up your project, connect [ChatGPT](https://github.com/bruce601080102/MemoWagon/blob/main/docs/en/2-connect-chatgpt.md) or add [another MCP client](https://github.com/bruce601080102/MemoWagon/blob/main/docs/en/mcp-clients.md).

AI tools can edit files and run commands. The selected provider may receive project content and charge your account. Review [permissions and data access](https://github.com/bruce601080102/MemoWagon/blob/main/docs/en/7-reliability-and-security.md) before working with sensitive files.
