# 同一份需求，24 組開發實測

本頁保留調整前的同批比較。另見 [專案對話調整後的兩趟驗證和 Paperclip 交接拆解](../chat-efficiency/README.md)。

[離線互動報告](比較.html) · [排名](ranking.csv) · [逐次紀錄](runs.csv) · [各步用量](steps.csv) · [交接核對](links.csv) · [逐家比對](pairs.csv) · [歷史 200 輪](../dev200-c-ranking.csv)

固定 Claude Haiku 5.5、low。12 種方式各跑預設、指定 ponytail，分別讀 [6 筆決策](../short.txt) 和 [706 筆決策](../long.txt)。兩版都要從同一份 [起始程式](../service.py.txt) 完成 B17 計費。長版多 700 筆無關站點或未核准提案。每格執行一次，沒有挑選較好的一次。點下表的「短」或「長」看實際程式。

**48 份全部通過原有 [測試](../check.py.txt) 且測試未變，另各通過 [34 項驗算](../grade.py)。** 其中 28 項涵蓋不同件數、會員與夜間組合，6 項檢查無效輸入。這一題無法分出品質高低，也無法證明跨題優勢。

**這次最穩定的優勢在單次任務的交接用量。** 對四個對手的 16 次配對都較省，其中 13 次省到 30%，12 次較快。三次未達 30% 都是對 Paperclip。Goal 有 10 次較省，4 次達 30%，16 次都較慢。這題只有一階段，額外規劃沒有換到可量出的品質增益。

**原生 Claude Code 在單人組的兩種設定合計都最省、最快。** 專案對話逐題對原生有 1 次較省、0 次較快。六組連續開發 200 輪另列，該次專案對話的總 Token 和累計秒數排名第一。這兩種工作量的結果分開判讀。

## 專案對話對原生

| 需求 | 技能 | 專案對話 Token | 原生 Token | 差額 | 專案對話秒數 | 原生秒數 | 差額 | 兩者皆不增加且一項改善 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 短 | 預設 | 69,398 | 43,579 | +25,819 | 14.98 | 13.90 | +1.08 | 未達標 |
| 長 | 預設 | 229,928 | 118,268 | +111,660 | 19.06 | 13.45 | +5.61 | 未達標 |
| 短 | 指定 | 73,533 | 36,688 | +36,845 | 15.30 | 14.30 | +1.00 | 未達標 |
| 長 | 指定 | 141,273 | 164,526 | -23,253 | 20.53 | 20.18 | +0.35 | 未達標 |

## 角色交接逐家比較

百分比是省下的 Token，負數表示比對手多用。較省、達 30%、較快各算四次配對。

| 模式 | 對手 | 短預設 | 長預設 | 短指定 | 長指定 | 較省 | 達 30% | 較快 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| MemoWagon 單次任務 | Orca | 49.9% | 70.5% | 44.6% | 62.4% | 4/4 | 4/4 | 4/4 |
| MemoWagon 單次任務 | Vibe Kanban | 30.9% | 55.3% | 31.9% | 53.9% | 4/4 | 4/4 | 3/4 |
| MemoWagon 單次任務 | Paperclip | 11.7% | 29.9% | 7.9% | 47.3% | 4/4 | 1/4 | 1/4 |
| MemoWagon 單次任務 | OpenHands | 60.8% | 42.6% | 43.2% | 45.0% | 4/4 | 4/4 | 4/4 |
| MemoWagon Goal | Orca | 22.8% | 50.0% | 35.6% | 28.3% | 4/4 | 2/4 | 0/4 |
| MemoWagon Goal | Vibe Kanban | -6.5% | 24.2% | 20.9% | 12.2% | 3/4 | 0/4 | 0/4 |
| MemoWagon Goal | Paperclip | -36.2% | -18.7% | -6.9% | -0.4% | 0/4 | 0/4 | 0/4 |
| MemoWagon Goal | OpenHands | 39.5% | 2.8% | 34.0% | -4.9% | 3/4 | 2/4 | 0/4 |

## 單人 · 預設

| 執行方式 | 短 Token | 長 Token | 合計 | 最省排名 | 短秒數 | 長秒數 | 合計秒數 | 最快排名 | 成品 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 原生 Claude Code | 43,579 | 118,268 | 161,847 | 1 | 13.90 | 13.45 | 27.35 | 1 | [短](../artifacts/matrix24/cli0-short.py.txt) · [長](../artifacts/matrix24/cli0-long.py.txt) |
| Orca 單人 | 43,904 | 160,296 | 204,200 | 2 | 16.95 | 21.08 | 38.03 | 6 | [短](../artifacts/matrix24/orcasolo0-short.py.txt) · [長](../artifacts/matrix24/orcasolo0-long.py.txt) |
| Paperclip 單人 | 52,560 | 154,155 | 206,715 | 3 | 16.24 | 14.97 | 31.21 | 2 | [短](../artifacts/matrix24/papersolo0-short.py.txt) · [長](../artifacts/matrix24/papersolo0-long.py.txt) |
| OpenHands 單人 | 70,642 | 158,208 | 228,850 | 4 | 15.70 | 22.09 | 37.79 | 5 | [短](../artifacts/matrix24/handssolo0-short.py.txt) · [長](../artifacts/matrix24/handssolo0-long.py.txt) |
| Vibe Kanban 單人 | 81,402 | 200,967 | 282,369 | 5 | 17.17 | 18.16 | 35.33 | 4 | [短](../artifacts/matrix24/vksolo0-short.py.txt) · [長](../artifacts/matrix24/vksolo0-long.py.txt) |
| MemoWagon 專案對話 | 69,398 | 229,928 | 299,326 | 6 | 14.98 | 19.06 | 34.04 | 3 | [短](../artifacts/matrix24/chat0-short.py.txt) · [長](../artifacts/matrix24/chat0-long.py.txt) |

## 單人 · 指定 ponytail

| 執行方式 | 短 Token | 長 Token | 合計 | 最省排名 | 短秒數 | 長秒數 | 合計秒數 | 最快排名 | 成品 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 原生 Claude Code | 36,688 | 164,526 | 201,214 | 1 | 14.30 | 20.18 | 34.48 | 1 | [短](../artifacts/matrix24/cli1-short.py.txt) · [長](../artifacts/matrix24/cli1-long.py.txt) |
| MemoWagon 專案對話 | 73,533 | 141,273 | 214,806 | 2 | 15.30 | 20.53 | 35.83 | 2 | [短](../artifacts/matrix24/chat1-short.py.txt) · [長](../artifacts/matrix24/chat1-long.py.txt) |
| OpenHands 單人 | 74,137 | 161,663 | 235,800 | 3 | 17.65 | 20.67 | 38.32 | 4 | [短](../artifacts/matrix24/handssolo1-short.py.txt) · [長](../artifacts/matrix24/handssolo1-long.py.txt) |
| Orca 單人 | 75,077 | 165,622 | 240,699 | 4 | 20.95 | 25.02 | 45.97 | 6 | [短](../artifacts/matrix24/orcasolo1-short.py.txt) · [長](../artifacts/matrix24/orcasolo1-long.py.txt) |
| Paperclip 單人 | 57,193 | 200,624 | 257,817 | 5 | 15.83 | 21.56 | 37.39 | 3 | [短](../artifacts/matrix24/papersolo1-short.py.txt) · [長](../artifacts/matrix24/papersolo1-long.py.txt) |
| Vibe Kanban 單人 | 93,772 | 246,169 | 339,941 | 6 | 20.19 | 23.19 | 43.38 | 5 | [短](../artifacts/matrix24/vksolo1-short.py.txt) · [長](../artifacts/matrix24/vksolo1-long.py.txt) |

## 角色交接 · 預設

| 執行方式 | 短 Token | 長 Token | 合計 | 最省排名 | 短秒數 | 長秒數 | 合計秒數 | 最快排名 | 成品 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| MemoWagon 單次任務 | 78,398 | 215,271 | 293,669 | 1 | 43.54 | 59.58 | 103.12 | 2 | [短](../artifacts/matrix24/task0-short.py.txt) · [長](../artifacts/matrix24/task0-long.py.txt) |
| Paperclip 交接 | 88,766 | 307,008 | 395,774 | 2 | 41.49 | 56.77 | 98.26 | 1 | [短](../artifacts/matrix24/paperteam0-short.py.txt) · [長](../artifacts/matrix24/paperteam0-long.py.txt) |
| MemoWagon Goal | 120,880 | 364,480 | 485,360 | 3 | 65.92 | 91.15 | 157.07 | 6 | [短](../artifacts/matrix24/goal0-short.py.txt) · [長](../artifacts/matrix24/goal0-long.py.txt) |
| OpenHands 交接 | 199,870 | 375,033 | 574,903 | 4 | 55.05 | 75.56 | 130.61 | 4 | [短](../artifacts/matrix24/handsteam0-short.py.txt) · [長](../artifacts/matrix24/handsteam0-long.py.txt) |
| Vibe Kanban 交接 | 113,456 | 481,095 | 594,551 | 5 | 43.34 | 60.40 | 103.74 | 3 | [短](../artifacts/matrix24/vkteam0-short.py.txt) · [長](../artifacts/matrix24/vkteam0-long.py.txt) |
| Orca 交接 | 156,534 | 729,097 | 885,631 | 6 | 58.55 | 81.76 | 140.31 | 5 | [短](../artifacts/matrix24/orcateam0-short.py.txt) · [長](../artifacts/matrix24/orcateam0-long.py.txt) |

## 角色交接 · 指定 ponytail

| 執行方式 | 短 Token | 長 Token | 合計 | 最省排名 | 短秒數 | 長秒數 | 合計秒數 | 最快排名 | 成品 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| MemoWagon 單次任務 | 102,784 | 211,797 | 314,581 | 1 | 50.29 | 51.36 | 101.65 | 1 | [短](../artifacts/matrix24/task1-short.py.txt) · [長](../artifacts/matrix24/task1-long.py.txt) |
| Paperclip 交接 | 111,617 | 402,258 | 513,875 | 2 | 47.83 | 69.77 | 117.60 | 2 | [短](../artifacts/matrix24/paperteam1-short.py.txt) · [長](../artifacts/matrix24/paperteam1-long.py.txt) |
| MemoWagon Goal | 119,330 | 403,695 | 523,025 | 3 | 68.62 | 86.61 | 155.23 | 6 | [短](../artifacts/matrix24/goal1-short.py.txt) · [長](../artifacts/matrix24/goal1-long.py.txt) |
| OpenHands 交接 | 180,820 | 384,793 | 565,613 | 4 | 61.52 | 80.92 | 142.44 | 4 | [短](../artifacts/matrix24/handsteam1-short.py.txt) · [長](../artifacts/matrix24/handsteam1-long.py.txt) |
| Vibe Kanban 交接 | 150,886 | 459,838 | 610,724 | 5 | 52.34 | 77.47 | 129.81 | 3 | [短](../artifacts/matrix24/vkteam1-short.py.txt) · [長](../artifacts/matrix24/vkteam1-long.py.txt) |
| Orca 交接 | 185,367 | 562,808 | 748,175 | 6 | 61.45 | 83.49 | 144.94 | 5 | [短](../artifacts/matrix24/orcateam1-short.py.txt) · [長](../artifacts/matrix24/orcateam1-long.py.txt) |

## 另列既有 200 輪連續開發

六組都沒指定技能，各自從同一份專案連續做 200 輪。保留 MemoWagon 的 C 版。原生與其他四組同機並行，C 版另跑。第 197 輪涉及去重單位，依原評分計算 7 組配對，按 5 個輪號作答仍失分。這次沒有重跑 200 輪，不能用單份紀錄判定隨機誤差。

| 執行方式 | 通過 | 嚴格格式 | Token | 累計秒數 |
| --- | ---: | ---: | ---: | ---: |
| MemoWagon 專案對話 | 199 | 199 | 47,000,990 | 816.72 |
| Orca | 199 | 175 | 47,349,759 | 990.81 |
| 原生 Claude Code | 199 | 178 | 56,467,981 | 928.95 |
| Paperclip | 199 | 166 | 63,697,277 | 1599.89 |
| OpenHands | 200 | 170 | 68,245,073 | 1062.05 |
| Vibe Kanban | 199 | 199 | 81,001,754 | 1413.65 |

## 量測範圍與限制

- 預設組保留各工具的技能選擇。單次任務與 Goal 即使預設也有 ponytail 全文。指定組 24 份都有傳入全文或成功讀檔的紀錄。規劃單獨列帳，沒有讀取證據。讀過不保證逐條採納，也不能將 Token 波動全部歸因於技能。
- MemoWagon 用實際單次任務與單階段 Goal，分析、設計、開發和審查由系統銜接。Goal 另計規劃，由腳本核准，計至待最終驗收。未涵蓋跨階段交付。
- 競品交接由測試腳本安排分析、開發、獨立審查。Orca 使用協作派工與終端，Vibe Kanban 使用同工作區不同工作階段，Paperclip 用本機 Claude 轉接器，OpenHands 用 SDK 的 ACPAgent。這是各環境完成等範圍工作的實測，不能推論完整產品自動分工的能力。各工具權限與內建上下文仍有差別。
- 核對 MemoWagon 工作資料中收到的完整前一份報告，並在其餘各組核對下一位的輸入中包含上一位的文字。共 56 次。links.csv 的 size 是 UTF-8 位元組，hash 是交接內容的 SHA-256。保留摘要供稽核，未附私人執行紀錄。runs.csv 的 calls 為有計量的步驟筆數，一個步驟可有多次模型往返。
- 每步 Token 計入新讀入、快取寫入、快取讀入及產出。steps.csv 的 input_including_cache 已含快取，金額無法直接由總 Token 推算。32 次交接配對均和同一長度、技能條件及驗算結果的對手比較，依 1 − 本次用量 ÷ 對手用量 計算。
- 四條序列並行，計時依各執行器從送件到交付。Paperclip 與 OpenHands 累計角色程序時間，Orca、Vibe Kanban 含派工等待，後者約每秒確認一次。排除事先架設環境、事後獨立評分與人工等待。比較的是各次實測，微小差距未必可重現。
- 驗算時請先檢視程式。對信任的檔案，可用 `python -I ../grade.py ../artifacts/matrix24/chat0-short.py.txt` 重現該份成績。檔名中的 0 為預設、1 為指定。HTML 可下載後離線開啟。
