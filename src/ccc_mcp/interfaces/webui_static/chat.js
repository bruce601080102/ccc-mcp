// "Chat": talk to Codex, Claude Code or Gemini CLI, which works in the project right away. Not a workflow: one
// message is one turn of the CLI, what it says and does appears as it happens, and what it changed is
// written back to MemoWagon's records.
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
  // Host names in configuration examples are neither project files nor permission to navigate.
  // Keep explicit relative paths available for files with an ambiguous extension.
  if (/^(?:[a-z0-9-]+\.)+(?:io|com|net|org|gov|edu|dev|cloud|local|internal|tw|cn|jp|uk|ai|app|co|tech|xyz)(?:[:/]|$)/i.test(value)) return false;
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
  const readOnlyDrafts = new Set();
  const drafts = new Map();              // chat id (or "new:project") -> unsent text; survives repaints
  const lastChat = new Map();            // Return from a work page in this tab only.
  // A text clipping stays in memory until sent. It is part of the message, never a file upload.
  const clippings = new Map();
  const longText = text => text.length >= 1000 || text.split("\n", 16).length === 16;
  const fileName = () => UI.translate("Pasted text.txt");
  function textCard(text, id, index) {
    const name = index ? fileName().replace(/\.txt$/, " " + (index + 1) + ".txt") : fileName();
    const info = UI.translate("{lines} lines · {chars} characters").replace("{lines}", text.split("\n").length)
      .replace("{chars}", [...text].length.toLocaleString());
    return `<div class="chat-clipping">
      <button type="button" data-preview-text="${id}" title="${T("Preview text")}">
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9zM13 2v7h7M8 13h8M8 17h5"/></svg>
        <span><strong>${esc(name)}</strong><small>${esc(info)}</small></span>
      </button>
      ${index != null ? `<button type="button" data-remove-text="${index}" title="${T("Remove")}" aria-label="${T("Remove")} ${esc(name)}"><svg class="icon" viewBox="0 0 20 20" aria-hidden="true"><path d="M5 5l10 10M5 15L15 5"/></svg></button>` : ""}
    </div>`;
  }
  function previewText(text, save) {
    const modal = showModal({
      title:fileName(), body:save ? "This text will be sent with your message." : "",
      fields:[{type:"textarea", label:UI.translate("Text")}],
      confirmLabel:save ? "Save" : "Download a copy", cancelLabel:save ? "Cancel" : "Close",
      onSubmit:([value]) => {
        if (save) return save(value);
        const link = document.createElement("a");
        link.href = URL.createObjectURL(new Blob([text], {type:"text/plain;charset=utf-8"}));
        link.download = fileName();
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      },
    });
    const field = modal.querySelector("textarea");
    field.classList.add("chat-text-preview");
    field.readOnly = !save;
    field.spellcheck = false;
    field.value = text;
    field.setSelectionRange(0, 0);
  }
  // Only explicit choices belong to a saved chat. Suggestions come from the saved conversation.
  const modes = new Map();  // fallback when browser storage is unavailable
  function readMode(key) {
    if (modes.has(key)) return modes.get(key);
    try {
      const mode = localStorage.getItem(key);
      if (mode === "auto" || Object.hasOwn(ctx.intake.routes, mode)) return mode;
    } catch { /* Storage may be disabled. */ }
    return null;
  }
  function saveMode(key, mode) {
    try {
      localStorage.setItem(key, mode);
      modes.delete(key);
    } catch {
      modes.set(key, mode);
    }
  }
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
    const previous = lastChat.get(target);
    if (target) navTo(`/p/${encodeURIComponent(target)}/chat` + (previous ? "/" + encodeURIComponent(previous) : ""));
    else ctx.emptyProjects("Chat");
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
      [projects, options, chats] = await Promise.all([api("/projects"), api(`${base}/chat-options?prepare=1`), api(`${base}/chats`)]);
      if (chatId && !chats.some(c => c.id === chatId) && lastChat.get(project) === chatId) {
        if (!stale(gen)) navTo(`/p/${encodeURIComponent(project)}/chat`);
        return;
      }
      if (chatId) chat = await api(`${base}/chats/${encodeURIComponent(chatId)}`);
    } catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    let signedIn;
    try { signedIn = await ctx.signedInTools(options); }
    catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    const picked = window.cccChatDefaults({...options, tools:signedIn}, project);
    const available = () => options.tools[picked.tool] && signedIn[picked.tool];
    if (chat) {
      events = chat.events;
      Object.assign(picked, { tool: chat.tool, model: chat.model || "", effort: chat.effort || "", goal_id: chat.goal_id || "" });
    }

    lastChat.set(project, chatId);
    const key = chatId || `new:${project}`;
    const clips = () => clippings.get(key) || [];
    const requestText = () => drafts.get(key)?.trim() || "";
    const promptText = () => [requestText(), ...clips()].filter(Boolean).join("\n\n").trim();
    const modeKey = id => `ccc_chat_mode_v1:${project}:${id}`;
    let explicitChat = null;
    let manual = (chatId && readMode(modeKey(chatId))) || "chat";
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
    let sending = false, pendingId = chatId, duplicate = null, allowTools = true, useRoles = false, taskSkill = "";
    let focused = window.matchMedia("(max-width: 900px)").matches;
    let settingsNotice = "";
    function workCard(id) {
      const item = chat?.work?.[id];
      if (!item) return `<span class="muted">${T("Work no longer available")}</span>`;
      const href = `#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(id)}`;
      const action = item.state === "FAILED" ? "Review failed step" : item.state === "DRAFT" && id.startsWith("GOAL-") ? "Go to goal planning" :
        item.state === "AWAITING_APPROVAL" ? "Review plan" : item.issues.length ? "View issues" : "View progress";
      const retry = item.handoff === "DISPATCH_RETRY_NEEDED";
      const status = id.startsWith("GOAL-") ? ctx.intake.goalStateLabel(item.state) :
        retry ? "Next step not started" : item.handoff === "HANDING_OVER" ? "Handing over the saved report" :
        item.closed ? "CLOSED_BY_USER" : item.paused ? "PAUSED" : item.waiting ? "CHATGPT_HANDOFF_PENDING" :
        item.testing ? "The host tests are running" : item.worker ? "RUNNING" : item.state;
      return `<article class="chat-work${item.state === "FAILED" ? " has-error" : ""}">
        <div><strong>${esc(id)} · ${T(status)}</strong> <a href="${href}">${T(action)} →</a></div>
        ${item.title ? `<div data-no-i18n>${esc(item.title)}</div>` : ""}
        ${item.host_passed ? `<div class="chat-host-result">${T("Host tests passed")}</div>` : ""}
        ${item.total ? `<div>${T("Stages passed")} ${item.done} / ${item.total}</div><progress max="${item.total}" value="${item.done}"></progress>` : ""}
        ${item.review && !item.paused ? `<div>${T("Analysis saved. Type Continue to start the next step here.")}</div>` : item.waiting ? `<div>${T("Type Continue here to use the selected tool for pending ChatGPT steps.")}</div>` : item.worker ? `<div>${esc(workerText(item.worker))}</div>` : ""}
        ${item.current ? `<div data-no-i18n>${id.startsWith("GOAL-") ? T(item.current) : esc(item.current)}</div>` : ""}
        ${retry ? `<div class="chat-todo">${T("The last result is saved. Nothing is running. Resume from the next step.")}</div>
          <div><button type="button" class="btn small primary" data-chat-resume="${esc(id)}"${!options.writable || options.busy || chat.running ? " disabled" : ""}>${T("Resume next step")}</button></div>` : ""}
        ${item.issues.map(issue => `<div class="chat-todo"><strong>${T("To do")}</strong> · ${T(issue)}</div>`).join("")}
        ${item.resolved ? `<small>${T("Resolved")} · ${item.resolved}</small>` : ""}
      </article>`;
    }

    // Pin a draft begun in read-only mode even if the writer finishes before Send.
    const parallel = () => !chat?.running && (readOnlyDrafts.has(key) ||
      (!!options.busy && (!chatId || options.activity?.chat_id !== chatId || !!options.activity?.work_id)));
    function decide(text) {
      if (parallel()) return {route:"chat", direct:true, readOnly:true,
        why:T("This message is read-only.")};
      const direct = waiting().length || text.startsWith("/");
      const pending = chat?.suggestion;
      const confirmed = /^(?:好[，,\s]*)?(?:我(?:也|已經|已)?\s*)?(?:同意|確認|確定|沒問題|接受|贊成|批准|可以|好(?:的)?|ok(?:ay)?|yes|i agree|go ahead|proceed)(?:啊|呀|啦|喔|哦|吧)?[。.!！\s]*$/i.test(text) || /^(?:(?:就這樣|照做)[。.!！]*|(?:(?:好(?:的|啊)?|可以|沒問題|確定|確認|同意|ok(?:ay)?|yes)[，,。!！\s]*)?(?:請|那就|就|直接|幫我|麻煩)?(?:開始(?:吧|做|執行|規劃|實作)?|照(?:這樣|你說的|剛才的|上面(?:的)?|計畫|方案)(?:做|執行|改好?|實作)?|動手(?:吧)?|做吧|執行(?:吧)?|繼續|go ahead|proceed|do it|start|continue)[。.!！]*)$/i.test(text);
      if (pending && !direct && manual === "auto") {
        if (pending.ready && !clips().length && (!text || confirmed))
          return {route:pending.route, choose:true};
        return {route:"chat", why:T("Add details here. When everything is ready, a window will ask for your approval. No files will change.")};
      }
      if (direct) return {route:"chat", why:T("Attachments and slash commands run in project chat."), direct:true};
      const last = events.at(-1);
      const matchesWork = (manual === "task" && last?.text.startsWith("TASK-")) ||
        (manual === "goal" && last?.text.startsWith("GOAL-"));
      if (!clippings.has(key) && (manual === "auto" || matchesWork) && last?.kind === "work" && (confirmed || /^(?:(?:好[，, ]*)?(?:請|幫我)?(?:繼續|接續)(?:執行|處理|做下去|完成)?|continue|resume|go ahead|proceed)[。.!！]*$/i.test(text))) {
        const work = chat?.work?.[last.text];
        const take = work?.waiting || (work?.review && !work.paused);
        return {route:"chat", existing:last.text, take,
          why:take && work.review ? T("Continue from the saved analysis with this chat’s settings.") : take ? T("Use the selected tool for pending ChatGPT steps. Keep completed steps.") :
            T("Open the existing work without starting another run.")};
      }
      if (manual !== "auto") return {route:manual, why:T(routes[manual][1])};
      if (!text && clips().length) return {route:"chat", why:T("Add a request to choose a task automatically. Pasted text alone stays in chat.")};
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
      const why = (followsPlan ? T("Based on the preceding discussion.") + " " : "") +
        (suggestion.signal ? esc(UI.translate("Matched “{term}”.").replace("{term}", () => suggestion.signal)) + " " : "") +
        T(suggestion.why);
      return {route:suggestion.route || "chat", why};
    }
    function advise() {
      const text = requestText();
      if (chat?.suggestion && manual === "chat" && explicitChat !== chat.suggestion.turn) manual = "auto";
      const decision = decide(text);
      const picker = document.getElementById("chat-route");
      picker.value = decision.direct ? "chat" : manual;
      picker.disabled = !!decision.direct || sending;
      const guide = document.getElementById("chat-task-skill");
      document.getElementById("chat-task-guide").hidden = decision.route !== "task" || !!decision.existing ||
        guide.options.length < 2;
      guide.nextElementSibling.hidden = !guide.value;
      if (decision.readOnly && text) readOnlyDrafts.add(key);
      if (decision.choose) {
        document.getElementById("chat-role-option").hidden = true;
        document.getElementById("chat-permission").hidden = true;
        document.getElementById("chat-advice").textContent = UI.translate(
          decision.route === "goal" ? "A staged plan is ready to discuss. Nothing has started." : "A single task is proposed. Nothing has started.");
        const send = document.getElementById("chat-send");
        if (send) send.textContent = UI.translate("Review proposal");
        return;
      }
      document.getElementById("chat-role-option").hidden = decision.route === "chat";
      document.getElementById("chat-role-summary").textContent = useRoles
        ? UI.translate("ChatGPT roles use this chat’s AI tool instead.")
        : UI.translate("All roles use the model shown above.");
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
      const automatic = manual === "auto" && !decision.direct;
      const empty = !text && !decision.direct && !clips().length;
      const explainWork = automatic && text && decision.route !== "chat";
      const explanation = explainWork ? T(routes[decision.route][1]) : decision.why;
      const expanded = part.querySelector("details")?.open;
      part.innerHTML = decision.readOnly || (manual === "chat" && !decision.direct) ? decision.why : empty ? (automatic ? T("Choosing a mode happens on this device and uses no AI quota.") : decision.why) :
        `<strong>${T(automatic ? "Recommended" : "Your choice")} · ${T(label)}</strong> ${explanation}` +
        (decision.route === "chat" ? "" : `<div>${handoff ? T("Relevant context will follow.") + " " : ""}${T("Extra checks and fixes may take more time and tokens.")}</div>`) +
        (explainWork ? `<details${expanded ? " open" : ""}><summary>${T("Why this mode?")}</summary>${decision.why}</details>` : "");
      const send = document.getElementById("chat-send");
      if (send) {
        send.textContent = UI.translate(decision.readOnly ? "Ask only" : decision.route === "chat" ? "Send" : routes[decision.route][2]);
        if (sending) send.disabled = true;
      }
    }
    // Keep raw Markdown and command text out of attributes and copy only the selected item.
    const copyValues = new Map();
    const fileValues = new Map();
    const reviews = chatId && window.cccVisualReview?.chat(api, `${base}/chats/${encodeURIComponent(chatId)}/reviews`, esc, () => stale(gen));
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
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 19V5h7l2 3h9v11z"/></svg></button>${reviews && !chat?.running ? reviews.button(path,turn) : ""}</span>`;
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
        let content = item.text;
        let card = "";
        if (longText(content)) {
          // Old messages and edited turns are plain text too. Keep a short lead-in visible.
          const split = content.indexOf("\n\n");
          const lead = split > 0 && split <= 400 && longText(content.slice(split + 2)) ? content.slice(0, split) : "";
          const excerpt = lead ? content.slice(split + 2) : content;
          copyValues.set("clip-" + item.seq, excerpt);
          card = textCard(excerpt, item.seq);
          content = lead;
        }
        const bubble = content ? `<div class="chat-bubble" data-no-i18n>${chatPlainLinks(content, esc)}</div>` : "";
        return wrap("is-user", `<div class="chat-actions">${copy("Copy message")}${edit}</div>${card ? `<div class="chat-clipped">${bubble}${card}</div>` : bubble}`);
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
      if (item.kind === "hook") return wrap("is-step", `<small>${T("Startup hook")} · ${T(item.text)}</small>`);
      if (item.kind === "memory") return wrap("is-step", `${T("Related project records provided")} <code data-no-i18n>${esc(item.text)}</code>`);
      if (item.kind === "usage") return wrap("is-usage", usageHtml(item.text));
      if (item.kind === "output") return wrap("is-step", `<details><summary>${T("Command output")}</summary><div class="chat-code"><pre data-no-i18n>${esc(item.text)}</pre>${copy("Copy output")}</div></details>`);
      if (item.kind === "file") return wrap("is-step is-file", `<span>${T("Edited")}</span> <code data-no-i18n>${esc(item.text)}</code>`);
      if (item.kind === "tool") return wrap("is-step", `<span>${T("Used")}</span> <code data-no-i18n>${esc(first)}</code>`);
      return wrap("is-error", `<p role="alert" data-no-i18n>${esc(UI.error(item.text))}</p>`);
    };

    const { short, fill, quotaHtml: limitsHtml } = window.cccUsage(esc, UI);
    const share = (used, window) => Math.min(100, Math.round((used / window) * 100));

    function cacheHtml(trace) {
      if (!Array.isArray(trace?.calls) || !trace.calls.length) return "";
      const rows = trace.calls;
      const drop = rows.some(r => r?.event === "drop"), recovered = rows.some(r => r?.event === "recovery");
      const summary = [fill("Cache reads by call ({n})", {n: rows.length})];
      if (drop) summary.push(UI.translate("Drop"));
      if (recovered) summary.push(UI.translate("Recovery"));
      const list = rows.map(row => {
        if (!row) return `<li>${T("No cache data")}</li>`;
        const label = row.event === "drop" ? T("Drop") : row.event === "recovery" ? T("Recovery") : "";
        const detail = label ? ` · ${label} (${esc(fill("baseline {n}%", {n:row.baseline}))})` : "";
        return `<li><strong>${esc(row.pct)}%</strong> · ${esc(fill("{read} of {input} input tokens", row))}${detail}</li>`;
      }).join("");
      return `<details class="cache-trace" data-no-i18n><summary>${esc(summary.join(" · "))}</summary>
        <ol start="${(Number(trace.skipped) || 0) + 1}">${list}</ol></details>`;
    }

    // What one reply used, as a quiet line under it.
    function usageHtml(raw) {
      let used;
      try { used = JSON.parse(raw); } catch (_) { return ""; }
      const parts = [];
      if (used?.copilot) {
        const { nano_aiu, partial, provider } = used.copilot;
        if (Number.isFinite(nano_aiu) && nano_aiu >= 0) {
          const n = (nano_aiu / 1e9).toLocaleString("en-US", {maximumFractionDigits: 9});
          parts.push(fill(partial ? "Partial usage: {n} AI credits reported" : "This reply: {n} AI credits", {n}));
        } else {
          parts.push(UI.translate(provider === "vscode" ? "VS Code did not report AI credits for this reply."
            : "GitHub Copilot did not report AI credits for this reply."));
        }
      } else if (used?.turn && !used.tool && !used.turn.input && !used.turn.output && !used.turn.cached) {
        // Older SDK replies stored placeholder zero counts without a provider.
        parts.push(UI.translate("No usage reported for this reply."));
      } else if (used?.turn) parts.push(fill("This reply: {input} read ({cached} from cache), {output} written", {
        input: short(used.turn.input), cached: short(used.turn.cached), output: short(used.turn.output) }));
      if (used?.context?.window) parts.push(fill("Conversation space: {left} left of {window} ({percent}% used)", {
        left: short(Math.max(0, used.context.window - used.context.used)), window: short(used.context.window),
        percent: share(used.context.used, used.context.window) }));
      const line = parts.length ? `<small class="muted" data-no-i18n>${esc(parts.join(" · "))}</small>` : "";
      return line + cacheHtml(used?.cache_trace);
    }

    let saving = false;
    const checks = new Map();
    const controls = () => {
      const info = picked.tool === "copilot" ? {models:options.builtin_models} : models?.[picked.tool] || {};
      const list = info.models || [];
      const standard = picked.tool === "copilot" ? {effort: list.find(m => m.id === picked.model)?.default_effort} : info.defaults || {};
      const fallback = (value) => `${UI.translate("Default")}${value ? ` · ${value}` : ""}`;
      const known = list.some((m) => m.id === picked.model);
      const selected = list.find((m) => m.id === picked.model);
      const own = selected?.efforts;
      const efforts = picked.tool === "gemini" || selected?.supports_effort === false ? [] : picked.tool === "copilot" ? own || [] : own?.length ? own : info.efforts?.length ? info.efforts : ["low", "medium", "high"];
      const locked = chat?.running || saving ? " disabled" : "";
      const summary = !available() ? UI.translate("AI sign-in needed") : [NAMES[picked.tool], (picked.tool === "copilot" && selected?.label) || picked.model || standard.model || UI.translate("Default"),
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
        ${!available() ? ctx.aiHelp(options, signedIn, {route:"chat",current:picked.tool}) : ""}
        <div class="chat-controls"${Object.values(options.tools).some(Boolean) ? "" : " hidden"}>
        <label>${T("AI tool")}<select id="chat-tool"${locked}>${["codex", "claude", "gemini", "copilot"].filter((name) => options.tools[name]).map((name) => option(name, NAMES[name], picked.tool)).join("")}</select></label>
        <label>${T("Model")}<select id="chat-model"${locked}>${picked.tool === "copilot" && !list.some(m => m.default) ? "" : option("", fallback(standard.model), picked.model)}${list.map((m) => option(m.id, m.label || m.id, picked.model)).join("")}${picked.model && !known ? option(picked.model, picked.model, picked.model) : ""}</select></label>
        <label${picked.tool === "gemini" ? " hidden" : ""}>${T("Thinking level")}<select id="chat-effort"${!efforts.length || list.find((m) => m.id === picked.model)?.local ? " disabled" : locked}>${option("", fallback(standard.effort), picked.effort)}${efforts.map((level) => option(level, level, picked.effort)).join("")}</select></label>
      </div>
      ${selected?.editor ? `<p class="hint">${T(efforts.length ? "VS Code receives your preferred effort. Models that do not support it may use their default." : "Update MemoWagon for Copilot in VS Code and reconnect to choose a thinking level.")}</p>` : ""}
      ${picked.tool === "claude" ? `<p class="hint">${T("Claude aliases use the version available to your account.")}</p>` : ""}
      ${goals.length ? `<div class="chat-association">
        <label for="chat-goal">${T("Link to a GOAL")}</label>
        <select id="chat-goal" aria-describedby="chat-goal-note"${locked}><option value="">${T("Project only")}</option>${goals.map(g => option(g.id, `${g.id} ${g.title}`.trim().slice(0, 80), picked.goal_id)).join("")}</select>
        <p class="hint" id="chat-goal-note">${T("If you link a GOAL, future file changes also appear in its history and its active stage gets notified.")}</p>
      </div>` : ""}
      ${picked.tool === "copilot" ? `<button class="btn small" type="button" id="chat-test"${locked}>${T("Test chat")}</button>
        <span role="status">${esc(checks.get(picked.model) || UI.translate("Connection not tested"))}</span>
        <a class="assistant-link" href="#/p/${encodeURIComponent(project)}?hook">${T("Load project knowledge")} →</a>` : ""}
      ${modelsError ? `<p class="hint" role="alert">${esc(UI.translate("The model list could not be read ({reason}).").replace("{reason}", modelsError))}</p>`
        : models ? "" : `<p class="hint">${T("Reading the model list…")}</p>`}
      ${picked.tool === "copilot" ? "" : picked.tool === "claude"
        ? `<div id="chat-claude-quota">${limitsHtml(window.cccMeter?.claudeQuota() || options.usage?.claude, "claude", "No limit figures yet: they appear after a message is answered.")}</div>`
        : limitsHtml(options.usage?.[picked.tool], picked.tool, "No limit figures yet: they appear after a message is answered.")}
      <p class="hint chat-access"${available() ? "" : " hidden"}>${T(picked.tool === "copilot" ? "Built-in agent · settings and permissions apply to the next message." : picked.tool === "gemini" ? "Gemini CLI chooses its thinking level. It can edit files and run commands with your account permissions." : picked.tool === "claude"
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
      if (reviews) reviews.reset();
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
      if (reviews && !chat.running) parts.push(reviews.remaining(fileLink));
      return parts.join("");
    }

    const html = () => {
      const running = Boolean(chat?.running);
      const turn = chat?.turns?.at(-1);
      const stopping = running && turn?.cancel_requested;
      const progress = stopping ? "Stopping…" : turn?.phase === "preparing" ? "Checking project files before starting…" :
        turn?.phase === "finalizing" ? "Reply complete. Checking file changes…" :
        turn?.phase === "checking" ? "Checking file changes…" : "Working…";
      const usage = events.findLast(e => e.kind === "usage" && (!turn || e.turn_id === turn.id));
      window.cccMeter?.context(chat?.tool, usage?.text, options.usage, chat?.model);
      const changed = (chat?.turns || []).flatMap((t) => t.files);
      const why = !options.writable ? "Turn on write access for this project first"
        : !running && options.busy && !parallel() ? options.busy : !running && !available() ? "Sign in or select an available AI to send a message." : "";
      const activity = options.activity;
      const work = activity?.work_id;
      const target = work || activity?.chat_id;
      const busyLink = options.writable && (why || parallel() || activity?.pause_run) && target
        ? `<a href="#/p/${encodeURIComponent(project)}/${work ? "tasks" : "chat"}/${encodeURIComponent(target)}">${work ? esc(work) + " · " + T("View progress") : T("Open running chat")} →</a>` : "";
      const intro = !events.length && !picked.goal_id;
      const pause = options.writable && activity?.pause_run
        ? `<button class="btn small" type="button" id="chat-pause-goal" data-run="${esc(activity.pause_run)}">${T("Pause goal")}</button>` : "";
      const blocker = !why && !(parallel() && options.busy) && !pause ? "" : `<div class="chat-blocker" role="status">${options.writable && !available()
        ? ctx.aiHelp(options, signedIn, {route:"chat",current:picked.tool}) : why ? T(why) : parallel() && options.busy ? T("Another job is running. You can still ask questions here without editing files.") : ""}
        ${busyLink} ${pause}
        ${!options.writable ? `<button type="button" class="btn small" id="chat-authorize">${T("Turn it on")}</button>` : ""}</div>`;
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
                ${(item.id === chatId ? running : item.running) || (work && activity.chat_id === item.id) ? `<span class="chat-running" role="status">${T(item.id === chatId && stopping ? "Stopping…" : "Running")}</span>` : ""}
              </small></a>
              <div class="chat-row-actions">
              <button type="button" class="chat-edit" data-chat-rename="${esc(item.id)}" title="${T("Rename chat")}" aria-label="${T("Rename chat")}">${pencil}</button>
              <button type="button" class="chat-delete" data-chat-delete="${esc(item.id)}" aria-label="${T("Delete chat")}" title="${T("Delete chat")}"><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M6 6l1 14h10l1-14M10 10v6m4-6v6"/></svg></button>
              </div></li>`).join("")}</ul>
          </nav>
          <section class="chat-main">
            ${controls()}
            <div class="chat-log" id="chat-log" aria-live="polite">
              ${events.length ? transcript() : intro ? `${blocker}<div class="chat-intro">
                <h2>${T("What would you like to do in this project?")}</h2>
                <p>${T("Start with a question or describe a change. You can switch modes before sending.")}</p>
                <dl>${Object.values(routes).map(([name, description]) =>
                  `<div><dt>${T(name)}</dt><dd>${T(description)}</dd></div>`).join("")}</dl>
              </div>` : ""}
              ${picked.goal_id && chat?.work?.[picked.goal_id] && !events.some(e => e.kind === "work" && e.text === picked.goal_id) ? workCard(picked.goal_id) : ""}
              ${chat?.network_block && !running && !why && picked.tool === "codex" ? `<div class="chat-work" data-key="network-recovery">
                <div>${T(chat.network_block === "docker" ? "Check that Docker is running and accessible, then continue." : "Check the network or server address, then continue.")}</div>
                <button class="btn small" type="button" id="chat-recover">${T("Continue from blocked step")}</button>
              </div>` : ""}
              ${running ? `<div class="chat-item is-working" data-key="working">${T(progress)}</div>` : ""}
              ${turn?.status === "STOPPED" ? `<p class="muted" data-key="stopped">${T("Stopped. What was already changed stays.")}</p>` : ""}
            </div>
            ${changed.length ? `<details class="chat-changed"><summary>${esc(UI.translate("Files changed in this chat ({n})").replace("{n}", new Set(changed).size))}</summary>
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
            <div id="chat-task-guide" hidden>
              <label for="chat-task-skill">${T("Require a Skill for this task")}</label>
              <select id="chat-task-skill">
                <option value="">${T("Choose automatically")}</option>
                ${options.skills.filter(s => s.source === "ccc-mcp").map(s => `<option value="${esc(s.name)}"${s.name === taskSkill ? " selected" : ""} data-no-i18n>${esc(s.name)}</option>`).join("")}
              </select>
              <div class="hint">${T("Each local developer gets the full instructions. If they are unavailable, work pauses before editing.")}</div>
            </div>
            <div id="chat-choice" data-morph-skip></div>
            ${clips().length ? `<div class="chat-clippings">${clips().map((text, i) => textCard(text, "draft-" + i, i)).join("")}</div>` : ""}
            ${intro ? "" : blocker}
            <form class="chat-composer" id="chat-form">
              <button type="button" class="btn chat-clip" id="chat-attach" title="${T("Attach files (you can also drop or paste them)")}" aria-label="${T("Attach files")}"${why ? " disabled" : ""}><svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m21 11-9 9A6 6 0 0 1 3.5 11.5l9-9a4 4 0 0 1 5.7 5.7l-9 9a2 2 0 0 1-2.8-2.8L15 6"/></svg></button>
              <input type="file" id="chat-files" multiple hidden />
              <textarea id="chat-text" rows="2" maxlength="100000" aria-label="${T("Message")}" placeholder="${T("Message or / for skills")}" title="${T("Message (Enter sends, Shift+Enter adds a line, / calls a skill)")}">${esc(drafts.get(key) || "")}</textarea>
              ${running ? `<button type="button" class="btn danger" id="chat-stop"${stopping ? " disabled" : ""}>${T(stopping ? "Stopping…" : "Stop")}</button>`
                : `<button type="submit" class="btn primary" id="chat-send"${why || saving ? " disabled" : ""}>${T("Send")}</button>`}
            </form>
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
      if (follow && (events.length || picked.goal_id)) toEnd();
      offerDialog();
      if (reviews) reviews.discover(chat,fileValues,draw);
    };

    let watching = false;
    const watch = async () => {
      if (watching || !chatId || !chat?.running) return;
      watching = true;
      try {
        while (!stale(gen) && chat.running) {
          await refresh(true);
          if (!chat.watching) break;
        }
      } catch { /* The ordinary refresh can reconnect. */ }
      finally { watching = false; }
    };
    const refresh = async (listen = false) => {
      if (chatId) {
        const after = events.length ? events.at(-1).seq : 0;
        const next = await api(`${base}/chats/${encodeURIComponent(chatId)}?after=${after}${listen ? "&watch=1" : ""}`);
        const wasRunning = chat?.running;
        if (stale(gen) || after < (events.at(-1)?.seq || 0) || (listen && !wasRunning)) return;
        chat = next;
        const live = new Set(next.turns.map(t => t.id));
        events = events.filter(e => live.has(e.turn_id)).concat(next.events.filter(item => item.seq > after));
        if ((!next.running && (wasRunning || options.busy || options.activity || chats.some(item => item.running) ||
            Object.values(next.work || {}).some(w => w?.active))) || next.events.some(e => e.kind === "work")) {
          // Show the answer before refreshing the sidebar and tool availability.
          if (wasRunning && !next.running) draw();
          options = await api(`${base}/chat-options`);
          if (wasRunning || chats.some(item => item.running)) chats = await api(`${base}/chats`);
        }
      } else {
        options = await api(`${base}/chat-options`);
        if (chats.some(item => item.running)) chats = await api(`${base}/chats`);
      }
      if (!stale(gen)) { draw(); if (!listen) watch(); }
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

    const dismissedKey = "ccc_proposal_" + project + ":" + chatId;
    let promptedTurn;
    function offerDialog(reopen = false) {
      const offer = chat?.suggestion;
      if (parallel() || !offer?.ready || manual !== "auto" || !chatId || chat.running || sending || saving ||
          !options.writable || options.busy || !available() || stale(gen) || waiting().length || clips().length ||
          document.querySelector("#modal-overlay, dialog[open]")) return;
      if (!reopen) {
        if (promptedTurn === offer.turn || requestText() || chat.turns.at(-1)?.id !== offer.turn) return;
        try { if (localStorage.getItem(dismissedKey) === offer.turn) return; } catch {}
      }
      promptedTurn = offer.turn;
      const goal = offer.route === "goal";
      const proposal = {...offer, after:events.at(-1)?.seq || 0};
      const modal = showModal({
        title:goal ? "Create a staged goal?" : "Start a single task?",
        body:goal ? "I’ll use this conversation to draft a plan. Files will only change after you approve the plan." :
          "The AI will use this conversation to start the task and may change project files.",
        confirmLabel:goal ? "Agree and start planning" : "Agree and start task",
        cancelLabel:"Not now", pendingLabel:goal ? "Starting the plan…" : "Starting your task…",
        onSubmit:() => send(false, proposal),
      });
      const scope = document.createElement("div");
      scope.dataset.noI18n = "";
      scope.className = "body";
      const summary = events.filter(e => e.turn_id === offer.turn && e.kind === "text")
        .map(e => e.text).join("").replace(/\*\*|^\s*#{1,6} /gm, "").trim();
      scope.textContent = summary || chat.title;
      modal.querySelector("#modal-description").before(scope);
      modal.querySelector("#modal-cancel").addEventListener("click", () => {
        try { localStorage.setItem(dismissedKey, offer.turn); } catch {}
      });
    }

    const send = async (confirmNew = false, proposal = null, resumeFrom = null) => {
      if (proposal && (stale(gen) || chat?.suggestion?.turn !== proposal.turn || !chat.suggestion.ready ||
          proposal.after !== events.at(-1)?.seq || chat.running || saving || sending || !available()))
        throw new Error("This conversation changed. Refresh it before sending again.");
      if (saving || sending || !available()) return;
      if (picked.tool === "copilot" && waiting().length) return toast("Remove attachments before switching models", true);
      const decision = proposal || decide(requestText());
      if (decision.choose) return offerDialog(true);
      if (decision.direct && !decision.readOnly && manual === "goal") return toast("Remove attachments and slash commands to plan a goal.", true);
      const text = promptText();
      const clipping = clippings.get(key);
      if (text.length > 100000) return toast("Your message exceeds 100,000 characters. Shorten it or attach a file.", true);
      const files = waiting();
      if (!proposal && !text && !files.some((file) => file.id)) return;
      if (files.some((file) => !file.id && !file.error)) { toast("Wait until the files have finished uploading.", true); return; }
      const button = document.getElementById("chat-send");
      if (!button || button.disabled) return;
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
        if (!chatId) saveMode(modeKey(pendingId), manual);
        const url = `${base}/chats/${encodeURIComponent(pendingId)}`;
        if (mode === "chat") {
          const sent = await api(`${url}/messages?receipt=1`, { method: "POST", body: { text, read_only:decision.readOnly, resume_from:resumeFrom || undefined, smart:manual === "auto" && !decision.direct, confirm_chat:(!decision.readOnly && manual === "chat" && explicitChat === chat?.suggestion?.turn) ? chat?.suggestion?.turn : undefined, attachments: files.filter((file) => file.id).map((file) => file.id) } });
          if (sent?.status === "choose_resume") {
            if (stale(gen)) return;
            const menu = document.createElement("div");
            menu.id = "chat-resume";
            menu.className = "design-question";
            menu.dataset.noI18n = "";
            menu.setAttribute("role", "radiogroup");
            menu.setAttribute("aria-label", UI.translate("Which work should I continue?"));
            menu.innerHTML = `<fieldset>${sent.choices.map(item =>
              `<label><input type="radio" name="resume" value="${esc(item.id)}"><span>${esc(item.title)}</span></label>`
            ).join("")}</fieldset>`;
            const modal = showModal({
              title:"Which work should I continue?", body:"Several conversations have unfinished work.",
              confirmLabel:"Continue", cancelLabel:"Cancel", pendingLabel:"Sending your question…",
              onSubmit:() => {
                if (stale(gen) || promptText() !== text || waiting().length) return;
                return send(false, null, menu.querySelector(":checked").value);
              }
            });
            modal.querySelector("#modal-description").after(menu);
            const confirm = modal.querySelector("#modal-confirm");
            confirm.disabled = true;
            menu.onchange = () => { if (!sending) confirm.disabled = false; };
            menu.querySelector("input").focus();
            return;
          }
        } else {
          const result = await api(`${url}/work`, {method:"POST", timeout:60000, body:{text:proposal ? undefined : text, proposal:proposal?.turn, mode, after, local_tools, use_roles:useRoles, required_skill:mode === "task" && taskSkill || undefined, confirm_new:confirmNew, work_id:decision.existing}});
          if (result.view_only) return openWork();
          if (result.status === "needs_choice") {
            duplicate = text;
            choice.innerHTML = `<p>${T("This looks like work you already have. Continue one of these?")}</p>` +
              result.choices.filter(c => c.goal_id).map(c => `<a class="btn small" href="#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(c.goal_id)}">${esc(c.title || c.goal_id)}</a>`).join("") +
              `<button class="btn small" type="button">${T("No, this is separate work")}</button>`;
            const draft = promptText();
            choice.querySelector("button").onclick = () => { if (duplicate === text && draft === promptText()) send(true, proposal).catch(err => toast(err.message, true)); };
            return;
          }
        }
        taskSkill = "";
        const more = drafts.get(key);
        if (promptText() === text) { drafts.delete(key); readOnlyDrafts.delete(key); }
        else if (!chatId) { drafts.set(pendingId, more); drafts.delete(key); }
        if (clipping === clippings.get(key)) clippings.delete(key);
        else if (!chatId && clippings.has(key)) { clippings.set(pendingId, clippings.get(key)); clippings.delete(key); }
        attached.delete(key);
        if (stale(gen)) return;
        const box = document.getElementById("chat-text");
        if (box && !drafts.has(key)) box.value = "";
        if (!chatId) navTo(`/p/${encodeURIComponent(project)}/chat/${encodeURIComponent(pendingId)}`);
        else await refresh();
      } catch (err) {
        if (proposal) throw err;
        toast(err.message, true);
      } finally {
        sending = false;
        if (!stale(gen)) {
          const current = document.getElementById("chat-send");
          if (current) current.disabled = (!!options.busy && !parallel()) || !options.writable || !available();
          advise();
          offerDialog();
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
            if (send) send.disabled = (!!options.busy && !parallel()) || !options.writable || !available();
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
      if (changes) changes.onclick = event => {
        const button=event.target.closest("[data-review]");
        if (button) return reviews.open(button,draw);
        return openFile(event);
      };
      log().onclick = async (event) => {
        const review = event.target.closest("[data-review]");
        if (review) return reviews.open(review,draw);
        const resume = event.target.closest("[data-chat-resume]");
        if (resume) return ctx.confirmResumeDispatch(`${base}/tasks/${encodeURIComponent(resume.dataset.chatResume)}`, refresh);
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
      el("chat-model").onchange = (event) => {
        picked.model = event.target.value;
        const choice = models?.[picked.tool]?.models?.find(m => m.id === picked.model);
        if (picked.tool === "copilot" || choice?.supports_effort === false ||
            (choice?.efforts?.length && !choice.efforts.includes(picked.effort))) picked.effort = "";
        saveSettings();
      };
      el("chat-effort").onchange = (event) => { picked.effort = event.target.value; saveSettings(); };
      if (el("chat-goal")) el("chat-goal").onchange = (event) => { picked.goal_id = event.target.value; saveSettings(false); };
      const box = el("chat-text");
      el("chat-use-roles").onchange = event => { useRoles = event.target.checked; advise(); };
      el("chat-task-skill").onchange = event => {
        taskSkill = event.target.value;
        event.target.nextElementSibling.hidden = !taskSkill;
      };
      el("chat-local-tools").onchange = event => { allowTools = event.target.checked; };
      el("chat-route").onchange = () => {
        manual = el("chat-route").value;
        explicitChat = manual === "chat" ? chat?.suggestion?.turn : null;
        if (pendingId) saveMode(modeKey(pendingId), manual);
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
        const follow = atEnd();
        const was = matches().length;
        if (!box.value) readOnlyDrafts.delete(key);
        else if (parallel()) readOnlyDrafts.add(key);
        drafts.set(key, box.value);
        el("chat-choice").replaceChildren();
        advise();
        menu.index = 0;
        if (was || matches().length) draw();
        if (follow) toEnd();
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
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
          event.preventDefault();
          send();
        }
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
      const updateClipping = (index, text) => {
        const next = clips().slice();
        if (text.trim()) next[index] = text;
        else next.splice(index, 1);
        if (next.length) clippings.set(key, next);
        else clippings.delete(key);
        el("chat-choice").replaceChildren();
        draw();
        box.focus();
      };
      box.onpaste = event => {
        const pasted = [...(event.clipboardData?.files || [])];
        if (pasted.length) { event.preventDefault(); attach(pasted); return; }
        const text = event.clipboardData?.getData("text/plain").replace(/\r\n?/g, "\n");
        if (!text || !longText(text) || !text.trim()) return;
        event.preventDefault();
        updateClipping(clips().length, text);
        const list = document.querySelector(".chat-clippings");
        list.scrollLeft = list.scrollWidth;
      };
      document.querySelectorAll("[data-remove-text]").forEach(button => {
        button.onclick = () => updateClipping(Number(button.dataset.removeText), "");
      });
      document.querySelectorAll("[data-preview-text]").forEach(button => {
        button.onclick = () => {
          const id = button.dataset.previewText;
          if (id.startsWith("draft-")) {
            const index = Number(id.slice(6));
            previewText(clips()[index], value => updateClipping(index, value));
          }
          else previewText(copyValues.get("clip-" + id));
        };
      });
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
              readOnlyDrafts.delete(id);
              clippings.delete(id);
              saveMode(modeKey(id), "auto");
              toast("Chat deleted.");
              if (id === chatId) { navTo(`/p/${encodeURIComponent(project)}/chat`); return; }
              chats = await api(`${base}/chats`);
              if (!stale(gen)) draw();
            },
          });
        };
      });
      const pause = el("chat-pause-goal");
      if (pause) pause.onclick = async () => {
        pause.disabled = true;
        try {
          await api(`${base}/goal-runs/${encodeURIComponent(pause.dataset.run)}/pause`,
                    {method:"POST", body:{interrupt:true}});
          if (!stale(gen)) toast("The goal run was paused.");
        } catch (err) { toast(err.message, true); }
        finally { if (!stale(gen)) await refresh(); }
      };
      const stop = el("chat-stop");
      if (stop) stop.onclick = async () => {
        stop.disabled = true;
        stop.textContent = UI.translate("Stopping…");
        try { await api(`${base}/chats/${encodeURIComponent(chatId)}/stop`, { method: "POST", body: {} }); await refresh(); }
        catch (err) { toast(err.message, true); stop.disabled = false; stop.textContent = UI.translate("Stop"); }
      };
      document.querySelectorAll(".chat-main [data-use-ai]").forEach(btn => {
        btn.disabled = saving;
        btn.onclick = () => {
          if (saving || stale(gen)) return;
          const select = el("chat-tool");
          select.value = btn.dataset.useAi;
          if (select.value) select.dispatchEvent(new Event("change"));
        };
      });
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
    watch();
    let nextCheck = 0;
    const checkedReviews = new Set();
    livePoll(gen, async () => {
      if (sending || watching) return;
      if (chat?.running || (!chatId && options.busy)) await refresh();
      else if (Date.now() >= nextCheck) {
        // A saved analysis can arrive one read before the dispatch. Confirm the apparent
        // pause once, without polling forever or dispatching anything from a read.
        const work = Object.values(chat?.work || {});
        const reviews = work.filter(w => w?.review && !w.paused && !checkedReviews.has(w.id));
        if (!reviews.length && !options.busy && !options.activity && !chats.some(item => item.running) && !work.some(w => w?.active)) return;
        nextCheck = Date.now() + 3500;
        await refresh();
        for (const item of reviews) checkedReviews.add(item.id);
      }
    }, 1200);
  }

  return { render, renderHome };
};
