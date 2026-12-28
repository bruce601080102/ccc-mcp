# 內建 Agent 實作計畫

## 1. 介面與依賴驗證
沿用 interfaces/web.py 的 UI token、專案授權、core/chat.py、worker.py、adapters/agents 的報告契約。現有 CLI 與 MCP 不遷移資料。Python 3.11+，本次核對 github-copilot-sdk 1.0.35 的 client.py、session.py、generated/rpc.py 與 _cli_version.py，對應 CLI 1.0.112。官方資料見 [Python SDK](https://github.com/microsoft/copilot-sdk/tree/main/python)、[BYOK](https://github.com/microsoft/copilot-sdk/blob/main/docs/auth/byok.md)。在「選擇模型」按「透過 GitHub 登入」，到 GitHub 輸入一次性代碼即可。這個版本透過 session.rpc.accounts.login.begin 啟動裝置授權，由 Copilot 管理登入憑證。只有公司要求使用指定的 OAuth 應用程式才需要展開進階設定。不得把實驗性功能當成所有模型均支援。
## 2. Runtime
以可替換介面封裝每次請求的 client、session、事件與取消。只在使用時匯入 SDK。以本機測試端點核對請求目標、錯誤與取消。禁止失敗後自動改投其他模型。

Windows x64 與 ARM64 使用 SDK 對應架構的 `copilot-runtime.exe`。macOS 13.5 以前的電腦會改用同版官方套件的 JavaScript 入口，需要獨立安裝的 Node.js 22 以上版本。辨識時跳過其他 App 私有的 Node.js。首次下載會依預設代理和 CA 設定連線，由 SDK 比對官方檔案校驗碼，再快取到本機。若已指定執行檔，優先沿用指定路徑。

## 3. 模型、帳號與網路
以本機使用者為邊界保存公開設定，秘密交給系統鑰匙圈。切換端點必須重新授權。獨立子行程環境，分開處理代理繞過和主機政策。檢查新舊連線的環境是否互相污染。GitHub OAuth 必須使用合法註冊的應用程式，不借用他人 client ID。

公司網路需要代理時，可先在模型頁匯入 VS Code 的網路設定。勾選套用到預設網路後，GitHub 登入與使用預設網路的模型會共用這份設定。已有預設網路時，匯入預設會保留原設定。以下範例讓 GitHub 走代理，地端模型直接連線。

```json
{
  "http.proxy": "http://proxy.example.org:8080",
  "http.proxySupport": "override",
  "http.noProxy": ["localhost", "127.0.0.1", "::1", "192.0.2.8", "*.internal.example.org"]
}
```

MemoWagon 會保留 TLS 憑證驗證。公司代理使用內部 CA 時，請在網路設定指定 CA 憑證。只用地端模型可略過 GitHub 登入。

### 查看 GitHub Copilot 剩餘額度

在 MemoWagon 登入 GitHub 後，底部會優先顯示進階請求的剩餘百分比。點開「剩餘額度」可查看 GitHub 有回報的各項用量、重設時間與更新時間。只在 VS Code 登入的使用者，可從面板的「GitHub 設定」連結登入。只用地端模型可略過。

查詢使用 [Copilot SDK 的 account.getQuota](https://github.com/github/docs/blob/main/content/copilot/how-tos/copilot-sdk/features/usage-and-billing.md)，不送出聊天訊息。各分頁共用最多五分鐘的結果，查詢失敗後等一分鐘再試。遇到不限額或暫時無法查詢，畫面會直接說明。對話空間和請求額度各自計算。

## 4. 設定及對話
沿用設定、專案及聊天室版面。分離一般與進階設定，建立模型、測試連線、查看事件和停止。文字加入 i18n。以瀏覽器及受保護的 HTTP API 驗證。

### 載入專案知識

1. 開啟專案的「載入專案知識」。先確認專案已授權，並已為內建 AI 助手新增模型。
2. 有設定 Copilot 時，系統會從 `COPILOT_HOME/hooks`（預設為 `~/.copilot/hooks`）的 JSON 找出相容的 `sessionStart`。也可以按「選擇 Python 檔案」，直接選團隊提供、放在專案外的 `.py` 檔。選檔時不會執行。
3. 核對來源、模型和接收網址。只信任你認識的檔案，程式會以你的系統權限執行。啟用後可按「本機試跑」，只顯示字數，不把內容傳給模型。程式本身仍可能存取網路。
4. 在這個專案選用指定的內建助手模型後，對話或任務會帶入知識。請先確認資料可提供給該模型。同一聊天室或任務會在本機重用結果最多 24 小時，傳入的文字仍算模型輸入。檔案或模型端點改變時，須重新確認。可隨時停用並清除快取。

自動辨識限單一 Python 腳本的絕對路徑，不執行任意 shell 命令。腳本可回傳純文字、`{"additionalContext":"…"}` 或 `{"hookSpecificOutput":{"additionalContext":"…"}}`，最多 8192 字元。請勿輸出密碼或金鑰。

## 5. 權限與擴充
檢查 canonical workspace 路徑，預設拒絕未知工具。寫入、命令與外部工具必須獲准。SDK 權限回呼無法替代 OS 沙箱，不允許將任意 shell 描述成已隔離。MCP 與 Skills 僅沿用已信任來源，沒有可靠支援時關閉桌面操作。
## 6. 工作流程
角色按設定的模型 ID 解析。沿用 context、已核准計畫、角色報告、驗收與資安審查。不複製原生 session，不變更正在執行的任務。檢查切換模型及失敗後的實際資料流向。
## 7. 驗證
分開記錄 mock、SDK 實機與外部帳號測試。跑 quick_check、完整 pytest -n 3，有使用者任務時停止完整測試。檢查憑證、取消、離線環境、多語系與既有模式。跨平台及真實帳號未測項目明列。
