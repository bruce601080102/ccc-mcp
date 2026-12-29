# Changes · 變更摘要

[English](README.md) · [繁體中文](README_ZH.md)

## MemoWagon 1.1.0

- [Use Copilot through VS Code](docs/en/20-built-in-agent.md#use-copilot-through-vs-code) in all three modes and check the quota reported by GitHub. [沿用 VS Code 的 Copilot](docs/ch/20-built-in-agent.md#沿用-vs-code-的-copilot)，三種模式共用模型，分開顯示不同登入來源的額度。
- [Browser sign-in and device codes](docs/releases/1.1.0.md) are available for direct connections. 直接連線可選瀏覽器登入或裝置碼，也能套用編輯器的 Proxy 設定。

## ccc-mcp 1.1.0

- **Shared project history** — Fresh chats can retrieve earlier decisions and corrections across AI tools, with references to the original records. 換聊天室或換 AI，能帶入同一專案的相關決定與更正，並回查來源。
- **Long development sessions** — Project chat can rebuild its working context from prior requests and file references. 長時間開發時，專案對話能依先前需求與相關檔案重建上下文。
- **Benchmarks** — [Compare cross-chat recall](benchmarks/long-context/fresh-memory.md) or [inspect the programs](benchmarks/long-context/chat-efficiency/README.md). 新增跨聊天室、跨 AI 記憶實測與開發排名，附原始回答及程式。

### Delivery and verification · 交付與驗證

- **Task guidance** — The current source selects guidance for the requested deliverable and can use relevant sections of installed Skills. 新增依交付內容選用指引的流程，可取用已安裝 Skill 的相關段落。
- **Verification** — A local slide checker flags potential overlap and out-of-bounds text for visual review. [檢查說明](benchmarks/seven/README.md)涵蓋簡報文字框重疊與超出版面的檢查範圍。
- **Examples** — [Seven briefs](BENCHMARK.md) link to [four-way comparisons](SHOWCASE.md) for Codex and Claude Code. 公開七題原文、四組成品對照與去識別化用量資料。
