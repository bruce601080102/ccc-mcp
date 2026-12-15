# 執行成本比較

在專案根目錄使用已安裝 ccc-mcp 的 Python 環境執行 `python benchmarks/goal_handoff.py`。這個離線測試建立暫存專案和五份相同大小的 Skill，指定保留其中一份，每種模式暖機兩次後交錯量測十次。輸出是交接內容的 UTF-8 位元組數和建立交接資料的時間中位數。它不會呼叫模型，無法用來推論整個任務的費用。

## 真實任務比較

以相同初始 commit、需求、模型版本、推理設定、可用工具及驗收指令，分別在乾淨的工作目錄直接執行 AI 和透過 ccc-mcp 執行。每次重複測試都換一個 trial。Codex 和 Claude 分開配對，混合模型不納入同模型比較。從送出需求開始，到完成相同驗收或確定失敗為止，納入規劃、重試、審查及人工介入。避免把缺少用量的步驟當成零。若無法取得整體用量，列為未量測並另記原因。

將完整數字以以下欄位寫入 CSV，再執行 `python benchmarks/compare_runs.py runs.csv`。檔案只需彙總值，請勿放入提示詞或工具輸出。

```csv
task,revision,model,checks,trial,route,passed,seconds,input,cached,output,launches,interventions
```

每組各一列 direct 和 ccc。passed 以主機實際驗收結果填入 1 或 0。input 已包含 cached，兩者不可再相加。output 包含回報的推理用量。launches 是模型執行次數，interventions 是人工介入次數。請用原始數字，不要用介面四捨五入的 K 或 M 值。

報表分別列出通過數，成本中位數只比較雙方皆通過的配對。ccc_within_token_target 是在該組配對中，ccc 的輸入加輸出不超過直接執行的次數。若只看成功案例，須同時報告兩邊失敗數。
