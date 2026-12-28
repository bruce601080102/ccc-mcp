# 執行成本比較

[十二組長短上下文對照、成品與 200 輪問答](long-context/README_ZH.md) · [English](long-context/README.md)

在專案根目錄使用已安裝 MemoWagon 的 Python 環境執行 `python benchmarks/goal_handoff.py`。這個離線測試建立暫存專案和五份相同大小的 Skill，分別測試未指定與指定其中一份的情況。未指定時，標準模式傳五份全文，快速模式只傳索引。指定時，兩種模式都只傳指定的那份全文。每次核對實際清單與內容，四組各暖機兩次後交錯量測十次。輸出是交接內容的 UTF-8 位元組數和建立交接資料的時間中位數。它不會呼叫模型，無法用來推論整個任務的費用。

## 真實任務比較

以相同初始 commit、需求、模型版本、推理設定、可用工具及驗收指令，分別在乾淨的工作目錄直接執行 AI 和透過 MemoWagon 執行。每次重複測試都換一個 trial。Codex 和 Claude 分開配對，混合模型不納入同模型比較。從送出需求開始，到完成相同驗收或確定失敗為止，納入規劃、重試、審查及人工介入。避免把缺少用量的步驟當成零。若無法取得整體用量，列為未量測並另記原因。

將完整數字以以下欄位寫入 CSV，再執行 `python benchmarks/compare_runs.py runs.csv`。檔案只需彙總值，請勿放入提示詞或工具輸出。

```csv
task,revision,model,checks,trial,route,passed,seconds,input,cached,output,launches,interventions
```

每組各一列 direct 和 ccc。passed 以主機實際驗收結果填入 1 或 0。input 已包含 cached，兩者不可再相加。output 包含回報的推理用量。launches 是模型執行次數，interventions 是人工介入次數。請用原始數字，不要用介面四捨五入的 K 或 M 值。

報表分別列出通過數，成本中位數只比較雙方皆通過的配對。ccc_within_token_target 是在該組配對中，ccc 的輸入加輸出不超過直接執行的次數。若只看成功案例，須同時報告兩邊失敗數。

同一題在各環境至少各跑兩輪，交換先後順序。可以新增 `environment` 欄記錄作業系統、Python 和工具版本。不同環境不能配成一對。題目、輸入資料或 Skill 條件改變時，使用不同的 task。相同模型不同思考等級也要標成不同 model。每一列都要包含該輪所有重試成本。

`all_trials` 包含失敗成本，`matched_successes` 只加總兩邊都通過的配對。每個分組的 `repeated_success_within_target` 需要至少兩輪、雙方每輪都通過，且 MemoWagon 每輪 Token 都沒有超過直接使用。這只代表本次樣本。請另外檢視視覺成品，對照資訊順序、構圖、文案和操作，保留未通過的版本與原因。


`strict_wins` 只算兩邊都通過、都有模型執行紀錄、都不需人接手，且對話的總 Token 和時間同時更少的配對。`repeated_strict_win` 要求同一分組至少兩輪且每輪都達到上述條件。保留失敗和重試成本，不能挑最快的一輪代表整組。

兩邊都通過且都有模型呼叫次數和用量時，才計入 `measured_successes`、Token 中位數和用量達標次數。缺少用量時仍保留已知成本，不能把漏記當成節省。

用 `misses` 追查每一組沒達標的原因。每筆保留題目、輪次、版本、驗收條件和兩邊的原始數字。若有未通過、時間無效、缺少用量紀錄或人工介入，先列出哪一邊發生，避免用少做工作換來的時間當作優勢。其餘配對才列出沒有減少的項目，`tokens` 代表總用量，`seconds` 代表完成時間。平手也會列出。

計時時，記下開始與結束的系統時間和單調時鐘。若電腦睡眠、時間跳動或測量中斷，將該次 CSV 的 `timing_valid` 設為 `0`，可用的填 `1`。舊檔省略整欄時沿用原有計時。任一側時間無效，兩側一起排除於時間中位數、`timed_successes` 和雙贏次數。原始 `all_trials` 和 `matched_successes` 仍保留所有相應花費與實際經過的時間。補跑請另建輪次。

### 隨報告附上完整 Prompt

正式比較預設採用相同需求與相同第一輪 CLI 輸入。用獨立的合成題目保存原文，不記錄一般使用者專案的對話、憑證或工具輸出。

```sh
python benchmarks/compare_runs.py matched.csv --prompts prompts.json --same-prompt > matched.json
python benchmarks/compare_runs.py product.csv --prompts prompts.json > product.json
```

兩份 CSV 都增加 `request_sha256`（使用者需求）、`prompt_sha256`（第一次送入 CLI 的完整文字）及 `followup_sha256`（後續每一次派工的雜湊，按順序用空白隔開，無則留空）。保留換行與空白，依實際 UTF-8 位元組計算 SHA-256。用 `prompts.json` 保存「小寫雜湊 → 原文」的 JSON 物件。報告會驗證內容、核對派工次數，只收錄該份報告用到的原文，並在 `prompt_runs` 按輪次及順序列出索引。缺漏或竄改時拒絕產生報告。

嚴格配對還會核對每一對第一輪 CLI 輸入是否相同。額外複審及重試仍計入成本。第二份報告只要求同一份使用者需求，用於觀察 MemoWagon 加入工具指引和工作說明的影響。兩份報告共用的執行不能重複加總。舊版無原文 CSV 僅能供內部統計，不能作為相同 Prompt 的驗收證據。

### 四組對照

每題使用相同的 `task`、原始需求、起始版本和驗收條件，在每個模型、思考等級、環境和輪次各跑四組。CSV 增加 `skill` 欄位，用 `off` 或 `on` 與 `route` 的 `direct` 或 `ccc` 交叉配對。使用 `--four-way --prompts prompts.json` 會檢查四組齊全、每題需求原文相同，再分開統計有無 Skill 的結果。另用乾淨工作區直接重播兩種 ccc 的首輪輸入，搭配 `--same-prompt` 核對各自配對。附上各組成品、操作與視覺驗證結果，勿將一次比較視為穩定優勢。
