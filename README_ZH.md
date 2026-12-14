<p align="center">
  <img src="docs/assets/logo.jpg" alt="ccc-mcp logo" width="120">
</p>

# ccc-mcp

[English](README.md) | **繁體中文**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

### 一句需求，一支 AI 團隊，可驗證的交付。

用 ChatGPT 開始，讓 ChatGPT、Codex、Claude Code 一起擔任分析師、設計師、開發者與審查員。每個角色共用同一份持久化的 Context，由主機執行專案自己的測試，交付前還能選用資安審查員標出風險。在本機控制台看進度、測試結果和待解決的問題。

- **從零建專案。**「做一套會員管理系統」開成一個目標（Goal），先看階段、交付物和驗收條件，再核准執行。
- **處理一個小改動。**「讓會員列表可依姓名搜尋」開成一個單次任務。角色會把一句話補成可實作、可驗收的需求，並持續更新共用 Context。
- **上線前知道還缺什麼。** 開發後由主機跑測試。選用含資安審查的工作流，團隊會檢查程式碼風險，需要處理的發現會出現在目標的問題卡上。*（問題卡屬於目前原始碼功能，詳見[發行狀態](#發行狀態)。）*

[快速開始](#快速開始) · [發行狀態](#發行狀態) · [完整文件](docs/ch/README.md)

```bash
pip install -U ccc-mcp
ccc-mcp ui
```

光用 ChatGPT 就能開始；Codex 和 Claude Code 是選用的額外選項。接著照下方[快速開始](#快速開始)連接 ChatGPT 才能真正送出需求——安裝到的是最新的 PyPI 發行版，各版本涵蓋的功能請見[發行狀態](#發行狀態)。

![本機任務頁，同時顯示拆成三個階段的會員管理系統和一個會員搜尋任務](docs/assets/readme/tasks-zh.png)

*截圖來自目前原始碼的本機控制台，使用腳本驅動的示範專案。*

## 功能總覽

| 你想做的事 | ccc-mcp 怎麼接 |
| --- | --- |
| 把大型需求從規劃做到驗收 | [目標（Goal）](#目標一個需求多個驗證過的階段)將需求拆成階段，依相依順序執行。 |
| 把一句話交給團隊 | [單次任務](#能把需求想得更完整的-ai-團隊)讓角色澄清、實作、審查，並在[會議室](#會議室)留下紀錄。 |
| 確認做完了什麼、還缺什麼 | [主機測試、Git diff 和問題卡](#主機證據與嚴格審查)記下驗收證據及待辦。 |
| 換對話或工具後接著做 | [共用 Context 與交接](#跨對話與跨-agent-接續)帶上核准計畫、證據與下一步。 |
| 回頭查看一個專案保存了什麼 | [專案記憶](#結構化共用-context)頁面顯示每個任務保存的需求、報告與測試結果，以及下一個 AI 都會讀到的共用交接內容。 |

## 實際成果

### 作者使用 ccc-mcp 完成的專案

我目前用 ccc-mcp 做出三個可用的專案，有些從零開始。其中一個，資安審查標出過一個潛在的資料外洩風險——我自己的經驗，不是獨立驗證；不代表真的發生過外洩，也不是安全保證。

### 一個匿名 Go CLI Goal 的端到端紀錄

我拿 ccc-mcp 跑完一個匿名化的 Go CLI 專案，本機的 Goal 紀錄顯示：16 個規劃階段全部完成，核准計畫版本來到第 13 版，Goal 最後狀態是 PASSED。結案紀錄顯示主機跑了 `go test` 且通過，還有一步是我自己確認結果——這是整次執行的摘要，不代表每個階段都各自留了獨立的測試證據。我也在 Windows 上實際執行過這套 CLI，確認可用；這是我的人工試用紀錄，與 Goal 的自動化測試紀錄分開。

### 三題選定的 SWE-bench Verified 案例

ChatGPT-only 模式經過多輪修復，在官方評測 harness 的本機執行中解出三題選定的 Astropy 案例。這不是全量評測結果、不是一次性成績，也不是官方排行榜的正式提交。[方法與證據](benchmarks/swebench-verified/README.md) · [12907](benchmarks/swebench-verified/12907-report.json) · [13236](benchmarks/swebench-verified/13236-report.json) · [13398](benchmarks/swebench-verified/13398-report.json)

## 為什麼需要 ccc-mcp

很多工具都能讓單一 AI agent 處理一句需求。ccc-mcp 專注的是這個過程的治理：需求被補成可核准、有版號的計畫；各階段對著 Git 基準跑、由主機執行測試；需要你決定的發現變成問題卡而不是被悄悄改掉；沒通過的檢查可以在同一次執行內觸發修復重驗；交接包能讓另一個模型帶著核准計畫、證據與下一步接手——適合 ChatGPT、Codex、Claude Code 在同一個專案上協作使用。這裡提到的問題卡與修復重驗迴圈屬於目前原始碼功能，目前發行版涵蓋的範圍請見[發行狀態](#發行狀態)。

## 結構化共用 Context

每個任務保存需求、驗收條件、原始角色報告和帶版本與核准紀錄的計畫。角色接手時會讀取同一份專案 Context，工作成果透過附來源的 patch 更新它。

目前原始碼的控制台中，專案頁的**專案記憶**分頁用三種方式呈現這份 Context：

- **查閱已保存的內容。** 唯讀顯示每個任務保存下來的需求、核准計畫、角色報告與測試結果（有保存紀錄才會出現），以及專案目的、做過的決定、架構說明，和誰在何時改過記憶的版本紀錄。頁面只顯示最近 30 個任務、最近 20 筆記憶版本與 20 筆決策——不是完整歷史，也不是這個專案曾有過的每一個任務。
- **預覽共用交接。** **看下一個 AI 會收到什麼**按鈕會預覽任何 AI 在一次對話開始時都會讀到的共用 session handoff，不等同執行中的步驟替自己組出的那份精確、依角色與任務量身打造的封包。
- **管理記憶。** 沒有任務在執行且符合可編輯條件時，可以編輯狀態、摘要與下一步，也可以新增、編輯或刪除規則與未決問題。內建規則不能編輯，也不能刪除。按下儲存會寫出新版本供下一個 AI 讀取；不能用來修改歷史紀錄或原始角色報告。

「目前原始碼」涵蓋的範圍請見[發行狀態](#發行狀態)。

SQLite 保存歷史，專案內的 `.ccc-mcp/` 提供可讀的 Markdown。交接包會標出已核准的計畫、主機測試、即時 Git 狀態及下一步。[記憶與證據](docs/ch/10-technical-reference.md#記憶與證據)

## 目標：一個需求，多個驗證過的階段

大型或需要反覆測試的工作由 ChatGPT 開成**目標（Goal）**。例如從零做會員系統，可以拆成「建立資料模型與登入」「實作會員管理」「驗證權限與上線條件」。每個 Phase 都列出交付物、相依關係與驗收條件，開工前就能看到整個需求怎麼拆。

**規劃 → 本機核准 → 逐階段執行與測試 → 整體驗證。** 程式開發目標需要寫入授權與 Git 基準。AI 依階段決定驗證方式。只需審查的階段會略過測試，子專案可指定自己的測試範圍。指定階段可交給含資安審查的團隊。[目標規劃](docs/ch/15-goal-planner.md) · [整個目標的執行方式](docs/ch/17-goal-run.md)

### 快速執行與本機工具

在任務詳情頁可隨時為尚未開始的階段選擇「智慧自動」或「快速」。原有團隊仍是預設。智慧模式會讓開發者直接處理驗收項目不超過兩項的低風險階段，其餘一般階段保留審查。快速模式讓開發者直接處理低、中風險階段。兩種模式只精簡內建的標準與經典團隊，保留高風險階段、自訂團隊與主機驗收。規劃後可一次為團隊選擇本機 AI。

**只在信任的專案啟用本機工具。** 開始執行後也可以勾選「允許 AI 為此任務準備環境、下載依賴、打包與執行測試」。這項授權只適用於本機的這個目標，從下次開發者執行生效。儲存不會中斷或自動繼續任務。Claude 開發者可以直接執行帳號有權執行的 Shell 指令，可能讀寫專案外的檔案。Codex 開發者可在工作區沙箱內連網。安裝依賴也可能執行套件所附程式。請先檢查計畫與來源。

需要 ZIP 時，在階段交付物寫明 ZIP、來源與目標平台。主機會比對產物紀錄並檢查 ZIP 結構和 CRC。還要安排實際安裝與離線測試，才能證明內容完整可用。

### 階段停下來時

測試或審查有問題時，交付協調者能在預算內安排修正。目前原始碼會把需要你決定的發現列成**問題卡**，可以補上做法、交給團隊處理，或把可延後的項目放進該專案的「待解決問題」。[階段與修復](docs/ch/16-phase-runner.md)

![會員管理系統的資安審查發現，以問題卡顯示需要補強的權限測試與可選的後續處理](docs/assets/readme/goal-zh.png)

## 跨對話與跨 Agent 接續

開一個新的 ChatGPT 對話即可透過 MCP 讀回已保存的工作。要交給另一個工具，執行 `ccc-mcp task continue --target codex`，把核准計畫、現有改動與下一步一起帶過去。CLI 額度用完時也可設定備援工具。[協作與恢復](docs/ch/4-workflow.md)

### 真實的跨對話測試

Claude Code 先完成 `slugify`。使用者把交接 Prompt 帶到新的 Codex 對話，Codex 在同一個 repo 完成 `count_words` 並保留既有改動。使用者在本機執行 pytest，結果為 **2 passed**。

## 主機證據與嚴格審查

- **測試與改動。** 成果保留主機執行的測試結果和 Git diff，方便確認實際跑過什麼、改了哪裡。
- **資安審查。** 含 SEC 角色的工作流可在交付前檢視身分驗證、權限等風險，附證據的發現可以退回修正，或由操作者決定後續處理。審查範圍依工作流和專案設定而定。[內建工作流](docs/ch/14-ai-team-and-roles.md)

## 快速開始

1. **安裝並開啟控制台。**

   ```bash
   pip install -U ccc-mcp
   ccc-mcp ui
   ```

2. **加入專案。** 從「專案」頁建立專案或加入現有資料夾，需要執行修改與主機測試時再啟用寫入。[專案設定指南](docs/ch/3-first-project.md)
3. **連接 ChatGPT（兩邊都要設定）。** [連接指南](docs/ch/2-connect-chatgpt.md)
   1. 在 [OpenAI Platform](https://platform.openai.com/settings/organization/tunnels) 建立 Tunnel，複製 `tunnel_...` ID，並準備一把 [runtime API key](https://platform.openai.com/settings/organization/api-keys)。
   2. 到控制台「設定」（頁首的「我該從哪裡開始？」會帶你到這一步）貼上這兩個，按「連線」。執行 `ccc-mcp ui` 的終端機要保持開著。
   3. 到 [ChatGPT Plugins](https://chatgpt.com/plugins) 新增 custom MCP server，名稱填 `ccc-mcp`：Connection 選 **Tunnel**，選同一個 ID，驗證方式選無驗證，建立後安裝。
   4. 開一個**新對話**，用 `@ccc-mcp` 選用它。
4. **派一件事。** 在已連線的 ChatGPT 說「替會員列表加姓名搜尋，只搜尋目前可見的會員」，再到「任務」頁看結果。要執行多階段目標，先在本機核准計畫。

可先用 `chatgpt-only` profile。需要原生執行角色時，在「設定」安裝並登入 Codex 或 Claude Code，也可執行 `ccc-mcp setup all`。ChatGPT、Tunnel runtime key 及選用 CLI 各自適用其服務的方案與使用限制。[安裝與登入](docs/ch/1-install-and-sign-in.md)

## 能把需求想得更完整的 AI 團隊

收到「讓會員列表可依姓名搜尋」這類短需求時，ChatGPT 可開成專案內的**單次任務**。分析師把需求補成具體行為與驗收條件，例如部分比對、空查詢、搜尋範圍。開發者依此實作，審查員檢查結果。

工作流可自訂角色、順序、AI 工具與審查關卡。[AI 團隊與角色](docs/ch/14-ai-team-and-roles.md)

### 一次已記錄的執行

在 `hello-demo` 上，「把加總函式做成服務」經過分析、設計、審查與規格撰寫，產出包含 API 契約、18 條需求與 12 個待確認問題的 `SPEC.md`。這次執行的交付物是規格。

## 對話：直接請 Codex 或 Claude Code 做事

*目前原始碼。* 想直接看程式、改文字或用附件討論，可在「對話」分頁選 Codex 或 Claude Code。對話可使用 Skills 與本機 MCP，改檔也會更新共用 Context。要走多角色審查和主機驗收時，使用任務流程。[對話分頁](docs/ch/18-chat.md)

## 內建 AI 助手：沒有 Codex 或 Claude Code 時

*目前原始碼。* 「設定」可以安裝一個由 ccc-mcp 自己執行的 AI 助手，底層是 GitHub Copilot SDK。可以接 GitHub Copilot 的模型，或任何你有網址和金鑰的模型（Ollama、LM Studio、OpenAI、Anthropic、Azure OpenAI）。金鑰存進作業系統的安全儲存區，讀取、寫入、終端、網路、Git 等每一類動作都能各自設成詢問、允許或拒絕。它會出現在「對話」裡，顯示為 Copilot SDK，與 Codex、Claude Code 並列。[內建 AI 助手指南](docs/ch/20-built-in-agent.md)

## 帶得走的個人化 harness

*目前原始碼。* 從「設定」匯出 Skills、MCP 設定和團隊範本，再到另一台電腦匯入。專案資料、登入資訊與金鑰不在匯出範圍。[設定指南](docs/ch/5-configuration.md)

## Skills 與本機 MCP 伺服器

透過 `ccc-mcp skill install` 把 `SKILL.md` 提供給角色。目前原始碼也能從控制台搜尋安裝 Skills、指定由本機 CLI 代 ChatGPT 執行，或啟用 Codebase Memory 等本機 MCP 工具。[Skills 與 MCP 指南](docs/ch/6-skills.md)

## 會議室

打開任務即可看每個角色的回覆、走到哪一步，以及卡在哪裡。你可以暫停、補指示，或請指定角色重做，再接續後面的步驟。

![單次任務的會議室，顯示角色順序、使用者的需求與分析師的回覆](docs/assets/readme/chat-zh.png)

## Web 控制台

執行 `ccc-mcp ui`，從「任務」頁追蹤多階段目標、單次任務和待解決問題，從「專案」頁設定團隊、權限與測試，並在[專案記憶](#結構化共用-context)分頁讀取或編輯共用 Context。終端機操作同一份專案資料。[CLI 參考](docs/ch/8-cli-reference.md)

「設定」是一頁分成四段：ChatGPT、這台電腦上的 AI 工具、選用的內建 AI 助手、備份。頁首的「我該從哪裡開始？」會帶第一次使用的人到對的段落，並標出哪幾段已經設定好。[設定頁指南](docs/ch/19-settings-page.md)

![設定頁：新手引導、跳轉列與 ChatGPT 連線段落](docs/assets/readme/settings-zh.png)

## 發行狀態

| 版本 | 內容 |
| --- | --- |
| [PyPI 0.5.0](https://pypi.org/project/ccc-mcp/0.5.0/) | 多角色工作流、會議室、共用 Context、交接、主機測試，以及目標的規劃與分階段執行。 |
| 目前原始碼 | 另有直接對話、問題卡與延後處理、測試自動修正、中途換工具、Skills 與 MCP 控制台、專案記憶 UI、harness 匯入匯出、CLI 更新檢查、內建 AI 助手及有引導的設定頁。從 clone 執行 `pip install -e .`。 |

## 安全邊界

在本機啟用寫入後，ccc-mcp 才能依授權修改專案並執行設定的測試。Codex 使用其設定的 sandbox。Claude Code 的工具限制不等同作業系統隔離。[可靠性與安全邊界](docs/ch/7-reliability-and-security.md)

## 文件

[繁體中文文件目錄](docs/ch/README.md) · [English documentation](docs/en/README.md)

## 未來規劃

讓單次任務也能透過獨立入口跑完整工作流，並持續發布更多像上面 Go CLI 案例一樣可查核的匿名化端到端目標執行紀錄，涵蓋不同類型的專案。

## 開發

需要 Python 3.11 以上。真實 Agent 測試為選用，需先安裝並登入各自的 CLI。[測試與安裝說明](docs/ch/1-install-and-sign-in.md)

```bash
python3.11 -m pytest -q
python3.11 -m pytest -q -m "not integration and not real_agents"
```

## 發版

由操作者從 `main` 手動啟動 **Release**，在表單填入版號（不含 `v`）。工作流通過測試和套件檢查後才建立 tag 並發布到 GitHub Releases 與 PyPI。
