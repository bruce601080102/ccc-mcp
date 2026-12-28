# 在其他聊天工具使用 MemoWagon

[English](../en/mcp-clients.md) · [回到快速開始](../../README_ZH.md#快速開始)

MCP 讓其他工具向 MemoWagon 查詢專案、交辦工作和讀取進度。連到同一份本機資料、選擇同一個專案，就能接續之前的紀錄。聊天服務本身的私人對話不會自動同步。

| 從哪裡使用 | 連線方式 |
|---|---|
| ChatGPT | [設定專用通道](2-connect-chatgpt.md) |
| [Claude Desktop](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) | 本機啟動，不必提供公開網址 |
| [Claude.ai](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) | 設定 → 連接器 → 新增自訂連接器 |
| [Gemini 網頁版](https://support.google.com/gemini/answer/17209137) | Settings → Connected Apps → Custom apps。個人帳號目前限在美國、年滿 18 歲、英文介面且開啟活動紀錄 |
| 自己開發的應用程式 | 本機用 stdio，遠端用 Streamable HTTP |

## 同一台電腦

1. 開啟 MemoWagon 的「設定 → ChatGPT · Claude · Gemini → 查看連線步驟與設定」，複製本機設定。
2. 在 Claude Desktop 開啟「設定 → 開發者 → 編輯設定」。空白設定檔可貼上整段。若已有其他工具，只把 `MemoWagon` 項目加到原本的 `mcpServers` 裡。儲存後重啟 Claude Desktop。其他本機用戶端可使用同一組啟動指令與參數。
3. 在新對話選取 MemoWagon，試問「列出 hello-demo 現有的工作，不要建立新任務」。把範例換成你的專案代號。

本機 stdio 提供寫入工具。只交給信任的用戶端，且不要公開貼出含本機路徑的設定。

## 從網頁聊天連入

雲端服務需要能連線的 HTTPS MCP 網址。若已有部署，在上表對應的新增連接器畫面填入網址，例如 `https://bridge.example.com/mcp`，依提供者提示登入。控制台若讀得到 OAuth 設定，可以複製已設定的網址。這不表示遠端已上線。ChatGPT 專用通道、控制台網址和 localhost 均不能代替它。

自行架設請參考 [HTTPS 和 OAuth 部署](2-connect-chatgpt.md#選項-bhttps--oauth)。先以唯讀模式測試，需要交辦工作才啟用 `--enable-writes`。MemoWagon 驗證權杖，登入服務和 TLS 由部署者提供。使用同一個資料目錄的連線共用專案範圍，需隔離使用者時請分開部署。

## 接到自己的產品

用 MCP SDK 初始化連線並呼叫 `tools/list` 查看目前可用的工具和參數。呼叫 `tools/call` 時，可以先傳這份唯讀查詢。

```json
{"name":"get_context","arguments":{"project_id":"hello-demo","query":"invoice_export.py"}}
```

查詢回傳專案目的、規則和相關摘要。沒有符合紀錄時不附摘要。只詢問現況用 `get_work_overview`。新增一件獨立工作用 `start_project_request`，多階段工作用 `start_goal`，重送時沿用同一個 `request_key`。接續既有工作先查進度，避免重建。GOAL 計畫由使用者在本機核准。
