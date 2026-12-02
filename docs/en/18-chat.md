# 18. The Chat page

**Chat** in the console sidebar is a direct conversation, like Codex or Claude Code: you say something and it does it in the project folder right away. It is not a workflow: no plan, roles or review gates.

## Using it

1. Pick the project, start a chat, choose **Codex** or **Claude Code**, a model and thinking level ("Default" is the value in your settings file).
2. The project needs write access turned on.
3. Typing `/` at the start lists the skills (installed in ccc-mcp, the project's `.claude/skills`, and this computer's global Claude Code and Codex skills); `/name your request` gives the AI that skill's instructions to follow.
4. Type and press Enter. Answers, commands run and files edited appear as they happen. **Stop** ends the turn; what was already changed stays.
5. A chat continues one CLI session. Changing the tool starts a new one.

## What it can do

- **Codex** edits files and runs commands inside its workspace-write sandbox, without network.
- **Claude Code** edits files and runs commands directly on this computer; there is **no sandbox**. The `ccc-mcp` command and `git push` are disallowed, which is not full isolation.
- It reads ccc-mcp's records (shared context, work and stages, problems put off) and can use your installed MCP servers and skills. No tool that starts a workflow, approves or accepts is given to it.
- One chat answers per project at a time, and nothing is sent while a task is working there. Do not start a task while a chat is answering: two writers overwrite each other.

## What is written back

When a turn changed files, ccc-mcp:

- adds a shared context version listing them;
- writes the chat to `.ccc-mcp/chats/<chat id>/CHAT.md` and cites it from the context, so other work can read it;
- for a chat with **Record to work** set, also writes to that work's history and tells its open stage.

A chat may report a put-off problem as handled. That is its report; nothing verifies it.

## Usage and limits

Under each reply the page shows what it used: tokens read (and how many came from cache), tokens written, and how much room the conversation has left. Above the conversation it shows the limits of the chosen tool as the tool itself last reported them, with the time of the figure. Codex gives the share left of its 5-hour and weekly windows and when each resets; the figure comes from Codex's own session records, so use of Codex outside ccc-mcp counts. Claude Code reports only whether it can be used and when the window resets, and only after a chat message. Neither tool says how many tokens a plan has left. Nothing is asked of a provider to show this.

## Attaching files

The 📎 button next to the message box attaches files; you can also drop them on the box or paste a picture. Up to 10 files per message, 25 MB each. They are copies kept in the ccc-mcp home (`chat-files/`), **not** in your project folder, so they do not appear in Git. The message tells the AI where they are and that they are to be read, not run; Claude Code is allowed to read that folder, and Codex also gets pictures as pictures. Programs (`.exe`, `.app`, `.bat` and the like) are refused, and a file with no message of its own is sent with a short note. Files added but never sent are removed after a day, and deleting the chat deletes its copies. What you attach is sent to Codex or Claude Code like the rest of your message, so attach only what you are willing to share with them.
