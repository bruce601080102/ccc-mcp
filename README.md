![MemoWagon. A photographer frames the night train as a passenger waits on the platform.](docs/assets/readme/express.png)

<h1 align="center">MemoWagon · Switch AI tools without repeating yourself</h1>

<p align="center"><strong>Cloud and local models share one project history.</strong><br>
One local console for development, code review and first-use testing.</p>
<p align="center"><a href="#quick-start"><b>Start here</b></a>　<a href="#cross-chat-memory"><b>Recall</b></a>　<a href="#development-benchmarks"><b>Benchmarks</b></a>　<a href="README_ZH.md"><b>繁體中文</b></a></p>

**Tell Claude about a change once. Pick it up in a fresh Codex chat.** You can even switch to a [local model running in Ollama or LM Studio](docs/en/1-install-and-sign-in.md) through Codex. In the same project, MemoWagon retrieves relevant decisions and shows which records it used.

Start with one AI. Type `/` to pick a Skill or split the work across roles. Track changes, token use and [four delivery checks](#four-ways-to-check-a-ticket) in one place.

**Already using VS Code or Copilot?** [Reuse your hooks, MCP servers, skills and project instructions](docs/en/20-built-in-agent.md#reuse-vs-code-and-copilot-settings) in all three modes.

## Cross-chat memory

**Does your AI lose track in long chats?** Start a fresh conversation. MemoWagon looks up the decisions relevant to your question, so you can keep working without writing a handoff summary.

**One project, three fresh chats, two AI switches.** Of six setups, only MemoWagon scored **9/9 in both directions**.

> **① Codex** · Each box holds 17 items. Leave two spaces free. We don’t ship on weekends.<br>
> **② Claude** · We now ship on Saturdays. Sundays are still off.<br>
> **③ Codex** · Can we ship 46 items on Saturday? How many boxes do we need?

With MemoWagon, Codex answered **yes, four boxes**. It kept the packing limit from the first chat and picked up the new shipping day from the second.

We tested shipping and monthly reports once in each direction. Each scenario used three fresh chats. Two of the nine points per direction depended on the updated recipient group and Saturday shipping rule.

| Setup | Back to Codex | Back to Claude |
| --- | ---: | ---: |
| **MemoWagon** | **9/9** | **9/9** |
| Native | 0/9 | 6/9 |
| Orca | 0/9 | 7/9 |
| Vibe Kanban | 0/9 | 7/9 |
| Paperclip | 0/9 | 7/9 |
| OpenHands | 0/9 | 6/9 |

[![Download chat report · 20 setups, 120 chats · ZIP · 中文](docs/assets/readme/memory-report-en.svg)](docs/assets/readme/memowagon-memory.zip?raw=true)

<details>
<summary>Test conditions and chat transcripts</summary>

Both Codex Terra and Claude Haiku 5.5 had built-in memory enabled. We asked immediately after switching. A score of 0/9 means nine “unknown” answers. Paperclip ran locally without an external memory service.

Unzip the download and open `report.html` to compare replies offline. The ZIP also includes the CSV files.

- [Method and memory settings](benchmarks/long-context/fresh-memory.md)
- [Accuracy, tokens and time for all 20 setups](benchmarks/long-context/fresh-memory-ranking-20.csv)
- [Codex replies after the switch](benchmarks/long-context/fresh-memory-reverse-turns.csv)
- [Replies after returning to Claude](benchmarks/long-context/fresh-memory-turns.csv)

</details>

## Quick start

With [Python 3.11+](https://www.python.org/downloads/) and [Git](https://git-scm.com/downloads/) installed, run these two commands in a Python virtual environment.

```bash
pip install -U memowagon
memowagon ui
```

<details>
<summary>Setup for macOS, Linux, and Windows</summary>

**macOS / Linux**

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

Next time on macOS or Linux, run the `source` line and then `memowagon ui`. On Windows, run just the last line.

</details>

Keep the terminal open and follow the full URL it prints. In Settings, sign in to [Codex or Claude Code](docs/en/1-install-and-sign-in.md). Create a project in a trusted test folder, authorize writing and open Chat.

**Try a handoff.** Choose Project chat. Click **New chat** in the same project for each line. One tool is enough. If you have both, switch tools for the second message and switch back for the third.

1. “Deduct $17 per refund. Never refund less than zero. Remember this without editing files.”
2. “Change the refund fee to $23. Keep the other refund rules. Don’t edit files.”
3. “Under our latest refund rules, how much do we refund on a $70 ticket and a $19 ticket? Show the math.”

Expect **$47 and $0**. Check the project records above the reply to see which fee the AI used.

<details>
<summary>Update MemoWagon and set project permissions</summary>

Run `pip install -U memowagon` in the same virtual environment and restart the console. MemoWagon opens your existing projects and history.

Only enable writing for projects you trust. Local AI tools can run commands with access beyond the project folder. Model providers receive the content required for the task and apply your account's usage rates. [Permissions and data](docs/en/7-reliability-and-security.md)

</details>

## Web console

Choose a [workflow](docs/en/4-workflow.md) for the job at hand. Here are three requests for the same ticketing project.

| Request | Mode | What to verify |
| --- | --- | --- |
| Change the refund fee to $23 | [Project chat](docs/en/18-chat.md) | Inspect the diff and try two ticket prices |
| Make refunds reliable | [Single task](docs/en/14-ai-team-and-roles.md) | Have a second role review low fares, duplicate requests and rollback |
| Build a ticketing site | [Staged Goal](docs/en/15-goal-planner.md) | Approve the plan, follow each phase and test booking, pickup and refund together |

The console can suggest a mode locally without a model call. When the conversation is ready to become a task, confirm the proposal to carry the brief forward.

<a href="docs/assets/readme/architecture-en.svg">
  <picture>
    <source media="(max-width: 640px)" srcset="docs/assets/readme/architecture-en-mobile.svg">
    <img src="docs/assets/readme/architecture-en.svg" alt="MemoWagon architecture. Requests enter through the console or MCP. Three work modes retrieve relevant local project history and record changes. Tasks go through development, tests, review and applicable first-use checks before delivery.">
  </picture>
</a>

## Already using agents and Skills?

| Your current workflow | Where MemoWagon helps |
| --- | --- |
| One CLI calls another | A fresh chat retrieves relevant project decisions. Follow the source to check which version of a rule came through. |
| You delegate with OpenHands or another agent tool | See the diff, tests and token use by role together. Turn a first-use finding into a follow-up task with screenshots and steps to reproduce it. |
| You keep specs in Notion or a project document | Keep your existing docs. A decision made in project chat can carry over before anyone updates the spec. |
| You use a native tool with a Skill | Type `/` in project chat to choose a Skill for a quick edit. When you want an independent review, confirm the proposal to carry the brief into a task. |

How does a fresh chat know which decisions matter? Read [the story behind MemoWagon](docs/en/why-memowagon.md).

## One brief, two train tickets

[The same booking brief](docs/assets/rail/brief.txt) produced two sites. Both let you switch departures, change the party size, collect a ticket and return to booking. Click either image to enlarge it.

| Claude Code directly | MemoWagon |
|:---:|:---:|
| [![Sunset booking in Claude Code](docs/assets/rail/opus-native-sunset.webp)](docs/assets/rail/opus-native-sunset.webp) | [![Sunset booking in MemoWagon](docs/assets/rail/opus-ccc-sunset.webp)](docs/assets/rail/opus-ccc-sunset.webp) |

[We tried both on desktop and mobile](docs/assets/rail/README.md). Both tickets showed the correct departure and fare, NT$680 for one passenger by moonlight and NT$2,080 for four at sunset.

## Four ways to check a ticket

<img src="docs/assets/readme/engineer.png" width="64" align="left" alt="">

**The engineer runs the tests**<br>
Four sunset tickets should cost NT$2,080. Set a test command for the project and inspect the command, its output, and the actual changes together.

<br clear="left">

<img src="docs/assets/readme/guard.png" width="64" align="left" alt="">

**The guard reviews security**<br>
Could booking details end up in a log? Add a read-only security review to a Goal. Inspect the risks and score, then select which findings to send to a follow-up Goal.

<br clear="left">

<img src="docs/assets/readme/photographer.png" width="64" align="left" alt="">

**The photographer looks at the design**<br>
Do you notice the train or the fare first? Click **Review this work** beside a file in project chat to see six visual scores and [compare versions](docs/assets/readme/review-en.png).

<br clear="left">

<img src="docs/assets/readme/passenger.png" width="64" align="left" alt="">

**The passenger tries it for the first time**<br>
Can a first-time visitor get a ticket on a phone? The first-use check follows the brief at desktop and mobile widths. Each finding comes with a screenshot, steps to reproduce it, and a next action.

<br clear="left">

<details>
<summary>See a visual review in project chat, from the six-axis score to each slide</summary>

![Reviewing a shadow theatre deck in project chat](docs/assets/readme/tour-en.gif)

</details>

<details>
<summary>Which files can I review? What else does the first-use check do?</summary>

**Visual review** works with supported previews of HTML, slides, Word documents, and PDFs. Click to run Haiku 5.5 through Claude Code on desktop and mobile first screens or rendered pages. Each chat keeps the last ten rated versions and leaves your files intact.

**First-use checks** run after verification for single tasks and workflows, and once at final verification for staged Goals. Matching work and check settings can reuse a previous result.

- **Websites** get a desktop and mobile walkthrough, including form defaults and invalid input. Eligible projects can receive one automatic fix and a focused recheck.
- **Slides and documents** get a review of numbers, steps, and layout on up to 30 rendered pages per file. **Spreadsheets** get checks for broken formulas, missing rows in totals, and clipped values. Send the evidence straight to a follow-up task.

Use Chrome or Edge, a signed-in Claude Code or Codex, and a compatible renderer for office files. The report lists the pages reviewed.

</details>

## Take your setup with you

Share a Skill across tools in [Skills & MCP](docs/en/6-skills.md) or turn a VS Code Copilot prompt into a reusable Skill. The [built-in assistant](docs/en/20-built-in-agent.md) can import custom model groups from VS Code Copilot JSON.

In [Settings → Backup](docs/en/5-configuration.md#your-harness-export-and-import), pack Skills, MCP settings, and team templates into one ZIP. On the next computer, preview the contents, import them, then connect your accounts and local tools.

You can also connect [ChatGPT](docs/en/2-connect-chatgpt.md) and [other clients](docs/en/mcp-clients.md) to the same project over MCP.

## Development benchmarks

**All 12 workflows passed the same 34 billing checks.** Compare project chat with Claude Code directly, or see how single task compares with four teams that handed work between roles.

The short and long tasks use **Claude Haiku 5.5**. The 200-turn solo runs use **GPT-6.1 Terra** at low effort. Tables are sorted by token use. **Bold** marks the best result in each column. Lower is better for ↓ and higher for ↑.

### One billing function, 12 ways to build it

Each workflow used a log of 6 or 706 entries, first with default settings and again with the ponytail Skill requested. Every submission passed the original test and 34 independent checks. Total tokens and seconds cover all four conditions. The last two columns split token use by setting.

**Handoffs/run** counts verified transfers of one role’s output to the next. **Skill evidence** shows whether the default and requested runs supplied the full ponytail instructions or recorded a successful file read.

| # | Solo development | Handoffs/run | Skill evidence | Total tokens ↓ | Seconds ↓ | Default ↓ | With Skill ↓ |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | MemoWagon Project chat | None | On request | **225,654** | **54.59** | **99,638** | **126,016** |
| 2 | Claude Code | None | On request | 363,061 | 61.83 | 161,847 | 201,214 |
| 3 | Orca | None | On request | 444,899 | 84.00 | 204,200 | 240,699 |
| 4 | Paperclip | None | On request | 464,532 | 68.60 | 206,715 | 257,817 |
| 5 | OpenHands | None | On request | 464,650 | 76.11 | 228,850 | 235,800 |
| 6 | Vibe Kanban | None | On request | 622,310 | 78.71 | 282,369 | 339,941 |

Project chat used **37.8% fewer tokens** and took **11.7% less time** than Claude Code directly. It used fewer tokens in all eight comparisons and finished faster in six.

| # | Team workflow | Handoffs/run | Skill evidence | Total tokens ↓ | Seconds ↓ | Default ↓ | With Skill ↓ |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | MemoWagon Single task | 3 | Both | **608,250** | **204.77** | **293,669** | **314,581** |
| 2 | Paperclip | 2 | On request | 909,649 | 215.86 | 395,774 | 513,875 |
| 3 | MemoWagon Goal | 3 | Both | 1,008,385 | 312.30 | 485,360 | 523,025 |
| 4 | OpenHands | 2 | On request | 1,140,516 | 273.05 | 574,903 | 565,613 |
| 5 | Vibe Kanban | 2 | On request | 1,205,275 | 233.55 | 594,551 | 610,724 |
| 6 | Orca | 2 | On request | 1,633,806 | 285.25 | 885,631 | 748,175 |

Single task used **33.1% fewer tokens** and took **5.1% less time** than Paperclip, the fastest handoff competitor. Across all four competitors, single task used fewer tokens in all 16 comparisons, saved at least 30% in 13 and finished faster in 12.

<details>
<summary>How we counted time, tokens and handoffs</summary>

Single task and Goal recorded three handoffs per run (analysis → design → development → review). Competing teams recorded two (analysis → development → review). Goal ran one phase here and includes planning costs.

Project chat averages two new runs per condition. Other entries use the previous matched batch. Tokens include cache reads, writes and output. The benchmark coordinated competitor handoffs. Paperclip and OpenHands count only the sum of role execution times.

</details>

<details>
<summary>See all 24 rankings for default settings and the requested Skill separately</summary>

Each row sums the short and long inputs. Full text means the role received the instructions in its input. File read means the tool read the Skill file. A dash means no recorded evidence. Neither confirms that the model followed every instruction.

| # | Solo development · Default | Handoffs/run | Skill evidence | Tokens ↓ | Seconds ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon Project chat | None | — | **99,638** | **26.35** |
| 2 | Claude Code | None | — | 161,847 | 27.35 |
| 3 | Orca | None | — | 204,200 | 38.03 |
| 4 | Paperclip | None | — | 206,715 | 31.21 |
| 5 | OpenHands | None | — | 228,850 | 37.79 |
| 6 | Vibe Kanban | None | — | 282,369 | 35.33 |

| # | Solo development · ponytail | Handoffs/run | Skill evidence | Tokens ↓ | Seconds ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon Project chat | None | Full text | **126,016** | **28.25** |
| 2 | Claude Code | None | File read | 201,214 | 34.48 |
| 3 | OpenHands | None | File read | 235,800 | 38.32 |
| 4 | Orca | None | File read | 240,699 | 45.97 |
| 5 | Paperclip | None | File read | 257,817 | 37.39 |
| 6 | Vibe Kanban | None | File read | 339,941 | 43.38 |

| # | Role handoffs · Default | Handoffs/run | Skill evidence | Tokens ↓ | Seconds ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon Single task | 3 | Full text | **293,669** | 103.12 |
| 2 | Paperclip | 2 | — | 395,774 | **98.26** |
| 3 | MemoWagon Goal | 3 | Full text | 485,360 | 157.07 |
| 4 | OpenHands | 2 | — | 574,903 | 130.61 |
| 5 | Vibe Kanban | 2 | — | 594,551 | 103.74 |
| 6 | Orca | 2 | — | 885,631 | 140.31 |

| # | Role handoffs · ponytail | Handoffs/run | Skill evidence | Tokens ↓ | Seconds ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon Single task | 3 | Full text | **314,581** | **101.65** |
| 2 | Paperclip | 2 | File read | 513,875 | 117.60 |
| 3 | MemoWagon Goal | 3 | Full text | 523,025 | 155.23 |
| 4 | OpenHands | 2 | File read | 565,613 | 142.44 |
| 5 | Vibe Kanban | 2 | File read | 610,724 | 129.81 |
| 6 | Orca | 2 | File read | 748,175 | 144.94 |

- [Handoff records](benchmarks/long-context/matrix24/links.csv)
- [Skill evidence by role](benchmarks/long-context/matrix24/steps.csv)
- [Updated project chat runs](benchmarks/long-context/chat-efficiency/runs.csv)
- [Per-run data](benchmarks/long-context/chat-efficiency/runs.csv)
- [Handoffs by competitor](benchmarks/long-context/matrix24/pairs.csv)

</details>

[![Get rankings and code · 24 setups, 56 files · ZIP · 中文](docs/assets/readme/code-report-en.svg)](docs/assets/readme/memowagon-code.zip?raw=true)

### 200 turns of development. Do earlier rules carry over?

**After 200 turns, can a fresh chat still apply earlier rules?** In a [follow-up test of the updated project chat](benchmarks/long-context/dev200-terra-adaptive.md), it got all 20 calculations right using the original rules, without past answers or file access. The tables below keep the original 200-turn comparison.

Each run started with the same Python reporting project. Over 200 turns the agent added 100 functions, answered 40 queries, integrated 20 reports, added tests 20 times and answered 20 questions about earlier rules without reading files or using tools.

**Work passed** counts correct turns that preserved existing behavior. **Also in format** counts the subset with the requested units, types and reply format. For an integer millisecond field, `0.888 seconds` gives the correct duration, but only `888` can go straight into the field. Matching counts mean no turn failed on format alone.

Each run continued from turn 1 through 200. Each column has its own ranking. Ties share a rank and ① marks the best result.

#### Solo, default

| Runner | Work passed ↑ | Also in format ↑ | Tokens ↓ | Seconds ↓ | Handoff turns | Skill |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Orca | ⑥ 197/200 | ⑥ 197/200 | **① 19,443,744** | ③ 2,167.30 | 0 | None |
| Vibe Kanban | **① 200/200** | **① 200/200** | ② 20,100,635 | ⑥ 3,853.84 | 0 | None |
| Paperclip | ⑤ 198/200 | ⑤ 198/200 | ③ 21,195,985 | ② 2,093.57 | 0 | None |
| MemoWagon Project chat | ④ 199/200 | ④ 199/200 | ④ 23,371,129 | ④ 2,547.33 | 0 | None |
| Native Codex CLI | **① 200/200** | **① 200/200** | ⑤ 25,318,710 | ⑤ 2,567.39 | 0 | None |
| OpenHands | **① 200/200** | **① 200/200** | ⑥ 26,203,542 | **① 1,896.29** | 0 | None |

#### Solo, requested Skill

| Runner | Work passed ↑ | Also in format ↑ | Tokens ↓ | Seconds ↓ | Handoff turns | Skill |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| MemoWagon Project chat | ⑤ 198/200 | ⑤ 198/200 | **① 55,466,808** | ② 3,068.88 | 0 | ponytail |
| Paperclip | **① 200/200** | **① 200/200** | ② 83,606,402 | ③ 3,116.04 | 0 | ponytail |
| Vibe Kanban | **① 200/200** | **① 200/200** | ③ 102,128,703 | ⑥ 4,801.28 | 0 | ponytail |
| OpenHands | **① 200/200** | **① 200/200** | ④ 123,800,844 | **① 2,693.26** | 0 | ponytail |
| Orca | ⑤ 198/200 | ⑤ 198/200 | ⑤ 129,345,871 | ④ 3,405.80 | 0 | ponytail |
| Native Codex CLI | **① 200/200** | **① 200/200** | ⑥ 164,644,574 | ⑤ 3,603.29 | 0 | ponytail |

**What if a setting changes?** We set a delivery schedule, changed the recipient group and asked for the current settings in three separate chats. Both project chat runs recovered **4/4 current settings** and left the unspecified retry limit unknown. [Compare all six setups](benchmarks/long-context/dev200-terra-cross.md)

Each table covers solo development with one run per setup. [Partial handoff runs are listed separately](benchmarks/long-context/dev200-retest.md#交接組進度).

<details>
<summary>Prompts, raw data and earlier runs</summary>

- [Method and missed turns](benchmarks/long-context/dev200-terra.md)
- [All 12 results](benchmarks/long-context/dev200-terra-ranking.csv)
- [Per-turn data](benchmarks/long-context/dev200-terra-turns.csv)
- [Prompts](benchmarks/long-context/dev200-prompts.csv)
- [Earlier Haiku and split runs](benchmarks/long-context/dev200-retest.md)
- [Text recall test](benchmarks/long-context/README.md#six-routes-over-200-turns)

</details>

## One darkroom, seven briefs

[Four workflows](docs/assets/field-test/RESULTS.md) took on the same jobs, from a class booking site to a darkroom game and a business presentation. Across 112 deliveries, **all 28 MemoWagon runs passed their assigned checks**.

Try the [darkroom games](docs/assets/field-test/darkroom.zip) or compare [two film calculators](docs/assets/readme/film-demo.zip).

---

<details>
<summary>Documentation and project resources</summary>

- [Docs](docs/en/README.md)
- [Other MCP clients](docs/en/mcp-clients.md)
- [CLI](docs/en/8-cli-reference.md)
- [Code benchmarks](benchmarks/swebench-verified/README.md)
- [Changelog](CHANGELOG.md)
- [MIT license](LICENSE)
- [Project chat and memory](docs/en/18-chat.md)

</details>
