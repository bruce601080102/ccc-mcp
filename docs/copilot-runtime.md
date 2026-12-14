# 內建 Agent 實作計畫

## 1. 介面與依賴驗證
沿用 interfaces/web.py 的 UI token、專案授權、core/chat.py、worker.py、adapters/agents 的報告契約。現有 CLI 與 MCP 不遷移資料。Python 3.11+，本次核對 github-copilot-sdk 1.0.35 的 client.py、session.py、generated/rpc.py 與 _cli_version.py，對應 CLI 1.0.112。官方資料見 [Python SDK](https://github.com/microsoft/copilot-sdk/tree/main/python)、[BYOK](https://github.com/microsoft/copilot-sdk/blob/main/docs/auth/byok.md)。SDK 的 AccountLoginRequest 接收 token，不會自行產生 OAuth device code。不得把實驗性功能當成所有模型均支援。
## 2. Runtime
以可替換介面封裝每次請求的 client、session、事件與取消。只在使用時匯入 SDK。以本機測試端點核對請求目標、錯誤與取消。禁止失敗後自動改投其他模型。
## 3. 模型、帳號與網路
以本機使用者為邊界保存公開設定，秘密交給系統鑰匙圈。切換端點必須重新授權。獨立子行程環境，分開處理代理繞過和主機政策。檢查新舊連線的環境是否互相污染。GitHub OAuth 必須使用合法註冊的應用程式，不借用他人 client ID。
## 4. 設定及對話
沿用設定、專案及聊天室版面。分離一般與進階設定，建立模型、測試連線、查看事件和停止。文字加入 i18n。以瀏覽器及受保護的 HTTP API 驗證。
## 5. 權限與擴充
檢查 canonical workspace 路徑，預設拒絕未知工具。寫入、命令與外部工具必須獲准。SDK 權限回呼無法替代 OS 沙箱，不允許將任意 shell 描述成已隔離。MCP 與 Skills 僅沿用已信任來源，沒有可靠支援時關閉桌面操作。
## 6. 工作流程
角色按設定的模型 ID 解析。沿用 context、已核准計畫、角色報告、驗收與資安審查。不複製原生 session，不變更正在執行的任務。檢查切換模型及失敗後的實際資料流向。
## 7. 驗證
分開記錄 mock、SDK 實機與外部帳號測試。跑 quick_check、完整 pytest -n 3，有使用者任務時停止完整測試。檢查憑證、取消、離線環境、多語系與既有模式。跨平台及真實帳號未測項目明列。
