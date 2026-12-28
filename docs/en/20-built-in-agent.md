# 20. The built-in assistant

*Current source.* The **built-in assistant** is an AI that MemoWagon runs itself, using the [GitHub Copilot SDK](https://github.com/microsoft/copilot-sdk/tree/main/python). It is optional: ChatGPT, Codex and Claude Code work the same without it. Use it when you have neither Codex nor Claude Code, or when you want a model they do not offer: a GitHub Copilot model, or one you reach with your own address and key (OpenAI-compatible services such as Ollama or LM Studio, OpenAI, Anthropic, or Azure OpenAI).

Everything below is on **Settings → Built-in assistant**. It is a short path of three steps with a checklist at the top; each step opens below it.

![The built-in assistant part of Settings: the checklist, installing the engine and choosing a model](../assets/readme/builtin-agent-en.png)

## 1. Install the engine

The engine is the Copilot SDK, version 1.0.35. **Install Copilot SDK** installs it once, together with `keyring`, into a folder MemoWagon manages for you (`~/.memowagon-runtime/`), not into your project and not into your own Python packages. From a clone you can instead run `pip install -e ".[copilot]"`.

With no internet on this computer, download the SDK's `.whl` files on another one, copy them over, open **No internet on this computer? Install from a folder** and give the full path of that folder.

## 2. Choose a model

A model is a saved choice of *which AI to talk to*. **Add model** asks for:

| Field | Meaning |
| --- | --- |
| Display name | A label only you see. |
| Provider type | GitHub Copilot, OpenAI Compatible, OpenAI, Anthropic or Azure OpenAI. Under the field, one sentence says what that choice needs. |
| Base URL | The service address, usually ending in `/v1`. Not used for GitHub Copilot. |
| Authentication and API key | The key is kept in your operating system's secure storage (Keychain, Credential Manager, Secret Service or KWallet) and is never shown again. Leave the box empty when editing to keep the saved key. |
| Model ID | The exact model name. |
| Network profile | Leave on *Global default* unless this model must use a proxy. |
| Advanced limits | Context window, maximum output, request timeout. `0` means the model's own limit. |

Changing a model's address asks for the key again, so a saved key never follows a model to a different host.

Each model shows **Test chat** and **Edit**. **More checks and options** holds three more checks and **Delete**:

- **Check runtime** — is the engine installed, and does it start?
- **Test connection and list models** — reaches the service and lists the model names it offers, then opens the model form with those names to pick from.
- **Test tool calling** — checks that the model can use a tool, which editing files needs.

### Using GitHub Copilot models

Expand **GitHub account** below the model list. Choose **Sign in with GitHub**, enter the one-time code on GitHub and authorize the connection. Select a GitHub Copilot model available to your account. No separate URL or key is needed. If your organization requires its own OAuth app, open the advanced settings and supply its device-flow client ID.

### Reuse VS Code settings

Open **Import VS Code Copilot JSON** below the model list. Paste a `customendpoint` model group or array, or import just the supported proxy settings from `settings.json`. Paste only the parts you need and remove unrelated credentials first. Test the connection and tool calling after import.

### Network (advanced)

**Advanced · Network** is for company proxies and firewalls. A network profile is *System default*, *Direct* or *Custom proxy*, with optional allowed and blocked hosts, a bypass list and a custom CA certificate. TLS verification always stays on. The host lists only decide which addresses MemoWagon will contact; they are not a firewall, and a proxy bypass is not authorization.

## 3. Decide what it may do

Nine kinds of action, each set to **Ask each time**, **Allow** or **Deny**: file read, file write, terminal execution, network access, browser automation, desktop automation, package installation, Git operations and MCP. The safe settings are already chosen (read is allowed, everything else asks); **Use the safe settings** puts them back, and **Save runtime settings** keeps your choice. A *Take care* mark sits on the ones that reach beyond your project.

When an action is set to ask, a box appears at the bottom of the console with what the agent wants to do. **Allow once** lets that one action happen; **Deny**, or no answer before the request expires, refuses it.

These prompts are not an operating-system sandbox. A command you allow runs as your account and can reach anything your account can. Allow terminal, install and Git actions only for projects you trust. [Reliability and security](7-reliability-and-security.md)

## Reuse VS Code and Copilot settings

Open **Projects → Use VS Code and Copilot settings**, select trusted sources and the receiving model, then choose **Trust and enable for this project**. Project chats, single tasks and goals use these settings for steps run by that built-in assistant model. Changes to reviewed inputs require a new review.

| Source | Files read in place |
| --- | --- |
| Hooks | `~/.copilot/hooks/*.json`, `.github/hooks/*.json` and inline hooks in `~/.copilot/settings.json` and `.github/copilot/settings{,.local}.json` |
| MCP | `~/.copilot/mcp-config.json`, VS Code user `mcp.json`, `.vscode/mcp.json` and `.mcp.json`. Project settings take priority |
| Skills | `*/SKILL.md` under `.github/skills`, `.agents/skills`, `.claude/skills` and personal skill folders |
| Instructions | `AGENTS.md`, `.github/copilot-instructions.md`, `~/.copilot/copilot-instructions.md` and `*.instructions.md` in `.github/instructions` and `~/.copilot/instructions` |

On Windows, `~` means `%USERPROFILE%`. Set `COPILOT_HOME` to change the Copilot directory. VS Code user settings live under `%APPDATA%\Code\User`, `~/Library/Application Support/Code/User` or `~/.config/Code/User`. User and workspace settings can set `chat.hookFilesLocations`, `chat.agentSkillsLocations` and `chat.instructionsFilesLocations`.

**Check Context Hub** by selecting both the startup hook and the server. After enabling them, choose **Test selected sources without AI**. This counts characters from the hook and separately queries the server for document counts via `chub_list` and `chub_search` when available. If these return zero, compare the working directory, environment and index location used by each process.

Review commands before enabling them. Enabling connects to selected servers to list tools. Startup commands run as your user and their results are reused per chat or task for up to 24 hours. Direct commands including Python, Node and PowerShell scripts are supported. Shell chains and interactive VS Code inputs are skipped. Other selected events run through the Copilot SDK.

## Using it

- **Chat.** Once a model is enabled, **Copilot SDK** appears in the Chat tool list next to Codex and Claude Code. Its permissions and settings apply from the next message. [The Chat page](18-chat.md)
- **Teams and goals.** Where the console lets you choose an AI tool for a role or for the Delivery PM, the built-in assistant is listed (as Copilot SDK) after it is set up.
- **No silent switching.** If the chosen model fails, MemoWagon does not fall back to another provider by itself.
- **Skills and MCP.** Slash commands and outside tools use the servers you have already trusted on the Skills & MCP page. [Skills guide](6-skills.md)

## Where things are kept

Model and network profiles and your permission choices live in `agent-profiles.sqlite3` in the MemoWagon home, which belongs to you as the operator. They are never copied into a project snapshot. Keys and proxy passwords are in the operating system's secure storage, not in that file.

Continue with [The Settings page](19-settings-page.md) or return to [the documentation index](README.md).
