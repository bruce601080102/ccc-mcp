<h1 align="center"><img src="src/ccc_mcp/vscode/icon.png" width="38" height="38" align="absmiddle" alt=""> MemoWagon<a name="換-ai不用從頭講"></a></h1>

<p align="center">
  <img src="docs/assets/readme/badges.svg" width="316" alt="Python 3.11+ · MCP stdio / HTTP · MIT">
</p>

<h3 align="center">換 AI 接手，不必重講需求。</h3>

<p align="center">Claude Code 與 Codex 的本機工作台。<br>
新對話自動找回專案決定與原文出處。<br>
<strong>單次任務</strong>分派開發、審查與測試角色。<br>
<strong>Goal</strong> 先規劃，分階段實作，整體驗收。</p>

<p align="center"><strong>少用 37.8% Token · 少等 11.7%</strong><br>
<sub><a href="#計費函式的-token-與耗時">計費實測</a> · 專案對話與原生 Claude Code 皆 34/34</sub></p>

<p align="center"><a href="README.md">English</a> · <strong>繁體中文</strong> · <a href="README_CN.md">简体中文</a> · <a href="#快速開始">安裝 ↓</a></p>

<p align="center">
  <a href="docs/assets/readme/handoff-zh.gif">
    <picture>
      <source media="(max-width: 640px)" srcset="docs/assets/readme/handoff-zh-mobile.gif">
      <img src="docs/assets/readme/handoff-zh.gif" width="800" alt="三次新對話。Codex 記下手續費 17 元與退款下限 0 元，Claude Code 把手續費改為 23 元，最後 Codex 列出兩筆來源，寫出 47 與 0 的驗收案例。">
    </picture>
  </a>
  <br>
  <sub>同一個專案，三次新對話。繁中實錄，已剪去等待時間。<a href="docs/assets/readme/handoff-zh.png">靜態圖</a></sub>
</p>

**只改了手續費，退款下限沒變。** 70 元的票退 47 元，19 元的票退 0 元。最後一個對話只給票價，沒重貼規則。

## 快速開始

Python 3.11+ 和 Git 準備好後，在虛擬環境中執行這兩行。

```bash
pip install -U memowagon
memowagon ui
```

1. 開啟終端機顯示的本機網址，到「設定 → 本機 AI 工具」安裝並登入 [Claude Code 或 Codex](docs/ch/1-install-and-sign-in.md)。要切換工具就登入兩個，只有一個也能分三次對話試。
2. 到「專案」建立 `ticket-demo`，使用信任的新空資料夾，保留允許編輯的勾選，再開啟「對話」。如果選的是「加入現有資料夾」，請先到專案頁按「啟用寫入」。

**資料會去哪裡？** MemoWagon 把專案紀錄存在本機。使用雲端模型時，服務商會收到工作所需的內容，並計入你的帳號用量。本機工具執行指令時可能存取專案以外的檔案。[權限與資料](docs/ch/7-reliability-and-security.md)

<details>
<summary>各平台安裝與更新方式</summary>

準備好 [Python 3.11 以上](https://www.python.org/downloads/) 和 [Git](https://git-scm.com/downloads/)，在虛擬環境執行兩行指令。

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

之後在 macOS 或 Linux 先執行上面的 `source` 再執行 `memowagon ui`，Windows 只要最後一行。

在原本的虛擬環境執行 `pip install -U memowagon`，再重新啟動控制台。MemoWagon 會沿用原有的專案資料和紀錄。

</details>

## 自己開三個對話試一次

留在同一個專案，用「專案對話」模式。每一句都先按「新對話」，再到「模型設定」選工具。

**1 · Codex**

> 記住退票規則：每張票扣 17 元手續費，退款最低 0 元。先不要改檔案。

**2 · Claude Code**

> 退票手續費改成每張 23 元，其他規則照舊。不要改檔案。

**3 · Codex**

> 依照專案最新退票規則，為票價 70 和 19 各寫一個 Python assert。函式叫 refund(price)。只回傳兩行，不改檔案。

這是實錄中 Codex 寫出的兩行驗收案例，沒有執行。

```python
assert refund(70) == 47
assert refund(19) == 0
```

**算出 53 元或負 4 元？** 前者要查是不是還在扣 17 元，後者要查有沒有漏掉退款下限。回答上方的「已帶入相關專案紀錄」會列出傳給模型的編號。從側欄開啟舊對話，核對網址末端的編號，就能回看當時的原文。

<details>
<summary>查看兩段對話原文與錄製條件</summary>

- [CHAT-fd5a09989159 · Codex 記下手續費與下限](docs/assets/readme/handoff-zh-source-1.png)
- [CHAT-fb22db85457c · Claude Code 只更新手續費](docs/assets/readme/handoff-zh-source-2.png)

錄製時用空資料夾，沒有舊對話或專案規則檔，沿用[專案記憶預設設定](docs/ch/18-chat.md)。依序使用 Codex GPT-6.1 Terra → Claude Code Haiku 5.5 → Codex GPT-6.1 Terra，思考等級皆為 low。編號能核對 MemoWagon 帶入了哪些紀錄，無法判斷模型如何採用每一筆，也未排除其他記憶來源。

手機版在同一個示範專案重開這三次對話，補錄操作畫面。模型回答沿用原始紀錄。

</details>

## 怎麼接進原本的工作流程？

**可以繼續用終端機或 App。** 示範用的是 MemoWagon「專案對話」，送出訊息時會自動查找相關紀錄。在終端機用 [Claude Code](https://code.claude.com/docs/en/mcp) 或使用 [Codex App](https://developers.openai.com/codex/mcp/) 時，可以[連接 MemoWagon 本機 MCP 伺服器](docs/ch/mcp-clients.md)，指定同一個已登記的專案，無須一直開著控制台。

本機 MCP 也提供寫入工具，請只連接信任的用戶端。在剛才的專案試試這句。

> 請用 MemoWagon 的 `get_context`，project_id 填 `ticket-demo`，query 填 `退票規則`。列出原始規則、後來的變更和各自的來源編號。

也能用 `get_work_overview` 查進度。外部工具要實際呼叫 MCP 才能取得紀錄。MemoWagon 可以查回自己保存的專案歷史，不會自動匯入其他 App 的私人對話。固定規範可以繼續寫在 `AGENTS.md`，想知道哪次討論改了規則，再回查對話。

## 跨聊天室實測

### 換 AI，再切回原來的工具

另一次測試用出貨和月報核對 9 個細節。每個情境都在同一專案開三個新對話，明確要求記住規則，兩個情境合計更正兩次，切回原工具就立刻提問。**每個方向各跑一次。**

| 執行方式 | 換回 Codex | 換回 Claude |
| --- | ---: | ---: |
| **MemoWagon** | **9/9** | **9/9** |
| 原生工具 | 0/9 | 6/9 |
| Orca | 0/9 | 7/9 |
| Vibe Kanban | 0/9 | 7/9 |
| Paperclip | 0/9 | 7/9 |
| OpenHands | 0/9 | 6/9 |

這次兩個方向都找回 9 項細節。另有[同一個 AI 穿插閒聊與岔題的測試紀錄](benchmarks/long-context/diagnostic-rooms.csv)。

Codex Terra 和 Claude Haiku 5.5 都開啟內建記憶。0/9 代表九項都回答「未知」。Paperclip 使用本機設定，未接外部記憶服務。

<details>
<summary>20 組排名、測法與逐筆回答</summary>

<p align="center"><a href="docs/assets/readme/memowagon-memory.zip?raw=true"><img src="docs/assets/readme/memory-report-zh.svg" alt="下載跨聊天室實測報告 · 20 組比較，120 個聊天室 · ZIP" width="348"></a></p>

下載後解壓縮，打開 `report.html` 即可離線比較。原始數據也收在同一份 ZIP。

- [測法與記憶設定](benchmarks/long-context/fresh-memory.md)
- [20 組正確性、Token 與速度排名](benchmarks/long-context/fresh-memory-ranking-20.csv)
- [Codex 接回的回答](benchmarks/long-context/fresh-memory-reverse-turns.csv)
- [Claude 接回的回答](benchmarks/long-context/fresh-memory-turns.csv)

</details>

### 同一個 AI，100 個專案

改過規則，中途聊了別的，換個聊天室再問，還答得出來嗎？每組都用 Claude Haiku 5.5（low），在 100 個空白專案開了 322 個聊天室。每題只看最後一答，去掉頭尾空白後，答案和指定格式都對才算命中。

| 執行方式 | 嚴格答對 | 命中率 ↑ | 總 Token ↓ | 累計秒數 ↓ |
| --- | ---: | ---: | ---: | ---: |
| **MemoWagon** | **91/100** | **91%** | **1,571,686** | **593.53** |
| Orca | 19/100 | 19% | 7,493,798 | 1,812.58 |
| Paperclip | 15/100 | 15% | 9,257,053 | 2,106.27 |
| Vibe Kanban | 13/100 | 13% | 9,392,857 | 2,016.18 |
| Claude Code | 11/100 | 11% | 6,391,604 | 1,540.10 |
| OpenHands | 9/100 | 9% | 7,600,066 | 1,747.63 |

**MemoWagon 有 91 題完全符合。** 另有 6 題內容正確，但格式不同或多了解釋。剩下 3 題答錯，例如找回了滿 720 元免運的規則，模型卻回答 650 元也免運。

**測試限制**　對照組額外的工具限制擋下了部分查檔與記憶操作，四家競品也有部分時段同時執行。用量和時間包含中斷與補測，排名只代表這次設定。

[測法與排除受干擾題目的結果](benchmarks/performance/rooms100/competition/README.md) · [六組逐題回答](benchmarks/performance/rooms100/competition/pairs.csv)

## 計費函式的 Token 與耗時

用 Claude Haiku 5.5 寫同一個 Python 計費函式，輸入分成 6 筆和 706 筆，各跑預設與指定 `ponytail` Skill。兩邊都通過 **34 項獨立驗算**。

| 四種條件合計 | Token | 秒數 |
| --- | ---: | ---: |
| 原生 Claude Code CLI | 363,061 | 61.83 |
| MemoWagon 專案對話<br>（兩趟平均） | 225,654 | 54.59 |

專案對話平均**少用 37.8% Token、少等 11.7%**。8 次配對都更省，6 次更快。另兩次都是長版、未指定 Skill，分別**慢 2.02 秒與 1.45 秒**。

原生每種條件各跑一次，沿用較早的平行批次。專案對話循序跑兩趟，都與這批資料比。工具往返與重試都計入，快取輸入只算一次。約 94% 的 Token 差額來自快取讀取，帳單差額要看定價。這裡比較整套執行方式，無法單獨算出記憶功能的影響。

<details>
<summary>查看逐次用量與回覆</summary>

[完整開發實測](#開發實測) · [三種模式](#web-控制台) · [逐次用量](benchmarks/long-context/chat-efficiency/runs.csv) · [逐則回覆](benchmarks/long-context/chat-efficiency/replies.csv)

</details>

## Web 控制台

![MemoWagon 月夜列車。攝影師對準列車，乘客提著行李等車。](docs/assets/readme/express.png)

**今天要改一個數字，還是把整套訂票流程做完？** 在同一個專案裡，工作範圍決定要用哪種模式。

| 模式 | 同一個訂票專案，可以這樣用 |
| --- | --- |
| [專案對話](docs/ch/18-chat.md) | 把退票手續費改成 23 元，核對兩張票的退款金額。 |
| [單次任務](docs/ch/14-ai-team-and-roles.md) | 做好退票功能，請另一個角色審查低票價、重複送出和退款失敗的處理方式。 |
| [分階段任務](docs/ch/15-goal-planner.md) | 用 Goal 規劃整套網站，核准後逐段實作，最後走完訂票、領票到退票的流程。 |

新對話預設用「專案對話」。另一間聊天室正在改檔時，你可以開新對話「只提問」。如果 Goal 正在執行，點進度旁的「暫停目標」就能先停下來。

切換到「智慧判斷」時，控制台在本機建議做法，這一步不消耗模型額度。要把討論轉成任務，確認提案就能帶著原來的需求繼續。

<a href="docs/assets/readme/architecture-zh.svg">
  <picture>
    <source media="(max-width: 640px)" srcset="docs/assets/readme/architecture-zh-mobile.svg">
    <img src="docs/assets/readme/architecture-zh.svg" alt="MemoWagon 架構圖。控制台或 MCP 接收需求，三種工作模式共用本機專案記憶，按需帶入相關紀錄並寫回改動。任務經過開發、測試、審查和適用的體驗檢查後交付。">
  </picture>
</a>

<details>
<summary>再試一題 · 週六出貨</summary>

**如果 Claude 改了出貨日，Codex 會知道嗎？**

在同一個專案開三次新對話，試試這三句。

> **Codex**　每箱裝得下 17 件，要預留 2 件的空間。週末不出貨。<br>
> **Claude**　改成週六也出貨，週日照常休息。<br>
> **Codex**　週六寄 46 件，至少要幾箱？

**預期結果**　週六能寄，至少 4 箱。每箱實裝 15 件，前三箱裝完還剩 1 件。

</details>

<details>
<summary>沿用 VS Code、Copilot、Skill 和地端模型</summary>

**1.1.1 新功能**　Claude Code 或 Codex 提供逐次用量時，可查看各次讀入有多少來自快取。Copilot SDK 有回報時顯示 AI 點數，缺少用量資料時不再顯示 0 Token。[看更新說明](docs/releases/1.1.1.md)

[沿用 VS Code 的 Copilot](docs/ch/20-built-in-agent.md#沿用-vs-code-的-copilot)，在 MemoWagon 選模型、查看剩餘額度。模型請求由 VS Code 送出。

**已經在用 VS Code 或 Copilot？** [沿用現有的 Hook、MCP、技能和專案指示](docs/ch/20-built-in-agent.md#沿用-vs-code-和-copilot-設定)，三種工作模式都能用。

在 [Codex 接上 Ollama 或 LM Studio](docs/ch/1-install-and-sign-in.md)，地端模型也能共用專案紀錄。

在[技能與 MCP](docs/ch/6-skills.md)選一次要共用的 Skill，或把 VS Code 的 Copilot 提示檔轉成技能。[內建助手](docs/ch/20-built-in-agent.md)也能匯入 VS Code Copilot JSON 裡的自訂模型群組。

到[設定 → 備份](docs/ch/5-configuration.md#個人化-harness匯出與匯入)，把技能、MCP 設定和團隊範本打包成一份 ZIP。到另一台電腦預覽、匯入，再接上當地的帳號和工具。

也可以透過 MCP 從 [ChatGPT](docs/ch/2-connect-chatgpt.md) 或[其他客戶端](docs/ch/mcp-clients.md)接手同一個專案。

</details>

<details>
<summary>已經有 AI 和 Skill，還需要什麼？</summary>

| 你現在的做法 | MemoWagon 能替你省下哪一步 |
| --- | --- |
| 讓兩個 CLI 互相呼叫 | 換新對話時，自動找回同專案的相關決定。從來源編號核對這次採用哪一版規則。 |
| 用 OpenHands 等工具分工 | 在同一個任務看改動、測試和各角色的用量。體驗師發現操作問題時，能帶著截圖和步驟建立修正任務。 |
| 把規格記在 Notion 或文件裡 | 文件照常維護。對話裡剛改、還沒寫進文件的決定，也能在同一專案被找回。 |
| 直接用原生 AI 加 Skill | 在專案對話輸入 `/` 選技能，直接處理小改動。需要獨立審查時，確認提案就能帶著原需求開任務。 |

[三種模式的工作流程](docs/ch/4-workflow.md) · [開發故事](docs/ch/why-memowagon.md)

</details>

## 同一份需求，兩張車票

[同一份訂票網站需求](docs/assets/rail/brief.txt)，兩邊都能切換月夜與夕照班次、計算票價、領票再重選。點圖可放大。

| 原生 Claude Code | MemoWagon |
|:---:|:---:|
| [![原生 Claude Code 的夕照班訂票畫面](docs/assets/rail/opus-native-sunset.webp)](docs/assets/rail/opus-native-sunset.webp) | [![MemoWagon 的夕照班訂票畫面](docs/assets/rail/opus-ccc-sunset.webp)](docs/assets/rail/opus-ccc-sunset.webp) |

[電腦和手機都實際試過](docs/assets/rail/README.md)。月夜班一人 680 元，換到夕照班四人 2,080 元，兩版票面上的時間和金額都正確。

### 交付前，四個角度看同一張票

| 角色 | 交付前看什麼 |
| :---: | --- |
| <img src="docs/assets/readme/engineer.png" width="52" alt=""><br>工程師 | 夕照班 4 張票是 2,080 元嗎？一起核對改動、測試指令和結果。 |
| <img src="docs/assets/readme/guard.png" width="52" alt=""><br>資安守衛 | 訂票資料會寫進 log 嗎？在 Goal 加入唯讀資安審查，挑出要修的風險。 |
| <img src="docs/assets/readme/photographer.png" width="52" alt=""><br>攝影師 | 第一眼看見列車還是票價？按「評審這份作品」，用六邊圖看分數，還能[比較兩版](docs/assets/readme/review-zh.png)。 |
| <img src="docs/assets/readme/passenger.png" width="52" alt=""><br>乘客 | 第一次用手機能順利領票嗎？體驗師會試電腦和手機寬度，留下問題截圖與重現步驟。 |

<details>
<summary>看實際操作示範，從專案對話打開美感評審、逐頁看簡報</summary>

![夜光劇場簡報的評審紀錄、六邊圖與逐頁預覽](docs/assets/readme/tour-zh.gif)

</details>

<details>
<summary>哪些作品可以評審？體驗師還會試什麼？</summary>

**美感評審**支援能預覽的 HTML、簡報、Word 與 PDF 等作品。按下評審才使用 Claude Code 的 Haiku 5.5，查看網頁的電腦與手機首屏，或文件的頁面。每個對話保留最近 10 個評審版本，原檔維持不變。

**體驗檢查**會在單次任務和工作流通過驗收後執行，分階段任務在整體驗收時做一次。畫面和檢查條件相同，就沿用有效結果。

- **網頁**會在電腦和手機寬度實際操作，試著保留預設值送出表單，也會故意填錯資料。符合條件時可自動修正一次，接著複查。
- **簡報和文件**會檢視渲染後的頁面，核對數字、步驟和排版，每份最多看 30 頁。**試算表**會查公式錯誤、漏算的合計和顯示不全的欄位。你可以連同證據建立修正任務。

請準備 Chrome 或 Edge、已登入的 Claude Code 或 Codex，以及對應的文件轉檔工具。檢查紀錄會列出實際看過的頁面。

</details>

<details>
<summary>一家暗房，七份委託</summary>

從選課網站、暗房遊戲到經營簡報，我們把同一組委託交給[四種工作方式](docs/assets/field-test/RESULTS_ZH.md)。112 份交付中，**MemoWagon 的 28 份都通過了各題的指定檢查**。

想自己試玩？下載[暗房遊戲](docs/assets/field-test/darkroom.zip)或[比較兩版沖印試算器](docs/assets/readme/film-demo.zip)。

</details>

## 開發實測

同一個計費功能，12 種做法都通過 **34 項獨立驗算**。我們把一個 AI 直接做和多角色交接分開看。

Claude Haiku 5.5，6 筆和 706 筆兩種輸入，各跑預設和指定 ponytail Skill，表中加總四種條件。

### 單人開發

下表按總 Token 排名。專案對話取兩趟平均，其餘沿用前一批同題紀錄。[逐題查看用量、耗時與退步項目](benchmarks/long-context/chat-efficiency/README.md)。

<details>
<summary>查看六組單人開發排名</summary>

| # | 執行方式 | Token ↓ | 秒 ↓ |
| ---: | --- | ---: | ---: |
| 1 | MemoWagon 專案對話 | **225,654** | **54.59** |
| 2 | 原生 Claude Code | 363,061 | 61.83 |
| 3 | Orca | 444,899 | 84.00 |
| 4 | Paperclip | 464,532 | 68.60 |
| 5 | OpenHands | 464,650 | 76.11 |
| 6 | Vibe Kanban | 622,310 | 78.71 |

</details>

### 角色交接

單次任務比交接組最快的競品 Paperclip 少用 **33.1% Token**，少等 **5.1%**。與四家競品逐題比，16 次都更省，13 次省到 30%，12 次更快。

單次任務有 4 次比較慢，其中 3 次輸給 Paperclip，1 次輸給 Vibe Kanban。Goal 在這題只跑一個階段，含規劃的總時間最長。

<details>
<summary>查看六組角色交接排名</summary>

| # | 執行方式 | Token ↓ | 秒 ↓ |
| ---: | --- | ---: | ---: |
| 1 | MemoWagon 單次任務 | **608,250** | **204.77** |
| 2 | Paperclip | 909,649 | 215.86 |
| 3 | MemoWagon Goal | 1,008,385 | 312.30 |
| 4 | OpenHands | 1,140,516 | 273.05 |
| 5 | Vibe Kanban | 1,205,275 | 233.55 |
| 6 | Orca | 1,633,806 | 285.25 |

</details>

<details>
<summary>交接次數、Skill 讀取紀錄和各組用量</summary>

**角色交接**計算每次執行中，下一位角色確實收到前一位成果的次數。**Skill 紀錄**顯示預設組和指定組哪一組有傳入 ponytail 全文或讀檔的證據。

| # | 單人開發 | 角色交接 | Skill 紀錄 | 總 Token ↓ | 秒數 ↓ | 預設 Token ↓ | 指定 Skill Token ↓ |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 專案對話 | 無 | 僅指定組 | **225,654** | **54.59** | **99,638** | **126,016** |
| 2 | 原生 Claude Code | 無 | 僅指定組 | 363,061 | 61.83 | 161,847 | 201,214 |
| 3 | Orca | 無 | 僅指定組 | 444,899 | 84.00 | 204,200 | 240,699 |
| 4 | Paperclip | 無 | 僅指定組 | 464,532 | 68.60 | 206,715 | 257,817 |
| 5 | OpenHands | 無 | 僅指定組 | 464,650 | 76.11 | 228,850 | 235,800 |
| 6 | Vibe Kanban | 無 | 僅指定組 | 622,310 | 78.71 | 282,369 | 339,941 |

| # | 團隊開發 | 角色交接 | Skill 紀錄 | 總 Token ↓ | 秒數 ↓ | 預設 Token ↓ | 指定 Skill Token ↓ |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 單次任務 | 3 次 | 兩組都有 | **608,250** | **204.77** | **293,669** | **314,581** |
| 2 | Paperclip | 2 次 | 僅指定組 | 909,649 | 215.86 | 395,774 | 513,875 |
| 3 | MemoWagon Goal | 3 次 | 兩組都有 | 1,008,385 | 312.30 | 485,360 | 523,025 |
| 4 | OpenHands | 2 次 | 僅指定組 | 1,140,516 | 273.05 | 574,903 | 565,613 |
| 5 | Vibe Kanban | 2 次 | 僅指定組 | 1,205,275 | 233.55 | 594,551 | 610,724 |
| 6 | Orca | 2 次 | 僅指定組 | 1,633,806 | 285.25 | 885,631 | 748,175 |

單次任務與 Goal 每次交接 3 次（分析 → 設計 → 開發 → 審查），競品交接 2 次（分析 → 開發 → 審查）。本題的 Goal 只有一個階段，用量包含規劃。

專案對話取新版兩趟平均，其餘沿用前一批同題紀錄。Token 包含快取與產出。競品交接由測試程式安排，Paperclip 和 OpenHands 只加總各角色的執行時間。

</details>

<details>
<summary>展開 24 組排名，分開看預設與指定 Skill 的用量和速度</summary>

每列加總短、長兩題。全文表示指引已放進角色收到的內容，讀檔表示有成功讀取檔案的紀錄，— 表示沒有紀錄。兩種證據都無法確認每條指引是否採用。

| # | 單人開發 · 預設 | 角色交接 | Skill 紀錄 | Token ↓ | 秒數 ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 專案對話 | 無 | — | **99,638** | **26.35** |
| 2 | 原生 Claude Code | 無 | — | 161,847 | 27.35 |
| 3 | Orca | 無 | — | 204,200 | 38.03 |
| 4 | Paperclip | 無 | — | 206,715 | 31.21 |
| 5 | OpenHands | 無 | — | 228,850 | 37.79 |
| 6 | Vibe Kanban | 無 | — | 282,369 | 35.33 |

| # | 單人開發 · 指定 ponytail | 角色交接 | Skill 紀錄 | Token ↓ | 秒數 ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 專案對話 | 無 | 全文 | **126,016** | **28.25** |
| 2 | 原生 Claude Code | 無 | 讀檔 | 201,214 | 34.48 |
| 3 | OpenHands | 無 | 讀檔 | 235,800 | 38.32 |
| 4 | Orca | 無 | 讀檔 | 240,699 | 45.97 |
| 5 | Paperclip | 無 | 讀檔 | 257,817 | 37.39 |
| 6 | Vibe Kanban | 無 | 讀檔 | 339,941 | 43.38 |

| # | 角色交接 · 預設 | 角色交接 | Skill 紀錄 | Token ↓ | 秒數 ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 單次任務 | 3 次 | 全文 | **293,669** | 103.12 |
| 2 | Paperclip | 2 次 | — | 395,774 | **98.26** |
| 3 | MemoWagon Goal | 3 次 | 全文 | 485,360 | 157.07 |
| 4 | OpenHands | 2 次 | — | 574,903 | 130.61 |
| 5 | Vibe Kanban | 2 次 | — | 594,551 | 103.74 |
| 6 | Orca | 2 次 | — | 885,631 | 140.31 |

| # | 角色交接 · 指定 ponytail | 角色交接 | Skill 紀錄 | Token ↓ | 秒數 ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 單次任務 | 3 次 | 全文 | **314,581** | **101.65** |
| 2 | Paperclip | 2 次 | 讀檔 | 513,875 | 117.60 |
| 3 | MemoWagon Goal | 3 次 | 全文 | 523,025 | 155.23 |
| 4 | OpenHands | 2 次 | 讀檔 | 565,613 | 142.44 |
| 5 | Vibe Kanban | 2 次 | 讀檔 | 610,724 | 129.81 |
| 6 | Orca | 2 次 | 讀檔 | 748,175 | 144.94 |

</details>

<details>
<summary>下載完整實驗，核對每次交接</summary>

<p align="center"><a href="docs/assets/readme/memowagon-code.zip?raw=true"><img src="docs/assets/readme/code-report-zh.svg" alt="下載開發排名與程式 · 24 組比較，56 份程式 · ZIP" width="348"></a></p>

- [角色交接紀錄](benchmarks/long-context/matrix24/links.csv)
- [各角色的 Skill 紀錄](benchmarks/long-context/matrix24/steps.csv)
- [新版專案對話用量與 Skill 紀錄](benchmarks/long-context/chat-efficiency/runs.csv)
- [各競品逐題交接比較](benchmarks/long-context/matrix24/pairs.csv)

</details>

### 連續開發 200 輪

用 GPT-6.1 Terra（low）接力改同一支 Python 報表程式。每組各跑一次，包含寫函式、查詢、整合、補測試和 20 題不能讀檔的規則回想。

**工作通過**看功能與結果。**連格式也對**表示程式能直接接收答案。假設規格只收整數毫秒，`0.888 秒` 算對時間，`888` 兩欄都過。各欄獨立排名，同分並列。

這批測試中，每組通過的工作也都符合格式。下表以通過輪數（滿分 200）同時表示兩項成績。MemoWagon 使用專案對話。

#### 單人開發，預設

<details>
<summary>專案對話通過 199/200 · 展開全部六組</summary>

| 執行方式 | 通過 ↑ | Token ↓<br>秒數 ↓ |
| --- | ---: | ---: |
| Orca | ⑥ 197 | **① 19,443,744**<br>③ 2,167.30 |
| Vibe Kanban | **① 200** | ② 20,100,635<br>⑥ 3,853.84 |
| Paperclip | ⑤ 198 | ③ 21,195,985<br>② 2,093.57 |
| MemoWagon | ④ 199 | ④ 23,371,129<br>④ 2,547.33 |
| Codex CLI | **① 200** | ⑤ 25,318,710<br>⑤ 2,567.39 |
| OpenHands | **① 200** | ⑥ 26,203,542<br>**① 1,896.29** |

</details>

#### 單人開發，指定 Skill（ponytail）

<details>
<summary>專案對話通過 198/200 · 展開全部六組</summary>

| 執行方式 | 通過 ↑ | Token ↓<br>秒數 ↓ |
| --- | ---: | ---: |
| MemoWagon | ⑤ 198 | **① 55,466,808**<br>② 3,068.88 |
| Paperclip | **① 200** | ② 83,606,402<br>③ 3,116.04 |
| Vibe Kanban | **① 200** | ③ 102,128,703<br>⑥ 4,801.28 |
| OpenHands | **① 200** | ④ 123,800,844<br>**① 2,693.26** |
| Orca | ⑤ 198 | ⑤ 129,345,871<br>④ 3,405.80 |
| Codex CLI | **① 200** | ⑥ 164,644,574<br>⑤ 3,603.29 |

</details>

<details>
<summary>分開看工作、格式、交接輪數與 Skill</summary>

**單人開發，預設**

| 執行方式 | 工作通過 ↑ | 連格式也對 ↑ | 總 Token ↓ | 秒數 ↓ | 交接輪數 | 指定 Skill |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Orca | ⑥ 197/200 | ⑥ 197/200 | **① 19,443,744** | ③ 2,167.30 | 0 | 無 |
| Vibe Kanban | **① 200/200** | **① 200/200** | ② 20,100,635 | ⑥ 3,853.84 | 0 | 無 |
| Paperclip | ⑤ 198/200 | ⑤ 198/200 | ③ 21,195,985 | ② 2,093.57 | 0 | 無 |
| MemoWagon 專案對話 | ④ 199/200 | ④ 199/200 | ④ 23,371,129 | ④ 2,547.33 | 0 | 無 |
| 原生 Codex CLI | **① 200/200** | **① 200/200** | ⑤ 25,318,710 | ⑤ 2,567.39 | 0 | 無 |
| OpenHands | **① 200/200** | **① 200/200** | ⑥ 26,203,542 | **① 1,896.29** | 0 | 無 |

**單人開發，指定 Skill**

| 執行方式 | 工作通過 ↑ | 連格式也對 ↑ | 總 Token ↓ | 秒數 ↓ | 交接輪數 | 指定 Skill |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| MemoWagon 專案對話 | ⑤ 198/200 | ⑤ 198/200 | **① 55,466,808** | ② 3,068.88 | 0 | ponytail |
| Paperclip | **① 200/200** | **① 200/200** | ② 83,606,402 | ③ 3,116.04 | 0 | ponytail |
| Vibe Kanban | **① 200/200** | **① 200/200** | ③ 102,128,703 | ⑥ 4,801.28 | 0 | ponytail |
| OpenHands | **① 200/200** | **① 200/200** | ④ 123,800,844 | **① 2,693.26** | 0 | ponytail |
| Orca | ⑤ 198/200 | ⑤ 198/200 | ⑤ 129,345,871 | ④ 3,405.80 | 0 | ponytail |
| 原生 Codex CLI | **① 200/200** | **① 200/200** | ⑥ 164,644,574 | ⑤ 3,603.29 | 0 | ponytail |

</details>

兩表均為單人開發，各組各跑一次。[角色交接的分段測試另列](benchmarks/long-context/dev200-retest.md#交接組進度)。

<details>
<summary>後續測試與跨聊天室設定</summary>

**連改 200 輪後，開新聊天室問舊規則，還能算對嗎？** 在[新版專案對話的後續測試](benchmarks/long-context/dev200-terra-adaptive.md)中，20 題都算對了。模型拿到的是先前定下的規則，沒有舊答案，也不能讀檔。上表保留原批次的 200 輪排名。

**設定改了，也記得住。** 三個聊天室分別設定、修改、查詢寄送規則。兩組專案對話都找回最新的 **4/4 項設定**，未指定的重試上限也保留為「未知」。[看六組跨聊天室實測](benchmarks/long-context/dev200-terra-cross.md)

</details>

<details>
<summary>原題、失分原因與歷次紀錄</summary>

- [怎麼測與失分原因](benchmarks/long-context/dev200-terra.md)
- [十二組排名](benchmarks/long-context/dev200-terra-ranking.csv)
- [逐輪成績](benchmarks/long-context/dev200-terra-turns.csv)
- [原題](benchmarks/long-context/dev200-prompts.csv)
- [歷次 Haiku 與分段結果](benchmarks/long-context/dev200-retest.md)
- [純文字記憶測試](benchmarks/long-context/README_ZH.md#六組-200-輪對話排名)

</details>

---

<p align="center"><a href="docs/ch/README.md">入門</a> · <a href="docs/ch/why-memowagon.md">開發故事</a> · <a href="CHANGELOG.md">更新紀錄</a> · <a href="LICENSE">MIT</a></p>

<details>
<summary>使用手冊與專案資源</summary>

- [其他 MCP 客戶端](docs/ch/mcp-clients.md)
- [CLI](docs/ch/8-cli-reference.md)
- [程式題實測](benchmarks/swebench-verified/README.md)
- [專案對話與記憶](docs/ch/18-chat.md)

</details>

換工具後，有哪條決定你還得重講？歡迎到 [Issues](https://github.com/bruce601080102/MemoWagon/issues) 留下去除敏感資訊的重現步驟。

## 技術社群

- [LINUX DO](https://linux.do/)
