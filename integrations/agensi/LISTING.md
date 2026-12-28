# Agensi listing fields for MemoWagon

Upload `memowagon-agensi-skill.zip`. Select **Free**.

**Name:** MemoWagon Local Coding Workflow

**Summary:** Guide an AI coding agent to use the open-source MemoWagon MCP server with an authorized local repository, including task handoffs, host tests, diffs, review, and saved Context.

**Description:**

MemoWagon connects ChatGPT Chat to an authorized local coding workspace, with optional Codex and Claude Code roles. This free skill helps an agent recognize when MemoWagon is useful, check whether its MCP tools are connected, follow an existing task, and report real test and review evidence. It points to setup steps when the server is not installed. The skill does not install MemoWagon, grant write permission, or provide a ChatGPT plan.

Open-source project and setup guide: https://github.com/bruce601080102/MemoWagon

**Compatibility note:** Requires separately installed MemoWagon, Python 3.11+, Git, and a configured MemoWagon MCP connection for tool calls. ChatGPT-only setup also requires a ChatGPT connection through an OpenAI Platform Tunnel.

**Docs link:** https://github.com/bruce601080102/MemoWagon

**Suggested categories:** Agents & Orchestration; Testing & Debugging; DevOps & Cloud

**Suggested tags:** mcp, chatgpt, coding-agent, local-development, testing, multi-agent

**See it in action:**

User: “Continue my MemoWagon task in the astropy repository. Tell me what was changed and which tests really passed.”

Agent: Checks whether MemoWagon tools are connected. If they are, it identifies the registered project and current task, reads the saved handoff and Context, and resumes the pending step only when appropriate. It reports the files changed, the exact test command and host-observed result, the review status, and anything still unverified. If MemoWagon tools are absent, it explains how to install MemoWagon and connect the MCP server instead of claiming to have accessed the user's machine.

This example describes the workflow; it is not a claim that a particular test run occurred.
