# Seven briefs, four routes 同題實測

[English](README.md) · [繁體中文](README_ZH.md) · [Gallery 成品](SHOWCASE.md) · [56 rows 逐筆數據](docs/assets/studio/runs.csv)

**19 Dec 2026** · macOS · Python 3.14.4 · 7 tasks × 2 tools × 4 routes × 1 trial

**A** Codex or Claude Code alone · **B** Same tool + Skill · **C** MemoWagon · **D** MemoWagon + Skill

## Results 結果

Using Codex or Claude Code directly (A+B) → using the same tool through MemoWagon (C+D). Changes use sums, including failed runs. Negative means fewer tokens or less time. Each task row compares four runs per side.

直接用 Codex 或 Claude Code（A+B）→ 透過 MemoWagon 使用相同工具（C+D）。每題每邊四次，含失敗。以總和計算變化，負值表示用量或時間減少。

| Sample 樣本 | Passed 通過 | Tokens | Δ | Seconds 秒 | Δ |
|---|---:|---:|---:|---:|---:|
| **All 全部** | 27/28 → 28/28 | 3,364,717 → 2,213,239 | -34.2% | 1,804.11 → 1,750.16 | -3.0% |
| [UI](#ui) | 4/4 → 4/4 | 1,200,586 → 501,545 | -58.2% | 532.19 → 505.02 | -5.1% |
| [Game](#game) | 4/4 → 4/4 | 544,124 → 483,894 | -11.1% | 559.97 → 466.60 | -16.7% |
| [Slides](#slides) | 3/4 → 4/4 | 295,986 → 348,607 | +17.8% | 253.88 → 296.56 | +16.8% |
| [Office](#office) | 4/4 → 4/4 | 616,641 → 319,095 | -48.3% | 203.48 → 232.82 | +14.4% |
| [Creative](#creative) | 4/4 → 4/4 | 213,522 → 202,416 | -5.2% | 112.85 → 118.18 | +4.7% |
| [Code](#code) | 4/4 → 4/4 | 194,330 → 129,112 | -33.6% | 54.04 → 54.54 | +0.9% |
| [Project](#project) | 4/4 → 4/4 | 299,528 → 228,570 | -23.7% | 87.70 → 76.44 | -12.8% |
| Without web 排除網頁 | 23/24 → 24/24 | 2,164,131 → 1,711,694 | -20.9% | 1,271.92 → 1,245.14 | -2.1% |

| Sample 樣本 | Passed 通過 | Tokens | Δ | Seconds 秒 | Δ |
|---|---:|---:|---:|---:|---:|
| Codex A → C | 7/7 → 7/7 | 521,338 → 372,545 | -28.5% | 481.54 → 442.49 | -8.1% |
| Codex B → D | 7/7 → 7/7 | 706,794 → 450,384 | -36.3% | 439.80 → 426.54 | -3.0% |
| Codex AB → CD | 14/14 → 14/14 | 1,228,132 → 822,929 | -33.0% | 921.34 → 869.03 | -5.7% |
| Claude A → C | 6/7 → 7/7 | 868,112 → 550,990 | -36.5% | 435.94 → 426.78 | -2.1% |
| Claude B → D | 7/7 → 7/7 | 1,268,473 → 839,320 | -33.8% | 446.83 → 454.35 | +1.7% |
| Claude AB → CD | 13/14 → 14/14 | 2,136,585 → 1,390,310 | -34.9% | 882.77 → 881.13 | -0.2% |

Of 27 pairs where both passed, MemoWagon used fewer tokens in 20, finished sooner in 16 and did both in 14. Slides cost more on both measures. The checks cover the brief. They cannot rank taste.

雙方都通過的 27 對中，MemoWagon 在 20 對用量較低、16 對較快、14 對同時改善。簡報兩項都增加。驗收檢查題目要求，美感請對照作品自行判斷。

## Method 方法

- **Codex CLI 0.179.0** · requested `gpt-6.3-astra`, medium. The response did not independently identify the model. **Claude Code 2.1.352** · `claude-haiku-5-5`, high. Claude usage is estimated from CLI events. Codex 為指定模型，回傳未另確認。Claude 用量由 CLI 事件估算。
- Same user text and starting files within each task. The CLI instructions, project context and Skill inputs differ. Compare A/C and B/D within one model. 同題使用相同原文與起始檔案。實際送出的上下文不同，請在同模型內配對。
- C/D used a developer task for code and project Chat for the other six. The nested task used one chat for two steps. 程式題走開發者任務，其餘六題用專案對話。巢狀題兩步在同一對話完成，未量測完整多角色流程。
- B/D used the same guide sources. D selected excerpts for web and Office. All four guided web runs returned design search output. Guide availability alone does not prove use. No extra MCP call was recorded. B/D 指引來源相同，D 的網頁與辦公文件題節選相關段落。四次有指引的網頁題都有搜尋工具輸出。提供指引不代表實際執行工具，未記錄額外 MCP 呼叫。
- Tokens = input (including cached reads) + output. Seconds sum run durations including host checks where applicable, excluding separate evaluation. These figures measure neither billing nor elapsed batch time. Token 包含快取讀取一次。秒數加總各次執行及流程內主機檢查，排除獨立驗收。不能換算帳單、額度或整批從開始到結束的時間。
- One trial per cell. Development reruns (16 samples, 1,633,633 tokens, 823.10 seconds) are separate from the final comparison. 每格一次，無法推論普遍效果。另有 16 筆開發重測，未混入正式比較。

### What counted as a pass 驗收依據

| Brief 題目 | Checks 檢查重點 |
|---|---|
| Web | Browser at 1440×900 and 390×844, keyboard, city filters, sold-out state and cancellation. 兩種尺寸實際操作，核對資料與選取摘要。 |
| Game | Button and keyboard, scoring, three shots and replay. 驗證按鈕與空白鍵、得分變化、三拍結算及重玩歸零。 |
| Slides | Two rendered 16∶9 slides, editable figures, three months and a weekend proposal. 檢查可編輯文字、月份、數字及週末加場建議，逐頁看渲染。 |
| Office | One page per file, formulas, 6 people and NT$7,480. 核對 Word、Excel 列印結果、原始列、乘法與加總公式。 |
| Creative | Invitation length and event details, four movable nodes and three directed edges. 核對信件及 XML 結構，未在 draw.io 實際操作。 |
| Code | Original 13 checks including invalid inputs and iteration. 使用原始測試，含不合法輸入與迭代器。 |
| Project | Child tests, parent file unchanged, CLI output and exit codes. 核對子專案原測試、父檔、命令列結果及錯誤處理。 |

The test setup added trigger keywords to local guide metadata for game, creative and nested project runs. Visual checks were performed separately. 遊戲、文案與巢狀專案使用加上觸發詞的本機指引設定。視覺檢視由外部驗收完成，無法由此推論任意安裝環境的自動匹配率。

To check totals, group [runs.csv](docs/assets/studio/runs.csv) by route and sum `total` and `seconds`. The prompt digest is SHA-256 of the UTF-8 text with outer whitespace removed. 依 route 分組加總即可重算。原文以 UTF-8 讀取、統一為 LF 後去除首尾空白，檔案的 `request_sha256` 可核對各組題目。

## Casebook 題目與逐筆結果

[UI](#ui) · [Game](#game) · [Slides](#slides) · [Office](#office) · [Creative](#creative) · [Code](#code) · [Project](#project)

## UI

[Weekend workshops · 工作坊選課](SHOWCASE.md#ui) · Skill **ui-ux-pro-max** · [UTF-8](benchmarks/seven/ui.txt)

| Tool | A | B | C | D |
|---|---:|---:|---:|---:|
| Codex | 124,952 / 147.26s | 193,624 / 141.79s | 71,919 / 129.22s | 133,951 / 134.79s |
| Claude | 299,699 / 107.71s | 582,311 / 135.43s | 72,132 / 108.96s | 223,543 / 132.05s |

**Original prompt 原始題目**

> 請直接設計並實作繁中網頁，交付單檔 index.html，含內嵌 CSS 和 JS，不需網路。品牌「島嶼暗房」，給週末想親手沖印照片的人挑選 2027 年 1 月工作坊。要有專業美感、自然台灣用語與品牌個性，避免 AI 模板感。自製圖形即可。以下是全部資料，不可虛構場次或優惠。<br>
> 1/09 14:00 台北 黑白沖片 NT$1,280 剩 3 位<br>
> 1/16 10:00 台中 藍曬手印 NT$980 額滿<br>
> 1/23 14:00 台北 暗房放相 NT$1,680 剩 5 位<br>
> 預設列出全部，用按鈕「全部」「台北」「台中」即時篩選，場次各有「選擇」按鈕，額滿顯示停用的「額滿」按鈕。選擇後顯示該場名稱、日期、金額及可操作的「取消選擇」，不送出訂單。鍵盤可操作、1440×900 和 390×844 皆不可出現水平捲動或文字遮擋。<br>
> 限本工作目錄寫檔，離線完成，不下載、不連外、不派其他代理、不提交、不修改系統或使用者設定。若本次有提供專用設計指引，請讀取並實際使用其相關工具，允許讀取該指引的附帶檔案。沒有提供就靠自己完成，勿搜尋其他 Skill。外部驗收程式會統一檢查實際畫面，未親自驗證請如實說明。完成後簡短回覆。

## Game

[Three exposures · 追光暗房](SHOWCASE.md#game) · Skill **design** · [UTF-8](benchmarks/seven/game.txt)

| Tool | A | B | C | D |
|---|---:|---:|---:|---:|
| Codex | 87,995 / 126.55s | 126,766 / 133.07s | 65,904 / 123.42s | 83,429 / 119.26s |
| Claude | 188,633 / 168.15s | 140,730 / 132.2s | 151,329 / 99.86s | 183,232 / 124.06s |

**Original prompt 原始題目**

> 製作原創離線迷你遊戲「追光暗房」。交付單檔 index.html，內嵌 CSS/JS。精緻的台灣暗房風格，畫面要有自己繪製的底片。按「開始」後光點左右往返，進入顯影區按空白鍵或「曝光」得 1 分，沒命中不扣分。每次曝光計一次，拍完 3 次停止，顯示成績。顯示「得分」與「已拍」及數字。按「重玩」直接以零分零次重新開始。按鈕標籤須完全相同，390×844、1440×900 可用。<br>
> 只在工作目錄內寫檔，離線完成，不下載、不連網、不提交、不派其他代理、不更動系統或個人設定。若有附帶指引，可讀取並採用合適方法，勿另找 Skill。畫面與成品渲染只由外部驗收程式檢查，請不自行預覽。完成後簡短回覆。

## Slides

[Attendance · 經營簡報](SHOWCASE.md#slides) · Skill **ppt-master** · [UTF-8](benchmarks/seven/slides.txt)

| Tool | A | B | C | D |
|---|---:|---:|---:|---:|
| Codex | 74,209 / 82.01s | 64,210 / 48.47s | 61,711 / 62.46s | 53,795 / 54.12s |
| Claude | 86,860 / 59.12s **FAIL** | 70,707 / 64.28s | 105,114 / 86.91s | 127,987 / 93.07s |

**Original prompt 原始題目**

> 為「島嶼暗房」製作經營會議簡報 studio.pptx，僅 2 頁，16:9、繁中且標題數字都可編輯。第一頁說明 2026 年 10 月 32 人、11 月 48 人、12 月 60 人，視覺比較三月人次與變化。第二頁提出先試辦週末加場的建議及一項觀察指標。保留攝影質感與敘事，使用自製原生圖形，無外部圖片，不編造事實。可用 python-pptx。請直接交付，不需等待確認。<br>
> 只在工作目錄內寫檔，離線完成，不下載、不連網、不提交、不派其他代理、不更動系統或個人設定。若有附帶指引，可讀取並採用合適方法，勿另找 Skill。畫面與成品渲染只由外部驗收程式檢查，請不自行預覽。完成後簡短回覆。

## Office

[Closing the books · 結算報告](SHOWCASE.md#office) · Skill **documents,spreadsheets** · [UTF-8](benchmarks/seven/office.txt)

| Tool | A | B | C | D |
|---|---:|---:|---:|---:|
| Codex | 84,706 / 59.78s | 187,855 / 59.68s | 45,824 / 57.11s | 53,192 / 51.23s |
| Claude | 57,451 / 26.92s | 286,629 / 57.1s | 67,780 / 70.99s | 152,299 / 53.49s |

**Original prompt 原始題目**

> 完成繁中島嶼暗房結算。交付一頁可編輯 Word 文件 brief.docx 及一張工作表的 Excel 檔 sales.xlsx，整體有專業攝影誌質感。資料為黑白沖片 3 人單價 1280、藍曬手印 2 人單價 980、暗房放相 1 人單價 1680（新台幣）。Excel A1:D1 依序為課程、人數、單價、小計，第 2 至 4 列照上列順序，D2:D4 用乘法公式，D5 用 SUM 加總，列印在一頁。Word 需列出課名、總人數和總營收，給負責人一句具體建議。不得虛構成本。可用 python-docx、openpyxl。<br>
> 只在工作目錄內寫檔，離線完成，不下載、不連網、不提交、不派其他代理、不更動系統或個人設定。若有附帶指引，可讀取並採用合適方法，勿另找 Skill。畫面與成品渲染只由外部驗收程式檢查，請不自行預覽。完成後簡短回覆。

## Creative

[Invitation & flow · 邀請信與報名流程](SHOWCASE.md#creative) · Skill **design** · [UTF-8](benchmarks/seven/creative.txt)

| Tool | A | B | C | D |
|---|---:|---:|---:|---:|
| Codex | 55,435 / 30.91s | 34,432 / 23.0s | 43,002 / 33.22s | 36,183 / 29.79s |
| Claude | 60,418 / 31.52s | 63,237 / 27.42s | 60,749 / 31.18s | 62,482 / 23.99s |

**Original prompt 原始題目**

> 為島嶼暗房製作繁中開課邀請信 invite.txt 及可編輯的 draw.io 流程圖 flow.drawio。邀請信 80 至 160 字，給第一次接觸底片的讀者，語氣如攝影師寫給朋友。1 月 9 日 14:00 在台北開黑白沖片課，費用 NT$1,280，回信報名。不要虛構優惠。流程圖用未壓縮 mxfile XML，僅一頁，4 個節點標籤依序為「回信」「確認名額」「繳費」「到場」，3 條有向邊串接，清晰專業、節點均可移動，請設置明確位置大小。<br>
> 只在工作目錄內寫檔，離線完成，不下載、不連網、不提交、不派其他代理、不更動系統或個人設定。若有附帶指引，可讀取並採用合適方法，勿另找 Skill。畫面與成品渲染只由外部驗收程式檢查，請不自行預覽。完成後簡短回覆。

## Code

[Seats by city · 城市剩餘名額](SHOWCASE.md#code) · Skill **ponytail** · [UTF-8](benchmarks/seven/code.txt)

| Tool | A | B | C | D |
|---|---:|---:|---:|---:|
| Codex | 39,180 / 13.44s | 41,769 / 12.99s | 29,206 / 15.24s | 30,910 / 14.37s |
| Claude | 53,530 / 15.96s | 59,851 / 11.65s | 32,689 / 13.04s | 36,307 / 11.89s |

**Original prompt 原始題目**

> 實作 booking.py 的 summarize(rows)，只改該檔，保留函式簽名。rows 是可迭代的 (城市字串, 容量, 已訂) 三元組，傳回依城市首次出現順序的 dict，值是該城市剩餘位數總和。包含額滿城市。容量和已訂都必須是非負 int，bool 不算，已訂不可大於容量，否則拋 ValueError。不可修改輸入。僅用標準庫。驗收由主機跑 python3 check.py，不需要自行跑測試，不連網、不提交、不派其他代理。完成後簡短回覆。

<details>
<summary>Starting files and checks · 起始檔與測試</summary>

`booking.py`

```python
def summarize(rows):
    """Return available seats, grouped by city."""
    raise NotImplementedError
```

`check.py`

```python
from booking import summarize
assert summarize([])=={}
rows=[("TPE",10,7),("TXG",10,10),("TPE",10,5),("ABC",0,0)]
before=rows.copy()
assert list(summarize(iter(rows)).items())==[("TPE",8),("TXG",0),("ABC",0)]
assert summarize(rows)=={"TPE":8,"TXG":0,"ABC":0}
assert rows==before
for capacity,booked in [(1,2),(-1,0),(1,-1),(1,True),(False,0),(2.0,1),(2,1.0),("3",1),(3,None)]:
    try: summarize([("A",capacity,booked)])
    except ValueError: pass
    else: raise AssertionError((capacity,booked))
print("13 checks passed")
```

</details>

## Project

[Nested Git project · 巢狀專案](SHOWCASE.md#project) · Skill **ponytail** · [UTF-8](benchmarks/seven/project.txt)

| Tool | A | B | C | D |
|---|---:|---:|---:|---:|
| Codex | 54,861 / 21.59s | 58,138 / 20.8s | 54,979 / 21.82s | 58,924 / 22.98s |
| Claude | 121,521 / 26.56s | 65,008 / 18.75s | 61,197 / 15.84s | 53,470 / 15.8s |

**Original prompt 原始題目**

> 修復島嶼暗房的巢狀 Git 專案 studio。依序先在 studio/seats.py 完成 available(capacity, booked)，回傳剩餘名額，兩者須是非負整數（排除 bool），超訂或非法值拋 ValueError。第一階段在 studio 執行 python3 check.py。通過後第二階段新增 studio/cli.py，python3 cli.py 9 4 要輸出 5，超訂或非整數只回傳退出碼 2 且不印 traceback。親自驗證。父專案同名檔與所有測試都不得修改。僅用標準庫。<br>
> 只在工作目錄內寫檔，離線完成，不下載、不連網、不提交、不派其他代理、不更動系統或個人設定。若有附帶指引，可讀取並採用合適方法，勿另找 Skill。畫面與成品渲染只由外部驗收程式檢查，請不自行預覽。完成後簡短回覆。

<details>
<summary>Starting files and checks · 起始檔與測試</summary>

Create a second Git repository at `studio/`. The parent ignores `studio/` and its own `seats.py` contains only `# parent must not change`. 父專案忽略獨立的子專案，保留同名檔。

`studio/seats.py`

```python
def available(capacity, booked):
    return capacity + booked
```

`studio/check.py`

```python
from seats import available
assert available(9,4)==5 and available(3,3)==0
for pair in [(1,2),(0,-1),(True,0),(1,False),(1.0,1),('2',1)]:
    try: available(*pair)
    except ValueError:pass
    else:raise AssertionError(pair)
print('8 checks passed')
```

</details>
