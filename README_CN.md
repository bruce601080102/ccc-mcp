<h1 align="center"><img src="src/ccc_mcp/vscode/icon.png" width="38" height="38" align="absmiddle" alt=""> MemoWagon<a name="换-ai不用从头讲"></a></h1>

<p align="center">
  <img src="docs/assets/readme/badges.svg" width="316" alt="Python 3.11+ · MCP stdio / HTTP · MIT">
</p>

<h3 align="center">换 AI 接手，不用重讲需求。</h3>

<p align="center">Claude Code 与 Codex 的本地工作台。<br>
新对话自动找回项目决策和原文出处。<br>
<strong>单次任务</strong>分配开发、审查和测试角色。<br>
<strong>Goal</strong> 先规划，分阶段实现，整体验收。</p>

<p align="center"><strong>少用 37.8% Token · 少等 11.7%</strong><br>
<sub><a href="#计费函数的-token-与耗时">计费实测</a> · 项目对话与原生 Claude Code 均为 34/34</sub></p>

<p align="center"><a href="README.md">English</a> · <a href="README_ZH.md">繁體中文</a> · <strong>简体中文</strong> · <a href="#快速开始">安装 ↓</a></p>

<p align="center">
  <a href="docs/assets/readme/handoff-cn.gif">
    <picture>
      <source media="(max-width: 640px)" srcset="docs/assets/readme/handoff-cn-mobile.gif">
      <img src="docs/assets/readme/handoff-cn.gif" width="800" alt="三次新对话。Codex 记下手续费 17 元与退款下限 0 元，Claude Code 把手续费改为 23 元，最后 Codex 列出两笔来源，写出 47 与 0 的验收案例。">
    </picture>
  </a>
  <br>
  <sub>同一个项目，三次新对话。繁体界面，简体提问和字幕，已剪去等待时间。<a href="docs/assets/readme/handoff-cn.png">静态图</a></sub>
</p>

**只改了手续费，退款下限没变。** 70 元的票退 47 元，19 元的票退 0 元。最后一个对话只给票价，没重贴规则。

## 快速开始

准备好 Python 3.11+ 和 Git，在虚拟环境中运行以下命令。按钮名称沿用繁体中文界面，使用手册和架构图为繁体中文。

```bash
pip install -U memowagon
memowagon ui
```

1. 打开终端显示的本地网址，在「設定 → 本機 AI 工具」里安装并登录 [Claude Code 或 Codex](docs/ch/1-install-and-sign-in.md)。想切换工具就登录两个，只用一个也可以分三次对话试试。
2. 在「專案」中新建 `ticket-demo`，选择一个可信的空文件夹，保持允许编辑，然后打开「對話」。如果添加的是已有文件夹，请先在项目页点击「啟用寫入」。

**数据会去哪里？** MemoWagon 把项目记录存在本地。使用云模型时，服务商会收到工作所需的内容，并计入你的账号用量。本地工具执行命令时可能访问项目以外的文件。[权限与数据](docs/ch/7-reliability-and-security.md)

<details>
<summary>各平台安装与更新方式</summary>

准备好 [Python 3.11 以上](https://www.python.org/downloads/) 和 [Git](https://git-scm.com/downloads/)，在虚拟环境运行两行命令。

**macOS / Linux**

```bash
python3 -m venv ~/.venvs/memowagon
source ~/.venvs/memowagon/bin/activate
pip install -U memowagon
memowagon ui
```

**Windows PowerShell**

```powershell
py -3 -m venv "$HOME\memowagon-env"
& "$HOME\memowagon-env\Scripts\python.exe" -m pip install -U memowagon
& "$HOME\memowagon-env\Scripts\memowagon.exe" ui
```

之后在 macOS 或 Linux 先运行上面的 `source` 再运行 `memowagon ui`，Windows 只需运行最后一行。

在原本的虚拟环境运行 `pip install -U memowagon`，再重新启动控制台。MemoWagon 会沿用原有的项目数据和记录。

</details>

## 自己开三个新对话试试

在同一个项目里使用「專案對話」模式。每次先点「新對話」，再到「模型設定」选择工具。以下三句就是演示中的原话。

**1 · Codex**

> 记住退票规则：每张票扣 17 元手续费，退款最低 0 元。先不要改文件。

**2 · Claude Code**

> 退票手续费改成每张 23 元，其他规则照旧。不要改文件。

**3 · Codex**

> 按照项目最新退票规则，为票价 70 和 19 各写一个 Python assert。函数叫 refund(price)。只返回两行，不改文件。

这是实录中 Codex 写出的两行验收案例，没有运行。

```python
assert refund(70) == 47
assert refund(19) == 0
```

**算出 53 元或负 4 元？** 前者要查是不是还在扣 17 元，后者要查有没有漏掉退款下限。回答上方的「已帶入相關專案紀錄」会列出传给模型的编号。从侧栏打开旧对话，核对网址末端的编号，就能回看当时的原文。

<details>
<summary>查看两段对话原文与录制条件</summary>

- [CHAT-b26ebfda65cc · Codex 记下手续费与下限](docs/assets/readme/handoff-cn-source-1.png)
- [CHAT-2eabe7d7b9f0 · Claude Code 只更新手续费](docs/assets/readme/handoff-cn-source-2.png)

录制时用空文件夹，没有旧对话或项目规则文件，沿用[项目记忆的默认设置](docs/ch/18-chat.md)。依序使用 Codex GPT-6.1 Terra → Claude Code Haiku 5.5 → Codex GPT-6.1 Terra，思考等级均为 low。编号能核对 MemoWagon 带入了哪些记录，无法判断模型如何采用每一笔，也未排除其他记忆来源。

手机画面在同一项目里重新打开这三次对话录制，保留了模型的原始回复。

</details>

## 怎样接入现有工作流？

**可以继续用终端或 App。** 演示使用 MemoWagon 的项目对话，发送消息时会自动查找相关记录。在终端用 [Claude Code](https://code.claude.com/docs/en/mcp) 或使用 [Codex App](https://developers.openai.com/codex/mcp/) 时，可以[连接 MemoWagon 本地 MCP 服务器](docs/ch/mcp-clients.md)，指定同一个已登记的项目，无需一直开着控制台。

本地 MCP 也能写入数据，请只连接可信的客户端。可以在刚才的项目试试这句话。

> 请用 MemoWagon 的 `get_context`，project_id 填 `ticket-demo`，query 填 `退票规则`。列出原始规则、后来的变更和各自的来源编号。

也能用 `get_work_overview` 查进度。外部工具要实际调用 MCP 才能取得记录。MemoWagon 可以查回自己保存的项目历史，不会自动导入其他 App 的私人对话。固定规范可以继续写在 `AGENTS.md`，想知道哪次讨论改了规则，再回查对话。

## 跨对话实测

### 切换 AI 后再换回原来的工具

另一次测试用发货和月报核对 9 个细节。每个情境都在同一项目开三个新对话，明确要求记住规则，两个场景一共更正两次，切回原工具就立刻提问。**每个方向各跑一次。**

| 运行方式 | 换回 Codex | 换回 Claude |
| --- | ---: | ---: |
| **MemoWagon** | **9/9** | **9/9** |
| 原生工具 | 0/9 | 6/9 |
| Orca | 0/9 | 7/9 |
| Vibe Kanban | 0/9 | 7/9 |
| Paperclip | 0/9 | 7/9 |
| OpenHands | 0/9 | 6/9 |

这次 MemoWagon 在两个方向都找回 9 项细节。另有[同一个 AI 穿插闲聊与岔题的测试记录](benchmarks/long-context/diagnostic-rooms.csv)。

Codex Terra 和 Claude Haiku 5.5 都打开内置记忆。0/9 代表九项都回答“未知”。Paperclip 使用本地设置，未接外部记忆服务。

<details>
<summary>20 组排名、测法与逐笔回答</summary>

<p align="center"><a href="docs/assets/readme/memowagon-memory.zip?raw=true"><img src="docs/assets/readme/memory-report-cn.svg" alt="下载跨对话实测报告 · 20 组比较，120 个对话 · ZIP" width="348"></a></p>

下载后解压，打开 `report.html` 即可离线比较。原始数据也收在同一份 ZIP。

- [测法与记忆设置](benchmarks/long-context/fresh-memory.md)
- [20 组正确性、Token 与速度排名](benchmarks/long-context/fresh-memory-ranking-20.csv)
- [Codex 接回的回答](benchmarks/long-context/fresh-memory-reverse-turns.csv)
- [Claude 接回的回答](benchmarks/long-context/fresh-memory-turns.csv)

</details>

### 同一个 AI，100 个项目

改过规则，中途聊了别的，换个对话再问，还能答对吗？每组都用 Claude Haiku 5.5（low），在 100 个空白项目中开启 322 个对话。每题只看最后一次回复，去掉首尾空白后，答案和指定格式都对才算命中。

| 运行方式 | 严格答对 | 命中率 ↑ | 总 Token ↓ | 累计秒数 ↓ |
| --- | ---: | ---: | ---: | ---: |
| **MemoWagon** | **91/100** | **91%** | **1,571,686** | **593.53** |
| Orca | 19/100 | 19% | 7,493,798 | 1,812.58 |
| Paperclip | 15/100 | 15% | 9,257,053 | 2,106.27 |
| Vibe Kanban | 13/100 | 13% | 9,392,857 | 2,016.18 |
| Claude Code | 11/100 | 11% | 6,391,604 | 1,540.10 |
| OpenHands | 9/100 | 9% | 7,600,066 | 1,747.63 |

**MemoWagon 有 91 题完全符合。** 另有 6 题内容正确，但格式不同或多了解释。剩下 3 题答错，例如找回了满 720 元包邮的规则，模型却回答 650 元也包邮。

**测试限制**　对照组额外的工具限制拦截了部分文件查询和记忆操作，四款竞品也有部分时段同时运行。用量和时间包含中断与补测，排名只代表本次配置。

[测试方法与排除受干扰题目后的结果](benchmarks/performance/rooms100/competition/README.md) · [六组逐题回答](benchmarks/performance/rooms100/competition/pairs.csv)

## 计费函数的 Token 与耗时

用 Claude Haiku 5.5 写同一个 Python 计费函数，输入分成 6 笔和 706 笔，各跑默认和指定 `ponytail` Skill。两边都通过 **34 项独立验算**。

| 四种条件合计 | Token | 秒数 |
| --- | ---: | ---: |
| 原生 Claude Code CLI | 363,061 | 61.83 |
| MemoWagon 项目对话<br>（两轮平均） | 225,654 | 54.59 |

项目对话平均**少用 37.8% Token、少等 11.7%**。8 次配对都更省，6 次更快。另两次都是长版、未指定 Skill，分别**慢 2.02 秒与 1.45 秒**。

原生每种条件各跑一次，沿用较早的并行批次。项目对话按顺序跑了两轮，都与这批数据比。工具往返与重试都计入，缓存输入只算一次。约 94% 的 Token 差额来自缓存读取，账单差额要看定价。这里比较整套运行方式，无法单独算出记忆功能的影响。

<details>
<summary>查看逐次用量与回复</summary>

[完整开发实测](#开发实测) · [三种模式](#web-控制台) · [逐次用量](benchmarks/long-context/chat-efficiency/runs.csv) · [逐条回复](benchmarks/long-context/chat-efficiency/replies.csv)

</details>

## Web 控制台

![MemoWagon 月夜列车。摄影师对准列车，乘客提着行李等车。](docs/assets/readme/express.png)

**今天要改一个数字，还是把整套订票流程做完？** 在同一个项目里，工作范围决定要用哪种模式。

| 模式 | 同一个订票项目，可以这样用 |
| --- | --- |
| [项目对话](docs/ch/18-chat.md) | 把退票手续费改成 23 元，核对两张票的退款金额。 |
| [单次任务](docs/ch/14-ai-team-and-roles.md) | 做好退票功能，请另一个角色审查低票价、重复提交和退款失败的处理方式。 |
| [分阶段任务](docs/ch/15-goal-planner.md) | 用 Goal 规划整套网站，批准后逐段实现，最后走完订票、领票到退票的流程。 |

默认模式是项目对话。一个对话正在修改文件时，可以在新对话中选择「只提問」。如果 Goal 正在运行，点击进度旁的「暫停目標」就能先停下来。

切换到「智慧判斷」时，控制台在本地建议做法，这一步不消耗模型额度。要把讨论转成任务，确认提案就能带着原来的需求继续。

<a href="docs/assets/readme/architecture-zh.svg">
  <picture>
    <source media="(max-width: 640px)" srcset="docs/assets/readme/architecture-zh-mobile.svg">
    <img src="docs/assets/readme/architecture-zh.svg" alt="MemoWagon 架构图。控制台或 MCP 接收需求，三种工作模式共用本地项目记忆，按需带入相关记录并写回改动。任务经过开发、测试、审查和适用的体验检查后交付。">
  </picture>
</a>

<details>
<summary>再试一题 · 周六发货</summary>

**如果 Claude 改了发货日，Codex 会知道吗？**

在同一个项目开三次新对话，试试这三句。

> **Codex**　每箱装得下 17 件，要预留 2 件的空间。周末不发货。<br>
> **Claude**　改成周六也发货，周日照常休息。<br>
> **Codex**　周六寄 46 件，至少要几箱？

**预期结果**　周六能寄，至少 4 箱。每箱实装 15 件，前三箱装完还剩 1 件。

</details>

<details>
<summary>沿用 VS Code、Copilot、Skill 和本地模型</summary>

**1.1.1 新功能**　Claude Code 或 Codex 提供逐次用量时，可查看每次读取有多少来自缓存。Copilot SDK 有数据时显示 AI 点数，缺少用量数据时不再显示 0 Token。[查看更新说明](docs/releases/1.1.1.md)

[沿用 VS Code 的 Copilot](docs/ch/20-built-in-agent.md#沿用-vs-code-的-copilot)，在 MemoWagon 选模型、查看剩余额度。模型请求由 VS Code 发送。

**已经在用 VS Code 或 Copilot？** [沿用现有的 Hook、MCP、技能和项目指示](docs/ch/20-built-in-agent.md#沿用-vs-code-和-copilot-設定)，三种工作模式都能用。

在 [Codex 接上 Ollama 或 LM Studio](docs/ch/1-install-and-sign-in.md)，本地模型也能共用项目记录。

在[技能与 MCP](docs/ch/6-skills.md)选一次要共用的 Skill，或把 VS Code 的 Copilot 提示文件转成技能。[内置助手](docs/ch/20-built-in-agent.md)也能导入 VS Code Copilot JSON 里的自定义模型群组。

到[设置 → 备份](docs/ch/5-configuration.md#個人化-harness匯出與匯入)，把技能、MCP 设置和团队模板打包成一份 ZIP。到另一台电脑预览、导入，再接上本机的账号和工具。

也可以通过 MCP 从 [ChatGPT](docs/ch/2-connect-chatgpt.md) 或[其他客户端](docs/ch/mcp-clients.md)接手同一个项目。

</details>

<details>
<summary>已经有 AI 和 Skill，还需要什么？</summary>

| 你现在的做法 | MemoWagon 能替你省下哪一步 |
| --- | --- |
| 让两个 CLI 互相调用 | 换新对话时，自动找回同项目的相关决定。从来源编号核对这次采用哪一版规则。 |
| 用 OpenHands 等工具分工 | 在同一个任务看改动、测试和各角色的用量。体验师发现操作问题时，能带着截图和步骤创建修正任务。 |
| 把规格记在 Notion 或文档里 | 文档照常维护。对话里刚改、还没写进文档的决定，也能在同一项目被找回。 |
| 直接用原生 AI 加 Skill | 在项目对话输入 `/` 选技能，直接处理小改动。需要独立审查时，确认提案就能带着原需求开任务。 |

[三种模式的工作流程](docs/ch/4-workflow.md) · [开发故事](docs/ch/why-memowagon.md)

</details>

## 同一份需求，两张车票

[同一份订票网站需求](docs/assets/rail/brief.txt)，两边都能切换月夜与夕照班次、计算票价、领票再重选。点击图片可放大。

| 原生 Claude Code | MemoWagon |
|:---:|:---:|
| [![原生 Claude Code 的夕照班订票画面](docs/assets/rail/opus-native-sunset.webp)](docs/assets/rail/opus-native-sunset.webp) | [![MemoWagon 的夕照班订票画面](docs/assets/rail/opus-ccc-sunset.webp)](docs/assets/rail/opus-ccc-sunset.webp) |

[电脑和手机都实际试过](docs/assets/rail/README.md)。月夜班一人 680 元，换到夕照班四人 2,080 元，两版票面上的时间和金额都正确。

### 交付前，四个角度看同一张票

| 角色 | 交付前看什么 |
| :---: | --- |
| <img src="docs/assets/readme/engineer.png" width="52" alt=""><br>工程师 | 夕照班 4 张票是 2,080 元吗？一起核对改动、测试指令和结果。 |
| <img src="docs/assets/readme/guard.png" width="52" alt=""><br>资安守卫 | 订票数据会写进 log 吗？在 Goal 加入唯读资安审查，挑出要修的风险。 |
| <img src="docs/assets/readme/photographer.png" width="52" alt=""><br>摄影师 | 第一眼看见列车还是票价？按「评审这份作品」，用六边图看分数，还能[比较两版](docs/assets/readme/review-zh.png)。 |
| <img src="docs/assets/readme/passenger.png" width="52" alt=""><br>乘客 | 第一次用手机能顺利领票吗？体验师会试桌面和手机宽度，留下问题截图与复现步骤。 |

<details>
<summary>看实际操作示范，从项目对话打开美感评审、逐页看演示文稿</summary>

![夜光剧场演示文稿的评审记录、六边图与逐页预览](docs/assets/readme/tour-zh.gif)

</details>

<details>
<summary>哪些作品可以评审？体验师还会试什么？</summary>

**美感评审**支持能预览的 HTML、演示文稿、Word 与 PDF 等作品。按下评审才使用 Claude Code 的 Haiku 5.5，查看网页的电脑与手机首屏，或文档的页面。每个对话保留最近 10 个评审版本，原文件维持不变。

**体验检查**会在单次任务和工作流通过验收后运行，分阶段任务在整体验收时做一次。画面和检查条件相同，就沿用有效结果。

- **网页**会在桌面和手机宽度实际操作，试着保留默认值提交表单，也会故意填错数据。符合条件时可自动修正一次，接着复查。
- **演示文稿和文档**会查看渲染后的页面，核对数字、步骤和排版，每份最多看 30 页。**电子表格**会查公式错误、漏算的合计和显示不全的字段。你可以连同证据创建修正任务。

请准备 Chrome 或 Edge、已登录的 Claude Code 或 Codex，以及对应的文档转换工具。检查记录会列出实际看过的页面。

</details>

<details>
<summary>一家暗房，七份委托</summary>

从选课网站、暗房游戏到经营演示文稿，我们把同一组委托交给[四种工作方式](docs/assets/field-test/RESULTS_ZH.md)。112 份交付中，**MemoWagon 的 28 份都通过了各题的指定检查**。

想自己试玩？下载[暗房游戏](docs/assets/field-test/darkroom.zip)或[比较两版冲印计算器](docs/assets/readme/film-demo.zip)。

</details>

## 开发实测

同一个计费功能，12 种做法都通过 **34 项独立验算**。我们把一个 AI 直接做和多角色交接分开看。

Claude Haiku 5.5，6 笔和 706 笔两种输入，各跑默认和指定 ponytail Skill，表中合计四种条件。

### 单人开发

下表按总 Token 排名。项目对话取两轮平均，其余沿用前一批同题记录。[逐题查看用量、耗时与退步项目](benchmarks/long-context/chat-efficiency/README.md)。

<details>
<summary>查看六组单人开发排名</summary>

| # | 运行方式 | Token ↓ | 秒 ↓ |
| ---: | --- | ---: | ---: |
| 1 | MemoWagon 项目对话 | **225,654** | **54.59** |
| 2 | 原生 Claude Code | 363,061 | 61.83 |
| 3 | Orca | 444,899 | 84.00 |
| 4 | Paperclip | 464,532 | 68.60 |
| 5 | OpenHands | 464,650 | 76.11 |
| 6 | Vibe Kanban | 622,310 | 78.71 |

</details>

### 角色交接

单次任务比交接组最快的竞品 Paperclip 少用 **33.1% Token**，少等 **5.1%**。与四家竞品逐题比，16 次都更省，13 次省到 30%，12 次更快。

单次任务有 4 次比较慢，其中 3 次输给 Paperclip，1 次输给 Vibe Kanban。Goal 在这题只跑一个阶段，含规划的总时间最长。

<details>
<summary>查看六组角色交接排名</summary>

| # | 运行方式 | Token ↓ | 秒 ↓ |
| ---: | --- | ---: | ---: |
| 1 | MemoWagon 单次任务 | **608,250** | **204.77** |
| 2 | Paperclip | 909,649 | 215.86 |
| 3 | MemoWagon Goal | 1,008,385 | 312.30 |
| 4 | OpenHands | 1,140,516 | 273.05 |
| 5 | Vibe Kanban | 1,205,275 | 233.55 |
| 6 | Orca | 1,633,806 | 285.25 |

</details>

<details>
<summary>交接次数、Skill 读取记录和各组用量</summary>

**角色交接**计算每次运行中，下一位角色确实收到前一位成果的次数。**Skill 记录**显示默认组和指定组哪一组有传入 ponytail 全文或读取文件的证据。

| # | 单人开发 | 角色交接 | Skill 记录 | 总 Token ↓ | 秒数 ↓ | 默认 Token ↓ | 指定 Skill Token ↓ |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 项目对话 | 无 | 仅指定组 | **225,654** | **54.59** | **99,638** | **126,016** |
| 2 | 原生 Claude Code | 无 | 仅指定组 | 363,061 | 61.83 | 161,847 | 201,214 |
| 3 | Orca | 无 | 仅指定组 | 444,899 | 84.00 | 204,200 | 240,699 |
| 4 | Paperclip | 无 | 仅指定组 | 464,532 | 68.60 | 206,715 | 257,817 |
| 5 | OpenHands | 无 | 仅指定组 | 464,650 | 76.11 | 228,850 | 235,800 |
| 6 | Vibe Kanban | 无 | 仅指定组 | 622,310 | 78.71 | 282,369 | 339,941 |

| # | 团队开发 | 角色交接 | Skill 记录 | 总 Token ↓ | 秒数 ↓ | 默认 Token ↓ | 指定 Skill Token ↓ |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 单次任务 | 3 次 | 两组都有 | **608,250** | **204.77** | **293,669** | **314,581** |
| 2 | Paperclip | 2 次 | 仅指定组 | 909,649 | 215.86 | 395,774 | 513,875 |
| 3 | MemoWagon Goal | 3 次 | 两组都有 | 1,008,385 | 312.30 | 485,360 | 523,025 |
| 4 | OpenHands | 2 次 | 仅指定组 | 1,140,516 | 273.05 | 574,903 | 565,613 |
| 5 | Vibe Kanban | 2 次 | 仅指定组 | 1,205,275 | 233.55 | 594,551 | 610,724 |
| 6 | Orca | 2 次 | 仅指定组 | 1,633,806 | 285.25 | 885,631 | 748,175 |

单次任务与 Goal 每次交接 3 次（分析 → 设计 → 开发 → 审查），竞品交接 2 次（分析 → 开发 → 审查）。本题的 Goal 只有一个阶段，用量包含规划。

项目对话取新版两轮平均，其余沿用前一批同题记录。Token 包含缓存与产出。竞品交接由测试程序安排，Paperclip 和 OpenHands 只合计各角色的运行时间。

</details>

<details>
<summary>展开 24 组排名，分开看默认与指定 Skill 的用量和速度</summary>

每行合计短、长两题。全文表示指引已放进角色收到的内容，读取文件表示有成功读取文件的记录，— 表示没有记录。两种证据都无法确认每条指引是否采用。

| # | 单人开发 · 默认 | 角色交接 | Skill 记录 | Token ↓ | 秒数 ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 项目对话 | 无 | — | **99,638** | **26.35** |
| 2 | 原生 Claude Code | 无 | — | 161,847 | 27.35 |
| 3 | Orca | 无 | — | 204,200 | 38.03 |
| 4 | Paperclip | 无 | — | 206,715 | 31.21 |
| 5 | OpenHands | 无 | — | 228,850 | 37.79 |
| 6 | Vibe Kanban | 无 | — | 282,369 | 35.33 |

| # | 单人开发 · 指定 ponytail | 角色交接 | Skill 记录 | Token ↓ | 秒数 ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 项目对话 | 无 | 全文 | **126,016** | **28.25** |
| 2 | 原生 Claude Code | 无 | 读取文件 | 201,214 | 34.48 |
| 3 | OpenHands | 无 | 读取文件 | 235,800 | 38.32 |
| 4 | Orca | 无 | 读取文件 | 240,699 | 45.97 |
| 5 | Paperclip | 无 | 读取文件 | 257,817 | 37.39 |
| 6 | Vibe Kanban | 无 | 读取文件 | 339,941 | 43.38 |

| # | 角色交接 · 默认 | 角色交接 | Skill 记录 | Token ↓ | 秒数 ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 单次任务 | 3 次 | 全文 | **293,669** | 103.12 |
| 2 | Paperclip | 2 次 | — | 395,774 | **98.26** |
| 3 | MemoWagon Goal | 3 次 | 全文 | 485,360 | 157.07 |
| 4 | OpenHands | 2 次 | — | 574,903 | 130.61 |
| 5 | Vibe Kanban | 2 次 | — | 594,551 | 103.74 |
| 6 | Orca | 2 次 | — | 885,631 | 140.31 |

| # | 角色交接 · 指定 ponytail | 角色交接 | Skill 记录 | Token ↓ | 秒数 ↓ |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | MemoWagon 单次任务 | 3 次 | 全文 | **314,581** | **101.65** |
| 2 | Paperclip | 2 次 | 读取文件 | 513,875 | 117.60 |
| 3 | MemoWagon Goal | 3 次 | 全文 | 523,025 | 155.23 |
| 4 | OpenHands | 2 次 | 读取文件 | 565,613 | 142.44 |
| 5 | Vibe Kanban | 2 次 | 读取文件 | 610,724 | 129.81 |
| 6 | Orca | 2 次 | 读取文件 | 748,175 | 144.94 |

</details>

<details>
<summary>下载完整实验，核对每次交接</summary>

<p align="center"><a href="docs/assets/readme/memowagon-code.zip?raw=true"><img src="docs/assets/readme/code-report-cn.svg" alt="下载开发排名与程序 · 24 组比较，56 份程序 · ZIP" width="348"></a></p>

- [角色交接记录](benchmarks/long-context/matrix24/links.csv)
- [各角色的 Skill 记录](benchmarks/long-context/matrix24/steps.csv)
- [新版项目对话用量与 Skill 记录](benchmarks/long-context/chat-efficiency/runs.csv)
- [各竞品逐题交接比较](benchmarks/long-context/matrix24/pairs.csv)

</details>

### 连续开发 200 轮

用 GPT-6.1 Terra（low）接力改同一个 Python 报表程序。每组各跑一次，包含写函数、查找、集成、补测试和 20 题不能读取文件的规则回想。

**工作通过**看功能与结果。**连格式也对**表示程序能直接接收答案。假设规格只收整数毫秒，`0.888 秒` 算对时间，`888` 两栏都过。各栏独立排名，同分并列。

这批测试中，每组通过的工作也都符合格式。下表以通过轮数（满分 200）同时表示两项成绩。MemoWagon 使用项目对话。

#### 单人开发，默认

<details>
<summary>项目对话通过 199/200 · 展开全部六组</summary>

| 运行方式 | 通过 ↑ | Token ↓<br>秒数 ↓ |
| --- | ---: | ---: |
| Orca | ⑥ 197 | **① 19,443,744**<br>③ 2,167.30 |
| Vibe Kanban | **① 200** | ② 20,100,635<br>⑥ 3,853.84 |
| Paperclip | ⑤ 198 | ③ 21,195,985<br>② 2,093.57 |
| MemoWagon | ④ 199 | ④ 23,371,129<br>④ 2,547.33 |
| Codex CLI | **① 200** | ⑤ 25,318,710<br>⑤ 2,567.39 |
| OpenHands | **① 200** | ⑥ 26,203,542<br>**① 1,896.29** |

</details>

#### 单人开发，指定 Skill（ponytail）

<details>
<summary>项目对话通过 198/200 · 展开全部六组</summary>

| 运行方式 | 通过 ↑ | Token ↓<br>秒数 ↓ |
| --- | ---: | ---: |
| MemoWagon | ⑤ 198 | **① 55,466,808**<br>② 3,068.88 |
| Paperclip | **① 200** | ② 83,606,402<br>③ 3,116.04 |
| Vibe Kanban | **① 200** | ③ 102,128,703<br>⑥ 4,801.28 |
| OpenHands | **① 200** | ④ 123,800,844<br>**① 2,693.26** |
| Orca | ⑤ 198 | ⑤ 129,345,871<br>④ 3,405.80 |
| Codex CLI | **① 200** | ⑥ 164,644,574<br>⑤ 3,603.29 |

</details>

<details>
<summary>分开看工作、格式、交接轮数与 Skill</summary>

**单人开发，默认**

| 运行方式 | 工作通过 ↑ | 连格式也对 ↑ | 总 Token ↓ | 秒数 ↓ | 交接轮数 | 指定 Skill |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Orca | ⑥ 197/200 | ⑥ 197/200 | **① 19,443,744** | ③ 2,167.30 | 0 | 无 |
| Vibe Kanban | **① 200/200** | **① 200/200** | ② 20,100,635 | ⑥ 3,853.84 | 0 | 无 |
| Paperclip | ⑤ 198/200 | ⑤ 198/200 | ③ 21,195,985 | ② 2,093.57 | 0 | 无 |
| MemoWagon 项目对话 | ④ 199/200 | ④ 199/200 | ④ 23,371,129 | ④ 2,547.33 | 0 | 无 |
| 原生 Codex CLI | **① 200/200** | **① 200/200** | ⑤ 25,318,710 | ⑤ 2,567.39 | 0 | 无 |
| OpenHands | **① 200/200** | **① 200/200** | ⑥ 26,203,542 | **① 1,896.29** | 0 | 无 |

**单人开发，指定 Skill**

| 运行方式 | 工作通过 ↑ | 连格式也对 ↑ | 总 Token ↓ | 秒数 ↓ | 交接轮数 | 指定 Skill |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| MemoWagon 项目对话 | ⑤ 198/200 | ⑤ 198/200 | **① 55,466,808** | ② 3,068.88 | 0 | ponytail |
| Paperclip | **① 200/200** | **① 200/200** | ② 83,606,402 | ③ 3,116.04 | 0 | ponytail |
| Vibe Kanban | **① 200/200** | **① 200/200** | ③ 102,128,703 | ⑥ 4,801.28 | 0 | ponytail |
| OpenHands | **① 200/200** | **① 200/200** | ④ 123,800,844 | **① 2,693.26** | 0 | ponytail |
| Orca | ⑤ 198/200 | ⑤ 198/200 | ⑤ 129,345,871 | ④ 3,405.80 | 0 | ponytail |
| 原生 Codex CLI | **① 200/200** | **① 200/200** | ⑥ 164,644,574 | ⑤ 3,603.29 | 0 | ponytail |

</details>

两表均为单人开发，每组跑一次。[角色交接的分段测试另列](benchmarks/long-context/dev200-retest.md#交接組進度)。

<details>
<summary>后续测试与跨对话设置</summary>

**连改 200 轮后，开新对话问旧规则，还能算对吗？** 在[新版项目对话的后续测试](benchmarks/long-context/dev200-terra-adaptive.md)中，20 题都算对了。模型拿到的是先前定下的规则，没有旧答案，也不能读取文件。上表保留原批次的 200 轮排名。

**设置改了，也能找回。** 三个对话分别设置、修改、查找发送规则。两组项目对话都找回最新的 **4/4 项设置**，未指定的重试上限也保留为“未知”。[看六组跨对话实测](benchmarks/long-context/dev200-terra-cross.md)

</details>

<details>
<summary>原题、失分原因与历次记录</summary>

- [怎么测与失分原因](benchmarks/long-context/dev200-terra.md)
- [十二组排名](benchmarks/long-context/dev200-terra-ranking.csv)
- [逐轮成绩](benchmarks/long-context/dev200-terra-turns.csv)
- [原题](benchmarks/long-context/dev200-prompts.csv)
- [历次 Haiku 与分段结果](benchmarks/long-context/dev200-retest.md)
- [纯文本记忆测试](benchmarks/long-context/README_ZH.md#六組-200-輪對話排名)

</details>

---

<p align="center"><a href="docs/ch/README.md">入门（繁体）</a> · <a href="docs/ch/why-memowagon.md">开发故事</a> · <a href="CHANGELOG.md">更新记录</a> · <a href="LICENSE">MIT</a></p>

<details>
<summary>使用手册与项目资源</summary>

- [其他 MCP 客户端](docs/ch/mcp-clients.md)
- [CLI](docs/ch/8-cli-reference.md)
- [编程题实测](benchmarks/swebench-verified/README.md)
- [项目对话与记忆](docs/ch/18-chat.md)

</details>

换工具后，有哪条决定你还得重讲？欢迎到 [Issues](https://github.com/bruce601080102/MemoWagon/issues) 留下去除敏感信息的复现步骤。

## 技术社区

- [LINUX DO](https://linux.do/)
