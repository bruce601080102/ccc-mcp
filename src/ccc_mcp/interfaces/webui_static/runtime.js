// The built-in AI assistant section of the Settings page.
//
// It is laid out as a short guided path: a checklist, then one card per step (install the engine, choose a model,
// decide what it may do), with the rarely needed parts (GitHub account, network, program location) folded away.
// Every sentence goes through UI.translate; the cards reuse the console's own .settings-card look.
window.cccRuntime = (() => {
  "use strict";
  const post = (api, body) => api("/agent-runtime", { method: "POST", body });
  const policies = {read:"File read", write:"File write", terminal:"Terminal execution", network:"Network access",
    browser:"Browser automation", desktop:"Desktop automation", install:"Package installation", git:"Git operations", mcp:"MCP"};
  // What each permission means in plain words, and which ones deserve a second look.
  const policyNote = {
    read: "Look at the files in your project.",
    write: "Create and change files in your project.",
    terminal: "Run commands on this computer.",
    network: "Reach websites and online services.",
    browser: "Open and control a web browser.",
    desktop: "Control other apps on your screen.",
    install: "Install software and packages.",
    git: "Save, switch and share your work with Git.",
    mcp: "Use outside tools connected through MCP.",
  };
  const careful = new Set(["terminal", "browser", "desktop", "install", "git"]);
  const safeChoice = key => key === "read" ? "allow" : "ask";
  const providers = {compatible:"OpenAI Compatible", github:"GitHub Copilot", openai:"OpenAI", anthropic:"Anthropic", azure:"Azure OpenAI"};
  const providerNote = {
    github: "Uses your GitHub Copilot subscription. Sign in with GitHub in the account section below; no address or key is needed.",
    compatible: "Any service that speaks the OpenAI API, such as Ollama, LM Studio or a company gateway. You need its address and usually a key.",
    openai: "OpenAI's own service. You need an API key from your OpenAI account.",
    anthropic: "Claude models through Anthropic's own service. You need an API key from your Anthropic account.",
    azure: "OpenAI models hosted in your own Azure account. You need the resource address and a key.",
  };
  // The checks a model can be put through, each said in one line.
  const checks = [
    ["diagnose", "Check runtime", "Is the engine installed, and does it start?"],
    ["models", "Test connection and list models", "Reaches the service and shows the model names it offers."],
    ["tool", "Test tool calling", "Checks the model can use tools, which editing files needs."],
  ];
  const svg = body => `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  const ICON = {
    check: svg('<path d="M20 6 9 17l-5-5"/>'),
    chevron: svg('<path d="m6 9 6 6 6-6"/>'),
    arrow: svg('<path d="M5 12h14M13 6l6 6-6 6"/>'),
  };
  const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

  async function mount(el, api, UI, esc, opts = {}) {
    if (!el || el.cccRuntimeReady) return;
    el.cccRuntimeReady = true;
    const { pageIcon = () => "", onState = () => {} } = opts;
    const t = s => esc(UI.translate(s));
    const call = data => post(api, data);
    const data = node => Object.fromEntries(new FormData(node));
    const btn = (act, label, id = "", cls = "") => `<button class="btn small ${cls}" type="button" data-op="${act}" data-id="${esc(id)}">${t(label)}</button>`;
    const field = (id, label, input, hint = "") => `<div class="field"><label for="${id}">${t(label)}</label>${input}${hint ? `<div class="hint">${t(hint)}</div>` : ""}</div>`;
    const text = (name, value = "", extra = "") => `<input id="ae-${name}" name="${name}" type="text" autocomplete="off" value="${esc(String(value))}" ${extra}>`;
    const numeric = (name, value) => text(name, value, 'inputmode="numeric"');
    const choose = (name, choices, current) => `<select id="ae-${name}" name="${name}">${Object.entries(choices).map(([v, label]) =>
      `<option value="${esc(v)}"${current === v ? " selected" : ""}>${t(label)}</option>`).join("")}</select>`;
    const toggle = (name, label, on) => `<label class="settings-switch"><input type="checkbox" role="switch" name="${name}" ${on ? "checked" : ""}><span>${t(label)}</span></label>`;
    const pill = (tone, label) => `<span class="pill ${tone}">${t(label)}</span>`;
    // A section that is folded away until wanted. Whether it was open is remembered across repaints.
    const folded = {};
    const fold = (key, title, body, openByDefault = false) =>
      `<details class="assistant-fold" data-keep="${key}"${(key in folded ? folded[key] : openByDefault) ? " open" : ""}><summary>${t(title)}<span class="assistant-chevron">${ICON.chevron}</span></summary><div class="assistant-fold-body">${body}</div></details>`;
    const note = slot => `<p class="assistant-note" data-say="${slot}" role="status" aria-live="polite"></p>`;
    const step = (id, number, title, description, body, { done = false, actions = "", foot = "" } = {}) =>
      `<section class="settings-card assistant-card" id="${id}"><header class="settings-card-head">
        <span class="assistant-num${done ? " is-done" : ""}" aria-hidden="true">${done ? ICON.check : number}</span>
        <div><h2>${t(title)}</h2><p>${t(description)}</p></div>${actions ? `<div class="settings-card-actions">${actions}</div>` : ""}</header>
        <div class="settings-card-body">${body}</div>${foot ? `<footer class="settings-card-foot">${foot}</footer>` : ""}</section>`;
    const levels = ["none", "minimal", "low", "medium", "high", "xhigh", "max"];
    const importField = (key, title) => field("import-" + key, title,
      `<input type="file" aria-label="${t(title)}" accept=".json,.jsonc" data-file="${key}">
       <textarea id="import-${key}" name="${key}" rows="4" placeholder="${esc(key === "models" ? '{"vendor":"customendpoint", …}' : '{"http.proxy":"…", "http.noProxy":[…]}')}" autocomplete="off" spellcheck="false"></textarea>`);
    el.addEventListener("change", async event => {
      const input = event.target;
      if (!input.dataset.file || !input.files.length) return;
      const target = input.form.elements.namedItem(input.dataset.file);
      target.value = "";
      try {
        if (input.files[0].size > 1000000) throw new Error();
        target.value = await input.files[0].text();
      } catch {
        say(UI.translate("Choose a readable JSON file under 1 MB."), "error");
      }
    });
    let state, currentStep, pendingLogin;
    function showStep(id) {
      currentStep = id;
      for (const button of el.querySelectorAll(".assistant-stepbtn")) {
        const step = el.querySelector("#" + button.dataset.jump);
        const selected = step.id === id;
        button.setAttribute("aria-expanded", String(selected));
        (step.closest("form.assistant-settings") || step).hidden = !selected;
      }
    }

    function editor(kind, id) {
      const p = state.profiles.find(row => row.id === id) || {};
      const slot = el.querySelector(kind === "model" ? "#agent-edit" : "#agent-edit-network");
      const value = (name, fallback = "") => p[name] ?? fallback;
      const networks = Object.fromEntries(state.profiles.filter(x => x.kind === "network").map(x => [x.id, x.name]));
      const fresh = !id || !p.id;
      const isDefault = state.prefs["default_" + kind] === id || !state.prefs["default_" + kind];
      const kindProvider = value("provider", "compatible");
      let body;
      if (kind === "model") {
        body = `${field("ae-name", "Display name", text("name", value("name"), 'placeholder="Work Copilot"'), "Only you see this name. Pick anything that helps you tell models apart.")}
          ${field("ae-provider", "Provider type", choose("provider", providers, kindProvider), "")}
          <p class="assistant-explain" id="ae-provider-note"></p>
          <div data-when="direct">
            ${field("ae-url", "Base URL", text("url", value("url"), 'placeholder="https://…/v1"'), "The address of the service. It usually ends with /v1.")}
            ${field("ae-auth", "Authentication", choose("auth", {none:"No key", api_key:"API Key", bearer_token:"Bearer Token", github:"GitHub Copilot"}, value("auth", kindProvider === "github" ? "github" : "none")))}
            ${field("ae-secret", "API Key", `<input id="ae-secret" name="secret" type="password" autocomplete="new-password" value="" placeholder="${esc(UI.translate(fresh ? "Paste the key here" : "Leave empty to keep the saved key"))}">`, "The key is kept in your computer's secure storage and is never shown again.")}
          </div>
          ${field("ae-model", "Model ID", text("model", value("model")), "The exact model name. After you save, \"Test connection and list models\" shows the names the service offers.")}
          ${field("ae-network", "Network profile", choose("network", {"": "Global default", ...networks}, value("network", "")), "Leave this on the default unless this model must go through a proxy.")}
          ${field("ae-effort", "Thinking level", choose("effort", {"": "Provider default", ...Object.fromEntries((p.efforts?.length ? p.efforts : levels).map(k => [k, k]))}, value("effort")))}
          ${fold("model-advanced", "Advanced limits", `<div class="settings-grid">
            ${field("ae-efforts", "Supported thinking levels", text("efforts", (p.efforts || []).join(", ")), "Separate levels with commas. Only use levels the model accepts.")}
            ${field("ae-max_input", "Max input tokens", numeric("max_input", value("max_input", 0)))}
            ${field("ae-headers", "Request headers (JSON)", text("headers", "", 'spellcheck="false"'), p.has_headers ? "Saved securely. Leave blank to keep, or enter {} to clear." : "Optional JSON object. Values go to the credential vault.")}
            ${field("ae-context", "Context window", numeric("context", value("context", 0)), "0 means the model's own limit.")}
            ${field("ae-output", "Max output tokens", numeric("output", value("output", 0)), "0 means the model's own limit.")}
            ${field("ae-timeout", "Request timeout (seconds)", numeric("timeout", value("timeout", 180)))}</div>`)}
          <div class="assistant-switches">${toggle("enabled", "Enabled", p.enabled !== false)}${toggle("default", "Set as default", isDefault)}</div>`;
      } else {
        body = `${field("ae-name", "Display name", text("name", value("name"), 'placeholder="Office network"'))}
          ${field("ae-mode", "Connection mode", choose("mode", {system:"System default", direct:"Direct", proxy:"Custom proxy"}, value("mode", "system")),
            "System default follows this computer's own network settings. Direct ignores any proxy.")}
          <div data-when="proxy">
            ${field("ae-proxy", "Proxy URL", text("proxy", value("proxy"), 'placeholder="http://proxy.example:8080"'))}
            <div class="settings-grid">
              ${field("ae-http", "HTTP Proxy", text("http", value("http")))}
              ${field("ae-https", "HTTPS Proxy", text("https", value("https")))}
              ${field("ae-username", "Proxy username", text("username", value("username")))}
              ${field("ae-secret", "Proxy password", `<input id="ae-secret" name="secret" type="password" autocomplete="new-password" value="" placeholder="${esc(UI.translate(fresh ? "" : "Leave empty to keep the saved password"))}">`)}
            </div>
            ${field("ae-bypass", "Bypass hosts", text("bypass", value("bypass")), "Addresses that skip the proxy, separated by spaces or commas.")}
          </div>
          ${fold("network-advanced", "Advanced rules", `${field("ae-allowed", "Allowed hosts", text("allowed", value("allowed")), "If filled in, only these hosts can be reached.")}
            ${field("ae-blocked", "Blocked hosts", text("blocked", value("blocked")), "These hosts are never reached.")}
            <div class="settings-grid">
              ${field("ae-tls", "TLS verification", choose("tls", {system:"System trust", custom:"System and custom CA"}, p.ca ? "custom" : "system"))}
              ${field("ae-ca", "CA certificate path", text("ca", value("ca")), "The full path of your company's certificate file.")}
              ${field("ae-timeout", "Connection timeout (seconds)", numeric("timeout", value("timeout", 15)))}
            </div>`)}
          <div class="assistant-switches">${toggle("default", "Set as default", isDefault)}</div>`;
      }
      const heading = kind === "model" ? (fresh ? "Add a model" : "Edit model") : (fresh ? "Add a network profile" : "Edit network profile");
      slot.innerHTML = `<form class="assistant-form" data-kind="${kind}" data-id="${esc(id)}">
        <h3>${t(heading)}</h3>${body}
        <div class="assistant-form-actions"><button class="btn small ghost" type="button" data-op="close">${t("Cancel")}</button><button class="btn small primary">${t("Save")}</button></div></form>`;
      const form = slot.querySelector("form");
      if (kind === "model") {
        const sync = () => {
          const gh = form.elements.provider.value === "github";
          form.querySelector("[data-when=direct]").hidden = gh;
          form.querySelector("#ae-provider-note").textContent = UI.translate(providerNote[form.elements.provider.value] || "");
        };
        form.elements.efforts.onchange = () => {
          const allowed = form.elements.efforts.value.split(/[,\s]+/).filter(Boolean);
          const selected = form.elements.effort.value;
          form.elements.effort.replaceChildren(new Option(UI.translate("Provider default"), ""),
            ...levels.filter(k => !allowed.length || allowed.includes(k))
              .map(k => new Option(UI.translate(k), k, false, selected === k)));
        };
        form.elements.provider.onchange = () => {
          const gh = form.elements.provider.value === "github";
          form.elements.auth.value = gh ? "github" : "none";
          form.elements.secret.value = "";
          if (gh) form.elements.url.value = "";
          sync();
        };
        sync();
      } else {
        const sync = () => {
          form.querySelector("[data-when=proxy]").hidden = form.elements.mode.value !== "proxy";
          form.elements.ca.disabled = form.elements.tls.value !== "custom";
        };
        form.elements.mode.onchange = sync;
        form.elements.tls.onchange = sync;
        sync();
      }
      form.scrollIntoView({block: "nearest", behavior: reducedMotion() ? "auto" : "smooth"});
      form.elements.name.focus({preventScroll: true});
    }

    function chooseCopilot(models, source = "github", id = "") {
      const slot = source === "vscode" ? (id ? "model" : "vscode") : "account";
      if (!models.length) return say(UI.translate("No models available. Check Copilot access for this account."), "error", slot);
      const target = el.querySelector("#agent-edit");
      const current = state.profiles.find(x => x.id === id);
      const effortLevels = models[0].efforts || [];
      target.innerHTML = `<form class="assistant-form" data-kind="copilot" data-source="${source}" data-id="${esc(id)}">
        ${source === "vscode" ? "<strong>VS Code · Copilot</strong>" : ""}
        ${field("ae-model", "Choose a Copilot model", choose("model", Object.fromEntries(models.map(m => [m.id, m.label || m.name || m.id])), current?.model || ""))}
        ${source !== "vscode" ? "" : effortLevels.length
          ? field("ae-effort", "Thinking level", choose("effort", {"": "Provider default", ...Object.fromEntries(effortLevels.map(k => [k, k]))}, current?.effort || ""), "VS Code receives your preferred effort. Models that do not support it may use their default.")
          : `<p class="hint">${t("Update MemoWagon for Copilot in VS Code and reconnect to choose a thinking level.")}</p>`}
        ${toggle("default", "Set as default", current ? id === state.prefs.default_model : !state.prefs.default_model)}
        <div class="assistant-form-actions">${btn("close", "Cancel")}<button class="btn small primary">${t("Save")}</button></div>
      </form>`;
      say("", "info", slot);
      target.scrollIntoView({block: "nearest"});
      target.querySelector("select").focus();
    }

    function modelRow(x, p) {
      const isDefault = p.default_model === x.id;
      return `<div class="assistant-item" data-key="${esc(x.id)}">
        <div class="assistant-item-main">
          <span class="server-avatar" aria-hidden="true" data-no-i18n>${esc((providers[x.provider] || x.name || "?").slice(0, 1).toUpperCase())}</span>
          <div class="assistant-item-text"><strong data-no-i18n>${esc(x.name)}</strong>
            <span class="muted" data-no-i18n>${esc(x.provider === "vscode" ? "VS Code Copilot" : providers[x.provider] || x.provider || "")} · ${esc(x.model || "")}</span></div>
          <div class="assistant-item-pills">${isDefault ? pill("accent", "Default") : ""}${x.enabled === false ? pill("neutral", "Disabled") : ""}</div>
          <div class="assistant-item-actions">${btn("test", "Test chat", x.id, "primary")}${btn(x.provider === "vscode" ? "vscode_models" : "edit", "Edit", x.id)}</div>
        </div>
        ${fold("checks-" + x.id, "More checks and options", `<ul class="assistant-checks">${checks.map(([op, label, help]) =>
          `<li><span><strong>${t(label)}</strong><span class="muted">${t(help)}</span></span>${btn(op, "Run", x.id)}</li>`).join("")}
          <li class="is-danger"><span><strong>${t("Delete")}</strong><span class="muted">${t("Removes this model from the list. The model itself is not touched.")}</span></span>${btn("remove", "Delete", x.id, "danger")}</li></ul>`)}
      </div>`;
    }

    function networkRow(x, p) {
      return `<div class="assistant-item is-compact" data-key="${esc(x.id)}"><div class="assistant-item-main">
        <div class="assistant-item-text"><strong data-no-i18n>${esc(x.name)}</strong><span class="muted">${t({system:"System default", direct:"Direct", proxy:"Custom proxy"}[x.mode] || x.mode)}</span></div>
        <div class="assistant-item-pills">${p.default_network === x.id ? pill("accent", "Default") : ""}</div>
        <div class="assistant-item-actions">${btn("edit", "Edit", x.id)}${btn("remove", "Delete", x.id, "danger")}</div></div></div>`;
    }

    async function draw() {
      for (const d of el.querySelectorAll("details[data-keep]")) folded[d.dataset.keep] = d.open;
      const sheet = document.getElementById("sheet"), top = sheet ? sheet.scrollTop : 0;
      state = await call({});
      const p = state.prefs;
      const models = state.profiles.filter(x => x.kind === "model");
      const networks = state.profiles.filter(x => x.kind === "network");
      const usable = models.filter(x => x.enabled !== false);
      const installed = Boolean(state.sdk);
      const ready = installed && usable.length > 0;
      onState({ installed, models: usable.length, ready });
      const needsGithub = !models.length || models.some(x => x.provider === "github");
      const checklist = [
        ["agent-step-engine", installed, "Install the engine", installed ? `${UI.translate("Installed")} · ${state.sdk}` : UI.translate("Not installed yet")],
        ["agent-step-model", usable.length > 0, "Choose a model", usable.length ? `${usable.length} ${UI.translate(usable.length === 1 ? "model ready" : "models ready")}` : UI.translate("No model yet")],
        ["agent-step-permissions", null, "Decide what it may do", UI.translate("Optional · safe settings are already on")],
      ];
      const engineBody = installed
        ? `<div class="assistant-status"><span class="status-dot on"></span><strong>${t("Installed")}</strong><span class="muted mono" data-no-i18n>Copilot SDK ${esc(state.sdk)}</span>
            ${state.sdk !== state.supported ? pill("warning", "Different from the tested version") : ""}</div>
          ${state.sdk !== state.supported ? `<p class="hint">${t("MemoWagon is tested with this version of the SDK:")} <span class="mono" data-no-i18n>${esc(state.supported)}</span></p>` : ""}`
        : `<div class="assistant-status"><span class="status-dot pending"></span><strong>${t("Not installed yet")}</strong><span class="muted">${t("Needs the Copilot SDK")} <span class="mono" data-no-i18n>${esc(state.supported)}</span></span></div>
          <div class="assistant-row">${btn("install", "Install Copilot SDK", "", "primary")}<span class="hint">${t("Needs an internet connection.")}</span></div>
          ${fold("offline", "No internet on this computer? Install from a folder", `
            ${field("ae-wheels", "Local wheel folder", `<input id="ae-wheels" name="wheels" type="text" autocomplete="off" value="">`,
              "Download the SDK files (.whl) on another computer, copy them here, then give the full path of that folder.")}
            ${btn("offline", "Install from folder")}`)}`;
      const activeNetwork = networks.find(x => x.id === p.default_network);
      const networkHint = state.editor_proxy
        ? `<div class="assistant-row"><span class="hint">${t("VS Code proxy")} <bdi data-no-i18n>${esc(state.editor_proxy)}</bdi></span>
             ${btn("use_editor_proxy", "Use as default network")}</div>`
        : `<p class="hint">${t("Sign-in network")} · <bdi data-no-i18n>${activeNetwork ? esc(activeNetwork.name) : t("System default")}</bdi></p>`;
      const browserApp = fold("browser-oauth", "GitHub OAuth app for this computer", `
        <a class="assistant-link" href="https://github.com/settings/applications/new" target="_blank" rel="noopener noreferrer">${t("Register a GitHub OAuth app")}</a>
        <p class="hint">${t("Authorization callback URL")} <code data-no-i18n>http://127.0.0.1/github/callback</code></p>
        ${field("ae-browserClient", "GitHub OAuth client ID", text("browserClient", p.github_client_id))}
        ${field("ae-browserSecret", "Client secret", '<input id="ae-browserSecret" type="password" autocomplete="new-password" spellcheck="false">',
          "Use your own app. Its secret stays in the system credential vault.")}
        <div class="assistant-row">${btn("oauth_setup", "Save and sign in", "", "primary")}
          ${p.github_client_id ? btn("oauth_forget", "Forget app on this computer", "", "danger") : ""}</div>`);
      const accountBody = `${p.account ? "" : networkHint}<div class="assistant-account">
        ${p.account ? `<span class="status-dot on"></span><strong data-no-i18n>${esc(p.account)}</strong>${btn("models", "Choose a Copilot model", "github-account", "primary")}${btn("logout", "Sign out")}`
          : `${btn("browser_login", "Sign in with GitHub in your browser", "", "primary")}${btn("login", "Use a device code")}
          <span class="hint">${t(p.github_client_id ? "Use the browser on this computer. The console updates after authorization." : "Browser sign-in needs a one-time app setup. Device codes work without it.")}</span>
          <span class="hint">${t("The browser uses its own network settings. MemoWagon uses the default network and verifies certificates.")}</span>`}
        </div>
        <div id="agent-device" aria-live="polite"></div>${note("account")}
        ${p.account ? "" : browserApp + fold("custom-oauth", "Device code with your own app", `
          ${field("ae-client", "GitHub OAuth client ID", text("client", p.github_client_id),
            "Only for organizations that require their own GitHub OAuth app with device flow enabled.")}
          <div class="assistant-row">${btn("login", "Sign in with this app", "custom")}
          <a class="assistant-link" href="https://github.com/settings/applications/new" target="_blank" rel="noopener noreferrer">${t("Register a GitHub OAuth app with device flow enabled")}</a></div>`)}`;
      const modelBody = `${models.length ? `<div class="assistant-list">${models.map(x => modelRow(x, p)).join("")}</div>` : `<div class="assistant-empty">
          <strong>${t("No model yet")}</strong><p>${t("Add a local model, use VS Code or sign in to GitHub below.")}</p>${btn("model", "Add model", "", "primary")}</div>`}
        ${fold("vscode", "Use Copilot through VS Code", `
          <p class="hint">${t("Keep VS Code open. Copilot uses the account and network settings in that window. No separate GitHub login is needed.")}</p>
          <div class="assistant-row">
            ${btn("vscode_extension", "Download VS Code extension")}
            <a class="btn small" href="vscode://bruce601080102.memowagon-copilot/connect">${t("Connect in VS Code")}</a>
            ${btn("vscode_models", "Choose a VS Code model", "", "primary")}
          </div>
          <p class="hint">${t("First time? In VS Code, install the downloaded file with Extensions: Install from VSIX. Then run")} <code data-no-i18n>MemoWagon: Connect Copilot</code></p>
          ${note("vscode")}`, !models.length || models.some(x => x.provider === "vscode"))}
        ${fold("import", "Import VS Code Copilot JSON", `<form class="assistant-form" data-kind="import">
          <p>${t("Paste your model or network settings. Remove unrelated secrets first.")}</p>
          <div class="assistant-import-fields">
          ${importField("models", "Model group or array (customendpoint)")}
          ${importField("settings", "Optional settings.json or network settings only")}</div>
          ${field("ae-networkImport", "Network profile", choose("networkImport", {"": "Global default", ...Object.fromEntries(state.profiles.filter(x => x.kind === "network").map(x => [x.id, x.name]))}, ""), "Imported proxy settings take priority. TLS verification stays on.")}
          ${toggle("defaultNetwork", "Use the imported network for GitHub sign-in and models on the global default", !p.default_network)}
          <p class="hint">${t("GitHub uses the proxy. Addresses in http.noProxy connect directly. TLS verification stays on.")}</p>
          <button class="btn primary small">${t("Import profiles")}</button></form>`)}
        <div id="agent-edit"></div>${note("model")}
        ${fold("account", "GitHub account · only for Copilot models", accountBody, needsGithub)}`;
      const networkBody = `<p class="hint">${t("TLS verification stays on. Host rules check endpoints only. Proxy bypass is not authorization or a firewall.")}</p>
        ${networks.length ? `<div class="assistant-list">${networks.map(x => networkRow(x, p)).join("")}</div>` : `<p class="muted">${t("No network profile yet. Models use the computer's own network settings.")}</p>`}
        <div class="assistant-row">${btn("network", "Add network profile")}</div><div id="agent-edit-network"></div>${note("network")}`;
      const permissionBody = `<div class="assistant-perms">${Object.entries(policies).map(([k, v]) => {
        const current = p[k] || safeChoice(k);
        return `<div class="assistant-perm"><div class="assistant-perm-text"><strong>${t(v)}</strong>${careful.has(k) ? pill("warning", "Take care") : ""}<span class="muted">${t(policyNote[k])}</span></div>
          <div class="choice-seg" role="radiogroup" aria-label="${t(v)}">${[["ask", "Ask each time"], ["allow", "Allow"], ["deny", "Deny"]].map(([val, label]) =>
            `<label class="choice-opt is-${val}"><input type="radio" name="${k}" value="${val}"${current === val ? " checked" : ""}><span>${t(label)}</span></label>`).join("")}</div></div>`;
      }).join("")}</div>
        ${fold("path", "Advanced · where the Copilot program is (optional)", `${field("ae-runtime", "Copilot executable path (optional)", `<input id="ae-runtime" name="runtime" type="text" autocomplete="off" value="${esc(p.runtime || "")}">`,
          "Leave empty to use the program that comes with the SDK. Offline installations need the full path of a local copy.")}`)}`;
      el.innerHTML = `
        <section class="settings-card assistant-card"><header class="settings-card-head"><span class="settings-card-icon">${pageIcon("check")}</span>
          <div><h2>${t("Setup checklist")}</h2><p>${t("Select a step to configure the assistant. You can skip this if you use Codex, Claude Code or Gemini CLI.")}</p></div>
          <div class="settings-card-actions">${ready ? pill("positive", "Ready to use") : pill("warning", "Needs setup")}</div></header>
          <div class="settings-card-body"><ol class="assistant-steps">${checklist.map(([target, done, title, state_], i) =>
            `<li><button class="assistant-stepbtn${done ? " is-done" : ""}" type="button" aria-controls="${target}" data-jump="${target}"><span class="assistant-num${done ? " is-done" : ""}" aria-hidden="true">${done ? ICON.check : i + 1}</span>
              <span class="assistant-stepbtn-text"><strong>${t(title)}</strong><span class="muted" data-no-i18n>${esc(state_)}</span></span><span class="assistant-go" aria-hidden="true">${ICON.arrow}</span></button></li>`).join("")}</ol></div></section>
        ${step("agent-step-engine", 1, "Install the engine", "The engine is a small program (the Copilot SDK) that lets the assistant talk to AI models. It is installed once, into MemoWagon's own Python.",
          engineBody + note("engine"), { done: installed })}
        ${step("agent-step-model", 2, "Choose a model", "Pick the AI model the assistant will use. You can add several and choose a default.",
          modelBody, { done: usable.length > 0, actions: models.length ? btn("model", "Add model", "", "primary") : "" })}
        <form data-kind="settings" class="assistant-settings">${step("agent-step-permissions", 3, "Decide what it may do",
          "Each line is something the assistant could do on your computer. \"Ask each time\" shows you a question before it happens. The safe settings are already chosen.",
          permissionBody, { foot: `${note("settings")}<button class="btn small ghost" type="button" data-op="safe">${t("Use the safe settings")}</button><button class="btn small primary">${t("Save runtime settings")}</button>` })}</form>
        <details class="settings-card assistant-card assistant-adv" data-keep="network-card"${("network-card" in folded ? folded["network-card"] : false) ? " open" : ""}>
          <summary class="settings-card-head"><span class="settings-card-icon">${pageIcon("language")}</span>
            <div><h2>${t("Advanced · Network")}</h2><p>${t("Only needed behind a company proxy or a firewall.")}</p></div><span class="assistant-chevron">${ICON.chevron}</span></summary>
          <div class="settings-card-body">${networkBody}</div></details>
        <div class="assistant-next"><div><strong>${t("What next?")}</strong><p>${t("Choose the built-in assistant when you start a chat or a task. Slash commands and outside tools are managed on the Skills & MCP page.")}</p></div>
          <a class="btn small" href="#/skills">${t("Skills & MCP")}</a></div>`;
      showStep(currentStep || (installed ? "agent-step-model" : "agent-step-engine"));
      if (sheet) sheet.scrollTop = top;
    }
    const say = (message, tone = "info", slot = "model") => {
      const node = el.querySelector(`[data-say="${slot}"]`);
      if (!node) return;
      node.dataset.tone = tone;
      node.innerHTML = message ? (tone === "busy" ? '<span class="spinner small" aria-hidden="true"></span> ' : "") + esc(message) : "";
    };
    const slotOf = (action, id) => action === "install" || action === "offline" ? "engine"
      : action.startsWith("vscode_") && !id ? "vscode"
      : id === "github-account" || ["login", "logout", "poll", "cancel_login", "browser_login", "oauth_setup", "oauth_forget", "use_editor_proxy"].includes(action) ? "account"
      : (action === "network" || state?.profiles.find(x => x.id === id)?.kind === "network") ? "network" : "model";
    const failure = err => UI.error(err.message, err.status);
    el.onsubmit = async event => {
      event.preventDefault();
      const form = event.target, kind = form.dataset.kind;
      const slot = kind === "settings" ? "settings" : kind === "network" ? "network" : "model";
      const values = data(form);
      try {
        if (kind === "import") {
          const submit = form.querySelector("button");
          if (submit.disabled) return;
          submit.disabled = true;
          try {
            const result = await call({action:"import", models:values.models, settings:values.settings, network:values.networkImport, default_network: Boolean(values.defaultNetwork)});
            form.closest("details").open = false;
            await draw();
            return say(UI.translate("Models added: {n}").replace("{n}", result.models)
              + (result.network ? " · " + UI.translate(values.defaultNetwork ? "Default network updated" : "Network profile added") : "")
              + (result.skipped.length ? " · " + UI.translate("Not applied: {keys}").replace("{keys}", result.skipped.join(", ")) : ""), "ok");
          } finally { submit.disabled = false; }
        }
        if (kind === "copilot") {
          const model = values.model;
          const submit = form.querySelector("button[type=submit], button:not([type])");
          if (submit.disabled) return;
          submit.disabled = true;
          try {
            const editor = form.dataset.source === "vscode";
            await call({action: "save", kind: "model", id: form.dataset.id, default: Boolean(values.default),
              data: {provider: editor ? "vscode" : "github", auth: editor ? "none" : "github", model,
                ...(editor && form.elements.effort ? {effort: values.effort,
                  efforts: Array.from(form.elements.effort.options, option => option.value).filter(Boolean)} : {}),
                name: ((editor ? "VS Code · " : "Copilot · ") + (editor ? form.elements.model.selectedOptions[0].text : model)).slice(0, 100)}});
          } finally { submit.disabled = false; }
        } else if (kind === "settings") await call({action: "settings", data: values});
        else {
          const {secret, headers, default: primary, ...fields} = values;
          let parsed;
          if (kind === "model") {
            fields.enabled = Boolean(fields.enabled);
            fields.efforts = [...new Set(fields.efforts.split(/[,\s]+/).filter(Boolean))];
            if (fields.effort && !fields.efforts.length) fields.efforts.push(fields.effort);
            if (headers.trim() === "null") return say(UI.translate("Check the request headers"), "error");
            if (fields.provider === "compatible") fields.url = fields.url.trim().replace(/\/chat\/completions\/?$/, "");
            if (headers.trim()) {
              try { parsed = JSON.parse(headers); }
              catch { return say(UI.translate("Check the request headers"), "error"); }
            }
          }
          if (kind === "network") {
            if (fields.tls === "custom" && !fields.ca.trim()) return say(UI.translate("Select a CA certificate"), "error", slot);
            delete fields.tls;
          }
          await call({action: "save", headers: parsed, kind, id: form.dataset.id, secret, default: Boolean(primary), data: fields});
        }
        await draw(); say(UI.translate("Saved."), "ok", slot);
      } catch (err) { say(failure(err), "error", slot); }
    };
    el.onclick = async event => {
      const jump = event.target.closest("[data-jump]");
      if (jump) {
        showStep(jump.dataset.jump);
        return;
      }
      const b = event.target.closest("[data-op]");
      if (!b || b.disabled) return;
      const {op: action, id} = b.dataset;
      if (action === "model" || action === "network") return editor(action, "");
      if (action === "edit") return editor(state.profiles.find(x => x.id === id).kind, id);
      if (action === "close") { b.closest("[id^=agent-edit]").textContent = ""; return; }
      if (action === "safe") {
        for (const k of Object.keys(policies)) {
          const radio = el.querySelector(`input[name="${k}"][value="${safeChoice(k)}"]`);
          if (radio) radio.checked = true;
        }
        return say(UI.translate("Safe settings chosen. Press Save to keep them."), "info", "settings");
      }
      if (action === "remove" && !window.confirm(UI.translate("Delete this profile?"))) return;
      const slot = slotOf(action, id);
      b.disabled = true;
      try {
        say(UI.translate("Working…"), "busy", slot);
        if (action === "vscode_extension") {
          const {vsix} = await call({action});
          const link = document.createElement("a");
          link.href = URL.createObjectURL(new Blob([Uint8Array.from(atob(vsix), c => c.charCodeAt(0))]));
          link.download = "memowagon-copilot.vsix";
          link.click();
          setTimeout(() => URL.revokeObjectURL(link.href), 30000);
          return say("", "info", slot);
        }
        if (action === "vscode_models" || (action === "models" && state.profiles.some(x => x.id === id && x.provider === "vscode"))) {
          const result = await call({action:"vscode_models"});
          window.cccMeter?.refreshCopilot();
          say("", "info", slot);
          return chooseCopilot(result.models, "vscode", id);
        }
        if (action === "offline") {
          const wheels = el.querySelector("[name=wheels]").value.trim();
          if (!wheels) return say(UI.translate("Select a local folder containing the SDK wheels"), "error", slot);
          await call({action: "install", wheels});
          await draw(); return;
        }
        if (action === "cancel_login") {
          pendingLogin = null;
          await call({action});
          await draw();
          return;
        }
        if (action === "use_editor_proxy") {
          await call({action, proxy:state.editor_proxy});
          await draw();
          return say(UI.translate("Default network updated"), "ok", slot);
        }
        if (action === "oauth_forget") {
          await call({action});
          await draw();
          return;
        }
        if (["login", "browser_login", "oauth_setup"].includes(action)) {
          const browser = action !== "login";
          const custom = id === "custom";
          const client = custom ? el.querySelector("[name=client]").value.trim() : "";
          if (custom && !client) return say(UI.translate("Enter the client ID for your app."), "error", slot);
          if (state.sdk !== state.supported && !custom) {
            showStep("agent-step-engine");
            return say(UI.translate("Install the supported Copilot SDK version"), "error", "engine");
          }
          if (action === "browser_login" && !state.prefs.github_client_id) {
            el.querySelector("[data-keep=browser-oauth]").open = true;
            el.querySelector("#ae-browserClient").focus();
            return say("", "info", slot);
          }
          const setup = action === "oauth_setup";
          const clientId = el.querySelector("#ae-browserClient").value.trim();
          const secret = el.querySelector("#ae-browserSecret");
          if (setup && (!clientId || !secret.value.trim())) {
            return say(UI.translate("Enter the client ID and secret from your OAuth app."), "error", slot);
          }
          const attempt = pendingLogin = {};
          const device = el.querySelector("#agent-device");
          const controls = el.querySelectorAll(".assistant-account button, [data-keep=browser-oauth] button, [data-keep=custom-oauth] button, [data-op=use_editor_proxy]");
          controls.forEach(node => node.disabled = true);
          let popup;
          try {
            if (browser) {
              popup = window.open("about:blank", "_blank");
              if (popup) popup.opener = null;
              if (setup) {
                const saving = call({action:"oauth_setup", client_id:clientId, secret:secret.value.trim()});
                secret.value = "";
                await saving;
                state.prefs.github_client_id = clientId;
                el.querySelector("[data-keep=browser-oauth]").open = false;
              }
            }
            say(UI.translate(browser ? "Opening GitHub…" : "Connecting to GitHub. The first sign-in may need to download Copilot."), "busy", slot);
            const ticket = await call(browser ? {action:"login", method:"browser"} : custom ? {action, client_id:client}
              : state.prefs.github_client_id ? {action, method:"device"} : {action});
            if (!device.isConnected || pendingLogin !== attempt) return;
            if (browser) {
              if (!ticket.url?.startsWith("https://github.com/login/oauth/authorize?")) throw Error("Authorization failed. Sign in again.");
              if (popup && !popup.closed) popup.location.replace(ticket.url);
              device.innerHTML = `<div class="assistant-row"><a class="btn small primary" href="${esc(ticket.url)}" target="_blank" rel="noopener noreferrer">${t("Open GitHub")}</a>${btn("cancel_login", "Cancel")}</div>`;
            } else {
              device.innerHTML = `<div class="assistant-device"><span>${t("Open GitHub and enter this code:")}</span><code class="mono" data-no-i18n>${esc(ticket.code)}</code>
                <a class="btn small primary" href="https://github.com/login/device" target="_blank" rel="noopener noreferrer">${t("Open GitHub")}</a>
                ${btn("cancel_login", "Cancel")}</div>`;
            }
            device.scrollIntoView({block: "nearest"});
            say(UI.translate("Waiting for you to finish signing in on GitHub…"), "busy", slot);
            let wait = ticket.interval;
            while (wait) {
              await new Promise(resolve => setTimeout(resolve, wait * 1000));
              if (!device.isConnected || pendingLogin !== attempt) return;
              wait = (await call({action: "poll", id: ticket.key})).interval;
            }
            if (pendingLogin !== attempt || !device.isConnected) return;
            window.cccMeter?.refreshCopilot();
            await draw();
          } finally {
            if (popup && !popup.closed) popup.close();
            if (pendingLogin === attempt) {
              pendingLogin = null;
              device.replaceChildren();
              controls.forEach(node => node.disabled = false);
            }
          }
        }
        if (["login", "browser_login", "oauth_setup"].includes(action) || id === "github-account") {
          say(UI.translate("Loading Copilot models…"), "busy", "account");
          return chooseCopilot((await call({action: "models", id: "github-account"})).models);
        }
        const result = await call({action, id});
        if (action === "logout") window.cccMeter?.refreshCopilot();
        if (result.runtime) {
          say("Copilot " + result.runtime + " · SDK " + state.sdk + " · RPC " + result.protocol, "ok", slot);
        } else if (result.models) {
          editor("model", id);
          const input = el.querySelector("[name=model]");
          if (!input.value && result.models.length) input.value = result.models[0].id;
          const list = document.createElement("datalist"); list.id = "agent-catalog";
          result.models.forEach(m => list.append(new Option(m.vision ? UI.translate("Image input") : "", m.id)));
          input.after(list); input.setAttribute("list", list.id);
          say(UI.translate("Available models") + " · " + result.models.map(m => m.id).join(", "), "ok", "model");
        } else if (action === "tool" || action === "test") {
          say([UI.translate("Connected"), UI.translate(result.streamed ? "Streaming observed" : "Streaming not confirmed"),
            action === "tool" ? UI.translate(result.called ? "Tool call observed" : "Tool calling not confirmed") : ""].filter(Boolean).join(" · "), "ok", slot);
        } else await draw();
      } catch (err) { say(failure(err), "error", slot); }
      finally { b.disabled = false; }
    };
    try { await draw(); } catch (err) { el.textContent = UI.error(err.message, err.status); }
  }
  async function approvals(api, UI, esc) {
    if (document.hidden) return;
    const entries = (await post(api, {action: "pending"})).pending;
    let box = document.getElementById("agent-approval");
    if (!entries.length) { box?.remove(); return; }
    if (!box) {
      box = document.createElement("aside"); box.id = "agent-approval"; box.className = "assistant-approval";
      box.setAttribute("role", "alertdialog"); box.setAttribute("aria-label", UI.translate("Ask for approval"));
      document.body.append(box);
    }
    if (box.dataset.key === entries[0].id) return;
    box.dataset.key = entries[0].id;
    box.innerHTML = `<strong>${esc(UI.translate("The built-in assistant wants to do this:"))}</strong><pre>${esc(entries[0].details)}</pre>
      <div class="assistant-approval-actions"><button class="btn" value="deny">${esc(UI.translate("Deny"))}</button> <button class="btn primary" value="allow">${esc(UI.translate("Allow once"))}</button></div>`;
    box.onclick = async e => {
      const choice = e.target.closest("button");
      if (!choice) return;
      box.remove();
      await post(api, {action: "decide", id: entries[0].id, allow: choice.value === "allow"});
    };
  }
  function projectHook(box, project, api, UI, esc, pickFile) {
    const t = text => esc(UI.translate(text));
    const focus = location.hash.endsWith("?hook");
    box.innerHTML = `<details class="settings-card assistant-card assistant-adv">
      <summary class="settings-card-head"><div><h2>${t("Use VS Code and Copilot settings")}</h2>
        <p>${t("Use the same knowledge, tools and instructions in project chat, single tasks and goals.")}</p></div>
        <span class="assistant-chevron">${ICON.chevron}</span></summary>
      <div class="settings-card-body"></div></details>`;
    const fold = box.firstElementChild;
    const panel = fold.lastElementChild;
    async function update(request = {}) {
      const status = panel.querySelector("[role=status]") || panel;
      status.textContent = UI.translate("Working…");
      const call = operation => update({operation});
      let result;
      try { result = await post(api, {action:"session_hook", project, ...request}); }
      catch (err) { status.textContent = UI.error(err.message, err.status); return; }
      const {active, selected, hooks, models, writable} = result;
      const options = (items, id) => items.map(x =>
        `<option value="${esc(x.id)}" ${id === x.id ? "selected" : ""}>${esc(x.filename || x.name)}</option>`).join("");
      const canUse = writable && hooks.length && models.length;
      const labels = {hook:"Startup hook", event:"Agent hook", mcp:"MCP", skill:"Skills", instructions:"Project instructions"};
      const checked = request.script ? [hooks[0]?.id, ...(selected?.hooks || [])] :
        selected?.hooks || (hooks.length === 1 && hooks[0].kind === "hook" ? [hooks[0].id] : []);
      const sources = hooks.map(h => `<label class="hook-source">
        <input type="checkbox" name="source" value="${esc(h.id)}" ${checked.includes(h.id) ? "checked" : ""}>
        <span><b>${t(labels[h.kind])}</b> · <span data-no-i18n>${esc(h.filename)}${h.count ? " ("+h.count+")" : ""}</span>
        <small class="hint" data-no-i18n title="${esc(h.source)}">${esc(h.display)}</small></span></label>`).join("");
      panel.innerHTML = `<div class="hook-box">
        <div class="assistant-row"><span class="pill ${active ? "positive" : "neutral"}">${t(active ? "Enabled" : "Off")}</span>
          <span role="status">${selected && !active ? t("The hook or model changed. Review it in the project settings before continuing.") :
            active ? t("Ready for the next message. No model was called.") :
            hooks.length ? t(request.script ? "File selected. It has not run yet." : "Found your VS Code or Copilot settings.") : ""}</span></div>
        ${!writable ? `<p>${t("Enable write access for this project first.")}</p>` : ""}
        ${!models.length ? `<a href="#/settings/assistant">${t("Add a model to the built-in assistant")} →</a>` : ""}
        ${!hooks.length && writable && models.length ? `<p>${t("No settings found. Check your VS Code or Copilot files, then scan again.")}</p>` : ""}
        ${result.skipped?.length ? `<details><summary>${t("Some settings could not be read. Check the file paths and commands.")}</summary>
          ${result.skipped.map(f=>`<p class="hint" data-no-i18n>${esc(f)}</p>`).join("")}</details>` : ""}
        ${canUse ? `<div class="hook-sources">${sources}</div><div class="settings-grid">
          <div class="field"><label for="hook-model">${t("Only send context to this model")}</label>
          <select id="hook-model" data-no-i18n ${models.length === 1 ? "hidden" : ""}>${options(models, selected?.model)}</select>
          ${models.length === 1 ? `<strong data-no-i18n>${esc(models[0].name)}</strong>` : ""}</div></div>
          <p class="hook-destination hint" data-no-i18n></p>
          <p class="hint hook-consent">${t("Choose only sources you trust. Enabling connects to selected servers. Commands run with your permissions and this model can read the results.")}</p>` : ""}
        <div class="assistant-row">
        ${active ? `<button class="btn primary small" id="hook-test">${t("Test selected sources without AI")}</button>` : ""}
        ${canUse ? `<button class="btn primary small" id="hook-enable">${t("Trust and enable for this project")}</button>` : ""}
        ${writable && models.length ? `<button class="btn small ${hooks.length ? "" : "primary"}" id="hook-pick">${t("Choose a Python file")}</button>` : ""}
        ${selected ? `<button class="btn small" id="hook-disable">${t("Turn off and clear cached context")}</button>` : ""}
        ${!hooks.length ? `<button class="btn small ghost" id="hook-refresh">${t("Scan again")}</button>` : ""}</div>
        ${canUse ? `<details class="hook-target"><summary>${t("File location and reuse")}</summary><code data-no-i18n></code>
        <p class="hint">${t("The same chat or task reuses the result for up to 24 hours. A new chat loads it again.")}</p>
        <div class="assistant-row"><button class="btn small" id="hook-refresh">${t("Scan again")}</button>
        ${active ? `<button class="btn small" id="hook-reload">${t("Reload on next message")}</button>` : ""}</div></details>` : ""}</div>`;
      const find = s => panel.querySelector(s);
      if (find("#hook-pick")) find("#hook-pick").onclick = () => pickFile(script => update({operation:"inspect", script}));
      if (find("#hook-refresh")) find("#hook-refresh").onclick = () => call("list");
      if (selected) find("#hook-disable").onclick = () => call("disable");
      if (canUse) {
        const choices = () => hooks.filter(h => find(`input[value="${h.id}"]`).checked);
        const model = () => models[find("#hook-model").selectedIndex];
        function preview() {
          const list = choices(), m = model();
          const same = active && list.length === selected.hooks.length && list.every(h=>selected.hooks.includes(h.id)) && m.id === selected.model;
          find(".hook-destination").textContent = m.host + " · " + m.model;
          find(".hook-target code").textContent = list.map(h=>h.script ? h.source + "\n" + h.python + " · " + h.script : h.source).join("\n");
          find(".hook-consent").hidden = same;
          if (active) {
            find("#hook-test").hidden = !same;
            find("#hook-reload").hidden = !same;
          }
          find("#hook-enable").hidden = same;
          find("#hook-enable").disabled = !list.length;
        }
        find(".hook-sources").onchange = find("#hook-model").onchange = preview;
        preview();
        if (active) find("#hook-test").onclick = async () => {
          const status = find("[role=status]");
          const controls = panel.querySelectorAll("button, select, input");
          controls.forEach(node => node.disabled = true);
          status.textContent = UI.translate("Running startup hook…");
          try {
            const test = await post(api, {action:"session_hook", operation:"test", project, hook:selected.hook, hooks:selected.hooks});
            status.textContent = test.characters ? UI.translate("Startup hooks returned {n} characters. Nothing was sent to the model.").replace("{n}", test.characters)
              : UI.translate("Settings verified. No text was sent to the model.");
            for (const [name, counts] of Object.entries(test.servers || {})) {
              status.textContent += "\n" + name + " · " + UI.translate("Connected");
              for (const [tool, n] of Object.entries(counts)) {
                status.textContent += "\n" + tool + " · " + (n === null ? UI.translate("No document count returned.") :
                  UI.translate("{n} documents found").replace("{n}", n));
              }
              if (Object.values(counts).includes(0)) status.textContent += "\n" + UI.translate("The hook and the server may use different catalogs. Check the server folder and environment in the original configuration.");
            }
          } catch (err) { status.textContent = UI.error(err.message, err.status); }
          finally { controls.forEach(node => node.disabled = false); }
        };
        if (active) find("#hook-reload").onclick = () => find("#hook-enable").click();
        find("#hook-enable").onclick = async event => {
          event.currentTarget.disabled = true;
          try { await update({operation:"enable", hooks:choices().map(h=>h.id), script:choices().find(h=>h.manual)?.script, model:model().id, signature:model().signature}); }
          finally { if (find("#hook-enable")) find("#hook-enable").disabled = false; }
        };
      }
    }
    fold.ontoggle = () => { if (fold.open) update(); };
    if (focus) { fold.open = true; fold.scrollIntoView({block: "center"}); }
  }

  return {mount, approvals, projectHook};
})();
