# 6. Install and use skills

A Skill is portable `SKILL.md` guidance, optionally with reference files, scripts, or assets. It is not an MCP server and it does not automatically install a CLI or execute a script.

```bash
memowagon skill install ./my-skill
memowagon skill install https://example.com/my-skill.zip
memowagon skill list
memowagon skill remove my-skill
```

Skills live globally at `~/.memowagon/skills/<id>/`. Install only trusted sources because their text may enter an agent prompt. The execution record distinguishes text included in a request from observed tool calls.

Chat, planning and role handoffs keep the original request and add guidance on use and acceptance within the same call. This works for unfamiliar formats too. Visual tasks select guides by output and keep their methods and checklists together. When the user delegates inspection exclusively to another verifier, the result stays pending. Logs distinguish supplied text from successful script calls.

For long optional manuals, local Codex and Claude runs can receive selected procedures and checks with an index of other sections to read when needed. The activity record labels excerpts. A change in selected sections refreshes the guidance in the same session. Explicitly selected guides bypass this optimization.

For other work, use a locally installed guide’s folder name or add `triggers: star map, planetarium` to the SKILL.md front matter. Say “without skills” to disable automatic selection. Existing workflows fall back to general guides with no triggers when nothing matches. A limited handoff budget may leave only a path.

Goal acceptance pairs previews with inspection notes after each stage's latest build. Interfaces need desktop and mobile sizes and the action tested. Slide counts must match the presentation. Requested editable charts need chart parts and embedded data. These checks alone cannot establish visual quality.

Visual work needs no extra installation. Chat uses the current message. A planned phase uses its own title, scope and outputs. For example, turning a PDF into slides selects a slide guide. The planner and reviewers use built-in criteria. Makers receive at most one readable guide per output type, with duplicates removed. Known folder names include `ppt-master` for slides, `ui-ux-pro-max` for interfaces, `spreadsheets`, `pdf`, `documents`, `banner-design` and `design`.

Explicit task choices and chat slash commands take priority. Automatic selection checks the MemoWagon store first, then the current tool's global folders. Codex uses `~/.codex/skills` and `~/.agents/skills`, Claude Code uses `~/.claude/skills`, and Copilot uses `~/.copilot/skills` and `~/.agents/skills`. Repository guides require explicit selection. Without a matching guide, the built-in brief still covers the audience, brand, composition and natural writing. Inspect the working interface at wide and narrow sizes or view every rendered page, slide or sheet. Report missing evidence explicitly.

The Web console's **Skills & MCP** page (fourth item in the sidebar) finds local Skills from Claude Code and Codex. Select several to install them for every project, or review and remove installed Skills. Removal affects future handoffs for every project, requires typed confirmation, and leaves the source directory untouched. The same page installs MCP servers for one project (see below).

| Source | Files retained |
| --- | --- |
| Local directory | Directory and all descendants |
| ZIP | Directory containing the first discovered `SKILL.md` |
| Single `SKILL.md` URL | Markdown file only |

Only the Skill text is embedded in Context; other files remain at their installed paths. Claude Code has no Bash tool in this workflow. Codex shell use remains subject to its sandbox and PATH. ChatGPT roles only have MemoWagon MCP tools. Consequently, a Skill's instruction to run a command is not a promise that it can run.

On a constrained context budget, Skill bodies are the first optional material omitted. See [reliability](7-reliability-and-security.md).

## Multi-level Skills: SKILL.md pointing at other documents

`SKILL.md` can hand the agent off to deeper files (`SKILL.md` -> `references/level2.md` -> `references/deeper/level3.md`), but three rules decide whether that works:

1. **Relative paths are relative to the Skill's `path`, not the project.** Agents run inside the project, so say so in `SKILL.md`: "paths below are relative to this skill's `path` in `available_skills`".
2. **Only `SKILL.md`'s text is embedded; deeper files must be read by the agent.** Claude Code (`Read,Glob,Grep`) and Codex (read-only sandbox) can read files; a ChatGPT role needs the skills folder granted as a read root (`memowagon --project <id> config read-root skills ~/.memowagon/skills`, then `read_workspace` with `root_id: skills`). Scripts are never run for you (see above).
3. **Bodies are trimmed first under `context_token_budget`**, which also removes level 1.

A ready-made test lives in [`examples/skills/demo-multilevel-skill`](../../examples/skills/demo-multilevel-skill/SKILL.md): its canary `MULTILEVEL-OK-9c41` exists only in the deepest file, so an agent can report it only by reading all three levels.

```bash
python -m pytest -q tests/test_skills_multilevel.py          # chain resolves; canary only at level 3 (no agent needed)
memowagon skill install examples/skills/demo-multilevel-skill
memowagon --project <id> context show                          # skill + its absolute path appear under available_skills
```

A real ChatGPT conversation that ran this test and passed: [shared conversation](https://chatgpt.com/share/6adb126e-2154-83ec-9364-d5a10e06024f). The agent read all three levels and reported the canary.

What a passing reply from ChatGPT looks like (excerpt, translated from the original Traditional Chinese): the file exists with the expected content read back through `read_workspace`, SA read all three levels, the canary `MULTILEVEL-OK-9c41` is reported, SD/RD implemented, REVIEW passed, and the task is `COMPLETED` with no push, merge, or deploy.

Then, with a real run, ask for: "multilevel canary: create hello.txt containing Hello". Pass only if `multilevel_canary.txt` contains the canary and `memowagon --project <id> task result` shows it in the role's `summary`.

## MCP servers: let dispatched agents call a local MCP live

By default agents dispatched by memowagon run without any MCP (`--strict-mcp-config` with an empty list for Claude Code, `--ignore-user-config` for Codex). To give a project's agents a local stdio MCP server, such as codebase-memory-mcp, install it from the terminal or local Web console:

### Set this up beforehand: ChatGPT cannot do it

Discovery is automatic, but installation is an operator action. Until an operator has done the steps below, ChatGPT (and every dispatched agent) has no access to the MCP and will fall back to reading source files; ChatGPT cannot install or index anything itself, and the tools it can call never include a standalone "codebase-memory" tool.

1. **The tool must run in your terminal.** For codebase-memory-mcp, `codebase-memory-mcp --version` must work (activate its conda/venv first if that is where it lives).
2. **Prepare the tool for the project.** codebase-memory-mcp can only answer about repositories it has indexed: `codebase-memory-mcp cli index_repository '{"repo_path":"/path/to/project"}'`.
3. **Install it for the scope you want.** In the Web console's Skills & MCP page, select a candidate, verify it, and choose tools for one project. Or run `memowagon --project <id> skill install mcp codebase-memory` in the terminal (one project), or omit `--project` (every project). The CLI's `--tools` option enables only the tools you accept.
4. **Restart `memowagon connect`, then refresh the connection's tools in ChatGPT** (or start a new connection/conversation); ChatGPT caches the tool list.
5. **Check:** ask ChatGPT to list its MemoWagon tools (`call_installed_mcp_tool` must appear), then to use the MCP, and confirm with `memowagon mcp calls`. `bootstrap_project` also reports `installed_mcp`, and tells ChatGPT to ask you for this setup when nothing is installed.

The commands for steps 3 and 5, and for managing installs afterwards:

```bash
memowagon skill install mcp codebase-memory                  # no --project = GLOBAL: every project's agents get it
memowagon --project <id> skill install mcp codebase-memory   # only this project
memowagon skill install mcp codebase-memory --tools search_graph,get_architecture   # enable only some tools
memowagon mcp list                                           # installs, MCP client definitions, and likely local MCP executables
memowagon --project <id> mcp list                            # what that project's agents actually get (each tagged global/project)
memowagon mcp calls                                          # evidence of MCP calls ChatGPT made through MemoWagon (arguments summary + outcome, never the content)
memowagon mcp remove codebase-memory                         # removes the global install
memowagon --project <id> mcp remove codebase-memory          # removes that project's own install
```

Scope follows the same rule everywhere: only an explicit `--project` narrows it; the current directory is never used to guess, because a global install grants the tools to every project. When a project installs a server with the same name as a global one, the project's entry (including its enabled-tool list) replaces the global one for that project. A project cannot remove a global install; remove it without `--project`.

Install first checks that the command exists and completes a real MCP handshake, prints the tools it exposes (with their read-only hints), and records the command's **absolute path**. If the command only resolves inside a conda/venv environment (for example it works after `conda activate stock311` but not in `base`), run the install from the activated shell, or pass `--command /full/path`; because the path is recorded, `memowagon connect` and workers started later do not need that environment activated. The name can be the client's name for the server or the command name with or without `-mcp`.

What this changes, and what it does not:

- **All three providers.** For Claude the server is passed with `--mcp-config` and only its enabled tools are allowed (`--allowedTools`). For Codex it is passed as `-c mcp_servers.<name>.*` overrides with `enabled_tools`, plus `required=true` (the server may take seconds to start, as codebase-memory-mcp does, and Codex otherwise begins the turn without its tools) and automatic approval (the run uses `-a never`, under which Codex refuses any MCP call that needs approval). Both were verified against a real codebase-memory-mcp. ChatGPT (the PM conversation and any `chatgpt` role) is not a process MemoWagon launches, so it cannot be handed a config; it reaches the same servers through two MemoWagon tools instead, `list_installed_mcp_tools` and `call_installed_mcp_tool`. MemoWagon runs the call itself, only for a server+tool pair the operator enabled; nothing in the request can add a server, a command or a tool. The server stays running between calls (one process per project, closed after 5 idle minutes), so only the first call pays a slow start. Results are untrusted data. Because there is one install and one enabled-tool list, Claude, Codex and ChatGPT all use the same MCP the same way.
- **A server that cannot start does not stop the step.** Codex does not begin at all when one fails to start; MemoWagon runs the step once more without that one and says at the top of the report which tool was not used. If it keeps failing, remove it on the Skills & MCP page.
- **Applies to every role of the project (SA, SD/RD, REVIEW, and the ChatGPT PM).** That includes read-only roles: an MCP tool can do whatever the server lets it do, regardless of the role's read-only file tools. Check the printed tool list (a tool with `read_only: false`, for example one that deletes an index) and use `--tools` to enable only what you accept.
- **Claude runs without `--safe-mode` for that project**, because `--safe-mode` also disables every MCP server. The surfaces it closed are closed individually: user/project/local settings and hooks (`--setting-sources ""`), skills (`--disable-slash-commands`), and `CLAUDE.md` plus auto-memory (environment variables). Projects with no installed MCP are unchanged and keep `--safe-mode`.
- **Install from the local CLI or Web console.** The console's Skills & MCP page lists MCP client definitions and likely executables on PATH, in the Python environment running MemoWagon, or in the project's `.venv`. Select a candidate to verify its tools, then choose which tools to enable; discovery alone never executes or installs it. Use **Install by name** for other command names or exact paths. There is no MCP tool for installation and the project's `settings.json` is not an import source, so neither ChatGPT nor a repository file can add a command that dispatch would execute. Environment variables from a client's config are never copied.
- Remote (HTTP) servers are not supported; the command must start a stdio server.

[`examples/skills/demo-mcp-skill`](../../examples/skills/demo-mcp-skill/SKILL.md) is a canary: ask for "mcp canary"; an agent with the MCP reports a real project name, one without it must report `MCP-UNAVAILABLE` and its actual tool list.

What it looks like in practice: a real ChatGPT conversation using an installed MCP through MemoWagon: [shared conversation](https://chatgpt.com/share/6adb5730-df44-83e8-aa53-78a5e9504920). Even in a conversation like that, confirm the calls really happened with `memowagon mcp calls`.

## Built-in skills

The **Skills & MCP** page has a short list of skills MemoWagon can install for you into Claude Code (`~/.claude/skills/`) and Codex (`~/.agents/skills/`), the places `npx skills add <repo> --skill <name> -a claude-code|codex -g -y` uses. The first one is [ppt-master](https://github.com/hugohe3/ppt-master), which makes editable PowerPoint decks.

The page also finds GitHub Copilot skills (`~/.copilot/skills/`) and the Copilot prompt files VS Code keeps for you (`*.prompt.md` in VS Code's `User/prompts` folder). Open one and press **Claude Code**, **Codex** or **GitHub Copilot** under *Also use it in* to copy it there. A prompt file is turned into a SKILL.md on the way: Copilot's own settings (agent, model, tools) are left out, and the `${input:…}` values VS Code would ask for become questions the AI asks you. A different skill of the same name already in that tool is never overwritten.

- With Node 22.20 or later, that `npx skills` command is what runs, with its usage reporting turned off. With an older Node, MemoWagon fetches only the skill's folder from GitHub with git and copies it into the same places; `npx skills update` does not know about a copy made this way.
- A skill that needs Python packages gets its own environment in `skill-env/` under the MemoWagon home. Your own Python is not changed. MemoWagon adds a note to the installed `SKILL.md` saying which Python to run its scripts with.
- Installing downloads third-party software and runs it, so it asks first and shows what will happen. Only you can do it, from the console; no AI tool can. Only listed skills can be installed.
- Reinstalling or removing moves the old folder to `skill-backups/` under the MemoWagon home; nothing is deleted.
- Use an installed skill from the **Chat** page by typing `/ppt-master`, or in Claude Code and Codex themselves. The workflow team's roles cannot run a skill's scripts. Codex has network access by default when you invoke a skill directly in project chat.

**Search.** The same section has a search box. It asks the public [skills.sh](https://skills.sh) directory (what `npx skills find` uses), sends only the words you type, and lists up to 10 results with their repository and install count. Pick one and press **Install**; the dialog shows where it will go. Anyone can publish to that directory: read about a skill before installing it. Python packages of a searched skill are installed only if you tick it. A skill of the same name is never replaced without asking, and its old copy is kept in the backups.

## Letting ChatGPT use a skill

ChatGPT runs in a web page and cannot run a skill's scripts. On **Skills & MCP**, tick **ChatGPT may have this run on this computer** for a skill and choose which AI runs it (Claude Code, or Codex without network). ChatGPT then sees it in `bootstrap_project` (`runnable_skills`) and can call `run_skill` with the skill and a request in plain words. The run is an ordinary chat of the Chat page, so you can watch and stop it; it happens in a project folder that has write access, one at a time, with the same limits as a chat (no `git push`, no MemoWagon command line). It reads the outcome by calling `run_skill` again with the run's `chat_id`: the answer and the files changed. While it works, the **Tasks** page lists the run with a clock, the number of steps and the latest step, and a button that opens it on the Chat page; the same `progress` comes back from `run_skill`, so ChatGPT can tell you how far it is. A run that ended stays listed for two hours.

- **It is your decision, per skill.** Nothing is allowed by default, and only the console can allow or stop. After you allow a skill, ChatGPT can use it **without asking you each time**, so allow only skills you trust. Claude Code has no sandbox here, and what ChatGPT asks may come from pages or documents nobody checked.
- The skill that runs is the one you allowed; a project folder holding a skill of the same name does not take its place.
- ChatGPT must refresh the connection's tools (restart `memowagon connect`, then refresh in ChatGPT) before it sees the new tools.
- ChatGPT cannot attach files to a run: it puts the data in the request. For files, use the Chat page's attachment button.

## ChatGPT using a text-only skill directly

A skill that is only writing, with nothing to run, has **ChatGPT can use it directly in the chat** on its card. After you confirm, ChatGPT and project roles can receive its `SKILL.md` for relevant tasks. Confirming the setting runs no programs. A skill with programs (such as `ppt-master`) has no such switch, because ChatGPT cannot run programs on your computer; you can only let it ask the local AI to run it.

## Searching and installing MCP servers

The **Skills & MCP** page searches the official MCP registry (names only) and installs your pick into the chosen project: it is downloaded and started to check it, then you tick the tools the AI may use. Local stdio servers from npm (`npx`) and PyPI (`uvx`, or an environment of its own under MemoWagon when uvx is missing) are supported; remote servers, containers and servers that require a key in environment variables are not yet. Anyone can publish to the registry, so look at the source before installing. Results are ordered by GitHub stars (installable ones first; stars count only when the publisher matches the repository owner). Whether a skill is only writing is judged from its files and guide: one with program files cannot be shared directly, and one whose guide asks for commands warns you. A tool described only in plain sentences can be missed.
