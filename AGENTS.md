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
- **A file of the console** (`interfaces/webui_static/`): list it in `index.html` before `app.js`; `tests/test_ui_static.py` checks the list. The console needs a restart (`ccc-mcp ui`) for Python changes.
- **Text a person reads in the console**: it needs a Chinese translation in `i18n.js` and plain words a first-time user understands. A raw error from a program is never shown alone.
- **A test that starts a program or reads a path**: it must also pass on Windows, or skip there on purpose with a reason. A script started by its `#!` line does not run on Windows. Look for an existing helper in `tests/` first (`phase_support.install_fake_cli` skips on Windows; `tests/test_screenshots.py` shows a stand-in that runs on every system).
- **Timing**: a check that a process has finished is made by looking again for a while, as the product's own watchdog does, never by one look right after the event.
- **A test of only how the console looks or is worded**: add its name to `LOOK_TESTS` in `tests/conftest.py`, so GitHub leaves it out. A test that also shows something works or is protected stays on GitHub.
- **Anything that needs a real browser**: use `tests/browser_driver.py`; the user's tests run with an empty user folder, and a browser needs the real one (`real_environment()`).

## ccc-mcp 八條產品原則

1. 讓使用者用最少的操作完成需求，能安全自動判斷的事由系統處理。
2. 快速上手、快速啟動，重用仍有效的分析和驗證結果。
3. 依據需求與證據精準交付，避免重工、重跑已完成階段和無限重試。
4. 以同等驗收品質下的總 Token 不高於直接使用 Codex 或 Claude 為目標，計入重試成本。
5. 第一次使用也能看懂，用日常用語說明安排和必要的選擇。
6. 明確顯示進度、原因、下一步、阻礙與解法，區分可用工具和真正使用的 MCP 與 Skills。
7. 優先使用本機確定性檢查，避免不必要的等待、輪詢與模型呼叫。
8. 任何視覺交付都要有專業美感及自然表達，避免一眼可辨的 AI 模板感。依品牌、受眾與情境安排字體、色彩、留白、資訊層級和互動。保留既有風格，除非明確要求改版。介面必須在實際尺寸操作並檢視，簡報與文件須逐頁檢視渲染結果，圖表須核對數據與可讀性。沒有視覺證據時明示尚未驗證，不能只憑編譯或檔案產生就宣稱通過。
