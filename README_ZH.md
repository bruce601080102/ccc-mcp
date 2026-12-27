![ccc-mcp 月夜列車。攝影師對準列車，乘客提著行李等車。](docs/assets/readme/express.png)

<h1 align="center">換工具，也能接著做</h1>

<p align="center"><strong>ccc-mcp 記得專案決定，交付有據可查。</strong><br>
本機協作 · 測試 · 資安 · 美感 · 體驗檢查</p>
<p align="center"><a href="README.md">English</a> · <a href="#快速開始">快速開始</a> · <a href="benchmarks/long-context/README_ZH.md">實測</a> · <a href="#web-控制台">架構圖</a> · <a href="docs/ch/README.md">手冊</a></p>

昨天用 **Claude Code** 定下退票規則，今天換 **Codex** 改程式。打開同一個專案，對話會帶入相關決定。你能查看它參考了哪些紀錄、改了哪些檔案、測試有沒有過。

可以只用一個工具。也能透過內建助手使用 **GitHub Copilot**，或從 **ChatGPT** 連回專案。

## 快速開始

準備好 [Python 3.11 以上](https://www.python.org/downloads/) 和 [Git](https://git-scm.com/downloads/)，在 Python 虛擬環境裡執行兩行指令。

```bash
python -m pip install -U ccc-mcp
ccc-mcp ui
```

<details>
<summary>安裝步驟（macOS、Linux、Windows）</summary>

**macOS / Linux**

```bash
python3 -m venv ~/.venvs/ccc-mcp
source ~/.venvs/ccc-mcp/bin/activate
python -m pip install -U ccc-mcp
ccc-mcp ui
```

**Windows PowerShell**

```powershell
py -3 -m venv "$HOME\ccc-env"
& "$HOME\ccc-env\Scripts\python.exe" -m pip install -U ccc-mcp
& "$HOME\ccc-env\Scripts\ccc-mcp.exe" ui
```

之後在 macOS 或 Linux 先執行上面的 `source` 再執行 `ccc-mcp ui`，Windows 只要最後一行。

</details>

保留終端機，打開它印出的完整網址。在本機控制台的「設定」登入 [Codex 或 Claude Code](docs/ch/1-install-and-sign-in.md)，或連上 [GitHub Copilot](docs/ch/20-built-in-agent.md)。選一個信任的測試資料夾建立專案，確認寫入權限後，打開「對話」。

試著在同一個對話分兩次送出這個例子。

> 退票原本扣 17 元，今天起改扣 23 元。不足的部分歸零。先記住，不要改檔案。

> 票價 70 元和 19 元各能退多少？請列出計算。

你應該會得到 **47 元、0 元**。[看看隔了 200 輪還記不記得](benchmarks/long-context/README_ZH.md)。

<details>
<summary>怎麼試最新版？AI 能存取哪些檔案？</summary>

上面的指令安裝 PyPI 發行版。要試用本頁展示的最新功能，請在下載的原始碼目錄執行 `python -m pip install -e .`，再啟動 `ccc-mcp ui`。

只替信任的資料夾啟用寫入。本機 AI 工具可以執行指令，權限可能涵蓋專案以外的檔案。模型服務會收到處理工作所需的內容，用量依你的帳號計算。[權限與資料](docs/ch/7-reliability-and-security.md)

</details>

## Web 控制台

同一個訂票專案，今天要做的事不同，選的模式也不同。

| 你想做什麼 | 用哪一種 | 拿什麼驗收 |
| --- | --- | --- |
| 把退票手續費改成 23 元 | [專案對話](docs/ch/18-chat.md) | 看實際改動，試兩個票價 |
| 把退票功能做周全 | [單次任務](docs/ch/14-ai-team-and-roles.md) | 分工實作和審查，測低票價、重複送出與失敗還原 |
| 做一套能訂票、領票、退票的網站 | [分階段任務（Goal）](docs/ch/15-goal-planner.md) | 先核准計畫，逐段完成，最後走完旅客的整套流程 |

用「智慧判斷」時，控制台在本機建議做法，這一步不消耗模型額度。要把討論轉成任務，確認提案就能帶著原來的需求繼續。[看完整流程](docs/ch/4-workflow.md)

[![架構圖。從本機控制台或 MCP 提出需求，依工作選擇三種模式，共用專案記憶與工具，再驗收交付。](docs/assets/readme/architecture-zh.svg)](docs/assets/readme/architecture-zh.svg)

## 聊久了，還記得哪一版規則有效嗎？

我們把改過的規則穿插在 200 輪對話裡，在第 10、50、100、200 輪追問。原生 Claude Code 和專案對話最後都答對 16 項。這一組裡，專案對話的總用量少了 **58.3%**，合計少等 **7.38 秒**。

[![每輪用量折線圖。原生共 3,013,130 Token，專案對話共 1,255,411。](docs/assets/readme/context-zh.svg)](benchmarks/long-context/README_ZH.md)

這組純文字對話有 196 輪只要求回覆 OK。寫程式又如何？我們把同一題分成 6、706 和 2,156 筆紀錄，交給十二種方式實作。36 份程式中，35 份通過 34 項驗算，另一份在進位方式上和驗算規則不同。原生在 6 和 2,156 筆最省 Token，專案對話在 706 筆最省。最長的一組還出現了**算對金額，卻引錯紀錄**的情況。

[六組對話排名](benchmarks/long-context/README_ZH.md#六組-200-輪對話排名) · [十二組長短對照與成品](benchmarks/long-context/README_ZH.md) · [200 輪逐次用量](benchmarks/long-context/dialogue-200.csv) · [開發故事與短片](docs/ch/why-ccc-mcp.md)

## 一條鐵道，六種設計

把復古旅行海報做成訂票網站。切換班次，湖面從月夜變成夕照。選好人數，領一張紀念車票。

把[同一份需求](docs/assets/rail/brief.txt)分別交給原生 Claude Code、專案對話和分階段任務（Goal），思考等級都選 medium。橫著看同一模型的三種做法，點圖可放大。

**上排** Opus 5.5 選夕照班，四人同行。**下排** Haiku 5.5 選月夜班，一人出發。

| 原生<br>Claude Code | ccc-mcp<br>專案對話 | ccc-mcp<br>Goal |
|:---:|:---:|:---:|
| **Opus 5.5**<br>[![原生 Claude Code · Opus 5.5](docs/assets/rail/opus-native-sunset.webp)](docs/assets/rail/opus-native-sunset.webp) | **Opus 5.5**<br>[![ccc-mcp 專案對話 · Opus 5.5](docs/assets/rail/opus-ccc-sunset.webp)](docs/assets/rail/opus-ccc-sunset.webp) | **Opus 5.5**<br>[![ccc-mcp Goal · Opus 5.5](docs/assets/rail/opus-goal-sunset.webp)](docs/assets/rail/opus-goal-sunset.webp) |
| **Haiku 5.5**<br>[![原生 Claude Code · Haiku 5.5](docs/assets/rail/haiku-native.webp)](docs/assets/rail/haiku-native.webp) | **Haiku 5.5**<br>[![ccc-mcp 專案對話 · Haiku 5.5](docs/assets/rail/haiku-ccc.webp)](docs/assets/rail/haiku-ccc.webp) | **Haiku 5.5**<br>[![ccc-mcp Goal · Haiku 5.5](docs/assets/rail/haiku-goal.webp)](docs/assets/rail/haiku-goal.webp) |

[下載六份網站，自己選班次、領車票](docs/assets/rail/rail.zip) · [手機畫面與實測紀錄](docs/assets/rail/README.md)

## 交付前，四個角度看同一張票

<img src="docs/assets/readme/engineer.png" width="64" align="left" alt="">

**工程師跑測試**<br>
把夕照班從一位改成四位，票價應該從 520 元變成 2,080 元。設定專案測試後，控制台會留下實際指令、結果和改動差異。

<br clear="left">

<img src="docs/assets/readme/guard.png" width="64" align="left" alt="">

**站務員做資安審查**<br>
訂票資料會不會出現在紀錄裡？分階段任務可加做唯讀資安審查，檢視這次改動、列出風險與分數。勾選要處理的項目，就能建立修正目標。

<br clear="left">

<img src="docs/assets/readme/photographer.png" width="64" align="left" alt="">

**攝影師看美感**<br>
先看到列車，還是先看到票價？在專案對話的成品旁按「評審這份作品」，用六邊圖看視覺焦點、資訊清楚度與設計細節，再[疊圖比較兩版](docs/assets/readme/review-zh.png)。

<br clear="left">

<img src="docs/assets/readme/passenger.png" width="64" align="left" alt="">

**乘客當體驗師**<br>
第一次來的人，用手機領得到票嗎？任務交付前，體驗師拿著原始需求，在電腦和手機寬度實際操作。卡住時，會留下截圖、重現步驟和下一步。

<br clear="left">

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

## 換台電腦，也帶走整套設定

在[技能與 MCP](docs/ch/6-skills.md)選一次要共用的 Skill，或把 VS Code 的 Copilot 提示檔轉成技能。[內建助手](docs/ch/20-built-in-agent.md)也能匯入 VS Code Copilot JSON 裡的自訂模型群組。

到[設定 → 備份](docs/ch/5-configuration.md#個人化-harness匯出與匯入)，把技能、MCP 設定和團隊範本打包成一份 ZIP。到另一台電腦預覽、匯入，再接上當地的帳號和工具。

也可以透過 MCP 從 [ChatGPT](docs/ch/2-connect-chatgpt.md) 或[其他客戶端](docs/ch/mcp-clients.md)接手同一個專案。

## 一家暗房，七份委託

從選課網站、暗房遊戲到經營簡報，我們把同一組委託交給四種工作方式。112 份交付中，**ccc-mcp 的 28 份都通過了各題的指定檢查**。

[看成品與四方實測](docs/assets/field-test/RESULTS_ZH.md) · [下載暗房遊戲](docs/assets/field-test/darkroom.zip) · [開發故事與短片](docs/ch/why-ccc-mcp.md)

---

[使用手冊](docs/ch/README.md) · [其他 MCP 客戶端](docs/ch/mcp-clients.md) · [CLI](docs/ch/8-cli-reference.md) · [程式題實測](benchmarks/swebench-verified/README.md) · [更新紀錄](CHANGELOG.md) · [MIT 授權](LICENSE)
