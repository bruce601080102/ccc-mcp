# ccc-mcp

[English](README.md) · **繁體中文** · [快速開始](#快速開始) · [體驗師](#體驗師) · [四方比較](#四方比較) · [簡報](#多出來的三月) · [遊戲](#追光暗房) · [112 份實測](docs/assets/field-test/RESULTS_ZH.md) · [使用手冊](docs/ch/README.md)

**讓 ChatGPT、Codex 和 Claude Code 接手同一個專案。** 在本機看改了哪些檔案、哪些測試已通過。換工具時，從上次停下的地方繼續。

[![七題、兩個模型、兩種 Skill 設定。ccc-mcp 的 28 份作品全數通過指定檢查，含快取的總 Token 比直接用 Codex 或 Claude Code 少 10.1%。右側是本次網頁、遊戲和簡報。](docs/assets/field-test/cover-zh.jpg)](docs/assets/field-test/RESULTS_ZH.md)

## 四方比較

同一份提示，直接交給 Codex 或 Claude Code，或透過 ccc-mcp、Orca、Vibe Kanban 交給相同模型。每種方式各跑 28 次（7 題 × 2 個模型 × 2 種 Skill 設定），總 Token 含快取。

| 方式 | 通過 | 總 Token | 秒數 |
|---|---:|---:|---:|
| **ccc-mcp** | **28/28** | **3,795,382** | 2,978.77 |
| 直接用 Codex 或 Claude Code | 27/28 | 4,221,772 | **2,809.78** |
| Orca | 27/28 | 7,077,992 | 3,280.21 |
| Vibe Kanban | **28/28** | 10,307,973 | 3,344.43 |

同樣通過 28 份，ccc-mcp 比 Vibe Kanban 少用 **63.2%** 的總 Token。直接用 Codex 或 Claude Code 最快，合計快了 **168.99 秒**。扣除快取讀取後，ccc-mcp 比這一組多用 15.2% 的 Token。

[看排行榜](docs/assets/field-test/comparison-zh.png) · [按模型與 Skill 看結果](docs/assets/field-test/RESULTS_ZH.md) · [下載逐筆紀錄](docs/assets/field-test/metrics.csv)

## 多出來的三月

> 第一頁說明 2026 年 10 月 32 人、11 月 48 人、12 月 60 人，視覺比較三月人次與變化。

同樣用 Claude Code 和 `ppt-master`。左邊把「三月」讀成 3 月，多留了一個待補欄位。右邊只畫了題目給的三個月，還標出人次上升、增幅放緩。

| 直接用 Claude Code | 透過 ccc-mcp |
|:---|:---|
| [![第一頁多出 3 月空欄](docs/assets/field-test/direct-1.png)](docs/assets/field-test/direct-1.png) | [![第一頁呈現十月至十二月與兩段增幅](docs/assets/field-test/ccc-1.png)](docs/assets/field-test/ccc-1.png) |
| [下載原始簡報](docs/assets/field-test/direct.pptx) | [下載原始簡報](docs/assets/field-test/ccc.pptx) |

這份簡報，ccc-mcp 多花了 124 秒。[看第二頁和兩份簡報的用量](docs/assets/field-test/RESULTS_ZH.md#案例)

## 追光暗房

**第一拍命中，第二拍失手。只看底片，能看出來嗎？**

等光點滑進顯影區，按空白鍵曝光。每局只能拍三次。以下四款都用 `claude-haiku-5-5`、`high` 和同一份 `design` Skill。點底片看完整畫面。

| 直接用 Claude Code | ccc-mcp |
|:---|:---|
| [![直接用 Claude Code · 命中拍出山景，失手留下一格空白。](docs/assets/field-test/darkroom/direct-film.png)](docs/assets/field-test/darkroom/direct-desktop.png) | [![ccc-mcp · 夕陽顯出暖色，第二格的燈塔蒙上一層灰。](docs/assets/field-test/darkroom/ccc-film.png)](docs/assets/field-test/darkroom/ccc-desktop.png) |
| 命中拍出山景，失手留下一格空白。 | 夕陽顯出暖色，第二格的燈塔蒙上一層灰。 |
| **Orca** | **Vibe Kanban** |
| [![Orca · 第一格亮起光暈，第二格只剩微光。](docs/assets/field-test/darkroom/orca-film.png)](docs/assets/field-test/darkroom/orca-desktop.png) | [![Vibe Kanban · 光點掠過藍色山景，得分與失手提示在下方。](docs/assets/field-test/darkroom/vk-film.png)](docs/assets/field-test/darkroom/vk-desktop.png) |
| 第一格亮起光暈，第二格只剩微光。 | 光點掠過藍色山景，得分與失手提示在下方。 |

**ccc-mcp 的顯影效果與互動最突出**。第一格的夕陽慢慢顯色，第二格的燈塔蒙上灰霧，第三格的竹林還是負片。不看分數，也知道哪一拍中了、哪一拍失手、還能再拍幾次。

四款都通過 16 項操作檢查。這題 ccc-mcp 花的時間最長，直接用 Claude Code 最快，Vibe Kanban 用的 Token 最少。

[下載四款離線遊戲](docs/assets/field-test/darkroom.zip) · [看手機畫面、用量和秒數](docs/assets/field-test/RESULTS_ZH.md#追光暗房)

## 運作原理

[![ccc-mcp 架構圖。從控制台或 MCP 提出需求，分流到專案對話、單次任務或完整 GOAL。各模式共用相關決策、解法和工具，控制台顯示進度與驗收結果。](docs/assets/readme/architecture-zh.svg)](docs/assets/readme/architecture-zh.svg)

- **找對工作目錄。** 父子專案都有同名檔時，依指定路徑辨識 Git 根目錄，讓開發和驗收對準同一份程式。
- **只帶需要的指引。** 長篇 Skill 可以先讀章節索引。指定專案內的手冊時，避免再附一份全域同名手冊。
- **有證據才沿用。** 主機會核對檔案、工作目錄、指令、環境和依賴。條件相符，才能沿用先前通過的測試。

## 快速開始

先準備 [Python 3.11 以上](https://www.python.org/downloads/) 和 [Git](https://git-scm.com/downloads)。開啟終端機，選你的系統執行。以下把工具裝進獨立資料夾，不會改動專案的套件。

**macOS / Linux**

```bash
git --version
python3 --version
python3 -m venv ~/.venvs/ccc-mcp
source ~/.venvs/ccc-mcp/bin/activate
python -m pip install -U ccc-mcp
ccc-mcp ui
```

**Windows PowerShell**

```powershell
git --version
py -3 --version
py -3 -m venv "$HOME\ccc-env"
& "$HOME\ccc-env\Scripts\python.exe" -m pip install -U ccc-mcp
& "$HOME\ccc-env\Scripts\ccc-mcp.exe" ui
```

保留終端機，打開它列出的本機網址。看到「專案」和「設定」就可以繼續。下次啟動，macOS／Linux 先執行上面的 `source` 再執行 `ccc-mcp ui`，Windows 只需最後一行。

> 上面安裝的是 PyPI 發行版。本頁展示目前原始碼。若發行版尚無某功能，從本頁 **Code → Download ZIP** 下載並解壓，在有 `pyproject.toml` 的資料夾執行相同步驟，把 `-U ccc-mcp` 換成 `-e .`。更新後重新啟動控制台。[安裝說明](docs/ch/1-install-and-sign-in.md)

### 1. 建立練習專案

在「專案」建立空白專案 `hello-demo`，或加入現有資料夾。要讓 AI 寫檔與執行指令，按「啟用寫入」，核對路徑後輸入畫面指定的確認文字。只在信任的專案開啟。Claude Code 和 Gemini CLI 的工具限制無法提供完整的系統隔離。[權限說明](docs/ch/7-reliability-and-security.md)

### 2. 選一種連線方式

**用 Codex、Claude Code 或 Gemini CLI（選用 Beta）**　到「設定 → 本機 CLI」安裝並登入其中一個。開啟「對話」，選 `hello-demo`、建立新對話、選工具與模型。Gemini CLI 自行決定思考等級。[對話指南](docs/ch/18-chat.md)

**只用 ChatGPT**　不需要安裝本機 CLI。請先確認帳號可以建立 Tunnel 和自訂 MCP 連線。

1. 到 [OpenAI Platform](https://platform.openai.com/settings/organization/tunnels) 建立 Tunnel，複製 ID 並準備 [runtime API key](https://platform.openai.com/settings/organization/api-keys)。
2. 在本機「設定」選 `chatgpt-only`，填入 Tunnel ID 與金鑰，按「連線」。金鑰只填在本機設定，請勿貼進對話。
3. 到 [ChatGPT Plugins](https://chatgpt.com/plugins) 新增自訂 MCP 伺服器 `ccc-mcp`，連線選 **Tunnel**，選同一個 ID，驗證選無，建立並安裝。
4. 開新對話，用 `@ccc-mcp` 選取連線。各服務依帳號方案計算用量。[連線與排錯](docs/ch/2-connect-chatgpt.md)

**用 Claude Desktop、Claude.ai、Gemini 或其他 MCP 工具**　[連到同一份專案](docs/ch/mcp-clients.md)。桌面版可在本機串接，網頁版需要 HTTPS 與 OAuth，並受帳號及地區限制。

### 3. 做出第一個檔案

在剛才選好的對話貼上這句，第一次不必裝 Skill。

> 請在 hello-demo 建立 hello.py，執行時只印出 `Hello, World!`。執行一次，把實際輸出告訴我。

打開專案資料夾，確認有 `hello.py`，並核對執行輸出。只有回覆、沒看到檔案時，先檢查專案路徑、寫入權限與連線。[第一個專案](docs/ch/3-first-project.md)

## Web 控制台

在「任務」按「新任務」，直接輸入需求。**智慧判斷**會在本機建議專案對話、單次任務或完整 GOAL，並說明原因。送出前可從「處理方式」切換，原文會保留。判斷本身不使用 AI 額度。

在專案對話使用「智慧判斷」時，AI 整理好單次任務或分階段任務的提案，就會跳出視窗讓你確認範圍。按一次同意，系統會帶入討論內容，開始執行單次任務或規劃 Goal。Goal 要等你核准計畫後才會實作。按「先不要」可以繼續討論，按「查看提案」就能重新打開。關掉控制台再開，提案仍會留在原對話。判斷模式不會另外呼叫 AI。額外驗收可能增加時間與 Token。未送出的新任務草稿只保存在目前瀏覽器。

![本機示範專案的任務頁，多階段會員管理系統與單次搜尋功能](docs/assets/readme/tasks-zh.png)

- **直接改一處**　用「對話」看即時指令與檔案。輸入 `/` 可選 [Skill](docs/ch/6-skills.md)。對話本身沒有多角色審查。
- **需要驗收**　用單次任務，設定專案測試指令，在[會議室](docs/ch/14-ai-team-and-roles.md)看角色回覆、主機結果與差異。需要時加做資安審查。
- **跨多個階段**　用[目標](docs/ch/15-goal-planner.md)先看計畫和驗收條件，在本機核准後開始。從問題卡看阻礙，透過專案記憶或[交接](docs/ch/4-workflow.md)接續。

## 體驗師

**第一次來的人，能用手機完成報名嗎？主管看完簡報，知道要做什麼決定嗎？** 單次任務或工作流通過驗收後，ccc-mcp 會依交付內容自動安排體驗檢查。分階段目標只在最後整體驗收時檢查。

體驗師從一段全新的對話開始，依照原始需求試用成果，不會看到開發過程的討論。再次驗收時，若檔案未變且上次的檢查紀錄和畫面證據仍有效，就會沿用結果，省下重跑的時間與 Token。

| 交付內容 | 體驗師怎麼試 |
|---|---|
| 本機網頁、網頁遊戲 | 在電腦和手機寬度（1280、375）實際點擊、輸入、送出，也試試保留預設選項或填錯資料。檢查文字對比、內容被切掉、按鈕太小等問題。 |
| 簡報、Word、PDF | 看實際頁面，依讀者身分找答案，核對跨頁數字、圖表單位、操作步驟和被截斷的文字。 |
| Excel | 看工作表，檢查公式錯誤、合計漏算，或日期欄太窄只剩一排 `#`。 |

任務和目標計畫會顯示網頁、簡報或文件的**設計方向**。交付後，控制台也會在本機檢查間距、字體和重複版面等細節，最多列出三項**設計建議**。這些建議不影響驗收，也不會單獨啟動 AI 修正。

打開任務的**「成果」**，可以看問題位置、畫面證據、預期結果、時間和 Token 用量。有寫入權限且原開發工具支援時，網頁可自動修正一次，再複查受影響的流程。文件不會自動改寫，按**「建立修正任務」**就能帶入問題和證據。

檢查需要 Chrome 或 Edge，以及已登入的 Claude Code 或 Codex。支援 `.pptx`、`.docx`、`.xlsx` 和 `.pdf`，Office 檔案可用 Microsoft Office 或 LibreOffice 轉檔。macOS 裝有對應的 Apple 應用程式時也能看 `.key`、`.pages`、`.numbers`。每份最多看 30 頁，抽樣時會列出略過的頁面。無法顯示實際畫面時會標示**尚未驗證**。

[更多驗證案例](benchmarks/swebench-verified/README.md) · [內建助手](docs/ch/20-built-in-agent.md) · [CLI](docs/ch/8-cli-reference.md) · [變更摘要](CHANGELOG.md) · [MIT 授權](LICENSE)
