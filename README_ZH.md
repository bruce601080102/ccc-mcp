# ccc-mcp

[English](README.md) · **繁體中文** · [快速開始](#快速開始) · [運作原理](#運作原理) · [作品對照](SHOWCASE.md) · [實測數據](BENCHMARK.md) · [使用手冊](docs/ch/README.md)

**讓 ChatGPT、Codex 和 Claude Code 接手同一個專案。** 在本機看計畫、追蹤改動、核對測試。換一個工具，下一位還是知道你要做什麼、做過什麼、剩下什麼。

[![島嶼暗房實測作品，左側為工作坊選課網頁，右側為追光暗房遊戲及經營簡報](docs/assets/studio/cover.jpg)](SHOWCASE.md)

*如果一家攝影工作室要開課，AI 能交出什麼？* 從報名網頁到最後一張結算表，我們用七份委託，讓兩個工具各做四遍。[看全部成品](SHOWCASE.md) · [原始 Prompt](BENCHMARK.md#casebook-題目與逐筆結果)

| 同題實測 | 直接執行 | 透過 ccc-mcp |
|---|---:|---:|
| 通過指定檢查 | 27 / 28 | **28 / 28** |
| 總 Token（含快取） | 3,364,717 | **2,213,239**（少 34.2%） |
| 累計執行時間 | 1,804.11 秒 | **1,750.16 秒**（少 3.0%） |

## 運作原理

1. **先找對地方。** 當父、子專案都有同名檔，系統會沿指定路徑尋找 Git 根目錄，提示 AI 到哪裡檢查，少走一次彎路。
2. **少讀重複資料。** 按任務挑選 Skill 的相關段落。同一對話中，指引沒變就沿用，保留原始需求與限制。
3. **用結果判斷下一步。** 主機會比對檔案、測試指令、工作目錄、環境與依賴。條件吻合才可沿用通過紀錄，避免為了同一份結果再跑一輪。

**這次省下的 Token，幾乎都來自快取讀取減少。** 模型輸出量相近，累計時間只縮短了 3%。

![快取讀取減少 43.1%，非快取輸入減少 3.0%，輸出增加 0.9%。](docs/assets/studio/tokens-zh.svg)

## 七題實測

2026 年 12 月 19 日，Codex、Claude Code 各測有無 Skill，每種組合一次。下表以直接執行為基準，負值代表用量較少或較快。

| 任務與作品 | Token | 時間 |
|---|---:|---:|
| [選課網頁](SHOWCASE.md#ui) | -58.2% | -5.1% |
| [暗房遊戲](SHOWCASE.md#game) | -11.1% | -16.7% |
| [經營簡報](SHOWCASE.md#slides) | +17.8% | +16.8% |
| [Word 與 Excel](SHOWCASE.md#office) | -48.3% | +14.4% |
| [邀請信與流程圖](SHOWCASE.md#creative) | -5.2% | +4.7% |
| [Python 函式](SHOWCASE.md#code) | -33.6% | +0.9% |
| [巢狀 Git 專案](SHOWCASE.md#project) | -23.7% | -12.8% |

點題目看四組作品。這組實測無法分離各機制的貢獻，也無法推論模型的通用推理能力或帳單變化。 [方法與數據](BENCHMARK.md)

**想現場示範？** 先比較同一份需求的四種網頁排版，再揭曉 [Codex 網頁四組的用量](BENCHMARK.md#ui)。最後切到[簡報](SHOWCASE.md#slides)，看看為什麼圖表數字都對，仍有一份沒過。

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

在「專案」建立空白專案 `hello-demo`，或加入現有資料夾。要讓 AI 寫檔與執行指令，按「啟用寫入」，核對路徑後輸入畫面指定的確認文字。只在信任的專案開啟。Claude Code 的工具限制無法提供完整的系統隔離。[權限說明](docs/ch/7-reliability-and-security.md)

### 2. 選一種連線方式

**有 Codex 或 Claude Code**　到「設定」確認其中一個已安裝並登入。開啟「對話」，選 `hello-demo`、建立新對話、選工具與模型。可先用預設思考等級，直接進下一步。[對話指南](docs/ch/18-chat.md)

**只用 ChatGPT**　不需要安裝上述兩個 CLI。請先確認帳號可以建立 Tunnel 和自訂 MCP 連線。

1. 到 [OpenAI Platform](https://platform.openai.com/settings/organization/tunnels) 建立 Tunnel，複製 ID 並準備 [runtime API key](https://platform.openai.com/settings/organization/api-keys)。
2. 在本機「設定」選 `chatgpt-only`，填入 Tunnel ID 與金鑰，按「連線」。金鑰只填在本機設定，請勿貼進對話。
3. 到 [ChatGPT Plugins](https://chatgpt.com/plugins) 新增自訂 MCP 伺服器 `ccc-mcp`，連線選 **Tunnel**，選同一個 ID，驗證選無，建立並安裝。
4. 開新對話，用 `@ccc-mcp` 選取連線。各服務依帳號方案計算用量。[連線與排錯](docs/ch/2-connect-chatgpt.md)

### 3. 做出第一個檔案

在剛才選好的對話貼上這句，第一次不必裝 Skill。

> 請在 hello-demo 建立 hello.py，執行時只印出 `Hello, World!`。執行一次，把實際輸出告訴我。

打開專案資料夾，確認有 `hello.py`，並核對執行輸出。只有回覆、沒看到檔案時，先檢查專案路徑、寫入權限與連線。[第一個專案](docs/ch/3-first-project.md)

## Web 控制台

![本機示範專案的任務頁，多階段會員管理系統與單次搜尋功能](docs/assets/readme/tasks-zh.png)

- **直接改一處**　用「對話」看即時指令與檔案。輸入 `/` 可選 [Skill](docs/ch/6-skills.md)。對話本身沒有多角色審查。
- **需要驗收**　用單次任務，設定專案測試指令，在[會議室](docs/ch/14-ai-team-and-roles.md)看角色回覆、主機結果與差異。需要時加做資安審查。
- **跨多個階段**　用[目標](docs/ch/15-goal-planner.md)先看計畫和驗收條件，在本機核准後開始。從問題卡看阻礙，透過專案記憶或[交接](docs/ch/4-workflow.md)接續。

[更多驗證案例](benchmarks/swebench-verified/README.md) · [內建助手](docs/ch/20-built-in-agent.md) · [CLI](docs/ch/8-cli-reference.md) · [變更摘要](CHANGELOG.md) · [MIT 授權](LICENSE)
