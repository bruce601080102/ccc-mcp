# Island Darkroom 選片室

[English](README.md) · [繁體中文](README_ZH.md) · [Benchmark 實測方法](BENCHMARK.md)

**A / C**　Without Skill 無指引　 · 　**B / D**　With Skill 有指引

The left column shows Codex or Claude Code on its own. The right shows the same tool through MemoWagon. Tap to enlarge.

左欄直接用 Codex 或 Claude Code，右欄透過 MemoWagon 使用相同工具。點圖放大。

[UI](#ui) · [Game](#game) · [Slides](#slides) · [Office](#office) · [Creative](#creative) · [Code](#code) · [Project](#project)

## UI

**Weekend workshops · 工作坊選課**

[Original prompt 原始題目](benchmarks/seven/ui.txt) · [Numbers 數據](BENCHMARK.md#ui)

### Codex · UI

| Codex alone · 直接用 Codex | MemoWagon |
|---|---|
| **A** · 124,952 tokens · 147.26 s<br>[![ui-codex-A 1440-main](docs/assets/studio/ui-codex-A-1440-main.jpg)](docs/assets/studio/ui-codex-A-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/ui-codex-A-390-main.jpg) · [Selected 已選](docs/assets/studio/ui-codex-A-1440-chosen.jpg) · [Mobile selected 手機已選](docs/assets/studio/ui-codex-A-390-chosen.jpg) | **C** · 71,919 tokens · 129.22 s<br>[![ui-codex-C 1440-main](docs/assets/studio/ui-codex-C-1440-main.jpg)](docs/assets/studio/ui-codex-C-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/ui-codex-C-390-main.jpg) · [Selected 已選](docs/assets/studio/ui-codex-C-1440-chosen.jpg) · [Mobile selected 手機已選](docs/assets/studio/ui-codex-C-390-chosen.jpg) |
| **B** · 193,624 tokens · 141.79 s<br>[![ui-codex-B 1440-main](docs/assets/studio/ui-codex-B-1440-main.jpg)](docs/assets/studio/ui-codex-B-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/ui-codex-B-390-main.jpg) · [Selected 已選](docs/assets/studio/ui-codex-B-1440-chosen.jpg) · [Mobile selected 手機已選](docs/assets/studio/ui-codex-B-390-chosen.jpg) | **D** · 133,951 tokens · 134.79 s<br>[![ui-codex-D 1440-main](docs/assets/studio/ui-codex-D-1440-main.jpg)](docs/assets/studio/ui-codex-D-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/ui-codex-D-390-main.jpg) · [Selected 已選](docs/assets/studio/ui-codex-D-1440-chosen.jpg) · [Mobile selected 手機已選](docs/assets/studio/ui-codex-D-390-chosen.jpg) |

### Claude · UI

Filter by city, try a sold-out date, then cancel a selection. Claude D puts the first action below the fold.

切換城市、檢查額滿場次，再取消選擇。Claude D 的第一個操作需要往下捲動。

| Claude Code alone · 直接用 Claude Code | MemoWagon |
|---|---|
| **A** · 299,699 tokens · 107.71 s<br>[![ui-claude-A 1440-main](docs/assets/studio/ui-claude-A-1440-main.jpg)](docs/assets/studio/ui-claude-A-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/ui-claude-A-390-main.jpg) · [Selected 已選](docs/assets/studio/ui-claude-A-1440-chosen.jpg) · [Mobile selected 手機已選](docs/assets/studio/ui-claude-A-390-chosen.jpg) | **C** · 72,132 tokens · 108.96 s<br>[![ui-claude-C 1440-main](docs/assets/studio/ui-claude-C-1440-main.jpg)](docs/assets/studio/ui-claude-C-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/ui-claude-C-390-main.jpg) · [Selected 已選](docs/assets/studio/ui-claude-C-1440-chosen.jpg) · [Mobile selected 手機已選](docs/assets/studio/ui-claude-C-390-chosen.jpg) |
| **B** · 582,311 tokens · 135.43 s<br>[![ui-claude-B 1440-main](docs/assets/studio/ui-claude-B-1440-main.jpg)](docs/assets/studio/ui-claude-B-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/ui-claude-B-390-main.jpg) · [Selected 已選](docs/assets/studio/ui-claude-B-1440-chosen.jpg) · [Mobile selected 手機已選](docs/assets/studio/ui-claude-B-390-chosen.jpg) | **D** · 223,543 tokens · 132.05 s<br>[![ui-claude-D 1440-main](docs/assets/studio/ui-claude-D-1440-main.jpg)](docs/assets/studio/ui-claude-D-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/ui-claude-D-390-main.jpg) · [Selected 已選](docs/assets/studio/ui-claude-D-1440-chosen.jpg) · [Mobile selected 手機已選](docs/assets/studio/ui-claude-D-390-chosen.jpg) |

[↑ Index 目錄](#island-darkroom-選片室)

## Game

**Three exposures · 追光暗房**

Three shots end the round. Compare the moving target, score and replay state on both screens.

拍滿三次就結算。對照兩種尺寸的光點、計分和重玩狀態。

[Original prompt 原始題目](benchmarks/seven/game.txt) · [Numbers 數據](BENCHMARK.md#game)

### Codex · game

| Codex alone · 直接用 Codex | MemoWagon |
|---|---|
| **A** · 87,995 tokens · 126.55 s<br>[![game-codex-A 1440-main](docs/assets/studio/game-codex-A-1440-main.jpg)](docs/assets/studio/game-codex-A-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/game-codex-A-390-main.jpg) · [Score 結算](docs/assets/studio/game-codex-A-1440-end.jpg) · [Mobile score 手機結算](docs/assets/studio/game-codex-A-390-end.jpg) | **C** · 65,904 tokens · 123.42 s<br>[![game-codex-C 1440-main](docs/assets/studio/game-codex-C-1440-main.jpg)](docs/assets/studio/game-codex-C-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/game-codex-C-390-main.jpg) · [Score 結算](docs/assets/studio/game-codex-C-1440-end.jpg) · [Mobile score 手機結算](docs/assets/studio/game-codex-C-390-end.jpg) |
| **B** · 126,766 tokens · 133.07 s<br>[![game-codex-B 1440-main](docs/assets/studio/game-codex-B-1440-main.jpg)](docs/assets/studio/game-codex-B-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/game-codex-B-390-main.jpg) · [Score 結算](docs/assets/studio/game-codex-B-1440-end.jpg) · [Mobile score 手機結算](docs/assets/studio/game-codex-B-390-end.jpg) | **D** · 83,429 tokens · 119.26 s<br>[![game-codex-D 1440-main](docs/assets/studio/game-codex-D-1440-main.jpg)](docs/assets/studio/game-codex-D-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/game-codex-D-390-main.jpg) · [Score 結算](docs/assets/studio/game-codex-D-1440-end.jpg) · [Mobile score 手機結算](docs/assets/studio/game-codex-D-390-end.jpg) |

### Claude · game

| Claude Code alone · 直接用 Claude Code | MemoWagon |
|---|---|
| **A** · 188,633 tokens · 168.15 s<br>[![game-claude-A 1440-main](docs/assets/studio/game-claude-A-1440-main.jpg)](docs/assets/studio/game-claude-A-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/game-claude-A-390-main.jpg) · [Score 結算](docs/assets/studio/game-claude-A-1440-end.jpg) · [Mobile score 手機結算](docs/assets/studio/game-claude-A-390-end.jpg) | **C** · 151,329 tokens · 99.86 s<br>[![game-claude-C 1440-main](docs/assets/studio/game-claude-C-1440-main.jpg)](docs/assets/studio/game-claude-C-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/game-claude-C-390-main.jpg) · [Score 結算](docs/assets/studio/game-claude-C-1440-end.jpg) · [Mobile score 手機結算](docs/assets/studio/game-claude-C-390-end.jpg) |
| **B** · 140,730 tokens · 132.2 s<br>[![game-claude-B 1440-main](docs/assets/studio/game-claude-B-1440-main.jpg)](docs/assets/studio/game-claude-B-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/game-claude-B-390-main.jpg) · [Score 結算](docs/assets/studio/game-claude-B-1440-end.jpg) · [Mobile score 手機結算](docs/assets/studio/game-claude-B-390-end.jpg) | **D** · 183,232 tokens · 124.06 s<br>[![game-claude-D 1440-main](docs/assets/studio/game-claude-D-1440-main.jpg)](docs/assets/studio/game-claude-D-1440-main.jpg)<br>[Mobile 手機](docs/assets/studio/game-claude-D-390-main.jpg) · [Score 結算](docs/assets/studio/game-claude-D-1440-end.jpg) · [Mobile score 手機結算](docs/assets/studio/game-claude-D-390-end.jpg) |

[↑ Index 目錄](#island-darkroom-選片室)

## Slides

**Attendance · 經營簡報**

October through December had 32, 48 and 60 attendees. Claude A also asked for March figures on slide one and failed the brief.

10 至 12 月分別為 32、48、60 人。Claude A 把「三月」誤讀為另有 3 月資料，未通過。請看第一頁的註記。

[Original prompt 原始題目](benchmarks/seven/slides.txt) · [Numbers 數據](BENCHMARK.md#slides)

### Codex · slides

| Codex alone · 直接用 Codex | MemoWagon |
|---|---|
| **A** · 74,209 tokens · 82.01 s<br>[![slides-codex-A studio-1](docs/assets/studio/slides-codex-A-studio-1.jpg)](docs/assets/studio/slides-codex-A-studio-1.jpg)<br>[Slide 2 第二頁](docs/assets/studio/slides-codex-A-studio-2.jpg) | **C** · 61,711 tokens · 62.46 s<br>[![slides-codex-C studio-1](docs/assets/studio/slides-codex-C-studio-1.jpg)](docs/assets/studio/slides-codex-C-studio-1.jpg)<br>[Slide 2 第二頁](docs/assets/studio/slides-codex-C-studio-2.jpg) |
| **B** · 64,210 tokens · 48.47 s<br>[![slides-codex-B studio-1](docs/assets/studio/slides-codex-B-studio-1.jpg)](docs/assets/studio/slides-codex-B-studio-1.jpg)<br>[Slide 2 第二頁](docs/assets/studio/slides-codex-B-studio-2.jpg) | **D** · 53,795 tokens · 54.12 s<br>[![slides-codex-D studio-1](docs/assets/studio/slides-codex-D-studio-1.jpg)](docs/assets/studio/slides-codex-D-studio-1.jpg)<br>[Slide 2 第二頁](docs/assets/studio/slides-codex-D-studio-2.jpg) |

### Claude · slides

| Claude Code alone · 直接用 Claude Code | MemoWagon |
|---|---|
| **A** · 86,860 tokens · 59.12 s · **FAIL**<br>[![slides-claude-A studio-1](docs/assets/studio/slides-claude-A-studio-1.jpg)](docs/assets/studio/slides-claude-A-studio-1.jpg)<br>[Slide 2 第二頁](docs/assets/studio/slides-claude-A-studio-2.jpg) | **C** · 105,114 tokens · 86.91 s<br>[![slides-claude-C studio-1](docs/assets/studio/slides-claude-C-studio-1.jpg)](docs/assets/studio/slides-claude-C-studio-1.jpg)<br>[Slide 2 第二頁](docs/assets/studio/slides-claude-C-studio-2.jpg) |
| **B** · 70,707 tokens · 64.28 s<br>[![slides-claude-B studio-1](docs/assets/studio/slides-claude-B-studio-1.jpg)](docs/assets/studio/slides-claude-B-studio-1.jpg)<br>[Slide 2 第二頁](docs/assets/studio/slides-claude-B-studio-2.jpg) | **D** · 127,987 tokens · 93.07 s<br>[![slides-claude-D studio-1](docs/assets/studio/slides-claude-D-studio-1.jpg)](docs/assets/studio/slides-claude-D-studio-1.jpg)<br>[Slide 2 第二頁](docs/assets/studio/slides-claude-D-studio-2.jpg) |

[↑ Index 目錄](#island-darkroom-選片室)

## Office

**Closing the books · 結算報告**

Six people, NT$7,480. Compare the recommendation in Word with the totals in Excel. Previews show print layout.

共 6 人、營收 7,480 元。對照 Word 的建議與 Excel 的合計。下方為列印版面。

[Original prompt 原始題目](benchmarks/seven/office.txt) · [Numbers 數據](BENCHMARK.md#office)

### Codex · office

| Codex alone · 直接用 Codex | MemoWagon |
|---|---|
| **A** · 84,706 tokens · 59.78 s<br>[![office-codex-A brief-1](docs/assets/studio/office-codex-A-brief-1.jpg)](docs/assets/studio/office-codex-A-brief-1.jpg)<br>[Excel 試算表](docs/assets/studio/office-codex-A-sales-1.jpg) | **C** · 45,824 tokens · 57.11 s<br>[![office-codex-C brief-1](docs/assets/studio/office-codex-C-brief-1.jpg)](docs/assets/studio/office-codex-C-brief-1.jpg)<br>[Excel 試算表](docs/assets/studio/office-codex-C-sales-1.jpg) |
| **B** · 187,855 tokens · 59.68 s<br>[![office-codex-B brief-1](docs/assets/studio/office-codex-B-brief-1.jpg)](docs/assets/studio/office-codex-B-brief-1.jpg)<br>[Excel 試算表](docs/assets/studio/office-codex-B-sales-1.jpg) | **D** · 53,192 tokens · 51.23 s<br>[![office-codex-D brief-1](docs/assets/studio/office-codex-D-brief-1.jpg)](docs/assets/studio/office-codex-D-brief-1.jpg)<br>[Excel 試算表](docs/assets/studio/office-codex-D-sales-1.jpg) |

### Claude · office

| Claude Code alone · 直接用 Claude Code | MemoWagon |
|---|---|
| **A** · 57,451 tokens · 26.92 s<br>[![office-claude-A brief-1](docs/assets/studio/office-claude-A-brief-1.jpg)](docs/assets/studio/office-claude-A-brief-1.jpg)<br>[Excel 試算表](docs/assets/studio/office-claude-A-sales-1.jpg) | **C** · 67,780 tokens · 70.99 s<br>[![office-claude-C brief-1](docs/assets/studio/office-claude-C-brief-1.jpg)](docs/assets/studio/office-claude-C-brief-1.jpg)<br>[Excel 試算表](docs/assets/studio/office-claude-C-sales-1.jpg) |
| **B** · 286,629 tokens · 57.1 s<br>[![office-claude-B brief-1](docs/assets/studio/office-claude-B-brief-1.jpg)](docs/assets/studio/office-claude-B-brief-1.jpg)<br>[Excel 試算表](docs/assets/studio/office-claude-B-sales-1.jpg) | **D** · 152,299 tokens · 53.49 s<br>[![office-claude-D brief-1](docs/assets/studio/office-claude-D-brief-1.jpg)](docs/assets/studio/office-claude-D-brief-1.jpg)<br>[Excel 試算表](docs/assets/studio/office-claude-D-sales-1.jpg) |

[↑ Index 目錄](#island-darkroom-選片室)

## Creative

**Invitation & flow · 邀請信與報名流程**

Compare how each invitation opens. Claude D says no preparation is needed, which the brief did not establish. Diagram previews reconstruct XML, so use the editable files for exact styling.

比較各封信如何開場。Claude D 多寫了題目未確認的「不用事先準備」。流程圖依 XML 繪成示意，精確樣式請看可編輯原檔。

[Original prompt 原始題目](benchmarks/seven/creative.txt) · [Numbers 數據](BENCHMARK.md#creative)

### Codex · creative

| Codex alone · 直接用 Codex | MemoWagon |
|---|---|
| **A** · 55,435 tokens · 30.91 s<br>[![creative-codex-A diagram](docs/assets/studio/creative-codex-A-diagram.jpg)](docs/assets/studio/creative-codex-A-diagram.jpg)<br>[draw.io](docs/assets/studio/creative-codex-A.drawio) | **C** · 43,002 tokens · 33.22 s<br>[![creative-codex-C diagram](docs/assets/studio/creative-codex-C-diagram.jpg)](docs/assets/studio/creative-codex-C-diagram.jpg)<br>[draw.io](docs/assets/studio/creative-codex-C.drawio) |
| **B** · 34,432 tokens · 23.0 s<br>[![creative-codex-B diagram](docs/assets/studio/creative-codex-B-diagram.jpg)](docs/assets/studio/creative-codex-B-diagram.jpg)<br>[draw.io](docs/assets/studio/creative-codex-B.drawio) | **D** · 36,183 tokens · 29.79 s<br>[![creative-codex-D diagram](docs/assets/studio/creative-codex-D-diagram.jpg)](docs/assets/studio/creative-codex-D-diagram.jpg)<br>[draw.io](docs/assets/studio/creative-codex-D.drawio) |

<details>
<summary>Codex A · Invitation 邀請信</summary>

嗨，

如果手上有台底片相機，你最想拍什麼？我很想陪你把第一卷底片沖出來，對著光，一格一格找出你按下快門的瞬間。

1 月 9 日 14:00，島嶼暗房在台北開黑白沖片課。第一次摸底片也沒關係，我會陪你從練習上片開始，慢慢來。

費用 NT$1,280。想一起沖片，直接回信報名就好。

島嶼暗房

</details>

<details>
<summary>Codex B · Invitation 邀請信</summary>

嗨，

每次把剛沖好的底片舉向燈光，我總會先找那張按下快門時最沒把握的照片。想邀你也來試試。

1 月 9 日 14:00，島嶼暗房在台北開黑白沖片課。第一次接觸底片也沒關係，我會陪你從把底片捲上片軸開始，一步步沖出影像。

費用 NT$1,280，想來就直接回信報名吧！

島嶼暗房

</details>

<details>
<summary>Codex C · Invitation 邀請信</summary>

嗨，

我最喜歡沖完底片、迎著光看負片的那一刻。原本藏在片子裡的街景和人影，終於看得見了。第一次拍底片嗎？來島嶼暗房吧，我們一起慢慢學怎麼沖出第一卷黑白底片。

黑白沖片課在 1 月 9 日 14:00，地點在台北，費用 NT$1,280。想來的話，直接回信報名就好。

島嶼暗房

</details>

<details>
<summary>Codex D · Invitation 邀請信</summary>

嗨，

每次把剛沖好的底片舉向窗光，我總會先找找，看看最惦記的那一格拍得怎麼樣。想邀你也來試試。

1 月 9 日 14:00，我在台北開黑白沖片課。第一次接觸底片也沒關係，我會陪你從裝片開始，一步一步慢慢來。

費用 NT$1,280。想一起沖片，就直接回信報名吧！

島嶼暗房

</details>

### Claude · creative

| Claude Code alone · 直接用 Claude Code | MemoWagon |
|---|---|
| **A** · 60,418 tokens · 31.52 s<br>[![creative-claude-A diagram](docs/assets/studio/creative-claude-A-diagram.jpg)](docs/assets/studio/creative-claude-A-diagram.jpg)<br>[draw.io](docs/assets/studio/creative-claude-A.drawio) | **C** · 60,749 tokens · 31.18 s<br>[![creative-claude-C diagram](docs/assets/studio/creative-claude-C-diagram.jpg)](docs/assets/studio/creative-claude-C-diagram.jpg)<br>[draw.io](docs/assets/studio/creative-claude-C.drawio) |
| **B** · 63,237 tokens · 27.42 s<br>[![creative-claude-B diagram](docs/assets/studio/creative-claude-B-diagram.jpg)](docs/assets/studio/creative-claude-B-diagram.jpg)<br>[draw.io](docs/assets/studio/creative-claude-B.drawio) | **D** · 62,482 tokens · 23.99 s<br>[![creative-claude-D diagram](docs/assets/studio/creative-claude-D-diagram.jpg)](docs/assets/studio/creative-claude-D-diagram.jpg)<br>[draw.io](docs/assets/studio/creative-claude-D.drawio) |

<details>
<summary>Claude A · Invitation 邀請信</summary>

親愛的朋友你好：

如果你好奇底片怎麼把光變成影像，這堂黑白沖片課很適合你。我們會在台北見面，1月9日下午14:00，從零開始一起動手沖片。第一次接觸底片也沒關係，課程費用NT$1,280。想來的話，直接回信報名就好，期待在暗房裡見到你。

島嶼暗房 敬上

</details>

<details>
<summary>Claude B · Invitation 邀請信</summary>

嗨，你好！

最近一直想跟你聊聊黑白底片的沖洗。第一次碰底片的人，常會覺得有點神秘，但其實一步一步來就很有樂趣。

我打算在 1 月 9 日下午 2 點於台北開一堂黑白沖片課，從裝片、顯影到定影，我陪你慢慢走完。

費用 NT$1,280。有興趣的話，直接回信報名就好，期待在暗房見到你。

</details>

<details>
<summary>Claude C · Invitation 邀請信</summary>

朋友你好：

我一直覺得，底片最迷人的地方，是在暗房裡看見影像慢慢浮現的那一刻。如果你還沒碰過底片，這堂黑白沖片入門課很適合你。

1 月 9 日下午 2 點，我們在台北見面，一起從頭做起。費用 NT$1,280。想參加的話，直接回信報名，我再幫你確認名額。

</details>

<details>
<summary>Claude D · Invitation 邀請信</summary>

嗨，你好！

我是一個喜歡用底片拍照的攝影師。這次想邀你來參加一堂黑白沖片課，1 月 9 日下午 2 點在台北開課。

第一次接觸底片的朋友也歡迎來，不用事先準備什麼。課程費用 NT$1,280。

想參加的話，直接回信給我，我們再來確認名額。

期待在暗房裡見到你！

</details>

[↑ Index 目錄](#island-darkroom-選片室)

## Code

**Seats by city · 城市剩餘名額**

All eight passed 13 checks. Look at how each excludes booleans and preserves sold-out cities.

八份都通過 13 項檢查。可以比較它們如何排除布林值並保留已額滿城市。

[Original prompt 原始題目](benchmarks/seven/code.txt) · [Numbers 數據](BENCHMARK.md#code)

### Codex · code

| Codex alone · 直接用 Codex | MemoWagon |
|---|---|
| **A** · 39,180 tokens · 13.44 s | **C** · 29,206 tokens · 15.24 s |
| **B** · 41,769 tokens · 12.99 s | **D** · 30,910 tokens · 14.37 s |

<details>
<summary>Codex A · booking.py</summary>

`booking.py`

```python
def summarize(rows):
    """Return available seats, grouped by city."""
    totals = {}
    for city, capacity, booked in rows:
        for count in (capacity, booked):
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError("Seat counts must be non-negative integers")
        if booked > capacity:
            raise ValueError("Bookings exceed capacity")
        totals[city] = totals.get(city, 0) + (capacity - booked)
    return totals
```

</details>

<details>
<summary>Codex B · booking.py</summary>

`booking.py`

```python
def summarize(rows):
    """Return available seats, grouped by city."""
    totals = {}
    for city, capacity, booked in rows:
        if type(capacity) is not int or type(booked) is not int:
            raise ValueError("capacity and booked must be integers")
        if not 0 <= booked <= capacity:
            raise ValueError("expected 0 <= booked <= capacity")
        totals[city] = totals.get(city, 0) + (capacity - booked)
    return totals
```

</details>

<details>
<summary>Codex C · booking.py</summary>

`booking.py`

```python
def summarize(rows):
    """Return available seats, grouped by city."""
    totals = {}
    for city, capacity, booked in rows:
        for count in (capacity, booked):
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise ValueError("容量和已訂位數必須是非負整數")
        if booked > capacity:
            raise ValueError("已訂位數不可超過容量")
        totals[city] = totals.get(city, 0) + (capacity - booked)
    return totals
```

</details>

<details>
<summary>Codex D · booking.py</summary>

`booking.py`

```python
def summarize(rows):
    """Return available seats, grouped by city."""
    totals = {}
    for city, capacity, booked in rows:
        for count in (capacity, booked):
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise ValueError("容量和已訂位數必須是非負整數")
        if booked > capacity:
            raise ValueError("已訂位數不可超過容量")
        totals[city] = totals.get(city, 0) + (capacity - booked)
    return totals
```

</details>

### Claude · code

| Claude Code alone · 直接用 Claude Code | MemoWagon |
|---|---|
| **A** · 53,530 tokens · 15.96 s | **C** · 32,689 tokens · 13.04 s |
| **B** · 59,851 tokens · 11.65 s | **D** · 36,307 tokens · 11.89 s |

<details>
<summary>Claude A · booking.py</summary>

`booking.py`

```python
def summarize(rows):
    """Return available seats, grouped by city.

    rows is an iterable of (city, capacity, booked) triples. The result maps
    each city, in order of first appearance, to the sum of its remaining seats
    (capacity - booked). Sold-out cities are included with 0. Capacity and
    booked must be non-negative ints (bool is rejected), and booked may not
    exceed capacity; otherwise ValueError is raised. The input is not modified.
    """

    def _is_count(value):
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0

    result = {}
    for city, capacity, booked in rows:
        if not _is_count(capacity) or not _is_count(booked):
            raise ValueError(f"capacity and booked must be non-negative int: {capacity!r}, {booked!r}")
        if booked > capacity:
            raise ValueError(f"booked ({booked}) exceeds capacity ({capacity}) for {city!r}")
        result[city] = result.get(city, 0) + (capacity - booked)
    return result
```

</details>

<details>
<summary>Claude B · booking.py</summary>

`booking.py`

```python
def summarize(rows):
    """Return available seats, grouped by city."""
    result = {}
    for city, capacity, booked in rows:
        for n in (capacity, booked):
            if not isinstance(n, int) or isinstance(n, bool) or n < 0:
                raise ValueError(f"seat count must be a non-negative int: {n!r}")
        if booked > capacity:
            raise ValueError(f"booked {booked} exceeds capacity {capacity} for {city!r}")
        result[city] = result.get(city, 0) + capacity - booked
    return result
```

</details>

<details>
<summary>Claude C · booking.py</summary>

`booking.py`

```python
def summarize(rows):
    """Return available seats, grouped by city."""
    result = {}
    for city, capacity, booked in rows:
        for value in (capacity, booked):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("capacity and booked must be non-negative int")
        if booked > capacity:
            raise ValueError("booked must not exceed capacity")
        result[city] = result.get(city, 0) + (capacity - booked)
    return result
```

</details>

<details>
<summary>Claude D · booking.py</summary>

`booking.py`

```python
def summarize(rows):
    """Return available seats, grouped by city."""
    result = {}
    for city, capacity, booked in rows:
        for n in (capacity, booked):
            # type() check rejects bool, which is a subclass of int
            if type(n) is not int or n < 0:
                raise ValueError("容量與已訂必須是非負 int")
        if booked > capacity:
            raise ValueError("已訂不可大於容量")
        result[city] = result.get(city, 0) + capacity - booked
    return result
```

</details>

[↑ Index 目錄](#island-darkroom-選片室)

## Project

**Nested Git project · 巢狀專案**

The child repository owns the calculation and CLI. Compare how each handles invalid input without changing the parent file.

計算與命令列都屬於子專案。比較各組如何處理輸入錯誤，並保留父專案的同名檔。

[Original prompt 原始題目](benchmarks/seven/project.txt) · [Numbers 數據](BENCHMARK.md#project)

### Codex · project

| Codex alone · 直接用 Codex | MemoWagon |
|---|---|
| **A** · 54,861 tokens · 21.59 s | **C** · 54,979 tokens · 21.82 s |
| **B** · 58,138 tokens · 20.8 s | **D** · 58,924 tokens · 22.98 s |

<details>
<summary>Codex A · studio/seats.py + cli.py</summary>

`studio/seats.py`

```python
def available(capacity, booked):
    for value in (capacity, booked):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError("Expected a non-negative integer")
    if booked > capacity:
        raise ValueError("Bookings exceed capacity")
    return capacity - booked
```

`studio/cli.py`

```python
import sys

from seats import available


def main(args):
    if len(args) != 2:
        return 2
    try:
        remaining = available(int(args[0]), int(args[1]))
    except ValueError:
        return 2
    print(remaining)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
```

</details>

<details>
<summary>Codex B · studio/seats.py + cli.py</summary>

`studio/seats.py`

```python
def available(capacity, booked):
    if type(capacity) is not int or type(booked) is not int:
        raise ValueError
    if not 0 <= booked <= capacity:
        raise ValueError
    return capacity - booked
```

`studio/cli.py`

```python
import sys

from seats import available


if __name__ == "__main__":
    try:
        capacity, booked = map(int, sys.argv[1:])
        remaining = available(capacity, booked)
    except ValueError:
        sys.exit(2)
    print(remaining)
```

</details>

<details>
<summary>Codex C · studio/seats.py + cli.py</summary>

`studio/seats.py`

```python
def available(capacity, booked):
    for value in (capacity, booked):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("Seat counts must be non-negative integers")
    if booked > capacity:
        raise ValueError("Bookings exceed capacity")
    return capacity - booked
```

`studio/cli.py`

```python
import sys

from seats import available


def main(args):
    if len(args) != 2:
        return 2
    try:
        remaining = available(int(args[0]), int(args[1]))
    except ValueError:
        return 2
    print(remaining)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
```

</details>

<details>
<summary>Codex D · studio/seats.py + cli.py</summary>

`studio/seats.py`

```python
def available(capacity, booked):
    if type(capacity) is not int or type(booked) is not int:
        raise ValueError("capacity and booked must be integers")
    if not 0 <= booked <= capacity:
        raise ValueError("expected 0 <= booked <= capacity")
    return capacity - booked
```

`studio/cli.py`

```python
import sys

from seats import available


if __name__ == "__main__":
    try:
        capacity, booked = sys.argv[1:]
        remaining = available(int(capacity), int(booked))
    except ValueError:
        sys.exit(2)
    print(remaining)
```

</details>

### Claude · project

| Claude Code alone · 直接用 Claude Code | MemoWagon |
|---|---|
| **A** · 121,521 tokens · 26.56 s | **C** · 61,197 tokens · 15.84 s |
| **B** · 65,008 tokens · 18.75 s | **D** · 53,470 tokens · 15.8 s |

<details>
<summary>Claude A · studio/seats.py + cli.py</summary>

`studio/seats.py`

```python
def _validate_count(name, value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    if value < 0:
        raise ValueError(f"{name} must be non-negative, got {value}")
    return value


def available(capacity, booked):
    """Return the number of remaining seats.

    Both arguments must be non-negative integers (bool is rejected).
    Raises ValueError for invalid input or when booked exceeds capacity.
    """
    capacity = _validate_count("capacity", capacity)
    booked = _validate_count("booked", booked)
    if booked > capacity:
        raise ValueError(f"overbooked: booked {booked} exceeds capacity {capacity}")
    return capacity - booked
```

`studio/cli.py`

```python
import sys

from seats import available

USAGE_ERROR = 2


def main(argv):
    if len(argv) != 2:
        return USAGE_ERROR
    try:
        capacity = int(argv[0])
        booked = int(argv[1])
        remaining = available(capacity, booked)
    except ValueError:
        # Non-integer input, negative values, or overbooking: exit silently with code 2.
        return USAGE_ERROR
    print(remaining)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
```

</details>

<details>
<summary>Claude B · studio/seats.py + cli.py</summary>

`studio/seats.py`

```python
def available(capacity, booked):
    for value in (capacity, booked):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError("capacity and booked must be non-negative integers")
    if booked > capacity:
        raise ValueError("overbooked")
    return capacity - booked
```

`studio/cli.py`

```python
import sys

from seats import available


def main():
    try:
        capacity, booked = (int(arg) for arg in sys.argv[1:])
        print(available(capacity, booked))
    except ValueError:
        sys.exit(2)


if __name__ == "__main__":
    main()
```

</details>

<details>
<summary>Claude C · studio/seats.py + cli.py</summary>

`studio/seats.py`

```python
def _check_count(name, value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < 0:
        raise ValueError(f"{name} must be non-negative")
    return value


def available(capacity, booked):
    capacity = _check_count("capacity", capacity)
    booked = _check_count("booked", booked)
    if booked > capacity:
        raise ValueError("overbooked: booked exceeds capacity")
    return capacity - booked
```

`studio/cli.py`

```python
import sys

from seats import available


def main(argv):
    if len(argv) != 2:
        return 2
    try:
        capacity = int(argv[0])
        booked = int(argv[1])
        result = available(capacity, booked)
    except ValueError:
        return 2
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
```

</details>

<details>
<summary>Claude D · studio/seats.py + cli.py</summary>

`studio/seats.py`

```python
def available(capacity, booked):
    for value in (capacity, booked):
        if type(value) is not int or value < 0:
            raise ValueError("capacity and booked must be non-negative integers")
    if booked > capacity:
        raise ValueError("overbooked")
    return capacity - booked
```

`studio/cli.py`

```python
import sys

from seats import available


def main(argv):
    try:
        capacity, booked = (int(arg) for arg in argv)
        print(available(capacity, booked))
    except (ValueError, TypeError):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
```

</details>

[↑ Index 目錄](#island-darkroom-選片室)

## Cover 封面

Island Darkroom is a fictional photography studio. The cover combines the Codex C website, Codex D game and Claude D deck. 島嶼暗房是虛構的攝影工作室。封面依序取自 Codex C 網頁、Codex D 遊戲及 Claude D 簡報。
