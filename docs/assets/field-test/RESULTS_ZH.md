# 一家暗房，七份委託

[返回首頁](../../../README_ZH.md) · [English](RESULTS.md) · [逐筆用量](metrics.csv) · [逐項檢查](checks.csv) · [Skill 雜湊](skills.csv)

我們請 AI 做選課網站、暗房遊戲、經營簡報、Word 和 Excel 結算、邀請信和流程圖、Python 函式，以及巢狀 Git 專案修復。每道題都保留同一份繁中原文。[七份原始 Prompt](PROMPTS.md) · [實際送出的各版本](prompts.zip)

## 四種方式，112 份交付

| 方式 | 通過 | 總 Token | 扣快取後 | 累計秒數 |
|---|---:|---:|---:|---:|
| **MemoWagon** | 28/28 | 3,795,382 | 987,532 | 2,978.77 |
| 直接用<br>Codex 或<br>Claude Code | 27/28 | 4,221,772 | 856,911 | 2,809.78 |
| Orca | 27/28 | 7,077,992 | 1,099,045 | 3,280.21 |
| Vibe Kanban | 28/28 | 10,307,973 | 1,226,418 | 3,344.43 |

每組 28 份。直接用 Codex 或 Claude Code，指的是在各自的命令列工具輸入提示，沒有經過 MemoWagon、Orca 或 Vibe Kanban。MemoWagon 總 Token 比直接用 Codex 或 Claude Code 少 10.1%，比 Orca 少 46.4%，比 Vibe Kanban 少 63.2%。扣掉快取讀取後，MemoWagon 比直接用 Codex 或 Claude Code 多用 15.2% 的 Token，合計時間長 6.0%。

每張圖第一列是該項目用量最少或執行最快的方式。數字包含未通過的結果。

## 預設組

沿用各工具的設定，可自動取用 Skill。七題合計，MemoWagon 在兩個模型都用了最少的總 Token、最短的時間。

### Codex · gpt-6.3-astra · medium

![codex-default · 總 Token 與累計秒數](codex-default-zh.png)

| 方式 | 通過 | 總 Token | 扣快取後 | 累計秒數 |
|---|---:|---:|---:|---:|
| **MemoWagon** | 7/7 | 488,351 | 71,013 | 506.69 |
| 直接用 Codex | 7/7 | 506,139 | 68,310 | 574.69 |
| Orca | 7/7 | 845,544 | 70,690 | 552.03 |
| Vibe Kanban | 7/7 | 574,459 | 67,990 | 535.42 |

### Claude Code · claude-haiku-5-5 · high

![claude-default · 總 Token 與累計秒數](claude-default-zh.png)

| 方式 | 通過 | 總 Token | 扣快取後 | 累計秒數 |
|---|---:|---:|---:|---:|
| **MemoWagon** | 7/7 | 1,107,424 | 357,660 | 823.39 |
| 直接用 Claude Code | 7/7 | 1,302,837 | 322,398 | 926.67 |
| Orca | 6/7 | 2,500,448 | 408,595 | 1,226.54 |
| Vibe Kanban | 7/7 | 3,413,420 | 416,660 | 1,006.89 |

## 明確指定 Skill

在原題後加上同一段使用要求。Codex 讀取專案的 `.agents/skills`，Claude Code 讀取 `.claude/skills`。56 份有取用紀錄。讀過指引不代表採用了每一項建議。

### Codex · gpt-6.3-astra · medium

![codex-skill · 總 Token 與累計秒數](codex-skill-zh.png)

| 方式 | 通過 | 總 Token | 扣快取後 | 累計秒數 |
|---|---:|---:|---:|---:|
| **MemoWagon** | 7/7 | 617,363 | 82,364 | 653.83 |
| 直接用 Codex | 7/7 | 572,360 | 79,291 | 516.29 |
| Orca | 7/7 | 693,490 | 80,226 | 550.99 |
| Vibe Kanban | 7/7 | 652,369 | 87,517 | 613.98 |

### Claude Code · claude-haiku-5-5 · high

![claude-skill · 總 Token 與累計秒數](claude-skill-zh.png)

| 方式 | 通過 | 總 Token | 扣快取後 | 累計秒數 |
|---|---:|---:|---:|---:|
| **MemoWagon** | 7/7 | 1,582,244 | 476,495 | 994.86 |
| 直接用 Claude Code | 6/7 | 1,840,436 | 386,912 | 792.13 |
| Orca | 7/7 | 3,038,510 | 539,534 | 950.65 |
| Vibe Kanban | 7/7 | 5,667,725 | 654,251 | 1,188.14 |

## 案例

| Claude Code | 直接用 Claude Code | MemoWagon |
|---|---:|---:|
| 簡報，指定 ppt-master | 167,470 Token · 120.66 秒 | 252,454 Token · 245.13 秒 |
| Python 函式，預設 | 43,518 Token · 22.32 秒 | 30,503 Token · 11.78 秒 |

簡報第一頁只能用 10 到 12 月的資料，直接用 Claude Code多出 3 月空欄。第二頁則要提出週末試辦建議和觀察指標。下方可直接看兩頁。函式題兩份程式均通過相同的 13 項檢查。

| [直接用 Claude Code](direct.pptx) | [MemoWagon](ccc.pptx) |
|:---|:---|
| ![直接用 Claude Code 的第一頁](direct-1.png) | ![MemoWagon 的第一頁](ccc-1.png) |
| ![直接用 Claude Code 的第二頁](direct-2.png) | ![MemoWagon 的第二頁](ccc-2.png) |

### 追光暗房

同一份[遊戲題目](PROMPTS.md#game)，四組都讀過指定的 `design` Skill，模型為 `claude-haiku-5-5`，思考等級為 `high`。桌機（1440 × 900）和手機（390 × 844）各有 8 項固定檢查，包含計分、三拍停止與重玩。這些檢查沒有評美感。

**MemoWagon 的顯影效果與互動最突出**。同樣是一分，底片上能看見三種狀態。命中的夕陽從負片逐漸顯色，失手的燈塔仍隱約可見，還沒拍的竹林保留負片色。玩家看著照片就能讀出這一局的進度。

| 方式 | 總 Token | 秒數 | 畫面 |
|---|---:|---:|---|
| 直接用 Claude Code | 189,841 | 162.39 | [桌機](darkroom/direct-desktop.png) · [手機](darkroom/direct-mobile.png) |
| MemoWagon | 306,680 | 285.54 | [桌機](darkroom/ccc-desktop.png) · [手機](darkroom/ccc-mobile.png) |
| Orca | 345,554 | 241.48 | [桌機](darkroom/orca-desktop.png) · [手機](darkroom/orca-mobile.png) |
| Vibe Kanban | 184,559 | 198.17 | [桌機](darkroom/vk-desktop.png) · [手機](darkroom/vk-mobile.png) |

[下載四款原作](darkroom.zip)，解壓後開啟各資料夾的 `index.html`。按「開始」，等光點進入顯影區再按「曝光」或空白鍵。三拍後按「重玩」。MemoWagon 版結算時會把焦點移到「重玩」，此時再按空白鍵會直接開始下一局。

### 首頁封面的作品

| [選課網頁](ui.png) | [暗房遊戲](game.png) |
|:---|:---|
| ![工作坊場次](ui.png) | ![追光暗房](game.png) |

![經營簡報第二頁，建議試辦週末加場，用入座率判斷是否繼續](studio-2.png)

## 怎麼看數字

- 2026 年 12 月 19 日，同一台 Mac。直接用 Codex 或 Claude Code、MemoWagon 專案對話、Orca 1.4.314 Chat、Vibe Kanban 0.1.48 工作區。固定模型、思考等級和原題。各產品的系統指令、權限和自動選用的工具不同。
- 每格一次，包含未通過的結果。總 Token 包含快取讀取一次，扣快取後是新輸入加輸出。Claude 寫入快取計入新輸入。Codex 採最終累計，Claude 按回應 ID 去除重複片段。
- 時間按題加總，直接用 Codex 或 Claude Code 以及透過 MemoWagon 時，均計到程式返回，Orca 計到模型最後回報，Vibe Kanban 計到派工完成。安裝及共用外部驗收另計。部分並行，有負載和快取差異。Orca 預設 Claude 組的簡報單題花了 628.81 秒，影響整組合計。
- 主表只比較各組正式交付。MemoWagon 另有 11 次開發試作與 4 次後續網頁複驗，這 15 次另外使用 3,090,386 個總 Token、2,115.80 秒，不計入主表。此比較無法推估每次都會省多少。
- 112 份中有 110 份通過全部固定檢查。除了簡報月份，Orca 有一封邀請信寫「沖黑白底片」，未符合「黑白沖片」的逐字判定，意思相同。通過檢查也仍可能有排版瑕疵。MemoWagon 的 Claude 指定版網頁有兩筆價格換行，後續複驗又出現底欄遮擋。原始成績照列。流程圖以 XML 檢查，未在 draw.io 實際編輯。
