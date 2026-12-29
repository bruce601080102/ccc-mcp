# 20. 內建 AI 助手

*目前的原始碼版本。* **內建 AI 助手** 是 MemoWagon 自己執行的 AI，底層使用 [GitHub Copilot SDK](https://github.com/microsoft/copilot-sdk/tree/main/python)。它是選用的：沒有它，ChatGPT、Codex 和 Claude Code 照常運作。適合在沒有 Codex 和 Claude Code 的時候，或想用它們沒有提供的模型時：可以是 GitHub Copilot 的模型，也可以是你用自己的網址和金鑰連的模型（Ollama、LM Studio 這類相容 OpenAI 的服務、OpenAI、Anthropic、Azure OpenAI）。

以下都在 **設定 → 內建 AI 助手**。它是三個步驟，最上面有一份設定清單，每個步驟的卡片接在清單下面。

![設定頁的內建 AI 助手：設定清單、安裝引擎和選擇模型](../assets/readme/builtin-agent-zh.png)

## 1. 安裝引擎

引擎就是 Copilot SDK 1.0.35。按 **安裝 Copilot SDK** 會把它和 `keyring` 一次裝進 MemoWagon 自己管理的資料夾（`~/.memowagon-runtime/`），不會裝進你的專案，也不會動你自己的 Python 套件。如果是從原始碼目錄安裝，也可以改執行 `pip install -e ".[copilot]"`。

這台電腦沒有網路時，先在另一台電腦下載 SDK 的 `.whl` 檔案，複製過來，展開 **這台電腦沒有網路？改從資料夾安裝**，填入那個資料夾的完整路徑。

## 2. 選擇模型

「模型」是一個存起來的選擇：*要跟哪一個 AI 說話*。按 **新增模型** 會要求：

| 欄位 | 意思 |
| --- | --- |
| 顯示名稱 | 只有你看得到的標籤。 |
| 供應商類型 | GitHub Copilot、OpenAI Compatible、OpenAI、Anthropic 或 Azure OpenAI。欄位下方有一句話說明這個選擇需要什麼。 |
| Base URL | 服務的網址，通常以 `/v1` 結尾。GitHub Copilot 不需要。 |
| 認證與 API 金鑰 | 金鑰存在作業系統的安全儲存區（Keychain、Credential Manager、Secret Service 或 KWallet），之後不會再顯示。編輯時留空代表繼續使用已儲存的金鑰。 |
| 模型 ID | 模型的完整名稱。 |
| 網路設定 | 除非這個模型必須經過代理，否則維持「全域預設」。 |
| 進階限制 | 上下文長度、最大輸出、請求時限。填 `0` 代表使用模型本身的上限。 |

改了模型的網址之後會要求重新輸入金鑰，所以已儲存的金鑰不會跟著模型跑到另一個主機。

每個模型都有 **測試對話** 和 **編輯**。**更多檢查與選項** 裡還有三項檢查和 **刪除**：

- **檢查執行環境**：引擎裝好了嗎？能啟動嗎？
- **測試連線並列出模型**：連到服務，列出它提供的模型名稱，再開啟模型表單讓你從中挑選。
- **測試工具呼叫**：確認模型能使用工具，修改檔案需要這個能力。

### 沿用 VS Code 的 Copilot

如果公司網路已能在 VS Code 使用 Copilot，可以直接沿用該視窗的帳號與連線。這條路不需要註冊 GitHub OAuth App，也不需要裝置碼。

1. 在同一台電腦用同一個作業系統帳號開啟桌面版 VS Code 1.100 或更新版本。先在信任的視窗確認 Copilot Chat 能回覆。
2. 在 MemoWagon 的 **設定 → 內建 AI 助手** 安裝引擎，展開 **選擇模型 → 沿用 VS Code 的 Copilot**，按 **下載 VS Code 擴充套件**。
3. 在 VS Code 按 `Ctrl+Shift+P`（macOS 用 `Cmd+Shift+P`），選擇 **Extensions: Install from VSIX**，安裝下載的 `memowagon-copilot.vsix`。請遵守公司的擴充套件政策。
4. 按 **在 VS Code 連線**，或在命令選擇區執行 `MemoWagon: Connect Copilot`，確認連線並授權。保持該視窗開啟。
5. 回 MemoWagon，在對話的 **模型設定 → Copilot SDK** 選擇 VS Code 提供的模型。若要指定常用模型和思考等級，按 **選擇 VS Code 模型** 並儲存。再試 **測試對話** 和 **測試工具呼叫**。

清單依連線視窗的 Copilot 權限而定。同名模型會附上識別碼，專案對話、單次任務和分階段任務都能使用。只有支援工具呼叫的模型才能操作檔案或執行指令。擴充套件 0.2.0 起可以將思考等級偏好傳給編輯器。選「預設」會沿用 VS Code 的設定，模型可能忽略不支援的等級。若仍使用 0.1.0，請重新下載 VSIX，安裝後再連線。

**額度**　在 VS Code 連線時，允許讀取 GitHub 個人資料並選擇 Copilot 使用的帳號。控制台下方會標示 **Copilot · VS Code**，展開可查看 GitHub 回報的剩餘比例、用量和重設時間。若同時用瀏覽器或裝置碼登入，兩個來源分列。查詢由擴充套件在 VS Code 內執行，不會把 GitHub 登入憑證交給 MemoWagon，也不會呼叫模型。額度資料最多快取一分鐘。此查詢沿用編輯器的內部額度介面，組織政策或介面異動可能使其無法回報。若拒絕額度授權，仍可使用已授權的模型。

模型請求交由 [VS Code 語言模型 API](https://code.visualstudio.com/api/extension-guides/ai/language-model) 處理。可用模型與額度依該視窗的 Copilot 權限而定。安裝引擎和下載執行程式仍使用 MemoWagon 的網路設定，公司網路可另匯入 Proxy 或使用離線安裝。若使用 WSL 或 SSH，請在桌面端執行 MemoWagon。

連線期間，擴充套件只監聽本機 `127.0.0.1`。暫時連線金鑰位於使用者家目錄的 `.memowagon-vscode/connection.json`，不含 GitHub 憑證。以相同帳號執行的本機程式也能使用這條連線。模型會收到提示、必要的程式碼和工具結果。點 VS Code 狀態列的 **MemoWagon** 或執行 `MemoWagon: Disconnect Copilot` 即可中斷。關閉視窗後要重新連線，已儲存的模型仍會保留。

### 使用 GitHub Copilot 的模型

展開模型清單下方的 **GitHub 帳號**，按 **用瀏覽器登入 GitHub**。第一次使用需要設定自己的 OAuth 應用程式。想直接用 Copilot 的裝置授權，可以按 **改用裝置碼**，無須註冊應用程式。

#### 第一次設定瀏覽器登入

1. 在執行 MemoWagon 的電腦上開啟 [GitHub 的 OAuth App 註冊頁](https://github.com/settings/applications/new)。公司帳號請先確認允許的應用程式與授權方式。
2. **Application name** 可填 `MemoWagon Desktop`，**Homepage URL** 填 `https://github.com/bruce601080102/MemoWagon`。**Authorization callback URL** 填 `http://127.0.0.1/github/callback`，不要加結尾斜線。保留精確比對。只有要用自己的應用程式取得裝置碼時，才需要勾選 **Enable Device Flow**。
3. 按 **Register application**，複製 **Client ID**，再按 **Generate a new client secret**。將這兩個值填入本機控制台的 **設定這台電腦的 GitHub OAuth 應用程式**，按 **儲存並登入**。Client Secret 和登入權杖保存在作業系統憑證庫，請勿貼到聊天、共用設定或專案檔。
4. 在同一台電腦的瀏覽器確認帳號並授權。若分頁未自動開啟，按 **開啟 GitHub**。授權完成後，回到控制台選擇帳號可用的 Copilot 模型。重新登入只需按瀏覽器登入按鈕。登出會保留應用程式設定，可另按 **移除這台電腦的應用程式設定** 清除。要撤銷遠端授權請到 [GitHub 帳號設定](https://github.com/settings/applications)。

每次登入使用 PKCE 與隨機 state，只在本機 `127.0.0.1` 監聽臨時連接埠，等候上限 10 分鐘。[GitHub 允許本機回傳時指定臨時連接埠](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps#loopback-urls)。瀏覽器登入只要求 `read:user`。組織的應用程式政策和 Copilot 訂閱仍會影響模型能否使用。

#### 透過公司代理伺服器登入

未指定預設網路時，若偵測到 VS Code 使用者設定中的代理，確認顯示的位址後按 **設為預設網路**。Windows 讀取 `%APPDATA%\Code\User\settings.json`，只套用使用者層級的代理和略過清單。既有預設網路會優先保留。若要更新，請使用下方的匯入功能，再勾選套用至 GitHub 登入。

用 `http.proxySupport` 設為 `override` 的 `http.proxy` 處理授權碼交換及 GitHub API 請求，`http.noProxy` 中的主機直連。瀏覽器分頁使用瀏覽器本身的代理政策。請讓本機回傳位址直連。若瀏覽器被公司阻擋，請向管理員確認登入、授權及應用程式政策。匯入會忽略 `http.proxyStrictSSL: false`。若公司代理需要自訂 CA，請在 **進階 · 網路** 設定信任的 CA 憑證。

### 沿用 VS Code 的設定

在模型清單下方展開 **匯入 VS Code Copilot JSON**。貼上供應商為 `customendpoint` 的模型群組或陣列，也能只匯入 `settings.json` 裡支援的代理伺服器設定。建議只貼需要的片段，先移除無關的金鑰。匯入後請測試連線，並確認模型能呼叫工具。

### 網路（進階）

**進階 · 網路** 給公司代理伺服器和防火牆用。網路設定可以是「系統預設」、「直接連線」或「自訂代理」，另可設定允許與封鎖的主機、略過清單和自訂 CA 憑證。TLS 驗證永遠開著。主機清單只決定 MemoWagon 會連到哪些網址，並不是防火牆；略過代理也不等於授權。

## 3. 決定它能做什麼

九類動作，各自設成 **每次詢問**、**允許** 或 **拒絕**：讀取檔案、寫入檔案、執行終端指令、網路存取、瀏覽器自動化、桌面自動化、安裝套件、Git 操作、MCP。已經先選好安全的設定（讀取允許，其餘都詢問）；**使用安全設定** 可以還原，**儲存執行環境設定** 會保存你的選擇。會超出專案範圍的項目標有「請留意」。

動作設成詢問時，控制台最下方會出現一個方塊，寫著助手想做什麼。**允許一次** 只讓那一次動作發生；按 **拒絕**，或在請求逾時前沒有回應，就是不執行。

這些詢問不是作業系統層級的沙盒。你允許的指令會以你的帳號執行，能碰到你的帳號能碰到的一切。終端、安裝套件和 Git 的動作，請只對你信任的專案允許。[可靠性與安全邊界](7-reliability-and-security.md)

## 沿用 VS Code 和 Copilot 設定

打開**專案 → 沿用 VS Code 和 Copilot 設定**，勾選信任的來源，選擇可接收資料的模型，再按**信任並在此專案啟用**。專案對話、單次任務和分階段任務裡使用這個內建助手模型的步驟都會沿用。用其他模型時不會轉送。原始設定檔或腳本有變動時，請重新掃描並確認。

| 來源 | 直接讀取的位置 |
| --- | --- |
| 啟動與工具事件 | `~/.copilot/hooks/*.json`、`.github/hooks/*.json`、`~/.copilot/settings.json` 和 `.github/copilot/settings{,.local}.json` 的 `hooks` |
| MCP | Copilot 的 `~/.copilot/mcp-config.json`、VS Code 使用者設定資料夾中的 `mcp.json`、專案的 `.vscode/mcp.json` 與 `.mcp.json`。同名設定以表內後者優先 |
| 技能 | `.github/skills`、`.agents/skills`、`.claude/skills` 和個人技能目錄下的 `*/SKILL.md` |
| 指示 | `AGENTS.md`、`.github/copilot-instructions.md`、`~/.copilot/copilot-instructions.md` 和 `.github/instructions`、`~/.copilot/instructions` 下的 `*.instructions.md` |

Windows 上 `~` 代表 `%USERPROFILE%`，例如 `%USERPROFILE%\.copilot\hooks`。設定了 `COPILOT_HOME` 就改用該資料夾。VS Code 使用者設定在 `%APPDATA%\Code\User`、macOS 的 `~/Library/Application Support/Code/User` 或 Linux 的 `~/.config/Code/User`。也會讀取使用者和專案 settings.json 中的 `chat.hookFilesLocations`、`chat.agentSkillsLocations` 和 `chat.instructionsFilesLocations`。

**確認 Context Hub 能查到文件**。同時勾選啟動腳本和 `context-hub`，啟用後按**測試勾選的來源（不用 AI）**。啟動腳本提供的文字和伺服器能查到的文件是兩個數字。測試直接向已選的伺服器查詢 `chub_list`、`chub_search`，只顯示筆數。若仍為 0，請核對伺服器的工作資料夾、環境變數、索引位置和腳本使用的資料來源。沒有回傳筆數會分開標明。

請先檢查指令和位置。啟用 MCP 時會連線並取得工具清單。啟動指令會以你的帳號執行，同一對話或任務的啟動結果最多沿用一天。支援直接執行的命令，含 Python、Node 和 PowerShell 腳本。串接多條命令或需要 VS Code 互動輸入的設定會略過。其他已勾選的事件交由 Copilot SDK 處理。

## 怎麼使用

- **對話。** 啟用一個模型之後，對話頁的工具清單會在 Codex、Claude Code 旁邊多出 **Copilot SDK**。它的設定和權限從下一則訊息開始套用。[對話分頁](18-chat.md)
- **團隊與目標。** 控制台讓你替角色或 Delivery PM 選 AI 工具的地方，設定好之後都會列出（顯示為 Copilot SDK）。
- **不會默默換模型。** 選定的模型失敗時，MemoWagon 不會自己改用別的供應商。
- **技能與 MCP。** 斜線指令和外部工具使用你已在「技能與 MCP」頁信任的伺服器。[技能指南](6-skills.md)

## 資料存在哪裡

模型與網路設定、你選的權限，存在 MemoWagon home 的 `agent-profiles.sqlite3`，屬於你這位操作者，不會被複製進專案快照。金鑰和代理密碼放在作業系統的安全儲存區，不在那個檔案裡。

接著看[設定頁](19-settings-page.md)，或回到[文件目錄](README.md)。
