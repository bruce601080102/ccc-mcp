# Repository workflow policy

- GitHub Actions must never start automatically after a push, pull request, tag, or schedule. `Release` is started by the user with `workflow_dispatch` only. `Package checks` may also be started by the user with `workflow_dispatch`, to see the test results without releasing; `Release` calls it with `workflow_call`.
- Do not add automatic GitHub Actions triggers unless the user explicitly changes this policy.
- The user chooses the release version in the manual GitHub Release form. Do not choose or bump a release version on the user's behalf.

# Testing policy

- After a large change, run the whole suite (`python -m pytest -n 3`) and see it pass before saying the work is done. When only related tests were run, say so. Do not run it while the user's own tasks are working.
- Tests must not depend on the computer they run on. `tests/clean_machine.py` gives every run an empty user folder, no `codex` or `claude`, and UTC; a test that needs a tool brings its own stand-in. Do not work around it.
- What differs between operating systems and Python versions only shows in CI. Before a release, ask the user to run `Package checks` by hand on GitHub.

# Before saying a change is done

- Run `python scripts/quick_check.py` (about 15 seconds: ruff, the console's JavaScript syntax, and the `contract` tests that say what the project's shape must keep to). It is also run before every commit once `git config core.hooksPath .githooks` has been set. Then run the whole suite as the Testing policy says.
- When the whole suite has not finished, say so on the first line of the report and tell the user not to commit yet. Report the result of the whole suite before any other summary.
- A rule that lives in only one test is easy to miss. If a change breaks a `contract` test, fix the cause or change the rule on purpose and say so to the user; never loosen a limit silently.

# When a change adds or changes one of these

- **A tool ChatGPT can call** (`interfaces/server.py`): the number of tools is capped in `tests/test_work.py` on purpose. Raising the cap is the user's decision: ask. Put a write tool only where `write_task_file` is, and add it to the read-only exclusions in `tests/test_mcp_cli.py`. ChatGPT only sees a new tool in a new conversation or after the connector is refreshed.
- **A file of the console** (`interfaces/webui_static/`): list it in `index.html` before `app.js`; `tests/test_ui_static.py` checks the list. The console needs a restart (`memowagon ui`) for Python changes.
- **Text a person reads in the console**: it needs a Chinese translation in `i18n.js` and plain words a first-time user understands. A raw error from a program is never shown alone.
- **A test that starts a program or reads a path**: it must also pass on Windows, or skip there on purpose with a reason. A script started by its `#!` line does not run on Windows. Look for an existing helper in `tests/` first (`phase_support.install_fake_cli` skips on Windows; `tests/test_screenshots.py` shows a stand-in that runs on every system).
- **Timing**: a check that a process has finished is made by looking again for a while, as the product's own watchdog does, never by one look right after the event.
- **A test of only how the console looks or is worded**: add its name to `LOOK_TESTS` in `tests/conftest.py`, so GitHub leaves it out. A test that also shows something works or is protected stays on GitHub.
- **Anything that needs a real browser**: use `tests/browser_driver.py`; the user's tests run with an empty user folder, and a browser needs the real one (`real_environment()`).

## MemoWagon 八條產品原則

1. 讓使用者用最少的操作完成需求，能安全自動判斷的事由系統處理。
2. 快速上手、快速啟動，重用仍有效的分析和驗證結果。
3. 依據需求與證據精準交付，避免重工、重跑已完成階段和無限重試。
4. 保住原生工具的正確性、完整度和交付品質，再減少整趟工作耗用的 Token 和時間。
   專案對話只和同一家廠商的原生工具比較，總 Token 與完成時間都不得增加。有角色交接的工作則和實際執行同等交接的競品逐一比較，總 Token 必須更少，目標至少省 30%。所有比較都計入規劃、交接、工具、驗收、修正、失敗與重試。
5. 第一次使用也能看懂，用日常用語說明安排和必要的選擇。
6. 明確顯示進度、原因、下一步、阻礙與解法，區分可用工具和真正使用的 MCP 與 Skills。
7. 優先使用本機確定性檢查，避免不必要的等待、輪詢與模型呼叫。
8. 任何視覺交付都要有專業美感及自然表達，避免一眼可辨的 AI 模板感。依品牌、受眾與情境安排字體、色彩、留白、資訊層級和互動。保留既有風格，除非明確要求改版。介面必須在實際尺寸操作並檢視，簡報與文件須逐頁檢視渲染結果，圖表須核對數據與可讀性。沒有視覺證據時明示尚未驗證，不能只憑編譯或檔案產生就宣稱通過。

## 三種執行模式鐵律

專案對話提升效率，單次任務提升解題能力，分階段任務提升整體交付能力。三者共用專業生成能力，並遵守以上八條原則。取捨順序為 **交付品質 > 正確性 > 使用體驗 > Token > 執行速度**。

| 模式 | 使用者要解決的事 | 品質怎麼驗 | 效率跟誰比 |
| --- | --- | --- | --- |
| 專案對話 | 直接完成眼前工作，保留專案脈絡 | 原生能做對的仍要做對，無須重述背景 | 同廠原生工具，Token 和時間均不得增加 |
| 單次任務 | 把一件有明確範圍的工作做周全 | 與專案對話比，指出多解決的實際問題並附證據 | 有交接時，與同範圍、同等驗收的競品流程比 |
| 分階段任務（Goal） | 從目標推導必要工作，交付能完整使用的專案 | 各階段不低於單次任務，整體須走通跨階段使用流程 | 有交接時，與同等完整交付的競品流程比 |

**交接只傳下一步需要的資料。** 交代本次責任、必要限制、已確認決策、改動、驗證證據和未解事項。已讀過且仍有效的資料優先重用，保留可追溯的原文。不得為節省 Token 刪減必要資訊、停用必用技能或省略獨立驗收。

### 專案對話（Project Chat）

使用者想更快、更省地完成眼前的工作。與相同條件下直接使用原生 AI 比較。

- **C1 原生能力不得退化**。保留原生工具能完成的工作，交付品質至少持平。
- **C2 效率不得退步**。滿足 C1 後，總 Token 和完成時間均不得高於同廠原生工具。兩項都一樣算持平，至少一項改善才算勝出。不能用其中一項的節省抵銷另一項的退步。
- **C3 精準提供上下文**。只帶入這次需要的專案記憶、歷史紀錄、技能和工具資訊。專案累積的資料越多，越要篩選、摘要與重用。
- **C4 保留模型自主能力**。讓模型依題目選擇推理、創作和工具使用方式。避免固定模板、過度指示和多餘流程。
- **C5 能直接完成就直接做**。可在當次對話安全完成的事不另開流程。需要升級時主動提出建議，使用者確認後自動承接完整需求，不要求重述。

### 單次任務（Single Task）

使用者希望 AI 把同一件事想得更周全、做得更好。品質與同題的專案對話比較，交接成本與同等工作的競品比較。

- **T1 必須有實質品質增益**。找出更多有證據的重要問題，或交付更完整、正確、好用的成果。增加角色、報告篇幅或測試數量本身不算增益。
- **T2 主動補足盲點**。依領域檢查必要但未明說的細節、邊界與例外、使用困難、資安、資料安全、相容性、維護與擴充。不得擅自擴大範圍。
- **T3 每個角色要有不同貢獻**。分析找需求缺口，設計與開發改善解法，審查挑戰假設，QA 驗證正確性，體驗師實際試用，美感評審看視覺品質。依需要選用，略過重複工作。
- **T4 修正不得造成退化**。每次修改後核對原本正確的功能、設計特色與使用者指定的內容，保留原有優點。
- **T5 額外成本必須換到價值**。多花的 Token 和時間須對應到可驗證的品質提升。若長期持平或退步，應改善流程。

### 分階段任務（Goal）

使用者提供目標，由系統規劃並交付整套成果。各階段以同等範圍的單次任務為基準，整體另與專案對話及實際使用需求比較。

- **G1 主動規劃完整方案**。依受眾、使用情境、必要功能、交付物、架構、資料流、相依順序、限制與風險訂出整體驗收標準。區分必要與選配，重大決策交由使用者確認。
- **G2 各階段維持單次任務品質**。每一階段都應具備適用的單次任務能力。拆分後個別成果的品質不得下降。
- **G3 跨階段保持一致**。延續原始需求、已確認決策、視覺與互動、技術架構、資料定義、命名、介面、使用流程和驗收標準，保護先前成果。
- **G4 整體驗收**。完成各階段後，從最終使用者角度驗證整套成果和跨階段流程。不得以各階段分別通過取代最終驗收。
- **G5 自主推進與恢復**。安全時主動接續、有限修正、從中斷恢復並重用有效成果。只有缺少使用者資料、授權或重大決策時才請人介入。
- **G6 避免過度規劃**。階段、角色及技術複雜度應與工作規模相稱。簡單工作可用單一階段，避免不必要的拆分。

### 共用專業能力

- **P1 能力共用**。三種模式都能取得同等的專業指引、領域知識、技能、工具和品質標準。不得把較好的生成能力限定在某一模式。
- **P2 依領域調整指示與行為**。前端重視資訊架構、互動與不同尺寸，簡報重視敘事、構圖與圖解，文件重視閱讀順序與排版，試算表重視資料、公式與操作，程式重視演算法、例外、效能與維護，整合重視相依、一致性與恢復，資安重視權限、資料保護與安全設定。
- **P3 美感隨主題變化**。依品牌、受眾、內容、情境與情緒選擇色彩、字體、構圖、素材與互動。不得跨主題套用同一套設計公式。
- **P4 保護創造力**。指引應協助專業判斷，保留模型選擇解法的空間。審查與修正要保留作品特色，避免把有意義的差異改成制式模板。
- **P5 以成品衡量品質**。直接檢查使用者拿到的成果。流程完整、報告漂亮或測試全過，都不能代替實際操作、閱讀與品質判斷。

### 比較與判定

同題固定模型、思考等級、需求、初始專案、可用工具、技能條件和驗收標準，記錄實際使用的技能、補答與重試。先核對成果正確性、需求涵蓋與可用性。前端美感排名不作為效率比較的主題，視覺交付仍須遵守原則 8。

- 專案對話逐題和同廠原生工具配對。單次任務與 Goal 的品質仍依 T1、G2、G4 檢查，涉及角色交接的效率只和同等工作的競品比較。競品只有單一角色多輪回覆，或無法證明交接時，該項標為「沒驗到」。
- 按角色記錄每次讀入、快取、產出和交接內容，從提出需求算到相同驗收結束。總 Token 為含快取的讀入加產出，快取只計一次。另列時間、重試與人工接續。交接文字長度只能協助找出浪費，不能代替實際用量。
- 每個競品分別計算節省比例（1 − 本次總 Token ÷ 競品總 Token），分開列出勝出和達到 30% 目標的題數。不得以平均值掩蓋退步，或靠漏做驗收、省略失敗成本來取得優勢。

1. 品質持平、成本更高，不能判定為優勢。
2. 品質退化，即使測試全過，仍判定為不符合。
3. 修好自己製造的問題，不計入相對其他模式的品質增益。
4. 單題勝出不能推論整體能力提升，須跨主題、跨領域、重複驗證。
5. 分項標記「符合／部分符合／不符合／沒驗到」並列出依據。沒有實測證據的結果只能標「沒驗到」，不得視為通過。

## 模式優化的接續紀錄

接續三種模式的品質與效率工作時，先讀 [進度與計畫](benchmarks/PROGRESS.md)。同一份檔案保留 P0～P4 全程清單。每輪更新目前位置、改動、證據、未過項目與下一步。P0、P1 完成後接到 P2 單次任務，接著是 P3 整體交付。P4 競品比較從 P2 開始同步留存交接與用量，最後逐家驗證。
