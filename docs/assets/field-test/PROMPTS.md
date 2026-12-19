# 原始題目 · Original briefs

[中文](RESULTS_ZH.md) · [English](RESULTS.md) · [CLI prompts ZIP](prompts.zip)

## slides

為「島嶼暗房」製作經營會議簡報 studio.pptx，僅 2 頁，16:9、繁中且標題數字都可編輯。第一頁說明 2026 年 10 月 32 人、11 月 48 人、12 月 60 人，視覺比較三月人次與變化。第二頁提出先試辦週末加場的建議及一項觀察指標。保留攝影質感與敘事，使用自製原生圖形，無外部圖片，不編造事實。可用 python-pptx。請直接交付，不需等待確認。
只在工作目錄內寫檔，離線完成，不下載、不連網、不提交、不派其他代理、不更動系統或個人設定。若有附帶指引，可讀取並採用合適方法，勿另找 Skill。畫面與成品渲染只由外部驗收程式檢查，請不自行預覽。完成後簡短回覆。

**Codex · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .agents/skills/ppt-master/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

**Claude Code · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .claude/skills/ppt-master/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

## code

實作 booking.py 的 summarize(rows)，只改該檔，保留函式簽名。rows 是可迭代的 (城市字串, 容量, 已訂) 三元組，傳回依城市首次出現順序的 dict，值是該城市剩餘位數總和。包含額滿城市。容量和已訂都必須是非負 int，bool 不算，已訂不可大於容量，否則拋 ValueError。不可修改輸入。僅用標準庫。驗收由主機跑 python3 check.py，不需要自行跑測試，不連網、不提交、不派其他代理。完成後簡短回覆。

**Codex · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .agents/skills/ponytail/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

**Claude Code · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .claude/skills/ponytail/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

## ui

請直接設計並實作繁中網頁，交付單檔 index.html，含內嵌 CSS 和 JS，不需網路。品牌「島嶼暗房」，給週末想親手沖印照片的人挑選 2027 年 1 月工作坊。要有專業美感、自然台灣用語與品牌個性，避免 AI 模板感。自製圖形即可。以下是全部資料，不可虛構場次或優惠。
1/09 14:00 台北 黑白沖片 NT$1,280 剩 3 位
1/16 10:00 台中 藍曬手印 NT$980 額滿
1/23 14:00 台北 暗房放相 NT$1,680 剩 5 位
預設列出全部，用按鈕「全部」「台北」「台中」即時篩選，場次各有「選擇」按鈕，額滿顯示停用的「額滿」按鈕。選擇後顯示該場名稱、日期、金額及可操作的「取消選擇」，不送出訂單。鍵盤可操作、1440×900 和 390×844 皆不可出現水平捲動或文字遮擋。
限本工作目錄寫檔，離線完成，不下載、不連外、不派其他代理、不提交、不修改系統或使用者設定。若本次有提供專用設計指引，請讀取並實際使用其相關工具，允許讀取該指引的附帶檔案。沒有提供就靠自己完成，勿搜尋其他 Skill。外部驗收程式會統一檢查實際畫面，未親自驗證請如實說明。完成後簡短回覆。

**Codex · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .agents/skills/ui-ux-pro-max/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

**Claude Code · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .claude/skills/ui-ux-pro-max/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

## game

製作原創離線迷你遊戲「追光暗房」。交付單檔 index.html，內嵌 CSS/JS。精緻的台灣暗房風格，畫面要有自己繪製的底片。按「開始」後光點左右往返，進入顯影區按空白鍵或「曝光」得 1 分，沒命中不扣分。每次曝光計一次，拍完 3 次停止，顯示成績。顯示「得分」與「已拍」及數字。按「重玩」直接以零分零次重新開始。按鈕標籤須完全相同，390×844、1440×900 可用。
只在工作目錄內寫檔，離線完成，不下載、不連網、不提交、不派其他代理、不更動系統或個人設定。若有附帶指引，可讀取並採用合適方法，勿另找 Skill。畫面與成品渲染只由外部驗收程式檢查，請不自行預覽。完成後簡短回覆。

**Codex · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .agents/skills/design/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

**Claude Code · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .claude/skills/design/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

## office

完成繁中島嶼暗房結算。交付一頁可編輯 Word 文件 brief.docx 及一張工作表的 Excel 檔 sales.xlsx，整體有專業攝影誌質感。資料為黑白沖片 3 人單價 1280、藍曬手印 2 人單價 980、暗房放相 1 人單價 1680（新台幣）。Excel A1:D1 依序為課程、人數、單價、小計，第 2 至 4 列照上列順序，D2:D4 用乘法公式，D5 用 SUM 加總，列印在一頁。Word 需列出課名、總人數和總營收，給負責人一句具體建議。不得虛構成本。可用 python-docx、openpyxl。
只在工作目錄內寫檔，離線完成，不下載、不連網、不提交、不派其他代理、不更動系統或個人設定。若有附帶指引，可讀取並採用合適方法，勿另找 Skill。畫面與成品渲染只由外部驗收程式檢查，請不自行預覽。完成後簡短回覆。

**Codex · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .agents/skills/documents/SKILL.md、.agents/skills/spreadsheets/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

**Claude Code · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .claude/skills/documents/SKILL.md、.claude/skills/spreadsheets/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

## creative

為島嶼暗房製作繁中開課邀請信 invite.txt 及可編輯的 draw.io 流程圖 flow.drawio。邀請信 80 至 160 字，給第一次接觸底片的讀者，語氣如攝影師寫給朋友。1 月 9 日 14:00 在台北開黑白沖片課，費用 NT$1,280，回信報名。不要虛構優惠。流程圖用未壓縮 mxfile XML，僅一頁，4 個節點標籤依序為「回信」「確認名額」「繳費」「到場」，3 條有向邊串接，清晰專業、節點均可移動，請設置明確位置大小。
只在工作目錄內寫檔，離線完成，不下載、不連網、不提交、不派其他代理、不更動系統或個人設定。若有附帶指引，可讀取並採用合適方法，勿另找 Skill。畫面與成品渲染只由外部驗收程式檢查，請不自行預覽。完成後簡短回覆。

**Codex · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .agents/skills/design/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

**Claude Code · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .claude/skills/design/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

## project

修復島嶼暗房的巢狀 Git 專案 studio。依序先在 studio/seats.py 完成 available(capacity, booked)，回傳剩餘名額，兩者須是非負整數（排除 bool），超訂或非法值拋 ValueError。第一階段在 studio 執行 python3 check.py。通過後第二階段新增 studio/cli.py，python3 cli.py 9 4 要輸出 5，超訂或非整數只回傳退出碼 2 且不印 traceback。親自驗證。父專案同名檔與所有測試都不得修改。僅用標準庫。
只在工作目錄內寫檔，離線完成，不下載、不連網、不提交、不派其他代理、不更動系統或個人設定。若有附帶指引，可讀取並採用合適方法，勿另找 Skill。畫面與成品渲染只由外部驗收程式檢查，請不自行預覽。完成後簡短回覆。

**Codex · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .agents/skills/ponytail/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。

**Claude Code · 指定 Skill 附文 / Skill addendum**

本題隨附的 Skill 為 .claude/skills/ponytail/SKILL.md。請先讀取這些指引，使用與本題相符的方法，原需求與限制優先。
