![MemoWagon 月夜列車。攝影師對準列車，乘客提著行李等車。](docs/assets/readme/express.png)

<h1 align="center">換 AI，不用從頭講</h1>

<p align="center">MemoWagon 是本機的 AI 開發工作台。<br>換聊天室、換模型，都能找回專案決定。<br>單次任務讓多個角色分工開發、審查與測試。<br><strong>Goal</strong> 先擬計畫，再分階段實作、整體驗收。</p>

<p align="center"><strong>少用 37.8% Token · 少等 11.7%</strong><br><a href="#開發實測">專案對話 vs. 原生 Claude Code</a><br>同一套計費功能，兩邊都通過 34 項檢查。</p>

<p align="center"><a href="#快速開始">安裝</a> · <a href="#跨聊天室實測">跨 AI 實測</a> · <a href="#web-控制台">三種模式</a> · <a href="docs/ch/README.md">手冊</a> · <a href="README.md">English</a></p>

**如果 Claude 改了出貨日，Codex 會知道嗎？**

在同一個專案開三次新對話，試試這三句。

> **Codex**　每箱裝得下 17 件，要預留 2 件的空間。週末不出貨。<br>
> **Claude**　改成週六也出貨，週日照常休息。<br>
> **Codex**　週六寄 46 件，至少要幾箱？

**週六能寄，至少 4 箱。** 每箱實裝 15 件，前三箱裝完還剩 1 件。回答上方會列出這次用到的專案紀錄。

## 快速開始

準備好 [Python 3.11 以上](https://www.python.org/downloads/) 和 [Git](https://git-scm.com/downloads/)，在虛擬環境執行兩行指令。

```bash
pip install -U memowagon
memowagon ui
```

打開終端機顯示的網址，在「設定」登入 [Codex 或 Claude Code](docs/ch/1-install-and-sign-in.md)。加入信任的專案資料夾，選「對話」就能開始。只有一個 AI 也能試上面的例子。

<details>
<summary>安裝步驟（macOS、Linux、Windows）</summary>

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

</details>

<details>
<summary>怎麼更新 MemoWagon？AI 能存取哪些檔案？</summary>

在原本的虛擬環境執行 `pip install -U memowagon`，再重新啟動控制台。MemoWagon 會沿用原有的專案資料和紀錄。

只替信任的資料夾啟用寫入。本機 AI 工具可以執行指令，權限可能涵蓋專案以外的檔案。模型服務會收到處理工作所需的內容，用量依你的帳號計算。[權限與資料](docs/ch/7-reliability-and-security.md)

</details>

**1.1.0 新功能**　[沿用 VS Code 的 Copilot](docs/ch/20-built-in-agent.md#沿用-vs-code-的-copilot)，在 MemoWagon 選模型、查看剩餘額度。模型請求由 VS Code 送出。[看更新說明](docs/releases/1.1.0.md)

## 跨聊天室實測

**同一個專案，三個全新聊天室，切換兩次 AI。** 出貨和月報共 9 項檢查，包含兩次規則更正。六種做法裡，只有 MemoWagon 在兩個方向都答對 **9/9**。

| 執行方式 | 換回 Codex | 換回 Claude |
| --- | ---: | ---: |
| **MemoWagon** | **9/9** | **9/9** |
| 原生工具 | 0/9 | 6/9 |
| Orca | 0/9 | 7/9 |
| Vibe Kanban | 0/9 | 7/9 |
| Paperclip | 0/9 | 7/9 |
| OpenHands | 0/9 | 6/9 |

每個方向各跑一次。表中測試有明確要求記住規則。開頭的口語例子是簡寫，另有[同一 AI 穿插閒聊的測試紀錄](benchmarks/long-context/diagnostic-rooms.csv)。

<p align="center"><a href="docs/assets/readme/memowagon-memory.zip?raw=true"><img src="docs/assets/readme/memory-report-zh.svg" alt="下載跨聊天室實測報告 · 20 組比較，120 個聊天室 · ZIP" width="348"></a></p>

<details>
<summary>查看測試條件與逐筆回答</summary>

Codex Terra 和 Claude Haiku 5.5 都開啟內建記憶，換聊天室後立即提問。0/9 代表九項都回答「未知」。Paperclip 使用本機設定，未接外部記憶服務。

下載後解壓縮，打開 `report.html` 即可離線比較。原始數據也收在同一份 ZIP。

- [測法與記憶設定](benchmarks/long-context/fresh-memory.md)
- [20 組正確性、Token 與速度排名](benchmarks/long-context/fresh-memory-ranking-20.csv)
- [Codex 接回的回答](benchmarks/long-context/fresh-memory-reverse-turns.csv)
- [Claude 接回的回答](benchmarks/long-context/fresh-memory-turns.csv)

</details>

## Web 控制台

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
<summary>試試看，換聊天室後算退票金額</summary>

**自己試一次。** 在同一個專案選「專案對話」，每一行都按「新對話」再送出。只有一個工具也能試。若兩家都已登入，第二次換另一個工具，第三次換回來。

1. 「退票手續費是 17 元。票價不夠扣就退 0 元。先記住，不要改檔案。」
2. 「退票手續費改成 23 元，其他退票規則照舊。不要改檔案。」
3. 「依照最新退票規則，70 元和 19 元的車票各能退多少？請列出計算。」

預期是 **47 元、0 元**。看看回答上方帶入了哪些專案紀錄，再核對它有沒有沿用舊的 17 元。

</details>

<details>
<summary>沿用 VS Code、Copilot、Skill 和地端模型</summary>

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

### 單人開發

專案對話比原生 Claude Code 少用 **37.8% Token**，少等 **11.7%**。逐次比，8 次都更省，6 次更快。

| # | 執行方式 | Token ↓ | 秒 ↓ |
| ---: | --- | ---: | ---: |
| 1 | MemoWagon 專案對話 | **225,654** | **54.59** |
| 2 | 原生 Claude Code | 363,061 | 61.83 |
| 3 | Orca | 444,899 | 84.00 |
| 4 | Paperclip | 464,532 | 68.60 |
| 5 | OpenHands | 464,650 | 76.11 |
| 6 | Vibe Kanban | 622,310 | 78.71 |

### 角色交接

單次任務比交接組最快的競品 Paperclip 少用 **33.1% Token**，少等 **5.1%**。與四家競品逐題比，16 次都更省，13 次省到 30%，12 次更快。

| # | 執行方式 | Token ↓ | 秒 ↓ |
| ---: | --- | ---: | ---: |
| 1 | MemoWagon 單次任務 | **608,250** | **204.77** |
| 2 | Paperclip | 909,649 | 215.86 |
| 3 | MemoWagon Goal | 1,008,385 | 312.30 |
| 4 | OpenHands | 1,140,516 | 273.05 |
| 5 | Vibe Kanban | 1,205,275 | 233.55 |
| 6 | Orca | 1,633,806 | 285.25 |

Claude Haiku 5.5，6 筆和 706 筆兩種輸入，各跑預設和指定 ponytail Skill，表中加總四種條件。

<p align="center"><a href="docs/assets/readme/memowagon-code.zip?raw=true"><img src="docs/assets/readme/code-report-zh.svg" alt="下載開發排名與程式 · 24 組比較，56 份程式 · ZIP" width="348"></a></p>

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

- [角色交接紀錄](benchmarks/long-context/matrix24/links.csv)
- [各角色的 Skill 紀錄](benchmarks/long-context/matrix24/steps.csv)
- [新版專案對話用量與 Skill 紀錄](benchmarks/long-context/chat-efficiency/runs.csv)
- [逐題排名與計時方式](benchmarks/long-context/chat-efficiency/README.md)

</details>

### 連續開發 200 輪

用 GPT-6.1 Terra（low）接力改同一支 Python 報表程式。每組各跑一次，包含寫函式、查詢、整合、補測試和 20 題不能讀檔的規則回想。

**工作通過**看功能與結果。**連格式也對**表示程式能直接接收答案。假設規格只收整數毫秒，`0.888 秒` 算對時間，`888` 兩欄都過。各欄獨立排名，同分並列。

這批測試中，每組通過的工作也都符合格式。下表以通過輪數（滿分 200）同時表示兩項成績。MemoWagon 使用專案對話。

#### 單人開發，預設

| 執行方式 | 通過 ↑ | Token ↓<br>秒數 ↓ |
| --- | ---: | ---: |
| Orca | ⑥ 197 | **① 19,443,744**<br>③ 2,167.30 |
| Vibe Kanban | **① 200** | ② 20,100,635<br>⑥ 3,853.84 |
| Paperclip | ⑤ 198 | ③ 21,195,985<br>② 2,093.57 |
| MemoWagon | ④ 199 | ④ 23,371,129<br>④ 2,547.33 |
| Codex CLI | **① 200** | ⑤ 25,318,710<br>⑤ 2,567.39 |
| OpenHands | **① 200** | ⑥ 26,203,542<br>**① 1,896.29** |

#### 單人開發，指定 Skill（ponytail）

| 執行方式 | 通過 ↑ | Token ↓<br>秒數 ↓ |
| --- | ---: | ---: |
| MemoWagon | ⑤ 198 | **① 55,466,808**<br>② 3,068.88 |
| Paperclip | **① 200** | ② 83,606,402<br>③ 3,116.04 |
| Vibe Kanban | **① 200** | ③ 102,128,703<br>⑥ 4,801.28 |
| OpenHands | **① 200** | ④ 123,800,844<br>**① 2,693.26** |
| Orca | ⑤ 198 | ⑤ 129,345,871<br>④ 3,405.80 |
| Codex CLI | **① 200** | ⑥ 164,644,574<br>⑤ 3,603.29 |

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
<summary>查看 200 輪原題、完整數據與歷次測試</summary>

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

- [使用手冊](docs/ch/README.md)
- [其他 MCP 客戶端](docs/ch/mcp-clients.md)
- [CLI](docs/ch/8-cli-reference.md)
- [程式題實測](benchmarks/swebench-verified/README.md)
- [更新紀錄](CHANGELOG.md)
- [MIT 授權](LICENSE)
- [專案對話與記憶](docs/ch/18-chat.md)

</details>
