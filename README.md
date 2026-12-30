<h1 align="center"><img src="src/ccc_mcp/vscode/icon.png" width="38" height="38" align="absmiddle" alt=""> MemoWagon<a name="switch-ai-tools-keep-your-progress"></a></h1>

<p align="center">
  <img src="docs/assets/readme/badges.svg" width="316" alt="Python 3.11+ · MCP stdio / HTTP · MIT">
</p>

<h3 align="center">Switch coding agents without repeating yourself.</h3>

<p align="center">A local workspace for Claude Code and Codex.<br>
New chats retrieve project decisions and show their sources.<br>
<strong>Single task</strong> assigns roles for coding, review and testing.<br>
<strong>Goal</strong> plans, builds in stages and tests end to end.</p>

<p align="center"><strong>37.8% fewer tokens · 11.7% less time</strong><br>
<sub><a href="#tokens-and-time-for-one-billing-function">Billing task</a> · Project chat and Claude Code CLI both passed 34/34</sub></p>

<p align="center"><strong>English</strong> · <a href="README_ZH.md">繁體中文</a> · <a href="README_CN.md">简体中文</a> · <a href="#quick-start">Install ↓</a></p>

<p align="center">
  <a href="docs/assets/readme/handoff-en.gif">
    <picture>
      <source media="(max-width: 640px)" srcset="docs/assets/readme/handoff-en-mobile.gif">
      <img src="docs/assets/readme/handoff-en.gif" width="800" alt="Three new chats. Codex sets a fee of 17 and a minimum of 0. Claude Code changes the fee to 23. Codex sees both source IDs and writes assertions for 47 and 0.">
    </picture>
  </a>
  <br>
  <sub>Three new chats in one project. Waits trimmed. · <a href="docs/assets/readme/handoff-en.png">Still</a></sub>
</p>

**Only the fee changed.** A ticket priced at 70 now gets 47 back. A ticket priced at 19 still gets 0. Codex needed both the update and the original minimum.

## Quick start

Install Python 3.11+ and Git, then run these commands in a virtual environment.

```bash
pip install -U memowagon
memowagon ui
```

1. Open the local URL printed in your terminal. In **Settings → Local CLI**, install and sign in to [Claude Code or Codex](docs/en/1-install-and-sign-in.md). Connect both to switch tools, or try three chats with just one.
2. In **Projects**, create a project called `ticket-demo` in a new, empty folder you trust. Leave file editing enabled and open **Chat**. If you added an existing folder, select **Enable write** on the project page first.

**Where does the data go?** MemoWagon stores project history locally. Cloud providers receive the context needed for the task and count usage against your account. Local tools can run commands outside the project folder. [Permissions and data](docs/en/7-reliability-and-security.md)

<details>
<summary>Installation by platform and updates</summary>

With [Python 3.11+](https://www.python.org/downloads/) and [Git](https://git-scm.com/downloads/), run these two commands in a virtual environment.

**macOS / Linux**

```bash
python3 -m venv ~/.venvs/memowagon
source ~/.venvs/memowagon/bin/activate
pip install -U memowagon
memowagon ui
```

**Windows PowerShell**

```powershell
py -3 -m venv "$HOME\memowagon-env"
& "$HOME\memowagon-env\Scripts\python.exe" -m pip install -U memowagon
& "$HOME\memowagon-env\Scripts\memowagon.exe" ui
```

Next time on macOS or Linux, run the `source` line and then `memowagon ui`. On Windows, run just the last line.

Run `pip install -U memowagon` in the same virtual environment and restart the console. MemoWagon opens your existing projects and history.

</details>

## Try it in three chats

Stay in **Project chat** in the same project. For each message, click **New chat**, then choose the tool in **Model settings**.

**1 · Codex**

> Remember the refund policy. Deduct a fee of 17 per ticket. Refunds cannot go below zero. Don't edit any files.

**2 · Claude Code**

> Change the refund fee to 23 per ticket. Keep the other rules. Don't edit any files.

**3 · Codex**

> Using the project's current refund policy, write two Python assertions for tickets priced at 70 and 19. Use refund(price). Return only the two lines. Don't edit any files.

Codex wrote these assertions in the recording. It didn't run them.

```python
assert refund(70) == 47
assert refund(19) == 0
```

**Got 53 or −4?** A refund of 53 uses the old fee. A refund of −4 misses the minimum. Above the reply, **Related project records provided** lists the IDs sent to the model. Open the earlier chats from the sidebar and compare the ID at the end of each URL with that list.

<details>
<summary>Open both source conversations and check the recording setup</summary>

- [CHAT-8626b35c503c · Codex set the fee and minimum](docs/assets/readme/handoff-source-1.png)
- [CHAT-2f7b6e3f6e08 · Claude Code updated only the fee](docs/assets/readme/handoff-source-2.png)

We started with an empty folder, no project rules or prior chats, and the default [project memory settings](docs/en/18-chat.md). Codex GPT-6.1 Terra → Claude Code Haiku 5.5 → Codex GPT-6.1 Terra, all on low effort. The IDs show what MemoWagon supplied. They can't establish how the model used each record or exclude other memory sources.

The button close-ups and narrow-screen views were recorded separately in the same project. The answers are from the original three chats.

</details>

## How it fits into your workflow

**Keep your terminal or app.** The demo uses MemoWagon’s **Project chat**, which looks up relevant records when you send a message. For [Claude Code in the terminal](https://code.claude.com/docs/en/mcp) or the [Codex app](https://developers.openai.com/codex/mcp/), [connect MemoWagon as a local MCP server](docs/en/mcp-clients.md) and use the same registered project. The console can stay closed.

Local MCP also exposes write tools. Connect only trusted clients. Try this lookup using the wording from your project.

> Use MemoWagon’s `get_context` with project_id `ticket-demo` and query `refund policy`. Show the original rule, the change and their source IDs.

MCP also exposes `get_work_overview` for progress. The client has to call the tools. MemoWagon can retrieve its own project history, but it doesn’t import private chats from other apps. Keep standing instructions in `AGENTS.md`. Use the conversation history to check when a rule changed.

## Cross-chat memory

### Switching between Claude Code and Codex

In a separate test, we checked nine details about shipping and monthly reports. Each scenario used three fresh chats in one project. We explicitly asked the AI to remember the rules, corrected two rules across the scenarios and asked immediately after switching back. **One run in each direction.**

| Setup | Back to Codex | Back to Claude |
| --- | ---: | ---: |
| **MemoWagon** | **9/9** | **9/9** |
| Native | 0/9 | 6/9 |
| Orca | 0/9 | 7/9 |
| Vibe Kanban | 0/9 | 7/9 |
| Paperclip | 0/9 | 7/9 |
| OpenHands | 0/9 | 6/9 |

MemoWagon recovered all nine details both ways in this test. A [single-model test](benchmarks/long-context/diagnostic-rooms.csv) also included small talk and topic changes.

Both Codex Terra and Claude Haiku 5.5 had built-in memory enabled. A score of 0/9 means nine “unknown” answers. Paperclip ran locally without an external memory service.

<details>
<summary>Compare all 20 setups, settings and transcripts</summary>

<p align="center"><a href="docs/assets/readme/memowagon-memory.zip?raw=true"><img src="docs/assets/readme/memory-report-en.svg" alt="Download chat report · 20 setups, 120 chats · ZIP · 中文" width="348"></a></p>

Unzip the download and open `report.html` to compare replies offline. The ZIP also includes the CSV files.

- [Method and memory settings](benchmarks/long-context/fresh-memory.md)
- [Accuracy, tokens and time for all 20 setups](benchmarks/long-context/fresh-memory-ranking-20.csv)
- [Codex replies after the switch](benchmarks/long-context/fresh-memory-reverse-turns.csv)
- [Replies after returning to Claude](benchmarks/long-context/fresh-memory-turns.csv)

</details>

### One model, 100 fresh projects

What happens when you change a rule, talk about something else, then ask about it in a new chat? Each setup used Claude Haiku 5.5 on low effort across 322 chats. Only the last reply in each project counted. An exact match required the right answer in the requested format, ignoring surrounding whitespace.

| Setup | Exact matches | Hit rate ↑ | Tokens ↓ | Seconds ↓ |
| --- | ---: | ---: | ---: | ---: |
| **MemoWagon** | **91/100** | **91%** | **1,571,686** | **593.53** |
| Orca | 19/100 | 19% | 7,493,798 | 1,812.58 |
| Paperclip | 15/100 | 15% | 9,257,053 | 2,106.27 |
| Vibe Kanban | 13/100 | 13% | 9,392,857 | 2,016.18 |
| Claude Code | 11/100 | 11% | 6,391,604 | 1,540.10 |
| OpenHands | 9/100 | 9% | 7,600,066 | 1,747.63 |

**91 of 100 replies matched exactly.** Six more gave the right answer with different formatting or extra text. Three got the substance wrong. For example, MemoWagon retrieved the 720 free-shipping threshold, but the model said a 650 order qualified.

**Test limits.** The comparison runners had additional tool restrictions that blocked some file and memory operations. Four runs overlapped in part. Times include retries and interruptions. These figures describe this setup only.

[Method and exclusions](benchmarks/performance/rooms100/competition/README.md) · [All 100 replies per setup](benchmarks/performance/rooms100/competition/pairs.csv)

## Tokens and time for one billing function

We gave Claude Haiku 5.5 the same Python billing task with 6 or 706 records, each with and without a requested `ponytail` Skill. Both setups passed all **34 independent checks**.

| Four conditions combined | Tokens | Elapsed |
| --- | ---: | ---: |
| Claude Code CLI | 363,061 | 61.83 s |
| MemoWagon Project chat (mean of two passes) | 225,654 | 54.59 s |

Project chat averaged **37.8% fewer tokens** and **11.7% less time**. It used fewer tokens in 8 of 8 pairs and finished faster in 6. On the long input without a requested Skill, it took **2.02 s and 1.45 s longer**.

The CLI ran once per condition in an earlier parallel batch. We compared both sequential passes against that baseline. Counts include tool calls and retries, with cached input counted once. Cache reads explain about 94% of the token gap. Billing depends on pricing. The comparison covers the whole workflow, so it can't isolate the effect of memory.

<details>
<summary>Check each run and its token counts</summary>

[Full benchmarks](#development-benchmarks) · [Three work modes](#web-console) · [Runs](benchmarks/long-context/chat-efficiency/runs.csv) · [Per-reply usage](benchmarks/long-context/chat-efficiency/replies.csv)

</details>

## Web console

![MemoWagon. A photographer frames the night train as a passenger waits on the platform.](docs/assets/readme/express.png)

**Changing one price or building the whole booking flow?** Choose a mode based on how much work you want to hand over.

| Mode | Example from a ticketing project |
| --- | --- |
| [Project chat](docs/en/18-chat.md) | Change the refund fee to $23 and check two fares. |
| [Single task](docs/en/14-ai-team-and-roles.md) | Implement refunds. Have another role review low fares, duplicate requests and rollbacks. |
| [Staged Goal](docs/en/15-goal-planner.md) | Approve a plan for the whole site. Build in stages and test booking, pickup and refunds together. |

New chats start in **Project chat**. While one chat edits files, you can ask questions in another with **Ask only**. For a running Goal, select **Pause goal** beside its progress link.

Select **Choose automatically** to get a local mode suggestion without a model call. When the conversation is ready to become a task, confirm the proposal to carry the brief forward.

<a href="docs/assets/readme/architecture-en.svg">
  <picture>
    <source media="(max-width: 640px)" srcset="docs/assets/readme/architecture-en-mobile.svg">
    <img src="docs/assets/readme/architecture-en.svg" alt="MemoWagon architecture. Requests enter through the console or MCP. Three work modes retrieve relevant local project history and record changes. Tasks go through development, tests, review and applicable first-use checks before delivery.">
  </picture>
</a>

<details>
<summary>Another example · Saturday shipping</summary>

**If Claude changes the shipping schedule, will Codex know?**

Try these three messages in three fresh chats in the same project.

> **Codex**　Each box holds 17 items. Leave two spaces free. No weekend shipping.<br>
> **Claude**　We now ship on Saturdays. Sundays are still off.<br>
> **Codex**　Can we ship 46 items on Saturday? How many boxes?

**Expected result** · Yes, four boxes. Three boxes hold 45 items after the allowance. The last item needs its own box.

</details>

<details>
<summary>Bring your VS Code and Copilot settings, Skills and local models</summary>

**New in 1.1.1**　Check how much input came from cache when Claude Code or Codex reports per-call usage. Copilot SDK replies show AI credits when reported. Missing usage no longer appears as zero tokens. [Release notes](docs/releases/1.1.1.md)

[Use Copilot through VS Code](docs/en/20-built-in-agent.md#use-copilot-through-vs-code). Pick a model in MemoWagon and check your remaining quota while VS Code handles the connection.

**Already using VS Code or Copilot?** [Reuse your hooks, MCP servers, skills and project instructions](docs/en/20-built-in-agent.md#reuse-vs-code-and-copilot-settings) in all three modes.

Connect [Ollama or LM Studio through Codex](docs/en/1-install-and-sign-in.md) to share project history with a local model.

Share a Skill across tools in [Skills & MCP](docs/en/6-skills.md) or turn a VS Code Copilot prompt into a reusable Skill. The [built-in assistant](docs/en/20-built-in-agent.md) can import custom model groups from VS Code Copilot JSON.

In [Settings → Backup](docs/en/5-configuration.md#your-harness-export-and-import), pack Skills, MCP settings, and team templates into one ZIP. On the next computer, preview the contents, import them, then connect your accounts and local tools.

You can also connect [ChatGPT](docs/en/2-connect-chatgpt.md) and [other clients](docs/en/mcp-clients.md) to the same project over MCP.

</details>

<details>
<summary>Already using agents and Skills?</summary>

| Your current workflow | Where MemoWagon helps |
| --- | --- |
| One CLI calls another | A fresh chat retrieves relevant project decisions. Follow the source to check which version of a rule came through. |
| You delegate with OpenHands or another agent tool | See the diff, tests and token use by role together. Turn a first-use finding into a follow-up task with screenshots and steps to reproduce it. |
| You keep specs in Notion or a project document | Keep your existing docs. A decision made in project chat can carry over before anyone updates the spec. |
| You use a native tool with a Skill | Type `/` in project chat to choose a Skill for a quick edit. When you want an independent review, confirm the proposal to carry the brief into a task. |

[How the modes work](docs/en/4-workflow.md) · [The story behind MemoWagon](docs/en/why-memowagon.md)

</details>

## One brief, two train tickets

[The same booking brief](docs/assets/rail/brief.txt) produced two sites. Both let you switch departures, change the party size, collect a ticket and return to booking. Click either image to enlarge it.

| Claude Code directly | MemoWagon |
|:---:|:---:|
| [![Sunset booking in Claude Code](docs/assets/rail/opus-native-sunset.webp)](docs/assets/rail/opus-native-sunset.webp) | [![Sunset booking in MemoWagon](docs/assets/rail/opus-ccc-sunset.webp)](docs/assets/rail/opus-ccc-sunset.webp) |

[We tried both on desktop and mobile](docs/assets/rail/README.md). Both tickets showed the correct departure and fare, NT$680 for one passenger by moonlight and NT$2,080 for four at sunset.

### Four ways to check a ticket

| Role | What to check |
| :---: | --- |
| <img src="docs/assets/readme/engineer.png" width="52" alt=""><br>Engineer | Do four sunset tickets cost NT$2,080? Check the diff, test command and result together. |
| <img src="docs/assets/readme/guard.png" width="52" alt=""><br>Security reviewer | Could booking details leak into logs? Add a read-only Goal review and choose findings to fix. |
| <img src="docs/assets/readme/photographer.png" width="52" alt=""><br>Photographer | Do you see the train or the price first? Select **Review this work** for a six-axis score and [compare versions](docs/assets/readme/review-en.png). |
| <img src="docs/assets/readme/passenger.png" width="52" alt=""><br>Passenger | Can a new visitor collect a ticket on a phone? The first-use check tries desktop and mobile widths and records screenshots and steps to reproduce issues. |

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

<details>
<summary>One darkroom, seven briefs</summary>

[Four workflows](docs/assets/field-test/RESULTS.md) took on the same jobs, from a class booking site to a darkroom game and a business presentation. Across 112 deliveries, **all 28 MemoWagon runs passed their assigned checks**.

Try the [darkroom games](docs/assets/field-test/darkroom.zip) or compare [two film calculators](docs/assets/readme/film-demo.zip).

</details>

## Development benchmarks

All 12 workflows passed **34 independent checks** on the same billing feature. We ranked solo and team runs separately.

Claude Haiku 5.5 processed 6 and 706 entries with default settings and with the ponytail Skill. Tables total all four conditions.

### Solo development

Ranked by total tokens. Project chat is the mean of two passes. The other rows use the earlier batch. [Compare individual runs and regressions](benchmarks/long-context/chat-efficiency/README.md).

<details>
<summary>Compare six solo workflows</summary>

| # | Workflow | Tokens ↓ | Sec ↓ |
| ---: | --- | ---: | ---: |
| 1 | MemoWagon Project chat | **225,654** | **54.59** |
| 2 | Claude Code | 363,061 | 61.83 |
| 3 | Orca | 444,899 | 84.00 |
| 4 | Paperclip | 464,532 | 68.60 |
| 5 | OpenHands | 464,650 | 76.11 |
| 6 | Vibe Kanban | 622,310 | 78.71 |

</details>

### Role handoffs

Single task used **33.1% fewer tokens** and took **5.1% less time** than Paperclip, the fastest handoff competitor. Across all four competitors, single task used fewer tokens in all 16 comparisons, saved at least 30% in 13 and finished faster in 12.

Four runs were slower, three against Paperclip and one against Vibe Kanban. Goal used a single stage including planning and took the longest overall.

<details>
<summary>Compare six handoff workflows</summary>

| # | Workflow | Tokens ↓ | Sec ↓ |
| ---: | --- | ---: | ---: |
| 1 | MemoWagon Single task | **608,250** | **204.77** |
| 2 | Paperclip | 909,649 | 215.86 |
| 3 | MemoWagon Goal | 1,008,385 | 312.30 |
| 4 | OpenHands | 1,140,516 | 273.05 |
| 5 | Vibe Kanban | 1,205,275 | 233.55 |
| 6 | Orca | 1,633,806 | 285.25 |

</details>

<details>
<summary>Handoff counts, Skill evidence and token breakdowns</summary>

**Handoffs/run** counts verified transfers of one role’s output to the next. **Skill evidence** shows whether the default and requested runs supplied the full ponytail instructions or recorded a successful file read.

| # | Solo development | Handoffs/run | Skill evidence | Total tokens ↓ | Seconds ↓ | Default ↓ | With Skill ↓ |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | MemoWagon Project chat | None | On request | **225,654** | **54.59** | **99,638** | **126,016** |
| 2 | Claude Code | None | On request | 363,061 | 61.83 | 161,847 | 201,214 |
| 3 | Orca | None | On request | 444,899 | 84.00 | 204,200 | 240,699 |
| 4 | Paperclip | None | On request | 464,532 | 68.60 | 206,715 | 257,817 |
| 5 | OpenHands | None | On request | 464,650 | 76.11 | 228,850 | 235,800 |
| 6 | Vibe Kanban | None | On request | 622,310 | 78.71 | 282,369 | 339,941 |

| # | Team workflow | Handoffs/run | Skill evidence | Total tokens ↓ | Seconds ↓ | Default ↓ | With Skill ↓ |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | MemoWagon Single task | 3 | Both | **608,250** | **204.77** | **293,669** | **314,581** |
| 2 | Paperclip | 2 | On request | 909,649 | 215.86 | 395,774 | 513,875 |
| 3 | MemoWagon Goal | 3 | Both | 1,008,385 | 312.30 | 485,360 | 523,025 |
| 4 | OpenHands | 2 | On request | 1,140,516 | 273.05 | 574,903 | 565,613 |
| 5 | Vibe Kanban | 2 | On request | 1,205,275 | 233.55 | 594,551 | 610,724 |
| 6 | Orca | 2 | On request | 1,633,806 | 285.25 | 885,631 | 748,175 |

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

</details>

<details>
<summary>Download the comparison and inspect handoffs by role</summary>

<p align="center"><a href="docs/assets/readme/memowagon-code.zip?raw=true"><img src="docs/assets/readme/code-report-en.svg" alt="Get rankings and code · 24 setups, 56 files · ZIP · 中文" width="348"></a></p>

- [Handoff records](benchmarks/long-context/matrix24/links.csv)
- [Skill evidence by role](benchmarks/long-context/matrix24/steps.csv)
- [Updated project chat runs](benchmarks/long-context/chat-efficiency/runs.csv)
- [Handoffs by competitor](benchmarks/long-context/matrix24/pairs.csv)

</details>

### 200 turns of development

Each setup ran GPT-6.1 Terra (low) for 200 turns on the same Python report, adding functions, querying data, integrating changes, testing and recalling 20 rules without files.

**Work passed** counts correct results that preserved existing features. **Also in format** counts results ready for the caller. If the caller needs integer milliseconds, `0.888 seconds` passes only the first check. `888` passes both. Each column ranks independently, with ties.

Every passing answer in these runs also met the format requirement, so one column covers both scores out of 200. MemoWagon used Project chat.

#### Solo, default

<details>
<summary>Project chat passed 199/200 · Compare all six runs</summary>

| Runner | Pass ↑ | Tokens ↓<br>Seconds ↓ |
| --- | ---: | ---: |
| Orca | ⑥ 197 | **① 19,443,744**<br>③ 2,167.30 |
| Vibe Kanban | **① 200** | ② 20,100,635<br>⑥ 3,853.84 |
| Paperclip | ⑤ 198 | ③ 21,195,985<br>② 2,093.57 |
| MemoWagon | ④ 199 | ④ 23,371,129<br>④ 2,547.33 |
| Codex CLI | **① 200** | ⑤ 25,318,710<br>⑤ 2,567.39 |
| OpenHands | **① 200** | ⑥ 26,203,542<br>**① 1,896.29** |

</details>

#### Solo, requested Skill (ponytail)

<details>
<summary>Project chat passed 198/200 · Compare all six runs</summary>

| Runner | Pass ↑ | Tokens ↓<br>Seconds ↓ |
| --- | ---: | ---: |
| MemoWagon | ⑤ 198 | **① 55,466,808**<br>② 3,068.88 |
| Paperclip | **① 200** | ② 83,606,402<br>③ 3,116.04 |
| Vibe Kanban | **① 200** | ③ 102,128,703<br>⑥ 4,801.28 |
| OpenHands | **① 200** | ④ 123,800,844<br>**① 2,693.26** |
| Orca | ⑤ 198 | ⑤ 129,345,871<br>④ 3,405.80 |
| Codex CLI | **① 200** | ⑥ 164,644,574<br>⑤ 3,603.29 |

</details>

<details>
<summary>Separate rankings for work and format, with handoff counts and Skill settings</summary>

**Solo, default**

| Runner | Work passed ↑ | Also in format ↑ | Tokens ↓ | Seconds ↓ | Handoff turns | Skill |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Orca | ⑥ 197/200 | ⑥ 197/200 | **① 19,443,744** | ③ 2,167.30 | 0 | None |
| Vibe Kanban | **① 200/200** | **① 200/200** | ② 20,100,635 | ⑥ 3,853.84 | 0 | None |
| Paperclip | ⑤ 198/200 | ⑤ 198/200 | ③ 21,195,985 | ② 2,093.57 | 0 | None |
| MemoWagon Project chat | ④ 199/200 | ④ 199/200 | ④ 23,371,129 | ④ 2,547.33 | 0 | None |
| Native Codex CLI | **① 200/200** | **① 200/200** | ⑤ 25,318,710 | ⑤ 2,567.39 | 0 | None |
| OpenHands | **① 200/200** | **① 200/200** | ⑥ 26,203,542 | **① 1,896.29** | 0 | None |

**Solo, requested Skill**

| Runner | Work passed ↑ | Also in format ↑ | Tokens ↓ | Seconds ↓ | Handoff turns | Skill |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| MemoWagon Project chat | ⑤ 198/200 | ⑤ 198/200 | **① 55,466,808** | ② 3,068.88 | 0 | ponytail |
| Paperclip | **① 200/200** | **① 200/200** | ② 83,606,402 | ③ 3,116.04 | 0 | ponytail |
| Vibe Kanban | **① 200/200** | **① 200/200** | ③ 102,128,703 | ⑥ 4,801.28 | 0 | ponytail |
| OpenHands | **① 200/200** | **① 200/200** | ④ 123,800,844 | **① 2,693.26** | 0 | ponytail |
| Orca | ⑤ 198/200 | ⑤ 198/200 | ⑤ 129,345,871 | ④ 3,405.80 | 0 | ponytail |
| Native Codex CLI | **① 200/200** | **① 200/200** | ⑥ 164,644,574 | ⑤ 3,603.29 | 0 | ponytail |

</details>

Each table covers solo development with one run per setup. [Partial handoff runs are listed separately](benchmarks/long-context/dev200-retest.md#交接組進度).

<details>
<summary>Follow-up tests in fresh chats</summary>

**After 200 turns, can a fresh chat still apply earlier rules?** In a [follow-up test of the updated project chat](benchmarks/long-context/dev200-terra-adaptive.md), it got all 20 calculations right using the original rules, without past answers or file access. The tables above keep the original 200-turn comparison.

**What if a setting changes?** We set a delivery schedule, changed the recipient group and asked for the current settings in three separate chats. Both project chat runs recovered **4/4 current settings** and left the unspecified retry limit unknown. [Compare all six setups](benchmarks/long-context/dev200-terra-cross.md)

</details>

<details>
<summary>Original prompts, missed turns and earlier runs</summary>

- [Method and missed turns](benchmarks/long-context/dev200-terra.md)
- [All 12 results](benchmarks/long-context/dev200-terra-ranking.csv)
- [Per-turn data](benchmarks/long-context/dev200-terra-turns.csv)
- [Prompts](benchmarks/long-context/dev200-prompts.csv)
- [Earlier Haiku and split runs](benchmarks/long-context/dev200-retest.md)
- [Text recall test](benchmarks/long-context/README.md#six-routes-over-200-turns)

</details>

---

<p align="center"><a href="docs/en/README.md">Docs</a> · <a href="docs/en/why-memowagon.md">Our story</a> · <a href="CHANGELOG.md">Changes</a> · <a href="LICENSE">MIT</a></p>

<details>
<summary>Documentation and project resources</summary>

- [Other MCP clients](docs/en/mcp-clients.md)
- [CLI](docs/en/8-cli-reference.md)
- [Code benchmarks](benchmarks/swebench-verified/README.md)
- [Project chat and memory](docs/en/18-chat.md)

</details>

Which decision did you have to repeat? [Share a minimal example](https://github.com/bruce601080102/MemoWagon/issues) with private details removed.

## Community

- [LINUX DO](https://linux.do/) — Developer community
