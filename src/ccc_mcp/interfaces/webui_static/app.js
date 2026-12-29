(() => {
  "use strict";
  const UI = window.cccI18n;
  let appVersion = "";
  // PyPI's newest version, when it is newer than this one; "installed" once this console has updated to it.
  let updateInfo = null;

  // A page opened to be photographed says how tall it is, so that the picture holds all of it.
  if (/[?&]shot=1(&|$)/.test(location.hash)) {
    new ResizeObserver(() => { document.documentElement.dataset.pageHeight = String(document.documentElement.scrollHeight); })
      .observe(document.body);
  }

  let TOKEN = "";
  function captureTokenFromHash() {
    const fragment = location.hash.slice(1);
    const match = fragment.match(/(?:^|[?&])token=([^&]+)/);
    if (!match) return;
    TOKEN = decodeURIComponent(match[1]);
    try { sessionStorage.setItem("ccc_ui_token", TOKEN); } catch (e) {}
    const route = fragment.startsWith("/") ? fragment.split("?")[0] : "";
    history.replaceState(null, "", location.pathname + location.search + (route ? `#${route}` : ""));
  }
  captureTokenFromHash();
  setTimeout(() => { if (typeof rememberConsoleLanguage === "function") rememberConsoleLanguage(); }, 0);
  if (!TOKEN) {
    try { TOKEN = sessionStorage.getItem("ccc_ui_token") || ""; } catch (e) {}
  }

  async function api(path, opts) {
    opts = opts || {};
    // Only a request sent after this warning appeared can prove we reconnected.
    const priorWarning = document.getElementById("session-expired");
    const headers = { "X-CCC-UI-Token": TOKEN };
    let body = opts.body;
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(body);
    }
    const method = opts.method || "GET";
    // A stalled read must release the background poll. Mutating requests are never retried here.
    const signal = method === "GET" ? AbortSignal.timeout(opts.timeout || 8000) : undefined;
    let res;
    try { res = await fetch("/api" + path, { method, headers, body, signal }); }
    catch (err) {
      if (err.name === "TimeoutError") err = Object.assign(new Error(`signal timed out: /api${path}`), { name: "TimeoutError" });
      throw err;
    }
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = { error: text }; }
    if (headers["X-CCC-UI-Token"] === TOKEN) {
      if (res.status === 401) sessionExpired();
      else if (res.ok && TOKEN && priorWarning?.isConnected) {
        priorWarning.remove();
        document.body.classList.remove("session-unavailable");
        document.querySelector(".sidebar-foot .status-dot")?.classList.add("on");
      }
    }
    // Text that looks like a secret is a warning, not a wall: the person decides, and is not made to rewrite it.
    if (!res.ok && data?.secret_warning && method === "POST" && !opts.secretConfirmed) {
      if (await confirmSecret(data.error, data.found)) return api(path, { ...opts, body: { ...opts.body, confirm_secret: true }, secretConfirmed: true });
    }
    if (!res.ok) {
      const err = new Error(UI.error(data?.error || ("Request failed: " + res.status), res.status));
      err.status = res.status;
      err.blockingTask = /^Project-mode implementation is exclusive within a project: (TASK-\d+)$/.exec(data?.error)?.[1];
      err.path = "/api" + path;
      throw err;
    }
    return data;
  }

  // A box of its own over whatever the person was writing, which stays as it is behind it. It says what looked like a
  // secret and in which line; "Go back and edit" takes the person to that place in the text they were writing.
  const SECRET_KIND = { "private key": "私密金鑰", "API key (sk-)": "API 金鑰（sk-）", "GitHub token": "GitHub 權杖",
    "AWS access key": "AWS 存取金鑰", "Slack token": "Slack 權杖", "bearer token": "Bearer 權杖",
    "webhook address": "Webhook 網址", "password or key written as text": "寫成文字的密碼或金鑰" };
  function confirmSecret(message, found) {
    const zh = UI.getLocale() === "zh-TW";
    const lines = (found || []).map((item) => `<li><strong>${esc(zh ? (SECRET_KIND[item.rule] || item.rule) : item.rule)}</strong>${item.text ? ` <code data-no-i18n>${esc(item.text)}</code>` : ""}</li>`).join("");
    return new Promise((resolve) => {
      const overlay = document.createElement("div");
      overlay.id = "secret-overlay";
      overlay.className = "modal-overlay secret-overlay";
      overlay.innerHTML = `<div class="modal" role="alertdialog" aria-modal="true" aria-labelledby="secret-title">
        <h2 id="secret-title">${esc(UI.translate("This may contain a password or key"))}</h2>
        <div class="body">${lines ? `<p>${esc(UI.translate("It looks like this, in this line (what matched is hidden):"))}</p><ul class="secret-found">${lines}</ul>` : `<p data-no-i18n>${esc(UI.error(message))}</p>`}
        <p>${esc(UI.translate("If it is a real secret, take that part out. If it is only a word that looks like one, send it as it is."))}</p></div>
        <div class="actions"><button type="button" class="btn" id="secret-edit">${esc(UI.translate("Go back and edit"))}</button>
        <button type="button" class="btn primary" id="secret-send">${esc(UI.translate("Send it anyway"))}</button></div></div>`;
      const done = (answer) => { overlay.remove(); resolve(answer); };
      document.body.appendChild(overlay);
      UI.localize(overlay);
      overlay.querySelector("#secret-edit").onclick = () => {
        done(false);
        // select, in the text being written, the very part that looked like a secret: what stands between the words
        // before it and after it in the line the server showed (its matched part is hidden there)
        const box = document.querySelector("#modal-overlay textarea, #modal-overlay input[type=text]");
        if (box) {
          box.focus();
          for (const item of found || []) {
            const [before = "", after = ""] = String(item.text || "").split("«…»").map((part) => part.trim());
            const from = before ? box.value.indexOf(before) : 0;
            if (from < 0) continue;
            const start = from + before.length;
            const stop = after ? box.value.indexOf(after, start) : -1;
            const lineEnd = box.value.indexOf("\n", start);
            const end = stop >= 0 ? stop : lineEnd >= 0 ? lineEnd : box.value.length;
            if (end > start) { box.setSelectionRange(start, end); box.scrollIntoView({ block: "center" }); break; }
          }
        }
      };
      overlay.querySelector("#secret-send").onclick = () => done(true);
      overlay.querySelector("#secret-edit").focus();
    });
  }

  function esc(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  // Timestamps read as "5 minutes ago" with the exact local time on hover, instead of raw ISO text.
  function whenHtml(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return esc(iso);
    const locale = UI.getLocale();
    const seconds = Math.round((date.getTime() - Date.now()) / 1000);
    const abs = Math.abs(seconds);
    const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
    let text;
    if (abs < 60) text = rtf.format(0, "second");
    else if (abs < 3600) text = rtf.format(Math.round(seconds / 60), "minute");
    else if (abs < 86400) text = rtf.format(Math.round(seconds / 3600), "hour");
    else if (abs < 7 * 86400) text = rtf.format(Math.round(seconds / 86400), "day");
    else text = date.toLocaleDateString(locale, { year: "numeric", month: "short", day: "numeric" });
    return `<time datetime="${esc(iso)}" title="${esc(date.toLocaleString(locale))}" data-no-i18n>${esc(text)}</time>`;
  }

  // A page-shaped placeholder: the layout does not jump when real content arrives.
  const loadingView = () => `<div class="loading-skeleton" role="status" aria-live="polite"><span class="sr-only">${esc(UI.translate("Loading…"))}</span><div class="sk sk-title"></div><div class="sk sk-line"></div><div class="sk sk-card"></div><div class="sk sk-card short"></div></div>`;

  function taskStateTone(state) {
    if (["FAILED", "BLOCKED", "REJECTED"].includes(state)) return "negative";
    if (state === "COMPLETED") return "positive";
    if (state === "CANCELLED") return "neutral";
    if (String(state).startsWith("AWAITING")) return "warning";
    return "accent";
  }

  let toastTimer = null;
  function toast(message, isError) {
    let el = document.getElementById("toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "toast";
      document.body.appendChild(el);
    }
    el.setAttribute("role", isError ? "alert" : "status");
    el.setAttribute("aria-atomic", "true");
    el.className = "toast" + (isError ? " error" : "");
    el.textContent = isError ? UI.error(message) : UI.translate(message);
    el.style.display = "block";
    clearTimeout(toastTimer);
    const dismiss = () => {
      if (toastTimer !== timer) return;
      clearTimeout(timer);
      el.style.display = "none";
      el.textContent = "";
      toastTimer = null;
    };
    const timer = setTimeout(dismiss, 4200);
    toastTimer = timer;
    return dismiss;
  }

  let modalReturnFocus = null;
  const hostTestKickoff = {}; // task -> when the person started its tests here, until a result shows up
  let focusRuntime = false; // set by the failed-install help link: scroll to the runtime card after navigating
  function mountModal(overlay) {
    document.getElementById("toast")?.remove();
    // A tool preview replaces the loading dialog inside the same overlay.
    if (!overlay.isConnected) {
      modalReturnFocus = document.activeElement;
      document.body.appendChild(overlay);
    }
    const dialog = overlay.querySelector('[role="dialog"]');
    if (dialog) {
      const title = dialog.querySelector("h2");
      if (title && !dialog.hasAttribute("aria-labelledby") && !dialog.hasAttribute("aria-label")) {
        if (!title.id) title.id = "modal-title";
        dialog.setAttribute("aria-labelledby", title.id);
      }
      dialog.tabIndex = -1;
      dialog.focus();
    }
  }
  function closeModal() {
    const overlay = document.getElementById("modal-overlay");
    if (!overlay) return;
    overlay.remove();
    const returnTo = modalReturnFocus;
    modalReturnFocus = null;
    if (returnTo && returnTo.isConnected) returnTo.focus();
  }
  document.addEventListener("keydown", (event) => {
    const secret = document.getElementById("secret-overlay");
    const overlay = secret || document.getElementById("modal-overlay");
    if (!overlay || event.isComposing || event.keyCode === 229) return;
    if (event.key === "Escape") {
      if (secret) secret.querySelector("#secret-edit").click();
      else if (!overlay.querySelector("#modal-cancel:disabled")) closeModal();
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = [...overlay.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])')]
      .filter((element) => element.getClientRects().length);
    if (!focusable.length) { event.preventDefault(); return; }
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && (document.activeElement === first || document.activeElement === overlay.querySelector('[role="dialog"]') || !overlay.contains(document.activeElement))) {
      event.preventDefault(); last.focus();
    } else if (!event.shiftKey && (document.activeElement === last || !overlay.contains(document.activeElement))) {
      event.preventDefault(); first.focus();
    }
  });

  // ---- a newer MemoWagon on PyPI --------------------------------------------------------------------
  function updatePill() {
    if (!updateInfo) return "";
    return UI.translate(updateInfo.installed ? "Restart to use {version}" : "New version {version}")
      .replace("{version}", updateInfo.installed || updateInfo.latest);
  }
  function paintUpdatePill() {
    const pill = document.getElementById("app-update");
    if (!pill) return;
    pill.textContent = updatePill();
    pill.hidden = !updateInfo;
  }
  function restartSteps(version) {
    return UI.translate("Version {version} is installed. To start using it: in the terminal where memowagon ui runs, press Ctrl+C, then run memowagon ui again and open the new address it prints. Work that is saved stays as it is.")
      .replace("{version}", version);
  }
  function updateFailure(result) {
    if (result.reason === "busy") {
      return UI.translate("{n} pieces of work are running. Updating now would replace the program while they use it. Try again when they have finished.").replace("{n}", result.running);
    }
    if (result.reason === "already_updating") return UI.translate("An update is already running. Wait for it to finish.");
    const steps = UI.translate("You can update by hand: run {command} in a terminal, then start memowagon ui again.").replace("{command}", result.command);
    if (result.reason === "manual") return steps;
    const detail = (result.detail || "").slice(-400);
    return UI.translate("The update did not finish.") + " " + steps + (detail ? "\n\n" + UI.translate("What the installer said:") + "\n" + detail : "");
  }
  function openUpdateDialog() {
    const info = updateInfo;
    if (!info) return;
    if (info.installed) {
      showModal({ title: UI.translate("Restart the console"), body: restartSteps(info.installed), confirmLabel: "OK", onSubmit: async () => {} });
      return;
    }
    const where = UI.translate("You have version {current}. The newest is {latest}.").replace("{current}", info.current).replace("{latest}", info.latest);
    if (info.kind === "source") {
      showModal({ title: UI.translate("A newer MemoWagon is out"), confirmLabel: "OK", onSubmit: async () => {},
        body: where + " " + UI.translate("This copy runs from its source code, so MemoWagon does not update it. Run git pull in its folder to update it.") });
      return;
    }
    if (!info.can_update) {
      showModal({ title: UI.translate("A newer MemoWagon is out"), confirmLabel: "OK", onSubmit: async () => {},
        body: where + " " + updateFailure({ reason: "manual", command: info.command }) });
      return;
    }
    showModal({
      title: UI.translate("Update MemoWagon"),
      body: where + " " + UI.translate("Update installs the newest version on this computer. It takes about a minute. Your projects, tasks and settings are kept. The new version starts the next time you start the console."),
      confirmLabel: "Update",
      pendingLabel: "Updating…",
      onSubmit: async () => {
        const result = await api("/version/update", { method: "POST", body: {} });
        if (!result.ok) throw new Error(updateFailure(result));
        return result;
      },
      onSuccess: (result) => {
        updateInfo = { ...info, installed: result.version };
        paintUpdatePill();
        showModal({ title: UI.translate("Update installed"), body: restartSteps(result.version), confirmLabel: "OK", onSubmit: async () => {} });
      },
    });
  }

  function showModal({ title, body, fields, confirmLabel, cancelLabel, pendingLabel, danger, onSubmit, onSuccess }) {
    closeModal();
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    const fieldsHtml = (fields || []).map((f, i) => f.type === "checkbox" ? `
      <div class="field">
        <div class="checkbox-row"><input type="checkbox" id="mf-${i}" ${f.checked ? "checked" : ""} /><label for="mf-${i}">${esc(f.label)}</label></div>
        ${f.hint ? `<div class="hint">${esc(f.hint)}</div>` : ""}
      </div>
    ` : `
      <div class="field">
        <label for="mf-${i}">${esc(f.label)}</label>
        ${f.type === "select"
          ? `<select id="mf-${i}">${f.options.map(([value, text]) => `<option value="${esc(value)}"${value === f.value ? " selected" : ""}>${esc(text)}</option>`).join("")}</select>`
          : f.type === "textarea"
          // Something a person writes in sentences: room to see it all, and Enter starts a new line.
          ? `<textarea class="prose" id="mf-${i}" rows="6" placeholder="${esc(f.placeholder || "")}">${esc(f.value || "")}</textarea>`
          : `<input type="text" id="mf-${i}" placeholder="${esc(f.placeholder || "")}" value="${esc(f.value || "")}" autocomplete="off" />`}
        ${f.hint ? `<div class="hint">${esc(f.hint)}</div>` : ""}
      </div>
    `).join("");
    overlay.innerHTML = `
      <div class="modal${(fields || []).some((f) => f.type === "textarea") ? " modal-wide" : ""}" role="dialog" aria-modal="true">
        <h2>${esc(title)}</h2>
        <div class="body">${esc(body)}</div>
        <div class="fields">${fieldsHtml}</div>
        <div class="modal-error" role="alert" tabindex="-1" hidden></div>
        <div class="actions">
          <button class="btn" id="modal-cancel" type="button">${esc(cancelLabel || "Cancel")}</button>
          <button class="btn ${danger ? "danger" : "primary"}" id="modal-confirm" type="button">${esc(confirmLabel || "Confirm")}</button>
        </div>
      </div>
    `;
    UI.localize(overlay);
    if (body) {
      overlay.querySelector(".body").id = "modal-description";
      overlay.querySelector(".modal").setAttribute("aria-describedby", "modal-description");
    }
    overlay.querySelectorAll(".field .hint").forEach((hint, index) => {
      hint.id = "modal-hint-" + index;
      hint.closest(".field").querySelector("input, textarea, select").setAttribute("aria-describedby", hint.id);
    });
    overlay.dataset.route = location.hash;
    mountModal(overlay);
    const cancel = overlay.querySelector("#modal-cancel");
    overlay.addEventListener("click", (e) => { if (e.target === overlay && !cancel.disabled) closeModal(); });
    overlay.addEventListener("input", () => { overlay.querySelector(".modal-error").hidden = true; });
    cancel.addEventListener("click", closeModal);
    document.getElementById("modal-confirm").addEventListener("click", async () => {
      const confirm = document.getElementById("modal-confirm");
      if (confirm.disabled) return;
      const values = (fields || []).map((f, i) => f.type === "checkbox" ? document.getElementById("mf-" + i).checked : document.getElementById("mf-" + i).value);
      confirm.disabled = true;
      confirm.setAttribute("aria-busy", "true");
      const error = overlay.querySelector(".modal-error");
      error.hidden = true;
      if (pendingLabel) {
        cancel.disabled = true;
        confirm.textContent = UI.translate(pendingLabel);
      }
      try {
        const result = await onSubmit(values);
        if (overlay.isConnected) closeModal();
        onSuccess?.(result);
      } catch (err) {
        if (!overlay.isConnected) { toast(err.message, true); return; }
        error.hidden = false;
        error.textContent = err.blockingTask ? err.message : UI.error(err.message);
        if (err.blockingTask && parseRoute().view === "task") {
          const stop = document.createElement("button");
          stop.className = "btn small danger";
          stop.type = "button";
          stop.textContent = UI.translate("Stop {task}").replace("{task}", err.blockingTask);
          stop.onclick = () => {
            const base = overlay.dataset.resumeBase;
            if (!base) return;
            closeModal();
            confirmStopTask(base.replace(/[^/]+$/, err.blockingTask), route);
          };
          if (overlay.dataset.resumeBase) error.append(" ", stop);
        }
        if (!overlay.contains(document.activeElement)) error.focus();

      } finally {
        confirm.disabled = false;
        confirm.removeAttribute("aria-busy");
        cancel.disabled = false;
        if (pendingLabel) {
          confirm.textContent = UI.translate(confirmLabel || "Confirm");
        }
      }
    });
    const first = overlay.querySelector("input, textarea");
    if (first) first.focus();
    return overlay;
  }

  function confirmTextModal({ title, description, challenge, confirmLabel, onConfirm, checkbox, details }) {
    const overlay = showModal({
      title,
      body: description,
      fields: [
        { label: `${UI.translate("Type")} ${challenge} ${UI.translate("to confirm")}`, placeholder: details ? UI.translate("Enter {id}").replace("{id}", challenge) : challenge },
        ...(checkbox ? [{ type: "checkbox", label: checkbox.label, hint: checkbox.hint }] : []),
      ],
      confirmLabel: confirmLabel || "Confirm",
      danger: true,
      onSubmit: async ([typed, checked]) => {
        if (typed !== challenge) throw new Error(UI.translate("Confirmation text did not match."));
        await onConfirm(typed, Boolean(checked));
      },
    });
    if (details) overlay.querySelector(".body").insertAdjacentHTML("beforeend",
      `<details class="permission-details"><summary>${esc(UI.translate("Technical details"))}</summary>${esc(details)}</details>`);
    if (checkbox?.descriptionWhenChecked) overlay.querySelector("#mf-1").addEventListener("change", (event) => {
      overlay.querySelector(".body").textContent = event.target.checked ? checkbox.descriptionWhenChecked : description;
    });
  }

  const root = document.getElementById("root");
  let renderGen = 0;
  function stale(gen) { return gen !== renderGen; }

  const GOAL_ID = /^GOAL-\d+$/;
  const LAST_PROJECT_KEY = "ccc_last_project";
  const rememberProject = (id) => { try { localStorage.setItem(LAST_PROJECT_KEY, id); } catch (e) {} };
  const rememberedProject = () => { try { return localStorage.getItem(LAST_PROJECT_KEY) || ""; } catch (e) { return ""; } };

  // The console has four places: Tasks (every piece of work, grouped), Projects (what MemoWagon may
  // touch), Skills & MCP (extra guidance and local tools for the AI team) and Settings (the
  // connection to ChatGPT and the AI tools). Old addresses still resolve,
  // to the page that now holds that content; they never open a second way of doing the same thing.
  function parseRoute() {
    const hash = location.hash.replace(/^#/, "") || "/";
    const parts = hash.split("?", 2)[0].split("/").filter(Boolean);
    if (parts[0] === "p" && parts[1]) {
      const project = decodeURIComponent(parts[1]);
      const view = parts[2] || "overview";
      const sub = parts[3] ? decodeURIComponent(parts[3]) : undefined;
      if (view === "tasks" || view === "goals") {
        if (sub && GOAL_ID.test(sub)) return { project, view: "goal", sub };
        return { project, view: sub ? "task" : "tasks", sub };
      }
      if (view === "chat") return { project, view: "chat", sub };
      return { project, view: view === "memory" ? "memory" : "overview", sub };
    }
    if (parts[0] === "chat") return { view: "chat-home" };
    if (parts[0] === "tasks") return { view: "tasks-home" };
    if (parts[0] === "skills") return { view: "skills" };
    if (parts[0] === "backlog") return { view: "backlog", project: parts[1] ? decodeURIComponent(parts[1]) : undefined };
    if (parts[0] === "settings" || parts[0] === "connect") return { view: "settings", sub: parts[1] };
    return { view: "projects" };
  }
  const routeKey = (r) => [r.view, r.project || "", r.sub || ""].join("|");
  function navTo(path) { location.hash = path; }

  const ICON = {
    chat: `<svg class="icon" viewBox="0 0 16 16"><path d="M3 3h10a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H7l-3 2.5V11H3a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z"/></svg>`,
    projects: `<svg class="icon" viewBox="0 0 16 16"><path d="M1.5 4.5a1 1 0 0 1 1-1h3l1.2 1.5H13.5a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1v-7.5Z"/></svg>`,
    tasks: `<svg class="icon" viewBox="0 0 16 16"><path d="M3 4.5h10M3 8h10M3 11.5h6"/></svg>`,
    skills: `<svg class="icon" viewBox="0 0 16 16"><path d="M5.7 2.3a1.3 1.3 0 0 1 2.6 0c0 .5-.3.8-.3 1.3 0 .4.3.7.7.7h1.6a.7.7 0 0 1 .7.7v1.6c0 .4.3.7.7.7.5 0 .8-.3 1.3-.3a1.3 1.3 0 0 1 0 2.6c-.5 0-.8-.3-1.3-.3-.4 0-.7.3-.7.7v1.6a.7.7 0 0 1-.7.7H8.7c-.4 0-.7-.3-.7-.7 0-.5.3-.8.3-1.3a1.3 1.3 0 0 0-2.6 0c0 .5.3.8.3 1.3 0 .4-.3.7-.7.7H3.7a.7.7 0 0 1-.7-.7v-1.6c0-.4-.3-.7-.7-.7-.5 0-.8.3-1.3.3a1.3 1.3 0 0 1 0-2.6c.5 0 .8.3 1.3.3.4 0 .7-.3.7-.7V5c0-.4.3-.7.7-.7h1.6c.4 0 .7-.3.7-.7 0-.5-.3-.8-.3-1.3Z"/></svg>`,
    settings: `<svg class="icon" viewBox="0 0 16 16"><circle cx="8" cy="8" r="2.1"/><path d="M8 2v1.6M8 12.4V14M13.3 5.3l-1.3.8M4 9.9l-1.3.8M14 8h-1.6M3.6 8H2M13.3 10.7l-1.3-.8M4 6.1l-1.3-.8"/></svg>`,
    up: `<svg class="icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13V3M4.5 6.5 8 3l3.5 3.5"/></svg>`,
    down: `<svg class="icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3v10m-3.5-3.5L8 13l3.5-3.5"/></svg>`,
    back: `<svg class="icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M13 8H3m3.5-3.5L3 8l3.5 3.5"/></svg>`,
    sun: `<svg class="icon" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="3"/><path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.5 3.5l1.4 1.4M11.1 11.1l1.4 1.4M3.5 12.5l1.4-1.4M11.1 4.9l1.4-1.4"/></svg>`,
    moon: `<svg class="icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M13.5 9.5A5.8 5.8 0 0 1 6.5 2.5 5.8 5.8 0 1 0 13.5 9.5Z"/></svg>`,
  };

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  }
  function setTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem("ccc_ui_theme", theme); } catch (e) {}
  }

  let lastConnectStatus = null;
  let providerInfoCache = {};
  let activeTimers = [];
  function stopPolling() {
    activeTimers.forEach((timer) => (typeof timer === "object" ? timer.stop() : clearInterval(timer)));
    activeTimers = [];
  }
  function trackTimer(id) {
    activeTimers.push(id);
    return id;
  }

  // ---- background updates ----------------------------------------------------------------
  // A page never reloads to show new information. It asks the server cheaply whether anything
  // changed (`tick`) and patches only what moved. A failed request keeps the screen exactly as it
  // is, retries with a growing delay, and shows a small "reconnecting" note until one succeeds.
  // Each start of the console makes a new session token, so a tab left from before can never work
  // again. Say so across the page: its screen is old and its buttons do nothing.
  function sessionExpired() {
    document.getElementById("live-offline")?.remove();
    document.body.classList.add("session-unavailable");
    if (document.getElementById("session-expired")) return;
    const note = document.createElement("div");
    note.id = "session-expired";
    note.className = "session-expired";
    note.setAttribute("role", "alert");
    document.querySelector(".sidebar-foot .status-dot")?.classList.remove("on");
    note.textContent = !TOKEN ? UI.translate("Open the full address printed in the terminal, including #token=, to use the console.") : UI.translate("This tab no longer works: the console was restarted. What you see is old and its buttons do nothing. Use the tab the console just opened, or paste the address it printed in the terminal here.");
    document.body.appendChild(note);
  }

  // A local elapsed-time update cannot confirm that a failed request recovered.
  const offlinePolls = new Set();
  function setOffline(source, offline) {
    if (offline) offlinePolls.add(source);
    else offlinePolls.delete(source);
    let note = document.getElementById("live-offline");
    if (document.getElementById("session-expired")) return;
    if (!offlinePolls.size) { if (note) note.remove(); return; }
    if (note) return;
    note = document.createElement("div");
    note.id = "live-offline";
    note.className = "live-offline";
    note.setAttribute("role", "status");
    note.textContent = UI.translate("Reconnecting… the page below is the last saved state.");
    document.body.appendChild(note);
  }

  function livePoll(gen, tick, interval) {
    interval = interval || 2500;
    let delay = interval, failures = 0, timer = null, running = false, stopped = false;
    const schedule = () => {
      if (stopped || stale(gen)) return;
      timer = setTimeout(run, document.hidden ? Math.max(delay, 10000) : delay);
    };
    const run = async () => {
      if (stopped || stale(gen) || running) return;
      clearTimeout(timer);
      running = true;
      try {
        await tick();
        if (failures >= 2) setOffline(run, false);
        failures = 0;
        delay = interval;
      } catch (err) {
        failures += 1;
        delay = Math.min(30000, interval * 2 ** failures);
        if (!stopped && !stale(gen) && failures === 2) setOffline(run, true);
      }
      finally { running = false; schedule(); }
    };
    const onVisible = () => { if (!document.hidden && !running) { clearTimeout(timer); run(); } };
    document.addEventListener("visibilitychange", onVisible);
    trackTimer({ stop: () => { stopped = true; clearTimeout(timer); document.removeEventListener("visibilitychange", onVisible); setOffline(run, false); } });
    schedule();
    return { now: run };
  }

  // An action has already been written. Read its status without waiting on the
  // timeline, artifacts or phase history. Only the stop request is asynchronous.
  function watchExperience(gen, path, apply) {
    let timer, deadline;
    const watch = {epoch:0, active:false};
    const clear = () => {
      clearTimeout(timer);
      clearTimeout(deadline);
      watch.active = false;
      watch.epoch++;
    };
    const changed = ({detail}) => {
      const card = document.querySelector(".task-result-card.xp");
      if (stale(gen) || !card || card.dataset.run !== detail.run) return;
      clear();
      const epoch = watch.epoch;
      watch.active = true;
      const stop = detail.action === "stop";
      deadline = setTimeout(() => {
        clear();
        if (stop && !stale(gen)) window.cccExperience.slowStop(detail.run);
      }, 15000);
      const read = async () => {
        const fresh = await api(path, {timeout:2000}).catch(() => null);
        if (stale(gen) || epoch !== watch.epoch) return;
        if (fresh) {
          const report = apply(fresh);
          if (!stop || report?.id !== detail.run || report.status !== "running") {
            clear();
            return;
          }
        }
        timer = setTimeout(read, 1000);
      };
      read();
    };
    document.addEventListener("xp-refresh", changed);
    trackTimer({stop: () => { clear(); document.removeEventListener("xp-refresh", changed); }});
    return watch;
  }

  // Update the page that is on screen without touching what the person is doing in it.
  function morphContent(html) {
    const content = document.querySelector("#sheet .content");
    if (content) window.cccMorph.morph(content, html, UI.localize);
  }

  async function refreshConnectDot() {
    try { lastConnectStatus = await api("/connect/status"); }
    catch (e) { lastConnectStatus = null; }
    paintConnectDot();
  }
  function paintConnectDot() {
    const dot = document.getElementById("nav-connect-dot");
    if (!dot || !lastConnectStatus) return;
    dot.className = "dot" + (lastConnectStatus.state === "connected" ? " on" : lastConnectStatus.state === "error" ? " err" : "");
  }

  // The sidebar is built once and only its highlight changes when you move between pages, so
  // navigating never rebuilds the frame around the page.
  // This is a local acknowledgement of opening the link, not a GitHub account check.
  const supportKey = "ccc_github_support_opened";
  let supportOpened = false;
  try { supportOpened = localStorage.getItem(supportKey) === "1"; } catch {}

  let shellLocale = null;
  function ensureShell() {
    const r = parseRoute();
    if (!document.getElementById("sheet") || shellLocale !== UI.getLocale()) {
      shellLocale = UI.getLocale();
      const dotClass = "dot" + (lastConnectStatus && lastConnectStatus.state === "connected" ? " on" : lastConnectStatus && lastConnectStatus.state === "error" ? " err" : "");
      root.innerHTML = `
        <button type="button" class="skip-link" id="skip-link">Skip to content</button>
        <nav class="sidebar" aria-label="Main">
          <div class="brand"><img class="mark" src="memowagon.svg" alt="" width="34" height="34"><span>MemoWagon<small>CONTROL CENTER <span id="app-version" data-no-i18n>${appVersion ? `· v${esc(appVersion)}` : ""}</span></small></span></div>
          <button class="btn small" type="button" id="nav-toggle" aria-expanded="false">☰ <span>Menu</span></button>
          <a class="nav-item" data-nav="chat" href="#/chat">${ICON.chat}Chat</a>
          <a class="nav-item" data-nav="tasks" href="#/tasks">${ICON.tasks}Tasks<span id="nav-needs-badge" class="nav-badge" hidden></span></a>
          <a class="nav-item" data-nav="projects" href="#/">${ICON.projects}Projects</a>
          <a class="nav-item" data-nav="skills" href="#/skills">${ICON.skills}Skills &amp; MCP</a>
          <a class="nav-item" data-nav="settings" href="#/settings">${ICON.settings}Settings<span id="nav-connect-dot" class="${dotClass}"></span></a>
          <div class="sidebar-spacer"></div>
          <button type="button" id="app-update" class="update-pill"${updatePill() ? "" : " hidden"} data-no-i18n>${esc(updatePill())}</button>
          <div class="sidebar-tools">
          <a class="nav-item github-support" id="github-support" href="https://github.com/bruce601080102/MemoWagon"
             target="_blank" rel="noopener noreferrer" title="Open the project and docs in a new tab. Star MemoWagon on GitHub if you find it useful.">
            <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m12 2 3.1 6.4 7 1-5.1 5 1.2 7-6.2-3.3-6.2 3.3 1.2-7-5.1-5 7-1Z"/></svg>
            <span><strong>Star on GitHub</strong><small>Project &amp; documentation</small></span>
            <svg class="icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 12 12 4M5 4h7v7"/></svg>
          </a>
          <button type="button" id="take-picture" class="nav-item" title="Take a picture of this page" aria-label="Take a picture of this page"><svg class="icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M2 5.2h2.6l1-1.7h4.8l1 1.7H14v7.3H2z"/><circle cx="8" cy="8.7" r="2.2"/></svg><span>Take a picture of this page</span></button>
          <button type="button" id="theme-toggle" class="nav-item" aria-pressed="${currentTheme() === "dark"}" aria-label="Toggle dark mode">${currentTheme() === "dark" ? ICON.moon : ICON.sun}<span>${currentTheme() === "dark" ? "Dark mode" : "Light mode"}</span><span class="dot${currentTheme() === "dark" ? " on" : ""}"></span></button>
          </div>
          <div class="sidebar-locale"><span>Interface language</span><select id="ui-locale" aria-label="Interface language"><option value="zh-TW">繁體中文</option><option value="en">English</option></select></div>
          <div class="sidebar-foot">LOCAL CONSOLE <span class="status-dot on"></span></div>
        </nav>
        <div class="frame"><main class="sheet" id="sheet" tabindex="-1"><div class="content"></div></main></div>
        <footer id="agent-meter" data-no-i18n></footer>
      `;
      window.cccMeter?.dispose();
      const meter = document.getElementById("agent-meter");
      new ResizeObserver(() => {
        document.documentElement.style.setProperty("--meter-height", meter.offsetHeight + "px");
      }).observe(meter);
      window.cccMeter = window.cccUsage(esc, UI).meter(meter, api);
      document.getElementById("skip-link").addEventListener("click", () => document.getElementById("sheet").focus());
      const localeSelect = document.getElementById("ui-locale");
      localeSelect.value = UI.getLocale();
      localeSelect.addEventListener("change", () => {
        UI.setLocale(localeSelect.value);
        rememberConsoleLanguage();
        closeModal();
        route();
      });
      document.getElementById("take-picture").addEventListener("click", () => takePicture());
      const support = document.getElementById("github-support");
      support.classList.toggle("is-opened", supportOpened);
      support.addEventListener("click", () => {
        supportOpened = true;
        support.classList.add("is-opened");
        try { localStorage.setItem(supportKey, "1"); } catch {}
      });
      const toggle = document.getElementById("nav-toggle");
      const sidebar = toggle.closest("nav");
      const menu = open => {
        sidebar.classList.toggle("expanded", open);
        toggle.setAttribute("aria-expanded", String(open));
      };
      toggle.onclick = () => menu(!sidebar.classList.contains("expanded"));
      sidebar.addEventListener("keydown", e => {
        if (e.key === "Escape") { menu(false); toggle.focus(); }
      });
      sidebar.addEventListener("click", e => { if (e.target.closest("[data-nav]")) menu(false); });
      const themeToggle = document.getElementById("theme-toggle");
      themeToggle.title = UI.translate(currentTheme() === "dark" ? "Dark mode" : "Light mode");
      themeToggle.addEventListener("click", () => {
        const next = currentTheme() === "dark" ? "light" : "dark";
        setTheme(next);
        themeToggle.title = UI.translate(next === "dark" ? "Dark mode" : "Light mode");
        themeToggle.setAttribute("aria-pressed", String(next === "dark"));
        themeToggle.innerHTML = `${next === "dark" ? ICON.moon : ICON.sun}<span>${UI.translate(next === "dark" ? "Dark mode" : "Light mode")}</span><span class="dot${next === "dark" ? " on" : ""}"></span>`;
      });
      UI.localize(root);
    }
    const active = r.view === "chat" || r.view === "chat-home" ? "chat" : r.view === "settings" ? "settings" : r.view === "skills" ? "skills" : ["projects", "overview", "memory"].includes(r.view) ? "projects" : "tasks";
    root.querySelectorAll(".sidebar .nav-item[data-nav]").forEach((item) => {
      const current = item.dataset.nav === active;
      item.classList.toggle("active", current);
      if (current) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    });
    const activeNav = root.querySelector(".sidebar .nav-item.active");
    if (routeKey(r) !== lastRouteKey) {
      root.querySelector(".sidebar").classList.remove("expanded");
      document.getElementById("nav-toggle").setAttribute("aria-expanded", "false");
    }
    if (activeNav && activeNav.offsetWidth && activeNav.scrollIntoView) activeNav.scrollIntoView({ block: "nearest", inline: "center" });
  }

  // The page as it is on screen: what was opened, typed or chosen is in the elements, not in their first markup.
  function snapshot() {
    const copy = document.documentElement.cloneNode(true);
    const live = document.querySelectorAll("input, textarea, select");
    copy.querySelectorAll("input, textarea, select").forEach((field, index) => {
      const from = live[index];
      if (field.tagName === "TEXTAREA") field.textContent = from.value;
      else if (field.tagName === "SELECT") [...field.options].forEach((option, n) => option.toggleAttribute("selected", Boolean(from.options[n]?.selected)));
      // a key or password never goes into a picture
      else if (field.type === "password" || field.matches(".secret-text, [data-1p-ignore]")) field.removeAttribute("value");
      else { field.setAttribute("value", from.value); field.toggleAttribute("checked", from.checked); }
    });
    copy.querySelectorAll("script, #modal-overlay, .toast").forEach((element) => element.remove());
    return "<!doctype html>" + copy.outerHTML;
  }

  // A picture of the page on screen, taken by MemoWagon itself and saved into the project.
  function takePicture() {
    // taken now, before the dialog covers anything
    const page = { html: snapshot(), width: Math.min(3000, Math.max(320, window.innerWidth)), height: document.documentElement.scrollHeight };
    const here = parseRoute();
    const project = here.project || rememberedProject();
    if (!project) { toast("Open a project first; the picture is saved into it.", true); return; }
    const where = location.hash.replace(/^#/, "").split("?")[0] || "/";
    showModal({
      title: "Take a picture of this page",
      body: "The whole page is pictured as you see it now, open sections included, and saved into the project. It shows real project data: look at the picture before you publish it.",
      fields: [
        { label: "File name in the project (leave empty to name it automatically)", placeholder: "docs/assets/screenshots/…" },
      ],
      confirmLabel: "Take the picture", pendingLabel: "Taking the picture…",
      onSubmit: ([path]) => api(`/projects/${encodeURIComponent(project)}/screenshot`, { method: "POST", body: { route: where, language: UI.getLocale() === "en" ? "en" : "zh-TW", path: path.trim(), ...page } }),
      onSuccess: (saved) => showPicture(project, saved),
    });
  }

  // The picture itself, with the two ways to get hold of it: nobody has to know the folder.
  function showPicture(project, saved) {
    closeModal();
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    const name = saved.path.split("/").pop();
    overlay.innerHTML = `
      <div class="modal modal-wide" role="dialog" aria-modal="true">
        <h2>${esc("The picture is ready")}</h2>
        <div class="shot-view"><img class="shot-preview" src="${esc(saved.image)}" alt="" /></div>
        <p class="hint mono" data-no-i18n>${esc(saved.full_path)}</p>
        <div class="actions">
          <button class="btn" id="shot-close" type="button">${esc("Close")}</button>
          <a class="btn" href="${esc(saved.image)}" download="${esc(name)}">${esc("Download a copy")}</a>
          <button class="btn primary" id="shot-show" type="button">${esc("Show in folder")}</button>
        </div>
      </div>`;
    mountModal(overlay);
    UI.localize(overlay);
    overlay.addEventListener("click", (e) => { if (e.target === overlay) closeModal(); });
    overlay.querySelector("#shot-close").addEventListener("click", closeModal);
    overlay.querySelector("#shot-show").addEventListener("click", () => api(
      `/projects/${encodeURIComponent(project)}/screenshot/show`, { method: "POST", body: { path: saved.path } })
      .catch((err) => toast(err.message, true)));
  }

  let lastRouteKey = "";
  const isLoading = (html) => html.includes("loading-skeleton");
  function layout(contentHtml, opts) {
    opts = opts || {};
    const r = parseRoute();
    if (r.project) rememberProject(r.project);
    const key = routeKey(r);
    stopPolling();
    ensureShell();
    livePoll(renderGen, window.cccMeter.refresh, 60000);
    const sheet = document.getElementById("sheet");
    const content = sheet.querySelector(".content");
    const showingThisPage = content.dataset.route === key && !content.querySelector(".loading-skeleton");
    // A page that is already on screen is not blanked out while it fetches again.
    if (isLoading(contentHtml) && showingThisPage) return;
    const keep = key === lastRouteKey ? sheet.scrollTop : 0;
    content.className = "content" + (opts.narrow ? " narrow" : "") + (opts.contentClass ? " " + opts.contentClass : "");
    content.dataset.route = key;
    content.innerHTML = contentHtml;
    UI.localize(content);
    sheet.scrollTop = keep;
    lastRouteKey = key;
  }

  function errorView(err) {
    if (err.status === 401) {
      layout("");
      sessionExpired();
      document.querySelector(".sidebar-foot .status-dot")?.classList.remove("on");
      return;
    }
    layout(`<div class="empty">${esc(UI.error(err.message, err.status))}</div>`);
  }

  function accessPill(access) {
    if (access.mode === "read-write") return `<span class="pill positive">${UI.translate("read-write")}</span>`;
    return `<span class="pill neutral">${UI.translate("read-only")}</span>`;
  }

  const TERMINAL_STATES = new Set(["COMPLETED", "CANCELLED", "REJECTED"]);
  const REMOVABLE_STATES = new Set([...TERMINAL_STATES, "FAILED"]);
  // Delete a whole piece of work (a goal) that is not working. Its history stays for audit.
  // `active`: the work is not finished, so deleting it stops it first, and the dialog says so.
  function confirmDeleteGoal(projectId, goalId, title, onDone, active) {
    const gone = UI.translate("The work disappears from this console, with the tasks of its steps. Its history is kept for audit and the ID is not reused. Files already changed in the project are not touched.");
    showModal({
      title: "Delete this work?",
      body: `${title}\n${active ? `${UI.translate("This is not finished yet. It is stopped for good first, then deleted.")}\n` : ""}${gone}`,
      confirmLabel: active ? "Stop and delete" : "Delete work", danger: true, pendingLabel: "Deleting…",
      onSubmit: async () => {
        await api(`/projects/${encodeURIComponent(projectId)}/goals/${encodeURIComponent(goalId)}/delete`, { method: "POST", body: { stop: Boolean(active) } });
        toast("Work deleted.");
        onDone();
      },
    });
  }
  function confirmDeleteTask(projectId, taskId, onDone, active) {
    const gone = UI.translate("The task disappears from this console. Its history is kept for audit and the ID is not reused. Files already changed in the project are not touched.");
    showModal({
      title: "Delete this task?",
      body: `${taskId}\n${active ? `${UI.translate("This is not finished yet. It is stopped for good first, then deleted.")}\n` : ""}${gone}`,
      confirmLabel: active ? "Stop and delete" : "Delete task", danger: true, pendingLabel: "Deleting…",
      onSubmit: async () => {
        await api(`/projects/${encodeURIComponent(projectId)}/tasks/${encodeURIComponent(taskId)}/delete`, { method: "POST", body: { stop: Boolean(active) } });
        toast("Task deleted.");
        onDone();
      },
    });
  }
  const WAITING_LABELS = {
    DISPATCH_RETRY_NEEDED: "Dispatch needs retry",
    PM_FLOW_DECISION: "Gate decision needed",
    CHATGPT_HANDOFF_PENDING: "ChatGPT handoff pending",
    PM_REFINEMENT: "Context review needed",
    USER_APPROVAL: "Approval needed",
    PM_DECISION: "Decision needed",
    BLOCKED: "Worker blocked",
    FAILED: "Execution failed",
    AGENT_RUNNING: "Agent running",
  };

  function childPath(parent, name) {
    const sep = parent.includes("\\") && !parent.includes("/") ? "\\" : "/";
    return parent.replace(/[\\/]$/, "") + sep + name;
  }

  // Both dialogs navigate the host's folders. A slow reply must not replace a newer choice.
  function folderBrowser(overlay, onFolder, onScript) {
    const list = overlay.querySelector("#folder-list");
    const input = overlay.querySelector("#folder-path");
    const submit = overlay.querySelector("#modal-confirm");
    let request = 0;
    async function browse(path, recent = false) {
      const number = ++request;
      submit.disabled = true;
      list.setAttribute("aria-busy", "true");
      try {
        const data = await api("/browse?path=" + encodeURIComponent(path) + (recent ? "&recent=1" : "") + (onScript ? "&python=1" : ""));
        if (number !== request || !overlay.isConnected) return;
        input.value = data.path;
        list.dataset.path = data.path;
        list.dataset.parent = data.parent || "";
        onFolder?.(data, recent);
        const dirs = data.directories.filter(name => onScript || !name.startsWith('.')).map((name) =>
          `<button class="folder-row" type="button" data-dir="${esc(name)}" data-no-i18n>${esc(name)}/</button>`).join("");
        list.innerHTML = (data.parent ? `<button class="folder-row" type="button" data-dir="..">${esc(UI.translate(".. (parent)"))}</button>` : "") + dirs;
        if (onScript) {
          const drives = overlay.querySelector("#hook-drives");
          drives.replaceChildren();
          for (const drive of data.drives) {
            const button = document.createElement("button");
            button.className = "btn small"; button.textContent = drive;
            button.onclick = () => browse(drive);
            drives.append(button);
          }
          for (const name of data.scripts) {
            const file = document.createElement("button");
            file.className = "folder-row assistant-link"; file.textContent = name;
            file.onclick = () => { if (!list.hasAttribute("aria-busy")) onScript(childPath(data.path, name)); };
            list.append(file);
          }
        }
        list.scrollTop = 0;
        submit.disabled = Boolean(overlay.querySelector('[aria-invalid="true"]'));
      } catch (err) {
        if (number !== request || !overlay.isConnected) return;
        if (recent) return browse("", false);
        toast(UI.translate("Cannot open this folder. Choose another location.") + " " + err.message, true);
      } finally {
        if (number === request) list.removeAttribute("aria-busy");
      }
    }
    list.onclick = (event) => {
      const row = event.target.closest("[data-dir]");
      if (row && !list.hasAttribute("aria-busy")) browse(row.dataset.dir === ".." ? list.dataset.parent : childPath(list.dataset.path, row.dataset.dir));
    };
    input.oninput = () => { request++; submit.disabled = true; list.removeAttribute("aria-busy"); };
    input.onchange = () => browse(input.value.trim());
    input.onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); browse(input.value.trim()); } };
    browse("", !onScript);
  }

  function pickKnowledgeFile(onPick) {
    closeModal();
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    overlay.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="pick-title">
      <h2 id="pick-title">${esc(UI.translate("Choose a Python file"))}</h2>
      <p class="body">${esc(UI.translate("Open the folder you unzipped and choose the .py file. Selecting it will not run it."))}</p>
      <div id="hook-drives" class="assistant-row"></div>
      <div class="field"><label for="folder-path">${esc(UI.translate("Folder"))}</label><input id="folder-path" type="text"></div>
      <div class="folder-list" id="folder-list"></div>
      <div class="actions"><button class="btn" id="modal-cancel">${esc(UI.translate("Cancel"))}</button>
      <button hidden id="modal-confirm"></button></div></div>`;
    mountModal(overlay);
    overlay.querySelector("#modal-cancel").onclick = closeModal;
    folderBrowser(overlay, null, file => { closeModal(); onPick(file); });
  }

  const validProjectId = value => /^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(value);

  function openAddProjectModal() {
    closeModal();
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    overlay.innerHTML = `
      <div class="modal" style="width:560px" role="dialog" aria-modal="true">
        <h2>Add an existing folder</h2>
        <div class="body">Register a folder that already exists as a memowagon project. This never creates or modifies any file in it unless you also enable write below.</div>
        <div class="field">
          <label for="folder-path">Folder</label>
          <input type="text" id="folder-path" />
        </div>
        <div class="folder-list" id="folder-list"></div>
        <div class="field" style="margin-top:16px">
          <label for="add-id">Project ID (optional)</label>
          <input type="text" id="add-id" placeholder="derived from folder name" aria-describedby="add-id-hint" />
          <div class="hint invalid-id" id="add-id-hint" hidden>Use English letters, numbers, - or _. Start with a letter or number. Up to 80 characters, e.g. my-site.</div>
        </div>
        <div class="field">
          <div class="checkbox-row">
            <input type="checkbox" id="add-write" />
            <label for="add-write" style="margin:0">Also enable continuous write authorization now</label>
          </div>
          <div class="hint" id="add-write-hint" style="display:none">
            MemoWagon will be able to write files inside this folder and run its configured test
            command automatically before each review round. Dependency installation can run
            package scripts, which are inside this same boundary.
          </div>
        </div>
        <div class="actions">
          <button class="btn" id="modal-cancel" type="button">Cancel</button>
          <button class="btn primary" id="modal-confirm" type="button">Add project</button>
        </div>
      </div>
    `;
    mountModal(overlay);
    UI.localize(overlay);
    overlay.addEventListener("click", (e) => { if (e.target === overlay) closeModal(); });
    document.getElementById("modal-cancel").addEventListener("click", closeModal);
    document.getElementById("add-write").addEventListener("change", (e) => {
      document.getElementById("add-write-hint").style.display = e.target.checked ? "block" : "none";
    });
    const optionalId = overlay.querySelector("#add-id");
    optionalId.oninput = () => {
      const invalid = !!optionalId.value && !validProjectId(optionalId.value);
      optionalId.setAttribute("aria-invalid", String(invalid));
      overlay.querySelector("#add-id-hint").hidden = !invalid;
      const list = overlay.querySelector("#folder-list");
      const button = overlay.querySelector("#modal-confirm");
      button.disabled = button.hasAttribute("aria-busy") || invalid || list.hasAttribute("aria-busy") ||
        overlay.querySelector("#folder-path").value !== list.dataset.path;
    };
    folderBrowser(overlay);
    document.getElementById("modal-confirm").addEventListener("click", async () => {
      const confirm = document.getElementById("modal-confirm");
      if (confirm.disabled) return;
      const path = document.getElementById("folder-path").value;
      const id = document.getElementById("add-id").value || undefined;
      const wantWrite = document.getElementById("add-write").checked;
      confirm.disabled = true;
      confirm.setAttribute("aria-busy", "true");
      try {
        const added = await api("/projects/add", { method: "POST", body: { path, id } });
        closeModal();
        if (!wantWrite) {
          toast(UI.translate("Added {project}").replace("{project}", added.id));
          navTo(`/p/${encodeURIComponent(added.id)}/overview`);
          return;
        }
        promptAuthorize(added.id, () => navTo(`/p/${encodeURIComponent(added.id)}/overview`));
      } catch (err) { toast(err.message, true); }
      finally {
        confirm.disabled = false;
        confirm.removeAttribute("aria-busy");
      }
    });
  }

  function openCreateProjectModal() {
    const overlay = showModal({
      title: "Create a new project",
      body: "Creates an empty folder and saves its starting point. Existing folders are never overwritten.",
      fields: [
        { label: "Project ID", placeholder: "my-site", hint: "Use English letters, numbers, - or _. Start with a letter or number. Up to 80 characters, e.g. my-site." },
        { label: "New project folder" },
        { type: "checkbox", checked: true, label: "Allow AI to edit files in this new folder", hint: "You can turn this off on the project page." },
      ],
      confirmLabel: "Create",
      pendingLabel: "Checking AI sign-in and creating the project…",
      onSubmit: async ([id, path, write]) => {
        if (!validProjectId(id)) throw new Error("Identifier must contain only letters, digits, underscore or hyphen");
        const created = await api("/projects/create", { method: "POST", body: {
          id, path: path || undefined, auto_team: true, enable_write: write, confirm: write ? id : ""
        } });
        toast(UI.translate("Created {project}").replace("{project}", created.id));
        navTo(`/p/${encodeURIComponent(created.id)}/overview`);
      },
    });
    const id = overlay.querySelector("#mf-0");
    const hint = id.parentElement.querySelector(".hint");
    const target = overlay.querySelector("#mf-1");
    const panel = document.createElement("div");
    panel.className = "field project-parent";
    panel.innerHTML = `
      <label for="folder-path">Choose a parent folder</label>
      <input type="text" id="folder-path" autocomplete="off" />
      <div class="folder-list" id="folder-list"></div>
      <div class="hint">Choose where to put the project. Its ID becomes the new folder name.</div>
      <button type="button" class="btn small ghost" id="default-folder">Use the default projects folder</button>`;
    target.closest(".field").before(panel);
    UI.localize(panel);
    let parent = "";
    function preview() {
      if (parent) target.value = validProjectId(id.value) ? childPath(parent, id.value) : parent;
      target.scrollLeft = target.scrollWidth;
    }
    const submit = overlay.querySelector("#modal-confirm");
    const reset = panel.querySelector("#default-folder");
    let defaultParent = "";
    const choose = path => {
      parent = path;
      reset.hidden = parent === defaultParent;
      preview();
    };
    const browserPath = panel.querySelector("#folder-path");
    const list = panel.querySelector("#folder-list");
    id.oninput = () => {
      const invalid = !validProjectId(id.value);
      id.setAttribute("aria-invalid", String(invalid));
      hint.classList.toggle("invalid-id", invalid && !!id.value);
      submit.disabled = submit.hasAttribute("aria-busy") || invalid || !list.dataset.path ||
        list.hasAttribute("aria-busy") || browserPath.value !== list.dataset.path;
      preview();
    };
    id.oninput();
    target.oninput = () => { parent = ""; reset.hidden = false; };
    reset.onclick = () => choose(defaultParent);
    folderBrowser(overlay, (data, recent) => {
      if (recent) defaultParent = data.default_parent;
      choose(recent && !data.remembered ? defaultParent : data.path);
    });
  }

  function openImportProjectModal() {
    closeModal();
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    overlay.innerHTML = `
      <div class="modal" role="dialog" aria-modal="true">
        <h2>Import project backup</h2>
        <div class="body">Choose your own backup and the matching project folder, including nested repositories. History, chats and security exceptions will be restored. Source code is separate. Write access starts off.</div>
        <div class="field"><label for="import-file">Backup file</label><input id="import-file" type="file" accept=".json,application/json" /></div>
        <div class="field"><label for="folder-path">Project folder on this computer</label><input id="folder-path" type="text" placeholder="/path/to/existing/project" autocomplete="off" /><div class="folder-list" id="folder-list"></div></div>
        <div class="actions"><button class="btn" id="modal-cancel" type="button">Cancel</button><button class="btn primary" id="modal-confirm" type="button">Import project</button></div>
      </div>`;
    mountModal(overlay);
    UI.localize(overlay);
    folderBrowser(overlay, (data, recent) => {
      if (recent) overlay.querySelector("#folder-path").value = "";
    });
    overlay.addEventListener("click", (event) => { if (event.target === overlay) closeModal(); });
    document.getElementById("modal-cancel").addEventListener("click", closeModal);
    document.getElementById("modal-confirm").addEventListener("click", async () => {
      const button = document.getElementById("modal-confirm");
      const file = document.getElementById("import-file").files[0];
      const path = document.getElementById("folder-path").value.trim();
      if (!file || !path) { toast("Choose a backup file and project folder.", true); return; }
      button.disabled = true;
      button.textContent = UI.translate("Restoring project history…");
      overlay.querySelector("#folder-path").disabled = true;
      overlay.querySelector("#folder-list").inert = true;
      try {
        const response = await fetch(`/api/projects/import?path=${encodeURIComponent(path)}`, {
          method: "POST", headers: { "X-CCC-UI-Token": TOKEN, "Content-Type": "application/json" },
          body: file,
        });
        const result = await response.json();
        if (!response.ok) throw new Error(UI.error(result.error || "Import failed"));
        closeModal();
        if (result.custom_roles_pending) {
          toast("Project backup imported. Write access is off. Imported roles wait for your review in Role Studio.");
          navTo(`/p/${encodeURIComponent(result.project_id)}/overview`);
        } else {
          toast("Project backup imported. Write access is off.");
          navTo(`/p/${encodeURIComponent(result.project_id)}/overview`);
        }
      } catch (error) { toast(error.message, true); }
      finally {
        button.disabled = false;
        button.textContent = UI.translate("Import project");
        overlay.querySelector("#folder-path").disabled = false;
        overlay.querySelector("#folder-list").inert = false;
      }
    });
  }

  async function downloadProjectBackup(id) {
    const response = await fetch(`/api/projects/${encodeURIComponent(id)}/export`, {
      headers: { "X-CCC-UI-Token": TOKEN },
    });
    if (!response.ok) {
      const result = await response.json();
      throw new Error(result.error || "Export failed");
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `memowagon-${id}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function promptAuthorize(projectId, onDone, description) {
    api(`/projects/${encodeURIComponent(projectId)}/authorize-preview`).then((preview) => {
      confirmTextModal({
        title: "Enable continuous write",
        description: description || "AI can edit files in this folder. You can review and restore changes recorded by MemoWagon. Local tools may have wider access, so keep passwords out of the project. Turn off writing on the project page at any time.",
        details: preview.description,
        challenge: preview.challenge,
        confirmLabel: "Enable write",
        onConfirm: async (typed) => {
          await api(`/projects/${encodeURIComponent(projectId)}/authorize`, { method: "POST", body: { confirm: typed } });
          toast("Write authorization enabled.");
          if (onDone) onDone();
        },
      });
    }).catch((err) => toast(err.message, true));
  }

  // Who is speaking: every role has an avatar (icon + colour) and a display name that
  // defaults to its abbreviation and can be renamed in Settings.
  const ROLE_AVATARS = {
    PM: ["pm", '<path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/>'],
    SA: ["sa", '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>'],
    SD: ["sd", '<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>'],
    RD: ["rd", '<path d="m8 7-5 5 5 5"/><path d="m16 7 5 5-5 5"/><path d="m14 4-4 16"/>'],
    "SD/RD": ["rd", '<path d="m8 7-5 5 5 5"/><path d="m16 7 5 5-5 5"/><path d="m14 4-4 16"/>'],
    REVIEW: ["cr", '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'],
    SR: ["sr", '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="m9 14 2 2 4-4"/>'],
    AR: ["ar", '<circle cx="12" cy="12" r="9"/><path d="M12 3v4M12 17v4M3 12h4M17 12h4"/>'],
    SEC: ["sec", '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'],
    SW: ["sw", '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>'],
    PA: ["pa", ""], RS: ["rs", ""], AN: ["an", ""], PL: ["pl", ""], CS: ["cs", ""], WR: ["wr", ""], ED: ["ed", ""], VC: ["vc", ""], RV: ["rv", ""],
    QA: ["qa", '<path d="m9 11 3 3 8-8"/><path d="M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h9"/>'],
    USER: ["user", '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>'],
  };
  const ROLE_ABBREVIATIONS = { REVIEW: "CR" };
  // The names the team card uses, so a step on the task page is called what the person set up.
  const ROLE_TITLES = {
    SA: "Analyst", SD: "Designer", RD: "Developer", "SD/RD": "Designer and developer in one step",
    REVIEW: "Code reviewer", SR: "Specification reviewer", AR: "Adversarial reviewer",
    SEC: "Security reviewer", QA: "Tester", SW: "Specification writer", PA: "Personal assistant",
    RS: "Researcher", AN: "Data analyst", PL: "Planner", CS: "Consultant", WR: "Writer", ED: "Editor",
    VC: "Fact checker", RV: "Reviewer",
  };
  // Everyday roles are shown by what they do, not by an abbreviation.
  const ROLE_FRIENDLY = { PA: "Personal assistant", RS: "Researcher", AN: "Analyst", PL: "Planner", CS: "Consultant", WR: "Writer", ED: "Editor", VC: "Fact checker", RV: "Reviewer", AR: "Strict reviewer" };
  const EVERYDAY_ROLES = ["PA", "RS", "AN", "PL", "CS", "WR", "ED", "VC", "RV"];
  let activeRoleNames = {};
  // The project's own roles, by id (u-…). A step of a workflow, a chat speaker or an evaluation is
  // named by this id when it is one of them; everything below falls back to the built-in role.
  let customRoleMap = {};
  const isCustomRole = (role) => typeof role === "string" && /^u-[a-z0-9]/.test(role);
  const baseOfRole = (role) => (customRoleMap[role] ? customRoleMap[role].base_role : role);
  const roleTitle = (role) => customRoleMap[role]?.name || activeRoleNames[role] || (ROLE_TITLES[role] ? UI.translate(ROLE_TITLES[role]) : roleName(role));
  const roleName = (role) => customRoleMap[role]?.name || activeRoleNames[role] || (ROLE_FRIENDLY[role] ? UI.translate(ROLE_FRIENDLY[role]) : ROLE_ABBREVIATIONS[role] || role);
  const roleAvatarTone = (role) => (ROLE_AVATARS[baseOfRole(role)] || ROLE_AVATARS.SA)[0];
  // Replace the registry of the project's custom roles; their declared abilities join the chart maths.
  function setCustomRoles(list) {
    customRoleMap = {};
    for (const role of list || []) customRoleMap[role.id] = role;
  }
  // A history entry carries the role's name as it was then; remember it if the role is gone.
  function rememberEventRole(event) {
    if (event.role_ref && !customRoleMap[event.role_ref]) {
      customRoleMap[event.role_ref] = { id: event.role_ref, name: event.role_name || event.role_ref, base_role: event.role, avatar: event.role_avatar || null, status: "unknown" };
    }
  }
  // Every role is a small pixel character: a chubby chibi base with its own hair, outfit and
  // accessory (PM crown, SA detective hat, SD beret, RD headphones, CR angel, SR monk,
  // AR devil, SEC knight, QA tester). "." keeps the base pixel, anything else replaces it.
  const SPRITE_BASE = [
    "..............",
    "..............",
    "...oooooooo...",
    "..ohhhhhhhho..",
    ".ohhhhhhhhhho.",
    ".ohhsssssshho.",
    ".osseWsseWsso.",
    ".osseesseesso.",
    ".oscssmmsscso.",
    "..osssssssso..",
    "...oooooooo...",
    "..obbbbbbbbo..",
    "..obbbbbbbbo..",
    "...oooooooo...",
  ];
  const SPRITE_COLORS = { o: "var(--sprite-outline, #2d2a32)", s: "#ffd9b8", e: "#2a2233", W: "#ffffff", c: "#ff9aa8", m: "#c0504d", y: "#ffcf3a", a: "#bfe3ff", r: "#e5484d", x: "#9aa7b5", g: "#4ca85a", k: "#2b3042", p: "#d36bb8", b: "var(--av)" };
  const BLOB_BODY = [[10, ".obbbbbWbbbbo."], [11, ".obbWbWbbbbbo."], [12, ".obbbWbbbbbbo."], [13, "..oooooooooo.."]];
  const SPRITES = {
    person: { hair: "#5a3b1e", edits: [] },
    boss: { hair: "#4a3a2a", edits: [[0, "....y.yy.y...."], [1, "....yyyyyy...."], [11, "......rr......"], [12, "......rr......"]] },
    detective: { hair: "#6b4423", edits: [[1, "....kkkkkk...."], [2, "...kkrrrrkk..."], [3, ".kkkkkkkkkkkk."], [10, "...........ooo"], [11, "...........oWo"], [12, "...........ooo"], [13, ".............k"]] },
    designer: { hair: "#d36bb8", edits: [[0, ".......p......"], [1, "....pppppp...."], [2, "...pppppppp..."]] },
    dev: { hair: "#2f3b52", edits: [[2, "...kkkkkkkk..."], [3, "..k........k.."], [4, ".k..........k."], [5, "kk..........kk"], [6, "kk..........kk"], [7, "kk..........kk"]] },
    angel: { hair: "#ffe08a", body: "#ffffff", edits: [[0, "....yyyyyy...."], [1, "...y......y..."], [8, "a............a"], [9, "aa..........aa"], [10, "aaa........aaa"], [11, "aa..........aa"]] },
    monk: { hair: "#2b2b3a", body: "#f0b429", edits: [[0, "......kk......"], [1, ".....kkkk....."], [5, "......rr......"], [6, "..ssssssssss.."], [7, "s............s"], [8, "s............s"], [9, "s............s"]] },
    devil: { hair: "#5b2a86", edits: [[0, ".rr........rr."], [1, "..r........r.."], [5, "....kk..kk...."], [9, "......WW......"], [11, ".............r"], [12, "............rr"]] },
    knight: { hair: "#9aa7b5", edits: [[0, "......rr......"], [1, ".....rrrr....."], [2, "...xxxxxxxx..."], [3, "..xxxxxxxxxx.."], [4, ".xxxxxxxxxxxx."], [5, "..xx......xx.."], [10, "...........xxx"], [11, "...........xyx"], [12, "...........xxx"]] },
    tester: { hair: "#3f8f4a", edits: BLOB_BODY },
    cat: { hair: "#f0a04b", skin: "#f7c27a", edits: [[1, "..hh......hh.."], [2, "..hhh....hhh.."], [7, "k............k"], [9, "k............k"], [8, "kk..........kk"]] },
    robot: { hair: "#6b7a8a", skin: "#c9d3dc", edits: [[0, ".......r......"], [1, ".......k......"], [6, "x............x"], [7, "x............x"]] },
    bear: { hair: "#8b5a2b", skin: "#c8955c", edits: [[1, "..hh......hh.."], [2, "..hh......hh.."], [8, ".....WmmW....."]] },
    frog: { hair: "#5fb85a", skin: "#8ee07d", edits: [[1, "..WW......WW.."], [2, "..WeW....WeW.."], [8, "....mmmmmm...."]] },
    assistant: { hair: "#3b2f2f", edits: [[11, ".....rWWr....."]] },
    researcher: { hair: "#8a4b2a", body: "#f4f4f4", edits: [[10, "...........aaa"], [11, "...........aga"], [12, "...........aaa"]] },
    analyst: { hair: "#3a3a4a", edits: [[5, "...kkkk.kkkk.."], [10, ".............y"], [11, "............yy"], [12, "...........yyy"]] },
    planner: { hair: "#a0522d", edits: [[10, "...........WWW"], [11, "...........WkW"], [12, "...........WWW"]] },
    consultant: { hair: "#9aa0a6", body: "#3b4252", edits: [[11, "......WW......"], [12, "......rr......"]] },
    author: { hair: "#7a4a21", edits: [[7, "h............h"], [8, "h............h"], [9, "h............h"], [10, ".............W"], [11, "............W."], [12, "...........y.."]] },
    editor: { hair: "#444444", edits: [[4, ".gggggggggggg."], [10, ".............r"], [11, "............r."]] },
    checker: { hair: "#3a2a1a", edits: [[1, "....kkkkkk...."], [2, "...kkkyykkk..."], [3, ".kkkkkkkkkkkk."], [10, "...........ggg"], [11, "...........gWg"], [12, "...........ggg"], [13, ".............k"]] },
    reviewer: { hair: "#e8e8e8", edits: [[1, "....WWWWWW...."], [2, "..WWWWWWWWWW.."], [5, "W............W"], [6, "W............W"], [7, "W............W"], [10, "...........rrr"], [11, "...........rWr"], [12, "...........rrr"]] },
    writer: { hair: "#4a3a2a", edits: [[0, ".kkkkkkkkkkkk."], [1, "...kkkkkkkk.y."], [2, "............y."], [10, ".............y"], [11, "............y."], [12, "...........y.."]] },
  };
  const DEFAULT_AVATAR = { USER: "person", PM: "boss", SA: "detective", SD: "designer", RD: "dev", "SD/RD": "dev", REVIEW: "angel", SR: "monk", AR: "devil", SEC: "knight", QA: "tester", SW: "writer", PA: "assistant", RS: "researcher", AN: "analyst", PL: "planner", CS: "consultant", WR: "author", ED: "editor", VC: "checker", RV: "reviewer" };
  const AVATAR_ORDER = ["boss", "detective", "designer", "dev", "angel", "monk", "devil", "knight", "tester", "person", "cat", "robot", "bear", "frog", "writer", "assistant", "researcher", "analyst", "planner", "consultant", "author", "editor", "checker", "reviewer"];
  let activeRoleAvatars = {};
  let activeTouchesCode = true;
  const spriteCache = {};
  const roleAvatarIcon = (role) => spriteFor(customRoleMap[role]?.avatar || (isCustomRole(role) ? DEFAULT_AVATAR[baseOfRole(role)] : activeRoleAvatars[role] || DEFAULT_AVATAR[role]) || "person");
  const spriteFor = (id) => {
    if (spriteCache[id]) return spriteCache[id];
    const sprite = SPRITES[id] || SPRITES.person;
    const grid = SPRITE_BASE.map((row) => row.split(""));
    for (const [y, text] of sprite.edits) [...text].forEach((char, x) => { if (char !== ".") grid[y][x] = char; });
    const fill = (char) => (char === "h" ? sprite.hair : char === "s" && sprite.skin ? sprite.skin : char === "b" && sprite.body ? sprite.body : SPRITE_COLORS[char]);
    const rects = [];
    grid.forEach((row, y) => {
      let x = 0;
      while (x < row.length) {
        const char = row[x];
        if (char === ".") { x += 1; continue; }
        let end = x;
        while (end + 1 < row.length && row[end + 1] === char) end += 1;
        rects.push(`<rect x="${x}" y="${y}" width="${end - x + 1}" height="1" fill="${fill(char)}"/>`);
        x = end + 1;
      }
    });
    return (spriteCache[id] = `<svg class="role-sprite" viewBox="0 0 14 14" shape-rendering="crispEdges" aria-hidden="true">${rects.join("")}</svg>`);
  };

  const chatParticipants = (roles) => [...(roles || ["SA", "SD/RD", "REVIEW"]), "PM"].map((role) => `<span class="chat-avatar av-${roleAvatarTone(role)}" title="${esc(roleTitle(role))}">${roleAvatarIcon(role).replace('width="18" height="18"', 'width="15" height="15"')}</span>`).join("");
  const PAGE_ICONS = {
    profile: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5"/><path d="m2 12 10 5 10-5"/>',
    roles: '<circle cx="9" cy="7" r="4"/><path d="M2 21v-2a4 4 0 0 1 4-4h6a4 4 0 0 1 4 4v2"/><path d="M16 3.1a4 4 0 0 1 0 7.8"/><path d="M22 21v-2a4 4 0 0 0-3-3.9"/>',
    language: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
    test: '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/>',
    runtime: '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 2v2M15 2v2M9 20v2M15 20v2M2 9h2M2 15h2M20 9h2M20 15h2"/>',
    meeting: '<path d="M14 9a2 2 0 0 1-2 2H6l-4 4V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2z"/><path d="M18 9h2a2 2 0 0 1 2 2v11l-4-4h-6a2 2 0 0 1-2-2v-1"/>',
    evaluation: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
    workflow: '<circle cx="6" cy="6" r="3"/><circle cx="18" cy="18" r="3"/><path d="M9 6h6a3 3 0 0 1 3 3v6"/>',
    gate: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
    danger: '<path d="m21.7 18-8-14a2 2 0 0 0-3.4 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    doc: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M16 13H8"/><path d="M16 17H8"/><path d="M10 9H8"/>',
    decision: '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
    lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    question: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
    package: '<path d="M21 8a2 2 0 0 0-1-1.7l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.7l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>',
    server: '<rect x="2" y="2" width="20" height="8" rx="2"/><rect x="2" y="14" width="20" height="8" rx="2"/><path d="M6 6h.01M6 18h.01"/>',
    search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    code: '<path d="m16 18 6-6-6-6"/><path d="m8 6-6 6 6 6"/>',
    folder: '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.7-.9L9.6 3.9A2 2 0 0 0 7.9 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2z"/>',
    inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.7 4H7.3a2 2 0 0 0-1.8 1.1z"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
    key: '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/>',
    xcircle: '<circle cx="12" cy="12" r="10"/><path d="m15 9-6 6M9 9l6 6"/>',
    neutral: '<circle cx="12" cy="12" r="10"/><path d="M8 12h8"/>',
    flag: '<path d="M4 22V4"/><path d="M4 4h14l-3 4 3 4H4"/>',
    download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>',
  };
  const pageIcon = (name) => `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PAGE_ICONS[name]}</svg>`;
  // One titled card: icon + heading + description, a body, and an optional footer / header actions.
  // `title` and `description` are plain English strings; the DOM localizer translates them.
  const pageCard = (icon, title, description, body, footer, opts = {}) => `<section class="settings-card${opts.tone ? " is-" + opts.tone : ""}">
      <header class="settings-card-head"><span class="settings-card-icon">${pageIcon(icon)}</span><div><h2>${title}</h2>${description ? `<p>${description}</p>` : ""}</div>${opts.actions ? `<div class="settings-card-actions">${opts.actions}</div>` : ""}</header>
      <div class="settings-card-body${opts.flush ? " flush" : ""}">${body}</div>${footer ? `<footer class="settings-card-foot">${footer}</footer>` : ""}
    </section>`;

  function projectSettingsHtml(overview) {
    const runtime = overview.editable.runtime || {};
    return `
        ${teamUi.html(overview)}
        <div id="project-runtime">
        ${pageCard("runtime", "Language and version for tests", "Choose which programming language and version the host uses to install packages and run this project's tests. Leave the language on the default to use MemoWagon's own Python.",
          `<div class="settings-grid">
            <div class="field">
              <label for="runtime-language">Programming language</label>
              <select id="runtime-language">
                <option value="" ${!runtime.language ? "selected" : ""}>Default environment</option>
                ${Object.entries(overview.available_runtimes || {}).map(([key, label]) => `<option value="${esc(key)}" ${runtime.language === key ? "selected" : ""}>${esc(label)}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <label for="runtime-found">Installed on this computer</label>
              <select id="runtime-found" disabled><option value="">${esc(UI.translate("Pick a language first"))}</option></select>
              <div class="hint" id="runtime-scan-note" role="status" aria-live="polite"></div>
            </div>
          </div>
          <div class="settings-grid">
            <div class="field">
              <label for="runtime-version">Runtime version</label>
              <input type="text" id="runtime-version" value="${esc(runtime.version)}" placeholder="e.g. 3.9 or 22.14.0" autocomplete="off" />
              <div class="hint">3.9 accepts any 3.9.x patch. JavaScript and TypeScript use the Node.js version.</div>
            </div>
            <div class="field">
              <label for="runtime-executable">Local executable (optional)</label>
              <input type="text" id="runtime-executable" class="mono" value="${esc(runtime.executable)}" placeholder="e.g. C:/Python39/python.exe" autocomplete="off" />
              <div class="hint">Absolute executable path or command name, without arguments. Leave empty to find an installed runtime.</div>
            </div>
          </div>
          <div class="field">
            <label class="check-row"><input type="checkbox" id="runtime-install" ${runtime.install_packages === false ? "" : "checked"} /> ${esc(UI.translate("Install the project's packages before testing"))}</label>
            <div class="hint">${esc(UI.translate("Turn this off to use the packages already installed in the chosen environment, for example a conda environment you set up yourself. Nothing is installed or built."))}</div>
          </div>
          <div id="runtime-status" class="hint settings-status" role="status" aria-live="polite"></div>`,
          `<button class="btn small" id="rescan-runtime">Scan this computer</button><button class="btn small" id="check-runtime">Check local version</button><button class="btn small primary" id="save-runtime">Save runtime</button>`)}
        </div>
        ${pageCard("language", "Language", "The language the AI team writes its reports in.",
          `<div class="field narrow-field"><select id="language-select" aria-label="${esc(UI.translate("Language"))}">
            ${[["zh-TW", "繁體中文"], ["ch", "简体中文"], ["en", "English"]].map(([l, name]) => `<option value="${l}" ${overview.editable.language === l ? "selected" : ""} data-no-i18n>${name}</option>`).join("")}
          </select></div>`, `<button class="btn small primary" id="save-language">Save</button>`)}`;
  }

  // A role that came in with an imported backup stays off until a person trusts it, here, by typing the
  // phrase for that exact version. This is the only place that can; roles are no longer created here.
  function pendingRolesHtml(roles) {
    return pageCard("shield", "Imported roles waiting for you", "These roles came with a backup and do nothing until you trust them. What a role may do is decided by MemoWagon's own code for its base role, never by its text.",
      roles.map((role) => `<div class="kv-row" data-key="role:${esc(role.id)}">
        <span class="k"><strong data-no-i18n>${esc(role.name)}</strong> <span class="pill neutral" data-no-i18n>${esc(role.permissions.base_role)}</span>
          <span class="pill ${role.permissions.may_write_files ? "warning" : "positive"}">${esc(UI.translate(role.permissions.may_write_files ? "can change files" : "read-only"))}</span></span>
        <span class="v"><button class="btn small primary" data-review-role="${esc(role.id)}">${esc(UI.translate("Review and trust"))}</button></span>
      </div>`).join(""));
  }

  function bindPendingRoles(id, roles, done) {
    document.querySelectorAll("[data-review-role]").forEach((button) => {
      button.onclick = () => {
        const role = roles.find((r) => r.id === button.dataset.reviewRole);
        if (!role) return;
        showModal({
          title: "Trust this imported role",
          body: `${role.name} (${role.permissions.base_role}, ${role.permissions.may_write_files ? UI.translate("can change files") : UI.translate("read-only")})\n\n${UI.translate("From")} · ${role.source.source_project_id || "?"} · ${role.source.exported_at || ""}\n\n${String(typeof role.instruction === "string" ? role.instruction : JSON.stringify(role.instruction || ""))}`,
          fields: [{ label: `${UI.translate("Type")} ${role.phrase} ${UI.translate("to confirm")}`, placeholder: role.phrase }],
          confirmLabel: "Trust this role",
          onSubmit: async ([typed]) => {
            await api(`/projects/${encodeURIComponent(id)}/roles/${encodeURIComponent(role.id)}/confirm-import`, { method: "POST", body: { version: role.version, version_sha256: role.version_sha256, confirmation: typed } });
            toast("Role trusted.");
            button.closest("[data-key]")?.remove();
            teamUi.refreshRoles?.(id);
            done();
          },
        });
      };
    });
  }

  function bindProjectSettings(id, gen, overview) {
    teamUi.bind(id, overview);
    const base = `/projects/${encodeURIComponent(id)}/config`;
    document.getElementById("save-language").onclick = async () => {
      try { await api(`${base}/language`, { method: "POST", body: { language: document.getElementById("language-select").value } }); toast("Saved."); }
      catch (err) { toast(err.message, true); }
    };
    const status = document.getElementById("runtime-status");
    const language = document.getElementById("runtime-language");
    const selection = () => (language.value ? {
      language: language.value,
      version: document.getElementById("runtime-version").value.trim() || null,
      executable: document.getElementById("runtime-executable").value.trim() || null,
      ...(document.getElementById("runtime-install").checked ? {} : { install_packages: false }),
    } : null);
    const fieldsChanged = () => {
      document.getElementById("runtime-version").disabled = !language.value;
      document.getElementById("runtime-executable").disabled = !language.value;
      document.getElementById("runtime-install").disabled = !language.value;
      status.textContent = "";
    };
    fieldsChanged();
    // Looking at what is installed is read-only; typing a version and path by hand always still works.
    const versionInput = document.getElementById("runtime-version");
    const executableInput = document.getElementById("runtime-executable");
    const found = document.getElementById("runtime-found");
    const scanNote = document.getElementById("runtime-scan-note");
    let scanned = [];
    const syncFound = () => {
      const index = scanned.findIndex((r) => r.executable === executableInput.value.trim());
      found.value = index >= 0 ? String(index) : "";
    };
    const renderFound = () => {
      found.innerHTML = `<option value="">${esc(UI.translate("Enter manually"))}</option>` +
        scanned.map((r, i) => `<option value="${i}" title="${esc(r.executable)}" data-no-i18n>${esc(r.version)} · ${esc(r.label)}</option>`).join("");
      syncFound();
    };
    const scan = async () => {
      if (!language.value) {
        scanned = [];
        found.innerHTML = `<option value="">${esc(UI.translate("Pick a language first"))}</option>`;
        found.disabled = true;
        scanNote.textContent = "";
        return;
      }
      scanNote.textContent = UI.translate("Scanning this computer…");
      try {
        const data = await api(`/runtimes/discover?language=${encodeURIComponent(language.value)}`);
        if (stale(gen)) return;
        scanned = data.runtimes || [];
        renderFound();
        found.disabled = false;
        scanNote.textContent = scanned.length
          ? `${UI.translate("Found on this computer")}: ${scanned.length}`
          : UI.translate("Nothing found. Type the version and path yourself.");
      } catch (err) { if (!stale(gen)) scanNote.textContent = UI.error(err.message, err.status); }
    };
    found.onchange = () => {
      const picked = scanned[Number(found.value)];
      if (found.value === "" || !picked) return;
      versionInput.value = picked.short_version;
      executableInput.value = picked.executable;
      status.textContent = "";
    };
    executableInput.addEventListener("input", syncFound);
    document.getElementById("rescan-runtime").onclick = scan;
    language.onchange = () => { versionInput.value = ""; executableInput.value = ""; fieldsChanged(); scan(); };
    scan();
    document.getElementById("save-runtime").onclick = async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        await api(`${base}/runtime`, { method: "POST", body: { runtime: selection() } });
        if (!stale(gen)) status.textContent = UI.translate("Runtime saved. Check the local version to verify availability.");
        toast("Saved.");
      } catch (err) { toast(err.message, true); } finally { button.disabled = false; }
    };
    document.getElementById("check-runtime").onclick = async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      status.textContent = UI.translate("Checking…");
      try {
        const chosen = selection();
        if (!chosen) { status.textContent = UI.translate("Default environment; no runtime version selected."); return; }
        const result = await api(`${base}/runtime/check`, { method: "POST", body: { runtime: chosen } });
        if (stale(gen)) return;
        status.textContent = result.matches && result.available
          ? `${UI.translate("Runtime available")}: ${result.actual_version} · ${result.executable}`
          : `${UI.translate("Runtime unavailable or version mismatch")}: ${UI.error(result.reason)}`;
      } catch (err) { if (!stale(gen)) status.textContent = UI.error(err.message, err.status); } finally { button.disabled = false; }
    };
  }

  // The two halves of one project's page.
  const projectTabs = (id, now) => `<nav class="tabs project-tabs">${[["overview", "", "Overview"], ["memory", "/memory", "Project memory"]].map(([view, path, label]) =>
    `<a class="tab${view === now ? " active" : ""}"${view === now ? ' aria-current="page"' : ""} href="#/p/${encodeURIComponent(id)}${path}">${esc(UI.translate(label))}</a>`).join("")}</nav>`;

  async function renderProjectOverview() {
    const gen = renderGen;
    const route = parseRoute();
    const id = route.project;
    layout(loadingView());
    let project;
    try {
      const projects = await api("/projects");
      project = projects.find((p) => p.id === id);
      if (!project) throw new Error("Project not found");
    } catch (err) {
      if (!stale(gen)) errorView(err);
      return;
    }
    if (stale(gen)) return;
    const access = project.access;
    const base = `/projects/${encodeURIComponent(id)}`;
    const [tasks, settings, pendingRoles] = await Promise.all([
      api(`${base}/tasks`).catch(() => []),
      pageSettings(id).catch(() => null),
      api(`${base}/roles/pending`).then(result => result.pending).catch(() => []),
    ]);
    if (stale(gen)) return;
    const finished = tasks.filter((t) => t.state === "COMPLETED").length;
    const running = tasks.filter((t) => !["COMPLETED", "CANCELLED"].includes(t.state)).length;
    const latest = [...tasks].sort((a, b) => String(a.created || "").localeCompare(String(b.created || ""))).at(-1);
    const dangerRow = (title, description, actions, hint) => `<div class="danger-row"><div><strong>${title}</strong><p>${description}</p>${hint || ""}</div><div class="danger-row-actions">${actions}</div></div>`;
    layout(`
      <div class="title-row">
        <div><h1>${esc(id)}</h1><div class="sub path-line"><span class="mono" data-no-i18n>${esc(project.root)}</span><button type="button" class="btn small ghost" id="btn-copy-path">Copy path</button></div></div>
        <div class="title-actions">
          ${access.mode === "read-write"
            ? `<a class="btn primary" href="#/p/${encodeURIComponent(id)}/tasks">${esc(UI.translate(tasks.length ? "View tasks" : "Start your first task"))}</a>`
            : `<button class="btn primary" id="btn-enable-write">Allow AI to edit this project</button>`}
          <button class="btn" id="btn-export-project">Export backup</button>
        </div>
      </div>
      ${projectTabs(id, "overview")}
      <div class="kpi-strip">
        <div class="kpi"><div class="v num">${tasks.length}</div><div class="l">Tasks</div></div>
        <div class="kpi"><div class="v num">${finished}</div><div class="l">Completed</div></div>
        <div class="kpi"><div class="v num">${running}</div><div class="l">In progress</div></div>
        <div class="kpi"><div class="v">${accessPill(access)}</div><div class="l">Access</div></div>
      </div>
      <div class="settings-stack">
        ${latest ? pageCard("clock", "Latest task", "The most recent work request in this project.",
          `<a class="latest-task" href="#/p/${encodeURIComponent(id)}/tasks/${encodeURIComponent(latest.id)}">
            <span class="latest-task-id mono">${esc(latest.id)}</span>
            <span class="latest-task-text">${esc((latest.requirement || "").slice(0, 160))}</span>
            <span class="pill neutral">${esc(UI.translate(latest.state))}</span>
          </a>`) : ""}
        <details class="project-fold" id="team-settings"><summary>AI team and project settings</summary>
        ${settings ? projectSettingsHtml(settings) : ""}
        <div id="project-startup-hook"></div>
        ${pendingRoles.length ? `<div id="pending-team-roles">${pendingRolesHtml(pendingRoles)}</div>` : ""}
        </details>
        <details class="project-fold"><summary>Access, security and storage</summary>
        ${pageCard("shield", "Access", "Whether MemoWagon can write files in this project and run its test command.",
          `<div class="kv-row"><span class="k">Mode</span><span class="v">${accessPill(access)}</span></div>
          ${access.mode === "read-write" ? `
            <div class="kv-row"><span class="k">Authorized at</span><span class="v">${whenHtml(access.authorized_at)}</span></div>
            <div class="kv-row"><span class="k">Identity</span><span class="v mono">${esc(access.identity || "")}</span></div>
          ` : ""}`,
          access.mode === "read-write"
            ? `<button class="btn small" id="btn-revoke">Revoke write (back to read-only)</button>`
            : "")}
        ${pageCard("shield", "Project security checks", "Check existing files locally, including subfolders. No AI tokens. Checks file metadata, not code behavior. Dependencies, build folders and symbolic links are excluded.",
          '<div id="project-score" aria-live="polite"></div>',
          '<button type="button" class="btn" id="check-project-security">Check project security score</button>')}
        ${pageCard("clock", "Project storage", "File sizes and estimated history data, excluding source code, database indexes and old backups.",
          '<div id="project-storage" aria-live="polite"></div>')}
        </details>
        <details class="project-fold"><summary>Destructive actions</summary>
        ${pageCard("danger", "Destructive actions", "These change or remove this project's MemoWagon records. Read each one before you confirm.",
          `<div class="danger-list">
            ${dangerRow("Clear workflow history", "Archives the database and resets tasks/context for this project. Source files, settings and authorization are preserved.",
              `<button class="btn" id="btn-clear-history">Clear history…</button>`)}
            ${dangerRow("Remove from MemoWagon", "Removes this project and clears its MemoWagon records by default. Choose whether to keep the folder; select Keep records in the confirmation if you need an archive.",
              `<div class="project-remove-actions"><button class="btn primary" id="btn-remove">Remove, keep folder…</button><button class="btn danger" id="btn-remove-files">Remove and delete folder…</button></div>`)}
            ${dangerRow("Permanently retire project ID", "Permanently retires this project ID. Never deletes files on disk or historical records. Cannot be undone.",
              `<button class="btn danger" id="btn-delete" ${access.mode === "read-write" ? "disabled" : ""}>Retire ID…</button>`,
              access.mode === "read-write" ? `<div class="hint">Revoke write access first.</div>` : "")}
          </div>`, "", { tone: "danger" })}
        </details>
      </div>
    `, { narrow: true, contentClass: "settings-wide" });
    if (focusRuntime || pendingRoles.length || parseRoute().sub === "team" || location.hash.endsWith("?hook")) document.getElementById("team-settings").open = true;
    window.cccRuntime.projectHook(document.getElementById("project-startup-hook"), id, api, UI, esc, pickKnowledgeFile);
    window.cccStorage(document.getElementById("project-storage"), id, api, UI, esc, toast, showModal, confirmTextModal, renderProjectOverview);
    document.getElementById("check-project-security").onclick = async ({ currentTarget: button }) => {
      const box = document.getElementById("project-score");
      const labels = { tracked_private: "Potential private files tracked by Git", writable: "Files writable by everyone",
        unlocked: "Manifests without a nearby lock file", tracked_build: "Logs, backups or bytecode tracked by Git" };
      button.disabled = true;
      box.textContent = UI.translate("Checking existing files…");
      try {
        const result = await api(`/projects/${encodeURIComponent(id)}/security-score`);
        const title = result.score == null ? UI.translate("No score. No files found or the 50,000 file limit was exceeded.")
          : `${result.score} / 100`;
        box.innerHTML = `<strong>${esc(title)}</strong><p>${esc(UI.translate("Files checked {n} · skipped files or directories {s}").replace("{n}", result.checked).replace("{s}", result.skipped))}</p>
          ${result.checks.map(c => `<div class="kv-row"><span>${esc(UI.translate(labels[c.kind]))} (${c.count})</span><strong>${c.points ? "−" + c.points : "✓"}</strong></div>`).join("")}`;
      } catch (_) { box.textContent = UI.translate("Could not check the project. Check folder access and Git."); }
      finally { button.disabled = false; }
    };
    document.getElementById("btn-copy-path").addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(project.root); toast("Path copied."); }
      catch (_) { toast("Could not copy. Select the path and copy it manually.", true); }
    });
    document.getElementById("btn-export-project").addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      button.textContent = UI.translate("Packing project history…");
      try {
        await downloadProjectBackup(id);
        toast("Download started. Keep the backup private. On the new computer, choose Projects → Import backup.");
      } catch (error) { toast(error.message, true); }
      finally { button.disabled = false; button.textContent = UI.translate("Export backup"); }
    });
    const enableBtn = document.getElementById("btn-enable-write");
    if (enableBtn) enableBtn.addEventListener("click", () => promptAuthorize(id, renderProjectOverview));
    const revokeBtn = document.getElementById("btn-revoke");
    if (revokeBtn) revokeBtn.addEventListener("click", () => {
      showModal({
        title: "Revoke write access",
        body: "MemoWagon will no longer be able to write files in this project or run its test command automatically.",
        confirmLabel: "Revoke",
        danger: true,
        onSubmit: async () => {
          await api(`/projects/${encodeURIComponent(id)}/revoke`, { method: "POST" });
          toast("Reverted to read-only.");
          renderProjectOverview();
        },
      });
    });
    document.getElementById("btn-clear-history").addEventListener("click", async () => {
      let preview;
      try { preview = await api(`/projects/${encodeURIComponent(id)}/clear-history-preview`); }
      catch (err) { toast(err.message, true); return; }
      confirmTextModal({
        title: "Clear workflow history",
        description: preview.description,
        challenge: preview.challenge,
        confirmLabel: "Clear history",
        onConfirm: async (typed) => {
          await api(`/projects/${encodeURIComponent(id)}/clear-history`, { method: "POST", body: { confirm: typed } });
          toast("History cleared.");
          renderProjectOverview();
        },
      });
    });
    for (const [buttonId, deleteFiles] of [["btn-remove", false], ["btn-remove-files", true]]) {
      document.getElementById(buttonId).addEventListener("click", async () => {
        let preview;
        try {
          preview = await api(`/projects/${encodeURIComponent(id)}/remove-preview?delete_files=${deleteFiles}`);
        } catch (err) { toast(err.message, true); return; }
        confirmTextModal({
          title: deleteFiles ? "Remove and delete folder" : "Remove, keep folder",
          description: UI.getLocale() === "en" ? preview.description_en : preview.description,
          challenge: preview.challenge,
          confirmLabel: deleteFiles ? "Delete folder and remove" : "Remove from list",
          checkbox: {
            label: "Keep MemoWagon records in an archive",
            hint: "Off by default. The archive includes the full MemoWagon database; re-registering this ID still starts with empty records.",
            descriptionWhenChecked: UI.getLocale() === "en" ? preview.description_en_keep_records : preview.description_keep_records,
          },
          onConfirm: async (typed, keepRecords) => {
            const result = await api(`/projects/${encodeURIComponent(id)}/remove`, {
              method: "POST", body: { confirm: typed, delete_files: deleteFiles, keep_records: keepRecords },
            });
            if (result.cleanup_error) {
              const paths = result.remaining_paths || [result.remaining_path];
              toast(`${UI.translate("Project removed, but cleanup failed. Remaining path:")} ${paths.join(", ")}`, true);
            } else if (result.directory_was_missing) {
              toast("Project removed; the folder was already missing.");
            } else {
              toast(result.files_deleted ? "Project and folder removed." : "Project removed; folder kept.");
            }
            navTo("/");
          },
        });
      });
    }
    const deleteBtn = document.getElementById("btn-delete");
    if (!deleteBtn.disabled) deleteBtn.addEventListener("click", async () => {
      let preview;
      try { preview = await api(`/projects/${encodeURIComponent(id)}/delete-preview`); }
      catch (err) { toast(err.message, true); return; }
      confirmTextModal({
        title: "Permanently retire project ID",
        description: preview.description,
        challenge: preview.challenge,
        confirmLabel: "Retire ID",
        onConfirm: async (typed) => {
          await api(`/projects/${encodeURIComponent(id)}/delete`, { method: "POST", body: { confirm: typed } });
          toast("Project deregistered.");
          navTo("/");
        },
      });
    });
    if (settings) bindProjectSettings(id, gen, settings);
    if (focusRuntime) {
      focusRuntime = false;
      document.getElementById("project-runtime")?.scrollIntoView({ block: "start" });
    }
    bindPendingRoles(id, pendingRoles, () => {
      const section = document.getElementById("pending-team-roles");
      if (!section?.querySelector("[data-review-role]")) section?.remove();
    });
  }

  const STAGES = [
    "CREATED", "ANALYZING", "AWAITING_PM_DECISION", "AWAITING_USER_APPROVAL", "APPROVED",
    "IMPLEMENTING", "AWAITING_SA_CLARIFICATION", "REVIEWING", "AWAITING_PM_REVIEW", "COMPLETED",
  ];
  const TERMINAL_FAIL = new Set(["FAILED", "CANCELLED", "REJECTED", "BLOCKED"]);

  function stageStrip(state) {
    const failed = TERMINAL_FAIL.has(state);
    const idx = STAGES.indexOf(state);
    const segs = STAGES.map((stage, i) => {
      let cls = "seg";
      if (failed) cls += i === 0 ? " failed" : "";
      else if (idx !== -1 && i < idx) cls += " done";
      else if (idx !== -1 && i === idx) cls += state === "COMPLETED" ? " done" : " now";
      return `<div class="${cls}"></div>`;
    }).join("");
    return `<div class="stage-strip">${segs}</div>`;
  }

  function verificationLine(tests) {
    if (!tests) return "";
    if (tests.documents_only) return `<span class="pill">${esc(UI.translate("Only documents changed: no code test is needed"))}</span>`;
    if (!tests.executed_by_host) return `<span class="pill warning">${esc(UI.translate("host tests not run"))}</span>`;
    if (tests.structural_only) return statusPill(tests.passed ? "warning" : "negative", tests.passed ? "File check only" : "File check failed");
    if (tests.no_tests_collected) return `<span class="pill warning">${esc(UI.translate("no tests collected"))}</span>`;
    return tests.passed ? `<span class="pill positive">${esc(UI.translate("host tests passed"))}</span>` : `<span class="pill negative">${esc(UI.translate("host tests failed"))}</span>`;
  }

  function testScopeLine(tests) {
    const selection = tests && tests.selection;
    if (!selection) return "";
    if (selection.mode === "changed_test_files") {
      return `${esc(UI.translate("Automatically selected changed test files"))}: <span class="mono">${esc((selection.paths || []).join(", "))}</span>`;
    }
    const label = selection.mode === "full_suite" ? "Project default test scope" :
      selection.mode === "project_pytest_config" ? "Scope from changed pytest settings" : "Project test command";
    return esc(UI.translate(label));
  }

  function dependencyLine(tests) {
    const deps = tests && tests.dependencies;
    if (!deps || !deps.detected) return "";
    const label = deps.installed ? "Installed before testing" : "Dependency installation failed";
    return `${esc(UI.translate(label))} · <span class="mono">${esc(deps.manifest || "")}</span>${deps.reason ? ` · ${esc(UI.error(deps.reason))}` : ""}`;
  }

  function renderTaskVersionMismatch(status, projectId, taskId, missingPaths, legacyExecutions) {
    const transitions = (status.events || []).filter((event) => ["CREATED", "COMPLETED", "CANCELLED"].includes(event.new_state)).map((event) => ({
      event_id: `legacy-state-${event.seq}`, event_type: event.new_state === "CREATED" ? "task_created" : event.new_state === "COMPLETED" ? "task_completed" : "task_cancelled",
      actor: event.new_state === "CREATED" ? "user" : "system", role: null, execution_id: null,
      timestamp: event.created, summary: event.new_state === "CREATED" ? status.requirement : event.reason,
      detail: null, evidence_refs: [], context_version: null, legacy: true,
    }));
    const executions = (legacyExecutions || []).filter((execution) => execution.finished).map((execution) => ({
      event_id: `legacy-agent-${execution.id}`, event_type: execution.status === "SUCCEEDED" ? "agent_completed" : "agent_failed",
      actor: execution.agent, role: execution.role, execution_id: execution.id, timestamp: execution.finished,
      summary: execution.result?.report?.summary || execution.error || "",
      detail: execution.result, evidence_refs: [], context_version: execution.context_version,
    }));
    const events = [...transitions, ...executions].sort((a, b) => (a.timestamp || "").localeCompare(b.timestamp || "") || a.event_id.localeCompare(b.event_id));
    layout(`<div class="task-workspace">
      <header class="task-workspace-head"><div><a class="task-back" href="#/p/${encodeURIComponent(projectId)}/tasks">← ${esc(UI.translate("Back to tasks"))}</a><h1>${esc(UI.translate("Task discussion"))}</h1><div class="task-identifiers"><span>${esc(projectId)}</span><span class="mono">${esc(taskId)}</span><span class="pill warning">${esc(UI.translate(status.state || "UNKNOWN"))}</span></div></div></header>
      <div class="task-conversation-room"><div class="chat-room-bar"><div class="chat-room-title"><span class="chat-room-mark" aria-hidden="true">#</span><div><strong>${esc(UI.translate("Task meeting room"))}</strong><small>${esc(taskId)} · ${esc(UI.translate("Read-only conversation"))}</small></div></div><div class="chat-participants" aria-label="${esc(UI.translate("Meeting participants"))}">${chatParticipants()}</div></div>
        <div class="chat-sync-warning" role="alert"><strong>${esc(UI.translate("Restart the local UI server"))}</strong><span>${esc(UI.translate("The browser has the new task page, but the running MemoWagon UI server does not provide its required API. Stop that server, run memowagon ui again, then open its newly printed URL."))}</span><small class="mono">${esc(missingPaths.join(", "))}</small></div>
        <div class="conversation-feed" role="log" aria-label="${esc(UI.translate("Work conversation"))}">${taskConversation(events)}</div>
        <div class="task-composer"><label>${esc(UI.translate("Correction or instruction"))}</label><textarea rows="2" disabled placeholder="${esc(UI.translate("Restart the UI server to send a correction."))}"></textarea></div>
      </div>
    </div>`);
    const feed = document.querySelector(".conversation-feed");
    if (feed) feed.scrollTop = feed.scrollHeight;
    bindChatDetailButtons(events);
  }

  const TASK_ROLE_LABELS = { SA: "Analysis", "SD/RD": "Development", SD: "Design", RD: "Development", REVIEW: "Review", SR: "Specification review", AR: "Adversarial review", SEC: "Security review", QA: "Quality assurance", SW: "Specification writing", PA: "Coordination", RS: "Research", AN: "Data analysis", PL: "Planning", CS: "Advice", WR: "Writing", ED: "Editing", VC: "Fact checking", RV: "Review", PM: "Summary" };

  function statusPill(kind, text) {
    return `<span class="pill ${kind}">${esc(UI.translate(text))}</span>`;
  }

  // Short, readable facts pulled from a host-test result; everything else stays in the raw data.
  // The host could not install the project's packages, so no test ever ran.
  function setupFailed(detail) {
    const deps = detail && detail.dependencies;
    return Boolean(deps && deps.detected && deps.installed === false);
  }

  function setupErrorTail(detail) {
    const lines = String((detail.dependencies || {}).stderr || "").split("\n").map((line) => line.trim()).filter(Boolean);
    return lines.slice(-6).join("\n").slice(-600);
  }

  function hostTestFacts(detail) {
    if (!detail) return [];
    const facts = [];
    if (setupFailed(detail)) {
      facts.push(["Result", statusPill("negative", "Test environment setup failed"), "status"]);
      const projectId = (location.hash.match(/#\/p\/([^/]+)\//) || [])[1];
      if (projectId) facts.push(["Fix", `<a class="btn small primary" href="#/p/${projectId}/overview" data-focus-runtime>${esc(UI.translate("Open the language and version setting"))}</a>`, "status"]);
      facts.push(["Reason", UI.translate("The host could not install this project's packages, so no test was run. This is usually a package that does not support the Python version in use. Set the project's runtime (Project settings, Runtime for tests) to the Python version the project needs, then run the tests again.")]);
      const tail = setupErrorTail(detail);
      if (tail) facts.push(["Last installer message", tail, "code"]);
      return facts;
    }
    if (!detail.executed_by_host) facts.push(["Result", statusPill("warning", "Not verified"), "status"]);
    else if (detail.structural_only) facts.push(["Result", verificationLine(detail), "status"]);
    else if (detail.no_tests_collected) facts.push(["Result", statusPill("warning", "No tests collected"), "status"]);
    else facts.push(["Result", detail.passed ? statusPill("positive", "Host tests passed") : statusPill("negative", "Host tests failed"), "status"]);
    if (Array.isArray(detail.command) && detail.command.length) {
      const [program, ...args] = detail.command;
      facts.push(["Test command", [String(program).split(/[\\/]/).pop(), ...args].join(" "), "code"]);
    }
    const selection = detail.selection;
    if (selection) {
      const scope = selection.full_suite ? UI.translate("Full test suite") : selection.mode === "changed_test_files" ? UI.translate("Only test files changed in this round") : UI.translate("Selected tests");
      facts.push(["Test scope", Array.isArray(selection.paths) && selection.paths.length ? `${scope} · ${selection.paths.join(", ")}` : scope]);
    }
    if (detail.git_revision) facts.push(["Revision", String(detail.git_revision).slice(0, 8), "code"]);
    if (detail.identity) facts.push(["Run as", detail.identity, "code"]);
    if (!detail.executed_by_host && detail.reason) facts.push(["Reason", detail.reason]);
    return facts;
  }

  function reportFacts(detail) {
    const report = detail && detail.report;
    if (!report || typeof report !== "object") return [];
    const facts = [];
    if (typeof report.summary === "string" && report.summary) facts.push(["Summary", report.summary]);
    if (typeof report.next_action === "string" && report.next_action) facts.push(["Next action", report.next_action]);
    return facts;
  }

  function showTaskEventDetail(event) {
    closeModal();
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    const isHostTest = event.event_type === "host_test_completed";
    const contextLabel = TASK_ROLE_LABELS[event.role] || (isHostTest ? "Host tests" : "System update");
    const payload = {
      execution_id: event.execution_id,
      detail: event.detail,
      evidence_refs: event.evidence_refs,
      context_version: event.context_version,
      delivered_execution_id: event.delivered_execution_id,
    };
    const facts = isHostTest ? hostTestFacts(event.detail) : reportFacts(event.detail);
    const factsHtml = facts.length ? `<dl class="task-detail-facts">${facts.map(([name, value, kind]) => `<div><dt>${esc(UI.translate(name))}</dt><dd${kind === "code" ? ' class="mono"' : ""}>${kind === "status" ? value : esc(value)}</dd></div>`).join("")}</dl>` : "";
    const output = isHostTest && typeof event.detail?.stdout === "string" && event.detail.stdout.trim() ? `<section class="task-detail-section"><h3>${esc(UI.translate("Test output"))}</h3><pre class="mono task-detail-output" tabindex="0">${esc(event.detail.stdout.trim())}</pre></section>` : "";
    overlay.innerHTML = `<div class="modal task-detail-dialog" role="dialog" aria-modal="true" aria-labelledby="task-detail-title">
      <div class="task-detail-dialog-head"><div><small>${esc(UI.translate("View technical details"))}</small><h2 id="task-detail-title">${esc(UI.translate(contextLabel))}</h2></div><button class="btn small" id="task-detail-close" type="button">${esc(UI.translate("Close"))}</button></div>
      <div class="task-detail-body">${factsHtml}${output}
        <details class="task-detail-raw"><summary>${esc(UI.translate("Raw data"))}</summary><pre class="mono" tabindex="0">${esc(JSON.stringify(payload, null, 2))}</pre></details>
      </div>
    </div>`;
    mountModal(overlay);
    UI.localize(overlay);
    overlay.addEventListener("click", (click) => { if (click.target === overlay) closeModal(); });
    overlay.querySelector("#task-detail-close").addEventListener("click", closeModal);
    overlay.querySelector("[data-focus-runtime]")?.addEventListener("click", () => { focusRuntime = true; closeModal(); });
  }

  function bindChatDetailButtons(events) {
    const byId = new Map(events.map((event) => [event.event_id, event]));
    document.querySelectorAll("[data-chat-detail]").forEach((button) => { button.onclick = () => {
      const event = byId.get(button.dataset.chatDetail);
      if (event) showTaskEventDetail(event);
    }; });
  }

  function taskChatItem(event, latestCreate, typingIds) {
    const type = event.event_type;
    const closedByUserEvent = type === "task_completed" && /^Closed by the user/.test(event.summary || "");
    const isUser = type === "task_created" || type === "user_message" || closedByUserEvent;
    const isAgent = ["agent_started", "agent_completed", "agent_failed", "role_returned"].includes(type);
    const isPm = type === "task_completed" && !closedByUserEvent;
    const role = isUser ? "You" : isPm ? "PM" : event.role || "MemoWagon";
    const label = isUser ? (type === "task_created" ? "Your request" : closedByUserEvent ? "Your decision" : "Your correction") :
      isAgent || isPm ? TASK_ROLE_LABELS[role] || "Work complete" :
      type === "host_test_completed" ? "Host tests" :
      type === "pause_requested" ? "Pause requested" :
      type === "task_paused" ? "Task paused" :
      type === "resume_requested" ? "Work resumed" :
      type === "cancel_requested" ? "Stop requested" :
      type === "task_cancelled" ? "Task stopped" : type === "system_note" ? "Sent on by MemoWagon" : "System update";
    let summary = event.summary || "";
    if (type === "agent_completed" && role === "SA") summary = window.cccExperience.summaryWithoutDirection(summary) || summary;
    if (type === "agent_started") summary = "Execution dispatched; waiting for the result.";
    const closedNote = closedByUserEvent ? (event.summary || "").replace(/^Closed by the user:?\s*/, "") : "";
    if (closedByUserEvent) summary = UI.translate("You closed this task. It was not verified by host tests.") + (closedNote ? `\n${UI.translate("Your note:")} ${closedNote}` : "");
    else if (type === "task_completed") summary = event.legacy ?
      "This work round completed. Restart the UI server to view the saved test evidence." :
      (activeTouchesCode ? "This work round completed. Review the host test evidence below before accepting the result." : "This work round completed. Open the Results tab to read what each step produced.");
    if (type === "task_cancelled") summary = "No further work will be dispatched. Existing file changes were not rolled back.";
    if (type === "pause_requested") summary = "Further agent dispatch is paused. An active operation may finish at a safe point.";
    if (type === "task_paused") summary = "No task operation is running. Work will stay paused until you continue it.";
    if (type === "resume_requested") summary = "Dispatch is allowed again. Continue from the saved handoff in ChatGPT if it needs a PM decision.";
    if (type === "cancel_requested") summary = "Stop request saved. An active operation may still be settling; no next agent will start." +
      (event.summary ? `\n${UI.translate("Reason:")} ${event.summary}` : "");
    if (type === "task_created" && event.event_id !== latestCreate) summary = "A work round was started.";
    if (type === "host_test_completed") {
      summary = event.detail?.documents_only ? "Only documents changed, so no code test was run" : event.detail?.executed_by_host ?
        (event.detail.structural_only ? (event.detail.passed ? "File check only" : "File check failed") :
          event.detail.no_tests_collected ? "The host ran the test command but collected no tests, so nothing was verified." :
          event.detail.passed ? "The host ran the test command and it passed." :
            setupFailed(event.detail) ? "The test environment could not be set up, so no test was run." : "The host ran the test command and it failed.") :
        `${UI.translate("Host verification is not complete:")} ${event.detail?.reason || UI.translate("no test was run")}`;
    }
    if (type === "system_note") summary = /time limit/.test(summary) ?
      "MemoWagon's time limit stopped this step before it finished. It was sent on by itself with more time, keeping what was already written." :
      /^CONTINUE \(automatic/.test(summary) ? "The work was not finished yet, so MemoWagon sent it on to keep going." :
        "MemoWagon sent this step on again from the current files.";
    if (type === "agent_failed" && !summary) summary = "This execution ended without a verified result.";
    if ((type === "agent_failed" || type === "task_state") && /Failed to provide valid structured output/i.test(summary)) {
      summary = type === "task_state" ? "This step stopped before the report could be verified." :
        "The AI returned an incomplete report. Review the changes, then select this role below and ask it to finish the report.";
    }
    // Known failure reasons are explained in plain words instead of the raw English error.
    if (summary && /possible secret detected|execution timed out|stopped by user|execution cancelled|executable unavailable|MCP servers failed to initialize|model is not supported|junction path is forbidden/i.test(summary)) summary = UI.error(summary);
    const details = type !== "role_returned" && (event.detail || event.evidence_refs?.length || event.context_version) ? `<button class="chat-detail-trigger" type="button" data-chat-detail="${esc(event.event_id)}">${esc(UI.translate("View technical details"))} <span aria-hidden="true">↗</span></button>` : "";
    const date = event.timestamp ? new Date(event.timestamp).toLocaleString(UI.getLocale()) : "";
    if (type === "host_test_completed") {
      const state = event.detail?.documents_only ? "pass" : !event.detail?.executed_by_host || event.detail.no_tests_collected ? "pending" : event.detail.passed ? "pass" : "fail";
      const icons = { pass: "M20 6 9 17l-5-5", fail: "M18 6 6 18M6 6l12 12", pending: "M5 12h14" };
      return `<div class="chat-evidence is-${state}" data-event-id="${esc(event.event_id)}">
        <span class="chat-evidence-icon" aria-hidden="true"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[state]}"/></svg></span>
        <div class="chat-evidence-text"><strong>${esc(UI.translate(label))}</strong><span>${esc(UI.translate(summary))}</span></div>
        <time datetime="${esc(event.timestamp || "")}">${esc(date)}</time>
        <button class="chat-evidence-open" type="button" data-chat-detail="${esc(event.event_id)}" aria-label="${esc(UI.translate("View technical details"))}">${esc(UI.translate("Details"))}</button>
      </div>`;
    }
    if (type === "agent_failed" && event.status === "CANCELLED" && summary === "The person changed the AI tool for this step") {
      return `<div class="chat-system-entry" data-event-id="${esc(event.event_id)}"><div class="chat-notice">${esc(UI.translate(summary))}</div></div>`;
    }
    if (!isUser && !isAgent && !isPm) {
      return `<div class="chat-system-entry ${type === "task_cancelled" || event.detail?.passed === false ? "is-negative" : ""}" data-event-id="${esc(event.event_id)}"><div class="chat-notice"><span class="chat-notice-dot" aria-hidden="true"></span><span><strong>${esc(UI.translate(label))}</strong> · ${esc(UI.translate(summary || "System update"))}</span><time datetime="${esc(event.timestamp || "")}">${esc(date)}</time></div>${details}</div>`;
    }
    if (!isUser && !isPm) rememberEventRole(event);
    const speaker = isUser ? "USER" : (!isPm && event.role_ref) || role;
    const avatar = `<div class="chat-avatar av-${roleAvatarTone(speaker)}" aria-hidden="true">${roleAvatarIcon(speaker)}</div>`;
    const speakerName = isUser ? UI.translate("You") : (!isPm && event.role_name && (event.role_ref ? event.role_name : UI.translate(event.role_name))) || roleTitle(speaker);
    if (type === "agent_started" && typingIds?.waiting?.has(event.execution_id)) {
      return `<article class="chat-post is-waiting" data-event-id="${esc(event.event_id)}">
        ${avatar}
        <div class="chat-post-body"><div class="chat-post-meta"><strong data-no-i18n>${esc(speakerName)}</strong><span>${esc(UI.translate(label))}</span></div>
        <div class="chat-bubble" role="status">${esc(UI.translate("Waiting for ChatGPT to write this. Nothing is running on this computer."))}</div></div>
      </article>`;
    }
    if (type === "agent_started" && typingIds && typingIds.has(event.execution_id)) {
      return `<article class="chat-post is-typing" data-event-id="${esc(event.event_id)}">
        ${avatar}
        <div class="chat-post-body"><div class="chat-post-meta"><strong data-no-i18n>${esc(speakerName)}</strong><span>${esc(UI.translate(label))}</span><span class="typing-label">${esc(UI.translate("is typing…"))}</span></div>
        <div class="chat-bubble typing-bubble" role="status" aria-label="${esc(speakerName)} ${esc(UI.translate("is typing…"))}"><span class="typing-dots" aria-hidden="true"><i></i><i></i><i></i></span></div>${typingIds.activity()}</div>
      </article>`;
    }
    return `<article class="chat-post ${isUser ? "is-user" : ""} ${isPm ? "is-pm" : ""} ${type === "agent_failed" ? "has-error" : ""}" data-event-id="${esc(event.event_id)}">
      ${avatar}
      <div class="chat-post-body"><div class="chat-post-meta"><strong data-no-i18n>${esc(speakerName)}</strong><span>${esc(UI.translate(label))}</span><time datetime="${esc(event.timestamp || "")}">${esc(date)}</time></div>
      <div class="chat-bubble"><p>${esc(UI.translate(summary || "No summary was saved for this execution."))}</p>${details}</div></div>
    </article>`;
  }

  function taskConversation(events, typingIds) {
    const latestCreate = [...events].reverse().find((event) => event.event_type === "task_created")?.event_id;
    const ended = new Set(events.filter((event) => ["agent_completed", "agent_failed"].includes(event.event_type)).map((event) => event.execution_id));
    const rounds = [];
    for (const event of events) {
      if (event.event_type === "agent_started" && ended.has(event.execution_id)) continue;
      if (event.event_type === "task_created" || !rounds.length) rounds.push([]);
      rounds.at(-1).push(event);
    }
    if (!rounds.length) return `<div class="empty">${esc(UI.translate("No task events yet."))}</div>`;
    const older = rounds.slice(0, -1);
    const history = older.length ? `<details class="chat-history" data-key="history"><summary>${esc(UI.translate("Earlier work rounds"))} <span>${older.length}</span></summary>${older.map((round, index) => `<div class="chat-round-divider">${esc(UI.translate("Work round"))} ${index + 1}</div>${round.map((event) => taskChatItem(event, latestCreate, typingIds)).join("")}`).join("")}</details>` : "";
    return `${history}<div class="chat-round-divider" data-key="latest-round">${esc(UI.translate("Latest work round"))}</div>${rounds.at(-1).map((event) => taskChatItem(event, latestCreate, typingIds)).join("")}`;
  }

  const changesUi = window.cccChanges(esc, UI);

  async function fetchTaskView(id, taskId, taskBase) {
    const responses = await Promise.allSettled([
      api(taskBase), api(`${taskBase}/timeline`),
      api(`${taskBase}/artifacts`), api(`/projects/${encodeURIComponent(id)}/settings`), api(`${taskBase}/handoff`),
    ]);
    if (responses[0].status === "rejected") return { error: responses[0].reason };
    const missing = responses.slice(1).filter((result) => result.status === "rejected" && result.reason.status === 404);
    if (missing.length) {
      let legacyExecutions = [];
      try { legacyExecutions = await api(`${taskBase}/result`); } catch (_) { /* Keep the task visible even when the old result endpoint is unavailable. */ }
      return { mismatch: { status: responses[0].value, paths: missing.map((result) => result.reason.path), legacyExecutions } };
    }
    const failed = responses.find((result) => result.status === "rejected");
    if (failed) return { error: new Error(`${failed.reason.path || "Task request"}: ${failed.reason.message}`) };
    const [status, timeline, artifacts, settings, handoff] = responses.map((result) => result.value);
    // Only tasks that run pinned custom roles have anything to report; an older server has no route.
    let contract = null;
    try { contract = await api(`${taskBase}/contract`); } catch (_) { contract = null; }
    let changes = null;
    try { changes = await api(`${taskBase}/changes`); } catch (_) { changes = null; }
    return { data: { status, timeline, artifacts, settings, handoff, contract, changes } };
  }

  // What counts as "something changed" for the live conversation. Fields that tick every
  // second while an agent runs (elapsed time, the waiting note) are left out on purpose, or
  // the page would rebuild itself on every poll.
  // Provider Switching visibility (minimal, read-only addition): one card per recorded
  // quota-exhaustion failure, built only from already-fetched timeline events and
  // status.executions/brief -- the same `failure_kind`/`fallback`/`agent`/`execution_id`/
  // `waiting_on` fields get_task_result and get_task_status already return. Never reads
  // the role's *current* configured provider for this: "from"/"to" always come from the
  // historical execution rows themselves, so a later manual `config role` change can never
  // be mistaken for what actually ran. A field this cannot confirm renders as "Unconfirmed"
  // rather than a guess.
  function providerSwitchCard(events, status) {
    const quotaEvents = (events || []).filter(
      (e) => e.event_type === "agent_failed" && e.detail?.failure_kind === "QUOTA_EXHAUSTED"
    );
    if (!quotaEvents.length) return "";
    const executionsById = new Map((status.executions || []).map((e) => [e.id, e]));
    const latestExecutionId = (status.executions || []).at(-1)?.id;
    const brief = status.brief || {};
    const unconfirmed = () => UI.translate("Unconfirmed");
    const cards = quotaEvents.map((event) => {
      const from = event.actor || unconfirmed();
      const reasonLabel = esc(UI.translate("Quota exhausted"));
      const fallback = event.detail.fallback;
      const head = `<span class="pill warning">${reasonLabel}</span>`;
      if (!fallback) {
        return `<div class="provider-switch-card">${head}<p><strong data-no-i18n>${esc(from)}</strong> — ${esc(UI.translate("no fallback provider is configured for this role"))}</p></div>`;
      }
      const to = fallback.target || unconfirmed();
      const arrow = `<strong data-no-i18n>${esc(from)}</strong> → <strong data-no-i18n>${esc(to)}</strong>`;
      if (!fallback.attempted) {
        return `<div class="provider-switch-card">${head}<p>${arrow}: ${esc(UI.translate("not switched"))} — ${esc(UI.error(fallback.reason || unconfirmed()))}</p></div>`;
      }
      if (!fallback.dispatched) {
        return `<div class="provider-switch-card"><span class="pill negative">${reasonLabel}</span><p>${arrow}: ${esc(UI.translate("fallback dispatch failed"))} — ${esc(UI.error(fallback.failed_reason || unconfirmed()))}</p></div>`;
      }
      const fallbackExec = fallback.fallback_execution_id ? executionsById.get(fallback.fallback_execution_id) : null;
      let stateLabel = unconfirmed();
      let stateTone = "warning";
      if (fallbackExec) {
        if (fallbackExec.status === "RUNNING" && brief.waiting_on === "CHATGPT_HANDOFF_PENDING" && brief.agent === to) {
          stateLabel = UI.translate("Waiting for a human to hand off");
        } else if (["RUNNING", "QUEUED"].includes(fallbackExec.status)) {
          stateLabel = UI.translate("In progress");
        } else if (fallbackExec.status === "SUCCEEDED") {
          stateLabel = UI.translate("Completed");
          stateTone = "positive";
        } else if (fallbackExec.status === "FAILED") {
          stateLabel = UI.translate("Fallback also failed");
          stateTone = "negative";
        } else if (fallbackExec.status === "CANCELLED") {
          stateLabel = UI.translate("Cancelled");
        }
      }
      const verification = fallback.fallback_execution_id === latestExecutionId && brief.verification?.message
        ? `<p class="muted">${esc(brief.verification.message)}</p>` : "";
      return `<div class="provider-switch-card">${head}<p>${arrow}: ${esc(UI.translate("automatically dispatched"))}</p><p class="muted">${esc(UI.translate("Current status"))}: <span class="pill ${stateTone}">${esc(stateLabel)}</span>${fallback.fallback_execution_id ? ` <span class="mono">${esc(fallback.fallback_execution_id)}</span>` : ""}</p>${verification}</div>`;
    }).join("");
    return `<section class="task-result-card provider-switch-section"><h2>${esc(UI.translate("Provider switching"))}</h2>${cards}</section>`;
  }

  function hostTestUpdate(control) {
    const parts = [];
    const started = Date.parse(control.host_test_started);
    if (Number.isFinite(started)) {
      const seconds = Math.max(0, Math.floor((Date.now() - started) / 1000));
      parts.push(UI.translate("{m} min {s} s").replace("{m}", Math.floor(seconds / 60)).replace("{s}", seconds % 60));
    }
    if (control.host_test_runner || control.host_test_current) {
      parts.push([UI.translate("Host verification"), control.host_test_runner, control.host_test_current].filter(Boolean).join(" · "));
    }
    if (control.host_test_cached) parts.push(UI.translate("Reused results for {n} packages.").replace("{n}", control.host_test_cached));
    const {passed=0, failed=0, skipped=0} = control.host_test_counts || {};
    if (passed + failed + skipped || control.host_test_current) {
      parts.push(UI.translate("Reported so far: {ok} passed, {bad} failed, {skip} skipped.")
        .replace("{ok}", passed).replace("{bad}", failed).replace("{skip}", skipped));
    } else if (control.host_test_stage === "testing") parts.push(UI.translate("Waiting for the first test result."));
    if (control.host_test_output_at) parts.push(UI.translate("Last output at {time}").replace("{time}",
      new Date(control.host_test_output_at).toLocaleTimeString(UI.getLocale())));
    return parts.join(" · ");
  }

  window.cccExperience.bind(api, toast, promptAuthorize, showModal);
  function taskSignature(status, timeline) {
    return JSON.stringify({
      experience: status.experience,
      state: status.state,
      control: status.brief?.control ? {...status.brief.control, host_test_runner:undefined, host_test_current:undefined, host_test_cached:undefined, host_test_counts:undefined, host_test_output_at:undefined} : null,
      waiting: status.brief?.waiting_on,
      executions: (status.executions || []).map((e) => [e.id, e.status]),
      events: (timeline.events || []).map((e) => e.event_id),
    });
  }

  // Everything the task page shows, as HTML strings, so a first paint and a later in-place
  // update share one source of truth.
  // ---- Handoff panel (任務 → 技術紀錄 → 交給另一個 AI) ----
  // The chosen AI and its prepared handoff survive re-renders of the technical pane. They
  // are keyed by task, so another task never shows this content. The copy button copies
  // the full handoff for the new AI; the page only shows the few lines a person needs.
  let taskDetailPane = "conversation";
  let taskDetailDraft = "";
  let taskDetailRoute = "";
  let handoffView = null;
  const HANDOFF_TARGETS = [
    ["claude", "Hand off to Claude Code"],
    ["codex", "Hand off to Codex CLI"],
    ["gemini", "Hand off to Gemini CLI"],
    ["chatgpt", "Hand off to ChatGPT"],
  ];
  const HANDOFF_TAG = /^\[([^\]]*)\]\s*/;
  const HANDOFF_FILE_ROW = /^(\?\?|[ MADRCU?]{1,2})\s+(\S.*)$/;

  // Reads the handoff text (plain markdown-like lines) into sections of blocks.
  function parseHandoffText(text) {
    const sections = [];
    let section = null;
    let fence = null;
    for (const line of String(text || "").replace(/\r/g, "").split("\n")) {
      if (fence) {
        if (line.startsWith("```")) {
          section?.blocks.push({ type: "fence", lines: fence });
          fence = null;
        } else {
          fence.push(line);
        }
      } else if (line.startsWith("```")) {
        fence = [];
      } else if (line.startsWith("## ")) {
        section = { title: line.slice(3).trim(), blocks: [] };
        sections.push(section);
      } else if (section && line.trim()) {
        const item = line.match(/^\s*-\s+(.*)$/);
        section.blocks.push({ type: item ? "item" : "text", text: (item ? item[1] : line).trim() });
      }
    }
    return sections;
  }

  // Short, readable lines from one section. Source tags such as "[主機證據]" are kept
  // only where they change the meaning, as a "待確認" prefix.
  function handoffSectionLines(section) {
    if (!section) return [];
    return section.blocks
      .filter((block) => block.type !== "fence")
      .map((block) => {
        const tag = block.text.match(HANDOFF_TAG);
        const body = block.text.replace(HANDOFF_TAG, "");
        return tag && /待確認|to confirm/.test(tag[1]) ? `${UI.translate("To confirm")}: ${body}` : body;
      });
  }

  function handoffChangedFiles(section) {
    const rows = (section?.blocks.find((block) => block.type === "fence")?.lines || []).map((row) => row.trim());
    return rows.filter((row) => HANDOFF_FILE_ROW.test(row)).map((row) => row.match(HANDOFF_FILE_ROW)[2]);
  }

  function handoffReadyHtml(view, signature) {
    const sections = parseHandoffText(view.text);
    const find = (pattern) => sections.find((section) => pattern.test(section.title));
    const next = handoffSectionLines(find(/下一個具體動作|Next concrete action/))[0];
    const remaining = handoffSectionLines(find(/剩餘工作|Remaining work/)).slice(0, 4);
    const test = handoffSectionLines(find(/主機驗證狀態|Host verification/))[0];
    const files = handoffChangedFiles(find(/不可破壞|Existing changes/));
    const list = (items, empty) => items.length
      ? `<ul class="handoff-list">${items.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`
      : `<span class="muted">${esc(empty)}</span>`;
    const stale = view.signature !== signature
      ? `<p class="handoff-stale" role="status">${esc(UI.translate("The task has new progress since this was prepared. Choose an AI again to refresh it."))}</p>`
      : "";
    return `<div class="handoff-ready">`
      + `<div class="handoff-ready-head"><p class="handoff-ready-title">${esc(UI.translate("Ready to paste into the new AI session."))} `
      + `<span class="muted">${esc(view.generatedAt)}</span></p>`
      + `<button class="btn small primary" type="button" id="task-handoff-copy">${esc(UI.translate("Copy for the new session"))}</button></div>`
      + `${stale}`
      + `<dl class="handoff-summary">`
      + `<div><dt>${esc(UI.translate("Next step"))}</dt><dd>${esc(next || UI.translate("Nothing recorded"))}</dd></div>`
      + `<div><dt>${esc(UI.translate("Still to do"))}</dt><dd>${list(remaining, UI.translate("Nothing recorded"))}</dd></div>`
      + `<div><dt>${esc(UI.translate("Test result"))}</dt><dd>${esc(test || UI.translate("Nothing recorded"))}</dd></div>`
      + `<div><dt>${esc(UI.translate("Uncommitted changes"))}</dt><dd>${list(files, UI.translate("No uncommitted changes"))}</dd></div>`
      + `</dl></div>`;
  }

  function handoffPanelHtml(key, signature) {
    const view = handoffView && handoffView.key === key ? handoffView : null;
    const choices = HANDOFF_TARGETS.map(([targetId, label]) => {
      const selected = view?.target === targetId;
      return `<button class="btn small handoff-choice${selected ? " is-selected" : ""}" type="button" `
        + `data-handoff-target="${targetId}" aria-pressed="${selected}">${esc(UI.translate(label))}</button>`;
    }).join("");
    let result = "";
    if (view?.status === "loading") {
      result = `<p class="handoff-status" role="status" aria-busy="true">${esc(UI.translate("Preparing the handoff from the saved task state…"))}</p>`;
    } else if (view?.status === "error") {
      result = `<p class="handoff-status is-error" role="alert">${esc(UI.translate("Could not prepare the handoff."))} ${esc(UI.error(view.error))}</p>`;
    } else if (view?.status === "ready") {
      result = handoffReadyHtml(view, signature);
    }
    return `<div class="continuation-panel" id="task-continuation-panel">`
      + `<div class="continuation-buttons" role="group" aria-label="${esc(UI.translate("Hand off to another AI"))}">${choices}</div>`
      + `<div id="task-continuation-result" aria-live="polite">${result}</div></div>`;
  }

  function buildTaskParts(id, taskId, data) {
    const { status, timeline, artifacts, settings, handoff, changes } = data;
    activeRoleNames = settings?.role_names || settings?.editable?.role_names || {};
    activeRoleAvatars = settings?.role_avatars || settings?.editable?.role_avatars || {};
    setCustomRoles(settings?.custom_roles || []);
    for (const detail of status.brief?.workflow?.steps_detail || []) {
      if (detail.role_ref) rememberEventRole({ role_ref: detail.role_ref, role_name: detail.name, role: detail.role, role_avatar: detail.avatar });
    }
    const brief = status.brief || {};
    const control = brief.control || { status: "ACTIVE" };
    const terminal = ["COMPLETED", "DELIVERED_WITH_ISSUES", "EXPERIENCE_RUNNING", "CANCELLED", "REJECTED"].includes(status.state);
    // BLOCKED because MemoWagon could not confirm some changed files' comments is a request for a look,
    // not a failure; say so instead of the alarming "Blocked".
    const review = status.brief?.comment_review;
    const commentReview = review && (review.violations?.length || review.needs_human_review?.length) ? review : null;
    const closedByUser = status.state === "COMPLETED" && (timeline.events || []).some((e) => e.event_type === "task_completed" && /^Closed by the user/.test(e.summary || ""));
    const displayState = control.status !== "ACTIVE" ? control.status : closedByUser ? "CLOSED_BY_USER" :
      !terminal && brief.waiting_on === "CHATGPT_HANDOFF_PENDING" ? brief.waiting_on : commentReview && status.state === "BLOCKED" ? "NEEDS_CONFIRMATION" : status.state;
    const stateTone = ["FAILED", "BLOCKED", "CANCELLED", "STOPPING"].includes(displayState) ? "negative" : displayState === "NEEDS_CONFIRMATION" ? "warning" :
      ["COMPLETED"].includes(displayState) ? "positive" : "warning";
    const events = timeline.events || [];
    const live = (status.executions || []).filter((e) => ["RUNNING", "QUEUED"].includes(e.status));
    const typingIds = new Set(live.filter((e) => e.adapter !== "interactive").map((e) => e.id));
    typingIds.activity = () => window.cccAlive.html(id, taskId, UI, esc);
    typingIds.waiting = new Set(live.filter((e) => e.adapter === "interactive").map((e) => e.id));
    const doneRoles = new Set(events.filter((e) => e.event_type === "agent_completed").map((e) => e.role));
    const workflow = brief.workflow || {};
    const flowSteps = Array.isArray(workflow.steps) ? workflow.steps : null;
    // Step rows exist for tasks on the step engine; older tasks only have their executions to go by.
    const flowDone = (index) => Boolean(status.experience) || status.state === "COMPLETED" || (workflow.current_step != null
      ? (index < workflow.current_step || (index === workflow.current_step && workflow.current_step_done))
      : Boolean(flowSteps) && doneRoles.has(flowSteps[index]));
    const steps = flowSteps ? flowSteps.map((role, index) => [roleTitle(role), flowDone(index)]) : [
      ["Analysis", doneRoles.has("SA")],
      ["Development", ["SD", "RD", "SD/RD"].some((r) => doneRoles.has(r))],
      ["Host tests", events.some((e) => e.event_type === "host_test_completed" && (e.detail?.executed_by_host || e.detail?.documents_only))],
      ["Review", doneRoles.has("REVIEW")],
    ];
    // Who has the ball. After a step finishes nothing runs until ChatGPT (the PM) says go on; saying that
    // plainly is what keeps "SD has not started" from looking like a hang.
    const runningExecution = (status.executions || []).find((e) => ["RUNNING", "QUEUED"].includes(e.status));
    // A role that is running right now outranks an old "the next step was never started" record, so the
    // typing indicator and the card below it can never disagree.
    const waitingOn = handoff.waiting_on === "DISPATCH_RETRY_NEEDED" && runningExecution ? "AGENT_RUNNING" : handoff.waiting_on;
    const runningIndex = flowSteps && runningExecution ? flowSteps.indexOf(runningExecution.role_ref || runningExecution.role) : -1;
    const upcomingIndex = waitingOn === "AGENT_RUNNING" && runningIndex >= 0 ? runningIndex
      : flowSteps ? flowSteps.findIndex((_, index) => !flowDone(index)) : -1;
    const upcomingRole = upcomingIndex >= 0 ? roleTitle(flowSteps[upcomingIndex]) : "";
    const finishedRole = upcomingIndex > 0 ? roleTitle(flowSteps[upcomingIndex - 1]) : "";
    const waitingKind = terminal || control.paused || control.host_test_running ? "" : ({
      HANDING_OVER: "transferring",
      PM_DECISION: workflow.project_chat ? "chatReview" : "pm", PM_REFINEMENT: workflow.project_chat ? "chatReview" : "pm",
      CHATGPT_HANDOFF_PENDING: "handoff", DISPATCH_RETRY_NEEDED: "retry", AGENT_RUNNING: "running",
    })[waitingOn] || "";
    const fill = (text, values) => Object.entries(values).reduce((out, [key, value]) => out.replaceAll(`{${key}}`, value), UI.translate(text));
    // Who is doing the running step, and whether the one after it needs the person back in ChatGPT.
    const toolName = { codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)" }[runningExecution?.agent];
    const nextStep = flowSteps && upcomingIndex >= 0 ? flowSteps[upcomingIndex + 1] : "";
    // The tools were fixed when the task started: the team setting of today does not say what this task uses.
    const stepTool = (index) => workflow.steps_detail?.[index]?.provider || settings?.editable?.roles?.[flowSteps?.[index]]?.provider || "";
    const nextByChatGPT = Boolean(nextStep) && stepTool(upcomingIndex + 1) === "chatgpt";
    const runningNote = !toolName ? "It runs in the background. This page updates by itself."
      : [fill("{tool} is doing it in the background on this computer. It goes on whether or not your ChatGPT reply has ended. This page updates by itself.", { tool: toolName }),
        nextByChatGPT ? fill("The step after it ({next}) is ChatGPT's: then go back to your ChatGPT conversation and ask it to continue.", { next: roleTitle(nextStep) }) : ""].filter(Boolean).join(" ");
    const saved = !live.length && !control.paused && !control.host_test_running && waitingKind !== "retry" && status.saved_handoff;
    const transfer = saved ? [
      fill("{role} submitted a report at {time}.", {role:roleTitle(saved.role),time:new Date(saved.finished).toLocaleString()}),
      [saved.next_role ? fill("{role} has not started yet.", {role:roleTitle(saved.next_role)}) : UI.translate("Waiting for the final checks."),
        saved.simulated ? UI.translate("The report mentions simulation. Unverified checks are still open.") : ""].join(" ")
    ] : null;
    const handoffId = waitingKind === "handoff" && runningExecution?.adapter === "interactive"
      && !control.stop_requested && !/^GOAL-\d+-/.test(taskId) ? runningExecution.id : "";
    const waitingNote = transfer || (!waitingKind ? null : {
      transferring: ["Handing over the saved report", "The worker is still handing over the result."],
      chatReview: ["Review the saved report", "Return to project chat and type Continue to use the saved analysis. Check any open questions first."],
      pm: [finishedRole && upcomingRole ? fill("Waiting for ChatGPT (the PM) to start {next}", { next: upcomingRole }) : "Waiting for ChatGPT (the PM)",
        `${finishedRole ? `${fill("{done} has finished.", { done: finishedRole })} ` : ""}${UI.translate("No step is running. Connect ChatGPT and ask it to review this task by ID.")}`],
      question: ["ChatGPT needs to answer a question first", "A role asked something only the PM can answer. Ask ChatGPT to answer it so the work can go on."],
      handoff: ["Waiting for ChatGPT to take over",
        "No step is running. To continue in ChatGPT, give it the task ID."],
      retry: [upcomingRole ? fill("{role} did not start", { role: upcomingRole }) : "The next step did not start", "The hand-over to the next step was interrupted, so nothing is running. You can start it again here."],
      running: [upcomingRole ? fill("{role} is working now", { role: upcomingRole }) : "A role is working now", runningNote],
    }[waitingKind]);
    const driftSteps = (data.contract?.steps || []).filter((step) => step.status === "incompatible" && !step.accepted);
    const removedFiles = commentReview?.violations || [];
    const unverifiedFiles = commentReview?.needs_human_review || [];
    const fileList = (files) => `<p class="mono" data-no-i18n>${files.map(esc).join("<br>")}</p>`;
    const reviewCard = commentReview ? `<div class="task-next waiting handoff"><strong>${esc(UI.translate(removedFiles.length ? "Some existing comments were removed" : "Some changed files need your look"))}</strong>${removedFiles.length ? `<p>${esc(UI.translate("A Python comment that was there before is gone from:"))}</p>${fileList(removedFiles)}<p>${esc(UI.translate("Ask the developer to redo it and keep the original comments: pick Developer below and write which file."))}</p>` : ""}${unverifiedFiles.length ? `<p>${esc(UI.translate(removedFiles.length ? "MemoWagon cannot check these changed files, so a person has to look:" : "MemoWagon can only check that Python and Go comments were kept. It could not clear these changed files, so it paused for a person to look:"))}</p>${fileList(unverifiedFiles)}` : ""}${removedFiles.length ? "" : `<p>${esc(UI.translate("Open the Results tab to see what changed. If it is fine, ask ChatGPT to carry on with the next step."))}</p>`}</div>` : "";
    // Nothing else runs the host tests when the PM skipped that step, so the page can start them: no
    // terminal, no copying a script. Offered once a developer step is done and until a run passes.
    const hostTestEvents = events.filter((e) => e.event_type === "host_test_completed");
    const lastHostTest = hostTestEvents[hostTestEvents.length - 1];
    const testsPassed = Boolean(lastHostTest?.detail?.executed_by_host && lastHostTest.detail.passed && !lastHostTest.detail.no_tests_collected);
    const finalState = ["EXPERIENCE_RUNNING", "DELIVERED_WITH_ISSUES", "COMPLETED", "CANCELLED", "FAILED", "REJECTED"].includes(status.state);
    const developerDone = ["SD", "RD", "SD/RD"].some((role) => doneRoles.has(role));
    const kickedAt = hostTestKickoff[`${id}/${taskId}`];
    // The server says whether tests are running (so a reload or a second tab agrees); the click time only
    // covers the moment before the server has recorded it.
    const testsRunning = Boolean(control.host_test_running || (kickedAt && Date.now() - kickedAt < 20000 && (!lastHostTest || Date.parse(lastHostTest.timestamp || 0) < kickedAt)));
    const testStage = control.host_test_stage ? { installing: "Installing the packages the project needs. The first run takes longer, often a few minutes.", testing: "Running the tests now.", starting: "Getting ready." }[control.host_test_stage] : "";
    const testStarted = control.host_test_started ? new Date(control.host_test_started).toLocaleTimeString(UI.getLocale()) : "";
    const canRunTests = !control.stop_requested && !control.paused;
    const afterTest = status.saved_handoff?.next_role
      ? fill("After the tests pass, {role} will start automatically.", {role:roleTitle(status.saved_handoff.next_role)})
      : UI.translate("The next role starts once the tests pass.");
    const testProgress = `<span data-host-progress data-no-i18n>${esc(hostTestUpdate(control))}</span>`;
    // What still stands between this task and "done", in plain words. "PM" is ChatGPT, not the person
    // reading this, so their own OK, or a test they ran by hand, is not something MemoWagon can count.
    const completions = events.filter((e) => e.event_type === "agent_completed");
    const lastCompletion = (roles) => { for (let i = completions.length - 1; i >= 0; i--) if (roles.includes(completions[i].role)) return i; return -1; };
    const lastDeveloper = lastCompletion(["SD", "RD", "SD/RD"]);
    const lastReview = lastCompletion(["REVIEW"]);
    const reviewedLatest = lastDeveloper >= 0 && lastReview > lastDeveloper;
    const reviewWantsFix = reviewedLatest && Boolean(completions[lastReview].detail?.report?.needs_revision);
    const reviewPassed = reviewedLatest && !reviewWantsFix;
    const testCardState = developerDone && !finalState && !runningExecution ? `${testsPassed ? 1 : 0}${reviewPassed ? 1 : 0}${reviewWantsFix ? "f" : ""}${testsRunning ? "r" : ""}${lastHostTest ? "t" : ""}` : "";
    const documentsOnly = Boolean(lastHostTest?.detail?.documents_only);      // nothing a code test could say
    const showRunButton = !testsPassed && !documentsOnly && !testsRunning && canRunTests && !runningExecution;
    const checkItems = [
      [testsPassed || documentsOnly, documentsOnly ? "Only documents changed: no code test is needed" : testsPassed ? "The host tests passed" : testsRunning ? "The host tests are running" : lastHostTest?.detail?.no_tests_collected ? "The host ran the test command but collected no tests, so nothing was verified." : lastHostTest ? "The last host test run did not pass" : "The host tests have not been run yet. A test you ran yourself in a terminal does not count."],
      [reviewPassed, reviewPassed ? "The reviewer passed the latest changes" : reviewWantsFix ? "The reviewer asked for more changes" : "The reviewer has not looked at the latest changes yet"],
      [false, workflow.project_chat || status.saved_handoff ? "Record the review result in the project" : "ChatGPT (the PM) records the result in the project"],
    ];
    // The last step did not run because its tool's sign-in is gone: say that and what to press, not "see the record".
    const lastExecution = (status.executions || []).at(-1);
    const signInTool = !terminal && !runningExecution && !control.stop_requested && lastExecution?.status === "FAILED" ? lastExecution.sign_in : null;
    // The tool could not use the model it was given: say which, and offer another model.
    const badModel = !terminal && !runningExecution && !control.stop_requested && lastExecution?.status === "FAILED" ? lastExecution.bad_model : null;
    const testCard = testCardState && !workflow.pending_decision?.question && !signInTool && !badModel ? `<div class="task-next waiting ${testsRunning ? "running" : "handoff"}"><strong>${esc(UI.translate("What is still missing before this task can finish"))}</strong><ul class="done-checks">${checkItems.map(([ok, text]) => `<li class="${ok ? "ok" : "todo"}"><span aria-hidden="true">${ok ? "✓" : "○"}</span><span>${esc(UI.translate(text))}</span></li>`).join("")}</ul>${testsRunning ? `<p>${esc(UI.translate(testStage || "Getting ready."))}${testStarted ? ` <small>${esc(UI.translate("Started at"))} ${esc(testStarted)}</small>` : ""}</p>` : ""}${showRunButton ? `<button class="btn small primary" type="button" id="task-run-tests">${esc(UI.translate("Run host tests"))}</button> ` : ""}${testsRunning ? `<p class="note-muted" role="status">${testProgress} ${esc(afterTest)}</p>` : `<button class="btn small" type="button" data-close-task>${esc(UI.translate("Close the task anyway"))}</button><p class="note-muted">${esc(UI.translate(workflow.project_chat ? "The review result will be recorded automatically." : "\"PM\" means ChatGPT, not you. Your own OK does not finish the task: MemoWagon needs the test and review results above."))}</p>`}</div>` : "";
    const driftCard = driftSteps.length && !terminal ? `<div class="task-next drift-card" role="alert"><strong>${esc(UI.translate("A fixed rule changed for this task"))}</strong>
      <p>${esc(UI.translate("Work stopped before the next step because MemoWagon's own fixed rules changed in a way that may change what a custom role means. Nothing was run. Review the change, then accept it for this task or stop the task."))}</p>
      <ul class="drift-steps">${driftSteps.map((step) => `<li><span class="pill warning" data-no-i18n>${esc(step.name)}</span> <small class="mono">${esc(step.step_id)}</small> <button class="btn small primary" type="button" data-drift-review="${esc(step.step_id)}">${esc(UI.translate("Review the change"))}</button></li>`).join("")}</ul></div>` : "";
    const gateDecision = workflow.pending_decision && !terminal ? workflow.pending_decision : null;
    // The buttons come first (the findings can be long) and the green one is the usual next step.
    const gateRole = gateDecision ? roleName(gateDecision.role_ref || gateDecision.role) : "";
    const gateChoices = [
      ["retry", "btn small primary", "Send back to fix once more", "The step that made this work fixes the points below, then the checks run again. Choose this if you are not sure."],
      ["proceed", "btn small", "Accept as it is and continue", "The points below stay unfixed and the task moves on."],
      ["stop", "btn small danger", "Stop task", "The task ends. Files already changed stay as they are."],
    ];
    // Who would do the fixing after "send back": the developer before the gate, with this task's own tool.
    let fixer = (gateDecision?.step_index ?? 0) - 1;
    while (fixer > 0 && !["RD", "SD/RD"].includes(baseOfRole(flowSteps?.[fixer]))) fixer -= 1;
    const fixerTool = gateDecision && fixer >= 0 ? stepTool(fixer) : "";
    const fixerNote = !fixerTool ? "" : fixerTool === "chatgpt"
      ? fill("{role} is done by ChatGPT in this task: after pressing, go back to your ChatGPT conversation and type “continue”.", { role: roleTitle(flowSteps[fixer]) })
      : fill("{role} uses {tool} in this task (chosen when it started): it runs on this computer by itself.", { role: roleTitle(flowSteps[fixer]), tool: { codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)" }[fixerTool] || fixerTool });
    const gateCard = gateDecision?.question ? `<form id="task-input" data-decision="${gateDecision.role === "SA" ? "proceed" : "retry"}" class="task-next waiting gate-decision">
      <label for="task-answer"><strong>${esc(fill(gateDecision.question.prompt, gateDecision.question))}</strong></label>
      <textarea required id="task-answer" rows="3"></textarea>
      <button class="btn primary" type="submit">${esc(UI.translate("Send and continue"))}</button>
      </form>` : gateDecision ? `<div class="task-next waiting gate-decision"><strong>${esc(UI.translate("{role} did not pass the work: you decide").replace("{role}", gateRole))}</strong>
      <p>${esc(UI.system(gateDecision.reason, "Gate decision needed"))}</p>
      <div class="gate-decision-actions">${gateChoices.map(([decision, style, label]) => `<button class="${style}" type="button" data-gate-decision="${decision}">${esc(UI.translate(label))}</button>`).join("")}</div>
      <ul class="gate-effects">${gateChoices.map(([, , label, effect]) => `<li><strong>${esc(UI.translate(label))}</strong>：${esc(UI.translate(effect))}</li>`).join("")}</ul>
      ${fixerNote ? `<p class="gate-fixer">${esc(fixerNote)}</p>` : ""}
      <p class="note-muted">${esc(UI.translate("You can decide here even when ChatGPT says it has no way to do it."))}</p>
      ${gateDecision.findings.length ? `<details class="gate-points" data-key="gate-points"><summary>${esc(UI.translate("The {n} points raised").replace("{n}", gateDecision.findings.length))}</summary><ul class="gate-findings">${gateDecision.findings.map((f) => `<li><span class="pill ${f.severity === "blocker" ? "negative" : "warning"}">${esc(f.severity)}</span> ${esc(f.claim)}${f.evidence ? ` <small>${esc(f.evidence)}</small>` : ""}</li>`).join("")}</ul></details>` : ""}</div>` : "";
    const selectionNote = {
      fixed: "The project's chosen workflow", pm: "Picked by ChatGPT (the PM) for this task",
      auto: "Picked by MemoWagon from the task text", goal_plan: "Set by the goal's plan",
    }[workflow.selected_by];
    const delivered = [...new Set(workflow.skill_deliveries || [])].map(roleTitle);
    const skillLine = workflow.required_skill ? ` · ${esc(UI.translate("Required Skill"))} <span data-no-i18n>${esc(workflow.required_skill)}</span>${
      delivered.length ? ` · ${esc(UI.translate("Full Skill instructions sent to"))} ${esc(delivered.join(" / "))}` : ""}` : "";
    const workflowLine = workflow.name ? `<p class="task-workflow"${workflow.reason ? ` title="${esc(UI.translate(workflow.reason))}"` : ""}><strong>${esc(UI.translate("Workflow"))}</strong> <span data-no-i18n>${esc(UI.translate(workflow.name))}</span>${selectionNote ? ` <small>· ${esc(UI.translate(selectionNote))}</small>` : ""}${skillLine}</p>` : "";
    const canMessage = !terminal && !control.stop_requested;
    const pauseButton = canMessage ?
      `<button class="btn small" id="task-pause-resume">${esc(UI.translate(control.paused ? "Continue work" : "Pause work"))}</button>` : "";
    const canCompose = flowSteps ? !["CANCELLED", "REJECTED"].includes(status.state) && !control.stop_requested : canMessage;
    const restartDefault = workflow.current_step != null ? workflow.current_step : (flowSteps ? flowSteps.length - 1 : 0);
    const ofGoal = /^GOAL-\d+-/.test(taskId);
    const signInName = signInTool ? window.cccSignIn.name(signInTool) : "";
    const signInRole = lastExecution ? roleTitle(lastExecution.role_ref || lastExecution.role) : "";
    const fillRole = (text) => UI.translate(text).replace("{tool}", signInName).replace("{role}", signInRole);
    const signInGo = signInTool ? window.cccSignIn.only(signInTool, "out", `<a class="btn small primary" href="#/settings/cli">${esc(UI.translate("Go to sign in"))}</a>`) : "";
    const signInOn = !signInTool ? "" : ofGoal
      ? window.cccSignIn.only(signInTool, "in", `<a class="btn small primary" href="#/p/${encodeURIComponent(id)}/tasks/${encodeURIComponent(taskId.match(/^GOAL-\d+/)[0])}">${esc(UI.translate("Go on from the goal page"))}</a>`)
      : flowSteps && canCompose ? window.cccSignIn.only(signInTool, "in", `<button class="btn small primary" type="button" id="task-signin-redo" data-step="${restartDefault}">${esc(fillRole("Redo the {role} step"))}</button>`) : "";
    const signInCard = signInTool ? `<div class="task-next waiting sign-in" role="alert"><strong>${esc(fillRole("{tool} needs you to sign in again"))}</strong><p>${esc(fillRole("The {role} step did not run because {tool} could not sign in. Nothing is wrong with your request or your code."))}</p>${window.cccSignIn.box(signInTool, UI, esc)}<div class="signin-actions">${signInGo}${signInOn}</div><p class="note-muted">${esc(UI.translate(ofGoal ? "The goal page carries on from the step that did not run. Files already changed stay as they are." : "That step runs again and the steps after it follow. Files already changed stay as they are."))}</p></div>` : "";
    const badRole = badModel ? lastExecution.role_ref || lastExecution.role : "";
    const fillBad = (text) => UI.translate(text).replace("{tool}", badModel.tool === "gemini" ? "Gemini CLI (Beta)" : badModel.tool === "codex" ? "Codex" : "Claude Code").replace("{model}", badModel.model).replace("{role}", roleTitle(badRole));
    const badGo = !badModel ? "" : ofGoal
      ? `<a class="btn small primary" href="#/p/${encodeURIComponent(id)}/tasks/${encodeURIComponent(taskId.match(/^GOAL-\d+/)[0])}">${esc(UI.translate("Go to the goal page to change the model"))}</a>`
      : flowSteps && canCompose ? `<button class="btn small primary" type="button" data-change-tool data-role="${esc(badRole)}" data-tool="${esc(badModel.tool)}" data-avoid="${esc(badModel.model)}" data-redo-step="${restartDefault}">${esc(UI.translate("Choose another model"))}</button>
        <button class="btn small" type="button" id="task-model-redo" data-step="${restartDefault}">${esc(fillBad("I updated {tool}: redo the {role} step"))}</button>` : "";
    const badCard = badModel ? `<div class="task-next waiting bad-model" role="alert"><strong>${esc(fillBad("{tool} cannot use the model {model}"))}</strong>
      <p>${esc(fillBad("The {role} step did not run. Usually the {tool} on this computer is too old for this model, or your account does not have it. Nothing is wrong with your request or your code."))}</p>
      <div class="signin-actions">${badGo}</div>
      ${badModel.tool === "codex" ? `<p class="note-muted">${esc(UI.translate("To keep this model, update Codex first. If it was installed with npm:"))} <code data-no-i18n>npm install -g @openai/codex@latest</code></p>` : ""}
      <p class="note-muted">${esc(UI.translate("Files already changed stay as they are."))}</p></div>` : "";
    // The last step was stopped by the secret check: say which lines, and give the two honest ways on.
    const secretStop = !terminal && !runningExecution && !control.stop_requested && lastExecution?.status === "FAILED" && /possible secret detected/i.test(lastExecution.error || "");
    const matches = secretStop ? lastExecution.credential_findings || [] : [];
    const secretRole = lastExecution ? roleTitle(lastExecution.role_ref || lastExecution.role) : "";
    const fillSecret = (text) => UI.translate(text).replace("{role}", secretRole);
    const allowable = matches.filter((item) => item.allowable);
    const matchRow = (item) => `<li><span class="mono" data-no-i18n>${esc(item.file || UI.translate("the report"))}</span> · ${esc(UI.translate(item.rule))}<code data-no-i18n>${esc(item.preview)}</code>${item.allowable ? "" : `<strong>${esc(UI.translate("This looks like a real key: it cannot be let through."))}</strong>`}</li>`;
    const secretCard = secretStop ? `<div class="task-next waiting secret-stop" role="alert"><strong>${esc(fillSecret("The safety check stopped the {role} step"))}</strong>
      <p>${esc(UI.translate("Something in its output or changes looks like a password or key, so the step was not recorded as done. Files already changed are still in your project."))}</p>
      ${matches.length ? `<ul class="secret-matches">${matches.map(matchRow).join("")}</ul>
        <p>${esc(UI.translate("Look at each line. If none is a real secret (an example, a test fixture, a pattern in code), use the button. If one is real, do not use it: write below what to change and send it."))}</p>
        ${allowable.length ? `<button class="btn small primary" type="button" id="task-secret-allow" data-execution="${esc(lastExecution.id)}" data-step="${ofGoal || !flowSteps ? "" : restartDefault}" data-count="${allowable.length}">${esc(ofGoal || !flowSteps ? UI.translate("These are false positives: let them through") : fillSecret("These are false positives: let them through and redo the {role} step"))}</button>` : ""}
        ${ofGoal ? `<p class="note-muted">${esc(UI.translate("Then carry on from the goal page."))}</p>` : ""}`
      : `<p>${esc(UI.translate("Which lines matched was not recorded. Look at the step's changes again (nothing is run); if that finds nothing, run the step once more."))}</p>
        <button class="btn small primary" type="button" id="task-secret-find" data-execution="${esc(lastExecution.id)}">${esc(UI.translate("Show which lines stopped it"))}</button>
        ${!ofGoal && flowSteps && canCompose ? `<button class="btn small" type="button" id="task-secret-rerun" data-step="${restartDefault}">${esc(fillSecret("Run the {role} step again to see the lines"))}</button>` : ""}`}</div>` : "";
    const TOOL_NAMES = { codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)", chatgpt: "ChatGPT" };
    const canSwitch = Boolean(flowSteps) && !terminal && !control.stop_requested && !/^GOAL-\d+-/.test(taskId);
    const toolsLine = canSwitch && flowSteps.some((_, index) => stepTool(index))
      ? `<p class="task-tools"><span>${esc(UI.translate("This task's AI tools (fixed when it started)"))}：</span>${[...new Set(flowSteps)].map((step) => `<span class="task-tool"><span data-no-i18n>${esc(roleTitle(step))}</span> · <strong data-no-i18n>${esc(TOOL_NAMES[stepTool(flowSteps.indexOf(step))] || "")}</strong></span>`).join("")}<button class="btn small" type="button" id="task-change-tool">${esc(UI.translate("Change AI tool"))}</button></p>` : "";
    const switchChoices = canSwitch ? [...new Set(flowSteps)].map((step) => {
      const index = flowSteps.indexOf(step);
      const detail = workflow.steps_detail?.[index] || {};
      return { role: step, name: roleTitle(step), tool: stepTool(index), model: detail.model || "", effort: detail.effort || "" };
    }) : [];
    const busyRole = runningExecution ? runningExecution.role_ref || runningExecution.role : "";
    const closeButton = !["COMPLETED", "DELIVERED_WITH_ISSUES", "EXPERIENCE_RUNNING", "CANCELLED", "REJECTED"].includes(status.state) && !control.stop_requested ? `<button class="btn small" id="task-close" type="button" title="${esc(UI.translate("End this task as finished, by your own decision"))}">${esc(UI.translate("Close task"))}</button>` : "";
    const stopButton = canMessage ? `<button class="btn small danger" id="task-stop">${esc(UI.translate("Stop task"))}</button>` : "";
    // A step of a goal is deleted with its goal, never by itself.
    const deleteButton = status.state !== "EXPERIENCE_RUNNING" && !/^GOAL-\d+-/.test(taskId) ? `<button class="btn small danger" id="task-delete">${esc(UI.translate("Delete task"))}</button>` : "";
    const moreActions = [
      [closeButton, "Mark this task finished without running the remaining steps."],
      [stopButton, "Cancel the work and keep its history."],
      [deleteButton, "Remove the task and its history."]
    ].filter(([button]) => button).map(([button, note]) =>
      `<div>${button}<span>${esc(UI.translate(note))}</span></div>`).join("");
    const actions = pauseButton + (moreActions
      ? `<details class="task-more"><summary class="btn small">${esc(UI.translate("More actions"))}</summary><div>${moreActions}</div></details>` : "");
    const testRows = artifacts.filter((a) => /\/executions\/TEST-[^/]+\/TEST-RESULT\.md$/.test(a.path));
    // Documents the steps handed over (the specification, or an everyday team's research, plan,
    // draft...), newest first; the code cards below only matter when something changes code.
    const docRole = (path) => { const m = path.match(/\/(SPEC|([A-Z]{2})-DOCUMENT)\.md$/); return m ? (m[1] === "SPEC" ? "SW" : m[2]) : null; };
    const deliverables = artifacts.filter((a) => docRole(a.path)).sort((a, b) => String(b.created).localeCompare(String(a.created)));
    const touchesCode = !flowSteps || flowSteps.some((role) => ["RD", "SD/RD"].includes(baseOfRole(role)));
    activeTouchesCode = touchesCode;
    const deliverableCard = deliverables.length ? `<section class="task-result-card spec-card"><h2>${esc(UI.translate(touchesCode ? "Documents from each step" : "Results"))}</h2><p class="muted">${esc(UI.translate("Newest first. Each step hands its document to the next."))}</p>${deliverables.map((a, index) => `<details ${index === 0 ? "open" : ""}><summary><strong data-no-i18n>${esc(roleName(docRole(a.path)))}</strong> · ${esc(UI.translate(TASK_ROLE_LABELS[docRole(a.path)] || "Result"))}</summary><pre class="mono task-spec">${esc(a.content || "")}</pre></details>`).join("")}</section>` : "";
    const latestTest = testRows.at(-1);
    return {
      events, control, canMessage: canCompose, restartable: Boolean(flowSteps), terminal, typing: typingIds.size > 0,
      switchChoices, busyRole, toolsLine, localOnly: workflow.project_chat, availableProviders: settings?.available_providers || {},
      signature: taskSignature(status, timeline),
      pill: { text: UI.translate(displayState), tone: stateTone },
      actions,
      hideRedo: !doneRoles.size || Boolean(gateDecision?.question),
      steps: steps.map(([, done]) => done),
      nextText: (secretStop ? `secret:${lastExecution.id}:${matches.length}|` : "") + (signInTool ? `signin:${signInTool}:${restartDefault}|` : "") + (badModel ? `model:${badModel.model}:${restartDefault}|` : "") + (testCard ? `tests:${testCardState}:${control.host_test_stage || ""}|` : "") + (waitingNote ? `waiting:${waitingKind}:${upcomingIndex}:${runningExecution?.id || ""}:${stepTool(upcomingIndex)}|` : "") + (handoff.next_action && !terminal ? handoff.next_action + (gateDecision ? `|${gateDecision.escalation_id}` : "") + (driftSteps.length ? `|drift:${driftSteps.map((step) => step.step_id).join(",")}` : "") : ""),
      hasGateDecision: Boolean(gateDecision) || driftSteps.length > 0 || Boolean(waitingNote) || Boolean(testCard) || Boolean(reviewCard) || Boolean(signInCard) || Boolean(badCard) || Boolean(secretCard),
      workflowRoles: flowSteps ? [...new Set(flowSteps)] : null,
      head: `<div><a class="task-back" href="#/p/${encodeURIComponent(id)}/tasks">← ${esc(UI.translate("Back to tasks"))}</a>${
        /^GOAL-\d+-/.test(taskId) ? ` <a class="task-back" href="#/p/${encodeURIComponent(id)}/tasks/${encodeURIComponent(taskId.match(/^GOAL-\d+/)[0])}">${esc(UI.translate("Back to the goal"))}</a>` : ""}<h1>${esc(UI.translate("Task discussion"))}</h1>${status.title ? `<p class="task-title" data-no-i18n>${esc(status.title)}</p>` : ""}<div class="task-identifiers"><span>${esc(id)}</span><span class="mono">${esc(taskId)}</span><span class="pill ${stateTone}">${esc(UI.translate(displayState))}</span></div>${workflowLine}${toolsLine}</div><div class="task-head-actions">${actions}</div>`,
      current: waitingKind && upcomingIndex >= 0 ? upcomingIndex : -1, currentKind: waitingKind === "running" ? "running" : "waiting",
      progress: steps.map(([name, done], index) => `<span class="conversation-step ${done ? "done" : ""}${waitingKind && index === upcomingIndex ? (waitingKind === "running" ? " current running" : " current waiting") : ""}"${waitingKind && index === upcomingIndex && waitingNote ? ` title="${esc(UI.translate(waitingNote[0]))}"` : ""}><i aria-hidden="true"></i>${esc(UI.translate(name))}</span>`).join(""),
      feed: taskConversation(events, typingIds) + (testsRunning && !live.length
        ? `<div class="chat-round-divider" role="status" data-key="host-test-active">${esc(UI.translate(testStage || "The host tests are running"))} ${esc(testStarted)} · ${testProgress} ${esc(afterTest)}</div>` : transfer
        ? `<div class="chat-round-divider" role="status" data-key="saved-handoff">${esc(transfer.join(" "))}</div>` : ""),
      paused: Boolean(control.paused && canMessage),
      restartPicker: flowSteps ? `<fieldset class="restart-picker" ${canCompose ? "" : "disabled"}><legend>${esc(UI.translate("Who should redo it?"))}</legend><div class="restart-chips">${flowSteps.map((role, index) => `<label class="restart-chip"><input type="radio" name="restart-step" value="${index}" data-role="${esc(role)}" ${index === restartDefault ? "checked" : ""}><span class="restart-chip-body"><span class="chat-avatar av-${roleAvatarTone(role)}" aria-hidden="true">${roleAvatarIcon(role).replace('width="18" height="18"', 'width="16" height="16"')}</span><span class="restart-chip-name"><i>${index + 1}</i><span data-no-i18n>${esc(roleTitle(role))}</span></span></span></label>`).join("")}</div></fieldset>` : "",
      next: driftCard + reviewCard + (signInCard || badCard || secretCard || testCard + (testsRunning && testCard ? "" : gateCard || (waitingNote ? `<div class="task-next waiting ${waitingKind}"><strong>${esc(UI.translate(waitingNote[0]))}</strong><p>${esc(UI.translate(waitingNote[1]))}</p>${["pm","handoff"].includes(waitingKind) ? `<div data-handoff-id="${esc(handoffId)}"><a class="btn small" href="#/settings/chatgpt">${esc(UI.translate("Connect ChatGPT"))}</a></div>` : ""}${waitingKind === "running" && runningExecution ? window.cccAlive.html(id, taskId, UI, esc) : ""}${["running", "pm"].includes(waitingKind) && canSwitch && stepTool(upcomingIndex) ? `<button class="btn small" type="button" data-change-tool>${esc(UI.translate("Use another AI for this step (now {tool})").replace("{tool}", TOOL_NAMES[stepTool(upcomingIndex)] || stepTool(upcomingIndex)))}</button>` : ""}${waitingKind === "retry" && canMessage ? `<button class="btn small primary" type="button" id="task-resume-dispatch">${esc(UI.translate("Start it again"))}</button>` : ""}</div>` : handoff.next_action && !terminal ? `<div class="task-next ${control.paused ? "paused" : ""}"><strong>${esc(UI.translate(control.paused ? "Paused: waiting for you" : "Next step"))}</strong><p>${esc(UI.system(handoff.next_action, "Details are available in the technical record."))}</p>${control.paused && canMessage ? `<button class="btn small primary" type="button" id="task-resume-inline">${esc(UI.translate("Continue work"))}</button>` : ""}</div>` : ""))),
      designDirection: window.cccExperience.direction(status.design_direction, esc),
      experienceStep: window.cccExperience.step(status.experience, esc),
      results: `${window.cccExperience.html(id, status.experience, esc)}${deliverableCard}${touchesCode ? `<section class="task-results">
      <div class="task-result-card"><h2>${esc(UI.translate("Changed files and diff"))}</h2>${changesUi.html(`${id}/${taskId}`, changes)}</div>
      <div class="task-result-card"><h2>${esc(UI.translate("Host test evidence"))}</h2><p class="muted">${esc(UI.translate("Run by the host on this machine — never taken from the agent's own word."))}</p>${verificationLine(brief.tests)}${latestTest ? `<details><summary>${esc(UI.translate("View saved test result"))}</summary><pre class="mono">${esc(latestTest.content)}</pre></details>` : `<p class="muted">${esc(UI.translate("No host test evidence yet."))}</p>`}</div>
    </section>` : ""}`,
      technical: `<div class="task-technical">${providerSwitchCard(events, status)}<section class="task-result-card"><h2>${esc(UI.translate("Execution history"))}</h2>${(status.executions || []).length ? `<ul class="run-list">${(status.executions || []).map((e) => `<li><span>${esc(e.role_name || roleName(e.role_ref || e.role))}</span><span class="run-status">${esc(UI.translate(e.status))}</span>${e.error ? `<span class="run-error">${esc(UI.error(e.error))}</span>` : ""}</li>`).join("")}</ul>` : `<p class="muted">${esc(UI.translate("No executions yet."))}</p>`}</section><section class="task-result-card"><h2>${esc(UI.translate("Hand off to another AI"))}</h2>${handoffPanelHtml(`${id}/${taskId}`, taskSignature(data.status, data.timeline))}</section></div>`,
    };
  }

  // Bring the conversation up to date without rebuilding it. Existing messages stay put,
  // new ones are inserted where they belong, and a finished "typing" bubble hands its exact
  // slot to the message that replaces it (like a chat app), so nothing blinks or jumps.
  function patchFeed(feed, html) {
    const template = document.createElement("template");
    template.innerHTML = html;
    const incoming = [...template.content.children];
    incoming.forEach((el) => UI.localize(el));
    const keyOf = (el) => el.dataset.key || el.dataset.eventId || "";
    const live = [...feed.children];
    if (incoming.some((el) => !keyOf(el)) || live.some((el) => !keyOf(el))) {
      feed.innerHTML = html;
      UI.localize(feed);
      return true;
    }
    const liveByKey = new Map(live.map((el) => [keyOf(el), el]));
    const incomingKeys = new Set(incoming.map(keyOf));
    const strip = (el) => el.outerHTML.replace(/ is-(entering|settling)/g, "");
    let slotTaken = false;
    const finalOrder = incoming.map((node) => {
      const existing = liveByKey.get(keyOf(node));
      if (existing) return strip(existing) === strip(node) ? existing : node;
      const taken = !slotTaken && node.classList.contains("chat-post") && !node.classList.contains("is-typing")
        && live.some((el) => el.classList.contains("is-typing") && !incomingKeys.has(keyOf(el)));
      if (taken) slotTaken = true;
      enter(node, taken ? "is-settling" : "is-entering");
      return node;
    });
    return applyOrder(feed, finalOrder);
  }

  // Make `container`'s children exactly `finalOrder`, touching only what differs: nodes that
  // are already in place are left alone, the rest are inserted or removed.
  function applyOrder(container, finalOrder) {
    let changed = false;
    const keep = new Set(finalOrder);
    // Drop what disappeared first, otherwise it would sit in the way and make every node
    // after it look "moved" (and re-played its entrance animation).
    [...container.children].forEach((el) => { if (!keep.has(el)) { el.remove(); changed = true; } });
    let ref = container.firstElementChild;
    for (const el of finalOrder) {
      if (el === ref) { ref = ref.nextElementSibling; continue; }
      container.insertBefore(el, ref);
      changed = true;
    }
    return changed;
  }

  // Play an entrance animation once; the class is removed afterwards so a later move of the
  // same node cannot replay it.
  function enter(node, className) {
    node.classList.add(className);
    node.addEventListener("animationend", () => node.classList.remove(className), { once: true });
  }

  // "New messages" button for a chat feed the person has scrolled away from the end of.
  function showNewMessagesHint(feed) {
    const room = feed.closest(".task-conversation-room");
    if (!room) return;
    let hint = room.querySelector(".feed-new-hint");
    if (!hint) {
      hint = document.createElement("button");
      hint.type = "button";
      hint.className = "feed-new-hint btn small primary";
      hint.textContent = UI.translate("New messages");
      hint.onclick = () => { feed.scrollTo({ top: feed.scrollHeight }); hint.remove(); };
      feed.insertAdjacentElement("afterend", hint);
      feed.addEventListener("scroll", () => {
        if (feed.scrollHeight - feed.scrollTop - feed.clientHeight < 40) room.querySelector(".feed-new-hint")?.remove();
      });
    }
  }

  function confirmStopTask(taskBase, refresh) {
    showModal({
      title: "Stop this task?", body: "Stopping prevents further agent work. Changes already made to files will not be rolled back.",
      fields: [{ type: "textarea", label: "Reason (optional)", placeholder: "Why are you stopping this task?" }], danger: true,
      confirmLabel: "Stop task", onSubmit: async ([reason]) => { await api(`${taskBase}/stop`, { method: "POST", body: { reason } }); toast("Stop requested."); refresh(); },
    });
  }

  function confirmResumeDispatch(taskBase, refresh) {
    showModal({
      title: "Start the next step again?", body: "The hand-over to the next step was interrupted. This starts that step now, with the context already saved. Nothing else is re-sent.",
      confirmLabel: "Start it again",
      onSubmit: async () => {
        const result = await api(`${taskBase}/resume-dispatch`, { method: "POST", body: {} });
        if (result.resumed) toast("The next step is starting.");
        refresh();
      },
    });
    document.getElementById("modal-overlay").dataset.resumeBase = taskBase;
  }

  async function renderTaskDetail() {
    const gen = renderGen;
    const route = parseRoute();
    const id = route.project, taskId = route.sub;
    const isNewTaskRoute = taskDetailRoute !== `${id}/${taskId}`;
    if (isNewTaskRoute) {
      taskDetailRoute = `${id}/${taskId}`;
      taskDetailDraft = "";
    }
    const oldInput = document.getElementById("task-message");
    const oldFeed = document.querySelector(".conversation-feed");
    const oldFeedScroll = oldFeed?.scrollTop || 0;
    const wasAtBottom = !oldFeed || oldFeed.scrollHeight - oldFeed.scrollTop - oldFeed.clientHeight < 120;
    if (oldInput) taskDetailDraft = oldInput.value;
    const taskBase = `/projects/${encodeURIComponent(id)}/tasks/${encodeURIComponent(taskId)}`;
    layout(loadingView());
    const loaded = await fetchTaskView(id, taskId, taskBase);
    if (stale(gen)) return;
    if (loaded.error) { errorView(loaded.error); return; }
    if (loaded.mismatch) {
      renderTaskVersionMismatch(loaded.mismatch.status, id, taskId, loaded.mismatch.paths, loaded.mismatch.legacyExecutions);
      return;
    }
    let data = loaded.data;
    // Opening a finished task fresh: land on Results (the host test evidence) first,
    // not the conversation transcript — that's what "did it work" is answered by.
    if (isNewTaskRoute) {
      taskDetailPane = data.status.experience || data.status.state === "COMPLETED" ? "results" : "conversation";
      // "see what it changed" on a goal's card asks for the results directly
      try {
        if (sessionStorage.getItem("ccc_task_pane") === taskId) taskDetailPane = "results";
        sessionStorage.removeItem("ccc_task_pane");
      } catch (e) { /* storage can be blocked */ }
    }
    let parts = buildTaskParts(id, taskId, data);
    const conversationActive = taskDetailPane === "conversation";
    layout(`<div class="task-workspace">
      <header class="task-workspace-head">${parts.head}</header>
      <div class="conversation-progress" aria-label="${esc(UI.translate("Task progress"))}">${parts.progress}</div>
      <div data-xp-progress>${parts.experienceStep}</div>
      <div data-task-direction ${parts.designDirection ? "" : "hidden"}>${parts.designDirection}</div>
      <nav class="tabs task-main-tabs" role="tablist" aria-label="${esc(UI.translate("Task views"))}">
        <button class="tab ${taskDetailPane === "conversation" ? "active" : ""}" data-task-pane="conversation" role="tab" aria-selected="${taskDetailPane === "conversation"}">${esc(UI.translate("Work conversation"))}</button>
        <button class="tab ${taskDetailPane === "results" ? "active" : ""}" data-task-pane="results" role="tab" aria-selected="${taskDetailPane === "results"}">${esc(UI.translate("Results"))}</button>
        <button class="tab ${taskDetailPane === "technical" ? "active" : ""}" data-task-pane="technical" role="tab" aria-selected="${taskDetailPane === "technical"}">${esc(UI.translate("Technical record"))}</button>
      </nav>
      <div class="task-pane" data-pane="conversation" ${conversationActive ? "" : "hidden"}><div class="task-conversation-room">
        <div class="chat-room-bar"><div class="chat-room-title"><span class="chat-room-mark" aria-hidden="true">#</span><div><strong>${esc(UI.translate("Task meeting room"))}</strong><small>${esc(taskId)} · ${esc(UI.translate("Saved work conversation"))}</small></div></div><div class="chat-participants" aria-label="${esc(UI.translate("Meeting participants"))}">${chatParticipants(parts.workflowRoles)}</div></div>
        <div class="conversation-feed" role="log" aria-live="polite" aria-label="${esc(UI.translate("Work conversation"))}">${parts.feed}</div>
        <div class="task-next-slot">${parts.next}</div>
        <form class="task-composer" id="task-message-form"${parts.hideRedo ? " hidden" : ""}><label for="task-message">${esc(UI.translate(parts.restartable ? "What should change? (only to have a step done again)" : "Correction or instruction"))}</label><textarea id="task-message" rows="2" maxlength="8000" placeholder="${esc(UI.translate(parts.restartable ? "Tell that role what should change…" : "Tell the PM what should change…"))}" ${parts.canMessage ? "" : "disabled"}></textarea>${parts.restartable ? parts.restartPicker : ""}<div class="task-composer-foot">${parts.restartable ? "" : `<label class="task-check"><input type="checkbox" id="task-message-pause" checked ${parts.canMessage ? "" : "disabled"}> ${esc(UI.translate("Pause before the next agent"))}</label>`}<button class="btn primary" type="submit" id="task-message-send" ${parts.canMessage ? "" : "disabled"}>${parts.restartable ? "" : esc(UI.translate("Send correction"))}</button></div><p class="muted">${esc(UI.translate(parts.restartable ? "That role redoes its work with your note, and every step after it runs again." : "This records guidance for the workflow. It does not start a separate AI chat."))}</p></form>
      </div>
      </div>
      <div class="task-pane" data-pane="results" ${taskDetailPane !== "results" ? "hidden" : ""}>${parts.results}</div>
      <div class="task-pane" data-pane="technical" ${taskDetailPane !== "technical" ? "hidden" : ""}>${parts.technical}</div>
    </div>`);
    const messageInput = document.getElementById("task-message");
    if (messageInput) messageInput.value = taskDetailDraft;
    const feed = document.querySelector(".conversation-feed");
    if (feed) feed.scrollTop = wasAtBottom ? feed.scrollHeight : oldFeedScroll;

    // Handlers on parts that are rebuilt in place use `onclick`, so binding again replaces
    // the old handler instead of stacking a second one.
    // Handoff panel state for this task (see handoffPanelHtml above).
    const handoffKey = `${id}/${taskId}`;
    const handoffSignature = () => taskSignature(data.status, data.timeline);
    const bindHandoffPanel = () => {
      const panel = document.getElementById("task-continuation-panel");
      if (!panel) return;
      panel.onclick = (event) => {
        const choice = event.target.closest("[data-handoff-target]");
        if (choice) {
          requestHandoff(choice.dataset.handoffTarget);
          return;
        }
        if (event.target.closest("#task-handoff-copy") && handoffView?.text) {
          navigator.clipboard.writeText(handoffView.text).then(
            () => toast("Prompt copied."),
            () => toast("Could not copy. Select the text and copy it manually.", true),
          );
        }
      };
    };
    const paintHandoffPanel = (target) => {
      const current = document.getElementById("task-continuation-panel");
      if (!current) return;
      const hadFocus = current.contains(document.activeElement);
      current.outerHTML = handoffPanelHtml(handoffKey, handoffSignature());
      bindHandoffPanel();
      if (hadFocus && target) {
        document.querySelector(`#task-continuation-panel [data-handoff-target="${target}"]`)?.focus({ preventScroll: true });
      }
    };
    const requestHandoff = async (target) => {
      const started = { key: handoffKey, target, status: "loading", signature: handoffSignature(), text: "", error: "", generatedAt: "" };
      handoffView = started;
      paintHandoffPanel(target);
      try {
        const result = await api(`${taskBase}/continuation?target=${encodeURIComponent(target)}`);
        if (stale(gen) || handoffView !== started) return;
        handoffView = {
          ...started,
          status: "ready",
          text: result.text,
          generatedAt: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
        };
      } catch (err) {
        if (stale(gen) || handoffView !== started) return;
        handoffView = { ...started, status: "error", error: err.message };
      }
      paintHandoffPanel(target);
    };
    // Resolve the available tools once per visible handoff, never on every status poll.
    const offerTakeover = async panel => {
      const execution = panel.dataset.handoffId;
      if (!execution || panel.dataset.bound) return;
      panel.dataset.bound = "true";
      try {
        const options = await api(`/projects/${encodeURIComponent(id)}/chat-options`);
        const ready = await signedInTools(options);
        if (!options.writable || stale(gen) || !panel.isConnected) return;
        panel.innerHTML = aiHelp(options, ready, {route:"task",current:"chatgpt",takeover:true});
        panel.querySelectorAll("[data-use-ai]").forEach(button => {
          button.onclick = async () => {
            if (stale(gen) || !panel.isConnected || button.disabled) return;
            panel.querySelectorAll("button").forEach(b => { b.disabled = true; });
            button.textContent = UI.translate("Starting this step…");
            try {
              await api(`${taskBase}/take-over`, {method:"POST", body:{execution_id:execution,tool:button.dataset.useAi}});
            } catch (err) {
              if (!stale(gen)) toast(UI.error(err.message), true);
            } finally {
              if (!stale(gen)) {
                delete panel.dataset.bound;
                await refresh();
                if (panel.isConnected) offerTakeover(panel);
              }
            }
          };
        });
      } catch (err) {
        if (panel.isConnected) panel.insertAdjacentHTML("beforeend", `<p>${esc(UI.translate("Could not check local AI tools. Refresh the page to try again."))}</p>`);
      }
    };
    const bindDynamic = () => {
      const handoffPanel = document.querySelector(".task-next [data-handoff-id]");
      if (handoffPanel) offerTakeover(handoffPanel);
      const { control } = parts;
      bindChatDetailButtons(parts.events);
      const pauseResumeClick = async (event) => {
        const submitButton = event.currentTarget;
        submitButton.disabled = true;
        try { const result = await api(`${taskBase}/${control.paused ? "resume" : "pause"}`, { method: "POST" });
          if (control.paused && result.next_action) toast("Work can continue from the saved handoff.");
          else toast(control.paused ? "Work resumed." : "Pause requested.");
          refresh();
        } catch (err) { toast(err.message, true); submitButton.disabled = false; }
      };
      ["task-pause-resume", "task-resume-inline"].forEach((buttonId) => {
        const button = document.getElementById(buttonId);
        if (button) button.onclick = pauseResumeClick;
      });
      const resumeDispatch = document.getElementById("task-resume-dispatch");
      if (resumeDispatch) resumeDispatch.onclick = () => confirmResumeDispatch(taskBase, refresh);
      // The tool was signed out: once it is signed in again, one press redoes the step that did not run.
      const signInRedo = document.getElementById("task-signin-redo");
      if (signInRedo) signInRedo.onclick = async () => {
        signInRedo.disabled = true;
        try {
          await api(`${taskBase}/restart`, { method: "POST", body: { step: Number(signInRedo.dataset.step), content: UI.translate("The AI tool's sign-in had expired and has been renewed. Do this step again, carrying on from the files as they are.") } });
          toast("The step is starting again.");
          refresh();
        } catch (err) { toast(err.message, true); signInRedo.disabled = false; }
      };
      const modelRedo = document.getElementById("task-model-redo");
      if (modelRedo) modelRedo.onclick = async () => {
        modelRedo.disabled = true;
        try {
          await api(`${taskBase}/restart`, { method: "POST", body: { step: Number(modelRedo.dataset.step), content: UI.translate("The AI tool has been updated. Do this step again, carrying on from the files as they are.") } });
          toast("The step is starting again.");
          refresh();
        } catch (err) { toast(err.message, true); modelRedo.disabled = false; }
      };
      const secretAllow = document.getElementById("task-secret-allow");
      if (secretAllow) secretAllow.onclick = () => showModal({
        title: "Let these lines through?",
        body: UI.translate("{n} line(s) will pass the safety check from now on in this project: only that exact text, nothing else like it. A copy of them is kept in MemoWagon's records and may be read by the AI tools. Only confirm if none of them is a real secret.").replace("{n}", secretAllow.dataset.count),
        confirmLabel: "They are not secrets",
        onSubmit: async () => {
          await api(`${taskBase}/credentials/allow`, { method: "POST", body: { execution_id: secretAllow.dataset.execution } });
          if (secretAllow.dataset.step !== "") await api(`${taskBase}/restart`, { method: "POST", body: { step: Number(secretAllow.dataset.step), content: UI.translate("The safety check stopped your last attempt on lines that are not real secrets; the person has let them through. Carry on from the files as they are.") } });
          toast(secretAllow.dataset.step !== "" ? "Let through. The step is running again." : "Let through. Carry on from the goal page.");
          refresh();
        },
      });
      const secretFind = document.getElementById("task-secret-find");
      if (secretFind) secretFind.onclick = async () => {
        secretFind.disabled = true;
        try {
          const result = await api(`${taskBase}/credentials/find`, { method: "POST", body: { execution_id: secretFind.dataset.execution } });
          if (!result.found) toast("Nothing matches in the changes. It may have been in the step's report: run the step again.");
          refresh();
        } catch (err) { toast(err.message, true); }
        secretFind.disabled = false;
      };
      const secretRerun = document.getElementById("task-secret-rerun");
      if (secretRerun) secretRerun.onclick = async () => {
        secretRerun.disabled = true;
        try {
          await api(`${taskBase}/restart`, { method: "POST", body: { step: Number(secretRerun.dataset.step), content: UI.translate("Do this step again, carrying on from the files as they are. Do not write real passwords or keys.") } });
          refresh();
        } catch (err) { toast(err.message, true); secretRerun.disabled = false; }
      };
      window.cccSignIn.watch(api);
      window.cccAlive.watch(api, UI, esc);
      document.querySelectorAll("#task-change-tool, [data-change-tool]").forEach((changeTool) => { changeTool.onclick = () => {
        const choices = parts.switchChoices;
        const wanted = changeTool.dataset.role || parts.busyRole || (choices.find((item) => ["RD", "SD/RD"].includes(baseOfRole(item.role))) || choices[0]).role;
        teamUi.changeTaskTool({ choices, wanted, localOnly: parts.localOnly, availableProviders: parts.availableProviders, tool: changeTool.dataset.tool, avoid: changeTool.dataset.avoid }, async ({ role, tool, redo, model, effort }) => {
          const result = await api(`${taskBase}/tool`, { method: "POST", body: { role, tool, model, effort, redo_now: redo, note: UI.translate("The AI tool for this step was changed. Do it again, carrying on from the files as they are.") } });
          // a step that already failed is not "working now", so changing the tool does not start it by itself
          if (redo && !result.redone && changeTool.dataset.redoStep !== undefined) {
            await api(`${taskBase}/restart`, { method: "POST", body: { step: Number(changeTool.dataset.redoStep), content: UI.translate("The AI tool for this step was changed. Do it again, carrying on from the files as they are.") } });
            toast("The step is starting again.");
          } else toast(result.redone && tool === "chatgpt" ? "Changed. Now go back to your ChatGPT conversation and type “continue”." : "The tool was changed.");
          await refresh();      // the dialog closes on a page that shows the new tool: reopened, it must not offer the old one
        });
      }; });
      const runTests = document.getElementById("task-run-tests");
      if (runTests) runTests.onclick = () => showModal({
        title: "Run the host tests now?", body: "MemoWagon runs the project's tests on this computer, in this task's working copy, with the language and version set for the project. Tests run the project's own code, so this uses the project's write permission.",
        confirmLabel: "Run host tests",
        onSubmit: async () => { await api(`${taskBase}/run-tests`, { method: "POST", body: {} }); hostTestKickoff[`${id}/${taskId}`] = Date.now(); toast("The host tests are running."); await refresh(); setTimeout(refresh, 21000); },
      });
      document.querySelectorAll("#task-close, [data-close-task]").forEach((button) => { button.onclick = () => showModal({
        title: "Close this task?", body: "This marks the task finished, by your decision, and no more roles will be started. MemoWagon records that you closed it and keeps showing the real test result: it will not count as passed host tests. Changes already made to files stay as they are.",
        fields: [{ type: "textarea", label: "Note (optional)", placeholder: "For example: I ran the tests myself and they passed" }],
        confirmLabel: "Close task",
        onSubmit: async ([note]) => { await api(`${taskBase}/close`, { method: "POST", body: { note } }); toast("The task is closed."); await refresh(); },
      }); });
      const stopTask = document.getElementById("task-stop");
      if (stopTask) stopTask.onclick = () => confirmStopTask(taskBase, refresh);
      document.querySelectorAll("[data-drift-review]").forEach((button) => { button.onclick = () => {
        const step = (data.contract?.steps || []).find((item) => item.step_id === button.dataset.driftReview);
        if (step) reviewContractDrift(taskBase, step, refresh);
      }; });
      const inputForm = document.getElementById("task-input");
      if (inputForm) inputForm.onsubmit = async (event) => {
        event.preventDefault();
        const note = inputForm.querySelector("textarea").value.trim();
        if (!note) return toast("Please provide the missing information before continuing.");
        const button = inputForm.querySelector("button");
        const decision = inputForm.dataset.decision;
        button.disabled = true;
        try {
          await api(`${taskBase}/gate-decision`, { method: "POST", body: { decision, note } });
          refresh();
        } finally { button.disabled = false; }
      };
      document.querySelectorAll("[data-gate-decision]").forEach((button) => { button.onclick = () => {
        const decision = button.dataset.gateDecision;
        const copy = {
          proceed: ["Accept this work and continue?", "The reviewer's findings are overridden and the next step runs."],
          retry: ["Send this back once more?", "The step that made this work redoes it using the findings, then the gate runs again."],
          stop: ["Stop this task?", "Stopping prevents further agent work. Changes already made to files will not be rolled back."],
        }[decision];
        showModal({
          title: copy[0], body: copy[1], danger: decision === "stop",
          fields: [{ type: "textarea", label: "Note (optional)", placeholder: "Anything the next step should know" }],
          confirmLabel: decision === "proceed" ? "Accept as it is and continue" : decision === "retry" ? "Send back to fix once more" : "Stop task",
          onSubmit: async ([note]) => { await api(`${taskBase}/gate-decision`, { method: "POST", body: { decision, note } }); toast("Decision sent."); refresh(); },
        });
      }; });
      const deleteTask = document.getElementById("task-delete");
      if (deleteTask) deleteTask.onclick = () => confirmDeleteTask(id, taskId, () => navTo(`/p/${encodeURIComponent(id)}/tasks`), !REMOVABLE_STATES.has(status.state));
      bindHandoffPanel();
    };

    // Update the page in place: only what actually changed is touched.
    const patch = (next) => {
      const root = document.querySelector(".task-workspace");
      const room = root?.querySelector(".conversation-feed");
      if (!root || !room) return;
      const stick = room.scrollHeight - room.scrollTop - room.clientHeight < 120;
      const pill = root.querySelector(".task-identifiers .pill");
      if (pill && (pill.textContent !== next.pill.text || !pill.classList.contains(next.pill.tone))) {
        pill.className = `pill ${next.pill.tone}`;
        pill.textContent = next.pill.text;
      }
      if (parts.toolsLine !== next.toolsLine) {
        root.querySelector(".task-tools")?.remove();
        root.querySelector(".task-identifiers")?.parentElement.insertAdjacentHTML("beforeend", next.toolsLine);
        UI.localize(root.querySelector(".task-tools") || document.createElement("p"));
      }
      if (parts.actions !== next.actions) {
        const actions = root.querySelector(".task-head-actions");
        if (actions) { actions.innerHTML = next.actions; UI.localize(actions); }
      }
      root.querySelectorAll(".conversation-step").forEach((el, index) => {
        el.classList.toggle("done", Boolean(next.steps[index]));
        el.classList.toggle("current", index === next.current);
        el.classList.toggle("running", index === next.current && next.currentKind === "running");
        el.classList.toggle("waiting", index === next.current && next.currentKind === "waiting");
      });
      if (parts.designDirection !== next.designDirection) {
        const panel = root.querySelector("[data-task-direction]");
        panel.hidden = !next.designDirection;
        panel.innerHTML = next.designDirection;
      }
      if (parts.experienceStep !== next.experienceStep) root.querySelector("[data-xp-progress]").innerHTML = next.experienceStep;
      const slot = root.querySelector(".task-next-slot");
      const nextBody = slot?.querySelector(".task-next p");
      if (slot && (parts.nextText !== next.nextText || parts.paused !== next.paused)) {
        if (nextBody && next.nextText && !next.hasGateDecision && !parts.hasGateDecision && parts.paused === next.paused) nextBody.textContent = next.nextText;
        else { slot.innerHTML = next.next; UI.localize(slot); }
      }
      [['[data-pane="results"]', "results"], ['[data-pane="technical"]', "technical"]].forEach(([selector, key]) => {
        if (parts[key] === next[key]) return;
        const el = root.querySelector(selector);
        if (el && key === "results") window.cccMorph.morph(el, next[key], UI.localize);
        else if (el) { el.innerHTML = next[key]; UI.localize(el); }
      });
      const feedChanged = parts.feed !== next.feed && patchFeed(room, next.feed);
      const form = root.querySelector("#task-message-form");
      if (form) form.hidden = next.hideRedo;
      form?.querySelectorAll("textarea, input, button[type=submit]").forEach((el) => { el.disabled = !next.canMessage; });
      parts = next;
      bindDynamic();
      if (feedChanged && stick) room.scrollTo({ top: room.scrollHeight, behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      // Someone reading older messages is never pulled away: they get a button instead.
      else if (feedChanged) showNewMessagesHint(room);
    };
    async function refresh() {
      const epoch = check.epoch;
      const result = await fetchTaskView(id, taskId, taskBase);
      if (stale(gen) || epoch !== check.epoch || !result.data) return;
      data = result.data;
      patch(buildTaskParts(id, taskId, data));
    }

    bindDynamic();
    const resultsPane = document.querySelector('[data-pane="results"]');
    if (resultsPane) changesUi.bind(resultsPane, `${id}/${taskId}`, () => data.changes);
    document.querySelectorAll("[data-task-pane]").forEach((button) => button.addEventListener("click", () => {
      taskDetailPane = button.dataset.taskPane;
      document.querySelectorAll("[data-task-pane]").forEach((tab) => { tab.classList.toggle("active", tab === button); tab.setAttribute("aria-selected", String(tab === button)); });
      document.querySelectorAll("[data-pane]").forEach((pane) => { pane.hidden = pane.dataset.pane !== taskDetailPane; });
    }));
    const sendLabel = () => {
      const button = document.getElementById("task-message-send");
      const picked = document.querySelector('input[name="restart-step"]:checked');
      if (!button || !picked) return;
      button.innerHTML = `<span>${esc(UI.translate("Send my note and have"))}</span><strong data-no-i18n>${esc(roleTitle(picked.dataset.role))}</strong><span>${esc(UI.translate("redo it"))}</span>`;
    };
    sendLabel();
    document.querySelectorAll('input[name="restart-step"]').forEach((radio) => radio.addEventListener("change", sendLabel));
    document.getElementById("task-message-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const content = messageInput.value.trim();
      if (!content) { messageInput.focus(); return; }
      const button = event.currentTarget.querySelector('button[type="submit"]'); button.disabled = true;
      try {
        if (parts.restartable) {
          const step = Number(document.querySelector('input[name="restart-step"]:checked').value);
          const result = await api(`${taskBase}/restart`, { method: "POST", body: { step, content } });
          taskDetailDraft = ""; messageInput.value = "";
          toast(`${roleName(result.role)}: ${result.greeting}`);
        } else {
          await api(`${taskBase}/messages`, { method: "POST", body: { content, pause: document.getElementById("task-message-pause").checked } });
          taskDetailDraft = ""; messageInput.value = "";
          toast(document.getElementById("task-message-pause").checked ? "Correction saved. The task is paused: press Continue work to send it to the next agent." : "Correction saved for the workflow.");
        }
        button.disabled = false; refresh();
      } catch (err) { toast(err.message, true); button.disabled = false; }
    });
    const check = watchExperience(gen, taskBase, status => {
      data = {...data, status};
      patch(buildTaskParts(id, taskId, data));
      return status.experience;
    });
    let baseline = parts.signature;
    // Failed polls keep the page as it is and retry; a changed task is patched in place by refresh().
    livePoll(gen, async () => {
      if (check.active) return;
      const epoch = check.epoch;
      const [freshStatus, freshTimeline] = await Promise.all([api(taskBase), api(`${taskBase}/timeline`)]);
      if (epoch !== check.epoch) return;
      if (!stale(gen) && freshStatus.brief?.control?.host_test_running) {
        const update = hostTestUpdate(freshStatus.brief.control);
        document.querySelectorAll("[data-host-progress]").forEach(el => { el.textContent = update; });
      }
      const serialized = taskSignature(freshStatus, freshTimeline);
      if (!stale(gen) && serialized !== baseline) { baseline = serialized; await refresh(); }
    });
  }

  function linkify(lines) {
    return lines
      .map((line) => esc(line).replace(/(https?:\/\/[^\s]+)/g, (url) => `<a href="${url}" target="_blank" rel="noopener">${url}</a>`))
      .join("\n");
  }

  function providerCardHtml(provider, label, info, login) {
    const running = login.state === "running";
    const installed = !!info.installed;
    const loggedIn = !!info.logged_in;
    const pill = running
      ? `<span class="pill accent">${esc(UI.translate("Signing in…"))}</span>`
      : !installed
        ? `<span class="pill neutral">${esc(UI.translate("Not installed"))}</span>`
        : loggedIn
          ? `<span class="pill positive">${esc(UI.translate(provider === "gemini" ? "Login configured" : "Signed in"))}</span>`
          : `<span class="pill warning">${esc(UI.translate("Not signed in"))}</span>`;
    const actions = running
      ? `<button class="btn small ghost" data-provider-action="cancel">${esc(UI.translate("Cancel sign-in"))}</button>`
      : !installed
        ? `<button class="btn small primary" data-provider-action="install">${esc(UI.translate("Install"))}</button>`
        : loggedIn ? "" : `<button class="btn small primary" data-provider-action="login">${esc(UI.translate("Sign in"))}</button>`;
    const hint = login.error
      ? `<div class="hint" style="color:var(--negative)">${esc(provider === "gemini" ? UI.translate(login.error) : UI.error(login.error))}</div>`
      : installed && info.hint ? `<div class="hint">${esc(UI.translate(info.hint))}</div>` : "";
    const log = running && provider !== "gemini"
      ? `<div class="provider-login-log log-panel">${login.log && login.log.length ? linkify(login.log) : `<span class="muted-line">${esc(UI.translate("Waiting for output…"))}</span>`}</div>`
      : "";
    const inputRow = running && provider !== "gemini"
      ? `<div class="provider-login-input">
           <input type="text" class="mono" data-provider-input placeholder="${esc(UI.translate("If sign-in asked you to paste something back, type it here and press Enter"))}" autocomplete="off" />
           <button class="btn small" data-provider-action="send">${esc(UI.translate("Send"))}</button>
         </div>`
      : "";
    return `
      <div class="provider-login" data-provider="${esc(provider)}">
        <div class="provider-login-head"><strong>${esc(label)}</strong>${pill}${actions}</div>
        ${hint}
        ${installed && !running ? `<div data-cli-version>${esc(UI.translate("Checking…"))}</div>` : ""}
        ${installed && !running ? `<details class="cli-more"><summary>${esc(UI.translate("Installation details and removal"))}</summary>
          <div data-cli-times class="cli-versions hint"></div>
          <button class="btn small danger" data-provider-action="uninstall">${esc(UI.translate("Uninstall"))}</button>
        </details>` : ""}
        ${running ? `<p class="hint">${esc(UI.translate(provider === "gemini" ? "Finish Google sign-in in the browser on this computer. If no browser opens, run gemini in a terminal." : "If this computer has no browser, open the sign-in link on another device."))}</p>` : ""}
        ${log}
        ${inputRow}
      </div>
    `;
  }

  // Serialize manual installs across cards. A failed install must also release the next one.
  const cliInstalls = new Map();
  function queueCliUpdate(provider, path, box) {
    if (cliInstalls.has(provider)) return cliInstalls.get(provider);
    const previous = Array.from(cliInstalls.values()).pop();
    if (previous) box.textContent = UI.translate("Queued. This update will start when the other CLI finishes.");
    const install = async () => {
      box.textContent = UI.translate("Updating CLI…");
      return api(path, { method: "POST", body: {} });
    };
    const pending = (previous ? previous.then(install, install) : install())
      .finally(() => cliInstalls.delete(provider));
    cliInstalls.set(provider, pending);
    return pending;
  }

  function bindCliVersion(gen, provider, el) {
    const box = el.querySelector("[data-cli-version]");
    if (!box) return;
    const path = `/connect/providers/${provider}/version`;
    const T = (s) => esc(UI.translate(s));
    const time = (s) => s ? esc(new Date(s).toLocaleString(UI.getLocale())) : "—";
    const results = {
      updated: "CLI updated. Refreshing the model list.",
      busy: "A task, sign-in or update is running. Try again when it finishes.",
      external: "Use the original installer to update this copy, then check again.",
      unchanged: "The version did not change. Check your installer and release channel.",
      unknown: "Could not read the installed version. Check the installation and try again.",
      failed: "Update failed. Check your network and installation permissions, then try again.",
    };
    let busy = false;
    async function load(action = "status", enabled) {
      if (busy || !box.isConnected || stale(gen)) return;
      busy = true;
      const buttons = (action === "update" ? el : box).querySelectorAll("button, input");
      buttons.forEach((b) => { b.disabled = true; });
      box.setAttribute("aria-busy", "true");
      try {
        const response = action === "update" ? await queueCliUpdate(provider, path, box)
          : await api(path + (action === "refresh" ? "?refresh=1" : ""),
            action === "auto" ? { method: "POST", body: { auto: enabled } } : { timeout: 25000 });
        const info = response.result ? response.info || await api(path, { timeout: 25000 }) : response;
        if (response.result === "updated" || action === "refresh" || (box.dataset.version && box.dataset.version !== info.current)) {
          teamUi.refreshModels();
        }
        if (!box.isConnected || stale(gen)) return;
        box.dataset.version = info.current || "";
        const notice = results[response.result] || (!info.current ? results.unknown
          : !info.latest ? "Could not check for a newer release. You can still use the installed version."
          : info.newer ? "An update is available." : "No newer release found.");
        const external = info.kind === "external";
        const installer = {brew:"Homebrew", npm:"npm", winget:"WinGet"}[info.kind];
        el.querySelector("[data-cli-times]").innerHTML = `
          <span>${T("CLI file updated")} <time data-no-i18n>${time(info.file_time)}</time></span>
          <span>${T("Last checked")} <time data-no-i18n>${time(info.checked_at)}</time></span>`;
        box.innerHTML = `
          <div class="cli-summary">
            <div class="cli-versions">
              <span>${T("Installed version")} <strong data-no-i18n>${esc(info.current || "—")}</strong></span>
              ${info.latest && info.current !== info.latest ? `<span>${T("Latest release")} <strong data-no-i18n>${esc(info.latest)}</strong></span>` : ""}
            </div>
            <div class="provider-login-actions">
              ${!external && info.current && (info.newer || !info.latest) ? `<button class="btn small primary" data-cli-update>${T("Update CLI")}${installer ? " · " + esc(installer) : ""}</button>` : ""}
              <button class="btn small" data-cli-check>${T("Check again")}</button>
            </div>
          </div>
          <div role="status" class="hint">${T(notice)}</div>
          ${external ? `<div class="hint">${T(results.external)}</div>` : `<label class="checkbox-row"><input type="checkbox" data-cli-auto ${info.auto ? "checked" : ""} />${T("Automatically update when idle")}</label>`}`;
        box.querySelector("[data-cli-update]")?.addEventListener("click", () => load("update"));
        box.querySelector("[data-cli-auto]")?.addEventListener("change", (e) => load("auto", e.target.checked));
      } catch (_) {
        box.innerHTML = `<div class="hint" role="alert">${T("Could not read the CLI status. Please check again.")}</div><button class="btn small" data-cli-check>${T("Check again")}</button>`;
      } finally {
        box.querySelector("[data-cli-check]")?.addEventListener("click", () => load("refresh"));
        buttons.forEach((b) => { b.disabled = false; });
        box.removeAttribute("aria-busy");
        busy = false;
      }
    }
    box.checkVersion = () => load();
    load();
  }

  function bindProviderCard(gen, provider, label, el) {
    bindCliVersion(gen, provider, el);
    el.querySelector('[data-provider-action="install"]')?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      button.innerHTML = `<span class="spinner small"></span> ${esc(UI.translate("Installing…"))}`;
      try {
        await api(`/connect/providers/${provider}/install`, { method: "POST" });
        const fresh = await api("/connect/providers");
        if (stale(gen)) return;
        providerInfoCache = fresh.providers || {};
        teamUi.refreshModels();
        toast(`${label}: ${UI.translate("installed")}`);
        renderProviderLogin(gen, provider, label);
      } catch (err) { toast(err.message, true); button.disabled = false; }
    });
    el.querySelector('[data-provider-action="login"]')?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        await api(`/connect/providers/${provider}/login`, { method: "POST" });
        if (stale(gen)) return;
        renderProviderLogin(gen, provider, label);
      } catch (err) { toast(err.message, true); button.disabled = false; }
    });
    el.querySelector('[data-provider-action="cancel"]')?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        await api(`/connect/providers/${provider}/login/cancel`, { method: "POST" });
        if (stale(gen)) return;
        renderProviderLogin(gen, provider, label);
      } catch (err) { toast(err.message, true); button.disabled = false; }
    });
    el.querySelector('[data-provider-action="uninstall"]')?.addEventListener("click", () => {
      showModal({
        title: `${UI.translate("Uninstall")} ${label}`,
        body: UI.translate("This runs npm uninstall -g for the CLI MemoWagon installed. A copy installed another way (Homebrew, the official installer, ...) is left alone and this will say so."),
        danger: true,
        confirmLabel: UI.translate("Uninstall"),
        onSubmit: async () => {
          const result = await api(`/connect/providers/${provider}/uninstall`, { method: "POST" });
          const fresh = await api("/connect/providers");
          if (stale(gen)) return;
          providerInfoCache = fresh.providers || {};
          teamUi.refreshModels();
          toast(result.still_present ? result.hint : `${label}: ${UI.translate("uninstalled")}`, !!result.still_present);
          renderProviderLogin(gen, provider, label);
        },
      });
    });
    const sendInput = async () => {
      const input = el.querySelector("[data-provider-input]");
      if (!input || !input.value) return;
      const value = input.value;
      input.value = "";
      try { await api(`/connect/providers/${provider}/login/input`, { method: "POST", body: { text: value } }); }
      catch (err) { toast(err.message, true); }
    };
    el.querySelector('[data-provider-action="send"]')?.addEventListener("click", sendInput);
    el.querySelector("[data-provider-input]")?.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing && event.keyCode !== 229) { event.preventDefault(); sendInput(); }
    });
  }

  function renderProviderLogin(gen, provider, label) {
    const el = document.getElementById(`provider-login-${provider}`);
    if (!el) return;
    api(`/connect/providers/${provider}/login`).then((login) => {
      if (stale(gen)) return;
      el.innerHTML = providerCardHtml(provider, label, providerInfoCache[provider] || {}, login);
      bindProviderCard(gen, provider, label, el);
      if (parseRoute().sub === "cli-" + provider && !el.closest("[hidden]")) {
        const target = el.querySelector('[data-provider-action="login"], [data-provider-action="install"]') || el;
        target.focus({preventScroll:true});
        el.scrollIntoView({block:"center"});
      }
      if (login.state === "success") window.cccExperience.resume();
      if (login.state !== "running") return;
      const intervalId = setInterval(async () => {
        if (stale(gen)) { clearInterval(intervalId); return; }
        let fresh;
        try { fresh = await api(`/connect/providers/${provider}/login`); } catch (e) { return; }
        if (stale(gen)) { clearInterval(intervalId); return; }
        const logPanel = el.querySelector(".provider-login-log");
        if (logPanel) {
          // Follow the output only while the person is reading its end.
          const atEnd = logPanel.scrollHeight - logPanel.scrollTop - logPanel.clientHeight < 24;
          const html = fresh.log && fresh.log.length ? linkify(fresh.log) : `<span class="muted-line">${esc(UI.translate("Waiting for output…"))}</span>`;
          if (logPanel.dataset.shown !== html) {
            const before = logPanel.scrollTop;
            logPanel.innerHTML = html;
            logPanel.dataset.shown = html;
            logPanel.scrollTop = atEnd ? logPanel.scrollHeight : before;
          }
        }
        if (fresh.state === "running") return;
        clearInterval(intervalId);
        try {
          const freshProviders = await api("/connect/providers");
          if (!stale(gen)) providerInfoCache = freshProviders.providers || {};
        } catch (e) {}
        if (stale(gen)) return;
        el.innerHTML = providerCardHtml(provider, label, providerInfoCache[provider] || {}, fresh);
        bindProviderCard(gen, provider, label, el);
        if (providerInfoCache[provider]?.logged_in) window.cccExperience.resume();
      }, 1500);
      trackTimer(intervalId);
    }).catch(() => {
      el.innerHTML = providerCardHtml(provider, label, providerInfoCache[provider] || {}, { state: "idle", log: [], error: null });
      bindProviderCard(gen, provider, label, el);
    });
  }

  // A key is hidden by style, not by type="password": for a password field the browser offers to save and fill
  // it like a website login, and asks the person to prove who they are each time.
  const SECRET_FIELD = window.CSS?.supports?.("-webkit-text-security", "disc")
    ? 'type="text" class="mono secret-text" autocomplete="off"' : 'type="password" autocomplete="new-password"';

  // Keep the forms mounted while switching sections so drafts and sign-in sessions survive.
  const SETTINGS_SECTIONS = [
    ["set-chatgpt", "ChatGPT", "chatgpt"],
    ["set-chat", "Claude · Gemini", ""],
    ["set-cli", "Local CLI", "cli"],
    ["set-assistant", "Built-in assistant", "assistant"],
    ["set-backup", "Backup", ""],
  ];
  const settingsGuideHtml = () => `<section class="settings-guide" aria-labelledby="guide-title">
      <div class="settings-guide-head"><div><h2 id="guide-title">Where do I start?</h2><p>Choose what you want to set up.</p></div>
        <button class="btn small ghost" type="button" id="guide-hide">Hide this guide</button></div>
      <div class="settings-guide-grid">
        ${[["set-chatgpt", "chatgpt", "I want to work through ChatGPT", "Link this computer to ChatGPT once."],
           ["set-chat", "", "I use Claude or Gemini chat", "Connect a chat app through MCP."],
           ["set-cli", "cli", "I want to use a CLI", "Install one tool and sign in. Gemini CLI is an optional beta."],
           ["set-assistant", "assistant", "I use Copilot or an API", "Use the built-in assistant with a Copilot or API model."]].map(([id, key, title, text]) =>
          `<button type="button" class="guide-choice" data-jump="${id}">${key ? `<span class="guide-dot" data-guide="${key}"></span>` : ""}<strong>${title}</strong><span class="muted">${text}</span><em data-guide-text="${key}"></em></button>`).join("")}
      </div></section>`;

  async function renderConnect(section) {
    const gen = renderGen;
    layout(loadingView());
    let status;
    try { status = await api("/connect/status"); }
    catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    lastConnectStatus = status;
    paintConnectDot();
    const focusTool = /^cli-(codex|claude|gemini)$/.exec(section)?.[1];
    if (focusTool) section = "cli";
    let guideHidden = Boolean(section);
    try { guideHidden ||= localStorage.getItem("ccc_settings_guide_hidden") === "yes"; } catch (e) {}
    let activeSection = SETTINGS_SECTIONS.find(([id]) => id === `set-${section}`)?.[0] || "set-chatgpt";
    let assistantNow = null;       // what the built-in assistant section last reported about itself
    const panel = id => `class="settings-section" id="${id}"${activeSection === id ? "" : " hidden"}`;
    const pageHtml = () => {
    const live = status.state === "connected" || status.state === "starting" || status.state === "stopping";
    const dotCls = status.state === "connected" ? "on" : status.state === "error" ? "err" : status.state === "starting" || status.state === "stopping" ? "pending" : "";
    const savedConnections = status.saved_connections || [];
      return `
      <div class="title-row">
        <div><h1>Settings</h1><div class="sub">Connect a chat app or choose which tools run your tasks.</div></div>
        <div class="title-actions">${guideHidden ? `<button class="btn small" type="button" id="guide-show">Show the guide</button>` : ""}</div>
      </div>
      <div id="settings-guide-slot">${guideHidden ? "" : settingsGuideHtml()}</div>
      <nav class="settings-nav" aria-label="Settings sections">${SETTINGS_SECTIONS.map(([id, label, key]) =>
        `<button type="button" class="settings-nav-item" aria-controls="${id}" data-jump="${id}"${activeSection === id ? ' aria-current="true"' : ""}>${key ? `<span class="guide-dot" data-guide="${key}"></span>` : ""}${label}</button>`).join("")}</nav>
      <div class="settings-sections">
      <section ${panel("set-chat")}>
        ${pageCard("link", "Claude & Gemini chat", "Use the same projects, decisions and tasks from a connected chat.", `
          <div id="chat-clients">
            <details><summary>Claude Desktop</summary>
            <p>In Settings → Developer → Edit Config, merge this entry under mcpServers, then restart Claude Desktop. Only connect trusted apps. This gives access to local project tools, including writes.</p>
            <pre data-no-i18n id="desktop-config">${esc(JSON.stringify(status.chat_clients?.desktop, null, 2))}</pre>
            <button class="btn small" data-copy-config="desktop-config">Copy local configuration</button>
            </details><details id="remote-chat"><summary>Claude.ai · Gemini</summary>
            <p>Use your HTTPS MCP address with OAuth. In Claude, open Settings → Connectors. In Gemini, open Settings → Connected Apps → Custom apps.</p>
            ${status.chat_clients?.remote ? `<code data-no-i18n id="remote-address">${esc(status.chat_clients.remote)}</code> <button class="btn small" data-copy-config="remote-address">Copy configured address</button>` : `<p class="hint">No remote address configured here. The ChatGPT tunnel is separate. Use an existing HTTPS MCP server or set one up first.</p>`}
            <p class="hint">Gemini personal accounts currently require US access, English, age 18+ and activity history enabled.</p>
            <a class="link" target="_blank" rel="noopener noreferrer" href="https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp">Claude.ai ↗</a> ·
            <a class="link" target="_blank" rel="noopener noreferrer" href="https://support.google.com/gemini/answer/17209137">Gemini ↗</a>
          </details></div>`)}
      </section>
      <section ${panel("set-chatgpt")}>
      <div class="settings-stack">
        ${pageCard("link", "Connect to ChatGPT", "Only needed to send work from ChatGPT.", `
          <div class="status-row connect-state is-${dotCls || "off"}"><span class="status-dot ${dotCls}"></span><strong>${esc(UI.translate(status.state))}</strong>${status.tunnel_id ? ` <span class="mono muted">${esc(status.tunnel_id)}</span>` : ""}</div>
          ${status.error ? `<div class="kv-row"><span class="k">Error</span><span class="v" style="color:var(--negative)">${esc(UI.error(status.error))}</span></div>` : ""}
          ${!status.tunnel_client_installed ? `<div class="hint">tunnel-client is not installed yet — it downloads and verifies automatically on first connect.</div>` : ""}
          <div id="connect-log-wrap" data-morph-skip ${live ? 'style="margin-top:16px"' : ""}></div>`,
          live ? `<button class="btn small danger" id="btn-disconnect">Disconnect</button>` : "")}
        ${status.state === "connected" ? pageCard("link", "One more step in ChatGPT", "Only needed the first time for each Tunnel. If you have already done it, there is nothing to do here.", `
          <ol class="chatgpt-steps">
            <li>Add a custom MCP server in ChatGPT Plugins and name it MemoWagon.</li>
            <li><span>Set Connection to Tunnel and pick this ID:</span> <span class="mono">${esc(status.tunnel_id || "")}</span></li>
            <li>Choose no authentication, create it, then install it.</li>
            <li>Start a new conversation and type @memowagon to use it.</li>
          </ol>`,
          `<a class="btn small primary" href="https://chatgpt.com/plugins" target="_blank" rel="noopener">Open ChatGPT Plugins</a>`) : ""}
        ${!live && savedConnections.length ? pageCard("download", "Saved connections", "The key is kept in the MemoWagon data folder under tunnel/credentials.json, readable only by your OS account. Press Connect: nothing needs typing again.",
          savedConnections.map((profile) => `
            <div class="saved-connection">
              <span class="server-avatar" aria-hidden="true">${esc((profile.name || "?").slice(0, 1).toUpperCase())}</span>
              <div><strong>${esc(profile.name)}</strong><div class="mono muted">${esc(profile.tunnel_id)}</div></div>
              <span class="connect-row-actions">
                <button class="btn small primary" data-connect-saved="${esc(profile.id)}">Connect</button>
                <button class="btn small" data-use="${esc(profile.id)}">Edit</button>
                <button class="btn small danger" data-forget="${esc(profile.id)}">Forget</button>
              </span>
            </div>
          `).join("")) : ""}
        ${!live ? pageCard("key", "Connection profile", "Save several named connections, each with its own Tunnel ID and runtime key. One connection runs at a time.", `
            <input type="hidden" id="connect-profile-id" />
            <div class="settings-grid">
              <div class="field">
                <label for="connect-name">Connection name</label>
                <input type="text" id="connect-name" placeholder="e.g. Work / Personal" maxlength="60" />
              </div>
              <div class="field">
                <label for="connect-tunnel-id">Tunnel ID</label>
                <a href="https://platform.openai.com/settings/organization/tunnels" target="_blank" rel="noopener noreferrer">Create a tunnel on OpenAI Platform and copy its ID</a>
                <input type="text" id="connect-tunnel-id" class="mono" placeholder="tunnel_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" />
              </div>
            </div>
            <div class="field">
              <label for="connect-api-key">Runtime API key</label>
              <a href="https://platform.openai.com/settings/organization/api-keys" target="_blank" rel="noopener noreferrer">Create a runtime key in the same OpenAI organization</a>
              <input ${SECRET_FIELD} id="connect-api-key" placeholder="Paste the runtime API key" spellcheck="false" autocapitalize="off" data-1p-ignore data-lpignore="true" data-bwignore />
              <div class="hint">${esc(UI.translate("Saved keys are never shown again. Enter a new key here to replace one."))}</div>
            </div>
            <label class="settings-switch" for="connect-remember"><input type="checkbox" role="switch" id="connect-remember" checked /><span>Remember this key on this device</span></label>
            <div class="hint" id="connect-progress" role="status" aria-live="polite"></div>`,
          `<button class="btn small ghost" id="btn-clear-connection">New profile</button><button class="btn small" id="btn-save-connection">Save profile</button><button class="btn small primary" id="btn-connect">Connect</button>`) : ""}
      </div>
      </section>
      <section ${panel("set-cli")}>
        ${pageCard("test", "Native CLI login", "Choose one tool. Codex or Claude Code is enough. Gemini CLI is an optional beta. Each tool manages its own sign-in.",
          `<div id="provider-login-codex" data-morph-skip><span class="spinner small"></span> ${esc(UI.translate("Checking…"))}</div>
           <div id="provider-login-claude" data-morph-skip><span class="spinner small"></span> ${esc(UI.translate("Checking…"))}</div>
           <div id="provider-login-gemini" data-morph-skip><span class="spinner small"></span> ${esc(UI.translate("Checking…"))}</div>`,
          `<span class="hint">Use Gemini CLI here to run tasks. To connect the Gemini chat app instead, use MCP.</span>
           <button class="btn small" type="button" data-jump="set-chat">Connect Gemini chat</button>`)}
      </section>
      <section ${panel("set-assistant")}>
        <div id="runtime-settings" class="settings-stack assistant" data-morph-skip></div>
      </section>
      <section ${panel("set-backup")}>
        <div class="settings-stack"><div id="harness-card" data-morph-skip></div></div>
      </section>
      </div>
    `;
    };
    layout(pageHtml(), { narrow: true, contentClass: "settings-wide" });
    function showSection(id) {
      activeSection = id;
      document.querySelectorAll(".settings-section").forEach(panel => { panel.hidden = panel.id !== id; });
      document.querySelectorAll(".settings-nav-item").forEach(button => {
        if (button.dataset.jump === id) button.setAttribute("aria-current", "true");
        else button.removeAttribute("aria-current");
      });
      // Keep a direct link for reloads without routing away from any in-progress edits.
      history.replaceState(history.state, "", "#/settings/" + id.slice(4));
      document.getElementById(id).scrollIntoView({block:"nearest"});
    }
    // The coloured dots and short words beside each part: whether it is already set up.
    const settingsDots = () => {
      const tools = Object.values(providerInfoCache || {});
      const states = {
        chatgpt: status.state === "connected" ? ["on", "Connected"] : status.state === "error" ? ["err", "Needs attention"]
          : status.state === "starting" || status.state === "stopping" ? ["warn", "Connecting…"] : ["", "Not connected"],
        cli: !tools.length ? ["", ""] : tools.some((info) => info.logged_in) ? ["on", "Signed in"]
          : tools.some((info) => info.installed) ? ["warn", "Not signed in"] : ["", "Not installed"],
        assistant: !assistantNow ? ["", ""] : assistantNow.ready ? ["on", "Ready"] : assistantNow.installed ? ["warn", "Needs a model"] : ["", "Not set up"],
      };
      for (const [key, [tone, label]] of Object.entries(states)) {
        document.querySelectorAll(`[data-guide="${key}"]`).forEach((dot) => { dot.dataset.state = tone; });
        document.querySelectorAll(`[data-guide-text="${key}"]`).forEach((word) => { word.textContent = label ? UI.translate(label) : ""; });
      }
    };
    // Exporting and importing one's own set-up lives at the end of this page; it fills and repaints itself.
    window.cccHarness({
      api, esc, UI, toast, showModal, pageCard,
      request: async (path, { method = "GET", json, body } = {}) => {
        const headers = { "X-CCC-UI-Token": TOKEN, "Content-Type": json ? "application/json" : "application/zip" };
        const response = await fetch(`/api${path}`, { method, headers, body: json ? JSON.stringify(json) : body });
        if (response.status === 401) sessionExpired();
        if (!response.ok) {
          const result = await response.json().catch(() => ({}));
          throw new Error(UI.error(result.error || `Request failed: ${response.status}`, response.status));
        }
        return response;
      },
    }).render();
    // Everything below can run again after an in-place repaint: handlers are assigned (onclick), never
    // stacked, and the cards that fill themselves (the log, the Codex/Claude sign-in) are left alone.
    let paintedOnce = false;
    let filled = false;      // the form was given the last connection once
    const refresh = async () => {
      try { status = await api("/connect/status"); lastConnectStatus = status; } catch (e) { return; }
      if (!stale(gen)) paint();
    };
    const renderLog = (lines) => {
      const wrap = document.getElementById("connect-log-wrap");
      if (!wrap) return;
      const panel = wrap.querySelector(".log-panel");
      // Follow the output only if the person is already at the end of it; never pull them down.
      const atEnd = !panel || panel.scrollHeight - panel.scrollTop - panel.clientHeight < 24;
      const html = lines.length
        ? `<div class="log-panel">${lines.map((l) => esc(l)).join("\n")}</div>`
        : `<div class="log-panel"><span class="muted-line">${esc(UI.translate("Waiting for tunnel-client output…"))}</span></div>`;
      if (wrap.dataset.shown === html) return;
      const before = panel ? panel.scrollTop : 0;
      wrap.innerHTML = html;
      wrap.dataset.shown = html;
      const next = wrap.querySelector(".log-panel");
      if (next) next.scrollTop = atEnd ? next.scrollHeight : before;
    };
    const wire = () => {
      const live = status.state === "connected" || status.state === "starting" || status.state === "stopping";
      const savedConnections = status.saved_connections || [];
      window.cccRuntime.mount(document.getElementById("runtime-settings"), api, UI, esc, {
        pageIcon,
        onState: (now) => { assistantNow = now; settingsDots(); },
      });
      document.querySelectorAll(".settings-nav [data-jump], .guide-choice, #set-cli [data-jump]").forEach(button => {
        button.onclick = () => {
          showSection(button.dataset.jump);
          if (button.closest("#set-cli")) document.getElementById("remote-chat").open = true;
          if (button.classList.contains("guide-choice")) setGuide(true);
          if (!button.closest(".settings-nav")) {
            document.querySelector(".settings-nav-item[aria-current]")?.focus();
          }
        };
      });
      const setGuide = (hidden) => {
        guideHidden = hidden;
        try { localStorage.setItem("ccc_settings_guide_hidden", hidden ? "yes" : "no"); } catch (e) {}
        paint();
      };
      const hideGuide = document.getElementById("guide-hide");
      if (hideGuide) hideGuide.onclick = () => setGuide(true);
      for (const button of document.querySelectorAll("[data-copy-config]")) {
        button.onclick = async () => {
          const node = document.getElementById(button.dataset.copyConfig);
          try { await navigator.clipboard.writeText(node.textContent); toast("Copied."); }
          catch (_) { toast("Select and copy the text above.", true); }
        };
      }
      const showGuide = document.getElementById("guide-show");
      if (showGuide) showGuide.onclick = () => setGuide(false);
      settingsDots();
      const disconnectBtn = document.getElementById("btn-disconnect");
      if (disconnectBtn) disconnectBtn.onclick = async () => {
        disconnectBtn.disabled = true;
        try { await api("/connect/stop", { method: "POST" }); toast("Disconnected."); await refresh(); }
        catch (err) { toast(err.message, true); disconnectBtn.disabled = false; }
      };
      if (live) { filled = false; return; }
      const keyHint = (saved) => {
        const key = document.getElementById("connect-api-key");
        key.value = "";
        key.placeholder = UI.translate(saved ? "•••••••••••• Saved. Leave empty to use it." : "Paste the runtime API key");
      };
      const fill = (profile) => {
        document.getElementById("connect-profile-id").value = profile.id;
        document.getElementById("connect-name").value = profile.name;
        document.getElementById("connect-tunnel-id").value = profile.tunnel_id;
        document.getElementById("connect-remember").checked = true;
        keyHint(true);
      };
      // The last connection is already filled in when the form appears; "New profile" empties it for good.
      const last = savedConnections.find((row) => row.id === status.latest_connection);
      if (last && !filled && document.getElementById("connect-name")) {
        filled = true;
        if (!document.getElementById("connect-name").value && !document.getElementById("connect-tunnel-id").value) fill(last);
      }
      document.querySelectorAll("[data-connect-saved]").forEach((btn) => {
        btn.onclick = async () => {
          const profile = savedConnections.find((row) => row.id === btn.dataset.connectSaved);
          btn.disabled = true;
          btn.innerHTML = `<span class="spinner"></span> ${esc(UI.translate("Connecting…"))}`;
          try {
            await api("/connect/start", { method: "POST", body: { profile_id: profile.id, tunnel_id: profile.tunnel_id, name: profile.name, remember: true } });
            toast("Connected.");
            await refresh();
          } catch (err) {
            toast(err.message, true);
            btn.disabled = false;
            btn.textContent = UI.translate("Connect");
          }
        };
      });
      const connectBtn = document.getElementById("btn-connect");
      if (connectBtn) connectBtn.onclick = async () => {
      const tunnelId = document.getElementById("connect-tunnel-id").value.trim();
      const name = document.getElementById("connect-name").value.trim();
      const profileId = document.getElementById("connect-profile-id").value || undefined;
      const apiKey = document.getElementById("connect-api-key").value;
      const remember = document.getElementById("connect-remember").checked;
      if (!tunnelId) { toast("Tunnel ID is required.", true); return; }
      connectBtn.disabled = true;
      connectBtn.innerHTML = `<span class="spinner"></span> ${esc(UI.translate("Connecting…"))}`;
      const progress = document.getElementById("connect-progress");
      const progressTimer = setTimeout(() => {
        if (progress) progress.textContent = UI.translate("Still checking — verifying the runtime key and tunnel access can take up to a minute…");
      }, 4000);
      try {
        await api("/connect/start", {
          method: "POST",
          body: { tunnel_id: tunnelId, name: name || undefined, profile_id: profileId, api_key: apiKey || undefined, remember },
        });
        toast("Connected.");
        await refresh();
      } catch (err) {
        clearTimeout(progressTimer);
        toast(err.message, true);
        connectBtn.disabled = false;
        connectBtn.textContent = UI.translate("Connect");
      }
      };
      document.getElementById("btn-save-connection").onclick = async (event) => {
        const button = event.currentTarget;
        button.disabled = true;
        try {
          await api("/connect/save", { method: "POST", body: {
            profile_id: document.getElementById("connect-profile-id").value || undefined,
            name: document.getElementById("connect-name").value.trim(),
            tunnel_id: document.getElementById("connect-tunnel-id").value.trim(),
            api_key: document.getElementById("connect-api-key").value || undefined,
          } });
          document.getElementById("connect-api-key").value = "";
          toast("Connection saved.");
          await refresh();
        } catch (err) { toast(err.message, true); } finally { button.disabled = false; }
      };
      document.getElementById("btn-clear-connection").onclick = () => {
        for (const id of ["connect-profile-id", "connect-name", "connect-tunnel-id"]) document.getElementById(id).value = "";
        keyHint(false);
        document.getElementById("connect-remember").checked = true;
        document.getElementById("connect-name").focus();
      };
      document.querySelectorAll("[data-use]").forEach((btn) => {
        btn.onclick = () => {
          fill(savedConnections.find((row) => row.id === btn.dataset.use));
          document.getElementById("connect-name").focus();
        };
      });
      document.querySelectorAll("[data-forget]").forEach((btn) => {
        btn.onclick = () => {
          const profile = savedConnections.find((row) => row.id === btn.dataset.forget);
          showModal({ title: "Forget connection", body: `${profile.name}\n\n${UI.translate("This removes the saved key from this device. It does not revoke the key at OpenAI.")}`,
            danger: true, confirmLabel: "Forget", onSubmit: async () => {
              await api("/connect/forget", { method: "POST", body: { profile_id: profile.id } });
              toast("Forgotten.");
              await refresh();
            } });
        };
      });
    };
    const paint = () => {
      if (paintedOnce) morphContent(pageHtml());
      wire();
      paintedOnce = true;
    };
    paint();
    livePoll(gen, async () => {
      if (!document.hidden) await Promise.all([...document.querySelectorAll("[data-cli-version]")].map((box) => box.checkVersion?.()));
    }, 300000);
    api("/connect/providers").then((r) => {
      if (stale(gen)) return;
      providerInfoCache = r.providers || {};
      settingsDots();
      renderProviderLogin(gen, "codex", "Codex");
      renderProviderLogin(gen, "claude", "Claude Code");
      renderProviderLogin(gen, "gemini", "Gemini CLI (Beta)");
    }).catch(() => {
      for (const provider of ["codex", "claude", "gemini"]) {
        const el = document.getElementById(`provider-login-${provider}`);
        if (el) el.innerHTML = `<div class="kv-row"><span class="k muted">${esc(UI.translate("Could not check native CLI login status."))}</span></div>`;
      }
    });
    livePoll(gen, async () => {
      const fresh = await api("/connect/status");
      if (stale(gen)) return;
      if (JSON.stringify(fresh) !== JSON.stringify(status)) { status = fresh; lastConnectStatus = fresh; paint(); }
      if (status.state === "connected" || status.state === "starting" || status.state === "stopping") {
        const logs = await api("/connect/logs");
        if (!stale(gen)) renderLog(logs.lines);
      }
    }, 2000);
  }

  function driftChangeLabel(change) {
    const part = change.component ? change.component.replace("base_contract:", "") : "";
    if (change.change === "major") return `${part}: ${UI.translate("meaning changed")} (${change.pinned} → ${change.current})`;
    if (change.change === "text") return `${part}: ${UI.translate("wording changed")} (${change.pinned} → ${change.current})`;
    if (change.change === "added") return `${part}: ${UI.translate("a new rule was added")}`;
    if (change.change === "removed") return `${part}: ${UI.translate("a rule was removed")}`;
    return UI.translate("The saved rules could not be read");
  }

  // Accepting a change to MemoWagon's fixed rules is deliberate: the person reads what changed,
  // types a phrase naming this task, step and contract, and only that exact change is accepted.
  function reviewContractDrift(taskBase, step, done) {
    const changes = (step.changes || []).filter((change) => change.blocking).map((change) => `• ${driftChangeLabel(change)}`).join("\n");
    confirmTextModal({
      title: UI.translate("Accept this change to the fixed rules?"),
      description: `${step.name} · ${step.step_id}\n\n${changes}\n\n${UI.translate("This role was saved under older fixed rules. Accepting lets this task go on with the current rules for this one step. It does not change the role, it covers no other task, and if the rules change again you will be asked again.")}`,
      challenge: step.confirmation_phrase,
      confirmLabel: UI.translate("Accept this change"),
      onConfirm: async () => {
        await api(`${taskBase}/contract/accept`, { method: "POST", body: { step_id: step.step_id, snapshot_id: step.snapshot_id, contract_hash: step.current_contract_hash, confirmation: step.confirmation_phrase } });
        toast("Change accepted for this task.");
        if (done) done();
      },
    });
  }

  // ---- Projects: what MemoWagon may touch ---------------------------------------------------------
  // The lights next to a project: how many pieces of work are running, waiting or failed.
  const LIGHTS = [["running", "Running"], ["waiting", "Waiting"], ["failed", "Failed"]];
  let projectActivity = {};
  function lightsHtml(id) {
    const counts = projectActivity[id] || {};
    const lit = LIGHTS.filter(([kind]) => counts[kind]);
    if (!lit.length) return "";
    const words = lit.map(([kind, word]) => `${UI.translate(word)} ${counts[kind]}`).join(" · ");
    return `<a class="project-lights" draggable="false" href="#/p/${encodeURIComponent(id)}/tasks" title="${esc(words)}" aria-label="${esc(words)}">${
      lit.map(([kind]) => `<span class="project-light is-${kind}" data-no-i18n>${Number(counts[kind])}</span>`).join("")}</a>`;
  }

  // A long folder path is hard to scan; the last two folders say which project it is, the full path stays in the tooltip.
  function shortPath(root) {
    const parts = String(root || "").split(/[\\/]+/).filter(Boolean);
    return parts.length > 2 ? `…/${parts.slice(-2).join("/")}` : String(root || "");
  }

  function projectRowHtml(p) {
    const link = `#/p/${encodeURIComponent(p.id)}`;
    return `<div class="project-row" data-key="project:${esc(p.id)}" draggable="true" data-project="${esc(p.id)}">
        <a class="project-row-link" draggable="false" href="${link}/overview">
          <span class="project-row-text">
            <span class="project-row-name" data-no-i18n>${esc(p.id)}</span>
            <span class="project-row-path mono" title="${esc(p.root)}">${esc(shortPath(p.root))}</span>
          </span>
        </a>
        <span class="project-row-meta">${lightsHtml(p.id)}${accessPill(p.access)}<a class="btn small" href="${link}/tasks">Tasks</a></span>
      </div>`;
  }

  const VIEW_KEY = "ccc_projects_view";
  const projectsView = (grouped) => {
    try { const saved = localStorage.getItem(VIEW_KEY); if (saved === "cards" || saved === "list") return saved; } catch (e) {}
    return grouped ? "cards" : "list";
  };

  // The groups as the person made them, then whatever is in none. `index` is -1 for that last one.
  function projectSections(projects, groups) {
    const byId = new Map(projects.map((p) => [p.id, p]));
    const sections = groups.map((g, index) => ({ index, name: g.name, items: g.projects.map((id) => byId.get(id)).filter(Boolean) }));
    const placed = new Set(groups.flatMap((g) => g.projects));
    const rest = projects.filter((p) => !placed.has(p.id));
    // with groups, "not in a group" is always there: it is where a project is dragged to take it out
    if (rest.length || groups.length) sections.push({ index: -1, name: "", items: rest });
    return sections;
  }

  function projectsHtml(projects, groups, view) {
    if (!projects.length && !groups.length) return `<div class="empty" data-key="empty">${esc(UI.translate("No projects yet. Add an existing folder or create a new one."))}</div>`;
    const name = (s) => s.index < 0 ? `<span>${esc(UI.translate(groups.length ? "Not in a group" : "All projects"))}</span>` : `<span data-no-i18n>${esc(s.name)}</span>`;
    const edit = (s) => s.index < 0 ? "" : `<button type="button" class="btn small quiet" data-edit-group="${s.index}">${esc(UI.translate("Edit group"))}</button>`;
    const empty = (s) => `<p class="muted project-group-empty">${esc(UI.translate(s.index < 0 ? "Drag a project here to take it out of its group." : "No projects in this group yet. Drag one here, or press Edit group."))}</p>`;
    const sections = projectSections(projects, groups);
    if (view === "list") {
      return `<div class="project-sections" data-key="list">${sections.map((s) => `<section data-key="group:${esc(s.name)}" data-group="${s.index}">
          ${groups.length ? `<div class="project-group-head"><h2>${name(s)}</h2><span class="muted num">${s.items.length}</span>${edit(s)}</div>` : ""}
          <div class="project-list">${s.items.length ? s.items.map(projectRowHtml).join("") : empty(s)}</div>
        </section>`).join("")}</div>`;
    }
    return `<div class="project-cards" data-key="cards">${sections.map((s) => `<section class="project-card" data-key="group:${esc(s.name)}" data-group="${s.index}">
        <ul>${s.items.map((p) => `<li data-key="project:${esc(p.id)}" draggable="true" data-project="${esc(p.id)}">
            <a class="project-card-link" draggable="false" href="#/p/${encodeURIComponent(p.id)}/overview" title="${esc(p.root)}"><span aria-hidden="true">${ICON.projects}</span><span data-no-i18n>${esc(p.id)}</span></a>
            ${lightsHtml(p.id)}
            <a class="project-card-tasks" draggable="false" href="#/p/${encodeURIComponent(p.id)}/tasks">${esc(UI.translate("Tasks"))}</a></li>`).join("")}</ul>
        ${s.items.length ? "" : empty(s)}
        <footer><h2>${name(s)}</h2><span class="muted num">${s.items.length}</span>${edit(s)}</footer>
      </section>`).join("")}</div>`;
  }

  // One dialog for a group: its name, which projects are in it, and removing it. `index` -1 makes a new one.
  function openGroupModal(projects, groups, index, saved) {
    closeModal();
    const group = groups[index] || { name: "", projects: [] };
    const where = new Map(groups.flatMap((g, i) => i === index ? [] : g.projects.map((id) => [id, g.name])));
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    overlay.innerHTML = `<div class="modal" role="dialog" aria-modal="true">
        <h2>${esc(UI.translate(index < 0 ? "New group" : "Edit group"))}</h2>
        <div class="fields">
          <div class="field"><label for="group-name">${esc(UI.translate("Group name"))}</label>
            <input type="text" id="group-name" maxlength="40" value="${esc(group.name)}" autocomplete="off" /></div>
          <fieldset class="field group-picks"><legend>${esc(UI.translate("Projects in this group"))}</legend>
            ${projects.map((p) => `<label class="checkbox-row"><input type="checkbox" value="${esc(p.id)}"${group.projects.includes(p.id) ? " checked" : ""} />
              <span data-no-i18n>${esc(p.id)}</span>${where.has(p.id) ? `<small class="muted">${esc(UI.translate("now in {group}").replace("{group}", where.get(p.id)))}</small>` : ""}</label>`).join("")}
          </fieldset>
          <p class="hint">${esc(UI.translate("Groups only change how this page looks. No folder is moved."))}</p>
        </div>
        <div class="modal-error" role="alert" hidden></div>
        <div class="actions">
          ${index < 0 ? "" : `<button type="button" class="btn danger group-remove" id="group-remove">${esc(UI.translate("Delete group"))}</button>`}
          <button type="button" class="btn" id="modal-cancel">${esc(UI.translate("Cancel"))}</button>
          <button type="button" class="btn primary" id="modal-confirm">${esc(UI.translate("Save"))}</button>
        </div></div>`;
    mountModal(overlay);
    UI.localize(overlay);
    const save = async (next) => {
      try {
        const result = await api("/project-grouping", { method: "POST", body: { groups: next } });
        closeModal();
        saved(result.groups);
      } catch (err) {
        const error = overlay.querySelector(".modal-error");
        error.textContent = err.message;
        error.hidden = false;
      }
    };
    overlay.querySelector("#modal-cancel").onclick = closeModal;
    overlay.addEventListener("click", (e) => { if (e.target === overlay) closeModal(); });
    overlay.querySelector("#modal-confirm").onclick = () => {
      const members = [...overlay.querySelectorAll(".group-picks input:checked")].map((box) => box.value);
      const mine = { name: overlay.querySelector("#group-name").value.trim(), projects: members };
      // a project moves: it leaves the group it was in
      const next = groups.map((g, i) => i === index ? mine : { name: g.name, projects: g.projects.filter((id) => !members.includes(id)) });
      if (index < 0) next.push(mine);
      save(next);
    };
    const remove = overlay.querySelector("#group-remove");
    if (remove) remove.onclick = () => {
      // asked twice on the same button; the projects themselves are untouched
      if (!remove.dataset.sure) { remove.dataset.sure = "1"; remove.textContent = UI.translate("Press again to delete the group"); return; }
      save(groups.filter((_, i) => i !== index));
    };
  }

  function emptyProjects(title) {
    let hidden = false;
    try { hidden = localStorage.getItem("ccc_settings_guide_hidden") === "yes"; } catch {}
    layout(`<div class="title-row"><h1>${esc(UI.translate(title))}</h1>
      ${title === "Projects" ? '<button class="btn small" id="btn-import-project">Import backup</button>' : ""}</div>
      <section class="first-project">
        <h2>Choose a project to get started</h2>
        <p>Keep your chats, tasks and files together in one project.</p>
        <div class="project-choices">
          <div><button class="btn primary" id="btn-create-project">Create a new project</button><p>Start with an empty folder.</p></div>
          <div><button class="btn" id="btn-add-project">Add existing folder</button><p>Work with files already on this computer.</p></div>
        </div>
      </section>
      ${hidden ? "" : `<section class="first-guide"><h2>Where do I start?</h2>
        <ol><li>Create a project or choose a folder above.</li>
        <li><a href="#/settings/cli">Sign in to an AI tool</a> · <a href="#/settings/chatgpt">Connect ChatGPT</a></li>
        <li>Ask a question in Chat or describe a result in Tasks.</li></ol>
        <button class="btn small ghost" id="guide-hide">Hide this guide</button></section>`}`, { narrow: true });
    document.getElementById("btn-add-project").onclick = openAddProjectModal;
    document.getElementById("btn-create-project").onclick = openCreateProjectModal;
    document.getElementById("btn-import-project")?.addEventListener("click", openImportProjectModal);
    document.getElementById("guide-hide")?.addEventListener("click", e => {
      e.target.closest("section").remove();
      try { localStorage.setItem("ccc_settings_guide_hidden", "yes"); } catch {}
    });
  }

  // Explain only routes that work in the current context. ChatGPT cannot run a local chat or plan.
  function aiHelp(options, ready, {project, route, current, roles, takeover=false}) {
    const names = {codex:"Codex", claude:"Claude Code", gemini:"Gemini CLI", copilot:"Copilot"};
    const T = (key, tool="") => esc(UI.translate(key).replace("{tool}", names[tool] || "")
      .replace("{n}", String(roles?.length || 0)));
    const native = ["codex","claude","gemini"];
    const tools = native.filter(id => options.tools[id]);
    const actions = [];
    const add = (label, hint, href, tool="") => {
      const cls = actions.length ? "btn small ghost" : "btn small primary";
      const button = href ? `<a class="${cls}" href="${href}">${T(label,tool)}</a>`
        : `<button type="button" class="${cls}" data-use-ai="${tool}">${T(label,tool)}</button>`;
      actions.push(`<div>${button}<span>${T(hint,tool)}</span></div>`);
    };
    const custom = roles && !roles.length;
    if (!custom) {
      for (const id of native) if (ready[id] && id !== current) {
        add(takeover ? "Continue with signed-in {tool}" : "Use signed-in {tool}",
          takeover ? "Start only this step. Keep completed work and project settings." : route === "chat" ? "Switch this chat and keep your draft." :
          "Switch {n} project roles to {tool}. Work starts only when you press Start.", "", id);
      }
    }
    for (const id of tools) if (!ready[id]) {
      add("Sign in to {tool}", "Open the sign-in section for {tool} on this computer.", "#/settings/cli-" + id, id);
    }
    if (route === "task" && current === "chatgpt") {
      add("Connect ChatGPT", "Set up the connection so ChatGPT can take this task.", "#/settings/chatgpt");
    }
    if (!tools.length && !actions.length) {
      add("Set up a local AI", "Install Codex or Claude Code here, then sign in.", "#/settings/cli");
    }
    if (route === "chat") {
      if (ready.copilot && current !== "copilot") add("Use Copilot", "Switch this chat and keep your draft.", "", "copilot");
      else add("I use Copilot or an API", "Choose a model for the built-in assistant.", "#/settings/assistant");
    } else if (roles) {
      add("Edit project roles", "Choose how each role works in this project.", `#/p/${encodeURIComponent(project)}/overview/team`);
    }
    const reason = takeover ? "" : native.some(id => ready[id]) || (route === "chat" && ready.copilot)
      ? "The selected AI is unavailable. Choose another one to continue."
      : tools.length ? "No AI is ready. Sign in to one to get started." : "Connect or install an AI tool to get started.";
    return `<div class="ai-help">${reason ? `<p>${T(reason)}</p>` : ""}${actions.shift()}${actions.length ? `<details><summary>${T("Other options")}</summary>${actions.join("")}</details>` : ""}</div>`;
  }

  async function signedInTools(options) {
    const tools = {...options.tools};
    if (["codex", "claude", "gemini"].some(name => tools[name])) {
      const {providers} = await api("/connect/providers", {timeout: 35000});
      for (const name of ["codex", "claude", "gemini"]) {
        tools[name] = !!tools[name] && !!providers[name]?.logged_in;
      }
    }
    return tools;
  }

  async function renderProjects() {
    const gen = renderGen;
    layout(loadingView());
    let projects, groups;
    const readActivity = async () => {
      try {
        const activity = await api("/project-activity");
        if (!stale(gen)) projectActivity = activity;
      } catch (e) { if (!stale(gen)) projectActivity = {}; }
    };
    try { [projects, { groups }] = await Promise.all([api("/projects"), api("/project-grouping"), readActivity()]); }
    catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    if (!projects.length) return emptyProjects("Projects");
    let view = projectsView(groups.length);
    layout(`
      <div class="title-row"><div><h1>Projects</h1><div class="sub">${esc(UI.translate("The folders MemoWagon is allowed to work in."))}</div></div>
        <div class="title-actions">
          <button class="btn" id="btn-import-project">Import backup</button>
          <button class="btn" id="btn-create-project">New project</button>
          <button class="btn primary" id="btn-add-project">Add existing folder</button>
        </div></div>
      <div class="project-toolbar">
        <div class="view-switch" role="group" aria-label="${esc(UI.translate("How to show the projects"))}">
          <button type="button" class="btn small" data-view="cards">${esc(UI.translate("Cards"))}</button>
          <button type="button" class="btn small" data-view="list">${esc(UI.translate("List"))}</button>
        </div>
        <span class="hint project-drag-hint">${esc(UI.translate("Drag a project onto a group to move it."))}</span>
        <span class="project-legend">${LIGHTS.map(([kind, word]) => `<span class="project-light is-${kind}">${esc(UI.translate(word))}</span>`).join("")}</span>
        <button type="button" class="btn small" id="btn-new-group">${esc(UI.translate("New group"))}</button>
      </div>
      <div id="project-box">${projectsHtml(projects, groups, view)}</div>
    `);
    document.getElementById("btn-add-project").onclick = openAddProjectModal;
    document.getElementById("btn-create-project").onclick = openCreateProjectModal;
    document.getElementById("btn-import-project").onclick = openImportProjectModal;
    const box = document.getElementById("project-box");
    const switches = [...document.querySelectorAll(".view-switch [data-view]")];
    const hint = document.querySelector(".project-drag-hint");
    let dragged = "";      // while a project is in the hand the page is not repainted under it
    const mark = () => {
      switches.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === view)));
      hint.hidden = !groups.length;
    };
    const paint = () => { if (dragged) return; window.cccMorph.morph(box, projectsHtml(projects, groups, view), UI.localize); mark(); };
    mark();
    UI.localize(box);
    const changed = (next) => { groups = next; if (!stale(gen)) paint(); };
    switches.forEach((button) => {
      button.onclick = () => {
        view = button.dataset.view;
        try { localStorage.setItem(VIEW_KEY, view); } catch (e) {}
        paint();
      };
    });
    document.getElementById("btn-new-group").onclick = () => openGroupModal(projects, groups, -1, (next) => {
      // a first group is shown as cards unless the person already chose a view
      view = projectsView(next.length);
      changed(next);
    });
    box.onclick = (event) => {
      const edit = event.target.closest("[data-edit-group]");
      if (edit) openGroupModal(projects, groups, Number(edit.dataset.editGroup), changed);
    };
    // Dragging: onto a group puts the project at its end, onto a project of a group puts it before that one.
    const over = (section) => box.querySelectorAll("[data-group]").forEach((s) => s.classList.toggle("is-drop", s === section));
    box.addEventListener("dragstart", (event) => {
      const row = event.target.closest?.("[data-project]");
      if (!row) return;
      dragged = row.dataset.project;
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", dragged);
    });
    box.addEventListener("dragover", (event) => {
      const section = event.target.closest("[data-group]");
      if (!dragged || !section) return;
      event.preventDefault();
      over(section);
    });
    box.addEventListener("dragend", () => { dragged = ""; over(null); });
    box.addEventListener("drop", async (event) => {
      const section = event.target.closest("[data-group]");
      const id = dragged;
      dragged = "";
      over(null);
      if (!id || !section) return;
      event.preventDefault();
      const target = Number(section.dataset.group);
      const before = event.target.closest("[data-project]")?.dataset.project;
      if (before === id) return;
      const next = groups.map((g) => ({ name: g.name, projects: g.projects.filter((other) => other !== id) }));
      if (target >= 0) {
        const list = next[target].projects;
        list.splice(list.includes(before) ? list.indexOf(before) : list.length, 0, id);
      }
      if (JSON.stringify(next) === JSON.stringify(groups)) return;
      const previous = groups;
      changed(next);      // shown at once; put back if saving fails
      try { changed((await api("/project-grouping", { method: "POST", body: { groups: next } })).groups); }
      catch (err) { changed(previous); toast(err.message, true); }
    });
    const signature = () => JSON.stringify([projects.map((p) => [p.id, p.root, p.access.mode]), groups, projectActivity]);
    let shown = signature();
    livePoll(gen, async () => {
      const [fresh, grouping] = await Promise.all([api("/projects"), api("/project-grouping"), readActivity()]);
      if (stale(gen)) return;
      projects = fresh;
      groups = grouping.groups;
      const next = signature();
      if (next === shown) return;
      shown = next;
      paint();
    }, 5000);
  }

  const teamUi = window.cccTeam({ api, esc, UI, toast, mountModal, closeModal });
  // The language notice and the initial form share a single read for this navigation.
  let initialSettings;
  function pageSettings(project) {
    return initialSettings ||= api(`/projects/${encodeURIComponent(project)}/settings`);
  }
  const tasksUi = window.cccTasks({
    pageSettings,
    api, esc, UI, layout, navTo, toast, showModal, parseRoute, stale, getGen: () => renderGen, livePoll,
    whenHtml, loadingView, errorView, rememberedProject, taskStateTone, confirmDeleteTask, confirmDeleteGoal,
    emptyProjects, signedInTools, aiHelp, promptAuthorize, removableStates: REMOVABLE_STATES,
  });
  const skillsUi = window.cccSkills({
    api, esc, UI, layout, toast, showModal, confirmTextModal, mountModal, closeModal, stale,
    getGen: () => renderGen, loadingView, errorView, rememberedProject, pageCard,
  });
  const chatUi = window.cccChat({
    intake: tasksUi, emptyProjects, signedInTools, aiHelp,
    api, esc, UI, layout, navTo, toast, parseRoute, stale, getGen: () => renderGen, livePoll, morphContent,
    loadingView, errorView, rememberedProject, promptAuthorize, showModal, confirmResumeDispatch,
    // a picked, dropped or pasted file goes up as it is, named in the address
    upload: async (project, file) => {
      const response = await fetch(`/api/projects/${encodeURIComponent(project)}/chat-attachments?name=${encodeURIComponent(file.name || "pasted-file")}`,
        { method: "POST", headers: { "X-CCC-UI-Token": TOKEN, "Content-Type": "application/octet-stream" }, body: file });
      if (response.status === 401) sessionExpired();
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(UI.error(data.error || `Request failed: ${response.status}`, response.status));
      return data;
    },
  });
  const memoryUi = window.cccMemory({
    api, esc, UI, layout, toast, showModal, mountModal, closeModal, stale, getGen: () => renderGen, loadingView, errorView,
    parseRoute, projectTabs,
  });
  const goalsView = window.cccGoals({
    watchExperience, signedInTools,
    api, esc, UI, layout, navTo, toast, showModal, parseRoute, stale, getGen: () => renderGen, livePoll,
    morphContent, whenHtml, loadingView, errorView, promptAuthorize, editModelSettings: teamUi.editModelSettings, automateDialog: teamUi.automateDialog,
    editWorkflowSteps: teamUi.editWorkflowSteps, confirmDeleteGoal,
  });

  // The AI team writes in the project's language. When that is not the language this console is in, say so and offer
  // one press to change it: otherwise an English console is full of Chinese reports and nobody knows why.
  const CHINESE = new Set(["zh-TW", "ch"]);
  async function updateLanguageNotice() {
    const sheet = document.getElementById("sheet");
    const old = document.getElementById("language-notice");
    const project = parseRoute().project;
    const asked = renderGen;
    if (!sheet || !project) { old?.remove(); return; }
    let language;
    try { language = (await pageSettings(project)).editable.language; } catch (err) { return; }
    if (asked !== renderGen) return;
    const ui = UI.getLocale();
    const same = ui === "zh-TW" ? CHINESE.has(language) : language === "en";
    const dismissed = (() => { try { return sessionStorage.getItem(`ccc_lang_notice:${project}:${ui}`); } catch (_) { return null; } })();
    if (same || dismissed || !sheet) { old?.remove(); return; }
    const names = { "zh-TW": "繁體中文", ch: "简体中文", en: "English" };
    const notice = old || document.createElement("div");
    notice.id = "language-notice";
    notice.className = "notice language-notice";
    notice.setAttribute("role", "status");
    notice.innerHTML = `<span>${esc(UI.translate("This project's AI team writes in {language}, but this console is in {ui}.").replace("{language}", names[language]).replace("{ui}", names[ui]))}</span>
      <button type="button" class="btn small primary" id="language-switch">${esc(UI.translate("Switch the AI team to {language}").replace("{language}", names[ui]))}</button>
      <button type="button" class="btn small quiet" id="language-later">${esc(UI.translate("Not now"))}</button>`;
    if (!old) sheet.insertBefore(notice, sheet.querySelector(".content"));
    notice.querySelector("#language-switch").onclick = async () => {
      try {
        await api(`/projects/${encodeURIComponent(project)}/config/language`, { method: "POST", body: { language: ui } });
        toast(UI.translate("From its next step the AI team writes in {language}. What it already wrote stays as it is.").replace("{language}", names[ui]));
        notice.remove();
      } catch (err) { toast(err.message, true); }
    };
    notice.querySelector("#language-later").onclick = () => {
      try { sessionStorage.setItem(`ccc_lang_notice:${project}:${ui}`, "1"); } catch (_) { /* the notice only comes back later */ }
      notice.remove();
    };
  }
  // What a project created from now on writes in: the console's own language.
  // The initial save and rapid changes must reach the database in selection order.
  // Keep rendering independent of the network.
  let languageWrite = Promise.resolve();
  function rememberConsoleLanguage() {
    const language = UI.getLocale();
    languageWrite = languageWrite.then(() => api("/ui-language", { method: "POST", body: { language } })).catch(() => {});
  }

  function route() {
    window.cccMeter?.context(null);
    const shown = routeView();
    updateLanguageNotice();
    return shown;
  }

  function routeView() {
    renderGen += 1;
    initialSettings = null;
    captureTokenFromHash();
    const dialog = document.getElementById("modal-overlay");
    if (dialog?.dataset.route !== undefined && dialog.dataset.route !== location.hash) closeModal();
    const r = parseRoute();
    if (r.view !== "settings") refreshConnectDot();
    if (["tasks", "task", "goal", "chat", "settings"].includes(r.view)) {
      livePoll(renderGen, () => window.cccRuntime.approvals(api, UI, esc), 2500);
    }
    if (r.view === "settings") return renderConnect(r.sub);
    if (r.view === "projects") return renderProjects();
    if (r.view === "skills") return skillsUi.render();
    if (r.view === "memory") return memoryUi.render();
    if (r.view === "backlog") return goalsView.renderBacklog();
    if (r.view === "chat-home") return chatUi.renderHome();
    if (r.view === "chat") return chatUi.render();
    if (r.view === "tasks-home") return tasksUi.renderHome();
    if (r.view === "tasks") return tasksUi.renderList();
    if (r.view === "goal") return goalsView.renderGoalDetail();
    if (r.view === "task") return renderTaskDetail();
    return renderProjectOverview();
  }

  window.addEventListener("hashchange", route);
  route();
  // Read the model lists now, not when a dialog that needs them is first opened.
  teamUi.prefetchModels();
  api("/session").then((session) => {
    appVersion = String(session.version || "");
    const label = document.getElementById("app-version");
    if (label && appVersion) label.textContent = `· v${appVersion}`;
  }).catch(() => {});
  api("/version").then((info) => {
    if (!info.newer) return;
    updateInfo = info;
    paintUpdatePill();
  }).catch(() => {});
  document.addEventListener("click", (event) => { if (event.target.closest("#app-update")) openUpdateDialog(); });
})();
