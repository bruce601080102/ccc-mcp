// "AI team and workflow": one card on the project page.
//
// What a person sees: the workflow they picked, its steps in the order they run, and for each step the
// role's name and which AI tool plays it. Model, effort and quota fallback are one click away in a
// step's "More", review gates are folded under "More options", and there is one Save button for the
// whole card. Your own workflows (a name and an ordered list of roles) and your own roles (a name, a
// base role and instructions) are made in two small dialogs. Nothing here can widen what a role may
// do: that is decided by the role's base role in MemoWagon's own code.
//
// Everything from the server is put into the page through esc().
window.cccTeam = function (ctx) {
  "use strict";
  const { api, esc, UI, toast, mountModal, closeModal } = ctx;
  const T = (text) => esc(UI.translate(text));

  const ROLE_LABEL = {
    SA: "Analyst", SD: "Designer", RD: "Developer", "SD/RD": "Designer and developer in one step",
    REVIEW: "Code reviewer", SR: "Specification reviewer", AR: "Adversarial reviewer",
    SEC: "Security reviewer", QA: "Tester", SW: "Specification writer", PA: "Personal assistant",
    RS: "Researcher", AN: "Data analyst", PL: "Planner", CS: "Consultant", WR: "Writer", ED: "Editor",
    VC: "Fact checker", RV: "Reviewer",
  };
  const PROVIDER_LABEL = { copilot: "Copilot SDK", chatgpt: "ChatGPT", codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)" };
  const SOFTWARE = new Set(["classic", "standard", "full"]);

  // What each role does, in plain words, so nobody has to guess from an abbreviation.
  const ROLE_HELP = {
    SA: "Turns the request into clear requirements: what to build, the edge cases and how to tell it is done.",
    SD: "Plans how to build it: structure, data and interfaces. Writes the design only, no code.",
    RD: "Writes the code and changes the files in your project.",
    "SD/RD": "Designs and builds in one step. Faster, but with no separate design check.",
    REVIEW: "Reads the changes that were made and checks quality, bugs and maintainability.",
    SR: "Checks the requirement and design documents for contradictions, gaps and things that cannot be built.",
    AR: "Plays devil's advocate: hunts for flaws and weak assumptions, and must back each one with evidence.",
    SEC: "Looks for security risks such as leaked secrets, weak permissions and unsafe input handling.",
    QA: "Checks the finished work against the acceptance criteria and the test evidence.",
    SW: "Turns the discussion's conclusions into a specification that can be built from.",
    PA: "Understands the request, organises the work and hands over the final result.",
    RS: "Looks things up and collects information on the topic.",
    AN: "Compares options, works through the numbers and weighs pros and cons.",
    PL: "Turns the findings into a plan with steps, order, time and cost.",
    CS: "Gives expert advice and judges whether something is workable.",
    WR: "Writes the article, proposal, report or copy.",
    ED: "Polishes the wording and structure so it reads well.",
    VC: "Checks claims, sources and figures against evidence.",
    RV: "Checks the result and points out problems and gaps.",
  };
  const roleHelp = (role) => (ROLE_HELP[role] ? UI.translate(ROLE_HELP[role]) : "");

  // Which team to pick: what each built-in workflow is for. Your own workflows have no text of their own.
  const FLOW_HELP = {
    classic: { tag: "Small, clear changes", text: "Analyst, then one step that designs and builds, then a code review. The shortest software team: quick and cheap, with the least checking." },
    standard: { tag: "Most features and bug fixes", text: "Analyst, designer, developer, then a code review. Design and coding are separate steps. A good default for everyday software work." },
    full: { tag: "Risky or security-sensitive work", text: "Adds an adversarial review, a specification review, two security checks and a tester around the build. The most thorough, and the slowest and most expensive." },
    spec: { tag: "Writing a specification or design document", text: "Analyst, designer, a developer who writes the document files into your repository, a specification reviewer, then a final review. Use it when the result is a document, not a feature." },
    life: { tag: "Trips, shopping, daily plans", text: "Assistant, researcher, analyst, planner and fact checker. For everyday planning, not software." },
    business: { tag: "Proposals and market research", text: "Assistant, researcher, analyst, consultant, writer and reviewer. For business plans, proposals and analysis, not software." },
    content: { tag: "Articles, posts and reports", text: "Assistant, researcher, writer, editor and fact checker. For writing work, not software." },
    decision: { tag: "Big choices and risk checks", text: "Assistant, researcher, analyst, consultant and a strict reviewer. For weighing a choice and its risks, not software." },
  };
  window.cccFlowHelp = FLOW_HELP;          // the Tasks page shows these same scenario texts
  const flowTag = (flow) => (FLOW_HELP[flow.id] && flow.builtin ? UI.translate(FLOW_HELP[flow.id].tag) : "");
  const flowHelp = (flow) => {
    if (flow.builtin && FLOW_HELP[flow.id]) return UI.translate(FLOW_HELP[flow.id].text);
    return UI.translate("Your own workflow. Its steps run in the order listed below.");
  };

  // Who picks the workflow for each new task.
  const SELECTION = {
    fixed: ["Always the selected workflow", "Every new task uses the workflow chosen above. Predictable, so this is the default."],
    pm: ["ChatGPT chooses for each task", "ChatGPT reads each request and names the workflow it thinks fits. If it names none, the workflow chosen above is used. Flexible, but the team can differ from task to task."],
    auto: ["MemoWagon chooses from the task text", "MemoWagon scans the request for keywords: security topics add a security review, large refactors add design and adversarial review, small edits use the shortest workflow, everyday topics use an everyday team. No AI is asked, so it can misjudge an unusual request."],
  };

  // ---- models and effort levels, read from the installed CLIs ------------------------------------------
  // null: not asked yet; false: the last try failed (the next dialog asks again); otherwise
  // {codex: {...}, claude: {...}}.
  let catalog = null;
  let catalogRequest = null;
  let catalogError = "";
  const CUSTOM = "__custom__";
  const providerInfo = (provider) => (catalog && catalog[provider]) || null;

  let readAt = 0;
  function loadModelCatalog(force = false) {
    if (force && catalogRequest) return catalogRequest.then(() => loadModelCatalog(true));
    if (!force && catalog && Date.now() - readAt < 60000) return Promise.resolve();
    if (!catalogRequest) {
      // Asking the CLIs can take far longer than reading a page (Codex may refresh its own list), and the
      // server keeps the answer once it has it: wait longer, and try once more before saying it failed.
      const ask = () => force ? api("/provider-models?refresh=1", { timeout: 60000 })
        : api("/provider-models", { timeout: 60000 });
      catalogRequest = ask().catch(ask)
        .then((answer) => { catalog = answer.providers; readAt = Date.now(); })
        .catch((err) => { catalog = false; catalogError = err.message || String(err); })
        .finally(() => { catalogRequest = null; });
    }
    return catalogRequest;
  }

  // Effort levels this provider (and, when the CLI says so, this model) accepts.
  function effortsFor(overview, provider, model) {
    const accepted = overview.available_providers[provider] || [];
    const info = providerInfo(provider);
    if (!info) return accepted;
    const found = (info.models || []).find((m) => m.id === model || (!model && provider === "copilot" && m.default));
    if (found && found.local) return [];          // a model on this computer is given no thinking level
    const listed = found && found.efforts.length ? found.efforts : info.efforts;
    return listed.filter((e) => accepted.includes(e));
  }

  // "Provider default" plus what that actually is, so nobody has to guess: the value in the user's own CLI
  // settings, else (effort only) the level the CLI lists for the model, else "decided by the CLI".
  function defaultLabel(actual) {
    return `${T("Default")} · ${actual ? esc(actual) : T("decided by the CLI")}`;
  }
  function defaultModel(provider) {
    const info = providerInfo(provider);
    return (info && info.defaults && info.defaults.model) || "";
  }
  function defaultEffort(provider, model) {
    const info = providerInfo(provider);
    if (!info) return "";
    if (info.defaults && info.defaults.effort) return info.defaults.effort;
    const found = (info.models || []).find((m) => m.id === (model || defaultModel(provider)) || (!model && provider === "copilot" && m.default));
    return (found && found.default_effort) || "";
  }

  function effortOptions(overview, provider, model, selected) {
    const info = providerInfo(provider);
    const notes = ((info && (info.models || []).find((m) => m.id === model)) || {}).effort_notes || {};
    const levels = effortsFor(overview, provider, model);
    const extra = selected && !levels.includes(selected) ? [selected] : [];
    return `<option value="" data-no-i18n>${defaultLabel(defaultEffort(provider, model))}</option>`
      + [...levels, ...extra].map((e) => `<option value="${esc(e)}"${e === selected ? " selected" : ""}${notes[e] ? ` title="${esc(notes[e])}"` : ""}>${T(e)}</option>`).join("");
  }

  // The model field: a drop-down of what the CLI offers, with "Other" for anything it does not list.
  // With no list to offer it is a plain text box, which is also what the field was before.
  function modelField(overview, provider, value) {
    if (provider === "chatgpt") {
      return `<select data-field="model" disabled><option value="">${T("Chosen in ChatGPT")}</option></select>`;
    }
    const info = providerInfo(provider);
    const models = (info && info.models) || [];
    if (provider === "copilot") {
      return `<select data-field="model"><option value="">${T("Default")}</option>${models.map(m =>
        `<option value="${esc(m.id)}"${m.id === value ? " selected" : ""}>${esc(m.label)}</option>`).join("")}</select>`;
    }
    if (!models.length) {
      return `<input type="text" data-field="model" value="${esc(value)}" placeholder="${esc(defaultModel(provider) || UI.translate("Provider default"))}" />`
        + `<small class="team-model-note">${catalog === false
          ? esc(UI.translate("The model list could not be read ({reason}). Close this and open it again to retry, or type a model name.").replace("{reason}", catalogError))
          : T(catalog === null ? "Reading the model list…" : "No model list available. Type a model name, or leave it on the default.")}${info?.reason ? ` <span data-no-i18n>(${esc(info.reason)})</span>` : ""}</small>`;
    }
    const known = models.some((m) => m.id === value);
    const custom = Boolean(value) && !known;
    const option = (m) => `<option value="${esc(m.id)}"${m.id === value ? " selected" : ""}${m.description ? ` title="${esc(m.description)}"` : ""} data-no-i18n>${esc(m.label === m.id ? m.id : `${m.label} (${m.id})`)}</option>`;
    const note = info.source !== "cli" ? "The CLI could not be read, so this is a built-in list."
      : provider === "claude" ? "Claude aliases use the version available to your account." : "Read from the installed CLI.";
    // A model on this computer works only when its server gives it room for Codex's long instructions.
    const localNote = models.some((m) => m.local)
      ? ` ${T("Models marked Ollama or LM Studio run on this computer. They are slower than online models, and Codex needs a context length of at least 32k: set it in Ollama's or LM Studio's settings.")}` : "";
    return `<select data-field="model"><option value="" data-no-i18n>${defaultLabel(defaultModel(provider))}</option>${models.map(option).join("")}<option value="${CUSTOM}"${custom ? " selected" : ""}>${T("Other (type a name)")}</option></select>`
      + `<input type="text" data-field="model_custom" value="${custom ? esc(value) : ""}" placeholder="${esc(UI.translate("Model name"))}" ${custom ? "" : "hidden"} />`
      + `<small class="team-model-note">${T(note)}${localNote}</small>`;
  }

  // The model a field group currently holds ("" for the provider default).
  function modelValue(scope) {
    const select = scope.querySelector("select[data-field=model], input[data-field=model]");
    if (!select) return "";
    if (select.value !== CUSTOM) return select.value.trim();
    return (scope.querySelector("[data-field=model_custom]")?.value || "").trim();
  }
  // Built-in workflow names come from the server in English.
  const flowName = (flow) => (flow.builtin ? UI.translate(flow.name) : flow.name);
  const roleLabel = (role) => UI.translate(ROLE_LABEL[role] || role);

  // ---- the draft: what is on screen, compared with what is saved ------------------------------------

  function snapshot(overview) {
    const roles = {};
    for (const [role, r] of Object.entries(overview.editable.roles || {})) {
      roles[role] = { provider: r.provider, model: r.model || "", effort: r.effort || "", quota_fallback: r.quota_fallback || "" };
    }
    const custom = {};
    for (const role of overview.custom_roles || []) {
      const r = role.runtime || {};
      custom[role.id] = { provider: r.provider || "", model: r.model || "", effort: r.effort || "", quota_fallback: r.quota_fallback || "" };
    }
    const gate = overview.editable.review_gate || {};
    return {
      workflow: overview.editable.workflow, selection: overview.editable.workflow_selection, roles, custom,
      gate: { ar_strictness: gate.ar_strictness || "normal", max_rounds: gate.max_rounds ?? 0, escalation: gate.escalation || "ask_user" },
    };
  }

  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

  // ---- markup --------------------------------------------------------------------------------------

  function providerSelect(value, field, allowDefault, defaultLabel) {
    return `<select data-field="${field}" aria-label="${esc(UI.translate("AI tool"))}">
      ${allowDefault ? `<option value="">${esc(UI.translate(defaultLabel))}</option>` : ""}
      ${Object.entries(PROVIDER_LABEL).map(([id, label]) => `<option value="${id}"${id === value ? " selected" : ""}>${esc(label)}</option>`).join("")}
    </select>`;
  }

  function stepHtml(step, index, overview, draft, firstSeen) {
    const custom = step.role_ref ? (overview.custom_roles || []).find((r) => r.id === step.role_ref) : null;
    const key = step.role_ref || step.role;
    const entry = step.role_ref ? draft.custom[key] : draft.roles[key];
    if (!entry) return "";
    const inherited = custom && draft.roles[custom.base_role]?.provider;
    const tool = PROVIDER_LABEL[entry.provider || inherited] || T("Unavailable");
    if (firstSeen.has(key)) {
      // A role that appears twice is one setting: it is edited on its first step only.
      return `<li class="team-step is-repeat" data-step="${index}" data-key="${esc(key)}:${index}">
        <span class="team-step-no" aria-hidden="true">${index + 1}</span>
        <span class="team-step-name"><strong data-no-i18n>${esc(custom ? custom.name : roleLabel(step.role))}</strong><small class="team-step-desc">${esc(custom ? roleHelp(custom.base_role) : roleHelp(step.role))}</small></span>
        <span class="team-step-tool">${tool}</span>
        <span class="team-step-actions"><button type="button" class="btn small quiet" data-repeat="${firstSeen.get(key)}">${T("Advanced")}</button></span></li>`;
    }
    firstSeen.set(key, index);
    const label = custom ? custom.name : roleLabel(step.role);
    const desc = custom ? roleHelp(custom.base_role) : roleHelp(step.role);
    return `<li class="team-step" data-step="${index}" data-key="${esc(key)}:${index}">
      <span class="team-step-no" aria-hidden="true">${index + 1}</span>
      <span class="team-step-name"><strong data-no-i18n>${esc(label)}</strong><small class="team-step-desc">${esc(desc)}</small></span>
      <span class="team-step-tool">${custom ? tool : providerSelect(entry.provider, "provider", false)}</span>
      <span class="team-step-actions">
        ${custom ? `<button type="button" class="btn small quiet" data-edit-role="${esc(custom.id)}">${T("Advanced")}</button>`
          : `<button type="button" class="btn small quiet" data-more="${index}" aria-controls="team-role-options-${index}" aria-expanded="false">${T("Advanced")}</button>`}
      </span>
      ${custom ? "" : `<div class="team-step-more" id="team-role-options-${index}" data-more-panel="${index}" hidden>
        <label>${T("Model")}<span class="team-model-field">${modelField(overview, entry.provider, entry.model)}</span></label>
        <label>${T("Thinking level")}<select data-field="effort"${["chatgpt", "gemini"].includes(entry.provider) ? " disabled" : ""}>${effortOptions(overview, entry.provider, entry.model, entry.effort)}</select></label>
        <label>${T("If quota runs out")}<select data-field="quota_fallback"${entry.provider === "copilot" ? " disabled" : ""}><option value="">${esc(UI.translate("No fallback"))}</option>${Object.entries(PROVIDER_LABEL).filter(([id]) => id !== "copilot").map(([id, l]) => `<option value="${id}"${id === entry.quota_fallback ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
        <small><a href="#/settings/cli">${T("CLI installation and sign-in")}</a></small>
      </div>`}
    </li>`;
  }

  function html(overview, draftIn) {
    const draft = draftIn || snapshot(overview);
    const flows = overview.workflow_choices || [];
    const chosen = flows.find((f) => f.id === draft.workflow) || flows.find((f) => !f.legacy) || flows[0];
    if (!chosen) return "";
    const group = (label, list) => list.length
      ? `<optgroup label="${esc(UI.translate(label))}">${list.map((f) => `<option value="${esc(f.id)}"${f.id === chosen.id ? " selected" : ""}>${esc(flowName(f))}${flowTag(f) ? esc(` · ${flowTag(f)}`) : ""}</option>`).join("")}</optgroup>` : "";
    const flowSelect = group("Software teams", flows.filter((f) => SOFTWARE.has(f.id)))
      + group("Everyday teams", flows.filter((f) => f.builtin && !SOFTWARE.has(f.id)))
      + group("Your workflows", flows.filter((f) => !f.builtin));
    const mine = !chosen.builtin;
    const firstSeen = new Map();
    const steps = chosen.steps.map((s, i) => stepHtml(s, i, overview, draft, firstSeen)).join("");
    const roles = (overview.custom_roles || []).filter((r) => r.status !== "imported_pending");
    const gate = draft.gate;
    const opt = (value, label, current) => `<option value="${value}"${value === current ? " selected" : ""}>${esc(UI.translate(label))}</option>`;
    return `<section class="settings-card team-card" id="team-card" data-key="team-card">
      <header class="settings-card-head"><div><h2>${T("AI team and workflow")}</h2>
        <p>${T("Choose the team for new work. Roles run in the order shown. A task already started keeps its tools: change those on the task's page.")}</p></div></header>
      <div class="settings-card-body">
        <div class="team-flow-row">
          <label class="team-flow-label" for="team-workflow">${T("Workflow")}</label>
          <select id="team-workflow">${flowSelect}</select>
          <span class="team-flow-actions">
            <button type="button" class="btn small" id="team-new-workflow">${T("New workflow")}</button>
            ${mine ? `<button type="button" class="btn small" id="team-edit-workflow">${T("Edit")}</button><button type="button" class="btn small danger" id="team-delete-workflow">${T("Delete")}</button>` : ""}
          </span>
        </div>
        <p class="team-locked-hint" id="team-locked-hint" role="status" hidden>${T("You have unsaved changes. Press Save or Discard changes at the bottom of this card first; then you can add or edit workflows and roles.")}</p>
        <p class="team-flow-help" id="team-flow-help">${esc(flowHelp(chosen))}</p>
        ${chosen.goal_ready === false ? `<p class="hint" id="team-goal-hint">${T("This team can run individual tasks. Automated goal phases require a developer step.")}</p>` : ""}
        <ol class="team-steps" aria-label="${esc(UI.translate("Steps, in the order they run"))}">${steps}</ol>
        <div class="team-roles-row">
          <button type="button" class="btn small" id="team-new-role">${T("New role")}</button>
          <details><summary>${T("Manage custom roles")}</summary>
            ${roles.length ? roles.map((r) => `<div class="team-library-row"><strong data-no-i18n>${esc(r.name)}</strong>
              <span class="muted">${T(r.status === "active" ? "Active" : "Disabled")}</span>
              <button type="button" class="btn small quiet" data-edit-role="${esc(r.id)}">${T("Edit")}</button>
              <button type="button" class="btn small quiet" data-role-status="${esc(r.id)}">${T(r.status === "active" ? "Disable" : "Enable")}</button></div>`).join("") : `<p class="muted">${T("None yet")}</p>`}
          </details>
        </div>
        <details class="settings-more team-more-options"><summary>${T("Advanced team settings")}</summary>
          <div class="team-presets">
            <label for="team-selection">${T("Who picks the workflow for each new task?")}</label>
            <select id="team-selection" aria-describedby="team-selection-help">${Object.entries(SELECTION).map(([value, [label]]) => opt(value, label, draft.selection)).join("")}</select>
          </div>
          <p class="hint team-selection-help" id="team-selection-help">${T((SELECTION[draft.selection] || SELECTION.fixed)[1])}</p>
          <div class="team-presets">
            <span class="team-presets-label">${T("Set the AI tool for every built-in role at once")}</span>
            ${Object.entries(overview.profile_presets || {}).filter(([, value]) => value).map(([id]) => `<button type="button" class="btn small" data-team-preset="${id}">${T(id === "chatgpt-only" ? "Use ChatGPT for all built-in roles" : "Use installed CLI providers")}</button>`).join("")}
          </div>
          <p class="hint">${T("ChatGPT needs no extra install. This option uses installed CLI tools, so the work runs on this computer.")}</p>
          <h3>${T("Review gates")}</h3>
          <div class="settings-grid">
            <div class="field"><label for="gate-ar">${T("Adversarial review strictness")}</label><select id="gate-ar" aria-describedby="gate-ar-help">${opt("normal", "Normal: only clear faults", gate.ar_strictness)}${opt("strict", "Strict: minor issues too", gate.ar_strictness)}${opt("extreme", "Extreme: includes assumptions", gate.ar_strictness)}</select><small class="hint" id="gate-ar-help">${T("How serious a problem must be before the adversarial reviewer sends the work back.")}</small></div>
            <div class="field"><label for="gate-rounds">${T("Review rounds (0 for no limit)")}</label><input type="text" inputmode="numeric" id="gate-rounds" value="${esc(gate.max_rounds)}" aria-describedby="gate-rounds-help" /><small class="hint" id="gate-rounds-help">${T("Repeated identical feedback pauses the task for a decision.")}</small></div>
            <div class="field"><label for="gate-escalation">${T("When a gate gives up")}</label><select id="gate-escalation" aria-describedby="gate-escalation-help">${opt("ask_user", "Ask me", gate.escalation)}${opt("auto_pm", "ChatGPT decides", gate.escalation)}</select><small class="hint" id="gate-escalation-help">${T("What happens when the rounds are used up and a problem is still open: you decide, or ChatGPT decides for you.")}</small></div>
          </div>
        </details>
      </div>
      <footer class="settings-card-foot team-foot">
        <span class="team-dirty" id="team-dirty" role="status" aria-live="polite"></span>
        <button type="button" class="btn small" id="team-discard" disabled>${T("Discard changes")}</button>
        <button type="button" class="btn small primary" id="team-save" disabled>${T("Save")}</button>
      </footer>
    </section>`;
  }

  // ---- behaviour ------------------------------------------------------------------------------------

  function bind(projectId, overview, carried, notice = "") {
    const base = `/projects/${encodeURIComponent(projectId)}`;
    const saved = snapshot(overview);
    const flows = overview.workflow_choices || [];
    const card = document.getElementById("team-card");
    if (!card) return;
    const working = carried || JSON.parse(JSON.stringify(saved));

    const stepsOf = (id) => (flows.find((f) => f.id === id) || { steps: [] }).steps;
    let busy = false;
    let conflict = false;
    const dirty = () => !same(working, saved);
    const report = (err) => {
      conflict = err.status === 409;
      toast(err.message, true);
      paintState();
    };
    const repaint = (nextOverview, draft, focus, message) => {
      if (!card.isConnected) return;
      const scroll = document.getElementById("sheet");
      const top = scroll.scrollTop;
      const details = [...card.querySelectorAll("details")].map((item) => item.open);
      const expanded = new Set([...card.querySelectorAll("[data-more][aria-expanded=true]")]
        .map((button) => button.closest(".team-step").dataset.key));
      card.outerHTML = html(nextOverview, draft);
      const next = document.getElementById("team-card");
      next.querySelectorAll("details").forEach((item, i) => { item.open = Boolean(details[i]); });
      UI.localize(next);
      bind(projectId, nextOverview, draft, message);
      next.querySelectorAll("[data-more]").forEach((button) => {
        if (expanded.has(button.closest(".team-step").dataset.key)) button.click();
      });
      if (focus) next.querySelector(focus)?.focus({ preventScroll: true });
      scroll.scrollTop = top;
    };
    async function refresh(focus, message) {
      const next = await api(`${base}/settings`);
      repaint(next, null, focus, message);
    }
    async function refreshAfterSave(focus, message) {
      toast(message);
      try { await refresh(focus, message); }
      catch (err) {
        conflict = true;
        toast("Saved. Reload the saved settings before making more changes.", true);
        paintState();
      }
    }

    function readFields() {
      card.querySelectorAll(".team-step").forEach((li) => {
        const step = stepsOf(working.workflow)[Number(li.dataset.step)];
        if (!step) return;
        const entry = step.role_ref ? working.custom[step.role_ref] : working.roles[step.role];
        li.querySelectorAll("[data-field]").forEach((el) => {
          const field = el.dataset.field;
          if (field === "model_custom") return;
          entry[field] = field === "model" ? modelValue(li) : el.value.trim();
        });
        // ChatGPT picks its own model and has no thinking level: nothing is saved for it.
        if (entry.provider === "chatgpt") { entry.model = ""; entry.effort = ""; }
      });
      working.selection = card.querySelector("#team-selection").value;
      working.gate = {
        ar_strictness: document.getElementById("gate-ar").value,
        max_rounds: Number(document.getElementById("gate-rounds").value) || 0,
        escalation: document.getElementById("gate-escalation").value,
      };
    }

    function paintState() {
      const isDirty = dirty();
      card.querySelector("#team-save").disabled = busy || conflict || !isDirty;
      card.querySelector("#team-discard").disabled = busy || (!conflict && !isDirty);
      card.querySelector("#team-dirty").textContent = UI.translate(conflict
        ? "Settings changed in another session. Your draft is still here. Discard it to load the saved settings."
        : busy ? "Saving…" : isDirty ? "You have unsaved changes." : notice);
      card.querySelectorAll("#team-new-workflow, #team-edit-workflow, #team-delete-workflow, #team-new-role, [data-edit-role], [data-role-status]").forEach((el) => {
        el.disabled = busy || isDirty || conflict;
        el.title = isDirty ? UI.translate("Save or discard your changes first.") : "";
      });
      card.querySelector("#team-locked-hint").hidden = busy || conflict || !isDirty;
    }

    card.refreshRoles = async () => {
      try {
        const next = await api(`${base}/settings`);
        if (!dirty()) repaint(next, null);
        else toast("Finish editing before reloading the role list.");
      } catch (err) { report(err); }
    };
    // Models and thinking levels come from the installed CLIs; ask once and redraw with the answer,
    // keeping whatever has been typed so far.
    card.refreshCatalog = () => {
      if (!card.isConnected) return;
      readFields();
      repaint(overview, working);
    };
    if (catalog === null || (catalog && Date.now() - readAt >= 60000)) {
      loadModelCatalog().then(() => { if (card.isConnected) card.refreshCatalog(); });
    }
    card.oninput = (event) => {
      if (event.target.matches("#team-workflow, [data-field=provider]")) return;
      readFields();
      paintState();
    };
    card.onchange = (event) => {
      const target = event.target;
      if (target.id === "team-workflow") {
        readFields();
        working.workflow = target.value;
        working.selection = "fixed";
        repaint(overview, working, "#team-workflow");
      } else if (target.matches("[data-field=provider]")) {
        const row = target.closest(".team-step");
        const step = stepsOf(working.workflow)[Number(row.dataset.step)];
        const role = working.roles[step.role];
        // A different tool has different models, so the model starts again from its default.
        const model = target.value === role.provider ? role.model : "";
        row.querySelector(".team-model-field").innerHTML = modelField(overview, target.value, model);
        UI.localize(row.querySelector(".team-model-field"));
        const effort = row.querySelector("[data-field=effort]");
        // The level chosen for the old tool is kept only where the new tool has it: ChatGPT has no levels at
        // all, and saving one for it is refused.
        const kept = effortsFor(overview, target.value, model).includes(effort.value) ? effort.value : "";
        effort.innerHTML = effortOptions(overview, target.value, model, kept);
        effort.disabled = ["chatgpt", "gemini"].includes(target.value);
        UI.localize(effort);
        readFields();
        paintState();
      } else if (target.matches("[data-field=model]")) {
        const row = target.closest(".team-step");
        const custom = row.querySelector("[data-field=model_custom]");
        if (custom) {
          custom.hidden = target.value !== CUSTOM;
          if (!custom.hidden) custom.focus({ preventScroll: true });
        }
        // The levels a model accepts can differ from another model's.
        const provider = row.querySelector("[data-field=provider]").value;
        const effort = row.querySelector("[data-field=effort]");
        const selected = provider === "copilot" && !effortsFor(overview, provider, modelValue(row)).includes(effort.value) ? "" : effort.value;
        effort.innerHTML = effortOptions(overview, provider, modelValue(row), selected);
        UI.localize(effort);
        readFields();
        paintState();
      } else if (target.id === "team-selection") {
        const help = card.querySelector("#team-selection-help");
        help.textContent = UI.translate((SELECTION[target.value] || SELECTION.fixed)[1]);
      }
    };
    card.onclick = (event) => {
      const repeat = event.target.closest("[data-repeat]");
      if (repeat) {
        const first = card.querySelector(`[data-step="${repeat.dataset.repeat}"] .team-step-actions button`);
        first?.click();
        first?.focus();
      }
      const more = event.target.closest("[data-more]");
      if (more) {
        const panel = card.querySelector(`[data-more-panel="${more.dataset.more}"]`);
        panel.hidden = !panel.hidden;
        more.setAttribute("aria-expanded", String(!panel.hidden));
        if (!panel.hidden && event.isTrusted && (!catalog || Date.now() - readAt >= 60000)) {
          loadModelCatalog().then(() => { if (catalog && card.isConnected) card.refreshCatalog(); });
        }
      }
      const preset = event.target.closest("[data-team-preset]");
      if (preset) {
        for (const [role, provider] of Object.entries(overview.profile_presets[preset.dataset.teamPreset])) {
          working.roles[role] = { provider, model: "", effort: "", quota_fallback: "" };
        }
        repaint(overview, working, '[data-team-preset="' + preset.dataset.teamPreset + '"]');
      }
    };
    card.querySelector("#team-discard").onclick = async () => {
      try { await refresh("#team-workflow", ""); } catch (err) { report(err); }
    };
    card.querySelector("#team-save").onclick = async () => {
      if (busy || conflict || !dirty()) return;
      const roles = {};
      for (const [role, value] of Object.entries(working.roles)) {
        if (!same(value, saved.roles[role])) roles[role] = runtime(value);
      }
      busy = true;
      paintState();
      const content = card.querySelector(".settings-card-body");
      content.inert = true;
      try {
        await api(`${base}/config/team`, { method: "POST", body: {
          revision: overview.team_revision, changes: { workflow: working.workflow,
            workflow_selection: working.selection, roles, review_gate: working.gate },
        } });
        await refreshAfterSave("#team-workflow", "Team settings saved.");
        window.cccExperience.resume(projectId);
      } catch (err) { report(err); }
      finally { busy = false; content.inert = false; paintState(); }
    };

    const flow = flows.find((f) => f.id === working.workflow);
    card.querySelector("#team-new-workflow").onclick = () => workflowDialog(base, overview, null, flow, refreshAfterSave, report);
    const editFlow = card.querySelector("#team-edit-workflow");
    if (editFlow) editFlow.onclick = () => workflowDialog(base, overview, flow, flow, refreshAfterSave, report);
    const deleteFlow = card.querySelector("#team-delete-workflow");
    if (deleteFlow) deleteFlow.onclick = () => confirmDelete(base, overview, flow, refreshAfterSave, report);
    card.querySelector("#team-new-role").onclick = () => roleDialog(base, overview, null, refreshAfterSave);
    let loadingRole = false;
    card.querySelectorAll("[data-edit-role]").forEach((el) => {
      el.onclick = async () => {
        if (loadingRole) return;
        loadingRole = true;
        try { await roleDialog(base, overview, el.dataset.editRole, refreshAfterSave, card); }
        finally { loadingRole = false; }
      };
    });
    card.querySelectorAll("[data-role-status]").forEach((el) => {
      el.onclick = () => {
        const role = overview.custom_roles.find((item) => item.id === el.dataset.roleStatus);
        const disable = role.status === "active";
        dialog(disable ? "Disable this role?" : "Enable this role?",
          `<p data-no-i18n>${esc(role.name)}</p>${disable ? `<p>${T("Pinned tasks keep using this role. Remove it from workflows before starting new work with those workflows.")}</p>` : ""}`,
          async () => {
            await api(`${base}/roles/${encodeURIComponent(role.id)}/status`, { method: "POST", body: { status: disable ? "disabled" : "active" } });
            await refreshAfterSave("#team-new-role", disable ? "Role disabled." : "Role enabled.");
          }, disable ? "Disable" : "Enable");
      };
    });
    paintState();
  }

  const runtime = (entry) => ({
    provider: entry.provider, model: entry.model || null, effort: entry.effort || null,
    quota_fallback: entry.provider === "copilot" ? null : entry.quota_fallback || null,
  });

  // ---- dialogs ----------------------------------------------------------------------------------------

  function dialog(title, bodyHtml, onSave, saveLabel, onConflict) {
    closeModal();
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    overlay.innerHTML = `<div class="modal team-dialog" role="dialog" aria-modal="true" aria-labelledby="team-dialog-title">
      <h2 id="team-dialog-title">${T(title)}</h2><div class="team-dialog-body">${bodyHtml}</div>
      <p class="team-dialog-error" role="alert" hidden></p>
      <div class="actions"><button class="btn" id="modal-cancel" type="button">${T("Cancel")}</button>
        <button class="btn primary" id="modal-confirm" type="button">${T(saveLabel || "Save")}</button></div></div>`;
    mountModal(overlay);
    UI.localize(overlay);
    const confirm = overlay.querySelector("#modal-confirm");
    const cancel = overlay.querySelector("#modal-cancel");
    const body = overlay.querySelector(".team-dialog-body");
    const error = overlay.querySelector(".team-dialog-error");
    overlay.onclick = (event) => { if (event.target === overlay && !confirm.disabled) closeModal(); };
    cancel.onclick = closeModal;
    confirm.onclick = async () => {
      confirm.disabled = cancel.disabled = body.inert = true;
      error.hidden = true;
      try { await onSave(overlay); if (overlay.isConnected) closeModal(); }
      catch (err) {
        if (err.status === 409) onConflict?.(err);
        error.textContent = err.status === 409
          ? UI.translate(onConflict ? "This workflow changed elsewhere. Copy your edits, close this editor and discard the draft to load the latest settings."
            : "This item changed in another session. Copy your edits before closing, then reopen the editor.")
          : UI.error(err.message, err.status);
        error.hidden = false;
      } finally { confirm.disabled = cancel.disabled = body.inert = false; }
    };
    overlay.querySelector("input:not([disabled])")?.focus({ preventScroll: true });
    return overlay;
  }

  // Move one role of a task to another AI tool, with the model and thinking level it should use there.
  // choices: [{role, name, tool, model, effort}]. onSave({role, tool, model, effort, redo}).
  // `tool` is chosen to begin with; `avoid` is a model that was just refused.
  function changeTaskTool({ choices, wanted, availableProviders, localOnly, tool: preset, avoid }, onSave) {
    const overview = { available_providers: availableProviders };
    const overlay = dialog("Change this task's AI tool", `
      <p class="hint">${T("Only this task changes. The project's team setting stays as it is.")}</p>
      <label class="field" for="mf-0">${T("Role")}<select id="mf-0">${choices.map((item) => `<option value="${esc(item.role)}"${item.role === wanted ? " selected" : ""} data-no-i18n>${esc(item.name)}（${esc(PROVIDER_LABEL[item.tool] || item.tool)}）</option>`).join("")}</select></label>
      <label class="field" for="mf-1">${T("Use this tool")}<select id="mf-1">${Object.entries(PROVIDER_LABEL).filter(([id]) => !localOnly || id !== "chatgpt").map(([id, label]) => `<option value="${id}"${id === (preset || (localOnly ? choices.find(item => item.role === wanted)?.tool || "codex" : "chatgpt")) ? " selected" : ""} data-no-i18n>${esc(label)}</option>`).join("")}</select></label>
      ${avoid ? `<p class="hint" role="note">${esc(UI.translate("{model} cannot be used. Pick another model in the list; do not leave it on Default.").replace("{model}", avoid))}</p>` : ""}
      <div id="task-model-fields"><p role="status">${T("Reading the model list…")}</p></div>
      <div class="field"><div class="checkbox-row"><input type="checkbox" id="mf-2" checked /><label for="mf-2">${T("If that role is working now, stop it and do the step again with the new tool")}</label></div>
        <div class="hint">${T("Files it already changed stay. Left unticked, a step under way finishes with the old tool and the new one is used next time.")}</div></div>`,
    async (modal) => {
      const tool = modal.querySelector("#mf-1").value;
      const fields = modal.querySelector("#task-model-fields");
      // only what was shown for this very tool counts; a ChatGPT step has neither
      const shown = fields.dataset.tool === tool && tool !== "chatgpt";
      await onSave({
        role: modal.querySelector("#mf-0").value, tool, redo: modal.querySelector("#mf-2").checked,
        model: shown ? modelValue(fields) || null : null,
        effort: shown ? fields.querySelector("[data-field=effort]").value || null : null,
      });
    }, "Change AI tool");

    const roleInput = overlay.querySelector("#mf-0");
    const toolInput = overlay.querySelector("#mf-1");
    const fields = overlay.querySelector("#task-model-fields");
    const render = () => {
      const tool = toolInput.value;
      const now = choices.find((item) => item.role === roleInput.value) || {};
      const same = now.tool === tool;      // keeping the tool: start from what the role uses today
      const model = same && now.model !== avoid ? now.model || "" : "";
      const effort = same ? now.effort || "" : "";
      fields.dataset.tool = tool;
      fields.innerHTML = `<div class="field"><label>${T("Model")}</label><div class="team-model-field">${modelField(overview, tool, model)}</div></div>
        <label class="field">${T("Thinking level")}<select data-field="effort"${tool === "chatgpt" ? " disabled" : ""}>${tool === "chatgpt" ? `<option value="">${T("Chosen in ChatGPT")}</option>` : effortOptions(overview, tool, model, effort)}</select></label>
        ${tool === "chatgpt" ? `<p class="hint">${T("ChatGPT's model and thinking level are chosen in your ChatGPT conversation. Pick Codex, Claude Code or Gemini CLI to choose them here.")}</p>` : ""}`;
      const modelInput = fields.querySelector("[data-field=model]");
      const custom = fields.querySelector("[data-field=model_custom]");
      const effortInput = fields.querySelector("[data-field=effort]");
      const modelChanged = () => {
        const kept = effortInput.value;
        const levels = effortsFor(overview, tool, modelValue(fields));
        effortInput.innerHTML = effortOptions(overview, tool, modelValue(fields), levels.includes(kept) ? kept : "");
        UI.localize(effortInput);
      };
      if (tool !== "chatgpt" && modelInput) {
        modelInput.onchange = () => {
          if (custom) { custom.hidden = modelInput.value !== CUSTOM; if (!custom.hidden) custom.focus(); }
          modelChanged();
        };
        if (custom) custom.onchange = modelChanged;
      }
      UI.localize(fields);
    };
    const confirm = overlay.querySelector("#modal-confirm");
    confirm.disabled = true;
    loadModelCatalog().then(() => {
      if (!overlay.isConnected) return;
      render();
      roleInput.onchange = render;
      toolInput.onchange = render;
      confirm.disabled = false;
    });
  }

  function editModelSettings(name, availableProviders, runtime, onSave) {
    const { provider, model, effort } = runtime;
    const overview = { available_providers: availableProviders };
    const overlay = dialog("Model and thinking level", `
      <p data-no-i18n>${esc(name)} · ${esc(PROVIDER_LABEL[provider])}</p>
      <p class="hint">${T("These settings are optional. Choose Default to use the AI tool’s own settings.")}</p>
      <div id="goal-model-fields"><p role="status">${T("Reading the model list…")}</p></div>`,
    async (modal) => onSave({
      provider,
      model: modelValue(modal) || null,
      effort: modal.querySelector("#goal-edit-effort").value || null,
    }));

    const confirm = overlay.querySelector("#modal-confirm");
    confirm.disabled = true;
    loadModelCatalog().then(() => {
      if (!overlay.isConnected) return;
      const fields = overlay.querySelector("#goal-model-fields");
      fields.innerHTML = `<div class="field">
        <label for="goal-edit-model">${T("Model")}</label>
        <div class="team-model-field">${modelField(overview, provider, model || "")}</div>
      </div>
      <label class="field" for="goal-edit-effort">${T("Thinking level")}
        <select id="goal-edit-effort"></select>
      </label>`;
      const modelInput = fields.querySelector("[data-field=model]");
      const custom = fields.querySelector("[data-field=model_custom]");
      const effortInput = fields.querySelector("#goal-edit-effort");
      modelInput.id = "goal-edit-model";
      custom?.setAttribute("aria-label", UI.translate("Model name"));
      const renderEffort = (selected) => {
        effortInput.innerHTML = effortOptions(overview, provider, modelValue(fields), selected);
        UI.localize(effortInput);
      };
      const modelChanged = () => {
        const selected = effortInput.value;
        const levels = effortsFor(overview, provider, modelValue(fields));
        renderEffort(levels.includes(selected) ? selected : "");
      };
      modelInput.onchange = () => {
        if (custom) {
          custom.hidden = modelInput.value !== CUSTOM;
          if (!custom.hidden) custom.focus();
        }
        modelChanged();
      };
      if (custom) custom.onchange = modelChanged;
      renderEffort(effort);
      UI.localize(fields);
      confirm.disabled = false;
      if (document.activeElement === overlay.querySelector("[role=dialog]")) modelInput.focus({ preventScroll: true });
    });
  }

  // Switching a running goal's ChatGPT roles to tools on this computer: for which stages, and which tool,
  // model and thinking level. `tool` is "codex", "claude", "gemini" or "mixed" (each role picks); `roles` is
  // [{id, name, thisStage}]; `intro` is markup. onSave gets what the console sends to the run.
  const REVIEWING = new Set(["REVIEW", "SR", "AR", "SEC", "QA"]);
  // `scoped` false: a plain change of tools for the rest of the run, each role starting from what it uses now.
  function automateDialog({ title, intro, tool, tools, roles, availableProviders, canStage, scoped = true, confirmLabel = "Switch to full auto" }, onSave) {
    const overview = { available_providers: availableProviders };
    const mixed = tool === "mixed";
    // A starting point for the mix: what builds on one tool, what reviews it on the other.
    const suggested = (id) => roles.find((role) => role.id === id)?.suggest
      || roles.find((role) => role.id === id)?.provider
      || (REVIEWING.has(id) && tools.includes("claude") ? "claude" : tools[0]);
    const scopeChoice = (value, label, note, checked, disabled) => `<label class="auto-scope-choice">
      <input type="radio" name="auto-scope" value="${value}"${checked ? " checked" : ""}${disabled ? " disabled" : ""} />
      <span><strong>${T(label)}</strong><small>${T(note)}</small></span></label>`;
    const rowHtml = (role) => `<fieldset class="auto-row" data-role="${role ? esc(role.id) : ""}">
      <legend data-no-i18n>${role ? esc(role.name) : esc(roles.map((item) => item.name).join("、"))}</legend>
      ${mixed ? `<label class="field">${T("AI tool")}<select data-field="tool">${(role.tools || tools).map((name) =>
        `<option value="${name}"${name === suggested(role.id) ? " selected" : ""} data-no-i18n>${esc(role.labels?.[name] || PROVIDER_LABEL[name])}</option>`).join("")}</select></label>` : ""}
      <label class="field">${T("Model")}<div class="team-model-field"></div></label>
      <label class="field">${T("Thinking level")}<select data-field="effort"></select></label>
    </fieldset>`;
    const scopeHtml = `<fieldset class="auto-scope"><legend>${T("Apply to")}</legend>
        ${scopeChoice("stage", "Only this stage", "Later stages still use ChatGPT, and you can switch again then.", canStage, !canStage)}
        ${scopeChoice("all", "All remaining stages", "No more pasting. The stop after each passed stage is switched off. You can change the tools again later.", !canStage, false)}
      </fieldset>`;
    const everyHtml = `<label class="field">${T("Change every role to")}<select data-every><option value="">${T("Choose per role")}</option>${tools.map((name) =>
      `<option value="${name}" data-no-i18n>${esc(PROVIDER_LABEL[name])}</option>`).join("")}</select></label>`;
    const overlay = dialog(title, `${intro}
      ${scoped ? scopeHtml : everyHtml}
      <p class="hint">${T("Model and thinking level are optional and apply only to the roles that switch. Choose Default to use the tool's own settings.")}</p>
      <div class="auto-rows"><p role="status">${T("Reading the model list…")}</p></div>`,
    async (modal) => {
      const scope = scoped ? modal.querySelector("input[name=auto-scope]:checked").value : "all";
      const chosen = (row) => ({
        model: modelValue(row) || undefined,
        effort: row.querySelector("[data-field=effort]").value || undefined,
      });
      if (!mixed) return onSave({ scope, tool, ...chosen(modal.querySelector(".auto-row")) });
      const byRole = {};
      modal.querySelectorAll(".auto-row:not([hidden])").forEach((row) => {
        byRole[row.dataset.role] = { provider: row.querySelector("[data-field=tool]").value, ...chosen(row) };
      });
      return onSave({ scope, tool, roles: byRole });
    }, confirmLabel);

    const every = overlay.querySelector("[data-every]");
    if (every) every.onchange = () => overlay.querySelectorAll(".auto-row [data-field=tool]").forEach((picker) => {
      // A role that cannot use this tool (the Delivery PM and ChatGPT) keeps the one it has.
      if (!every.value || ![...picker.options].some((option) => option.value === every.value)) return;
      picker.value = every.value;
      picker.dispatchEvent(new Event("change", { bubbles: true }));
    });
    const confirm = overlay.querySelector("#modal-confirm");
    confirm.disabled = true;
    const showScope = () => {
      if (!scoped) return;
      const scope = overlay.querySelector("input[name=auto-scope]:checked").value;
      // Only this stage: ask about the roles this stage has, nothing else.
      overlay.querySelectorAll(".auto-row[data-role]").forEach((row) => {
        const role = roles.find((item) => item.id === row.dataset.role);
        row.hidden = Boolean(role) && scope === "stage" && !role.thisStage;
      });
      // One row for all of them: its heading names exactly the roles this choice switches.
      const shared = overlay.querySelector('.auto-row[data-role=""] legend');
      if (shared) shared.textContent = roles.filter((item) => scope === "all" || item.thisStage).map((item) => item.name).join("、");
    };
    overlay.querySelectorAll("input[name=auto-scope]").forEach((input) => { input.onchange = showScope; });
    loadModelCatalog().then(() => {
      if (!overlay.isConnected) return;
      const box = overlay.querySelector(".auto-rows");
      box.innerHTML = (mixed ? roles : [null]).map(rowHtml).join("");
      box.querySelectorAll(".auto-row").forEach((row) => {
        const field = row.querySelector(".team-model-field");
        const effort = row.querySelector("[data-field=effort]");
        const provider = () => (mixed ? row.querySelector("[data-field=tool]").value : tool);
        // What this role already runs on is shown selected, never reset to Default.
        const current = mixed ? roles.find((item) => item.id === row.dataset.role) : null;
        const saved = () => (current && current.provider === provider() ? current : null);
        const renderEffort = (preferred) => {
          const kept = typeof preferred === "string" ? preferred : effort.value;
          effort.innerHTML = effortOptions(overview, provider(), modelValue(row),
            kept && (kept === saved()?.effort || effortsFor(overview, provider(), modelValue(row)).includes(kept)) ? kept : "");
          UI.localize(effort);
        };
        const renderModel = () => {
          field.innerHTML = modelField(overview, provider(), saved()?.model || "");
          const model = field.querySelector("[data-field=model]");
          const custom = field.querySelector("[data-field=model_custom]");
          model.setAttribute("aria-label", UI.translate("Model"));
          custom?.setAttribute("aria-label", UI.translate("Model name"));
          model.onchange = () => {
            if (custom) {
              custom.hidden = model.value !== CUSTOM;
              if (!custom.hidden) custom.focus();
            }
            renderEffort();
          };
          if (custom) custom.onchange = renderEffort;
          renderEffort(saved()?.effort || "");
          UI.localize(field);
        };
        const picker = row.querySelector("[data-field=tool]");
        if (picker) picker.onchange = renderModel;
        renderModel();
      });
      UI.localize(box);
      showScope();
      confirm.disabled = false;
    });
    return overlay;
  }

  function roleOptions(overview, selected) {
    const builtin = Object.keys(ROLE_LABEL).filter((r) => (overview.editable.roles || {})[r]);
    const own = (overview.custom_roles || []).filter((r) => r.status === "active");
    return `<optgroup label="${esc(UI.translate("Built-in roles"))}">${builtin.map((r) => `<option value="${esc(r)}"${selected === r ? " selected" : ""}>${esc(roleLabel(r))} (${esc(r)})</option>`).join("")}</optgroup>`
      + (own.length ? `<optgroup label="${esc(UI.translate("Your roles"))}">${own.map((r) => `<option value="${esc(r.id)}"${selected === r.id ? " selected" : ""} data-no-i18n>${esc(r.name)}</option>`).join("")}</optgroup>` : "");
  }

  function workflowDialog(base, overview, existing, current, refresh, onConflict) {
    const steps = (existing || current || { steps: [{ role: "SA" }, { role: "RD" }, { role: "REVIEW" }] }).steps;
    const name = existing ? existing.name : "";
    editWorkflowSteps(existing ? "Edit workflow" : "New workflow", overview, steps, {
      intro: `<label class="field">${T("Name")}<input type="text" id="wf-name" maxlength="40" value="${esc(name)}" placeholder="${esc(UI.translate("For example: Careful release"))}" /></label>`,
      onConflict,
      save: async (payload, overlay) => {
        const typed = overlay.querySelector("#wf-name").value.trim();
        await api(`${base}/workflows`, { method: "POST", body: { steps: payload, name: typed || undefined,
          id: existing?.id, revision: overview.team_revision, select: true } });
        await refresh("#team-workflow", "Workflow saved.");
      },
    });
  }

  function editWorkflowSteps(title, overview, ordered, { intro, guidance, save, saveLabel, onConflict } = {}) {
    const own = (overview.custom_roles || []).filter((r) => r.status === "active");
    const steps = ordered.map((s) => s.role_ref || s.role);
    const overlay = dialog(title, `${intro || ""}
      <p class="hint">${T(guidance || "Steps run from top to bottom. The first step must make something (analyst, designer or developer); reviewers check what came before.")}</p>
      <ol class="team-wf-steps" id="wf-steps"></ol>
      <button type="button" class="btn small" id="wf-add">${T("Add a step")}</button>`, async () => {
      const payload = steps.map((v) => (own.some((r) => r.id === v) ? { role_ref: v } : { role: v }));
      await save(payload, overlay);
    }, saveLabel, onConflict);
    const list = overlay.querySelector("#wf-steps");
    const add = overlay.querySelector("#wf-add");
    const paint = () => {
      add.disabled = steps.length >= 12;
      const describe = (value) => {
        const mine = own.find((r) => r.id === value);
        return esc(roleHelp(mine ? mine.base_role : value));
      };
      list.innerHTML = steps.map((value, i) => `<li data-i="${i}">
        <span class="team-step-no">${i + 1}</span>
        <span class="team-wf-pick"><select data-pick aria-label="${T("Step role")}">${roleOptions(overview, value)}</select><small class="team-step-desc" data-desc>${describe(value)}</small></span>
        <button type="button" class="btn small quiet" data-up ${i === 0 ? "disabled" : ""} aria-label="${esc(UI.translate("Move up"))}">↑</button>
        <button type="button" class="btn small quiet" data-down ${i === steps.length - 1 ? "disabled" : ""} aria-label="${esc(UI.translate("Move down"))}">↓</button>
        <button type="button" class="btn small quiet" data-remove ${steps.length === 1 ? "disabled" : ""} aria-label="${esc(UI.translate("Remove step"))}">✕</button></li>`).join("");
      UI.localize(list);
    };
    list.onclick = (e) => {
      const li = e.target.closest("li");
      if (!li) return;
      const i = Number(li.dataset.i);
      if (e.target.closest("[data-up]") && i > 0) [steps[i - 1], steps[i]] = [steps[i], steps[i - 1]];
      else if (e.target.closest("[data-down]") && i < steps.length - 1) [steps[i + 1], steps[i]] = [steps[i], steps[i + 1]];
      else if (e.target.closest("[data-remove]") && steps.length > 1) steps.splice(i, 1);
      else return;
      paint();
      const at = Math.min(i + (e.target.closest("[data-up]") ? -1 : e.target.closest("[data-down]") ? 1 : 0), steps.length - 1);
      list.querySelector(`[data-i="${at}"] [data-pick]`).focus({ preventScroll: true });
    };
    list.onchange = (e) => {
      const li = e.target.closest("li");
      if (!li || !e.target.matches("[data-pick]")) return;
      steps[Number(li.dataset.i)] = e.target.value;
      const mine = own.find((r) => r.id === e.target.value);
      li.querySelector("[data-desc]").textContent = roleHelp(mine ? mine.base_role : e.target.value);
    };
    add.onclick = () => {
      if (steps.length >= 12) return;
      steps.push("REVIEW");
      paint();
      list.querySelector("li:last-child select").focus({ preventScroll: true });
    };
    paint();
  }

  function confirmDelete(base, overview, flow, refresh, onConflict) {
    dialog("Delete this workflow?", `<p data-no-i18n>${esc(flow.name)}</p><p class="hint">${T("Tasks already running it keep it. New tasks go back to the Classic workflow.")}</p>`, async () => {
      await api(`${base}/workflows/${encodeURIComponent(flow.id)}/delete`, { method: "POST", body: { revision: overview.team_revision } });
      await refresh("#team-workflow", "Workflow deleted.");
    }, "Delete", onConflict);
  }

  async function roleDialog(base, overview, roleRef, refresh, card) {
    let existing = null;
    if (roleRef) {
      try { existing = (await api(`${base}/roles/${encodeURIComponent(roleRef)}`)).role; }
      catch (err) { toast(err.message, true); return; }
      if (!card.isConnected) return;
    }
    const def = existing ? existing.definition : { name: "", prompt: { mode: "freeform", freeform: "", sections: {} } };
    const prompt = def.prompt || {};
    const text = prompt.mode === "freeform" ? prompt.freeform : Object.values(prompt.sections || {}).filter(Boolean).join("\n\n");
    const bases = Object.keys(ROLE_LABEL);
    const initial = def.runtime || {};
    const overlay = dialog(existing ? "Edit role" : "New role", `
      <label class="field">${T("Name")}<input type="text" id="role-name" maxlength="24" value="${esc(def.name)}" placeholder="${esc(UI.translate("For example: Payments reviewer"))}" /></label>
      <label class="field">${T("What kind of work does it do?")}<select id="role-base" ${existing ? "disabled" : ""}>${bases.map((b) => `<option value="${b}"${(existing ? existing.base_role : "REVIEW") === b ? " selected" : ""}>${esc(roleLabel(b))} (${b})</option>`).join("")}</select>
        <small class="team-step-desc" id="role-base-desc">${esc(roleHelp(existing ? existing.base_role : "REVIEW"))}</small></label>
      <p class="hint">${T("This choice decides what it may do, such as whether it can change files. The instructions below cannot change that.")}</p>
      <label class="field">${T("Instructions")}<textarea id="role-text" rows="7" maxlength="16000" placeholder="${T("Tell this role what to focus on, what to avoid, and what its findings should contain.")}">${esc(text)}</textarea></label>
      ${!existing ? `<p class="hint">${T("You choose which AI does this role later, in the workflow.")}</p>`
        // a role's model belongs to the tool its workflow step uses: it is set when that step opens this dialog
        : `<details class="settings-more"><summary>${T("Advanced")}</summary>
        ${initial.provider ? "" : `<p class="hint">${T("Choose this role's AI tool in the workflow first; its model can then be set here.")}</p>`}
        <label class="field">${T("Model")}<span class="team-model-field" id="custom-model-field"></span></label>
        <label class="field">${T("Thinking level")}<select id="custom-effort"></select></label>
        <label class="field">${T("If quota runs out")}<select id="custom-fallback"><option value="">${T("No fallback")}</option>
          ${Object.entries(PROVIDER_LABEL).filter(([id])=>id!=="copilot").map(([id, label]) => `<option value="${id}"${id === initial.quota_fallback ? " selected" : ""}>${label}</option>`).join("")}
        </select></label>
        <a href="#/settings/cli">${T("CLI installation and sign-in")}</a>
      </details>`}`, async (modal) => {
      const name = modal.querySelector("#role-name").value.trim();
      const instructions = modal.querySelector("#role-text").value;
      if (!name) throw new Error("Enter a role name.");
      if (existing) {
        // the tool stays what the workflow chose; with none chosen yet there is nothing to change about it
        const values = initial.provider ? runtime({ provider: initial.provider,
          model: modelValue(modal.querySelector("#custom-model-field")),
          effort: modal.querySelector("#custom-effort").value, quota_fallback: modal.querySelector("#custom-fallback").value }) : null;
        await api(`${base}/roles/${encodeURIComponent(roleRef)}/update`, { method: "POST", body: {
          expected_version: existing.current_version, name,
          ...(instructions === text ? {} : { instructions }), ...(values ? { runtime: values } : {}),
        } });
      } else {
        await api(`${base}/roles`, { method: "POST", body: {
          name, base_role: modal.querySelector("#role-base").value, instructions, runtime: null,
        } });
      }
      await refresh("#team-new-role", "Role saved.");
    });
    const baseSelect = overlay.querySelector("#role-base");
    baseSelect.onchange = () => { overlay.querySelector("#role-base-desc").textContent = roleHelp(baseSelect.value); };
    if (!existing) return;
    const provider = initial.provider || "";
    const effort = overlay.querySelector("#custom-effort");
    const modelBox = overlay.querySelector("#custom-model-field");
    const fallback = overlay.querySelector("#custom-fallback");
    // Redraw the model and thinking-level choices for the role's AI tool (and model).
    function updateModel(model, selectedEffort) {
      modelBox.innerHTML = modelField(overview, provider || "chatgpt", model);
      UI.localize(modelBox);
      if (!provider) modelBox.querySelectorAll("select, input").forEach((el) => { el.disabled = true; });
      updateEffort(selectedEffort);
      fallback.disabled = !provider;
    }
    function updateEffort(selected) {
      effort.innerHTML = effortOptions(overview, provider, modelValue(modelBox), selected);
      UI.localize(effort);
      effort.disabled = !provider || provider === "chatgpt";
    }
    modelBox.onchange = (event) => {
      if (!event.target.matches("[data-field=model]")) return;
      const custom = modelBox.querySelector("[data-field=model_custom]");
      if (custom) {
        custom.hidden = event.target.value !== CUSTOM;
        if (!custom.hidden) custom.focus({ preventScroll: true });
      }
      updateEffort(effort.value);
    };
    updateModel(initial.model || "", initial.effort);
    // The model list may arrive while the dialog is open.
    if (catalog === null) {
      const wait = setInterval(() => {
        if (!overlay.isConnected) { clearInterval(wait); return; }
        if (catalog !== null) { clearInterval(wait); updateModel(modelValue(modelBox), effort.value); }
      }, 400);
    }
  }

  async function refreshModels() {
    await loadModelCatalog(true);
    document.getElementById("team-card")?.refreshCatalog?.();
  }

  return { html, bind, refreshModels, prefetchModels: loadModelCatalog, editModelSettings, changeTaskTool, automateDialog, editWorkflowSteps, refreshRoles: () => document.getElementById("team-card")?.refreshRoles() };
};
