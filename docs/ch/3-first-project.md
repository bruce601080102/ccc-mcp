# 3. 建立第一個專案

本章完成一個最小、可驗證的專案。先完成[安裝與登入](1-install-and-sign-in.md)，並在需要 ChatGPT PM 時完成[連線](2-connect-chatgpt.md)。

## 1. 建立並授權

```bash
memowagon project create hello-demo --write
```

`--write` 會在建立專案的同一步授予持續寫入授權：這是本機明確動作，過程中會有一次互動確認，說明它允許 MemoWagon 修改**這個專案**並在實作後執行設定的測試命令，不會授權專案以外的路徑。只想先註冊、晚點再授權？省略 `--write`，之後再單獨執行 `memowagon project authorize hello-demo`（這個兩步驟用法仍然可用）。

`project create` 預設建立在使用者目錄的 `MemoWagon-projects/hello-demo`。如果已有 `~/MemoWagonProjects/`，會沿用原本的資料夾。手動指定的位置優先。以下指令可為單一專案選擇位置。

```bash
memowagon project create hello-demo --path "/Users/你的帳號/Code/hello-demo" --write
```

已存在的專案不要重建，改為註冊：

```bash
memowagon project add "/Users/你的帳號/Code/hello-demo" --id hello-demo --write
```

`project add` 一樣支援 `--write`。不想這時候就授權，直接拿掉 `--write` 即可——在明確要求之前（不論是之後的 `project authorize`、`project add --write`，還是 Web 控制台的「啟用寫入」），MemoWagon 不會授予任何寫入權限。

## 2. 提出第一個需求

在已選取 MemoWagon 連線的 ChatGPT 對話提出：

> 請在 hello-demo 建立 `hello.py`，執行時輸出 `Hello, World!`，並加入驗證輸出的測試。

預設接力是 ChatGPT（PM）→ Codex（SA）→ Claude Code（SD/RD）→ Codex（REVIEW）→ ChatGPT（Context 整理）。不必每次重新要求它使用某個角色；角色與接力由設定及工作流程決定。

## 3. 在本機驗證，而非只看聊天回覆

```bash
memowagon --project hello-demo task status
memowagon --project hello-demo task usage
memowagon --project hello-demo context show
```

- `task status`：工作目前在哪一個角色、是否需要重試或修訂。
- `task usage`：確認 Codex／Claude CLI 是否真被呼叫；`cli_invoked: false` 不能算原生 agent 已執行。
- `context show`：檢查下一輪會接到的共用 Context。

最後自行執行專案的功能和測試。主機記錄的測試證據才是完成條件，模型在對話中宣稱成功不會覆蓋它。

下一步：[4. 執行與恢復工作流程](4-workflow.md)。

## ChatGPT-only 15 分鐘 smoke test

不想裝 Codex 或 Claude Code CLI、只想先用 ChatGPT 把整條流程走一遍。開始前可先執行 `memowagon doctor`：它會列出目前是否已裝 Git／Codex／Claude，以及 ChatGPT-only 與最佳模型兩種工作流各自需要什麼（`workflows.chatgpt_only`／`workflows.best_model`），確認「不需要 Codex／Claude Code CLI」這件事不是只靠猜的。

```bash
memowagon project create hello-demo-chatgpt --profile chatgpt-only --write
```

`--profile chatgpt-only` 會在建立專案的同一步把 `SA`、`SD`、`RD`、`SD/RD`、`REVIEW` 全部設為 ChatGPT（已存在的專案改用 `memowagon --project hello-demo-chatgpt config profile chatgpt-only`，效果相同）。用下列指令確認設定確實生效，再往下走：

```bash
memowagon --project hello-demo-chatgpt config show
```

輸出的 `profile` 應該是 `"chatgpt-only"`，`roles` 底下五個角色的 `provider` 都是 `chatgpt`。

依[連接 ChatGPT](2-connect-chatgpt.md)建立並連上 Tunnel（`memowagon connect <tunnel_id>`），確認 ChatGPT 的 MCP 連線工具清單裡能看到 MemoWagon。選取這個連線後提出：

> 請在 `hello-demo-chatgpt` 建立 `hello.py`，執行時輸出 `Hello, World!`，並加入驗證輸出的測試。

ChatGPT 會自己擔任 SA、SD/RD、REVIEW 三個自動角色（透過 `read_workspace`／`write_task_file`／`submit_agent_report` 等 MCP 工具），不需要背景跑任何 CLI 子行程。回到本機驗證，不要只看對話回覆：

```bash
memowagon --project hello-demo-chatgpt task handoff
memowagon --project hello-demo-chatgpt task status
memowagon --project hello-demo-chatgpt task usage
memowagon --project hello-demo-chatgpt context show
```

- `task handoff`：現在輪到誰、下一步要做什麼最直接的入口。等待的是這個 ChatGPT 對話本身時（`waiting_on: "CHATGPT_HANDOFF_PENDING"`），會直接附上 `chatgpt_prompt`——可直接複製貼進 ChatGPT 對話的提示詞，以及 `expected_report_fields`（提醒該回報的欄位）；其他情況則回報目前實際在等什麼（背景 Agent 執行中、PM 需整理報告、派工中斷需要 resume 等），全部取自既有的 task status／context，不是另外一份會漂移的狀態。
- `task status`／`brief.waiting_on`：`CHATGPT_HANDOFF_PENDING` 代表現在這個 ChatGPT 對話自己要動手，不是背景程序在跑；`brief.tests` 會顯示主機是否已實際執行測試命令、結果是通過或失敗。
- `task usage`：ChatGPT 執行會標示 `"interactive": true`、`invocation.source: "chatgpt_web"`，`cli_invoked: false` 在這裡代表「本來就不呼叫 CLI」，不是失敗；這不是偽裝呼叫，MemoWagon 從不會假造 CLI 已被呼叫。
- `context show`：確認每一輪的 Context 版本、下一步動作與是否已整理完成。

最後確認主機真的執行過測試命令並通過（見`task status` 的 `brief.tests`，或 `memowagon --project hello-demo-chatgpt task test` 手動補跑一次）；ChatGPT 在對話裡自稱「測試通過」不能取代這個紀錄。

## Web 控制台

**燈號。** 專案頁每個專案旁邊會顯示有幾件工作：綠燈是正在執行，橘燈是等待中（等你、尚未開始、暫停，或等 ChatGPT），紅燈是失敗。數字是件數（一個目標、一個單次任務各算一件），按下去到該專案的任務頁；完成和取消的不計。紅燈會留到那件工作被刪除或重做成功為止。

**專案群組。** 「專案」頁的 **新增群組** 可以取名並勾選裡面的專案；也可以直接把專案拖到另一個群組（拖到另一個專案上就排在它前面，拖到「未分組」就移出群組，觸控裝置請用編輯群組）；之後用該群組的 **編輯群組** 改名、增減專案或刪除群組。**區塊**與**清單**兩種檢視可以隨時切換。一個專案只屬於一個群組，沒放進任何群組的列在「未分組」。群組只改變這一頁的排列方式，不會搬動資料夾，也不會寫進專案備份。

開啟 `memowagon ui` 印出的完整網址。建立空白專案時，會用你輸入的專案 ID 確認寫入授權。想先保持唯讀，可以在建立前取消勾選。加入現有資料夾時預設唯讀，要啟用寫入會另外請你確認。

新專案會優先使用已登入的本機 AI 工具。若都沒登入，團隊會先設為 ChatGPT。請在開始任務前連上 ChatGPT，或到專案設定改用已登入的 AI。自動擬定多階段計畫需要本機工具。詳見 [README](../../README_ZH.md#web-控制台) 和[控制台權限](7-reliability-and-security.md#10-web-控制台)。
