// "Chat": talk to Codex, Claude Code or Gemini CLI, which works in the project right away. Not a workflow: one
// message is one turn of the CLI, what it says and does appears as it happens, and what it changed is
// written back to ccc-mcp's records.
// Leave fenced code alone. Only web links may navigate. Local references go
// through the authenticated console so no model text becomes a file:// URL.
function chatWebLink(url, label, esc) {
  if (!/^https?:\/\//i.test(url) || /[\s<>"`\x00-\x1f]/.test(url)) return "";
  try {
    const parsed = new URL(url);
    if (parsed.username || parsed.password) return "";
  } catch (_) { return ""; }
  return `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${label}</a>`;
}

function chatPlainLinks(raw, esc, file, protect = value => value) {
  const tokens = /https?:\/\/[^\s<>"`，。！？；、（）【】「」]+|(?:^|(?<=[\s(（：:]))(?:\.\/|\/(?!\/)|[a-z]:[\\/]|[\w.-]+\/)[^\s<>"`，。！？；、（）【】「」]+/gi;
  let from = 0, html = "";
  for (const match of raw.matchAll(tokens)) {
    const value = match[0].replace(/[.,;:!?\]'”’]+$/, "").replace(/\)+$/, (tail, i, source) =>
      tail.slice(0, Math.max(0, source.split("(").length - source.slice(0, i).split(")").length)));
    const link = chatWebLink(value, esc(value), esc) || (file && chatFilePath(value) && file(value));
    if (!link) continue;
    html += esc(raw.slice(from, match.index)) + protect(link);
    from = match.index + value.length;
  }
  return html + esc(raw.slice(from));
}

function chatFilePath(value) {
  return !/^(?:[a-z][a-z0-9+.-]*:(?![\\/])|[a-z]+:\/\/|[\\/]{2})/i.test(value)
    && !/(?:^|[\\/])\.\.(?:[\\/]|$)|[\n\r<>"`|*?]/.test(value)
    && !/^[^\\/]*\s.*[\\/]/.test(value)
    && /(?:^|[\\/])[^\\/]+\.[a-z0-9][a-z0-9_-]{0,15}$/i.test(value);
}

window.cccMarkdown = function (text, esc, codeButton, file) {
  "use strict";
  const inline = (raw) => {
    const codes = [];
    const keep = (html) => `\u0000${codes.push(html) - 1}\u0000`;
    const labelHtml = label => esc(label).replace(/`([^`\n]+)`/g, "<code>$1</code>");
    const parts = /`([^`\n]+)`|\[([^\]\n]+)\]\((<[^>\n]+>|(?:[^()\n]|\([^()\n]*\))+)\)/g;
    let from = 0, out = "";
    const plain = part => chatPlainLinks(part, esc, file, keep);
    for (const m of raw.matchAll(parts)) {
      out += plain(raw.slice(from, m.index));
      const [, code, label, target] = m;
      const value = code ?? target.replace(/^<(.+)>$/, "$1");
      const name = code ? esc(code) : labelHtml(label);
      const link = chatWebLink(value, name, esc);
      if (link) out += keep(link);
      else if (file && chatFilePath(value)) out += keep(file(value, code ? "" : name));
      else out += keep((code ? "" : name + " ") + `<code>${esc(value)}</code>`);
      from = m.index + m[0].length;
    }
    out += plain(raw.slice(from));
    // "**" next to a slash is a file pattern such as src/**/*.go, not bold.
    out = out.replace(/(^|[^\w/\\*])\*\*(?=[^\s/*])(.+?)(?<=[^\s/])\*\*(?![\w/*])/g, "$1<strong>$2</strong>");
    return out.replace(/\u0000(\d+)\u0000/g, (_, index) => codes[index]);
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
const chatPreferenceKey = project => "ccc_chat_model_v1:" + project;
function rememberChatModel(project, {tool, model, effort}) {
  try {
    localStorage.setItem(chatPreferenceKey(project), JSON.stringify({tool, model:model || "", effort:effort || ""}));
    return true;
  } catch { return false; }
}

window.cccChatDefaults = function (options, project) {
  const enabled = options.tools;
  try {
    const saved = JSON.parse(localStorage.getItem(chatPreferenceKey(project)));
    if (saved && enabled[saved.tool] === true && typeof saved.model === "string" && typeof saved.effort === "string") {
      const {tool, model, effort} = saved;
      const builtin = tool === "copilot" && options.builtin_models.find(m => m.id === model);
      if (tool !== "copilot" || builtin) {
        const supported = tool !== "gemini" && (!builtin || builtin.efforts?.includes(effort));
        return {tool, model, effort:supported ? effort : "", goal_id:""};
      }
    }
  } catch { /* Storage can be unavailable in a private window. */ }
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
    const picked = window.cccChatDefaults(options, project);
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
    let sending = false, pendingId = chatId, duplicate = null, allowTools = true, useRoles = false;
    let focused = window.matchMedia("(max-width: 900px)").matches && Boolean(chatId);
    let settingsNotice = "";
    function workCard(id) {
      const item = chat?.work?.[id];
      if (!item) return `<span class="muted">${T("Work no longer available")}</span>`;
      const href = `#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(id)}`;
      const action = item.state === "AWAITING_APPROVAL" ? "Review plan" : item.issues.length ? "View issues" : "View progress";
      return `<article class="chat-work">
        <div><strong>${esc(id)} · ${T(item.closed ? "CLOSED_BY_USER" : item.paused ? "PAUSED" : item.waiting ? "CHATGPT_HANDOFF_PENDING" : item.state)}</strong> <a href="${href}">${T(action)} →</a></div>
        ${item.title ? `<div data-no-i18n>${esc(item.title)}</div>` : ""}
        ${item.total ? `<div>${T("Stages passed")} ${item.done} / ${item.total}</div><progress max="${item.total}" value="${item.done}"></progress>` : ""}
        ${item.review && !item.paused ? `<div>${T("Analysis saved. Type Continue to start the next step here.")}</div>` : item.waiting ? `<div>${T("Type Continue here to use the selected tool for pending ChatGPT steps.")}</div>` : item.worker ? `<div>${esc(workerText(item.worker))}</div>` : ""}
        ${item.current ? `<div data-no-i18n>${esc(item.current)}</div>` : ""}
        ${item.issues.map(issue => `<div class="chat-todo"><strong>${T("To do")}</strong> · ${T(issue)}</div>`).join("")}
        ${item.resolved ? `<small>${T("Resolved")} · ${item.resolved}</small>` : ""}
      </article>`;
    }

    function decide(text) {
      const manual = modes.get(key) || "auto";
      const direct = waiting().length || text.startsWith("/");
      if (direct) return {route:"chat", why:T("Attachments and slash commands run in project chat."), direct:true};
      const last = events.at(-1);
      if (manual === "auto" && last?.kind === "work" && /^(?:(?:好[，, ]*)?(?:請|幫我)?(?:繼續|接續)(?:執行|處理|做下去|完成)?|continue|resume|go ahead|proceed)[。.!！]*$/i.test(text)) {
        const work = chat?.work?.[last.text];
        const take = work?.waiting || (work?.review && !work.paused);
        return {route:"chat", existing:last.text, take,
          why:take && work.review ? T("Continue from the saved analysis with this chat’s settings.") : take ? T("Use the selected tool for pending ChatGPT steps. Keep completed steps.") :
            T("Open the existing work without starting another run.")};
      }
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
      document.getElementById("chat-role-option").hidden = decision.route === "chat";
      document.getElementById("chat-role-summary").textContent = useRoles
        ? UI.translate("ChatGPT roles use this chat’s AI tool instead.")
        : [UI.translate("Currently using this chat’s settings"), NAMES[picked.tool], picked.model, picked.effort].filter(Boolean).join(" · ");
      if (decision.existing) {
        document.getElementById("chat-permission").hidden = true;
        const action = T(decision.take ? "Continue task" : "View progress");
        document.getElementById("chat-advice").innerHTML =
          `<strong>${esc(decision.existing)} · ${decision.take ? esc(NAMES[picked.tool]) : action}</strong> ${decision.why}`;
        const send = document.getElementById("chat-send");
        if (send) send.textContent = UI.translate(decision.take ? "Continue task" : "View progress");
        return;
      }
      const label = routes[decision.route][0];
      const handoff = (events.length || picked.goal_id) && !/^(?:另開|新話題|換個話題|忽略前文|new topic|ignore (?:the )?previous)/i.test(text);
      document.getElementById("chat-permission").hidden = decision.route !== "task";
      const part = document.getElementById("chat-advice");
      part.innerHTML = !text && !decision.direct ? T("Choosing a mode happens on this device and uses no AI quota.") :
        `<strong>${T(manual === "auto" || decision.direct ? "Recommended" : "Your choice")} · ${T(label)}</strong> ${decision.why}` +
        (decision.route === "chat" ? "" : `<div>${handoff ? T("Relevant context will follow.") + " " : ""}${T("Extra checks and fixes may take more time and tokens.")}</div>`);
      const send = document.getElementById("chat-send");
      if (send) {
        send.textContent = UI.translate(decision.route === "chat" ? "Send" : routes[decision.route][2]);
        if (sending) send.disabled = true;
      }
    }
    // Keep raw Markdown and command text out of attributes and copy only the selected item.
    const copyValues = new Map();
    const fileValues = new Map();
    function fileLink(path, label, turn) {
      const id = String(fileValues.size);
      fileValues.set(id, {path, turn});
      const download = T("Download a copy");
      const reveal = T("Show in folder");
      const name = esc(path);
      return `<span class="chat-output-file">
        <button type="button" class="chat-download" data-chat-file="${id}" title="${download} · ${name}" aria-label="${download} · ${name}">
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/></svg><span>${label || name}</span></button><button
          type="button" class="chat-reveal" data-chat-file="${id}" title="${reveal} · ${name}" aria-label="${reveal} · ${name}">
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 19V5h7l2 3h9v11z"/></svg></button></span>`;
    }
    async function openFile(event) {
      const button = event.target.closest("[data-chat-file]");
      if (!button || button.disabled) return;
      const ref = fileValues.get(button.dataset.chatFile);
      if (!ref) return;
      const action = button.classList.contains("chat-reveal") ? "reveal" : "download";
      button.disabled = true;
      try {
        const response = await api(`${base}/chats/${encodeURIComponent(chatId)}/file`, {
          method:"POST", body:{...ref, action},
        });
        if (action !== "download" || stale(gen)) return;
        // Let the browser stream to disk. Never build a multi-GB Blob in the chat tab.
        const form = document.createElement("form");
        form.method = "post";
        form.action = "/chat-download";
        const field = document.createElement("input");
        field.type = "hidden";
        field.name = "ticket";
        field.value = response.ticket;
        form.append(field);
        document.body.append(form);
        try { form.submit(); } finally { form.remove(); }
      } catch (err) { toast(err.message, true); }
      finally { button.disabled = false; }
    }
    function copyButton(id, label, text) {
      copyValues.set(id, text);
      return `<button type="button" class="chat-copy" data-chat-copy="${id}" title="${T(label)}" aria-label="${T(label)}"><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="8" width="13" height="13" rx="3"/><path d="M8 5a3 3 0 0 1 3-2h7a3 3 0 0 1 3 3v7a3 3 0 0 1-2 3"/></svg></button>`;
    }
    const pencil = `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20l1-5L17 3a2 2 0 0 1 3 3L8 19zM14 6l4 4"/></svg>`;
    const workTurns = new Set();
    function editMessage(item) {
      if (sending || saving || chat.running || workTurns.has(item.turn_id)) return;
      const index = chat.turns.findIndex(turn => turn.id === item.turn_id);
      if (index === -1) return;
      const edit = {turn:item.turn_id, after:events.at(-1).seq};
      const count = chat.turns.length - index;
      const attached = events.some(e => e.turn_id === item.turn_id && e.kind === "attachment");
      const fields = [{type:"textarea", label:UI.translate("Message"), value:item.text,
        hint:attached ? UI.translate("This message will use its original attachments.") : ""}];
      showModal({
        title:"Edit message",
        body:(count === 1 ? UI.translate("Sending again replaces this message and its reply.")
          : UI.translate("Sending again removes this exchange and everything after it ({count} in total). This cannot be undone.").replace("{count}", count))
          + " " + UI.translate("Changed files and existing tasks stay. A new reply uses AI quota."),
        fields, confirmLabel:"Replace and send", pendingLabel:"Sending your question…",
        onSubmit: async ([text]) => {
          if (stale(gen) || saving || sending) throw new Error("This conversation changed. Refresh it before sending again.");
          sending = true;
          try {
            const next = await api(`${base}/chats/${encodeURIComponent(chatId)}/messages`, {method:"POST",
              body:{text, edit}});
            if (stale(gen)) return;
            const links = new Set(next.events.filter(e => e.kind === "work").map(e => e.text));
            if (next.goal_id) links.add(next.goal_id);
            next.work = Object.fromEntries(Object.entries(chat.work || {}).filter(([id]) => links.has(id)));
            chat = next;
            events = next.events;
            chats = chats.map(c => c.id === chatId ? {...c, title:chat.title, running:chat.running} : c);
            draw();
            toEnd();
          } finally { sending = false; }
        },
      });
    }
    const eventHtml = (item) => {
      const wrap = (cls, body) => `<div class="chat-item ${cls}" data-key="ev-${item.seq}">${body}</div>`;
      const copy = (label, text = item.text) => copyButton(String(item.seq), label, text);
      const first = item.text.split("\n")[0];
      if (item.kind === "work") return wrap("is-work", workCard(item.text));
      if (item.kind === "user") {
        const edit = !chat.running && !workTurns.has(item.turn_id) && options.writable && !options.busy
          ? `<button type="button" class="chat-edit" data-chat-edit="${item.seq}" aria-label="${T("Edit message")}" title="${T("Edit message")}">
              ${pencil}</button>` : "";
        return wrap("is-user", `<div class="chat-actions">${copy("Copy message")}${edit}</div><div class="chat-bubble" data-no-i18n>${chatPlainLinks(item.text, esc)}</div>`);
      }
      if (item.kind === "attachment") {
        let file = {};
        try { file = JSON.parse(item.text); } catch (_) { /* shown as nothing */ }
        return wrap("is-attachment", `<span class="chat-file">📎 <span data-no-i18n>${esc(file.name || "")}</span> <small class="muted">${esc(sizeText(file.size || 0))}</small></span>`);
      }
      if (item.kind === "text") {
        let index = 0;
        const markdown = window.cccMarkdown(item.text, esc, code => copyButton(`${item.seq}-${index++}`, "Copy code", code),
          (path, label) => fileLink(path, label, item.turn_id));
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
      const summary = [NAMES[picked.tool], picked.model || standard.model || UI.translate("Default"),
        picked.effort || standard.effort, picked.goal_id].filter(Boolean).join(" · ");
      const goals = options.goals;
      return `<div class="chat-settings">
        <strong data-no-i18n title="${esc(summary)}">${esc(summary)}</strong>
        <button type="button" id="chat-settings-toggle" aria-haspopup="dialog" aria-controls="chat-options">
          <svg class="icon" viewBox="0 0 20 20" aria-hidden="true"><path d="M2 6h4m4 0h8M2 14h8m4 0h4"/><circle cx="8" cy="6" r="2"/><circle cx="12" cy="14" r="2"/></svg>
          ${T("Model settings")}
        </button>
        <dialog id="chat-options" aria-labelledby="chat-options-title"${painted && document.getElementById("chat-options")?.open ? " open" : ""}>
        <div class="chat-options-head">
          <h2 id="chat-options-title">${T("Model settings")}</h2>
          <div class="chat-settings-notice" role="status">${saving ? T("Saving…") : esc(settingsNotice)}</div>
          <button id="chat-options-close" type="button" aria-label="${T("Close")}">
            <svg class="icon" viewBox="0 0 20 20" aria-hidden="true"><path d="m5 5 10 10M5 15 15 5"/></svg>
          </button>
        </div>
        <div class="chat-options-body">
        <div class="chat-controls">
        <label>${T("AI tool")}<select id="chat-tool"${locked}>${["codex", "claude", "gemini", "copilot"].filter((name) => options.tools[name]).map((name) => option(name, NAMES[name], picked.tool)).join("")}</select></label>
        <label>${T("Model")}<select id="chat-model"${locked}>${option("", fallback(standard.model), picked.model)}${list.map((m) => option(m.id, m.label || m.id, picked.model)).join("")}${picked.model && !known ? option(picked.model, picked.model, picked.model) : ""}</select></label>
        <label${picked.tool === "gemini" ? " hidden" : ""}>${T("Thinking level")}<select id="chat-effort"${!efforts.length || list.find((m) => m.id === picked.model)?.local ? " disabled" : locked}>${option("", fallback(standard.effort), picked.effort)}${efforts.map((level) => option(level, level, picked.effort)).join("")}</select></label>
      </div>
      ${goals.length ? `<div class="chat-association">
        <label for="chat-goal">${T("Link to a GOAL")}</label>
        <select id="chat-goal" aria-describedby="chat-goal-note"${locked}><option value="">${T("Project only")}</option>${goals.map(g => option(g.id, `${g.id} ${g.title}`.trim().slice(0, 80), picked.goal_id)).join("")}</select>
        <p class="hint" id="chat-goal-note">${T("If you link a GOAL, future file changes also appear in its history and its active stage gets notified.")}</p>
      </div>` : ""}
      ${picked.tool === "copilot" ? `<button class="btn small" type="button" id="chat-test"${locked}>${T("Test chat")}</button>
        <span role="status">${esc(checks.get(picked.model) || UI.translate("Connection not tested"))}</span>` : ""}
      ${modelsError ? `<p class="hint" role="alert">${esc(UI.translate("The model list could not be read ({reason}).").replace("{reason}", modelsError))}</p>`
        : models ? "" : `<p class="hint">${T("Reading the model list…")}</p>`}
      ${picked.tool === "copilot" ? "" : limitsHtml(options.usage?.[picked.tool], picked.tool, "No limit figures yet: they appear after a message is answered.")}
      <p class="hint chat-access">${T(picked.tool === "copilot" ? "Built-in agent · settings and permissions apply to the next message." : picked.tool === "gemini" ? "Gemini CLI chooses its thinking level. It can edit files and run commands with your account permissions." : picked.tool === "claude"
        ? "Claude Code can change files and run commands directly on this computer: there is no sandbox."
        : chat?.running && !chat.turns.at(-1)?.network_access
          ? "Codex can change files and run commands inside the project folder (sandbox, no network)."
          : "Codex can edit project files, run commands and use the network. Docker can affect the host.")}</p>
      </div>
      </dialog></div>`;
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
      fileValues.clear();
      workTurns.clear();
      const rows = [];
      for (const event of events) {
        if (event.kind === "work") workTurns.add(event.turn_id);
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
      return `<header class="chat-top">
          <button type="button" id="chat-focus" class="btn small" aria-expanded="${!focused}" aria-controls="chat-history"
            aria-label="${T(focused ? "Show chat list" : "Focus on chat")}" title="${T(focused ? "Show chat list" : "Focus on chat")}">
            <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="2" y="3" width="16" height="14" rx="3"/><path d="M7 3v14"/></svg>
          </button>
          <h1>${T("Chat")}</h1>
          <select id="chat-project" aria-label="${T("Project")}">${projects.map((p) => option(p.id, p.id, project)).join("")}</select>
          ${chat ? `<button type="button" id="chat-title" data-chat-rename="${esc(chat.id)}" title="${T("Rename chat")}">
            <span data-no-i18n>${esc(chat.title || UI.translate("New chat"))}</span>${pencil}</button>` : ""}
          <a class="btn small" href="#/p/${encodeURIComponent(project)}/chat">＋ ${T("New chat")}</a>
        </header>
        <div class="chat-page${focused ? " is-focused" : ""}">
          <nav id="chat-history" class="chat-list" aria-label="${T("Chats")}"${focused ? " hidden" : ""}>
            <ul>${chats.map((item) => `<li class="chat-row" data-key="c-${esc(item.id)}"><a class="${item.id === chatId ? "is-current" : ""}" href="#/p/${encodeURIComponent(project)}/chat/${encodeURIComponent(item.id)}">
              <span data-no-i18n>${esc(item.title || item.id)}</span><small class="muted chat-row-meta"><span data-no-i18n>${esc(NAMES[item.tool])}</span>
                ${(item.id === chatId ? running : item.running) ? `<span class="chat-running" role="status">${T("Running")}</span>` : ""}
              </small></a>
              <div class="chat-row-actions">
              <button type="button" class="chat-edit" data-chat-rename="${esc(item.id)}" title="${T("Rename chat")}" aria-label="${T("Rename chat")}">${pencil}</button>
              <button type="button" class="chat-delete" data-chat-delete="${esc(item.id)}" aria-label="${T("Delete chat")}" title="${T("Delete chat")}"><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M6 6l1 14h10l1-14M10 10v6m4-6v6"/></svg></button>
              </div></li>`).join("")}</ul>
          </nav>
          <section class="chat-main">
            ${controls()}
            <div class="chat-log" id="chat-log" aria-live="polite">
              ${events.length ? transcript() : `<p class="muted">${T("Describe what you need. Check the suggested mode below before sending.")}</p>`}
              ${picked.goal_id && chat?.work?.[picked.goal_id] && !events.some(e => e.kind === "work" && e.text === picked.goal_id) ? workCard(picked.goal_id) : ""}
              ${chat?.network_block && !running && !why && picked.tool === "codex" ? `<div class="chat-work" data-key="network-recovery">
                <div>${T(chat.network_block === "docker" ? "Check that Docker is running and accessible, then continue." : "Check the network or server address, then continue.")}</div>
                <button class="btn small" type="button" id="chat-recover">${T("Continue from blocked step")}</button>
              </div>` : ""}
              ${running ? `<div class="chat-item is-working" data-key="working">${T("Working…")}</div>` : ""}
              ${turn?.status === "STOPPED" ? `<p class="muted" data-key="stopped">${T("Stopped. What was already changed stays.")}</p>` : ""}
            </div>
            ${changed.length ? `<details class="chat-changed"><summary>${esc(UI.translate("Files changed in this chat ({n}), recorded for other work").replace("{n}", new Set(changed).size))}</summary>
              <ul class="mono" data-no-i18n>${[...new Set(changed)].slice(0, 50).map((name) => `<li>${fileLink(name, "", null)}</li>`).join("")}</ul></details>` : ""}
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
            <div id="chat-role-option" class="hint" hidden>
              <label><input type="checkbox" id="chat-use-roles"${useRoles ? " checked" : ""}> ${T("Use role settings")}</label>
              · <span id="chat-role-summary" data-no-i18n></span>
            </div>
            <label id="chat-permission" class="hint" hidden><input type="checkbox" id="chat-local-tools"${allowTools ? " checked" : ""}>
              ${T("Allow the developer to run commands, install dependencies, build and test on this computer")}</label>
            <div id="chat-choice" data-morph-skip></div>
            <form class="chat-composer" id="chat-form">
              <button type="button" class="btn chat-clip" id="chat-attach" title="${T("Attach files (you can also drop or paste them)")}" aria-label="${T("Attach files")}"${why ? " disabled" : ""}><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m21 11-9 9A6 6 0 0 1 3.5 11.5l9-9a4 4 0 0 1 5.7 5.7l-9 9a2 2 0 0 1-2.8-2.8L15 6"/></svg></button>
              <input type="file" id="chat-files" multiple hidden />
              <textarea id="chat-text" rows="2" maxlength="100000" aria-label="${T("Message")}" placeholder="${T("Message or / for skills")}" title="${T("Message (Enter sends, Shift+Enter adds a line, / calls a skill)")}">${esc(drafts.get(key) || "")}</textarea>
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
        const live = new Set(next.turns.map(t => t.id));
        events = events.filter(e => live.has(e.turn_id)).concat(next.events.filter(item => item.seq > after));
        if ((wasRunning && !next.running) || ((options.busy || chats.some(item => item.running)) && !next.running) || (next.events.some(e => e.kind === "work"))) { options = await api(`${base}/chat-options`); chats = await api(`${base}/chats`); }
      } else {
        options = await api(`${base}/chat-options`);
        if (chats.some(item => item.running)) chats = await api(`${base}/chats`);
      }
      if (!stale(gen)) draw();
    };

    const saveSettings = async (remember = true) => {
      const notice = settings => rememberChatModel(project, settings)
        ? UI.translate("Remembered for new chats")
        : UI.translate("Only this chat");
      if (!chatId) {
        if (remember) settingsNotice = notice(picked);
        draw();
        return;
      }
      if (saving) return;
      saving = true;
      draw();
      try {
        const next = await api(`${base}/chats/${encodeURIComponent(chatId)}`, { method: "POST", body: picked });
        settingsNotice = remember ? notice(next) : UI.translate("Saved.");
        if (stale(gen)) return;
        chat = next;
        await refresh();
      } catch (err) {
        if (stale(gen)) return;
        settingsNotice = UI.translate(err.message);
        if (!document.getElementById("chat-options")?.open) toast(err.message, true);
      }
      if (stale(gen)) return;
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
      const decision = decide(text);
      const openWork = () => navTo(`/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(decision.existing)}`);
      if (decision.existing && !decision.take) return openWork();
      const mode = decision.take ? "continue" : decision.route;
      const local_tools = document.getElementById("chat-local-tools").checked;
      const after = events.at(-1)?.seq || 0;
      const choice = document.getElementById("chat-choice");
      choice.replaceChildren();
      sending = button.disabled = true;
      document.getElementById("chat-route").disabled = true;
      button.textContent = UI.translate(mode === "continue" ? "Continue task" : mode === "chat" ? "Sending your question…" : mode === "task" ? "Starting your task…" : "Start planning");
      try {
        if (!pendingId) pendingId = (await api(`${base}/chats`, { method: "POST", body: picked })).id;
        const url = `${base}/chats/${encodeURIComponent(pendingId)}`;
        if (mode === "chat") {
          await api(`${url}/messages`, { method: "POST", body: { text, attachments: files.filter((file) => file.id).map((file) => file.id) } });
        } else {
          const result = await api(`${url}/work`, {method:"POST", timeout:60000, body:{text, mode, after, local_tools, use_roles:useRoles, confirm_new:confirmNew, work_id:decision.existing}});
          if (result.view_only) return openWork();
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
      if (el("chat-recover")) el("chat-recover").onclick = async event => {
        if (stale(gen) || saving || sending) return;
        const source = chat.turns.at(-1).id;
        const button = event.currentTarget;
        sending = button.disabled = true;
        try {
          await api(`${base}/chats/${encodeURIComponent(chatId)}/messages`, {method:"POST",
            body:{continue_turn:source, text:UI.translate("Continue from the blocked step and verify the result. Keep completed work.")}});
          if (!stale(gen)) await refresh();
        } catch (err) {
          toast(err.message, true);
        } finally {
          sending = button.disabled = false;
          if (!stale(gen) && !chat.running) {
            const send = el("chat-send");
            if (send) send.disabled = !!options.busy || !options.writable;
            advise();
          }
        }
      };
      el("chat-focus").onclick = () => { focused = !focused; draw(); };
      const panel = el("chat-options");
      el("chat-settings-toggle").onclick = () => {
        settingsNotice = "";
        panel.querySelector(".chat-settings-notice").textContent = "";
        panel.showModal();
      };
      el("chat-options-close").onclick = () => panel.close();
      panel.onclick = event => {
        if (event.target === panel) panel.close();
      };
      const changes = document.querySelector(".chat-changed");
      if (changes) changes.onclick = openFile;
      log().onclick = async (event) => {
        if (event.target.closest("[data-chat-file]")) return openFile(event);
        const edit = event.target.closest("[data-chat-edit]");
        if (edit) {
          const item = events.find(e => e.seq === Number(edit.dataset.chatEdit) && e.kind === "user");
          if (item) editMessage(item);
          return;
        }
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
      if (el("chat-goal")) el("chat-goal").onchange = (event) => { picked.goal_id = event.target.value; saveSettings(false); };
      const box = el("chat-text");
      el("chat-use-roles").onchange = event => { useRoles = event.target.checked; advise(); };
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
      document.querySelectorAll("[data-chat-rename]").forEach(button => {
        button.onclick = () => {
          const id = button.dataset.chatRename;
          const item = id === chatId ? chat : chats.find(c => c.id === id);
          const dialog = showModal({
            title:"Rename chat", body:"",
            fields:[{label:UI.translate("Chat name"), value:item?.title || ""}],
            confirmLabel:"Save",
            onSubmit:async ([title]) => {
              const saved = await api(`${base}/chats/${encodeURIComponent(id)}/rename`, {method:"POST", body:{title}});
              if (stale(gen)) return;
              chats = chats.map(c => c.id === id ? {...c, title:saved.title} : c);
              if (id === chatId) chat.title = saved.title;
              draw();
            },
          });
          const input = dialog.querySelector("input");
          input.maxLength = 80;
          input.select();
          input.onkeydown = event => {
            if (event.key === "Enter" && !event.isComposing && event.keyCode !== 229) {
              event.preventDefault();
              dialog.querySelector("#modal-confirm").click();
            }
          };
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
      else if (Date.now() >= nextCheck && (options.busy || chats.some(item => item.running) || Object.values(chat?.work || {}).some(w => w?.active))) {
        nextCheck = Date.now() + 3500;
        await refresh();
      }
    }, 1200);
  }

  return { render, renderHome };
};
