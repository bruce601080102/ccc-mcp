![MemoWagon. A photographer frames the night train as a passenger waits on the platform.](docs/assets/readme/express.png)

<h1 align="center">Switch AI tools. Keep your progress.</h1>

<p align="center">MemoWagon keeps project history on your machine.<br>Pick up decisions in a new chat with another AI.<br>Split coding, review and testing across roles, or let <strong>Goal</strong> plan stages and verify the whole project.</p>

<p align="center"><strong>37.8% fewer tokens · 11.7% less time</strong><br><a href="#development-benchmarks">Project chat vs. native Claude Code</a><br>Both passed all 34 checks on the billing task.</p>

<p align="center"><a href="#quick-start">Install</a> · <a href="#cross-chat-memory">Memory</a> · <a href="#web-console">Modes</a> · <a href="docs/en/README.md">Docs</a> · <a href="README_ZH.md">繁體中文</a></p>

**If Claude changes the shipping schedule, will Codex know?**

Try these three messages in three fresh chats in the same project.

> **Codex**　Each box holds 17 items. Leave two spaces free. No weekend shipping.<br>
> **Claude**　We now ship on Saturdays. Sundays are still off.<br>
> **Codex**　Can we ship 46 items on Saturday? How many boxes?

**Yes, four boxes.** Three boxes hold 45 items after the allowance. The last item needs its own box. The references above the reply show which project records were used.

## Quick start

With [Python 3.11+](https://www.python.org/downloads/) and [Git](https://git-scm.com/downloads/), run these two commands in a virtual environment.

```bash
pip install -U memowagon
memowagon ui
```

Open the URL printed in your terminal. Sign in to [Codex or Claude Code](docs/en/1-install-and-sign-in.md) under **Settings**, add a trusted project folder and open **Chat**. You can try the example with just one AI tool.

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
py -3 -m venv "$HOME\memowagon-env"
& "$HOME\memowagon-env\Scripts\python.exe" -m pip install -U memowagon
& "$HOME\memowagon-env\Scripts\memowagon.exe" ui
```

Next time on macOS or Linux, run the `source` line and then `memowagon ui`. On Windows, run just the last line.

</details>

<details>
<summary>Update MemoWagon and set project permissions</summary>

Run `pip install -U memowagon` in the same virtual environment and restart the console. MemoWagon opens your existing projects and history.

Only enable writing for projects you trust. Local AI tools can run commands with access beyond the project folder. Model providers receive the content required for the task and apply your account's usage rates. [Permissions and data](docs/en/7-reliability-and-security.md)

</details>

**New in 1.1.0**　[Use Copilot through VS Code](docs/en/20-built-in-agent.md#use-copilot-through-vs-code). Pick a model in MemoWagon and check your remaining quota while VS Code handles the connection. [Release notes](docs/releases/1.1.0.md)

## Cross-chat memory

**One project, three fresh chats, two switches.** We checked nine details across shipping and monthly reports, including two corrections. Only MemoWagon recovered all nine in both directions.

| Setup | Back to Codex | Back to Claude |
| --- | ---: | ---: |
| **MemoWagon** | **9/9** | **9/9** |
| Native | 0/9 | 6/9 |
| Orca | 0/9 | 7/9 |
| Vibe Kanban | 0/9 | 7/9 |
| Paperclip | 0/9 | 7/9 |
| OpenHands | 0/9 | 6/9 |

Each direction ran once with explicit requests to remember the rules. The opening example is abbreviated. A [separate single-model test](benchmarks/long-context/diagnostic-rooms.csv) used casual conversation and topic changes.

<p align="center"><a href="docs/assets/readme/memowagon-memory.zip?raw=true"><img src="docs/assets/readme/memory-report-en.svg" alt="Download chat report · 20 setups, 120 chats · ZIP · 中文" width="348"></a></p>

<details>
<summary>Test conditions and chat transcripts</summary>

Both Codex Terra and Claude Haiku 5.5 had built-in memory enabled. We asked immediately after switching. A score of 0/9 means nine “unknown” answers. Paperclip ran locally without an external memory service.

Unzip the download and open `report.html` to compare replies offline. The ZIP also includes the CSV files.

- [Method and memory settings](benchmarks/long-context/fresh-memory.md)
- [Accuracy, tokens and time for all 20 setups](benchmarks/long-context/fresh-memory-ranking-20.csv)
- [Codex replies after the switch](benchmarks/long-context/fresh-memory-reverse-turns.csv)
- [Replies after returning to Claude](benchmarks/long-context/fresh-memory-turns.csv)

</details>

## Web console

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
<summary>Try it with a refund rule across three chats</summary>

**Try a handoff.** Choose Project chat. Click **New chat** in the same project for each line. One tool is enough. If you have both, switch tools for the second message and switch back for the third.

1. “Deduct $17 per refund. Never refund less than zero. Remember this without editing files.”
2. “Change the refund fee to $23. Keep the other refund rules. Don’t edit files.”
3. “Under our latest refund rules, how much do we refund on a $70 ticket and a $19 ticket? Show the math.”

Expect **$47 and $0**. Check the project records above the reply to see which fee the AI used.

</details>

<details>
<summary>Bring your VS Code and Copilot settings, Skills and local models</summary>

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

### Solo development

Project chat used **37.8% fewer tokens** and took **11.7% less time** than Claude Code directly. It used fewer tokens in all eight comparisons and finished faster in six.

| # | Workflow | Tokens ↓ | Sec ↓ |
| ---: | --- | ---: | ---: |
| 1 | MemoWagon Project chat | **225,654** | **54.59** |
| 2 | Claude Code | 363,061 | 61.83 |
| 3 | Orca | 444,899 | 84.00 |
| 4 | Paperclip | 464,532 | 68.60 |
| 5 | OpenHands | 464,650 | 76.11 |
| 6 | Vibe Kanban | 622,310 | 78.71 |

### Role handoffs

Single task used **33.1% fewer tokens** and took **5.1% less time** than Paperclip, the fastest handoff competitor. Across all four competitors, single task used fewer tokens in all 16 comparisons, saved at least 30% in 13 and finished faster in 12.

| # | Workflow | Tokens ↓ | Sec ↓ |
| ---: | --- | ---: | ---: |
| 1 | MemoWagon Single task | **608,250** | **204.77** |
| 2 | Paperclip | 909,649 | 215.86 |
| 3 | MemoWagon Goal | 1,008,385 | 312.30 |
| 4 | OpenHands | 1,140,516 | 273.05 |
| 5 | Vibe Kanban | 1,205,275 | 233.55 |
| 6 | Orca | 1,633,806 | 285.25 |

Claude Haiku 5.5 processed 6 and 706 entries with default settings and with the ponytail Skill. Tables total all four conditions.

<p align="center"><a href="docs/assets/readme/memowagon-code.zip?raw=true"><img src="docs/assets/readme/code-report-en.svg" alt="Get rankings and code · 24 setups, 56 files · ZIP · 中文" width="348"></a></p>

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

| Runner | Pass ↑ | Tokens ↓<br>Seconds ↓ |
| --- | ---: | ---: |
| Orca | ⑥ 197 | **① 19,443,744**<br>③ 2,167.30 |
| Vibe Kanban | **① 200** | ② 20,100,635<br>⑥ 3,853.84 |
| Paperclip | ⑤ 198 | ③ 21,195,985<br>② 2,093.57 |
| MemoWagon | ④ 199 | ④ 23,371,129<br>④ 2,547.33 |
| Codex CLI | **① 200** | ⑤ 25,318,710<br>⑤ 2,567.39 |
| OpenHands | **① 200** | ⑥ 26,203,542<br>**① 1,896.29** |

#### Solo, requested Skill (ponytail)

| Runner | Pass ↑ | Tokens ↓<br>Seconds ↓ |
| --- | ---: | ---: |
| MemoWagon | ⑤ 198 | **① 55,466,808**<br>② 3,068.88 |
| Paperclip | **① 200** | ② 83,606,402<br>③ 3,116.04 |
| Vibe Kanban | **① 200** | ③ 102,128,703<br>⑥ 4,801.28 |
| OpenHands | **① 200** | ④ 123,800,844<br>**① 2,693.26** |
| Orca | ⑤ 198 | ⑤ 129,345,871<br>④ 3,405.80 |
| Codex CLI | **① 200** | ⑥ 164,644,574<br>⑤ 3,603.29 |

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
<summary>Prompts, raw data and earlier runs</summary>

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

- [Docs](docs/en/README.md)
- [Other MCP clients](docs/en/mcp-clients.md)
- [CLI](docs/en/8-cli-reference.md)
- [Code benchmarks](benchmarks/swebench-verified/README.md)
- [Changelog](CHANGELOG.md)
- [MIT license](LICENSE)
- [Project chat and memory](docs/en/18-chat.md)

</details>
