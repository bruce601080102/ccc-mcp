# Does your AI seem to get worse the longer you chat?

What worries me most is when it remembers a rule perfectly. Last week’s rule.

Imagine changing a refund fee from $17 to $23. The next day you ask the AI to add tests. It puts $17 in the expected result and reports that everything passed. My first question would be **which version of the rule did it see?**

## Three ways to keep working when the context fills up

1. **Ask for a summary and open a fresh chat.** Paste the decisions, completed work and next steps into a new window. You can switch tools at the same time.
2. **Keep the same chat and let the tool compress the history.** As space runs low, it condenses earlier messages so you can keep going in the same window.
3. **Let a separate tool keep the project history and retrieve decisions on demand.** A question about refunds calls for the latest fee. A scheduling change calls for a different set of decisions.

When I built [MemoWagon](https://github.com/bruce601080102/MemoWagon), I wanted to put that third option to a harder test. **If I changed a rule with Codex, could Claude pick it up in a fresh chat?**

One CLI can pass information to another during a run. I wanted to see what survived after I switched chats without pasting a handoff summary.

## Three tools got the box count right and the shipping day wrong

I tried a Saturday shipment. Same project, three new chats, no pasted history. Here’s the short version of the prompts.

| Chat | What I told the AI |
| --- | --- |
| 1 · Claude Code | Each box holds 17 items. Leave two spaces free. We don’t ship on weekends. |
| 2 · Codex | Start shipping on Saturdays. Sundays are still off. |
| 3 · Claude Code | Do we ship on Saturday? How many boxes do we need for 46 items? |

At 15 items per box, the first three boxes hold 45. Item 46 needs a fourth box. In this run Orca, Vibe Kanban and Paperclip all got that calculation right. All three also said we couldn’t ship on Saturday.

A test that checked only the box count would have passed all three answers. Someone using the answer to schedule a pickup might have held the order until Monday.

## Which version of the rule survives the switch?

I reversed the order so Codex got the final question. I also tried a monthly report whose recipient group changed from `pine-35` to `elm-92`. Across the two scenarios I scored nine answers. The two changes mattered most to me.

| Last chat | Switching tools directly | Project chat in MemoWagon |
| --- | --- | --- |
| Claude Code | 6/9, old group, no Saturday shipping | **9/9, new group, Saturday shipping** |
| Codex | 0/9, all nine unknown | **9/9, new group, Saturday shipping** |

Claude Code on its own, without switching tools, also got **9/9**. If you only use Claude, these examples show no extra recall benefit. What keeps me using MemoWagon is that **I can change a rule in Claude and implement it in a fresh Codex chat**.

Finishing in Codex took 499 fewer tokens and 7.71 fewer seconds than switching directly. Finishing in Claude cost 8,872 more tokens and 0.44 more seconds. Either way, what I wanted to keep was the sentence about Saturday shipping.

We ran each direction once, with built-in memory enabled for Claude Haiku 5.5 and Codex Terra. We asked immediately, without waiting for Codex to process background memories. Paperclip used local adapters without an external memory service. This measures immediate recall after a switch. I tested long conversations separately with [200 turns of development](#what-happens-when-the-next-199-requests-change-the-same-project).

[Compare all six setups](../../README.md#cross-chat-memory) · [Download the interactive report with all 120 chats](../../benchmarks/long-context/fresh-memory-20.html) · [Tokens and timing for 20 configurations](../../benchmarks/long-context/fresh-memory-ranking-20.csv)

## Can a model on my own computer pick up the work?

Yes. **The project keeps the history.** I can settle a refund policy in Claude Code, open a fresh chat in the same project, pick Codex and choose a [local model running in Ollama or LM Studio](1-install-and-sign-in.md) to write the tests. The 9/9 scores above cover switches between Claude and Codex. We haven’t measured local model accuracy here.

When I press Send, MemoWagon searches the project records locally. I adapted the string matching approach from [simlistsel.py](https://github.com/bruce601080102/Chatbot-Transfer/blob/main/simlistsel.py), a script I wrote earlier. Common words carry less weight. Exact file names and settings take priority. The search itself needs no model call.

Each search brings back up to four excerpts with sources. I can use the record IDs above the reply to trace the change to $23. If the AI discovers another rule it needs while reading the code, it can run a follow-up search in chats with access to the project lookup tool.

[The run logs](../../benchmarks/long-context/fresh-memory.md) show automatic retrieval on all four questions. Both models answered the shipping question without calling tools. On the monthly report, Claude also read its own memory file and Codex attempted a project lookup that failed to connect. Neither ran another keyword search.

## What if you already have a workflow?

Think about the last time you switched tools. What did you still have to do by hand?

- **Your CLIs already call each other.** That works well for a single run. Can the next fresh chat find a correction made during that run?
- **You already delegate with OpenHands.** Try the same three chats in your setup. Then pick a finished site. Who tried it on a phone, where did they get stuck, and did the next person get screenshots and steps to reproduce it? Those questions led me to build first-use checks into MemoWagon.
- **Your team keeps specs in Notion.** I’d keep the official spec there. I worry about the gap between changing a rule in conversation and updating the page. That’s why I asked the tools to leave project files untouched.
- **You like a native tool with a Skill.** So do I. A Skill can teach an agent how to review refunds. Someone still has to tell it that this project’s refund fee just changed from $17 to $23.

I started this project because I wanted to see AI tools work like colleagues. One would clarify the requirements, another would write the code, and a third would review it. Soon I was watching the token counter and the clock. After all that waiting I sometimes preferred Claude’s first draft.

One run made me open the logs. How did a single billing function take 230,000 tokens?

## Where the extra 111,660 tokens went

I gave Haiku 5.5 a billing problem. Charge 27 per item. Give members 20% off, round up, apply a minimum of 90, then add a night surcharge. A later proposal waived the surcharge. Nobody had approved it.

I mixed six entries into a 706-entry log. Claude Code used 118,268 tokens. My project chat used **229,928**.

Two things stood out in the logs. The words “the following decision records” triggered a lookup path for project history, even though the user had already supplied every record. Then the model forgot the minimum when writing an extra check. It expected 87 and had to investigate.

Cache reads accounted for 109,063 of the 111,660 extra tokens. I changed how MemoWagon distinguishes an attached list from a request to look up older decisions. I also let it group compatible edits and checks. The same 706 entries now took two model replies instead of five. The two runs used **76,463 and 76,257 tokens**. Both still took about two seconds longer than Claude Code on this input.

![Long input with default settings. Project chat went from five replies to two in both retests.](../assets/readme/billing-en.svg)

## When I bring in a reviewer

I use **project chat** to change a refund fee. For duplicate requests and failed payments, I open a **single task** so another role can challenge the implementation. For a whole booking site, I start a **Goal**, review the plan and try the journey from booking to refund.

To test the first two choices, I ran the short and long billing inputs with default settings and again with the ponytail Skill requested. Every program passed the same 34 independent checks.

- **Solo work.** Across four conditions, project chat averaged 225,654 tokens and 54.59 seconds. Claude Code used 363,061 tokens and took 61.83 seconds. That saved **37.8% of tokens and 11.7% of elapsed time**.
- **Handoffs.** Single task used fewer tokens in all 16 comparisons against Orca, Vibe Kanban, Paperclip and OpenHands. It saved at least 30% in 13 and finished faster in 12. Against Paperclip, the fastest competitor overall, it used **33.1% fewer tokens and 5.1% less time**.

Paperclip actually finished first in three of our four head-to-head runs. Single task made up the 7.32-second deficit with an 18.41-second lead on the long input with the Skill requested. If most of your work consists of small changes, look at the short cases.

[Compare 56 programs in the offline report (Chinese)](../../benchmarks/long-context/chat-efficiency/rankings.html) · [Inspect individual runs](../../benchmarks/long-context/chat-efficiency/runs.csv) · [Check handoff costs](../../benchmarks/long-context/matrix24/pairs.csv)

Project chat averages two new runs per condition. The other tools retain their previous matched results. Tokens include cache usage and output, so percentage savings do not translate directly to prices. A test driver arranged the competitor handoffs. Paperclip and OpenHands timings sum the role processes. Load varied across batches.

## What happens when the next 199 requests change the same project?

My first 200-turn recall test asked for a simple acknowledgment 196 times. This time six tools each maintained a Python reporting project. Every ten turns brought five functions, two queries, one report integration, one test update and one question about an earlier decision without consulting the files.

**With Haiku 5.5, project chat and Claude Code each passed 199 of 200 turns.** Project chat used 47.00 million tokens and took 13 minutes 37 seconds in cumulative wait time. Claude Code used 56.47 million and took 15 minutes 29 seconds. Counting only turns that also met the format requirements, Project chat and Vibe Kanban each passed 199 and OpenHands passed 170.

I wanted to know whether earlier decisions or working code would get lost. All six answered 20 out of 20 recall questions correctly. No previously passing function failed a later check. Those two measures gave me no reason to rank one tool above another for recall.

OpenHands passed all 200 value checks. Of the [30 turns that missed the format](../../benchmarks/long-context/dev200-openhands-format.csv), eight returned seconds, 19 integration checks hit the same elapsed-time field again, and three queries included extra prose. A caller that reads seconds as milliseconds would underestimate the time by a factor of 1,000.

The stricter column checks the unit and format too. On turn 11 Claude Code returned 107.441 seconds. The caller expected 107441, an integer in milliseconds. Project chat met that stricter standard on 199 turns, Claude Code on 178. An early choice of units can affect many later integration checks.

I reopened turn 197, the one project chat missed. The brief asked for pairs and also said to deduplicate turn numbers. The implementation counted five distinct turns. The grader expected seven pairs because two turns had multiple matches. I kept the original score.

I compared the retained project chat run with the five earlier runs. The results describe performance on this project. They cannot isolate the effect of context length.

[Six-way development results](../../benchmarks/long-context/dev200-c-ranking.csv) · [All 200 prompts](../../benchmarks/long-context/dev200-prompts.csv) · [Earlier recall test](../../benchmarks/long-context/README.md#six-routes-over-200-turns)

## Can a fresh chat recover rules from 200 turns of work?

In a separate Codex-only test, I set a delivery schedule in one chat. In another I changed the recipient group from cedar-82 to maple-39. In a third I asked for the current settings, including a retry limit I had never specified.

Each of six setups tried this twice with GPT-6.1 Terra. Project chat recovered the code, updated group, weekday and time both times and left the retry limit unknown. The other five local setups did not recover those chat-only decisions. All six answered both specification questions correctly when they could check the code.

Some questions take more than one old rule. To find the most expensive route, you need both the grouping rule and the rates. In fresh chats, project chat answered 8 and 9 of 20 calculations from earlier rules. I keep [fresh-chat results](../../benchmarks/long-context/dev200-terra-cross.md) separate from the [continuous development rankings](../../benchmarks/long-context/dev200-terra.md).

## Try the same order twice

These two film calculators were made with Haiku 5.5. Project chat is on the left and Goal on the right. Add two color rolls, one black-and-white roll and fine scans. Both totals should be 720. Watch the filmstrip on the right as you add each roll.

[![Two versions of the same checkout](../assets/readme/film-zh.gif)](../assets/readme/film-zh.mp4)

[Download both sites](../assets/readme/film-demo.zip) · [Try six ticket sites](../assets/rail/README.md)

The photographer and passenger on our cover represent two different questions. Does the design draw your eye to the right place? Can someone who has never seen this site actually buy a ticket? In chat, I can request a visual review of two versions. The first-use check in tasks tries the real page at desktop and phone widths, including default selections and bad input. For slides, it checks rendered pages. For changes involving customer data, I can also request a read-only security review.

## Some of this was just me getting tired of setup

I wanted to share Skills across tools, reuse my VS Code Copilot settings and take my team templates to another machine. The console lets me [select the Skills](6-skills.md) and [export a setup archive](5-configuration.md#your-harness-export-and-import). Credentials stay separate.

If you try it, pick a rule that changed yesterday. Ask what should happen today. You’ll know right away if the handoff worked.

[Get started](../../README.md#quick-start) · [Browse 112 deliveries](../assets/field-test/RESULTS.md) · [Share a public example](https://github.com/bruce601080102/MemoWagon/issues)
