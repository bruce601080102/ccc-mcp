# 19. 設定頁

要在控制台直接使用 Gemini CLI（選用 Beta），開啟 **設定 → 本機 CLI**，選 **Gemini CLI**，安裝後按 **登入**，在瀏覽器完成 Google 登入。接著就能到 **對話** 選模型。詳見[安裝與登入](1-install-and-sign-in.md)。

## 選哪個分頁？

| 想做的事 | 分頁 | 內容 |
| --- | --- | --- |
| 從 ChatGPT 交辦工作 | [ChatGPT](2-connect-chatgpt.md) | 設定 Tunnel，查看連線狀態。 |
| 從 Claude 或 Gemini 聊天應用程式交辦工作 | Claude · Gemini | 查看 MCP 連線方式。 |
| 在控制台裡選 AI 執行專案工作 | 本機 CLI | 管理 Codex、Claude Code 和 Gemini CLI。只用控制台時，可略過前兩項。 |
| 使用 Copilot 或 API 模型 | [內建助手](20-built-in-agent.md) | 選模型和權限。 |
| 在另一台電腦沿用設定 | [備份](5-configuration.md#個人化-harness匯出與匯入) | 匯出或匯入技能、MCP 設定和團隊範本。 |

## 管理本機 CLI

每個工具都會列出安裝狀態、版本和登入資訊。按 **重新檢查** 可查詢更新。開啟自動更新後，控制台會等任務結束再更新。解除安裝會保留專案。

Gemini CLI 的「已設定登入」只表示找到本機登入設定。若登入已失效，在終端機啟動 `gemini`，輸入 `/auth` 重新登入。

## 拍下這一頁

側邊欄的相機按鈕會把你正在看的頁面（包含展開的區塊）拍成 PNG，存進一個專案；檔名可以自己取，也可以讓系統自動命名。專案需要有寫入權限。圖片會包含專案的真實資料，公開之前請先看過。

接著看[內建 AI 助手](20-built-in-agent.md)，或回到[建立第一個專案](3-first-project.md)。
