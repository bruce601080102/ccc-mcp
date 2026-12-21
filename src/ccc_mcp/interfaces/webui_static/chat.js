// "Chat": talk to Codex, Claude Code or Gemini CLI, which works in the project right away. Not a workflow: one
// message is one turn of the CLI, what it says and does appears as it happens, and what it changed is
// written back to ccc-mcp's records.
// The little of Markdown that AI answers actually use: bold, code, headings, lists and web links. The whole
// text is escaped before anything is added, so an answer can never put its own element or handler on the
// page; only links that start with http(s) become links.
window.cccMarkdown = function (text, esc, codeButton) {
  "use strict";
  const inline = (raw) => {
    const codes = [];
    const keep = (html) => `\u0000${codes.push(html) - 1}\u0000`;
    // Code and links are set aside first, so nothing inside them is read as formatting.
    let out = esc(raw)
      .replace(/`([^`\n]+)`/g, (_, code) => keep(`<code>${code}</code>`))
      .replace(/\[([^\]\n]+)\]\(([^)\s]+)\)/g, (_, label, url) => keep(/^https?:\/\//i.test(url)
        ? `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`
        : `${label} <code>${url}</code>`));
    // "**" next to a slash is a file pattern such as src/**/*.go, not bold.
    out = out.replace(/(^|[^\w/\\*])\*\*(?=[^\s/*])(.+?)(?<=[^\s/])\*\*(?![\w/*])/g, "$1<strong>$2</strong>");
    // What was set aside may itself hold something set aside (code inside a link's words).
    const restore = (value) => value.replace(/\u0000(\d+)\u0000/g, (_, index) => restore(codes[index]));
    return restore(out);
  };

  const lines = String(text ?? "").replace(/\u0000/g, "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let paragraph = [];
  let list = null;                    // { tag, start, items: [{ nested, text: [] }] }
  const endParagraph = () => {
    if (paragraph.length) out.push(`<p>${paragraph.map(inline).join("<br>")}</p>`);
    paragraph = [];
  };
  const endList = () => {
    if (!list) return;
    const start = list.tag === "ol" && list.start !== 1 ? ` start="${list.start}"` : "";
    out.push(`<${list.tag}${start}>${list.items.map((item) =>
      `<li${item.nested ? ' class="is-nested"' : ""}>${item.text.map(inline).join("<br>")}</li>`).join("")}</${list.tag}>`);
    list = null;
  };

  for (let at = 0; at < lines.length; at += 1) {
    const line = lines[at];
    const fence = /^\s*(```|~~~)/.exec(line);
    if (fence) {
      endParagraph(); endList();
      const body = [];
      for (at += 1; at < lines.length && !lines[at].trim().startsWith(fence[1]); at += 1) body.push(lines[at]);
      const code = body.join("\n");
      const pre = `<pre><code>${esc(code)}</code></pre>`;
      out.push(codeButton ? `<div class="chat-code">${pre}${codeButton(code)}</div>` : pre);
      continue;
    }
    const heading = /^#{1,6}\s+(.*)$/.exec(line);
    const item = /^(\s*)(?:([-*+])|(\d{1,9})[.)])\s+(.*)$/.exec(line);
    if (heading) {
      endParagraph(); endList();
      out.push(`<p class="chat-heading"><strong>${inline(heading[1])}</strong></p>`);
    } else if (item) {
      endParagraph();
      const nested = item[1].length >= 2 && Boolean(list);
      const tag = item[3] ? "ol" : "ul";
      if (list && !nested && list.tag !== tag) endList();
      if (!list) list = { tag, start: item[3] ? Number(item[3]) : 1, items: [] };
      list.items.push({ nested, text: [item[4]] });
    } else if (!line.trim()) {
      endParagraph(); endList();
    } else if (list && /^\s+/.test(line)) {
      list.items[list.items.length - 1].text.push(line.trim());
    } else {
      endList();
      paragraph.push(line);
    }
  }
  endParagraph(); endList();
  return out.join("");
};

// Both the chat page and the unified request box use the same local provider defaults.
window.cccChatDefaults = function (options) {
  const enabled = options.tools;
  const primary = enabled.copilot && options.builtin_models.find(m => m.default);
  const tool = primary ? "copilot" : enabled.codex ? "codex" : enabled.claude ? "claude" : enabled.gemini ? "gemini" : enabled.copilot ? "copilot" : "codex";
  return { tool, model: tool === "copilot" ? (primary || options.builtin_models[0]).id : "", effort: "", goal_id: "" };
};

window.cccChat = function (ctx) {
  "use strict";
  const { api, esc, UI, layout, navTo, toast, parseRoute, stale, getGen, livePoll, morphContent, loadingView,
    errorView, rememberedProject, promptAuthorize, showModal } = ctx;
  const T = (text) => esc(UI.translate(text));
  const NAMES = { copilot: "Copilot SDK", codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)" };
  const drafts = new Map();              // chat id (or "new:project") -> unsent text; survives repaints
  const modes = new Map();
  const attached = new Map();            // the same key -> files waiting to go with the next message
  const sizeText = (bytes) => bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;

  async function renderHome() {
    const gen = getGen();
    layout(loadingView());
    let projects;
    try { projects = await api("/projects"); } catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    const ids = projects.map((p) => p.id);
    const remembered = rememberedProject();
    const target = ids.includes(remembered) ? remembered : ids[0];
    if (target) navTo(`/p/${encodeURIComponent(target)}/chat`);
    else layout(`<div class="empty">${T("Add a project first.")}</div>`);
  }

  const option = (value, label, selected) =>
    `<option value="${esc(value)}"${value === (selected || "") ? " selected" : ""} data-no-i18n>${esc(label)}</option>`;

  async function render() {
    const gen = getGen();
    const route = parseRoute();
    const project = route.project;
    const chatId = route.sub || "";
    const base = `/projects/${encodeURIComponent(project)}`;
    layout(loadingView());
    let projects, options, chats, models = null, modelsError = "", chat = null, events = [];

    try {
      [projects, options, chats] = await Promise.all([api("/projects"), api(`${base}/chat-options`), api(`${base}/chats`)]);
      if (chatId) chat = await api(`${base}/chats/${encodeURIComponent(chatId)}`);
    } catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    const picked = window.cccChatDefaults(options);
    if (chat) {
      events = chat.events;
      Object.assign(picked, { tool: chat.tool, model: chat.model || "", effort: chat.effort || "", goal_id: chat.goal_id || "" });
    }

    const key = chatId || `new:${project}`;
    // "/" at the start of a message lists the skills, as in Claude Code.
    const menu = { index: 0, closed: "" };
    const matches = () => {
      const typed = /^\/(\S*)$/.exec(drafts.get(key) || "");
      if (!typed || menu.closed === typed[0]) return [];
      const wanted = typed[1].toLowerCase();
      return (options.skills || []).filter(skill => skill.name.toLowerCase().includes(wanted))
        .sort((a, b) => Number(!a.name.toLowerCase().startsWith(wanted)) - Number(!b.name.toLowerCase().startsWith(wanted)))
        .slice(0, 50);
    };
    const menuHtml = () => {
      const found = matches();
      menu.index = Math.min(menu.index, Math.max(found.length - 1, 0));
      return found.length ? `<ul class="chat-skills" role="listbox" aria-label="${T("Skills")}">${found.map((skill, index) =>
        `<li role="option" aria-selected="${index === menu.index}" data-key="skill-${esc(skill.name)}" data-skill="${esc(skill.name)}">
          <code data-no-i18n>/${esc(skill.name)}</code><span class="muted" data-no-i18n>${esc(skill.source)}</span>
          <small data-no-i18n>${esc(window.cccChatSkills.describe(skill, UI).summary)}</small></li>`).join("")}</ul>` : "";
    };
    const { recommend, routes, workerText } = ctx.intake;
    let sending = false, pendingId = chatId, duplicate = null, allowTools = true;
    function workCard(id) {
      const item = chat?.work?.[id];
      if (!item) return `<span class="muted">${T("Work no longer available")}</span>`;
      const href = `#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(id)}`;
      const action = item.state === "AWAITING_APPROVAL" ? "Review plan" : item.issues.length ? "View issues" : "View progress";
      return `<article class="chat-work">
        <div><strong>${esc(id)} · ${T(item.state)}</strong> <a href="${href}">${T(action)} →</a></div>
        ${item.title ? `<div data-no-i18n>${esc(item.title)}</div>` : ""}
        ${item.total ? `<div>${T("Stages passed")} ${item.done} / ${item.total}</div><progress max="${item.total}" value="${item.done}"></progress>` : ""}
        ${item.worker ? `<div>${esc(workerText(item.worker))}</div>` : ""}
        ${item.current ? `<div data-no-i18n>${esc(item.current)}</div>` : ""}
        ${item.issues.map(issue => `<div class="chat-todo"><strong>${T("To do")}</strong> · ${T(issue)}</div>`).join("")}
        ${item.resolved ? `<small>${T("Resolved")} · ${item.resolved}</small>` : ""}
      </article>`;
    }

    function decide(text) {
      const manual = modes.get(key) || "auto";
      const direct = waiting().length || text.startsWith("/");
      if (direct) return {route:"chat", why:T("Attachments and slash commands run in project chat."), direct:true};
      let suggestion = recommend(text);
      const follows = /^(?:好[，,。 ]*|那就|請|就|直接|麻煩|幫我)*(?:照|按|依|用剛才|用上面|開始做|動手|做吧|改好|實作吧|執行吧)|^(?:go ahead|do it|implement (?:it|that)|apply (?:it|that)|proceed)\b/i;
      let followsPlan = false;
      if (events.length && follows.test(text) && !/[?？]|不要動手|先別|只討論|只分析|先不要|先解釋|說明一下|先討論/.test(text)) {
        const prior = [];
        for (let i = events.length - 1; i >= 0 && prior.length < 3; i--) {
          const row = events[i];
          if (!["user","text"].includes(row.kind)) continue;
          if (prior.at(-1)?.id !== row.turn_id) prior.push({id: row.turn_id, text:""});
          const part = prior.at(-1);
          part.text = (row.text + " " + part.text).slice(-3200);
        }
        const proposal = recommend("幫我完成 " + prior.reverse().map(p => p.text).join(" ") + " " + text, true);
        if (suggestion.route !== "goal") suggestion = proposal;
        followsPlan = true;
      }
      const mode = manual === "auto" ? suggestion.route || "chat" : manual;
      const why = manual !== "auto" ? T(routes[mode][1]) :
        (followsPlan ? T("Based on the preceding discussion.") + " " : "") +
        (suggestion.signal ? esc(UI.translate("Matched “{term}”.").replace("{term}", () => suggestion.signal)) + " " : "") +
        T(suggestion.why);
      return {route:mode, why};
    }
    function advise() {
      const manual = modes.get(key) || "auto";
      const text = (drafts.get(key) || "").trim();
      const decision = decide(text);
      const picker = document.getElementById("chat-route");
      picker.value = decision.direct ? "chat" : manual;
      picker.disabled = !!decision.direct || sending;
      const label = routes[decision.route][0];
      const handoff = (events.length || picked.goal_id) && !/^(?:另開|新話題|換個話題|忽略前文|new topic|ignore (?:the )?previous)/i.test(text);
      document.getElementById("chat-permission").hidden = decision.route !== "task";
      const part = document.getElementById("chat-advice");
      part.innerHTML = !text && !decision.direct ? T("Choosing a mode happens on this device and uses no AI quota.") :
        `<strong>${T(manual === "auto" || decision.direct ? "Recommended" : "Your choice")} · ${T(label)}</strong> ${decision.why}` +
        (decision.route === "chat" ? "" : `<div>${handoff ? T("Relevant context will follow.") + " " : ""}${T("Project team settings apply. Extra checks and fixes can improve quality but may take more time and tokens.")}</div>`);
      const send = document.getElementById("chat-send");
      if (send) {
        send.textContent = UI.translate(decision.route === "chat" ? "Send" : routes[decision.route][2]);
        if (sending) send.disabled = true;
      }
    }
    // Keep raw Markdown and command text out of attributes and copy only the selected item.
    const copyValues = new Map();
    function copyButton(id, label, text) {
      copyValues.set(id, text);
      return `<button type="button" class="chat-copy" data-chat-copy="${id}" title="${T(label)}" aria-label="${T(label)}"><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="8" width="13" height="13" rx="3"/><path d="M8 5a3 3 0 0 1 3-2h7a3 3 0 0 1 3 3v7a3 3 0 0 1-2 3"/></svg></button>`;
    }
    const eventHtml = (item) => {
      const wrap = (cls, body) => `<div class="chat-item ${cls}" data-key="ev-${item.seq}">${body}</div>`;
      const copy = (label, text = item.text) => copyButton(String(item.seq), label, text);
      const first = item.text.split("\n")[0];
      if (item.kind === "work") return wrap("is-work", workCard(item.text));
      if (item.kind === "user") return wrap("is-user", `${copy("Copy message")}<div class="chat-bubble" data-no-i18n>${esc(item.text)}</div>`);
      if (item.kind === "attachment") {
        let file = {};
        try { file = JSON.parse(item.text); } catch (_) { /* shown as nothing */ }
        return wrap("is-attachment", `<span class="chat-file">📎 <span data-no-i18n>${esc(file.name || "")}</span> <small class="muted">${esc(sizeText(file.size || 0))}</small></span>`);
      }
      if (item.kind === "text") {
        let index = 0;
        const markdown = window.cccMarkdown(item.text, esc, code => copyButton(`${item.seq}-${index++}`, "Copy code", code));
        return wrap("is-answer", `<div class="chat-answer" data-no-i18n>${markdown}</div>${copy("Copy reply")}`);
      }
      if (item.kind === "command") return wrap("is-step is-command", `<code data-no-i18n>${esc(item.text)}</code>${copy("Copy command", item.text.replace(/^\$ /, ""))}`);
      if (item.kind === "visual") {
        let proof = {};
        try { proof = JSON.parse(item.text); } catch (_) { /* unknown evidence */ }
        const list = (title, items) => Array.isArray(items) && items.length
          ? `<div>${T(title)} · <span data-no-i18n>${esc(items.join(", "))}</span></div>` : "";
        return wrap("is-step", list("Skill text in request", proof.included)
          + list("Unchanged Skill reused in this chat", proof.reused_guides)
          + list("Skill index only", proof.guide_indexes)
          + list("Selected sections only", proof.excerpts) + list("Confirmed Skill scripts", proof.skill_scripts)
          + list("Script mentioned in a command, result unconfirmed", proof.script_mentions)
          + (proof.visual_views ? `<div>${T("Distinct previews opened")} · ${esc(proof.visual_views)}</div>` : "")
          + (proof.nonvisual ? "" : `<div>${T("Visual acceptance still needs a check of the actual output.")}</div>`));
      }
      if (item.kind === "memory") return wrap("is-step", `${T("Related project records provided")} <code data-no-i18n>${esc(item.text)}</code>`);
      if (item.kind === "usage") return wrap("is-usage", usageHtml(item.text));
      if (item.kind === "output") return wrap("is-step", `<details><summary>${T("Command output")}</summary><div class="chat-code"><pre data-no-i18n>${esc(item.text)}</pre>${copy("Copy output")}</div></details>`);
      if (item.kind === "file") return wrap("is-step is-file", `<span>${T("Edited")}</span> <code data-no-i18n>${esc(item.text)}</code>`);
      if (item.kind === "tool") return wrap("is-step", `<span>${T("Used")}</span> <code data-no-i18n>${esc(first)}</code>`);
      return wrap("is-error", `<p role="alert" data-no-i18n>${esc(UI.error(item.text))}</p>`);
    };

    const { short, fill, quotaHtml: limitsHtml } = window.cccUsage(esc, UI);
    const share = (used, window) => Math.min(100, Math.round((used / window) * 100));

    // What one reply used, as a quiet line under it.
    function usageHtml(raw) {
      let used;
      try { used = JSON.parse(raw); } catch (_) { return ""; }
      const parts = [];
      if (used.turn) parts.push(fill("This reply: {input} read ({cached} from cache), {output} written", {
        input: short(used.turn.input), cached: short(used.turn.cached), output: short(used.turn.output) }));
      if (used.context?.window) parts.push(fill("Conversation space: {left} left of {window} ({percent}% used)", {
        left: short(Math.max(0, used.context.window - used.context.used)), window: short(used.context.window),
        percent: share(used.context.used, used.context.window) }));
      return parts.length ? `<small class="muted" data-no-i18n>${esc(parts.join(" · "))}</small>` : "";
    }

    let saving = false;
    const checks = new Map();
    const controls = () => {
      const info = picked.tool === "copilot" ? {models:options.builtin_models} : models?.[picked.tool] || {};
      const list = info.models || [];
      const standard = picked.tool === "copilot" ? {effort: list.find(m => m.id === picked.model)?.default_effort} : info.defaults || {};
      const fallback = (value) => `${UI.translate("Default")}${value ? ` · ${value}` : ""}`;
      const known = list.some((m) => m.id === picked.model);
      // a model that lists no levels of its own (the Claude CLI does not) offers the tool's levels, not none
      const own = list.find((m) => m.id === picked.model)?.efforts;
      const efforts = picked.tool === "gemini" ? [] : picked.tool === "copilot" ? own || [] : own?.length ? own : info.efforts?.length ? info.efforts : ["low", "medium", "high"];
      const locked = chat?.running || saving ? " disabled" : "";
      return `<div class="chat-controls">
        <label>${T("AI tool")}<select id="chat-tool"${locked}>${["codex", "claude", "gemini", "copilot"].filter((name) => options.tools[name]).map((name) => option(name, NAMES[name], picked.tool)).join("")}</select></label>
        <label>${T("Model")}<select id="chat-model"${locked}>${option("", fallback(standard.model), picked.model)}${list.map((m) => option(m.id, m.label || m.id, picked.model)).join("")}${picked.model && !known ? option(picked.model, picked.model, picked.model) : ""}</select></label>
        <label${picked.tool === "gemini" ? " hidden" : ""}>${T("Thinking level")}<select id="chat-effort"${!efforts.length || list.find((m) => m.id === picked.model)?.local ? " disabled" : locked}>${option("", fallback(standard.effort), picked.effort)}${efforts.map((level) => option(level, level, picked.effort)).join("")}</select></label>
        <label>${T("Record to work")}<select id="chat-goal"${locked}><option value="">${T("None")}</option>${options.goals.map((g) => option(g.id, `${g.id} ${g.title}`.slice(0, 60), picked.goal_id)).join("")}</select></label>
      </div>
      ${picked.tool === "copilot" ? `<button class="btn small" type="button" id="chat-test"${locked}>${T("Test chat")}</button>
        <span role="status">${esc(checks.get(picked.model) || UI.translate("Connection not tested"))}</span>` : ""}
      ${modelsError ? `<p class="hint" role="alert">${esc(UI.translate("The model list could not be read ({reason}).").replace("{reason}", modelsError))}</p>`
        : models ? "" : `<p class="hint">${T("Reading the model list…")}</p>`}
      <p class="hint">${T(picked.tool === "copilot" ? "Built-in agent · settings and permissions apply to the next message." : picked.tool === "gemini" ? "Gemini CLI chooses its thinking level. It can edit files and run commands with your account permissions." : picked.tool === "claude"
        ? "Claude Code can change files and run commands directly on this computer: there is no sandbox."
        : "Codex can change files and run commands inside the project folder (sandbox, no network).")}</p>
      ${picked.tool === "copilot" ? "" : limitsHtml(options.usage?.[picked.tool], picked.tool, "No limit figures yet: they appear after a message is answered.")}`;
    };

    // A CLI can interleave progress messages with tool calls. Only fold a completed
    // sequence if it has a reply after the last tool. Errors and work cards stay inline.
    function activityHtml(steps) {
      const counts = [["command", "Commands"], ["tool", "Tool calls"], ["file", "File edits"]]
        .map(([kind, label]) => {
          const count = steps.filter(row => row.kind === kind).length;
          return count ? `<span>${T(label)} ${count}</span>` : "";
        }).join("");
      return `<details class="chat-activity" data-key="activity-${steps[0].seq}">
        <summary>${T("Execution log")}${counts}</summary>
        <div class="chat-steps">${steps.map(eventHtml).join("")}</div>
      </details>`;
    }

    function transcript() {
      copyValues.clear();
      const rows = [];
      for (const event of events) {
        const last = rows.at(-1);
        if (event.kind === "text" && last?.kind === "text" && last.turn_id === event.turn_id) {
          last.text += event.text;
        } else rows.push({...event});
      }
      const done = new Set(chat.turns.filter(turn => turn.status === "DONE").map(turn => turn.id));
      const parts = [];
      const activity = new Set(["command", "tool", "file", "output", "text"]);
      for (let i = 0; i < rows.length;) {
        const row = rows[i];
        if (!done.has(row.turn_id) || !activity.has(row.kind)) {
          parts.push(eventHtml(row));
          i++;
          continue;
        }
        const start = i++;
        while (i < rows.length && rows[i].turn_id === row.turn_id && activity.has(rows[i].kind)) i++;
        if (i > start + 1 && rows[i - 1].kind === "text") {
          parts.push(activityHtml(rows.slice(start, i - 1)), eventHtml(rows[i - 1]));
        } else {
          for (let j = start; j < i; j++) parts.push(eventHtml(rows[j]));
        }
      }
      return parts.join("");
    }

    const html = () => {
      const running = Boolean(chat?.running);
      const turn = chat?.turns?.at(-1);
      const usage = events.findLast(e => e.kind === "usage" && (!turn || e.turn_id === turn.id));
      window.cccMeter?.context(chat?.tool, usage?.text, options.usage, chat?.model);
      const changed = (chat?.turns || []).flatMap((t) => t.files);
      const why = !options.writable ? "Turn on write access for this project first"
        : !running && options.busy ? options.busy : "";
      return `<div class="title-row"><div><h1>${T("Chat")}</h1>
          <div class="sub"><select id="chat-project" aria-label="${T("Project")}">${projects.map((p) => option(p.id, p.id, project)).join("")}</select></div></div></div>
        <div class="chat-page">
          <nav class="chat-list" aria-label="${T("Chats")}">
            <a class="btn" href="#/p/${encodeURIComponent(project)}/chat">${T("New chat")}</a>
            <ul>${chats.map((item) => `<li class="chat-row" data-key="c-${esc(item.id)}"><a class="${item.id === chatId ? "is-current" : ""}" href="#/p/${encodeURIComponent(project)}/chat/${encodeURIComponent(item.id)}">
              <span data-no-i18n>${esc(item.title || item.id)}</span><small class="muted" data-no-i18n>${esc(NAMES[item.tool])}</small></a>
              <button type="button" class="chat-delete" data-chat-delete="${esc(item.id)}" aria-label="${T("Delete chat")}" title="${T("Delete chat")}">${T("Delete")}</button></li>`).join("")}</ul>
          </nav>
          <section class="chat-main">
            ${controls()}
            <div class="chat-log" id="chat-log" aria-live="polite">
              ${events.length ? transcript() : `<p class="muted">${T("Describe what you need. Check the suggested mode below before sending.")}</p>`}
              ${picked.goal_id && chat?.work?.[picked.goal_id] && !events.some(e => e.kind === "work" && e.text === picked.goal_id) ? workCard(picked.goal_id) : ""}
              ${running ? `<div class="chat-item is-working" data-key="working">${T("Working…")}</div>` : ""}
              ${turn?.status === "STOPPED" ? `<p class="muted" data-key="stopped">${T("Stopped. What was already changed stays.")}</p>` : ""}
            </div>
            ${changed.length ? `<details class="chat-changed"><summary>${esc(UI.translate("Files changed in this chat ({n}), recorded for other work").replace("{n}", new Set(changed).size))}</summary>
              <ul class="mono" data-no-i18n>${[...new Set(changed)].slice(0, 50).map((name) => `<li>${esc(name)}</li>`).join("")}</ul></details>` : ""}
            ${menuHtml()}
            ${chipsHtml()}
            <div class="chat-route" data-key="chat-routing">
              <select id="chat-route" aria-label="${T("How to handle this request")}" aria-describedby="chat-advice">
                <option value="auto">${T("Choose automatically")}</option>
                ${Object.entries(routes).map(([mode, info]) => `<option value="${mode}">${T(info[0])}</option>`).join("")}
              </select>
              <div id="chat-advice" role="status" class="hint" data-no-i18n></div>
              <button type="button" class="chat-skill-toggle" id="chat-browse" aria-haspopup="dialog">
                <svg class="icon" viewBox="0 0 20 20" aria-hidden="true"><path d="m2 6 8-4 8 4-8 4zM2 10l8 4 8-4M2 14l8 4 8-4"/></svg>
                ${T("Available skills")} <span>${options.skills.length}</span>
              </button>
            </div>
            <div id="chat-skill-host" data-morph-skip></div>
            <label id="chat-permission" class="hint" hidden><input type="checkbox" id="chat-local-tools"${allowTools ? " checked" : ""}>
              ${T("Allow the developer to run commands, install dependencies, build and test on this computer")}</label>
            <div id="chat-choice" data-morph-skip></div>
            <form class="chat-composer" id="chat-form">
              <button type="button" class="btn chat-clip" id="chat-attach" title="${T("Attach files (you can also drop or paste them)")}" aria-label="${T("Attach files")}"${why ? " disabled" : ""}>📎</button>
              <input type="file" id="chat-files" multiple hidden />
              <textarea id="chat-text" rows="3" maxlength="100000" aria-label="${T("Message")}" placeholder="${T("Message (Enter sends, Shift+Enter adds a line, / calls a skill)")}">${esc(drafts.get(key) || "")}</textarea>
              ${running ? `<button type="button" class="btn danger" id="chat-stop">${T("Stop")}</button>`
                : `<button type="submit" class="btn primary" id="chat-send"${why ? " disabled" : ""}>${T("Send")}</button>`}
            </form>
            ${why ? `<p class="muted">${T(why)}${!options.writable ? ` <button type="button" class="btn small" id="chat-authorize">${T("Turn it on")}</button>` : ""}</p>` : ""}
          </section>
        </div>`;
    };

    const log = () => document.getElementById("chat-log");
    const atEnd = () => { const el = log(); return !el || el.scrollHeight - el.scrollTop - el.clientHeight < 80; };
    const toEnd = () => { const el = log(); if (el) el.scrollTop = el.scrollHeight; };
    let painted = false;
    const draw = () => {
      const follow = !painted || atEnd();
      if (painted) morphContent(html()); else { layout(html()); painted = true; }
      bind();
      advise();
      if (follow) toEnd();
    };

    const refresh = async () => {
      if (chatId) {
        const after = events.length ? events.at(-1).seq : 0;
        const next = await api(`${base}/chats/${encodeURIComponent(chatId)}?after=${after}`);
        const wasRunning = chat?.running;
        if (after < (events.at(-1)?.seq || 0)) return;
        chat = next;
        events = events.concat(next.events.filter((item) => !events.some((had) => had.seq === item.seq)));
        if ((wasRunning && !next.running) || (options.busy && !next.running) || (next.events.some(e => e.kind === "work"))) { options = await api(`${base}/chat-options`); chats = await api(`${base}/chats`); }
      } else {
        options = await api(`${base}/chat-options`);
      }
      if (!stale(gen)) draw();
    };

    const saveSettings = async () => {
      if (!chatId) { draw(); return; }
      if (saving) return;
      saving = true;
      draw();
      try {
        const next = await api(`${base}/chats/${encodeURIComponent(chatId)}`, { method: "POST", body: picked });
        chat = next; await refresh(); toast("Saved.");
      } catch (err) { toast(err.message, true); }
      Object.assign(picked, {tool:chat.tool, model:chat.model || "", effort:chat.effort || "", goal_id:chat.goal_id || ""});
      saving = false;
      draw();
    };

    const waiting = () => attached.get(key) || [];
    const chipsHtml = () => waiting().length ? `<ul class="chat-chips" aria-label="${T("Attached files")}">${waiting().map((file, index) =>
      `<li class="chat-chip${file.error ? " is-bad" : ""}" data-key="chip-${index}-${esc(file.name)}"><span data-no-i18n>📎 ${esc(file.name)}</span>
        <small class="muted" data-no-i18n>${file.error ? esc(file.error) : file.id ? esc(sizeText(file.size)) : esc(UI.translate("Uploading…"))}</small>
        <button type="button" class="chat-chip-x" data-unattach="${index}" aria-label="${T("Remove")}">✕</button></li>`).join("")}</ul>` : "";

    const attach = async (files) => {
      if (picked.tool === "copilot") return toast("This model has no verified attachment capability", true);
      const list = waiting();
      attached.set(key, list);
      for (const file of [...files]) {
        const chip = { name: file.name || "pasted-file", size: file.size, id: "", error: "" };
        list.push(chip);
        draw();
        try { Object.assign(chip, await ctx.upload(project, file)); }
        catch (err) { chip.error = err.message; }
        draw();
      }
    };

    const send = async (confirmNew = false) => {
      if (saving || sending) return;
      if (picked.tool === "copilot" && waiting().length) return toast("Remove attachments before switching models", true);
      const text = (drafts.get(key) || "").trim();
      const files = waiting();
      if (!text && !files.some((file) => file.id)) return;
      if (files.some((file) => !file.id && !file.error)) { toast("Wait until the files have finished uploading.", true); return; }
      const button = document.getElementById("chat-send");
      if (!button || button.disabled) return;
      const mode = decide(text).route;
      const local_tools = document.getElementById("chat-local-tools").checked;
      const after = events.at(-1)?.seq || 0;
      const choice = document.getElementById("chat-choice");
      choice.replaceChildren();
      sending = button.disabled = true;
      document.getElementById("chat-route").disabled = true;
      button.textContent = UI.translate(mode === "chat" ? "Sending your question…" : mode === "task" ? "Starting your task…" : "Start planning");
      try {
        if (!pendingId) pendingId = (await api(`${base}/chats`, { method: "POST", body: picked })).id;
        const url = `${base}/chats/${encodeURIComponent(pendingId)}`;
        if (mode === "chat") {
          await api(`${url}/messages`, { method: "POST", body: { text, attachments: files.filter((file) => file.id).map((file) => file.id) } });
        } else {
          const result = await api(`${url}/work`, {method:"POST", timeout:60000, body:{text, mode, after, local_tools, confirm_new:confirmNew}});
          if (result.status === "needs_choice") {
            duplicate = text;
            choice.innerHTML = `<p>${T("This looks like work you already have. Continue one of these?")}</p>` +
              result.choices.filter(c => c.goal_id).map(c => `<a class="btn small" href="#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(c.goal_id)}">${esc(c.title || c.goal_id)}</a>`).join("") +
              `<button class="btn small" type="button">${T("No, this is separate work")}</button>`;
            choice.querySelector("button").onclick = () => { if (duplicate === drafts.get(key)?.trim()) send(true); };
            return;
          }
        }
        const more = drafts.get(key);
        if ((more || "").trim() === text) drafts.delete(key);
        else if (!chatId) { drafts.set(pendingId, more); drafts.delete(key); }
        attached.delete(key);
        modes.delete(key);
        if (stale(gen)) return;
        const box = document.getElementById("chat-text");
        if (box && !drafts.has(key)) box.value = "";
        if (!chatId) navTo(`/p/${encodeURIComponent(project)}/chat/${encodeURIComponent(pendingId)}`);
        else await refresh();
      } catch (err) { toast(err.message, true); }
      finally {
        sending = false;
        if (!stale(gen)) {
          const current = document.getElementById("chat-send");
          if (current) current.disabled = !!options.busy || !options.writable;
          advise();
        }
      }
    };

    function bind() {
      const el = (id) => document.getElementById(id);
      log().onclick = async (event) => {
        const button = event.target.closest("[data-chat-copy]");
        if (!button || !copyValues.has(button.dataset.chatCopy)) return;
        try {
          await navigator.clipboard.writeText(copyValues.get(button.dataset.chatCopy));
          toast("Copied.");
        } catch {
          toast("Could not copy. Select the text and copy it manually.", true);
        }
      };
      if (el("chat-test")) el("chat-test").onclick = async () => {
        const id = picked.model;
        checks.set(id, UI.translate("Working…"));
        draw();
        try {
          await api("/agent-runtime", {method:"POST",body:{action:"test",id}});
          checks.set(id, UI.translate("Connected"));
        } catch(err) { checks.set(id, UI.translate(err.message)); }
        if(!stale(gen)) draw();
      };
      el("chat-project").onchange = (event) => navTo(`/p/${encodeURIComponent(event.target.value)}/chat`);
      el("chat-tool").onchange = (event) => { picked.tool = event.target.value; picked.model = picked.tool === "copilot" ? (options.builtin_models.find(m=>m.default) || options.builtin_models[0]).id : ""; picked.effort = ""; saveSettings(); };
      el("chat-model").onchange = (event) => { picked.model = event.target.value; if (picked.tool === "copilot") picked.effort = ""; saveSettings(); };
      el("chat-effort").onchange = (event) => { picked.effort = event.target.value; saveSettings(); };
      el("chat-goal").onchange = (event) => { picked.goal_id = event.target.value; saveSettings(); };
      const box = el("chat-text");
      el("chat-local-tools").onchange = event => { allowTools = event.target.checked; };
      el("chat-route").onchange = () => {
        modes.set(key, el("chat-route").value);
        el("chat-choice").replaceChildren();
        advise();
      };
      const choose = (name, text = "") => {
        drafts.set(key, `/${name} ${text}`);
        box.value = drafts.get(key);
        el("chat-choice").replaceChildren();
        box.focus();
        draw();
      };
      el("chat-browse").onclick = () => {
        window.cccChatSkills.open(el("chat-skill-host"), options.skills, name => {
          const prefix = /^\/(\S+)\s?/.exec(box.value);
          const previous = prefix && options.skills.some(skill => skill.name === prefix[1]);
          const text = previous ? box.value.slice(prefix[0].length) : box.value === "/" ? "" : box.value;
          choose(name, text);
        }, UI, esc);
      };
      document.querySelectorAll(".chat-skills [data-skill]").forEach((item) => {
        item.onmousedown = (event) => { event.preventDefault(); choose(item.dataset.skill); };
      });
      box.oninput = () => {
        const was = matches().length;
        drafts.set(key, box.value);
        el("chat-choice").replaceChildren();
        advise();
        menu.index = 0;
        if (was || matches().length) draw();
      };
      box.onkeydown = (event) => {
        const found = matches();
        if (found.length && !event.isComposing && event.keyCode !== 229) {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            menu.index = (menu.index + (event.key === "ArrowDown" ? 1 : found.length - 1)) % found.length;
            draw();
            return;
          }
          if (event.key === "Tab" || (event.key === "Enter" && !event.shiftKey)) { event.preventDefault(); choose(found[menu.index].name); return; }
          if (event.key === "Escape") { event.preventDefault(); menu.closed = box.value; draw(); return; }
        }
        // Enter sends; Shift+Enter, and Enter while an input method is composing, do not.
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) { event.preventDefault(); send(); }
      };
      el("chat-form").onsubmit = (event) => { event.preventDefault(); send(); };
      const picker = el("chat-files");
      el("chat-attach").onclick = () => picker.click();
      picker.onchange = () => { if (picker.files.length) attach(picker.files); picker.value = ""; };
      // dropping files on the composer, and pasting a picture, attach it
      const form = el("chat-form");
      form.ondragover = (event) => { if ([...(event.dataTransfer?.types || [])].includes("Files")) { event.preventDefault(); form.classList.add("is-drop"); } };
      form.ondragleave = () => form.classList.remove("is-drop");
      form.ondrop = (event) => { form.classList.remove("is-drop"); if (event.dataTransfer?.files?.length) { event.preventDefault(); attach(event.dataTransfer.files); } };
      box.onpaste = (event) => { const pasted = [...(event.clipboardData?.files || [])]; if (pasted.length) { event.preventDefault(); attach(pasted); } };
      document.querySelectorAll("[data-unattach]").forEach((button) => {
        button.onclick = async () => {
          const [chip] = waiting().splice(Number(button.dataset.unattach), 1);
          draw();
          if (chip?.id) { try { await api(`${base}/chat-attachments/${encodeURIComponent(chip.id)}/drop`, { method: "POST", body: {} }); } catch (_) { /* it is cleaned up later */ } }
        };
      });
      document.querySelectorAll("[data-chat-delete]").forEach((button) => {
        button.onclick = () => {
          const id = button.dataset.chatDelete;
          const item = chats.find((one) => one.id === id);
          showModal({
            title: "Delete this chat?",
            body: `${item?.title || id}\n${UI.translate("What was said here is removed and cannot be brought back. Files it already changed stay, and so does the record of those changes that other work reads. Codex and Claude Code keep their own session history on this computer.")}`,
            confirmLabel: "Delete chat", danger: true, pendingLabel: "Deleting…",
            onSubmit: async () => {
              await api(`${base}/chats/${encodeURIComponent(id)}/delete`, { method: "POST", body: {} });
              drafts.delete(id);
              toast("Chat deleted.");
              if (id === chatId) { navTo(`/p/${encodeURIComponent(project)}/chat`); return; }
              chats = await api(`${base}/chats`);
              if (!stale(gen)) draw();
            },
          });
        };
      });
      const stop = el("chat-stop");
      if (stop) stop.onclick = async () => {
        stop.disabled = true;
        try { await api(`${base}/chats/${encodeURIComponent(chatId)}/stop`, { method: "POST", body: {} }); await refresh(); }
        catch (err) { toast(err.message, true); stop.disabled = false; }
      };
      const authorize = el("chat-authorize");
      if (authorize) authorize.onclick = () => promptAuthorize(project, refresh);
    }

    draw();
    // Asking the CLIs can take a while the first time: wait longer than a usual read, and try once more.
    const ask = () => api("/provider-models", { timeout: 60000 });
    ask().catch(ask)
      .then((answer) => { models = answer.providers; })
      .catch((err) => { modelsError = err.message || String(err); })
      .finally(() => { if (!stale(gen)) draw(); });
    let nextCheck = 0;
    livePoll(gen, async () => {
      if (sending) return;
      if (chat?.running || (!chatId && options.busy)) await refresh();
      else if (Date.now() >= nextCheck && (options.busy || Object.values(chat?.work || {}).some(w => w?.active))) {
        nextCheck = Date.now() + 3500;
        await refresh();
      }
    }, 1200);
  }

  return { render, renderHome };
};
