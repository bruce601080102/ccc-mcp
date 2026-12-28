# 1. 安裝與登入

MemoWagon 有兩條設定路線，**大多數人只需要路線 A**。

在 Python 虛擬環境裡從 PyPI 安裝或更新 MemoWagon。

## 路線 A（主要）：ChatGPT-only — 不需要安裝 Codex 或 Claude Code

只需要 Git 與 Python 3.11 以上；ChatGPT-only 另外需要一個 OpenAI Platform Tunnel，見[下一步](2-connect-chatgpt.md)。

```bash
pip install -U memowagon
memowagon ui
```

接著在介面裡：

1. 建立或加入專案，授權該專案寫入。
2. 連接 ChatGPT（見[下一步](2-connect-chatgpt.md)）：在控制台輸入 Tunnel ID 與 runtime API key。
3. 在設定頁選擇 `chatgpt-only` profile。

這條路線**不需要**執行 `memowagon setup`，也不需要任何 Codex 或 Claude Code 帳號。

繼續閱讀[連接 ChatGPT](2-connect-chatgpt.md)。

PyPI 上有更新的 MemoWagon 時，主控台名稱下方會出現「有新版本」。按下去再按「更新」，然後重新執行 `memowagon ui` 就會使用新版本。有工作正在執行時不會更新。從原始碼執行的版本（`pip install -e .`）請改用 `git pull` 更新。

---

## 路線 B　使用本機 CLI

到「設定 → 本機 CLI」選擇 Codex、Claude Code 或 Gemini CLI（選用 Beta）。安裝後按「登入」，照畫面指示完成。若只使用 ChatGPT，可以略過。

**Gemini CLI** 需要 Node.js 20 以上。按「登入」後，在這台電腦的瀏覽器完成 Google 登入。若瀏覽器沒有開啟，請在終端機執行 `gemini` 完成[官方登入流程](https://geminicli.com/docs/get-started/authentication/)。若已使用 API 金鑰或 Vertex AI，請從設好環境變數的終端機啟動控制台。「已設定登入」只表示偵測到本機設定。若帳號失效，在 Gemini CLI 輸入 `/auth` 重新登入。

在「對話」選 Gemini CLI 就能交談。單次任務使用專案團隊，完整 GOAL 可分別設定規劃者及各角色。想讓智慧調配依工作選模型，請保留模型預設值。指定模型時會優先沿用。若專案的 `.gemini/settings.json` 含有可能覆寫權限的設定，請改用其他 CLI，原設定會保留。

下列為這條路線預設的 Codex SA／Claude SD/RD 組合。角色現在可互換，或全部交給 ChatGPT；模型、思考等級、用量與路徑請看 [設定指南](5-configuration.md)。

用自己電腦上的模型：[Ollama](https://ollama.com) 或 LM Studio 有在執行時，它們的模型會出現在每一個 Codex 模型選單裡，顯示為 `<名稱> · Ollama`（存成 `ollama:<名稱>` 或 `lmstudio:<名稱>`）。Codex 會改連那個伺服器，不經過 OpenAI。這類模型比線上模型慢，而且 Codex 需要至少 32k 的上下文長度，請在 Ollama 或 LM Studio 的設定裡調整。

兩個角色透過 MemoWagon 的報告與核准方案交接。ChatGPT PM 依進度決定每次派工，不依賴 Agent 彼此的聊天紀錄。

```text
ChatGPT PM → Codex SA → SA-REPORT.md
          → PM 讀取報告、提出方案
          → 使用者本機核准
          → Claude Code SD/RD（獨立 Worktree）
          → IMPLEMENTATION.md / TEST-RESULT.md
          → PM 檢查、需要時交 Codex Review
```

### 1. 安裝與登入

安裝 MemoWagon 後，選一條 `memowagon setup` 指令來安裝需要的工具並登入。

```bash
pip install -U memowagon

# 預設只準備 Codex
memowagon setup codex

# 只準備 Claude Code
memowagon setup claude

# 只準備 Gemini CLI
memowagon setup gemini

# 同時準備三個 CLI
memowagon setup all
```

若要開發目前的原始碼版本，再改用 repository 內的設定腳本：

```bash
git clone https://github.com/bruce601080102/MemoWagon.git
cd MemoWagon
source scripts/setup-real-agents.sh
```

若 Node.js／npm 不存在，`memowagon setup` 會嘗試透過 WinGet 安裝 Node.js LTS；安裝後若在同一個指令裡還找不到 npm，開新的 Git Bash 再跑一次 `memowagon setup` 即可。

以下是需要手動排錯時使用的個別安裝方式。

需要各自的官方原生 CLI 及帳戶登入。已有 VS Code Codex 擴充套件的 Windows 安裝，`memowagon setup codex`／`memowagon doctor` 可以找到其隨附的 codex.exe；版本更新後重跑一次即可重新尋找。

Codex CLI 可依 [OpenAI 官方安裝方式](https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex) 使用 npm 安裝或更新：

```bash
npm install -g @openai/codex@latest
codex --version
codex login
codex login status
```

若 Git Bash 找不到 `npm`，請先安裝 Node.js，再開新的 Git Bash。若設定腳本已顯示 `Codex found; finish login with: codex login`，代表 CLI 已存在，不必重裝，只要執行 `codex login`。

Claude Code 請依 [Anthropic 官方安裝文件](https://code.claude.com/docs/en/getting-started) 安裝。若操作終端是 Git Bash，使用 npm 版本最直接；需要 Node.js 22 以上：

```bash
npm install -g @anthropic-ai/claude-code
claude --version
claude
```

安裝後開新的 Git Bash，執行 `claude` 並依瀏覽器提示完成登入；`claude auth status --text` 可進一步確認狀態。MemoWagon 不替代兩個 CLI 各自的登入或模型使用權限；Tunnel runtime key 用途是連接 Tunnel。

不想使用 npm 時，也可在 Windows PowerShell 或 Git Bash 呼叫 Windows 的 WinGet 作為備選：

```bash
winget.exe install --id Anthropic.ClaudeCode --exact --source winget
```

若 WinGet 顯示已安裝，但 Git Bash 回報 `claude: command not found`，不必自己修 PATH——直接執行 `memowagon setup claude` 或 `memowagon doctor`，它們會自己找到 WinGet 裝的 Claude 套件目錄，不依賴目前終端的 PATH。

若同時啟用了 Conda，npm 產生的 Git Bash `claude` shell shim 可能誤用 Anaconda 的 `cygpath`，形成 `anaconda3/Library/c/Users/...` 之類的錯誤路徑。`memowagon setup claude` 會優先解析 npm 套件內真正的 `claude.exe`，繞過該 shim；重新執行一次即可，不必重裝套件。

### 2. 在 Git Bash 重啟 Tunnel

先在原本連線的終端按 Ctrl+C。接著於專案根目錄執行：

```bash
memowagon connect tunnel_你的實際ID
```

連線指令會自動尋找原生 Codex／Claude CLI，不必先手動 `source`。它只檢查路徑與登入狀態，本身不執行模型任務。已授權專案不需要額外的 real-agent 環境開關，但仍需安裝並登入角色所用的 CLI。更新程式後須重啟 Tunnel，讓既有 Server 載入新版本。

缺少 Claude 時仍可先連接 SA；SD/RD 要等 Claude 安裝及登入完成。實際派工前 Adapter 也會檢查 CLI 必要參數。

Claude Adapter 使用 `--safe-mode` 保留官方訂閱登入，同時停用自訂載入；另外停用使用者／專案設定來源並指定空的 MCP 清單。工具仍限於 Read/Edit/Write/Glob/Grep。不要改回 `--bare` 來搭配 `claude auth login`：依 [官方程式化執行文件](https://code.claude.com/docs/en/headless)，bare 模式不讀取訂閱 OAuth 憑證。CLI 非零退出時，Adapter 會擷取並遮罩 stderr 或 stdout 的錯誤摘要。

Windows 的 Codex Adapter 會明確傳入 `-c windows.sandbox="elevated"`，同時保留 `--ignore-user-config`、`--sandbox read-only` 與 `-a never`。忽略使用者設定時，若沒有指定 Windows 沙箱，可能導致所有讀檔命令都被政策拒絕。這使用 [OpenAI 官方 Windows 沙箱](https://learn.chatgpt.com/docs/windows/windows-sandbox)；本機必須已完成所需的沙箱設定。

受限 CLI 不一定提供目前 IDE 的 MCP 工具，也可能無法讀取沙箱外的技能檔案。SA 應記錄這些限制，繼續使用被允許的專案唯讀查詢；不得重試被拒絕的路徑、變更權限或宣稱完成圖譜驗證。

執行狀態 `SUCCEEDED` 表示 CLI 已正常回傳結構化報告，不代表需求驗收通過。PM 必須讀取報告的 `needs_revision`、`findings` 與證據，再決定下一步；若報告表示無法讀取程式碼，不能當成分析成功。

Windows Git 的 LF/CRLF 自動轉換不應被誤判為註解修改。Worker 將僅換行不同的 UTF-8 文字檔列在 `line_ending_only_files`，其餘實質變更仍照原本規則檢查；二進位或無法解碼為 UTF-8 的內容不做這項放寬。

### 3. 準備被開發專案的 Git 基準

Codex 的唯讀 SA/Review 支援尚未建立 Git 的已註冊專案：Adapter 使用 `--skip-git-repo-check`，並保留 `--sandbox read-only` 與 `-a never`。此選項依 [OpenAI 官方 CLI 文件](https://learn.chatgpt.com/docs/cli/reference) 允許非 Git 目錄；不解除唯讀限制。SD/RD 的 Worktree 仍需要以下 Git 基準。

實作 Worktree 以已提交的 HEAD 建立。先在要開發的 Repository 中審閱檔案與 `.gitignore`，建立初始 commit，確認要提供給 Agent 的程式已提交。不要將 `.env`、秘密金鑰、`.tunnel/` 或工具資料夾納入提交。

在 MemoWagon 本專案第一次建立 Git 基準，可先 `git init`、以 `git add` 加入你已審閱的原始碼，再 `git commit`。若要開發另一個已有 Git 的專案，改用 `memowagon project add 路徑 --id 專案ID` 註冊該專案。

### 4. 若尚未執行 `project authorize`（逐步人工核准模式）

**先確認你要走哪條路**：[建立第一個專案](3-first-project.md)是預設、建議的路徑——執行一次 `project authorize` 之後，PM 會自動派工、整理 Context、完成任務，不需要你每輪手動建立任務、手動核准計畫。**下面這一節是另一條路**：專案還沒執行 `project authorize`（停留在唯讀模式）時，每個計畫都需要你在本機逐次核准，流程如下。兩條路都是真的在跑 Codex／Claude，差別只在要不要逐次核准。

請建立新的需求任務。先前僅允許 fake 的測試任務不要拿來直接轉成真實開發任務。

SA 的 `dispatch_agent` 參數：

```json
{
  "project_id": "你的專案ID",
  "task_id": "新任務ID",
  "agent": "codex",
  "role": "SA",
  "context_version": 2,
  "instruction": "分析這次需求的實作範圍、風險及驗收，引用相關程式碼；唯讀。",
  "adapter": "real"
}
```

上方為參數示意，將 project/task ID 與 context_version 換成實際值；2 只是版本範例。PM 可先 bootstrap，再建立任務、派工，之後透過 get_task_status/get_task_result 讀取結果。

SA 完成後，PM 用 propose_plan 提出具體方案，request_approval 建立 PENDING 請求。Context 更新完成後，再針對目前版本提出要核准的方案。你本人在本機審閱後執行：

```bash
./.venv/Scripts/memowagon.exe --project 你的專案ID approve 新任務ID --plan PLAN-A
```

核准後，PM 再派 SD/RD：`agent=claude`、`role=SD/RD`、`adapter=real`，Context Version 必須與核准紀錄相符。MemoWagon 自動建立含 SA 報告與核准方案的交接套件；Claude 在獨立 Worktree 執行。

目前的實作使用獨立 CLI 程序。結果存於 MemoWagon，可由網頁工具或 CLI 查詢；未與目前 VS Code Codex 對話視窗同步。

### 操作與核准規則（逐步人工核准模式）

真實 SD/RD 派工前必須有本機人工核准。相同計畫與 Context Version 的有效核准可供重試使用，不需要每次派工重複核准；計畫內容、計畫版本或 Context Version 改變時，原核准不再適用。已執行 `project authorize` 的專案不受本節限制——持續授權本身就是核准，見 README。

`bootstrap_project` 用來恢復專案，不是必須逐字寫在每則聊天訊息中的指令，也不是 dispatch 的唯一前置讀取方式。PM 必須取得正確專案與目前 Context Version；新對話或切換專案時適合先 bootstrap。使用者可以直接說「請繼續 hello-world 已核准的任務，完成後回報」，讓 PM 選擇適當工具。

### 機械可驗證的整合驗收

不要只憑模型聊天回覆判定「整合測試通過」。本機已安裝並登入 Codex 與 Claude CLI 時，可直接跑這支腳本，它會真的派 Codex SA、Claude SD/RD、Codex REVIEW，並讓主機實際執行一次設定的測試命令，全程只依賴後端狀態（`get_task_status`／資料庫紀錄）判定是否完成，不採信任何 Agent 自己宣稱的文字：

```bash
.venv/Scripts/python.exe -m pytest -m real_agents tests/test_real_agents.py -v
```

這支測試預設**不會**跟著一般 `pytest` 一起跑（見 `pyproject.toml` 的 `addopts`），因為它需要本機已經裝好、登入兩個 CLI，且會真的花費額度／時間；CI 與一般開發迴圈用的是 `FakeAgentAdapter` 版本（`tests/test_test_evidence.py`、`tests/test_continuous_workflow.py`），行為邏輯相同，只是不呼叫真正的 CLI。

接力中斷後如何恢復、主機測試證據為何能覆蓋 REVIEW 自述、額度不足與一般 CLI 錯誤怎麼分開記錄，見[可靠性與安全邊界](7-reliability-and-security.md)；這些機制目前只在 Fake 測試驗證過，尚未在真實 CLI 環境下另外實測。
