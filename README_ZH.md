<p align="center">
  <img src="docs/assets/logo.jpg" alt="ccc-mcp logo" width="120">
</p>

# ccc-mcp

[English](README.md) | **繁體中文**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

### 一句需求，交給一支 AI 開發團隊。

用 ChatGPT 開任務，讓分析師、設計師、開發者和審查員接力。在本機控制台看進度、測試結果和待解決的問題。角色可由 ChatGPT、Codex 或 Claude Code 擔任。

- **從零建專案。**「做一套會員管理系統」開成一個目標（Goal），先看階段、交付物和驗收條件，再核准執行。
- **處理一個小改動。**「讓會員列表可依姓名搜尋」開成一個單次任務。角色會把一句話補成可實作、可驗收的需求，並持續更新共用 Context。
- **上線前知道還缺什麼。** 開發後由主機跑測試。選用含資安審查的工作流，團隊會檢查程式碼風險，需要處理的發現會出現在目標的問題卡上。

[快速開始](#快速開始) · [發行狀態](#發行狀態) · [完整文件](docs/ch/README.md)

![本機任務頁，同時顯示拆成三個階段的會員管理系統和一個會員搜尋任務](docs/assets/readme/tasks-zh.png)

*截圖來自目前原始碼的本機控制台，使用腳本驅動的示範專案。*

## 功能總覽

| 你想做的事 | ccc-mcp 怎麼接 |
| --- | --- |
| 把大型需求從規劃做到驗收 | [目標（Goal）](#目標一個需求多個驗證過的階段)將需求拆成階段，依相依順序執行。 |
| 把一句話交給團隊 | [單次任務](#能把需求想得更完整的-ai-團隊)讓角色澄清、實作、審查，並在[會議室](#會議室)留下紀錄。 |
| 確認做完了什麼、還缺什麼 | [主機測試、Git diff 和問題卡](#主機證據與嚴格審查)記下驗收證據及待辦。 |
| 換對話或工具後接著做 | [共用 Context 與交接](#跨對話與跨-agent-接續)帶上核准計畫、證據與下一步。 |

## 快速開始

1. **安裝並開啟控制台。**

   ```bash
   pip install -U ccc-mcp
   ccc-mcp ui
   ```

2. **加入專案。** 從「專案」頁建立專案或加入現有資料夾，需要執行修改與主機測試時再啟用寫入。[專案設定指南](docs/ch/3-first-project.md)
3. **連接 ChatGPT。** 在 OpenAI Platform 建立 Tunnel，然後到控制台「設定」連接。[連接指南](docs/ch/2-connect-chatgpt.md)
4. **派一件事。** 在已連線的 ChatGPT 說「替會員列表加姓名搜尋，只搜尋目前可見的會員」，再到「任務」頁看結果。要執行多階段目標，先在本機核准計畫。

可先用 `chatgpt-only` profile。需要原生執行角色時，在「設定」安裝並登入 Codex 或 Claude Code，也可執行 `ccc-mcp setup all`。ChatGPT、Tunnel runtime key 及選用 CLI 各自適用其服務的方案與使用限制。[安裝與登入](docs/ch/1-install-and-sign-in.md)

## 結構化共用 Context

每個任務保存需求、驗收條件、原始角色報告和帶版本與核准紀錄的計畫。角色接手時會讀取同一份專案 Context，工作成果透過附來源的 patch 更新它。

SQLite 保存歷史，專案內的 `.ccc-mcp/` 提供可讀的 Markdown。交接包會標出已核准的計畫、主機測試、即時 Git 狀態及下一步。[記憶與證據](docs/ch/10-technical-reference.md#記憶與證據)

## 能把需求想得更完整的 AI 團隊

收到「讓會員列表可依姓名搜尋」這類短需求時，ChatGPT 可開成專案內的**單次任務**。分析師把需求補成具體行為與驗收條件，例如部分比對、空查詢、搜尋範圍。開發者依此實作，審查員檢查結果。選用 **Meeting Mode** 時，開發者能先向分析師提問，關鍵選擇再交給你。

工作流可自訂角色、順序、AI 工具與審查關卡。[AI 團隊與角色](docs/ch/14-ai-team-and-roles.md) · [Meeting Mode](docs/ch/13-meeting-mode-walkthrough.md)

### 一次已記錄的執行

在 `hello-demo` 上，「把加總函式做成服務」經過分析、設計、審查與規格撰寫，產出包含 API 契約、18 條需求與 12 個待確認問題的 `SPEC.md`。這次執行的交付物是規格。

## 目標：一個需求，多個驗證過的階段

大型或需要反覆測試的工作由 ChatGPT 開成**目標（Goal）**。例如從零做會員系統，可以拆成「建立資料模型與登入」「實作會員管理」「驗證權限與上線條件」。每個 Phase 都列出交付物、相依關係與驗收條件，開工前就能看到整個需求怎麼拆。

**規劃 → 本機核准 → 逐階段執行與測試 → 整體驗證。** 程式開發目標需要寫入授權、Git 基準與專案測試指令。指定階段可交給含資安審查的團隊。[目標規劃](docs/ch/15-goal-planner.md) · [整個目標的執行方式](docs/ch/17-goal-run.md)

### 階段停下來時

測試或審查有問題時，交付協調者能在預算內安排修正。目前原始碼會把需要你決定的發現列成**問題卡**，可以補上做法、交給團隊處理，或把可延後的項目放進該專案的「待解決問題」。[階段與修復](docs/ch/16-phase-runner.md)

![會員管理系統的資安審查發現，以問題卡顯示需要補強的權限測試與可選的後續處理](docs/assets/readme/goal-zh.png)

## 對話：直接請 Codex 或 Claude Code 做事

*目前原始碼。* 想直接看程式、改文字或用附件討論，可在「對話」分頁選 Codex 或 Claude Code。對話可使用 Skills 與本機 MCP，改檔也會更新共用 Context。要走多角色審查和主機驗收時，使用任務流程。[對話分頁](docs/ch/18-chat.md)

## 帶得走的個人化 harness

*目前原始碼。* 從「設定」匯出 Skills、MCP 設定和團隊範本，再到另一台電腦匯入。專案資料、登入資訊與金鑰不在匯出範圍。[設定指南](docs/ch/5-configuration.md)

## Skills 與本機 MCP 伺服器

透過 `ccc-mcp skill install` 把 `SKILL.md` 提供給角色。目前原始碼也能從控制台搜尋安裝 Skills、指定由本機 CLI 代 ChatGPT 執行，或啟用 Codebase Memory 等本機 MCP 工具。[Skills 與 MCP 指南](docs/ch/6-skills.md)

## 會議室

打開任務即可看每個角色的回覆、走到哪一步，以及卡在哪裡。你可以暫停、補指示，或請指定角色重做，再接續後面的步驟。

![單次任務的會議室，顯示角色順序、使用者的需求與分析師的回覆](docs/assets/readme/chat-zh.png)

## 主機證據與嚴格審查

- **測試與改動。** 成果保留主機執行的測試結果和 Git diff，方便確認實際跑過什麼、改了哪裡。
- **資安審查。** 含 SEC 角色的工作流可在交付前檢視身分驗證、權限等風險，附證據的發現可以退回修正，或由操作者決定後續處理。審查範圍依工作流和專案設定而定。[內建工作流](docs/ch/14-ai-team-and-roles.md)

## 跨對話與跨 Agent 接續

開一個新的 ChatGPT 對話即可透過 MCP 讀回已保存的工作。要交給另一個工具，執行 `ccc-mcp task continue --target codex`，把核准計畫、現有改動與下一步一起帶過去。CLI 額度用完時也可設定備援工具。[協作與恢復](docs/ch/4-workflow.md)

### 真實的跨對話測試

Claude Code 先完成 `slugify`。使用者把交接 Prompt 帶到新的 Codex 對話，Codex 在同一個 repo 完成 `count_words` 並保留既有改動。使用者在本機執行 pytest，結果為 **2 passed**。

## Web 控制台

執行 `ccc-mcp ui`，從「任務」頁追蹤多階段目標、單次任務和待解決問題，從「專案」頁設定團隊、權限與測試。終端機操作同一份專案資料。[CLI 參考](docs/ch/8-cli-reference.md)

## 發行狀態

| 版本 | 內容 |
| --- | --- |
| [PyPI 0.5.0](https://pypi.org/project/ccc-mcp/0.5.0/) | 多角色工作流、會議室、共用 Context、交接、主機測試，以及目標的規劃與分階段執行。 |
| 目前原始碼 | 另有直接對話、問題卡與延後處理、測試自動修正、中途換工具、Skills 與 MCP 控制台及 harness 匯入匯出。從 clone 執行 `pip install -e .`。 |

## 實際成果：三題選定的 SWE-bench Verified 案例

ChatGPT-only 模式經過多輪修復，在官方評測 harness 的本機執行中解出三題選定的 Astropy 案例。[方法與證據](benchmarks/swebench-verified/README.md) · [12907](benchmarks/swebench-verified/12907-report.json) · [13236](benchmarks/swebench-verified/13236-report.json) · [13398](benchmarks/swebench-verified/13398-report.json)

## 安全邊界

在本機啟用寫入後，ccc-mcp 才能依授權修改專案並執行設定的測試。Codex 使用其設定的 sandbox。Claude Code 的工具限制不等同作業系統隔離。[可靠性與安全邊界](docs/ch/7-reliability-and-security.md)

## 文件

[繁體中文文件目錄](docs/ch/README.md) · [English documentation](docs/en/README.md)

## 未來規劃

讓單次任務也能透過獨立入口跑完整工作流，並留下一份使用真實模型的端到端目標執行紀錄。

## 開發

需要 Python 3.11 以上。真實 Agent 測試為選用，需先安裝並登入各自的 CLI。[測試與安裝說明](docs/ch/1-install-and-sign-in.md)

```bash
python3.11 -m pytest -q
python3.11 -m pytest -q -m "not integration and not real_agents"
```

## 發版

由操作者從 `main` 手動啟動 **Release**，在表單填入版號（不含 `v`）。工作流通過測試和套件檢查後才建立 tag 並發布到 GitHub Releases 與 PyPI。
