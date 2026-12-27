# Two hundred turns later, how much do you owe the customer?

A ticket costs $70. Refunds used to cost $17. We changed the fee to $23, then spent most of the conversation talking about inventory, an observatory and invoices. At turn 200 I asked for the refund.

Claude Code and [ccc-mcp](https://github.com/bruce601080102/ccc-mcp) project chat both answered **$47**. I was more surprised by how much each had read along the way.

![Per-turn usage across 200 turns](../assets/readme/context-en.svg)

I used Haiku 5.5 for both runs. Four checkpoints tested 16 facts. Both got all 16 right in their final answers. Including cache and output, Claude Code used 3.01 million tokens and project chat used 1.26 million. The difference in cumulative wait time was 7.38 seconds.

I later ran the same conversation through Orca, Vibe Kanban, Paperclip and OpenHands. Five of the [six routes](../../benchmarks/long-context/README.md#six-routes-over-200-turns) got all 16 facts right. Orca got 13. Project chat used the fewest tokens and had the shortest cumulative wait in this run. I ran each route once, in separate batches with different machine load.

One detail matters here. I only asked for an acknowledgment on 196 turns. Writing code is different. On a separate 14-turn development job, project chat passed 29 checks before I supplied two examples, compared with 28 for Claude Code. Both passed at the end. Project chat used 19% fewer tokens and took about 19 seconds longer.

I buried six billing decisions in a log of 706 entries, then took it up to 2,156. On the largest input, Claude Code finished first and used the fewest tokens. Project chat took 3.54 seconds longer. Across all three lengths, 35 of 36 programs passed all 34 checks. One interpreted an ambiguous rounding rule differently.

Then I opened the code. Some implementations cited record 725. I looked it up. It was a proposal for another station. The actual approval was record 1,725. Project chat got all five IDs right this time. That matters when the next developer follows the comment to change a fare. [Inspect all twelve workflows and their source files](../../benchmarks/long-context/README.md).

## Why I built three ways to work

I started with a simple idea. Give one AI the requirements, one the implementation and one the review. Pretty soon I was watching each of them reread the project. I was spending more, waiting longer and sometimes liking the first draft better.

Today I use **project chat** to change a fare. For refunds, I use a **single task** so a second role can question what happens if someone submits twice or payment fails. For a whole booking site, I start a **Goal**. I want to see the plan before the build and try the entire journey at the end.

## Try the same order twice

These two film calculators were made with Haiku 5.5. Project chat is on the left and Goal on the right. Add two color rolls, one black-and-white roll and fine scans. Both totals should be 720. Watch the filmstrip on the right as you add each roll.

[![Two versions of the same checkout](../assets/readme/film-zh.gif)](../assets/readme/film-zh.mp4)

[Download both sites](../assets/readme/film-demo.zip) · [Try six ticket sites](../assets/rail/README.md)

The photographer and passenger on our cover represent two different questions. Does the design draw your eye to the right place? Can someone who has never seen this site actually buy a ticket? In chat, I can request a visual review of two versions. The first-use check in tasks tries the real page at desktop and phone widths, including default selections and bad input. For slides, it checks rendered pages. For changes involving customer data, I can also request a read-only security review.

## Some of this was just me getting tired of setup

I wanted to share Skills across tools, reuse my VS Code Copilot settings and take my team templates to another machine. The console lets me [select the Skills](6-skills.md) and [export a setup archive](5-configuration.md#your-harness-export-and-import). Credentials stay separate.

If you try it, pick a rule that changed yesterday. Ask what should happen today. You’ll know right away if the handoff worked.

[Get started](../../README.md#quick-start) · [Browse 112 deliveries](../assets/field-test/RESULTS.md) · [Share a public example](https://github.com/bruce601080102/ccc-mcp/issues)
