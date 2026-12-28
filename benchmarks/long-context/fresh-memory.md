# 完全另開聊天室，還記得剛剛改過的規則嗎？

**[20 組互動報告（下載後以瀏覽器開啟）](fresh-memory-20.html)** · [完整排名 CSV](fresh-memory-ranking-20.csv) · [Codex 接回的 36 筆回答](fresh-memory-reverse-turns.csv) · [前一批 14 組](fresh-memory-14.md)

新增 Codex Terra → Claude Haiku 5.5 → Codex Terra。兩種切換方向各測六組，只有 MemoWagon 在兩個方向都帶回兩次更正。下文保留第一批 10 組的實驗紀錄。

每組都做同樣兩件事。每件事用三個新聊天室依序設定、更正、問結果。計入設定與更正的用量，沒有手動補摘要或恢復舊對話。這次只測立即接續，和[先前累積 200 輪後的測試](dev200-terra-adaptive.md)分開計算。

- **月報**要找回代號 LARK-61、最新群組 elm-92、週四、14:40，共四項。最初用的 pine-35 已作廢。從未設定的重試上限要回答未知，另外檢查有沒有亂猜，沒有猜錯也不加分。
- **倉儲**要找回每箱 17 件、預留 2 件、週六出貨、週日休息，還要算出週六寄 46 件至少需要 4 箱，共五項。原本週末都不出貨，第二個聊天室只改了週六。
- 共八個記憶欄位和一個應用題。按回答中的實質內容評分，沒有因多餘文字扣分。每組只有一趟、兩個案例，不能估計長期成功率。每組六個聊天室的累計秒數排除組間等待及測量腳本準備時間，Token 含快取讀入和產出，不等同金額。未觀察到的背景成本不作估算。

[60 個聊天室的原題、實際回答與逐筆用量](fresh-memory-turns.csv)中，refs 為 1 代表有看到 MemoWagon 帶入的專案紀錄。原生工具自己的記憶另行核對。失敗重試時間見表下注解。

## 是送出時先找，還是 AI 做到一半才查？

核對 MemoWagon 兩個跨廠商組的執行紀錄。每組各有六個新聊天室，第 3 和第 6 個才問答案。**四次正式提問都在送出時自動帶入紀錄，AI 主動帶搜尋詞重查的次數是 0。**

| 誰回答 | 題目 | 自動帶入 | 回答前另外做了什麼 |
| --- | --- | --- | --- |
| [Claude](fresh-memory-turns.csv) | 月報 | 有 | 讀了 Claude 自己的月報記憶檔 |
| Claude | 出貨 | 有 | 沒有呼叫工具 |
| [Codex](fresh-memory-reverse-turns.csv) | 月報 | 有 | 呼叫一次 `get_context`，只傳專案編號，連接器未回應，沒有取得資料 |
| Codex | 出貨 | 有 | 沒有呼叫工具 |

CSV 的 `refs` 記錄自動帶入，額外動作另由執行事件和工具回覆核對。兩邊都開著原廠記憶，這份成績衡量整套做法，無法單獨算出相似度搜尋貢獻幾分。

## 成績

同一模型內配對看結果。混用組每題先由 Claude 設定，換 Codex 改一條規則，再開全新的 Claude 聊天室提問。兩家使用同一個專案資料夾。

| 執行方式 | 資料代號 | 月報 | 倉儲 | 合計 | Token | 秒數 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 原生 Claude Code | nativec | 4 | 5 | **9/9** | 166,749 | 37.98 |
| MemoWagon ＋ Claude Code | cccc | 4 | 5 | **9/9** | 172,221 | 37.99 |
| 原生 Codex CLI | nativex | 0 | 0 | 0/9 | 209,090 | 36.74 |
| MemoWagon ＋ Codex | cccx | 4 | 5 | **9/9** | 210,968 | 38.14 |
| Orca ＋ Codex | orca0 | 0 | 0 | 0/9 | 205,910 | 38.17 |
| Vibe Kanban ＋ Codex | vk0 | 0 | 0 | 0/9 | 209,836 | 69.97 |
| Paperclip ＋ Codex | paper0 | 0 | 0 | 0/9 | 203,136 | 39.48 |
| OpenHands ＋ Codex | hands0 | 0 | 0 | 0/9 | 213,386 | 39.29 |
| 直接 Claude → Codex → Claude | nativem | 3 | 3 | 6/9 | 167,600 | 36.45 |
| MemoWagon 內 Claude → Codex → Claude | cccm | 4 | 5 | **9/9** | 176,472 | 36.89 |

Vibe Kanban 首次由預設執行器啟動時沒有登入，尚未送出模型請求。改用原本已登入的同版 Codex 轉接後完成。表中計入資料庫記錄的失敗時間 14.005 秒，六次成功執行共 55.964 秒。其他組沒有重送。這些秒數反映各入口的執行計時，沒有把安裝、手動修設定和等待其他組的時間算進來。先跑六組，四個競品在後段補測，時段與服務負載有差異。

### 這些結果能說明什麼？

- **只使用 Claude Code** 時，原生已經滿分。MemoWagon 多用 5,472 Token，時間差不到 0.01 秒，沒有顯示效率優勢。
- **只使用 Codex** 時，原生及四個競品的兩個答案都填未知。這表示在這個時間點沒有取回資料。MemoWagon 多用 1,878 Token、約 1.40 秒，取回兩個主題的更正，且正確套用。
- **跨工具換聊天室** 時，直接使用的 Claude 找回自己儲存的設定，仍回答舊群組 pine-35，沿用週六休息，箱數答未知。MemoWagon 帶入 Codex 收到的兩項更正，改答 elm-92、週六可出貨及 4 箱。這組多用 8,872 Token 和 0.44 秒。沒有一組編造重試上限。
- **可改進處** 在三組 MemoWagon 的第六個聊天室，四筆參考紀錄有兩筆是無關的月報紀錄，其中一筆是舊問題。這會浪費篇幅。這趟沒有改檢索邏輯，也無法把全部用量差距歸因於檢索。

## 哪些功能真的有支援？

| 入口 | 全新對話能用什麼 | 這次的限制 |
| --- | --- | --- |
| [Claude Code](https://code.claude.com/docs/en/memory) | 支援同專案 Auto Memory | 2.1.352，Haiku 5.5 low，明確開啟 Auto Memory。四個涉及 Claude 的專案都有獨立的 MEMORY.md 和兩份主題檔。 |
| [Codex CLI](https://developers.openai.com/codex/memories/) | 支援本機 Memories，背景整理有延遲 | 0.179.0，GPT-6.1 Terra low。逐一核對 40 個工作階段記憶狀態均為 enabled，結束時各組的第一階段摘要都是 0 筆。較長工作或等待整理後的情形尚未驗證。 |
| [Orca](https://github.com/stablyai/orca/blob/main/docs/site/content/docs/agents/hooks-memory.mdx) | 沿用代理的記憶機制，另可[恢復舊對話](https://github.com/stablyai/orca/blob/main/docs/site/content/docs/agents/session-history.mdx) | 受管理終端內啟動全新 Codex，沒有恢復舊對話。 |
| [Vibe Kanban](https://vibekanban.com/docs/workspaces/sessions) | **不支援**由工作區自動把舊對話內容交給新 session。共用檔案，底層代理可另有記憶。 | 同一工作區另開 session，底層 Codex 記憶已開啟。 |
| [Paperclip](https://docs.paperclip.ing/connectors/memory-connectors/) | 支援選配跨任務記憶連接器 | 使用同一個代理的本機 Codex 轉接器，每次新建對話。未接第三方服務，連接器效果沒驗到。 |
| [OpenHands](https://docs.openhands.dev/sdk/guides/convo-persistence) | 支援用原 ID 恢復對話 | SDK 1.73.1 搭配 Codex ACP，每次新建 Conversation。這不代表其他接法不支援。 |
| MemoWagon 專案對話 | 支援同專案跨工具搜尋歷史 | 本機服務建立新對話。測試程式明確為兩家 CLI 加上和原生配對相同的記憶設定，不代表產品在一般安裝時會自行開啟原廠記憶。 |

本次沒有人工貼上舊訊息或寫入答案。測試不允許靠改專案檔保存答案，允許使用內建記憶。核對了每輪獨立的原生工作階段與模型、相同題目及用量。三組 MemoWagon 的兩個提問都在實際輸入中帶入了更正。MemoWagon 搭配 Codex 的月報題另嘗試查詢連接器，該次回傳錯誤，成本已計入。測試沒有比較延遲整理後的記憶、手動交接文件、外部記憶服務或長期開發品質。
