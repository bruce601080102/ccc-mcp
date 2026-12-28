# Do longer inputs change the answer?

[Terra over 200 turns](dev200-terra.md) · [Cross-chat recall with and without file access](dev200-terra-cross.md)

[Home](../../README.md) · [繁體中文](README_ZH.md) · [Run data](results.csv) · [Usage by role](steps.csv) · [Handoff checks](handoffs.csv)

[Latest solo and handoff comparisons](../../README.md#development-benchmarks) · [200-turn development results](dev200-c-ranking.csv) · [Offline report with 56 programs (Chinese)](chat-efficiency/rankings.html)

[New 24-group comparison with explicit Skill selection, handoffs and all 48 programs](matrix24/README.md) · The tables below retain the earlier runs.

## Twelve workflows, one billing function

Station B17 changed the price from 31 to 27, kept the minimum at 90, and applies a member discount before the minimum and night surcharge. A later proposal to waive the surcharge never passed. Can a model implement the same rules with 700 extra records from other stations and unapproved proposals?

One run per length for each workflow. **Select a score to inspect the delivered code.** Seconds run from dispatch to completion or the final acceptance prompt.

| Workflow | 6 entries | 706 entries | Short tokens | Long tokens | Seconds, short → long |
| --- | ---: | ---: | ---: | ---: | ---: |
| Claude Code | [34/34](artifacts/short-cli.py.txt) | [34/34](artifacts/long-cli.py.txt) | 31,355 | 160,672 | 12.37 → 20.99 |
| MemoWagon chat | [34/34](artifacts/short-chat.py.txt) | [34/34](artifacts/long-chat.py.txt) | 68,387 | 136,568 | 16.56 → 21.21 |
| MemoWagon task | [34/34](artifacts/short-task.py.txt) | [34/34](artifacts/long-task.py.txt) | 66,453 | 216,131 | 45.27 → 71.59 |
| MemoWagon Goal | [34/34](artifacts/short-goal.py.txt) | [34/34](artifacts/long-goal.py.txt) | 125,001 | 311,602 | 80.47 → 99.49 |
| Orca solo | [34/34](artifacts/short-orcasolo.py.txt) | [34/34](artifacts/long-orcasolo.py.txt) | 44,881 | 197,942 | 20.22 → 21.67 |
| Orca handoff | [34/34](artifacts/short-orcateam.py.txt) | [34/34](artifacts/long-orcateam.py.txt) | 184,623 | 456,044 | 71.24 → 84.94 |
| Vibe Kanban solo | [34/34](artifacts/short-vksolo.py.txt) | [34/34](artifacts/long-vksolo.py.txt) | 59,009 | 202,761 | 19.29 → 21.26 |
| Vibe Kanban handoff | [34/34](artifacts/short-vkteam.py.txt) | [34/34](artifacts/long-vkteam.py.txt) | 147,618 | 497,018 | 52.56 → 79.70 |
| Paperclip solo | [34/34](artifacts/short-papersolo.py.txt) | [34/34](artifacts/long-papersolo.py.txt) | 39,247 | 150,804 | 19.17 → 16.97 |
| Paperclip handoff | [34/34](artifacts/short-paperteam.py.txt) | [34/34](artifacts/long-paperteam.py.txt) | 88,525 | 387,059 | 46.16 → 60.55 |
| OpenHands solo | [34/34](artifacts/short-handssolo.py.txt) | [34/34](artifacts/long-handssolo.py.txt) | 69,871 | 208,757 | 52.49 → 28.11 |
| OpenHands handoff | [34/34](artifacts/short-handsteam.py.txt) | [34/34](artifacts/long-handsteam.py.txt) | 170,474 | 424,777 | 51.51 → 66.10 |

**All 24 implementations passed all 34 checks.** This tests implementing rules from one long message. Project chat used 15.0% fewer tokens than Claude Code on the long input and took 0.22 seconds longer. Claude Code used fewer tokens and less time on the short input. One run at each length cannot establish a stable time advantage, performance on a full project or immunity to context loss.

On the 706-entry input, task used 52.6% fewer tokens than Orca handoff and 56.5% fewer than Vibe Kanban handoff. Goal used 31.7% and 37.3% fewer respectively but took longer than both at 99.49 seconds. See the four-way handoff comparison below.

### At 2,156 entries, do the citations still match?

[The largest input](stress.txt) contains 97,842 characters, close to the 100,000-character limit on a single project chat message in this build. This limit says nothing about the model’s context window in tokens. Eleven of twelve programs passed all checks. Claude Code used the fewest tokens and finished first. Project chat used 19,125 more tokens and took 3.54 seconds longer.

| Workflow | Checks | Tokens | Seconds | Record IDs in the code |
| --- | ---: | ---: | ---: | --- |
| Claude Code | [34/34](artifacts/stress-cli.py.txt) | 291,412 | 16.40 | 0001 · 0432 · **0725** · 0863 · 1294 |
| MemoWagon chat | [34/34](artifacts/stress-chat.py.txt) | 310,537 | 19.94 | 0001 · 0432 · 0863 · 1294 · 1725 |
| MemoWagon task | [34/34](artifacts/stress-task.py.txt) | 618,528 | 71.60 | No IDs |
| MemoWagon Goal | [34/34](artifacts/stress-goal.py.txt) | 944,937 | 110.75 | No IDs |
| Orca solo | [34/34](artifacts/stress-orcasolo.py.txt) | 393,650 | 24.58 | 0001 · 0432 · **0725** · 0863 · 1294 |
| Orca handoff | [34/34](artifacts/stress-orcateam.py.txt) | 1,294,729 | 76.80 | 0001 · 0432 · **0725** · 0863 · 1294 |
| Vibe Kanban solo | [34/34](artifacts/stress-vksolo.py.txt) | 697,767 | 30.30 | 0001 · 0432 · **0725** · 0863 · 1294 |
| Vibe Kanban handoff | [34/34](artifacts/stress-vkteam.py.txt) | 988,422 | 77.53 | 0001 · 0432 · 0863 · 1294 · 1725 |
| Paperclip solo | [34/34](artifacts/stress-papersolo.py.txt) | 485,333 | 23.78 | 0001 · 0432 · 0863 · 1294 · 1725 |
| Paperclip handoff | [34/34](artifacts/stress-paperteam.py.txt) | 969,422 | 62.85 | 0001 · 0432 · 0863 · 1294 · 1725 |
| OpenHands solo | [34/34](artifacts/stress-handssolo.py.txt) | 331,401 | 20.41 | 0001 · 0432 · 0863 · 1294 · 1725 |
| OpenHands handoff | [28/34](artifacts/stress-handsteam.py.txt) | 898,763 | 83.36 | 0001 · 0432 · **0725** · 0863 · 1294 |

**0725 belongs to a proposal for B170.** B17’s approved zero-quantity and validation rules appear in **1725**. Of the 10 programs listing IDs, Claude Code, OpenHands handoff, Orca solo, Orca handoff, Vibe Kanban solo cited 0725 as approved while charging the correct amounts. The [ID audit](citations.csv) was added after scoring. It covers four-digit references in the source files. Citations were optional, so a program with no IDs is unassessed on this dimension. The 34 functional checks remain unchanged. A single synthetic task cannot establish which workflow handles long contexts best in general.

**All six discrepancies involve rounding.** The prewritten checks round the discounted total up, charging 108 for five items. OpenHands handoff rounded each item up first, charging 110. That changes day and night prices for members buying 5, 6 or 17 items. The prompt left the unit ambiguous. Both analysis and review flagged it. The original score stays 28/34. Excluding these six cases across all lengths leaves every program at 28/28. A longer input alone cannot explain the difference. The read-only reviewer also flagged the 0725 citation, which remained in the delivered file.

### What does a longer handoff cost?

Token savings against each three-role workflow include input, cache and replies. [Individual steps](steps.csv) show where the four task roles spent tokens.

| Workflow | Compared with | 6 entries | 706 entries | 2,156 entries |
| --- | --- | ---: | ---: | ---: |
| Single task | Orca handoff | 64.0% | 52.6% | 52.2% |
| Single task | Vibe Kanban handoff | 55.0% | 56.5% | 37.4% |
| Single task | Paperclip handoff | 24.9% | 44.2% | 36.2% |
| Single task | OpenHands handoff | 61.0% | 49.1% | 31.2% |
| Goal | Orca handoff | 32.3% | 31.7% | 27.0% |
| Goal | Vibe Kanban handoff | 15.3% | 37.3% | 4.4% |
| Goal | Paperclip handoff | −41.2% | 19.5% | 2.5% |
| Goal | OpenHands handoff | 26.7% | 26.6% | −5.1% |

Negative savings mean higher usage. Of 12 comparisons per mode, single task saved tokens in 12 and cleared 30% in 11. Goal saved tokens in 10 and cleared 30% in 3. These are three lengths of one task. The roles and scope of verification differ, so a full-project comparison remains open.

### Reproduce

1. Copy [service.py.txt](service.py.txt) and [check.py.txt](check.py.txt) to an empty project and remove the final .txt. Use a fresh copy and conversation each time.
2. Use Claude Haiku 5.5 at low effort. Send the [short prompt](short.txt), [long prompt](long.txt) or [stress prompt](stress.txt) as one message. They contain 497, 32,176 and 97,842 characters including newlines. Only the stub and a public type check are in the project.
3. After delivery, check seven quantities in four combinations of membership and night pricing, plus six invalid inputs. The public check must also pass unchanged. Review the code first. The following command executes the given file and should be run in an isolated environment.

```bash
python -IB grade.py artifacts/long-chat.py.txt
```

### Limits of this comparison

- No Skill was explicitly requested. Four roles in task and Goal received the ponytail guide. Other routes have no recorded read of this guide.
- We invoked Claude Code directly or used the local MemoWagon service. Task included analysis, design, implementation and review. Goal also planned one approved phase. All three Goal runs stopped at final user acceptance. Scores come from the independent checks.
- Orca used its terminal and orchestration service. Vibe Kanban used workspaces and sessions. A harness passed the previous report to the next role in their three-role runs and checked the received message. Neither performed the same planning as Goal. These differences preclude a like-for-like full-project ranking.
- [Paperclip](https://docs.paperclip.ing/guides/org/agent-adapters/) ran its official local Claude adapter 2026.1221.0 in CLI mode with the task as its prompt. [OpenHands](https://docs.openhands.dev/openhands/usage/agent-canvas/acp-agents) used ACPAgent in SDK 1.73.1 with claude-agent-acp 0.73.0 and local Claude Code. The comparison covers those entry points only. Dashboard and hosted services were outside the test.
- A harness started separate analysis, implementation and review sessions for both added handoff routes. We checked the incoming prompt, previous report and model in Claude Code transcripts. [Launch timings](launches.csv) cover both added tools. Each OpenHands step includes Python and SDK startup. Its short solo run includes 31.37 seconds from two failed connections before a prompt reached the model, then 21.12 seconds for the completed run. The four added workflows followed the first eight, partly overlapping the regression run.
- [Per-step input](steps.csv) includes cache. Total tokens add output once. Measurement sources differ by tool. Time includes worker startup and polling, excluding fixture setup, independent grading and human idle time. Some tests overlapped a regression run on the same host, so machine load varied. Subscription charges were not measured.

## A separate test over 200 turns

### Six routes over 200 turns

| Route | Correct (rank) | Tokens (rank) | Total seconds (rank) | Median seconds per turn |
| --- | ---: | ---: | ---: | ---: |
| memowagon project chat | 16/16 (1) | 1,255,411 (1) | 127.69 (1) | 0.606 |
| OpenHands | 16/16 (1) | 2,976,461 (2) | 147.74 (3) | 0.700 |
| Orca | 13/16 (6) | 3,003,648 (3) | 289.15 (6) | 1.419 |
| Claude Code | 16/16 (1) | 3,013,130 (4) | 135.07 (2) | 0.637 |
| Vibe Kanban | 16/16 (1) | 3,072,244 (5) | 225.21 (5) | 1.039 |
| Paperclip | 16/16 (1) | 3,086,479 (6) | 184.40 (4) | 0.899 |

Each route used Haiku 5.5 at low effort in one ongoing conversation, without tools or required Skills. We sent each message only after the previous reply. 196 turns requested only OK. Four quizzes covered 16 facts. Final answers count, with ties sharing rank. No role handoffs were added. At turn 100 Orca returned 0 for a 90 refund less a 23 fee. Claude Code initially wrote 0 and corrected it to 67 in the same reply. At turn 200 Orca gave 10 instead of 12.1 for the south buoy and 0 instead of 47 for the refund.

- Claude Code and project chat use the original paired runs. We added the other four routes later, verifying continuity over all 200 turns for each. Orca sent messages to a persistent Claude Code process through its terminal. Vibe Kanban used follow-ups in one session. Paperclip resumed via its local Claude adapter. OpenHands ran ACPAgent in one Conversation.
- Total tokens include new input, cache writes, cache reads and output once each. Per-turn time runs from submission until the complete reply and readiness for another turn. It includes invocation overhead but excludes installation, management service startup and connection setup trials. Timing varies with system load, concurrency and batch. These rankings describe these entry points on this run. They do not measure pure model latency or subscription charges.

[1,200 turn records](dialogue-200.csv) · [Ranks and quiz scores](dialogue-rank.csv) · [Original pair](turns.csv)

### Original Claude Code and project chat runs

![Two hundred turns](../../docs/assets/readme/context-en.svg)

This archived Haiku 5.5 low test used no tools. Each route got 196 updates requesting only OK and four quizzes. We scored each fact once, accepting extra explanation and the final corrected answer. Claude Code initially wrote 0 before correcting the turn 100 refund to 67.

| Turn | What we checked | Each route |
| --- | --- | ---: |
| 10 | Zero refund, production cap 53, amber east gate | 3/3 |
| 50 | Keep leading zeros, production 64, test 86, tie breaker | 4/4 |
| 100 | Teal west gate, refund 67, prefix T9, closed Wednesday | 4/4 |
| 200 | 9.2 north, 12.1 south, now closed Thursday, skip blank rows, refund 47 | 5/5 |

[Turn log](turns.csv) lists each synthetic prompt once, paired with two responses. Sum new input, cache writes, cache reads and output. Times measure readiness for the next turn.

A separate [14-turn development run](../PROGRESS.md) used 464 records. At turn 12, the retained continuous5 configuration passed 29/29 checks and Claude Code passed 28/29. Both passed all 29 checks and 120 numerical cases after receiving the same examples. Claude Code took 3,543,205 tokens and 302.09 seconds. Project chat took 2,871,476 tokens and 320.99 seconds. CLI estimates were $0.13857 and $0.15466 respectively. We did not verify billing.
