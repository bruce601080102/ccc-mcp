// Tasks: the one place work is listed. A piece of work that has several steps is shown as a group
// (a Goal and the tasks its steps run); a one-off task stands alone. ChatGPT and this page read and
// change the same project records, so what ChatGPT started is here, and what is
// started here is visible to ChatGPT.
//
// Nothing on this page reloads. The list asks the server whether its revision changed, and morphs
// only what moved, so a person typing a request, reading a group or scrolling keeps their place.
// Everything from the server goes through esc() before it is put into the page.
window.cccTasks = function (ctx) {
  "use strict";
  const { api, esc, UI, layout, navTo, toast, showModal, parseRoute, stale, getGen, livePoll, whenHtml,
    loadingView, errorView, rememberedProject, taskStateTone, confirmDeleteTask, confirmDeleteGoal, removableStates } = ctx;
  const T = (text) => esc(UI.translate(text));

  // Day-to-day names for the roles; the code names stay in the data.
  const WORKER = {
    PM: "Project manager", SA: "Analyst", SD: "Designer", RD: "Developer", "SD/RD": "Developer",
    REVIEW: "Code reviewer", SR: "Specification reviewer", AR: "Adversarial reviewer", SEC: "Security reviewer",
    QA: "Tester", SW: "Writer",
  };
  const AGENT = { codex: "Codex", claude: "Claude", gemini: "Gemini CLI (Beta)", chatgpt: "ChatGPT" };
  const GOAL_STATE = {
    DRAFT: ["neutral", "Not planned yet"], PLANNING: ["accent", "Planning"],
    AWAITING_APPROVAL: ["warning", "Needs your approval"], READY: ["positive", "Approved"],
    RUNNING: ["accent", "Working"], VERIFYING: ["accent", "Final check"],
    WAITING_USER: ["warning", "Needs you"], PAUSED: ["neutral", "Paused"], PASSED: ["positive", "Done"],
    EXHAUSTED: ["negative", "Stopped at a limit"], FAILED: ["negative", "Could not finish"],
    CANCELLED: ["neutral", "Cancelled"],
  };
  const STEP_STATE = {
    PASSED: ["positive", "Done"], RUNNING: ["accent", "In progress"], STARTING: ["accent", "Starting"],
    PAUSED: ["neutral", "Paused"], NEEDS_HUMAN: ["warning", "Needs you"],
    AWAITING_ACCEPTANCE: ["warning", "Needs you"], EXHAUSTED: ["negative", "Stopped"],
    CANCELLED: ["neutral", "Cancelled"], READY: ["neutral", "Next"], BLOCKED: ["neutral", "Waiting"],
    NOT_STARTED: ["neutral", "Waiting"],
  };

  // The server writes a headline in English. The two that carry a name or a number are translated by shape.
  function headlineText(headline) {
    if (UI.getLocale() === "zh-TW") {
      let m = /^Working on “(.*)”\.$/.exec(headline);
      if (m) return `正在處理「${m[1]}」。`;
      m = /^Plan version (\d+) has (\d+) step\(s\) that have not run\.$/.exec(headline);
      if (m) return `計畫版本 ${m[1]} 有 ${m[2]} 個步驟還沒執行。`;
      m = /^The plan has (\d+) step\(s\) and needs your approval\.$/.exec(headline);
      if (m) return `計畫共 ${m[1]} 個步驟，等你核准。`;
    }
    return UI.translate(headline);
  }

  function workerText(working) {
    if (!working) return "";
    const role = UI.translate(WORKER[working.role] || working.role);
    const agent = AGENT[working.agent] || working.agent || "";
    // A ChatGPT step is not running by itself: say that it waits for the person to carry on there.
    if (working.waiting_for_chatgpt) return UI.translate("Waiting for ChatGPT: {role}").replace("{role}", role);
    return `${role}${agent ? ` (${agent})` : ""}`;
  }

  // ---- which groups are open: the person's choice wins, otherwise unfinished work is open ----------
  const openChoice = new Map();
  try {
    const saved = JSON.parse(sessionStorage.getItem("ccc_open_groups") || "{}");
    Object.keys(saved).forEach((key) => openChoice.set(key, Boolean(saved[key])));
  } catch (e) { /* the page works without it */ }
  const saveChoices = () => {
    try { sessionStorage.setItem("ccc_open_groups", JSON.stringify(Object.fromEntries(openChoice))); } catch (e) { /* ignore */ }
  };
  const isOpen = (group) => (openChoice.has(group.id) ? openChoice.get(group.id) : Boolean(group.needs_user));

  // ---- what the list shows: unfinished or ended, narrowed by what the person types ------------------
  const DONE_STEP = 10;
  const shown = { project: "", view: "open", search: "", done: DONE_STEP, form: null };
  const nameOf = (item) => String(item.title || item.id).replace(/^#+\s*/, "");      // a pasted heading's marks

  const newKey = () => {
    try { return "ui-" + crypto.randomUUID().replace(/-/g, ""); }
    catch (e) { return "ui-" + Math.random().toString(16).slice(2) + Date.now().toString(16); }
  };

  // Classify only the draft in the browser. No project content is sent until Start.
  const routes = {
    chat: ["Project chat", "Discuss it directly with the project AI. No task or acceptance run is created.", "Start chat"],
    task: ["Single task", "The project team works on one request and checks the result.", "Start task"],
    goal: ["Full GOAL", "Review a plan first, then track and verify each stage.", "Start planning"],
  };
  function recommend(text, implementing = false) {
    const advice = (route, why, signal = "") => ({ route, why, signal });
    if (!text) return advice("", "Describe the result you want. You can change the suggestion before starting.");
    // Ignore code examples and narrow exclusions when looking for the user's main intent.
    // A pasted stack trace describes the failure, not the requested scope.
    // Keep the original message for dispatch, including the evidence.
    const diagnostic = /^\s*(?:(?:DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL|TRACE)(?=[:\t]|\s+[-|])|\[(?:DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL|TRACE)\]|\d{4}-\d\d-\d\d[T ]\d\d:\d\d|Traceback \(most recent call last\)|File "[^"]+", line \d+|at \S+ \(.+:\d+:\d+\)|[\w.]+(?:Error|Exception):|[\w.\-]+:\s+.*\b(?:failed|exception|error|denied)\b)/i;
    const intent = text.replace(/```[\s\S]*?```/g, " ").split("\n")
      .filter(line => !diagnostic.test(line)).join("\n").trim();
    const onlyTalk = /只(?:要|需|想)?(?:問|討論|分析|說明|解釋|建議|評估|比較|聊)|(?:先|暫時)?(?:不要|不必|不用|別)(?:動手|修改|改動?|實作|寫入|執行|動檔)(?:任何|程式碼?|檔案?|代碼|專案|內容|東西|作業)*(?=[，,。！？!?.\s]|$)|\b(?:read.only|just (?:explain|discuss|advise)|(?:do not|don't|without) (?:change|modify|edit|implement|touch)(?: (?:any |the )?(?:files?|code|anything))?(?=[,.!?]|$)|no (?:file |code )?changes)\b/i;
    const question = /為什麼|為何|怎麼回事|原因是什麼|(?:先|請|幫我)(?:幫我)?(?:分析|評估|解釋|說明|比較|討論)|^(?:(?:請問|請|幫我|想請問|我想知道)\s*)?(?:為什麼|為何|怎麼|如何|什麼|是否|哪[個些]|說明|解釋|分析|比較|評估|建議|討論|聊聊|(?:what|why|how|when|where|should|explain|discuss|compare|analy[sz]e|review)\b)|[?？]$|嗎[。！]?$/i;
    const action = /(?:^|[，。！？,!?]\s*|直接|分析後|請)(?:修好|修復|修正|修改|實作|建立|新增|製作|產出|改成|改為)|幫我(?:做|製作|改|修|寫|建|加|新增|實作|處理|完成)|(?:並|然後|順便|請|直接|再)(?:且|直接)?(?:產出|產生|生成|匯出|輸出|交付)|(?:並|然後|順便|請你|請直接|接著|請再|再幫我|接下來|直接)(?:且|直接|幫我)?(?:改|修|寫|做|實作|新增|完成|建立|產出|交付|製作)|(?:^|\b(?:please|and|then|can you|could you|would you)\s+)(?:fix|make|create|write|build|implement|update|add|ship|deliver|migrate)\b/i;
    const paused = /先停在這(?:裡|邊)?|(?:先|暫時)(?:別|不要)(?:寫|做|算|開始|產出|建立|製作)(?=[，,。！？!?.\s]|$)|\b(?:pause here|hold off for now|don't start yet)\b/i;
    const inquiry = intent.replace(/([?？])\s*(?:請)?(?:用)?(?:一[句行]話?|簡短|簡單|簡要)(?:來)?(?:回[答覆]|說明|回答我)[。.!！]?$/, "$1");
    const discussion = intent.match(paused) || intent.match(onlyTalk) || (!action.test(intent) && inquiry.match(question));
    if (discussion && !implementing)
      return advice("chat", "You asked for an explanation or advice, so you can follow up in the same conversation.", discussion[0].length > 1 ? discussion[0] : "");
    const scope = intent.replace(/(?:不需要|不要|不用|無需|不必)分階段|(?:no|without) (?:phases|stages)\b/gi, " ");
    const requestedGoal = scope.match(/(?:^|[，。！,!.\s])(?:請|麻煩|幫我|我要|想|直接|先|那就){0,16}(?:建立|新增|開|用|選|走|改用|改成|建)(?:一個|新的|一個新的)?\s*(?:staged\s+)?goal(?![a-z_-])|^(?:please )?(?:create|start|use) (?:a |the )?(?:staged )?goal\b|^goal[。！.!]?$/i);
    if (requestedGoal && !implementing && /先(?:請你|跟我|向我)?(?:問|確認)|ask me first/i.test(intent))
      return advice("chat", "I’ll ask for the missing details before planning. No files will change.");
    if (requestedGoal && !implementing && !/[?？]$|嗎[。！]?$/i.test(scope))
      return advice("goal", routes.goal[1], requestedGoal[0].trim());
    const steps = scope.match(/分(?:成)?[一二三四五六七八九十多\d]*階段|第[一二三四五六七八九十\d]+階段|跨(?:模組|專案|服務|系統)|多(?:模組|階段|服務)|逐(?:項|步|階段)驗收|持續開發|整套系統|整個專案|全專案|完整的?(?:[\u3400-\u9fff]{0,10})(?:系統|平台)|多個(?:模組|服務)|分步驟|里程碑|從零(?:開始)?(?:建立|打造|開發)|前後端|前端.{0,25}後端|後端.{0,25}前端|\b(?:multi[- ]?(?:stage|phase|module|service)|phases? \d+|in (?:stages|phases)|across (?:modules|services|repositories)|full[- ]stack|end.to.end rollout|milestones|entire (?:project|application)|frontend.{0,32}backend|backend.{0,32}frontend)\b/i);
    if (steps || /先[^。\n]{1,100}(?:完成後|通過後|接著|然後|再)[^。\n]{0,15}(?:開發|交付|實作|建立|改造|部署|新增|整合|建置)|\bfirst\b.{1,120}\bthen (?:build|implement|deploy|create|integrate|add)\b/i.test(scope))
      return advice("goal", "Parts of this work depend on each other. Check each part before continuing.", steps?.[0]);
    const change = scope.match(/遷移資料庫|資料庫遷移|資料遷移|搬遷資料|權限控管|身分驗證|身份驗證|金流|正式環境|部署上線|變更權限|刪除資料|重構整個|大規模|全面(?:重構|改版|重寫)|系統架構|\b(?:migrat(?:e|ion|ing)|production|authentication|authorization|payments?|architecture|rollout)\b/i);
    if (change) return advice("goal", "This change can affect existing data or services. Check the scope before making changes.", change[0]);
    const output = scope.match(/簡報|投影片|試算表|報表|文件|網頁|網站|遊戲|海報|文案|文章|圖表|腳本|程式|函式|按鈕|錯字|模組|圖檔|圖像|文稿|執行測試|測試套件|\b(?:slides?|presentation|spreadsheet|report|game|website|script|bug|function|page|tests?|generate|design|implement|refactor|rename|update|export|pptx|xlsx|docx|pdf|html)\b/i);
    if (output || action.test(scope) || /修復|修正|修好|修改|新增|建立|製作|整理成|寫一|實作|交付|生成|美化|優化|調整|補上|重構|設計|更新|開發|撰寫|匯出|轉換|改成|改為/.test(scope))
      return advice("task", "There is a concrete result to check in one round. No separate plan is needed.", output?.[0]);
    return advice("chat", "The result is still open. Clarify it in conversation before starting a task.");
  }

  // ---- markup -----------------------------------------------------------------------------------

  function groupHtml(project, group) {
    const [tone, label] = group.newer_version
      ? ["warning", UI.translate("V{n} not run").replace("{n}", group.newer_version)]
      : group.state === "PASSED" && group.phases.some((phase) => phase.left_undone) ? ["warning", "Partly skipped"]
      : GOAL_STATE[group.state] || ["neutral", group.state];
    const link = `#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(group.id)}`;
    const { done, total } = group.progress;
    const percent = total ? Math.round((done / total) * 100) : 0;
    const open = isOpen(group);
    const needs = group.needs_user && label !== "Needs you" ? `<span class="pill warning">${T("Needs you")}</span>` : "";
    const worker = group.working ? `<span class="work-worker"><span class="status-dot pending" aria-hidden="true"></span> ${esc(workerText(group.working))}</span>` : "";
    const steps = group.phases.map((phase) => {
      const [stepTone, stepLabel] = STEP_STATE[phase.state] || ["neutral", phase.state];
      const inner = `<span class="pill ${stepTone}">${T(stepLabel)}</span>
        <span class="work-step-title">${esc(phase.title)}</span>
        ${phase.working ? `<span class="muted">${esc(workerText(phase.working))}</span>` : ""}`;
      const href = phase.task_id ? `#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(phase.task_id)}` : "";
      return `<li data-key="step:${esc(phase.id)}">${href ? `<a class="work-step" href="${href}">${inner}</a>` : `<span class="work-step">${inner}</span>`}</li>`;
    }).join("");
    return `<section class="work-group${group.needs_user ? " needs-you" : ""}${group.finished ? " is-finished" : ""}" data-key="goal:${esc(group.id)}">
      <header class="work-group-head">
        <button type="button" class="work-toggle" data-toggle="${esc(group.id)}" aria-expanded="${open}" aria-label="${esc(UI.translate("Show or hide the steps"))}"><span aria-hidden="true">${open ? "▾" : "▸"}</span></button>
        <div class="work-group-main">
          <div class="work-group-titleline">
            <a class="work-group-title" href="${link}" data-no-i18n>${esc(nameOf(group))}</a>
            <span class="mono muted" data-no-i18n>${esc(group.id)}</span>
            <button type="button" class="btn small quiet" data-rename="${esc(group.id)}" data-title="${esc(group.title)}">${T("Rename")}</button>
            <button type="button" class="btn small danger quiet" data-delete-goal="${esc(group.id)}" data-title="${esc(group.title)}"${group.removable ? "" : " data-active"}>${T("Delete")}</button>
          </div>
          <div class="work-group-line" data-no-i18n>${esc(headlineText(group.headline))}</div>
          ${worker}
        </div>
        <div class="work-group-side">
          ${needs}${checkHint(group)}
          <span class="pill ${tone}">${T(label)}</span>
          ${total ? `<span class="work-progress" role="img" aria-label="${done}/${total}"><span style="width:${percent}%"></span></span><span class="muted num">${done}/${total}</span>` : ""}
        </div>
      </header>
      <ol class="work-steps"${open ? "" : " hidden"}>${steps || `<li class="muted work-nosteps">${T("Steps appear once there is a plan.")}</li>`}</ol>
    </section>`;
  }

  function checkHint(item) {
    if (item.needs_user === "restore") return `<span class="pill negative">${T("File recovery needed")}</span>`;
    if (item.check_incomplete) return `<span class="pill warning">${esc(UI.translate("The first-use check did not finish."))}</span>`;
    return item.small_issues ? `<span class="pill warning">${esc(UI.translate(item.corrections ? "{n} issues to address" : "{n} small issues remain").replace("{n}", item.small_issues))}</span>` : "";
  }
  function singleHtml(project, task) {
    const link = `#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(task.id)}`;
    const worker = task.working ? `<span class="work-worker"><span class="status-dot pending" aria-hidden="true"></span> ${esc(workerText(task.working))}</span>` : "";
    return `<div class="work-single" data-key="task:${esc(task.id)}">
      <div class="work-group-main">
        <div class="work-group-titleline">
          <a class="work-group-title" href="${link}" title="${esc(task.title || task.id)}" data-no-i18n>${esc(nameOf(task))}</a>
          <button type="button" class="btn small quiet" data-rename-task="${esc(task.id)}" data-title="${esc(task.title || "")}">${T("Rename")}</button>
        </div>
        <div class="muted"><span class="mono">${esc(task.id)}</span> · ${whenHtml(task.created)}</div>
        ${worker}
      </div>
      <div class="work-group-side">
        ${checkHint(task)}${task.needs_user ? `<span class="pill warning">${T("Needs you")}</span>` : ""}
        <span class="pill ${taskStateTone(task.state)}">${esc(UI.translate(task.working?.waiting_for_chatgpt ? "CHATGPT_HANDOFF_PENDING" : task.state))}</span>
        <button type="button" class="btn small danger quiet" data-delete-task="${esc(task.id)}"${removableStates.has(task.state) ? "" : " data-active"}>${T("Delete")}</button>
      </div>
    </div>`;
  }

  const isDone = (item) => Boolean(item.finished) && !item.needs_user;

  function listHtml(data) {
    const { project_id: project, groups, singles } = data;
    const runs = data.skill_runs || [];
    if (!groups.length && !singles.length && !runs.length) {
      return `<div class="empty" data-key="empty">${T("Describe your first task above.")}</div>`;
    }
    const words = shown.search.trim().toLowerCase();
    const match = (item) => !words || `${nameOf(item)} ${item.id}`.toLowerCase().includes(words);
    const ordered = [...groups].sort((a, b) => Number(Boolean(b.needs_user)) - Number(Boolean(a.needs_user)) || String(b.updated).localeCompare(String(a.updated)));
    const newest = [...singles].reverse().sort((a, b) => Number(Boolean(b.needs_user)) - Number(Boolean(a.needs_user)));
    const half = (done) => ({
      groups: ordered.filter((g) => isDone(g) === done && match(g)),
      singles: newest.filter((t) => isDone(t) === done && match(t)),
    });
    const open = half(false);
    const ended = half(true);
    const count = (part) => part.groups.length + part.singles.length;
    // searching looks in both, so nothing is missed for being in the other half
    const view = words && !count(shown.view === "done" ? ended : open) && count(shown.view === "done" ? open : ended)
      ? (shown.view === "done" ? "open" : "done") : shown.view;
    const tab = (key, text, n) => `<button type="button" class="tab${view === key ? " active" : ""}" role="tab" aria-selected="${view === key}" data-work-view="${key}">${T(text)} <span class="tab-count" data-no-i18n>${n}</span></button>`;
    const pane = (key, part, extra) => {
      // each kind has its own share, so many ended stage tasks never hide every one-off task
      const take = (items) => (key === "done" ? items.slice(0, shown.done) : items);
      const stages = take(part.groups);
      const ones = take(part.singles);
      const more = count(part) - stages.length - ones.length;
      return `<div class="work-pane" data-key="pane-${key}" data-work-pane="${key}" role="tabpanel"${view === key ? "" : " hidden"}>
        ${extra}
        <div class="work-groups" data-key="groups-${key}">${stages.map((g) => groupHtml(project, g)).join("")}</div>
        ${ones.length ? `<h2 class="work-subhead" data-key="singles-head-${key}">${T("Single tasks")}</h2>
          <div class="work-singles" data-key="singles-${key}">${ones.map((t) => singleHtml(project, t)).join("")}</div>` : ""}
        ${more > 0 ? `<button type="button" class="btn small work-more" data-key="more" data-work-more>${esc(UI.translate("Show more ({n})").replace("{n}", more))}</button>` : ""}
        ${!count(part) && !extra ? `<div class="empty" data-key="none-${key}">${T(words ? "No task matches." : key === "done" ? "Nothing has ended yet." : "Nothing is in progress. Press “New task” to start one.")}</div>` : ""}
      </div>`;
    };
    const running = runs.length ? `<div class="work-singles" data-key="skill-runs">${runsHtml(project, runs)}</div>` : "";
    return `<div class="tabs work-tabs" data-key="work-tabs" role="tablist">${tab("open", "Unfinished", count(open))}${tab("done", "Ended", count(ended))}</div>
      ${pane("open", open, running)}${pane("done", ended, "")}`;
  }

  // ---- skills ChatGPT has the AI on this computer run: is it working, for how long, and what it did last ----
  const clock = (seconds) => {
    const s = Math.max(0, Math.round(seconds));
    return s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m` : s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
  };
  const since = (stamp) => (Date.now() - Date.parse(stamp)) / 1000;
  function runsHtml(project, runs) {
    return (runs || []).map((run) => {
      const tool = { claude: "Claude Code", gemini: "Gemini CLI (Beta)", codex: "Codex" }[run.tool] || run.tool;
      const working = run.status === "RUNNING";
      const state = working ? ["accent", "Working"] : run.status === "DONE" ? ["positive", "Finished"] : ["negative", "Did not finish"];
      return `<div class="work-single skill-run" data-key="run:${esc(run.chat_id)}">
        <div class="work-group-main">
          <div class="work-group-titleline"><span class="work-group-title" data-no-i18n>${esc(run.skill)}</span>
            <span class="pill ${state[0]}">${T(state[1])}</span></div>
          <div class="work-group-line">${T("ChatGPT asked")} <span data-no-i18n>${esc(tool)}</span> ${T("to run this skill.")}
            ${working ? `<span class="muted" data-no-i18n>· <span data-elapsed="${esc(run.started)}">${esc(clock(since(run.started)))}</span></span>` : ""}
            <span class="muted">· ${esc(String(run.steps))} ${T("steps")}${run.files ? ` · ${esc(String(run.files))} ${T("files changed")}` : ""}</span></div>
          ${run.last_step ? `<div class="work-group-line muted mono" data-no-i18n>${esc(run.last_step)}</div>` : ""}
          ${working ? `<div class="work-group-line is-warn" data-quiet-since="${esc(run.last_step_at || run.started)}" hidden>${T("Nothing new for a few minutes. It may be thinking or waiting on a long command; you can stop it on the Chat page.")}</div>` : ""}
          ${run.error ? `<div class="work-group-line is-warn" data-no-i18n>${esc(run.error)}</div>` : ""}
        </div>
        <div class="work-group-side"><a class="btn small" href="#/p/${encodeURIComponent(project)}/chat/${encodeURIComponent(run.chat_id)}">${T("Watch it")}</a></div>
      </div>`;
    }).join("");
  }

  function paintBadge(needs) {
    const badge = document.getElementById("nav-needs-badge");
    if (!badge) return;
    badge.hidden = !needs;
    badge.textContent = needs ? String(needs) : "";
  }

  // ---- entry: "Tasks" in the sidebar ---------------------------------------------------------------

  async function renderHome() {
    const gen = getGen();
    layout(loadingView());
    let projects;
    try { projects = await api("/projects"); } catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    const ids = projects.map((p) => p.id);
    const remembered = rememberedProject();
    const target = ids.includes(remembered) ? remembered : ids[0];
    if (target) { location.replace(`#/p/${encodeURIComponent(target)}/tasks`); return; }
    ctx.emptyProjects("Tasks");
  }

  // ---- the page -----------------------------------------------------------------------------------

  async function renderList() {
    const gen = getGen();
    const project = parseRoute().project;
    const base = `/projects/${encodeURIComponent(project)}`;
    layout(loadingView());
    let data, projects;
    try { [data, projects] = await Promise.all([api(`${base}/work?view=list`), api("/projects")]); }
    catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    const picker = projects.length > 1
      ? `<select id="project-picker" aria-label="${esc(UI.translate("Project"))}">${projects.map((p) => `<option value="${esc(p.id)}"${p.id === project ? " selected" : ""} data-no-i18n>${esc(p.id)}</option>`).join("")}</select>`
      : `<span data-no-i18n>${esc(project)}</span>`;
    if (shown.project !== project) Object.assign(shown, { project, view: "open", search: "", done: DONE_STEP, form: null });
    const nothing = !data.groups.length && !data.singles.length;
    const formOpen = () => (shown.form === null ? nothing : shown.form);
    layout(`
      <div class="title-row work-head"><div><h1>${T("Tasks")}</h1><div class="sub">${picker}</div></div>
        <div class="title-actions"><a class="btn" id="open-backlog" href="#/backlog/${esc(encodeURIComponent(project))}">${T("Problems to be solved later")}<span id="backlog-count"></span></a>
          <button type="button" class="btn primary" id="work-new-toggle" aria-controls="work-panel" aria-expanded="${formOpen()}">${T("New task")}</button></div></div>
      <div id="work-panel"${formOpen() ? "" : " hidden"}>
      <details class="work-intro">
        <summary>${T("What is this page for?")}</summary>
        <p>${T("Ask a question in chat, hand over a single result as a task, or use a GOAL to track each stage. You can change the suggested route before starting.")}</p>
      </details>
      <section class="work-new">
        <div class="work-draft-row">
          <label for="work-text">${T("What do you want done?")}</label>
          <span id="work-draft-status" class="hint" role="status"></span>
        </div>
        <textarea id="work-text" required aria-describedby="work-text-error" rows="3" maxlength="100000" placeholder="${esc(UI.translate("Ask a question or describe what you want to receive."))}"></textarea>
        <div role="alert" id="work-text-error"></div>
        <div class="work-routing">
          <label for="work-route">${T("How to handle this request")}</label>
          <div class="work-route-picker"><select id="work-route" aria-describedby="work-reason work-local-note">
            <option value="auto">${T("Choose automatically")}</option>
            ${Object.entries(routes).map(([id, info]) => `<option value="${id}">${T(info[0])}</option>`).join("")}
          </select>
          <span id="work-local-note" class="hint">${T("Choosing a mode happens on this device and uses no AI quota.")}</span></div>
          <div role="status" aria-atomic="true" data-no-i18n>
            <strong id="work-suggestion"></strong>
            <div id="work-reason" class="hint"></div>
          </div>
        </div>
        <div class="work-directory" hidden><label for="work-repository">${T("Working directory")}</label>
          <select id="work-repository">
            <option value="">${T("Detect from the request, otherwise use the project folder")}</option>
            <option value=".">${T("Use the project folder")}</option>
          </select></div>
        <label class="work-security" hidden><input type="checkbox" id="work-local-tools" checked>
          <span>${T("Allow the developer to run commands, install dependencies, build and test on this computer")}</span></label>
        <details id="single-required" hidden data-morph-skip>
          <summary>${T("Require a Skill for this task")}</summary>
          <p class="hint">${T("Each local developer gets the full instructions. If they are unavailable, work pauses before editing.")}</p>
          <label for="single-skill">${T("Required Skill")}</label>
          <select id="single-skill"><option value="">${T("Choose automatically")}</option></select>
          <div class="hint" role="status" id="single-skill-status"></div>
        </details>
        <details id="work-goal-settings">
          <summary>${T("Full GOAL settings")}</summary>
          <div class="work-team">
          <label for="work-team">${T("Which team should do it?")}</label>
          <select id="work-team" aria-describedby="work-team-help"><option value="auto">${T("Let MemoWagon choose (recommended)")}</option></select>
          <p class="hint" id="work-team-help">${T("It reads your request: a request for a specification goes to the specification team, anything else to your project's own team.")}</p>
          <label for="work-mode">${T("How should the team work?")}</label>
          <select id="work-mode" aria-describedby="work-mode-hint work-conflict">
            <option value="auto">${T("Choose Quick for small edits, otherwise Standard")}</option>
            <option value="standard">${T("Standard · no fixed attempt limit")}</option>
            <option value="quick">${T("Quick · prefer one stage, optional Skills by path")}</option>
            <option value="custom">${T("Autonomous · no default time or attempt limit")}</option>
          </select>
          <p id="work-mode-hint" class="hint">${T("No default time or AI call limit. Repeated failures still pause work.")}</p>
          <p class="hint" id="work-estimates">${T("Loading…")}</p>
          <label for="work-limit">${T("Stop new AI steps after this many reported tokens")}</label>
          <input id="work-limit" aria-describedby="work-limit-help" type="number" min="1" max="1000000000" step="1" placeholder="${T("Use project default")}">
          <p class="hint" id="work-limit-help">${T("Planning counts. A running step can exceed the limit. Missing usage cannot be counted.")}</p>
          <div role="alert" id="work-conflict"></div>
          <details id="work-required" data-morph-skip>
            <summary>${T("Require MCP or Skill for local development")}</summary>
            <p class="hint">${T("In Quick or Standard, each local CLI developer step must include the selected Skill text and show a successful MCP call. Missing proof pauses the step. Files may already have changed.")}</p>
            <div id="work-tools-status" role="status" class="hint"></div>
            <label for="work-mcp">MCP</label><select id="work-mcp"><option value="">${T("Optional")}</option></select>
            <label for="work-skill">Skill</label><select id="work-skill"><option value="">${T("Optional")}</option></select>
          </details>
          <label class="work-security"><input type="checkbox" id="work-security"> <span>${T("Add a security review when everything is done")}</span></label>
          <p class="hint">${T("After the last stage, a security reviewer checks what this goal changed and gives a score out of 100. You choose which problems to fix.")}</p>
          </div>
          <button class="btn small" id="work-save" type="button">${T("Create GOAL now, plan later")}</button>
        </details>
        <div class="work-new-actions">
          <button class="btn primary" id="work-start" type="button">${T("Start")}</button>
          <span class="hint" id="work-cost"></span>
        </div>
        <div id="work-progress" role="status"></div>
        <div id="work-error" role="alert" tabindex="-1"></div>
        <div id="work-choice" tabindex="-1" data-morph-skip></div>
      </section>
      </div>
      <input type="search" id="work-search" class="work-search" value="${esc(shown.search)}" placeholder="${esc(UI.translate("Search tasks by name"))}" aria-label="${esc(UI.translate("Search tasks by name"))}"${data.groups.length + data.singles.length > 5 || shown.search ? "" : " hidden"} />
      <div id="work-list" aria-live="polite">${listHtml(data)}</div>
    `);
    // How many are waiting; the page works without it.
    const backlogCount = () => api("/deferred-issues").then((items) => {
      const count = document.getElementById("backlog-count");
      // only this project's: the list underneath is shared by every project, each has its own
      const waiting = items.filter((item) => item.project_id === project && item.state === "waiting").length;
      if (count && !stale(gen)) count.textContent = waiting ? ` (${waiting})` : "";
    }).catch(() => {});
    backlogCount();
    const list = document.getElementById("work-list");
    UI.localize(list);
    paintBadge(data.needs_you);

    // the clock and the "quiet for a while" note move on their own between server changes
    livePoll(gen, async () => {
      list.querySelectorAll("[data-elapsed]").forEach((node) => { node.textContent = clock(since(node.dataset.elapsed)); });
      list.querySelectorAll("[data-quiet-since]").forEach((node) => { node.hidden = since(node.dataset.quietSince) <= 180; });
    }, 1000);

    let revision = data.revision;
    const panel = document.getElementById("work-panel");
    const newToggle = document.getElementById("work-new-toggle");
    const showForm = (open) => {
      shown.form = open;
      panel.hidden = !open;
      if (open) loadForm();
      newToggle.setAttribute("aria-expanded", String(open));
    };
    newToggle.onclick = () => {
      showForm(panel.hidden);
      if (!panel.hidden) document.getElementById("work-text").focus();
    };
    const redraw = () => window.cccMorph.morph(list, listHtml(data), UI.localize);
    const searchBox = document.getElementById("work-search");
    searchBox.oninput = () => { shown.search = searchBox.value; redraw(); };
    const paint = (fresh) => {
      data = fresh;
      revision = fresh.revision;
      searchBox.hidden = !(fresh.groups.length + fresh.singles.length > 5 || shown.search);
      window.cccMorph.morph(list, listHtml(fresh), UI.localize);
      paintBadge(fresh.needs_you);
      backlogCount();
    };
    const refresh = async () => {
      const fresh = await api(`${base}/work?view=list`);
      if (!stale(gen)) paint(fresh);
    };
    const poll = livePoll(gen, async () => {
      const fresh = await api(`${base}/work?rev=${encodeURIComponent(revision)}`);
      if (stale(gen) || fresh.unchanged) return;
      paint(fresh);
    });

    // One handler for the whole list: nodes come and go as the list updates, the handler stays.
    list.onclick = async (event) => {
      const view = event.target.closest("[data-work-view]");
      if (view) { shown.view = view.dataset.workView; redraw(); return; }
      if (event.target.closest("[data-work-more]")) { shown.done += DONE_STEP; redraw(); return; }
      const toggle = event.target.closest("[data-toggle]");
      if (toggle) {
        const id = toggle.dataset.toggle;
        const section = toggle.closest(".work-group");
        const steps = section.querySelector(".work-steps");
        const open = steps.hidden;
        steps.hidden = !open;
        toggle.setAttribute("aria-expanded", String(open));
        toggle.firstElementChild.textContent = open ? "▾" : "▸";
        openChoice.set(id, open);
        saveChoices();
        return;
      }
      const rename = event.target.closest("[data-rename]");
      if (rename) {
        showModal({
          title: "Rename this work",
          body: "Only the name changes. The request and the plan stay as they were.",
          fields: [{ label: UI.translate("Name"), value: rename.dataset.title }],
          confirmLabel: "Rename",
          onSubmit: async ([title]) => {
            await api(`${base}/goals/${encodeURIComponent(rename.dataset.rename)}/rename`, { method: "POST", body: { title } });
            await refresh();
          },
        });
        return;
      }
      const renameTask = event.target.closest("[data-rename-task]");
      if (renameTask) {
        showModal({
          title: "Rename this task",
          body: "Only the name changes. The request and the history stay as they were.",
          fields: [{ label: UI.translate("Name"), value: renameTask.dataset.title }],
          confirmLabel: "Rename",
          onSubmit: async ([title]) => {
            await api(`${base}/tasks/${encodeURIComponent(renameTask.dataset.renameTask)}/rename`, { method: "POST", body: { title } });
            await refresh();
          },
        });
        return;
      }
      const removeGoal = event.target.closest("[data-delete-goal]");
      if (removeGoal) { confirmDeleteGoal(project, removeGoal.dataset.deleteGoal, removeGoal.dataset.title, refresh, "active" in removeGoal.dataset); return; }
      const remove = event.target.closest("[data-delete-task]");
      if (remove) confirmDeleteTask(project, remove.dataset.deleteTask, refresh, "active" in remove.dataset);
    };

    const picked = document.getElementById("project-picker");
    if (picked) picked.onchange = () => navTo(`/p/${encodeURIComponent(picked.value)}/tasks`);

    // ---- which team: only teams that can run stages, each with the scenario it is for -------------
    const teamSelect = document.getElementById("work-team");
    const teamHelp = document.getElementById("work-team-help");
    const defaultHelp = teamHelp.textContent;
    let teams = [];
    const describe = (flow) => {
      const help = (window.cccFlowHelp || {})[flow.id];
      const steps = flow.steps.map((s) => UI.translate(WORKER[s.role] || s.role)).join(" → ");
      return `${help && flow.builtin ? `${UI.translate(help.text)} ` : ""}${steps}`;
    };
    ctx.pageSettings(project).then((overview) => {
      if (stale(gen)) return;
      teams = (overview.workflow_choices || []).filter((flow) => flow.goal_ready && !flow.legacy);
      const keep = teamSelect.value;
      teamSelect.innerHTML = `<option value="auto">${esc(UI.translate("Let MemoWagon choose (recommended)"))}</option>` + teams.map((flow) => {
        const help = (window.cccFlowHelp || {})[flow.id];
        const label = `${flow.builtin ? UI.translate(flow.name) : flow.name}${help && flow.builtin ? ` — ${UI.translate(help.tag)}` : ""}`;
        return `<option value="${esc(flow.id)}" data-no-i18n>${esc(label)}</option>`;
      }).join("");
      if (keep !== "auto" && !teams.some(flow => flow.id === keep)) teamSelect.add(new Option(keep, keep));
      teamSelect.value = keep;
      teamSelect.onchange();
    }).catch(() => { /* the default choice still works */ });
    teamSelect.onchange = () => {
      const flow = teams.find((item) => item.id === teamSelect.value);
      teamHelp.textContent = flow ? describe(flow) : defaultHelp;
    };

    // ---- a new request: decide before dispatching any work ----------------------------------
    let requestKey = newKey();
    const choice = document.getElementById("work-choice");
    const startButton = document.getElementById("work-start");
    const open = (goal) => navTo(`/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(goal.id)}`);
    const saveButton = document.getElementById("work-save");
    const mode = document.getElementById("work-mode");
    mode.value = data.defaults?.mode || "standard";
    const request = document.getElementById("work-text");
    const missing = document.getElementById("work-text-error");
    const progress = document.getElementById("work-progress");
    const failure = document.getElementById("work-error");
    const conflict = document.getElementById("work-conflict");
    const toolsStatus = document.getElementById("work-tools-status");
    request.oninput = () => {
      missing.textContent = "";
      request.removeAttribute("aria-invalid");
    };
    const limitInput = document.getElementById("work-limit");
    limitInput.value = data.defaults?.token_limit || "";
    if (data.defaults?.token_limit) limitInput.max = data.defaults.token_limit;
    const requiredBox = document.getElementById("work-required");
    const mcp = document.getElementById("work-mcp");
    const skill = document.getElementById("work-skill");
    const checkMode = () => {
      document.getElementById("work-mode-hint").hidden = mode.value === "custom";
      const incompatible = mode.value === "custom" && Boolean(mcp.value || skill.value);
      conflict.textContent = incompatible ? UI.translate("Autonomous mode cannot require tools. Switch to Quick or Standard, or clear the MCP and Skill selections.") : "";
      mode.setAttribute("aria-invalid", String(incompatible));
      return !incompatible;
    };
    mode.onchange = mcp.onchange = skill.onchange = checkMode;
    checkMode();
    requiredBox.ontoggle = async () => {
      if (!requiredBox.open || requiredBox.dataset.loaded) return;
      requiredBox.dataset.loaded = "yes";
      toolsStatus.textContent = UI.translate("Loading installed MCP servers and Skills…");
      mcp.disabled = skill.disabled = true;
      try {
        const [servers, skills] = await Promise.all([api(`${base}/mcp`), api("/skills")]);
        for (const name of Object.keys(servers.installed || {})) if (name !== mcp.value) mcp.add(new Option(name, name));
        for (const item of skills) if (item.id !== skill.value) skill.add(new Option(item.id, item.id));
        mcp.disabled = mcp.length === 1;
        skill.disabled = skill.length === 1;
        toolsStatus.textContent = [
          mcp.disabled && UI.translate("No MCP servers installed for this project."),
          skill.disabled && UI.translate("No Skills installed.")
        ].filter(Boolean).join(" ");
      } catch (err) {
        delete requiredBox.dataset.loaded;
        toolsStatus.textContent = UI.translate("Could not load installed tools. Reopen the list to retry.");
      }
    };
    const routing = document.getElementById("work-route");
    const recommendation = document.getElementById("work-suggestion");
    const why = document.getElementById("work-reason");
    const settings = document.getElementById("work-goal-settings");
    const directory = document.getElementById("work-repository");
    const securityBox = document.getElementById("work-security");
    const localTools = document.getElementById("work-local-tools");
    const singleBox = document.getElementById("single-required");
    const singleSkill = document.getElementById("single-skill");
    singleBox.ontoggle = async () => {
      if (!singleBox.open || singleBox.dataset.loaded) return;
      const note = document.getElementById("single-skill-status");
      singleBox.dataset.loaded = "yes";
      try {
        const items = await api("/skills");
        for (const item of items) if (item.id !== singleSkill.value) singleSkill.add(new Option(item.id, item.id));
        note.textContent = items.length ? "" : UI.translate("No Skills installed.");
      } catch {
        delete singleBox.dataset.loaded;
        note.textContent = UI.translate("Could not load installed tools. Reopen the list to retry.");
      }
    };
    const advise = () => {
      const text = request.value.trim();
      const configured = (securityBox.checked && "The security review runs after all stages pass.") ||
        ((mcp.value || skill.value) && "A GOAL checks whether the required MCP or Skill was used.") ||
        (teamSelect.value !== "auto" && "A GOAL uses your selected team for the stages.") ||
        ((limitInput.value !== String(data.defaults?.token_limit || "") || mode.value !== (data.defaults?.mode || "standard"))
          && "Your execution mode or token budget applies to a full GOAL.");
      const suggestion = configured ? { route: "goal", why: configured } : recommend(text);
      const manual = routing.value !== "auto";
      const route = manual ? routing.value : suggestion.route;
      const info = routes[route];
      const label = (r) => UI.translate(routes[r][0]);
      const detail = (suggestion.signal ? UI.translate("Matched “{term}”.").replace("{term}", () => suggestion.signal) + " " : "") +
        UI.translate(suggestion.why);
      recommendation.textContent = info ? UI.translate(manual ? "Your choice" : "Recommended") + " · " + label(route) : "";
      why.textContent = manual
        ? UI.translate(info[1]) + (suggestion.route && suggestion.route !== route
          ? " " + UI.translate("Suggested instead") + " · " + label(suggestion.route) + " — " + detail : "")
        : detail + (info ? " " + UI.translate(info[1]) : "");
      if (manual && configured && route !== "goal") why.textContent += " " + UI.translate("GOAL settings do not apply to this choice.");
      settings.hidden = manual && route !== "goal";
      saveButton.hidden = route !== "goal";
      document.getElementById("work-local-note").hidden = manual;
      directory.closest(".work-directory").hidden = route === "chat" || directory.length <= 2;
      localTools.closest("label").hidden = route !== "task";
      singleBox.hidden = route !== "task";
      startButton.textContent = UI.translate(info ? info[2] : "Start");
      document.getElementById("work-cost").textContent = !route ? "" : UI.translate(route === "chat"
        ? "Uses AI quota. Chat works in the project folder and can edit files."
        : route === "task" ? "Uses AI quota and can change files immediately."
        : "Starting a plan uses AI quota. Review the limits before approving file changes.");
      return route;
    };
    // Unsent requests stay in this browser. Only an explicit start creates a project record.
    const draftKey = "ccc-work-draft:" + JSON.stringify([project, projects.find(p => p.id === project)?.root]);
    const status = document.getElementById("work-draft-status");
    const fields = [routing, mode, teamSelect, securityBox, localTools, mcp, skill, singleSkill, directory, limitInput].filter(Boolean);
    const notice = (message) => {
      const value = message ? UI.translate(message) : "";
      if (status.textContent !== value) status.textContent = value;
    };
    const storageError = () => notice("Draft storage unavailable. Copy your request before leaving.");
    let saved = null;
    const saveDraft = () => {
      if (request.readOnly) return;
      try {
        if (request.value.trim()) {
          const values = Object.fromEntries(fields.map(f => [f.id, f.type === "checkbox" ? f.checked : f.value]));
          const draft = JSON.stringify({ text: request.value, values });
          localStorage.setItem(draftKey, draft);
          saved = draft;
          notice("Draft saved in this browser");
        } else {
          if (saved && localStorage.getItem(draftKey) === saved) localStorage.removeItem(draftKey);
          saved = null;
          notice("");
        }
      } catch { storageError(); }
    };
    const submitted = () => {
      try {
        // Another tab may have started a different draft while this request was in flight.
        if (saved && localStorage.getItem(draftKey) === saved) localStorage.removeItem(draftKey);
      } catch { toast("Could not clear the draft in this browser."); }
    };
    // A draft can already name a subfolder. Never overwrite it as the directory scan arrives.
    let directories;
    const loadDirectories = () => directories ||= api(`${base}/work?view=directories`).then(paths => {
      if (stale(gen)) return;
      const known = new Set(Array.from(directory.options, o => o.value));
      for (const path of paths) if (!known.has(path)) directory.add(new Option(path, path));
      advise();
    }).catch(err => {
      directories = null;
      throw err;
    });
    let estimating = false;
    const estimates = document.getElementById("work-estimates");
    const loadEstimates = async () => {
      if (!settings.open || panel.hidden || estimating) return;
      estimating = true;
      try {
        const history = await api(`${base}/work?view=estimates`);
        if (stale(gen)) return;
        estimates.textContent = history
          ? `${UI.translate("Recent successful goals · median active minutes")} ${history.minutes} (${history.runs}) · ` +
            (history.tokens ? `${history.tokens} tokens (${history.measured})` : UI.translate("Insufficient token history"))
          : UI.translate("Fewer than three successful local runs. Cost estimates are unavailable.");
      } catch (err) {
        estimating = false;
        if (!stale(gen)) estimates.textContent = UI.error(err.message);
      }
    };
    settings.ontoggle = loadEstimates;
    const loadForm = () => {
      loadDirectories().catch(err => { if (!stale(gen)) failure.textContent = UI.error(err.message); });
      loadEstimates();
    };
    const prefillKey = "ccc-work-prefill:" + project;
    let prefill;
    try {
      prefill = sessionStorage.getItem(prefillKey);
      if (prefill) sessionStorage.removeItem(prefillKey);
    } catch { /* The form still works without browser storage. */ }
    try {
      saved = localStorage.getItem(draftKey);
      const draft = JSON.parse(saved);
      if (typeof draft?.text === "string" && draft.text.trim()) {
        request.value = draft.text;
        for (const field of fields) {
          const value = draft.values?.[field.id];
          if (field.type === "checkbox") {
            if (typeof value === "boolean") field.checked = value;
          } else if (typeof value === "string") {
            if (field.options && !Array.from(field.options).some(o => o.value === value)) {
              // Keep explicit requirements visible for validation, never silently substitute defaults.
              if (!value || ![mcp, skill, singleSkill, teamSelect, directory].includes(field)) continue;
              field.add(new Option(value, value));
            }
            field.value = value;
          }
        }
        if (singleSkill.value) singleBox.open = true;
        if (mcp.value || skill.value) requiredBox.open = true;
        if (teamSelect.value !== "auto" || mcp.value || skill.value || securityBox.checked) settings.open = true;
        checkMode();
        showForm(true);
        notice("Draft restored from this browser");
      }
    } catch { storageError(); }
    if (prefill) {
      if (request.value) {
        // Keep the existing request unless the person explicitly replaces it.
        const useSpec = document.createElement("button");
        useSpec.className = "btn small";
        useSpec.textContent = UI.translate("Replace this draft with the specification request");
        useSpec.onclick = () => {
          request.value = prefill;
          request.dispatchEvent(new Event("input"));
          useSpec.remove();
          request.focus();
        };
        request.after(useSpec);
      } else {
        showForm(true);
        request.value = prefill;
        saveDraft();
        request.focus();
      }
    }
    const changed = () => { choice.innerHTML = ""; advise(); saveDraft(); };
    for (const field of fields) field.addEventListener(field === limitInput ? "input" : "change", changed);
    request.addEventListener("input", changed);
    advise();
    if (!panel.hidden) loadForm();

    let pendingChat = "";
    const chatStart = async (text, options) => {
      if (stale(gen)) return;
      if (!options.writable) throw new Error("Turn on write access for this project first");
      if (options.busy) throw new Error(options.busy);
      const defaults = window.cccChatDefaults(options, project);
      if (!options.tools[defaults.tool]) throw new Error("Set up an AI tool on the Chat page first.");
      if (!pendingChat) pendingChat = (await api(`${base}/chats`, { method: "POST", body: defaults })).id;
      await api(`${base}/chats/${encodeURIComponent(pendingChat)}/messages`, { method: "POST", body: { text } });
      submitted();
      if (!stale(gen)) navTo(`/p/${encodeURIComponent(project)}/chat/${encodeURIComponent(pendingChat)}`);
    };
    let planNow = true;
    const start = async (confirmNew, autoPlan = planNow) => {
      if (startButton.disabled) return;
      startButton.classList.add("primary");
      planNow = autoPlan;
      failure.textContent = "";
      const text = request.value.trim();
      if (!text) {
        missing.textContent = UI.translate("Describe what you want first.");
        request.setAttribute("aria-invalid", "true");
        request.focus();
        return;
      }
      const route = autoPlan ? advise() : "goal";
      if (route === "goal" && (!checkMode() || !limitInput.checkValidity())) {
        routing.value = "goal";
        advise();
        settings.open = true;
        if (!checkMode()) mode.focus();
        else limitInput.reportValidity();
        return;
      }
      choice.innerHTML = "";
      request.readOnly = routing.disabled = startButton.disabled = saveButton.disabled = true;
      progress.textContent = UI.translate(route === "chat" ? "Sending your question…" :
        route === "task" ? "Starting your task…" : autoPlan ? "Creating the task and requesting an AI plan…" : "Saving the task without AI…");
      let localAnalysis;
      try {
        if (route !== "chat") {
          await loadDirectories();
          if (stale(gen)) return;
        }
        if (autoPlan) {
          const options = await api(`${base}/chat-options`);
          if (stale(gen)) return;
          if (!options.writable) {
            failure.innerHTML = `${T("This project is read-only. Enable writing before starting work.")} <button class="btn small" id="work-authorize">${T("Enable write")}</button>`;
            failure.querySelector("button").onclick = () => ctx.promptAuthorize(project, () => {
              failure.textContent = "";
              startButton.focus();
            });
            failure.focus();
            return;
          }
          const preview = route === "chat" ? {} : await api(`${base}/work/provider`, {
            method: "POST", body: {requirement: text, route}
          });
          const tool = preview.provider;
          const remote = tool === "chatgpt";
          const connected = (remote || preview.local_analysis) && route === "task" && (await api("/connect/status")).state === "connected";
          const signed = connected && remote ? {} : await ctx.signedInTools(options);
          if (stale(gen)) return;
          const ready = remote ? connected : tool ? signed[tool] : Object.values(signed).some(Boolean);
          if (ready && preview.local_analysis && !remote && !connected) localAnalysis = tool;
          if (!ready) {
            startButton.classList.remove("primary");
            failure.innerHTML = ctx.aiHelp(options, signed, {project, route, current:tool, roles:preview.roles});
            failure.querySelectorAll("[data-use-ai]").forEach(btn => {
              btn.onclick = async () => {
                if (stale(gen) || request.value.trim() !== text || advise() !== route) {
                  startButton.classList.add("primary");
                  failure.textContent = UI.translate("Your request changed. Start again to check the new settings.");
                  return;
                }
                const provider = btn.dataset.useAi;
                request.readOnly = routing.disabled = startButton.disabled = saveButton.disabled = true;
                failure.querySelectorAll("button").forEach(b => { b.disabled = true; });
                try {
                  const roles = Object.fromEntries(preview.roles.map(role => [role, {provider}]));
                  await api(`${base}/config/team`, { method: "POST", body: {
                    revision: preview.revision, changes: {roles}
                  }});
                  if (!stale(gen)) {
                    failure.textContent = "";
                    progress.textContent = UI.translate("AI updated. Start when you are ready.");
                  }
                } catch (err) { failure.textContent = UI.error(err.message); }
                finally {
                  startButton.classList.add("primary");
                  request.readOnly = routing.disabled = startButton.disabled = saveButton.disabled = false;
                  if (!stale(gen)) (failure.textContent ? failure : startButton).focus();
                }
              };
            });
            failure.focus();
            return;
          }
          if (route === "chat") { await chatStart(text, {...options, tools:signed}); return; }
        }
        const team = document.getElementById("work-team")?.value || "auto";
        const security = Boolean(document.getElementById("work-security")?.checked);
        const required = {};
        if (mcp.value) required.mcp = mcp.value;
        if (skill.value) required.skill = skill.value;
        const token_limit = limitInput.value ? limitInput.valueAsNumber : null;
        const working_directory = document.getElementById("work-repository")?.value || undefined;
        if (route === "task") {
          const task = await api(`${base}/work/tasks`, { method: "POST", body: {
            requirement: text, working_directory, local_tools: localTools.checked, local_analysis: localAnalysis,
            required_skill: singleSkill.value || undefined
          } });
          submitted();
          if (!stale(gen)) open(task);
          return;
        }
        const result = await api(`${base}/work/goals`, { method: "POST", body: {
          requirement: text, working_directory, required, token_limit, mode: mode.value, auto_plan: autoPlan,
          request_key: requestKey, confirm_new: confirmNew || undefined, workflow: team, security_review: security
        } });
        if (result.status !== "needs_choice" && result.id) submitted();
        if (stale(gen)) return;
        if (result.status === "needs_choice") { showChoice(result); choice.focus(); return; }
        requestKey = newKey();
        open(result);
      } catch (err) {
        if (stale(gen)) return;
        failure.textContent = UI.error(err.message);
        failure.focus();
      } finally {
        progress.textContent = "";
        request.readOnly = routing.disabled = startButton.disabled = saveButton.disabled = false;
      }
    };
    const describePolicy = (policy) => [
      {quick: T("Quick mode"), standard: T("Standard mode"), custom: T("Autonomous mode")}[policy.mode],
      policy.required?.mcp && "MCP " + esc(policy.required.mcp),
      policy.required?.skill && "Skill " + esc(policy.required.skill),
      policy.token_limit && esc(policy.token_limit) + " tokens"
    ].filter(Boolean).join(" · ");
    const showChoice = (result) => {
      choice.innerHTML = `<div class="work-choice">
        <p><strong>${esc(UI.translate(result.reason === "similar_goal" ? "This looks like work you already have. Continue one of these?" : result.question))}</strong></p>
        ${result.reason === "different_settings" ? `<p>${T("Current settings")} · ${describePolicy(result.current)}<br>
        ${T("Requested settings")} · ${describePolicy(result.requested)}</p>` : ""}
        ${result.choices.map((c) => c.goal_id
          ? `<button type="button" class="btn small" data-continue="${esc(c.goal_id)}" data-no-i18n>${esc(c.title)}</button>`
          : `<span class="pill neutral" data-no-i18n>${esc(c)}</span>`).join(" ")}
        ${["different_settings", "similar_goal"].includes(result.reason) ? `<button type="button" class="btn small primary" data-new-anyway>${T("No, this is separate work")}</button>` : ""}
      </div>`;
      UI.localize(choice);
    };
    startButton.onclick = () => start(false, true);
    saveButton.onclick = () => start(false, false);
    choice.onclick = (event) => {
      const cont = event.target.closest("[data-continue]");
      if (cont) { toast("Describe the change on the next page and ask for a plan revision."); open({ id: cont.dataset.continue }); return; }
      if (event.target.closest("[data-new-anyway]")) { requestKey = newKey(); start(true); }
    };
    return poll;
  }

  return { renderHome, renderList, recommend, routes, workerText, goalStateLabel: state => GOAL_STATE[state]?.[1] || state };
};
