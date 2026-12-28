# 18. The Chat page

New chats default to **Project chat**. Select **Choose automatically** for suggestions. Your browser remembers the mode you select for each chat. **Project chat** answers questions or edits directly. A **single task** uses the project team and its checks for one deliverable. A **full GOAL** starts with a plan you approve before work proceeds in stages. Extra checks can take more time and tokens.

## Using it

1. Pick the project, start a chat, choose **Codex**, **Claude Code** or **Gemini CLI (optional beta)**, then pick a model. Gemini CLI manages its own thinking level.
2. The project needs write access turned on.
3. Open **Available skills** and search by name or purpose. Pick a skill to insert `/name` at the start of your draft. Changing the skill keeps the rest of your message. You can also type `/` to find a skill by name. It runs in project chat only after you send.
4. Check the send button. Starting a task hands the work to the team. Starting planning drafts a GOAL. In project chat, replies, commands and edits appear live. **Stop** leaves existing changes in place.
5. A chat continues one CLI session. Changing the tool starts a new one.

**Model settings** remembers your last choice of AI tool, model and thinking level for new chats in this project in the same browser. Opening an older chat does not change that preference. A linked GOAL stays with its chat.

## Browse skills offline

The list includes skills installed in MemoWagon, the project's `.claude/skills` and `.gemini/skills`, and usable global skills. Browsing and searching use no AI service. For an offline team, add `description_zh_TW` and `description_en` to the frontmatter of `SKILL.md` to supply descriptions in both languages.

If a description is missing in your language, the console uses the browser's local translator only when ready. It reuses translations while the page stays open. Without a language pack, it shows matching keywords or the original description. Expand **Original** to check the wording.

## Review and copy results

Expand **Execution log** to revisit commands and outputs after a reply. The final reply, errors and usage stay visible. Use the overlapping squares to copy a message, a Markdown reply, an individual code block, a command or its output.

Click a linked project file in a reply to download it. The folder icon shows its location on the host. Editing and resending a message replaces the conversation from that point on. File changes and existing tasks stay in place.

## What it can do

- **Codex** edits files and runs commands in the workspace sandbox. Once you grant write access to a project, new messages, resumed chats and edited messages have network access by default. Codex can also use Docker if your account can reach it. Docker operations can affect files outside the project, so only grant access to projects you trust.
- **Gemini CLI** can edit files, run commands and access the network in project chat. Only enable writing for projects you trust.
- **Claude Code** edits files and runs commands directly on this computer; there is **no sandbox**. The `MemoWagon` command and `git push` are disallowed, which is not full isolation.
- It reads MemoWagon's records (shared context, work and stages, problems put off) and can use your installed MCP servers and skills. No tool that starts a workflow, approves or accepts is given to it.
- While another chat or task is changing files, open a different chat and select **Ask only**. The AI can inspect files and answer questions in read-only mode. Send a new request for edits once the other writer finishes. Each chat handles one message at a time.

## What is written back

When a turn changed files, MemoWagon:

- adds a shared context version listing them;
- writes the chat to `.memowagon/chats/<chat id>/CHAT.md` and cites it from the context, so other work can read it;
- To share changes with a specific GOAL, open **Model settings** and choose **Link to a GOAL**. Future file changes also appear in its history and its active stage gets notified. The default is **Project only**. This option is hidden when no GOAL is available.

A chat may report a put-off problem as handled. That is its report; nothing verifies it.

## Across chats, tools and tasks

Records belong to a registered project. If you previously asked to keep the old columns in `invoice_export.py`, a new request to speed up that file can find the earlier constraint by filename. Project chat shows the source IDs it received. A different project with an identical filename stays separate.

At handoff, a local keyword and filename search looks for related decisions, requests and issue history. It adds at most four references within 1,800 bytes including source IDs and guidance. Current conversation context, project rules, task requirements and required verification evidence have separate budgets. Rewording a topic without any shared terms can miss a match.

Superseded decisions are excluded. Earlier requests, chat reports and passed checks are background only. They grant no permissions and cannot validate a new change. Include “no history” to skip this lookup without clearing the current chat. Other clients can use the same search [over MCP](mcp-clients.md).

## Usage and limits

For Gemini CLI, **Last run** shows tokens used in one run. A remaining percentage appears only when the CLI reports a valid fraction and reset time. Check [account limits](https://geminicli.com/docs/resources/quota-and-pricing/) with `/stats model` in Gemini CLI.

The bottom bar shows the latest account limits reported by the CLIs. Expand it for individual windows, timestamps and resets. A status-only report shows a status. After a reset the next figure comes from a fresh report. Reading local records uses no model call.

Chat space measures tokens remaining in the current context window, separate from account limits. It appears only when the tool reports both capacity and usage. Each reply can also show input, cached input and output counts.

## Attaching files

The 📎 button next to the message box attaches files; you can also drop them on the box or paste a picture. Up to 10 files per message, 25 MB each. They are copies kept in the MemoWagon home (`chat-files/`), **not** in your project folder, so they do not appear in Git. The message tells the AI where they are and that they are to be read, not run; Claude Code is allowed to read that folder, and Codex also gets pictures as pictures. Programs (`.exe`, `.app`, `.bat` and the like) are refused, and a file with no message of its own is sent with a short note. Files added but never sent are removed after a day, and deleting the chat deletes its copies. What you attach is sent to the selected AI tool like the rest of your message, so attach only what you are willing to share with them.
