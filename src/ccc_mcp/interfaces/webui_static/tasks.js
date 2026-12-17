// Tasks: the one place work is listed. A piece of work that has several steps is shown as a group
// (a Goal and the tasks its steps run); a one-off task stands alone. ChatGPT and this page read and
// change the same rows (GET /work, POST /work/goals), so what ChatGPT started is here, and what is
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
  const AGENT = { codex: "Codex", claude: "Claude", chatgpt: "ChatGPT" };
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
          ${needs}
          <span class="pill ${tone}">${T(label)}</span>
          ${total ? `<span class="work-progress" role="img" aria-label="${done}/${total}"><span style="width:${percent}%"></span></span><span class="muted num">${done}/${total}</span>` : ""}
        </div>
      </header>
      <ol class="work-steps"${open ? "" : " hidden"}>${steps || `<li class="muted work-nosteps">${T("Steps appear once there is a plan.")}</li>`}</ol>
    </section>`;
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
        ${task.needs_user ? `<span class="pill warning">${T("Needs you")}</span>` : ""}
        <span class="pill ${taskStateTone(task.state)}">${esc(UI.translate(task.state))}</span>
        <button type="button" class="btn small danger quiet" data-delete-task="${esc(task.id)}"${removableStates.has(task.state) ? "" : " data-active"}>${T("Delete")}</button>
      </div>
    </div>`;
  }

  const isDone = (item) => Boolean(item.finished) && !item.needs_user;

  function listHtml(data) {
    const { project_id: project, groups, singles } = data;
    const runs = data.skill_runs || [];
    if (!groups.length && !singles.length && !runs.length) {
      return `<div class="empty" data-key="empty">${T("Nothing here yet. Tell ChatGPT what you want built, or describe it above.")}</div>`;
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
      const tool = { claude: "Claude Code", codex: "Codex" }[run.tool] || run.tool;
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
    const target = ids.includes(remembered) ? remembered : ids.length === 1 ? ids[0] : "";
    if (target) { location.replace(`#/p/${encodeURIComponent(target)}/tasks`); return; }
    location.replace("#/");
  }

  // ---- the page -----------------------------------------------------------------------------------

  async function renderList() {
    const gen = getGen();
    const project = parseRoute().project;
    const base = `/projects/${encodeURIComponent(project)}`;
    layout(loadingView());
    let data, projects;
    try { [data, projects] = await Promise.all([api(`${base}/work`), api("/projects")]); }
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
      <details class="work-intro"${nothing ? " open" : ""}>
        <summary>${T("What is this page for?")}</summary>
        <p>${T("Hand over a piece of work that takes several steps: a feature, a bug fix or a specification. A team of AI roles plans it, does it, tests it on your computer and asks you to confirm after each stage.")}</p>
        <ol class="work-flow" aria-label="${esc(UI.translate("How it goes"))}">
          <li>${T("You describe what you want")}</li><li>${T("The team plans it in stages")}</li>
          <li>${T("You approve the plan once")}</li><li>${T("It works; you confirm each stage")}</li>
        </ol>
        <p class="muted">${T("Already have a specification? Write: build what docs/your-file.md describes. The planner reads the file, and the language it names is set up for you.")}</p>
        <p class="muted">${T("For a quick question or a one-line change you do not need this page: just ask ChatGPT.")}</p>
      </details>
      <section class="work-new">
        <label for="work-text">${T("What do you want done?")}</label>
        <textarea id="work-text" required aria-describedby="work-text-error" rows="3" maxlength="100000" placeholder="${esc(UI.translate("Describe it the way you would to a colleague. ChatGPT can start work too, and it shows up here."))}"></textarea>
        <div role="alert" id="work-text-error"></div>
        <div class="work-team">
          ${data.repositories?.length ? `<label for="work-repository">${T("Working directory")}</label>
          <select id="work-repository">
            <option value="">${T("Detect from the request, otherwise use the project folder")}</option>
            <option value=".">${T("Use the project folder")}</option>
            ${data.repositories.map(path => `<option value="${esc(path)}" data-no-i18n>${esc(path)}</option>`).join("")}
          </select>` : ""}
          <label for="work-team">${T("Which team should do it?")}</label>
          <select id="work-team" aria-describedby="work-team-help"><option value="auto">${T("Let ccc-mcp choose (recommended)")}</option></select>
          <p class="hint" id="work-team-help">${T("It reads your request: a request for a specification goes to the specification team, anything else to your project's own team.")}</p>
          <label for="work-mode">${T("How should the team work?")}</label>
          <select id="work-mode" aria-describedby="work-mode-hint work-conflict">
            <option value="auto">${T("Choose Quick for small edits, otherwise Standard")}</option>
            <option value="standard">${T("Standard · 3 tries per stage")}</option>
            <option value="quick">${T("Quick · prefer one stage, 2 tries, optional Skills by path")}</option>
            <option value="custom">${T("Autonomous · 5 tries, no default time or run limit")}</option>
          </select>
          <p id="work-mode-hint" class="hint">${T("Quick and Standard pause for questions or timeouts. Each stage adds 12 AI runs and 30 minutes to the shared budget, up to 100 runs and 240 minutes.")}</p>
          <p class="hint">${data.history ? `${T("Recent successful goals · median active minutes")} ${esc(data.history.minutes)} (${esc(data.history.runs)})
            · ${data.history.tokens ? `${esc(data.history.tokens)} tokens (${esc(data.history.measured)})` : T("Insufficient token history")}`
            : T("Fewer than three successful local runs. Cost estimates are unavailable.")}</p>
          <label for="work-limit">${T("Stop new AI steps after this many reported tokens")}</label>
          <input id="work-limit" aria-describedby="work-limit-help" type="number" min="1" max="1000000000" step="1" placeholder="${T("Use project default")}">
          <p class="hint" id="work-limit-help">${T("Planning counts. A running step can exceed the limit. Missing usage cannot be counted.")}</p>
          <div role="alert" id="work-conflict"></div>
          <details id="work-required" data-morph-skip>
            <summary>${T("Require MCP or Skill for local development")}</summary>
            <p class="hint">${T("In Quick or Standard, each local Codex or Claude developer step must include the selected Skill text and show a successful MCP call. Missing proof pauses the step. Files may already have changed.")}</p>
            <div id="work-tools-status" role="status" class="hint"></div>
            <label for="work-mcp">MCP</label><select id="work-mcp"><option value="">${T("Optional")}</option></select>
            <label for="work-skill">Skill</label><select id="work-skill"><option value="">${T("Optional")}</option></select>
          </details>
          <label class="work-security"><input type="checkbox" id="work-security"> <span>${T("Add a security review when everything is done")}</span></label>
          <p class="hint">${T("After the last stage, a security reviewer checks what this goal changed and gives a score out of 100. You choose which problems to fix.")}</p>
        </div>
        <div class="work-new-actions">
          <button class="btn primary" id="work-start" type="button">${T("Start")}</button>
          <button class="btn" id="work-save" type="button">${T("Save without AI")}</button>
          <span class="hint">${T("Starting a plan uses AI quota. Review the limits before approving file changes.")}</span>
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
    api("/deferred-issues").then((items) => {
      const count = document.getElementById("backlog-count");
      // only this project's: the list underneath is shared by every project, each has its own
      const waiting = items.filter((item) => item.project_id === project && item.state === "waiting").length;
      if (count && !stale(gen) && waiting) count.textContent = ` (${waiting})`;
    }).catch(() => {});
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
    };
    const refresh = async () => {
      const fresh = await api(`${base}/work`);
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
    api(`${base}/settings`).then((overview) => {
      if (stale(gen)) return;
      teams = (overview.workflow_choices || []).filter((flow) => flow.goal_ready && !flow.legacy);
      const keep = teamSelect.value;
      teamSelect.innerHTML = `<option value="auto">${esc(UI.translate("Let ccc-mcp choose (recommended)"))}</option>` + teams.map((flow) => {
        const help = (window.cccFlowHelp || {})[flow.id];
        const label = `${flow.builtin ? UI.translate(flow.name) : flow.name}${help && flow.builtin ? ` — ${UI.translate(help.tag)}` : ""}`;
        return `<option value="${esc(flow.id)}" data-no-i18n>${esc(label)}</option>`;
      }).join("");
      teamSelect.value = teams.some((flow) => flow.id === keep) ? keep : "auto";
    }).catch(() => { /* the default choice still works */ });
    teamSelect.onchange = () => {
      const flow = teams.find((item) => item.id === teamSelect.value);
      teamHelp.textContent = flow ? describe(flow) : defaultHelp;
    };

    // "Build from this document" on a finished specification arrives here with the request already typed.
    try {
      const prefill = sessionStorage.getItem("ccc-work-prefill");
      if (prefill) {
        sessionStorage.removeItem("ccc-work-prefill");
        const box = document.getElementById("work-text");
        if (box && !box.value) { showForm(true); box.value = prefill; box.focus(); }
      }
    } catch (err) { /* storage can be blocked; nothing is lost */ }

    // ---- a new request: the same call ChatGPT's start_goal makes ----------------------------------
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
        for (const name of Object.keys(servers.installed || {})) mcp.add(new Option(name, name));
        for (const item of skills) skill.add(new Option(item.id, item.id));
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
    let planNow = true;
    const start = async (confirmNew, autoPlan = planNow) => {
      if (startButton.disabled) return;
      planNow = autoPlan;
      failure.textContent = "";
      const text = request.value.trim();
      if (!text) {
        missing.textContent = UI.translate("Describe what you want first.");
        request.setAttribute("aria-invalid", "true");
        request.focus();
        return;
      }
      if (!checkMode()) { mode.focus(); return; }
      if (!limitInput.reportValidity()) return;
      choice.innerHTML = "";
      startButton.disabled = saveButton.disabled = true;
      progress.textContent = UI.translate(autoPlan ? "Creating the task and requesting an AI plan…" : "Saving the task without AI…");
      try {
        const team = document.getElementById("work-team")?.value || "auto";
        const security = Boolean(document.getElementById("work-security")?.checked);
        const required = {};
        if (mcp.value) required.mcp = mcp.value;
        if (skill.value) required.skill = skill.value;
        const token_limit = limitInput.value ? limitInput.valueAsNumber : null;
        const working_directory = document.getElementById("work-repository")?.value || undefined;
        const result = await api(`${base}/work/goals`, { method: "POST", body: {
          requirement: text, working_directory, required, token_limit, mode: mode.value, auto_plan: autoPlan,
          request_key: requestKey, confirm_new: confirmNew || undefined, workflow: team, security_review: security
        } });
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
        startButton.disabled = saveButton.disabled = false;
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

  return { renderHome, renderList };
};
