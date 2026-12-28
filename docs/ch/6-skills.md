# 6. 安裝與使用 Skill

Skill 是角色可參考的指引。每份 `SKILL.md` 都可附參考檔、腳本或資產。載入指引不會自動安裝 CLI 或執行腳本。

## 安裝與管理

```bash
memowagon skill install ./my-skill
memowagon skill install https://example.com/my-skill.zip
memowagon skill list
memowagon skill remove my-skill
```

Skill 全域安裝在 `~/.memowagon/skills/<id>/`，所有專案共用。內容可能送給 AI，請只安裝信任的來源。

Web 控制台側邊欄的「技能與 MCP」頁（第四個項目）可探索 Claude Code／Codex 的本機 Skills，勾選多個後一次安裝給所有專案，也能查看與移除已安裝項目。移除會影響之後所有專案的交接，頁面會要求輸入確認文字；來源資料夾不會刪除。同一頁也能為單一專案安裝 MCP 伺服器（見下文）。

## Skill 何時可見

一般指引可在 `bootstrap_project`、`get_context` 與派工的 `available_skills` 查看。系統會按需求挑選視覺指引，開啟專案時不會預載整套。執行紀錄中的「派工包含 Skill 正文」只代表指引進入該步請求。實際執行工具要看呼叫紀錄。

### 視覺任務不用先安裝 Skill

直接描述要交付的成果。聊天依當次訊息判斷，分階段任務依該階段的標題、範圍與產出判斷。舉例來說，把 PDF 整理成簡報只需要簡報指引。後端階段不會因為整體計畫提到簡報就載入它。

| 成果 | 系統認得的指引範例 | 內建檢查重點 |
| --- | --- | --- |
| 網站或介面 | `ui-ux-pro-max`、`impeccable` | 實際操作主要流程，檢查寬螢幕與窄螢幕 |
| 簡報 | `ppt-master`、`presentations`、`slides` | 逐頁查看內容、層次、對齊和遮擋 |
| 試算表、PDF 或 Word | `spreadsheets`、`pdf`、`documents` | 逐頁或逐工作表檢查數字、單位和可讀性 |
| 橫幅、海報或圖表 | `banner-design`、`design` | 依呈現尺寸檢查焦點、裁切與標示 |

每種成果最多挑一份可讀的指引，相同指引只傳一次。優先使用 MemoWagon 安裝的版本，再找該次執行工具的全域目錄。Codex 使用 `~/.codex/skills` 和 `~/.agents/skills`，Claude Code 使用 `~/.claude/skills`，Copilot 使用 `~/.copilot/skills` 和 `~/.agents/skills`。系統依已知的資料夾名稱比對，不會把專案附帶的檔案自動當作指引。聊天用 `/名稱` 或任務已指定 Skill 時，以你的選擇為準。

系統會在原本的對話、規劃與角色交接中保留需求，依使用情境補上成果與驗收重點，不另請 AI 改寫一次。即使是新檔案格式也會套用。視覺工作按交付物選指引，保留所選指引的做法與檢查清單。若明確指定只由外部驗收，畫面會保留待驗證。紀錄分別顯示提供過的指引與有成功回傳的腳本。

Codex 或 Claude 在本機自動選到長篇手冊時，會先提供操作與檢查章節，並列出可按需查閱的其他標題。紀錄會標明「只提供相關章節」。同一對話中換了所需章節，就會重新提供。明確指定的指引不做這項節選。

其他工作可依 MemoWagon 已裝技能的資料夾名稱，或在 SKILL.md 開頭的設定區加上 `triggers: 星圖儀, planetarium` 來配對。可用「不要使用 Skill」關閉自動選取。既有工作流程若沒有配對結果，仍會採用未設定觸發詞的通用指引。交接有容量限制時可改附路徑。

分階段驗收會核對每個階段最後一次製作後的預覽與檢視說明。介面需要桌機與手機尺寸和操作結果。簡報還會比對頁數，指定可編輯圖表時會檢查圖表與內嵌資料。這些檢查無法自行判斷美感。

沒找到合適指引時，仍依受眾、品牌、內容與使用情境安排版面和文字。規劃與審查共用內建標準。缺少實際檢視證據時，仍須標明尚未驗證。

Context 太大時，MemoWagon 會先省略 Skill 全文、保留名稱和說明；若仍超過設定的預算，會拒絕派工而不是默默裁切關鍵 Context。詳見[可靠性與安全邊界](7-reliability-and-security.md)。

## 額外檔案與執行限制

| 安裝來源 | 帶入的檔案 |
| --- | --- |
| 本機資料夾 | 整個資料夾及子目錄 |
| ZIP | 第一個找到的 `SKILL.md` 所在資料夾 |
| 單一 `SKILL.md` URL | 只有該 Markdown 檔 |

只有 Skill 文字會被放進 Context；其他檔案以安裝路徑供 agent 自行讀取。Claude Code adapter 沒有 Bash 工具；Codex 的 shell 也受 sandbox 及 PATH 限制；ChatGPT 角色只能使用 MemoWagon 提供的 MCP 工具。因此 Skill 中的「執行某指令」不是保證能完成的動作。

Skill 不會把第三方 MCP 一起安裝或暴露給被派工的 agent。若需要圖譜、記憶等 MCP，讓 ChatGPT PM 以自己的 connector 取得資料，再用可驗證的文字與檔案證據交給下游角色。

## 多層 Skill：SKILL.md 導向其他文件

`SKILL.md` 可以把 agent 導向更深的檔案（`SKILL.md` → `references/level2.md` → `references/deeper/level3.md`），但有三條規則決定它行不行：

1. **相對路徑是相對於 Skill 的 `path`，不是專案。** agent 的工作目錄是專案，所以請在 `SKILL.md` 寫明「以下路徑相對於本 skill 在 `available_skills` 的 `path`」。
2. **只有 `SKILL.md` 的文字會被內嵌，更深的檔案要 agent 自己去讀。** Claude Code（`Read,Glob,Grep`）與 Codex（唯讀沙箱）可以讀檔；ChatGPT 角色需要先把 skills 資料夾開成讀取根目錄（`memowagon --project <id> config read-root skills ~/.memowagon/skills`，再用 `read_workspace` 的 `root_id: skills`）。腳本不會被代為執行（見上）。
3. **設了 `context_token_budget` 時，Skill 本文最先被省略**，第 1 層也會跟著消失。

現成的測試在 [`examples/skills/demo-multilevel-skill`](../../examples/skills/demo-multilevel-skill/SKILL.md)：暗號 `MULTILEVEL-OK-9c41` 只存在於最深一層，所以 agent 要讀完三層才說得出來。

```bash
python -m pytest -q tests/test_skills_multilevel.py          # 參照鏈可解析、暗號只在第 3 層（不需 agent）
memowagon skill install examples/skills/demo-multilevel-skill
memowagon --project <id> context show                          # available_skills 內看得到此 skill 與其絕對路徑
```

實際執行並通過的 ChatGPT 對話：[分享的對話](https://chatgpt.com/share/6adb126e-2154-83ec-9364-d5a10e06024f)。agent 讀完三層並回報了暗號。

通過時 ChatGPT 的回覆大致如下（節錄）：

```
`hello1.txt` 已成功建立並驗證內容
* 專案： `meeting-test`
* 檔案： `hello1.txt`，內容： `Hello1`
* SA： 已讀取三層 multilevel skill
* SD/RD： 已執行實作
* REVIEW： 已通過，任務狀態：COMPLETED
* 檔案內容經 MemoWagon `read_workspace` 實際讀取確認
* 三層 Skill 驗證通過，暗號 `MULTILEVEL-OK-9c41`
* 原有檔案未遭覆蓋；未執行 push、merge 或 deploy
```

再用真實流程提需求：「multilevel canary：建立 hello.txt，內容為 Hello」。通過條件：`multilevel_canary.txt` 內有暗號，且 `memowagon --project <id> task result` 的該角色 `summary` 也有暗號。

## MCP 伺服器：讓派出的 agent 即時呼叫本機 MCP

預設情況下，MemoWagon 派出的 agent 不帶任何 MCP（Claude Code 用 `--strict-mcp-config` 加空清單，Codex 用 `--ignore-user-config`）。要讓某個專案的 agent 用本機的 stdio MCP 伺服器（例如 codebase-memory-mcp），可從終端機或本機 Web 控制台安裝：

### 必須事先設定：ChatGPT 自己做不到

系統會自動探索候選項目，但安裝仍由操作者決定。在完成下面步驟之前，ChatGPT（以及所有被派出的 agent）都用不到這個 MCP，只會改讀原始碼；ChatGPT 無法自己安裝或建立索引，而且它能呼叫的工具裡也永遠不會有一個獨立的「codebase-memory」工具。

1. **這個工具必須在你的終端機能執行。** 以 codebase-memory-mcp 為例，`codebase-memory-mcp --version` 要能成功（它若在 conda/venv 裡，請先啟用）。
2. **替專案做好前置準備。** codebase-memory-mcp 只能回答它已索引過的 repo：`codebase-memory-mcp cli index_repository '{"repo_path":"/path/to/project"}'`。
3. **安裝到你要的範圍**：可在 Web 控制台「Skills 與 MCP」選取候選項目、驗證並勾選工具，安裝到單一專案；也可在終端執行 `memowagon --project <id> skill install mcp codebase-memory`（單一專案）或不加 `--project`（所有專案）。CLI 可用 `--tools` 只啟用你能接受的工具。
4. **重新啟動 `memowagon connect`，再到 ChatGPT 重新整理這個連線的工具清單**（或開新連線／新對話）；ChatGPT 會快取工具清單。
5. **檢查：** 請 ChatGPT 列出它的 MemoWagon 工具（必須看到 `call_installed_mcp_tool`），再請它使用 MCP，並用 `memowagon mcp calls` 確認。`bootstrap_project` 也會回報 `installed_mcp`，在沒有安裝時會要 ChatGPT 告訴你需要做這些設定。

第 3、5 步與日後管理安裝會用到的指令：

```bash
memowagon skill install mcp codebase-memory                  # 沒有 --project ＝ 全域：所有專案的 agent 都拿得到
memowagon --project <id> skill install mcp codebase-memory   # 只給這個專案
memowagon skill install mcp codebase-memory --tools search_graph,get_architecture   # 只啟用部分工具
memowagon mcp list                                           # 全域與專案安裝、MCP 客戶端設定，以及找到的本機 MCP 執行檔
memowagon --project <id> mcp list                            # 該專案的 agent 實際拿到的（每個標示 global／project）
memowagon mcp calls                                          # ChatGPT 經由 MemoWagon 做過的 MCP 呼叫證據（參數摘要與結果狀態，不含回傳內容）
memowagon mcp remove codebase-memory                         # 移除全域安裝
memowagon --project <id> mcp remove codebase-memory          # 移除該專案自己的安裝
```

範圍規則在每個指令都一樣：只有明確寫出的 `--project` 才會縮小範圍，絕不從目前所在目錄猜測，因為全域安裝等於把工具授權給所有專案。專案安裝了與全域同名的伺服器時，對該專案而言以專案的為準（包含它自己啟用的工具清單）。專案無法移除全域安裝；請不加 `--project` 來移除。

安裝時會先確認指令存在、完成真正的 MCP 握手，列出它提供的工具（附唯讀標示），並記下指令的**完整路徑**。如果這個指令只有在 conda/venv 環境裡才找得到（例如 `conda activate stock311` 之後才行、`base` 不行），請在已啟用該環境的終端機執行安裝，或用 `--command /完整路徑`；因為路徑已被記下，之後啟動的 `memowagon connect` 與 worker 不需要再啟用該環境。名稱可以是客戶端對該伺服器的命名，或指令名稱（加不加 `-mcp` 皆可）。

這會改變什麼、不會改變什麼：

- **三種 provider 都支援。** Claude 以 `--mcp-config` 傳入並只放行啟用的工具（`--allowedTools`）；Codex 以 `-c mcp_servers.<名稱>.*` 覆寫傳入，搭配 `enabled_tools`，再加上 `required=true`（伺服器可能要數秒才啟動，例如 codebase-memory-mcp，否則 Codex 會在沒有工具的情況下開始這一輪）與自動核准（這個流程使用 `-a never`，Codex 會拒絕任何需要核准的 MCP 呼叫）。兩者都已用真實的 codebase-memory-mcp 驗證。ChatGPT（PM 對話以及任何 `chatgpt` 角色）不是 MemoWagon 啟動的程序，沒辦法交給它一份設定，所以改由 MemoWagon 的兩個工具轉接：`list_installed_mcp_tools` 與 `call_installed_mcp_tool`。呼叫由 MemoWagon 自己執行，且只限操作者已啟用的伺服器＋工具組合；請求內容無法新增伺服器、指令或工具。伺服器在呼叫之間會維持執行（每個專案一個程序，閒置 5 分鐘後關閉），所以只有第一次呼叫要等啟動。回傳內容視為不可信的資料。因為只有一份安裝與一份啟用工具清單，Claude、Codex、ChatGPT 三者用的是同一個 MCP、同一種方式。
- **起不來的 MCP 不會擋住整步。** Codex 遇到某個伺服器啟動失敗時根本不會開始；MemoWagon 會不帶那一個再跑一次（只一次），並在回報開頭寫明沒有用到哪個工具。一直起不來就到「技能與 MCP」頁移除它。
- **套用到該專案所有角色（SA、SD/RD、REVIEW，以及 ChatGPT PM）。** 包含唯讀角色：MCP 工具能做什麼取決於該伺服器，與角色的唯讀檔案工具無關。請檢視安裝時列出的工具清單（`read_only: false` 的工具，例如會刪除索引的），並用 `--tools` 只啟用你能接受的。
- **該專案的 Claude 不再帶 `--safe-mode`**，因為 `--safe-mode` 會連 MCP 伺服器一起關掉。它原本關閉的項目改成逐項關閉：設定與 hooks（`--setting-sources ""`）、skills（`--disable-slash-commands`）、`CLAUDE.md` 與自動記憶（環境變數）。沒有安裝 MCP 的專案不受影響，仍使用 `--safe-mode`。
- **可從本機 CLI 或 Web 控制台安裝。** 控制台的「Skills 與 MCP」頁會列出 MCP 客戶端設定，以及 PATH、執行 MemoWagon 的 Python 環境或專案 `.venv` 裡名稱像 MCP 的執行檔。選取候選項目後才會啟動它驗證工具，再由操作者勾選要啟用的工具；單純探索不會執行或安裝。其他名稱或完整路徑可用「依名稱安裝」。沒有對應的 MCP 安裝工具，專案的 `settings.json` 也不是這個設定的匯入來源，所以 ChatGPT 或儲存庫裡的檔案都無法加入一個會在派工時被執行的指令。客戶端設定裡的環境變數一律不會被複製。
- 不支援遠端（HTTP）伺服器；指令必須啟動 stdio 伺服器。

[`examples/skills/demo-mcp-skill`](../../examples/skills/demo-mcp-skill/SKILL.md) 是 canary：提需求時說「mcp canary」；有 MCP 的 agent 會回報真實的專案名稱，沒有的必須回報 `MCP-UNAVAILABLE` 並列出它實際擁有的工具。

實際畫面長這樣：ChatGPT 透過 MemoWagon 使用已安裝 MCP 的真實對話：[分享的對話](https://chatgpt.com/share/6adb5730-df44-83e8-aa53-78a5e9504920)。即使看到這樣的對話，也請用 `memowagon mcp calls` 確認呼叫真的發生過。

## 內建技能

**技能與 MCP** 頁有一份短清單，MemoWagon 可以幫你把它們裝進 Claude Code（`~/.claude/skills/`）和 Codex（`~/.agents/skills/`），也就是 `npx skills add <repo> --skill <name> -a claude-code|codex -g -y` 使用的位置。第一個是 [ppt-master](https://github.com/hugohe3/ppt-master)，用來做可編輯的 PowerPoint 簡報。

這一頁也會找出 GitHub Copilot 的技能（`~/.copilot/skills/`），以及 VS Code 幫你存的 Copilot 提示檔（VS Code `User/prompts` 資料夾裡的 `*.prompt.md`）。打開一個，在「也給這些工具用」下面按 **Claude Code**、**Codex** 或 **GitHub Copilot**，就會複製過去。提示檔會在複製時轉成 SKILL.md：Copilot 專用的設定（agent、model、tools）會拿掉，原本 VS Code 會問你的 `${input:…}` 改由 AI 直接問你。那個工具裡如果已經有另一個同名但內容不同的技能，不會被覆蓋。

- Node 22.20 以上時，實際執行的就是那條 `npx skills` 指令，並關閉它的使用回報。Node 較舊時，MemoWagon 用 git 只抓該技能的資料夾，複製到同樣的位置；這樣裝的版本 `npx skills update` 不會認得。
- 需要 Python 套件的技能，會在 MemoWagon home 的 `skill-env/` 下有自己的環境，不動到你原本的 Python。MemoWagon 會在安裝好的 `SKILL.md` 加一段說明，指出要用哪個 Python 執行它的程式。
- 安裝會下載並執行第三方程式，所以會先詢問並列出要做什麼。只有你能在控制台安裝，任何 AI 工具都不行；只能安裝清單上的技能。
- 重新安裝或移除時，舊資料夾會搬到 MemoWagon home 的 `skill-backups/`，不會刪除。
- 安裝後在 **對話** 分頁打 `/ppt-master` 使用，或直接在 Claude Code、Codex 裡用。工作流團隊的角色無法執行技能的程式。從專案對話直接使用技能時，Codex 預設可連網。

**搜尋。** 同一區有搜尋框，查的是公開目錄 [skills.sh](https://skills.sh)（`npx skills find` 用的那個），只送出你打的字，最多列 10 筆，附來源與安裝次數。點 **安裝** 後，視窗會顯示要裝到哪裡。任何人都能在該目錄發布，安裝前請先看過說明。搜尋到的技能，只有你勾選時才安裝它的 Python 套件。同名技能不會在沒詢問的情況下被取代，舊的一份會保留在備份。

## 讓 ChatGPT 使用技能

ChatGPT 在網頁上，無法執行技能裡的程式。在 **技能與 MCP** 頁，對某個技能勾選 **允許 ChatGPT 請這台電腦上的 AI 執行這個技能**，並選由哪個 AI 執行（Claude Code，或沒有網路的 Codex）。之後 ChatGPT 可以在 `bootstrap_project` 的 `runnable_skills` 看到它，並呼叫 `run_skill`，帶上技能名稱和用白話寫的需求。這次執行就是「對話」分頁的一個一般對話，你可以看，也可以停止；它在有寫入權限的專案資料夾裡執行，一次只跑一個，限制和一般對話相同（不能 `git push`，不能用 MemoWagon 指令列）。ChatGPT 再用該次的 `chat_id` 呼叫 `run_skill` 讀結果：回答和改動的檔案。進行中時，**任務**頁會列出這次執行：計時、已做的步驟數與最新一步，並有按鈕到「對話」分頁開啟它；`run_skill` 也會回傳同樣的 `progress`，ChatGPT 能告訴你進度到哪。結束的執行會再列兩小時。

- **由你逐一決定。** 預設全部不允許，只有控制台能允許或取消。允許之後，ChatGPT 使用該技能**不會每次問你**，所以只允許你信任的技能。Claude Code 在這裡沒有沙盒，ChatGPT 的要求也可能來自沒人檢查過的網頁或文件。
- 實際執行的就是你允許的那一個技能；專案資料夾裡同名的技能不會取代它。
- ChatGPT 要重新整理連線的工具（重啟 `memowagon connect`，再到 ChatGPT 重新整理）才看得到新工具。
- ChatGPT 無法替執行附加檔案，資料要寫在需求裡。要用檔案，請用「對話」分頁的附加檔案按鈕。

## ChatGPT 直接使用純文字技能

只有文字、不需要執行程式的技能，卡片上有 **ChatGPT 對話可以直接使用**。勾選並確認後，ChatGPT 和各專案的 AI 角色可依任務取得它的 `SKILL.md`。勾選本身不會執行任何程式。需要執行程式的技能（例如 `ppt-master`）沒有這個選項，因為 ChatGPT 無法在你的電腦上跑程式，只能允許它請本機 AI 代為執行。

## 搜尋並安裝 MCP 伺服器

**技能與 MCP** 頁可以搜尋 MCP 官方目錄（只比對名稱），選一個裝到所選專案：下載並啟動檢查後，由你勾選 AI 可用的工具。支援 npm（`npx`）與 PyPI（`uvx`，沒有時裝到 MemoWagon 自己的獨立環境）上的本機 stdio 伺服器；遠端伺服器、容器，以及必須用環境變數提供金鑰的伺服器目前不支援。任何人都能發布到目錄，安裝前請先看過來源。結果依 GitHub 星數排序（只有發布者與原始碼庫擁有者相符的星數才用來排序；可安裝的排前面）。技能是否「純文字」由它的檔案與說明內容判斷：有程式檔就不能直接分享；說明裡要求執行指令的會提醒你。只用一般句子描述要用某個工具的情況可能判斷不出來。
