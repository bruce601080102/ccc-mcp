# Seven jobs for a photography studio

[Back to README](../../../README.md) · [繁體中文](RESULTS_ZH.md) · [Runs](metrics.csv) · [Checks](checks.csv) · [Skill hashes](skills.csv)

The briefs covered a booking site, a game, a slide deck, Word and Excel, an invitation and flowchart, a Python function and a nested Git project. All used the same Traditional Chinese briefs. [Original prompts](PROMPTS.md) · [Exact variants](prompts.zip)

## Four routes, 112 deliveries

| Route | Passed | Tokens¹ | Uncached² | Seconds |
|---|---:|---:|---:|---:|
| **MemoWagon** | 28/28 | 3,795,382 | 987,532 | 2,978.77 |
| Codex or<br>Claude Code<br>used directly | 27/28 | 4,221,772 | 856,911 | 2,809.78 |
| Orca | 27/28 | 7,077,992 | 1,099,045 | 3,280.21 |
| Vibe Kanban | 28/28 | 10,307,973 | 1,226,418 | 3,344.43 |

Across 28 deliveries per route, MemoWagon used 10.1% fewer total tokens than using Codex or Claude Code directly, 46.4% fewer than Orca and 63.2% fewer than Vibe Kanban. Excluding cache reads, MemoWagon used 15.2% more tokens than using Codex or Claude Code directly and took 6.0% longer overall.

The first row of each chart shows the lowest token count or the fastest run. Totals include failed runs.

## Defaults

Each tool could select available Skills automatically. On each model, MemoWagon recorded the lowest total token count and shortest cumulative runtime across seven briefs.

### Codex · gpt-6.3-astra · medium

![codex-default · Tokens and runtime](codex-default-en.png)

| Route | Passed | Tokens¹ | Uncached² | Seconds |
|---|---:|---:|---:|---:|
| **MemoWagon** | 7/7 | 488,351 | 71,013 | 506.69 |
| Codex alone | 7/7 | 506,139 | 68,310 | 574.69 |
| Orca | 7/7 | 845,544 | 70,690 | 552.03 |
| Vibe Kanban | 7/7 | 574,459 | 67,990 | 535.42 |

### Claude Code · claude-haiku-5-5 · high

![claude-default · Tokens and runtime](claude-default-en.png)

| Route | Passed | Tokens¹ | Uncached² | Seconds |
|---|---:|---:|---:|---:|
| **MemoWagon** | 7/7 | 1,107,424 | 357,660 | 823.39 |
| Claude Code alone | 7/7 | 1,302,837 | 322,398 | 926.67 |
| Orca | 6/7 | 2,500,448 | 408,595 | 1,226.54 |
| Vibe Kanban | 7/7 | 3,413,420 | 416,660 | 1,006.89 |

## Explicit Skills

The same instruction followed each brief. Codex used project guides in `.agents/skills` and Claude Code used `.claude/skills`. All 56 runs showed evidence of access. Reading a guide tells us little about how closely the model followed it.

### Codex · gpt-6.3-astra · medium

![codex-skill · Tokens and runtime](codex-skill-en.png)

| Route | Passed | Tokens¹ | Uncached² | Seconds |
|---|---:|---:|---:|---:|
| **MemoWagon** | 7/7 | 617,363 | 82,364 | 653.83 |
| Codex alone | 7/7 | 572,360 | 79,291 | 516.29 |
| Orca | 7/7 | 693,490 | 80,226 | 550.99 |
| Vibe Kanban | 7/7 | 652,369 | 87,517 | 613.98 |

### Claude Code · claude-haiku-5-5 · high

![claude-skill · Tokens and runtime](claude-skill-en.png)

| Route | Passed | Tokens¹ | Uncached² | Seconds |
|---|---:|---:|---:|---:|
| **MemoWagon** | 7/7 | 1,582,244 | 476,495 | 994.86 |
| Claude Code alone | 6/7 | 1,840,436 | 386,912 | 792.13 |
| Orca | 7/7 | 3,038,510 | 539,534 | 950.65 |
| Vibe Kanban | 7/7 | 5,667,725 | 654,251 | 1,188.14 |

## Examples

| Claude Code | Claude Code alone | MemoWagon |
|---|---:|---:|
| Deck with ppt-master | 167,470 tokens · 120.66 s | 252,454 tokens · 245.13 s |
| Python function, default | 43,518 tokens · 22.32 s | 30,503 tokens · 11.78 s |

Slide one called for October through December. Claude Code on its own added an empty March column. Slide two called for a weekend pilot and a metric to track. On the Python task, both implementations passed the same 13 checks.

| [Claude Code alone](direct.pptx) | [MemoWagon](ccc.pptx) |
|:---|:---|
| ![Claude Code alone, first slide](direct-1.png) | ![MemoWagon first slide](ccc-1.png) |
| ![Claude Code alone, second slide](direct-2.png) | ![MemoWagon second slide](ccc-2.png) |

### Darkroom game

All four runs used the [same brief](PROMPTS.md#game), read the specified `design` Skill and ran `claude-haiku-5-5` at `high` effort. Each game passed eight checks at 1440 × 900 and 390 × 844, including scoring, stopping after three shots and replay. These checks do not rate visual design.

**The MemoWagon version stands out most for its film development effect and interactive feedback.** A hit brings out the colors of the sunset. A miss leaves a faint lighthouse in the haze. The bamboo grove is still a negative, so you can see at a glance that you have one shot left.

| Route | Tokens | Seconds | Width (px) |
|---|---:|---:|---|
| Claude Code on its own | 189,841 | 162.39 | [1440](darkroom/direct-desktop.png) · [390](darkroom/direct-mobile.png) |
| MemoWagon | 306,680 | 285.54 | [1440](darkroom/ccc-desktop.png) · [390](darkroom/ccc-mobile.png) |
| Orca | 345,554 | 241.48 | [1440](darkroom/orca-desktop.png) · [390](darkroom/orca-mobile.png) |
| Vibe Kanban | 184,559 | 198.17 | [1440](darkroom/vk-desktop.png) · [390](darkroom/vk-mobile.png) |

[Download all four originals](darkroom.zip), unzip and open each folder’s `index.html`. Click 開始 (Start), then press Space or 曝光 (Expose) as the light crosses the target. After three shots, click 重玩 (Replay). In the MemoWagon version, focus moves to Replay on the results screen, so pressing Space again starts a new round.

### From the cover

| [Booking site](ui.png) | [Exposure game](game.png) |
|:---|:---|
| ![Workshops](ui.png) | ![Exposure game](game.png) |

![A weekend pilot and an occupancy measure](studio-2.png)

## Reading the numbers

- December 19, 2026, on the same Mac. Codex or Claude Code used directly, memowagon project Chat, Orca 1.4.314 Chat and Vibe Kanban 0.1.48 workspaces. We matched model, effort and brief. Each tool retained its own system instructions, permissions and automatic tools.
- One run per configuration, including failed outputs. ¹ Total includes cache reads once. ² Uncached counts new input including Claude cache writes, plus output. We used final cumulative Codex usage and deduplicated Claude responses by ID.
- Times sum individual runs through process return for Codex or Claude Code used directly or via MemoWagon, the final model event for Orca and workspace completion for Vibe Kanban. Setup and shared external checks were excluded. Concurrent runs, load and cache hits varied. A single deck took 628.81 seconds in Orca’s default Claude group.
- The main table uses the formal deliveries. Eleven MemoWagon development trials and four subsequent UI checks used an additional 3,090,386 total tokens and 2,115.80 seconds outside the table. These are observations from one sample per cell.
- 110 of 112 deliveries passed all fixed checks. Besides the extra month, an Orca invitation missed an exact phrase check despite equivalent wording. Two prices wrapped on a MemoWagon Claude page with an explicit Skill. A later retest exposed a sticky footer issue. The table keeps the original results. Flowcharts were checked as XML without editing them in draw.io.
