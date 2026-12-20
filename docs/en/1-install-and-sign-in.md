# 1. Install and sign in

ccc-mcp has two setup routes. **Most people only need Route A.**

## Route A (primary): ChatGPT-only — no Codex or Claude Code required

Requirements: Git and Python 3.11 or later. ChatGPT-only also needs an OpenAI Platform Tunnel; set that up in [step 2](2-connect-chatgpt.md).

```bash
pip install ccc-mcp
ccc-mcp ui
```

Then, in the UI:

1. Create or add a project, and authorize it for write access.
2. Connect ChatGPT (see [step 2](2-connect-chatgpt.md)): enter the Tunnel ID and runtime API key in the console.
3. In Settings, select the `chatgpt-only` profile.

You do not need to run `ccc-mcp setup`, and you do not need a Codex or Claude Code account for this route.

Continue with [Connect ChatGPT](2-connect-chatgpt.md).

When a newer ccc-mcp is on PyPI, the console shows **New version** under its name. Press it and then **Update**, and start `ccc-mcp ui` again to use the new version. Updating waits until no work is running. A copy run from source code (`pip install -e .`) is updated with `git pull` instead.

---

## Route B · Local CLI

Open **Settings → Local CLI**, choose Codex, Claude Code or Gemini CLI (optional beta), then install and sign in. Skip this for a ChatGPT-only setup.

**Gemini CLI** requires Node.js 20 or later. Select **Sign in** and finish Google sign-in in the browser on this computer. If no browser opens, run `gemini` in a terminal and follow [Google’s instructions](https://geminicli.com/docs/get-started/authentication/). For API keys or Vertex AI, start the console from a terminal with the required environment variables set. **Login configured** indicates that local settings were detected. Use `/auth` in Gemini CLI to renew an expired login.

Pick Gemini CLI in Chat. Single tasks use the project team. A full GOAL lets you assign the planner and individual roles. Keep the default model to allow smart allocation. Explicit model choices take precedence. If project settings in `.gemini/settings.json` can override role permissions, use another CLI. Your settings stay intact.

### Install ccc-mcp

```bash
pip install ccc-mcp
ccc-mcp setup all
```

`ccc-mcp setup all` then checks, installs when necessary, and starts sign-in for all three CLIs. Use PowerShell or Git Bash on Windows, or bash/zsh on macOS and Linux.

If a Node.js installation asks you to reopen the terminal, reopen it and run `ccc-mcp setup all` again.

To install the current source checkout for development instead:

```bash
git clone https://github.com/bruce601080102/ccc-mcp.git
cd ccc-mcp
source scripts/setup-real-agents.sh
```

### Choose the agents you need

```bash
ccc-mcp setup codex
ccc-mcp setup claude
ccc-mcp setup gemini
ccc-mcp setup all
```

The default role assignment for this route uses Codex for SA and REVIEW, and Claude Code for SD/RD. You can later assign all roles to one of them, or switch back to ChatGPT interactively; see [configuration](5-configuration.md).

Models on your own computer: when [Ollama](https://ollama.com) or LM Studio is running, its models appear in every Codex model list as `<name> · Ollama` (stored as `ollama:<name>` or `lmstudio:<name>`). Codex then runs them through that server instead of OpenAI. They are slower than online models, and Codex needs a context length of at least 32k, which you set in Ollama's or LM Studio's settings.

## Real-agent test suite

Normal tests do not require real accounts. Tests marked `real_agents` require installed, authenticated CLIs (Route B) and are deliberately opt-in:

```bash
python3.11 -m pytest -m real_agents
```

Continue with [Connect ChatGPT](2-connect-chatgpt.md).
