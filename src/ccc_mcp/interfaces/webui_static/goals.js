// One piece of work in detail (a Goal): the request, the plan, approval, the run and its steps. It lives
// under Tasks. Nothing here starts work by itself: approving a plan starts nothing, and a person (or
// ChatGPT, once the plan is approved) starts it. The page updates in place and never reloads.
// Everything that comes from the server is put into the page through esc(), or as an element's value.
window.cccGoals = function (ctx) {
  "use strict";
  const { api, esc, UI, layout, navTo, toast, showModal, parseRoute, stale, getGen, livePoll,
    morphContent, whenHtml, loadingView, errorView, promptAuthorize, editModelSettings, editWorkflowSteps, confirmDeleteGoal } = ctx;
  const T = (text) => esc(UI.translate(text));
  const phasesUi = window.cccPhases(ctx);
  const goalRunUi = window.cccGoalRun(ctx);

  const STATE = {
    DRAFT: ["neutral", "Not planned yet"],
    PLANNING: ["accent", "Planning"],
    AWAITING_APPROVAL: ["accent", "Waiting for your approval"],
    READY: ["positive", "Approved"],
    RUNNING: ["accent", "Working"],
    VERIFYING: ["accent", "Verifying the whole goal"],
    WAITING_USER: ["negative", "Waiting for you"],
    PAUSED: ["neutral", "Paused"],
    PASSED: ["positive", "Passed"],
    EXHAUSTED: ["negative", "Stopped: a limit was reached"],
    FAILED: ["negative", "Could not be completed"],
    CANCELLED: ["neutral", "Cancelled"],
  };
  const KIND = {
    host_test: "Host test", host_command: "Host command",
    reviewer_check: "Reviewer check", manual: "Manual check",
  };
  const FAILURE = {
    INVALID_OUTPUT: "The Delivery PM's answer was not a valid plan, so nothing was saved.",
    TIMEOUT: "The Delivery PM ran out of time.",
    QUOTA_EXHAUSTED: "The provider's quota is used up.",
    PROVIDER_UNAVAILABLE: "The provider could not be started.",
    CONFLICT: "The plan was changed while the Delivery PM worked, so its answer was not saved.",
    INTERRUPTED: "The planning process stopped before it finished.",
    SPAWN: "The planning process could not be started.",
    CANCELLED: "Planning was stopped.",
    ERROR: "Planning failed.",
  };
  const base = (project) => `/projects/${encodeURIComponent(project)}/goals`;
  const TOOLS = { copilot: "Copilot SDK", chatgpt: "ChatGPT", codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)" };
  const localTool = (provider) => provider === "codex" || provider === "claude" || provider === "gemini";
  // A stage stopped because an AI tool did not run (goal_orchestrator.TOOL_STOPS).
  const TOOL_STOPS = ["PM_QUOTA", "PM_UNAVAILABLE", "PM_TIMEOUT", "PM_INVALID_OUTPUT", "QUOTA_EXHAUSTED", "PROVIDER_UNAVAILABLE"];
  const selectedTool = (value) => (typeof value === "object" && value ? value.provider : value) || "";

  function toolRuntime(defaults, selected) {
    const provider = selectedTool(selected) || defaults.provider;
    if (selected && typeof selected === "object") return selected;
    return {
      provider,
      model: provider === defaults.provider ? defaults.model : null,
      effort: provider === defaults.provider ? defaults.effort : null,
    };
  }

  function modelSettingsHtml(runtime, button, name, disabled) {
    if (!localTool(runtime.provider)) return "";
    const model = UI.translate("Model: {value}").replace("{value}", runtime.model || UI.translate("Provider default"));
    const effort = UI.translate("Thinking level: {value}").replace("{value}",
      runtime.effort ? UI.translate(runtime.effort) : UI.translate("Provider default"));
    const label = UI.translate("Model and thinking level for {role}").replace("{role}", name);
    return `<div class="goal-model-settings">
      <small class="muted" data-no-i18n>${esc(model)} · ${esc(effort)}</small>
      <button class="btn small quiet" type="button" ${button} aria-label="${esc(label)}"${disabled ? " disabled" : ""}>
        ${T("Model and thinking level")}
      </button>
    </div>`;
  }

  const toolLabel = (tool) => tool === "chatgpt" ? UI.translate("ChatGPT (manual handoff)") : TOOLS[tool] || tool;

  // A tool the server found missing on this computer cannot run anything, so it is shown but cannot be picked.
  const toolMissing = (settings, tool) => Boolean(settings && settings.tools && settings.tools[tool] === false);

  function toolOptions(value, defaultLabel, includeChatGPT = false, settings = null, chatgptLabel = null) {
    const tools = includeChatGPT ? ["codex", "claude", "gemini", "chatgpt"] : ["codex", "claude", "gemini"];
    return `<option value="">${esc(defaultLabel)}</option>${tools.map((tool) => {
      const missing = toolMissing(settings, tool);
      const name = tool === "chatgpt" && chatgptLabel ? UI.translate(chatgptLabel) : toolLabel(tool);
      const label = missing ? `${name} — ${UI.translate("not installed")}` : name;
      return `<option value="${tool}"${value === tool ? " selected" : ""}${missing && value !== tool ? " disabled" : ""}>${esc(label)}</option>`;
    }).join("")}`;
  }

  const startProblems = (goal) => goal.role_settings.start_problems || [];
  const installedTools = (settings) => ["codex", "claude", "gemini"].filter((tool) => !toolMissing(settings, tool));

  // What stops "Start execution", in plain words, each with the button that fixes it.
  function problemsHtml(goal, busy) {
    const problems = startProblems(goal);
    if (!problems.length) return "";
    const settings = goal.role_settings;
    const roleById = new Map(settings.workflows.flatMap((flow) => flow.roles).map((role) => [role.id, role]));
    const disabled = busy ? " disabled" : "";
    const installed = installedTools(settings);
    const items = [];
    const noTool = `<p class="muted">${T("No native CLI is installed on this computer.")}
      <a href="#/settings/cli">${T("Install one in Settings")}</a></p>`;
    problems.filter((p) => p.code === "planner_tool_missing").forEach((p) => {
      const choices = [...installed.filter((tool) => tool !== p.tool), "chatgpt"];
      items.push(`<li class="goal-problem"><strong>${T("The Delivery PM cannot run")}</strong>
        <p>${esc(UI.translate("{tool} is not installed on this computer, so it cannot be the Delivery PM.").replace("{tool}", TOOLS[p.tool]))}</p>
        <div class="goal-buttons">${choices.map((tool) =>
          `<button class="btn ${tool === "chatgpt" ? "" : "primary"}" type="button" data-goal-fix-planner="${tool}"${disabled}>${esc(UI.translate("Use {tool} for the Delivery PM").replace("{tool}", TOOLS[tool]))}</button>`).join("")}</div>
        ${installed.length ? "" : noTool}</li>`);
    });
    ["codex", "claude", "gemini"].forEach((tool) => {
      const ids = problems.filter((p) => p.code === "role_tool_missing" && p.tool === tool).map((p) => p.role);
      if (!ids.length) return;
      const names = [...new Set(ids.map((id) => roleById.get(id)).filter(Boolean).map(roleName))].join(UI.getLocale() === "zh-TW" ? "、" : ", ");
      const choices = [...installed.filter((other) => other !== tool), "chatgpt"];
      items.push(`<li class="goal-problem"><strong>${esc(UI.translate("{tool} is not installed on this computer").replace("{tool}", TOOLS[tool]))}</strong>
        <p>${T("These roles are set to use it, so the run could not start them:")} <span data-no-i18n>${esc(names)}</span></p>
        <div class="goal-buttons">${choices.map((other) => `<button class="btn ${other === "chatgpt" ? "" : "primary"}" type="button" data-goal-fix-from="${tool}" data-goal-fix-to="${other}"${disabled}>${esc(other === "chatgpt"
          ? UI.translate("Use ChatGPT for these roles (you copy each prompt by hand)")
          : UI.translate("Use {tool} for these roles").replace("{tool}", TOOLS[other]))}</button>`).join("")}</div>
        ${installed.length ? "" : noTool}</li>`);
    });
    problems.filter((p) => p.code === "other_goal_open").forEach((p) => {
      const waiting = ["WAITING_USER", "PAUSED"].includes(p.status);
      items.push(`<li class="goal-problem"><strong>${esc(UI.translate("Another goal is still open: {title}").replace("{title}", p.title))}</strong>
        <p>${T(waiting ? "It is only waiting for you, but MemoWagon lets one goal at a time work on the project's files. Stop it to start this one; what it already wrote stays in your files."
          : "It is working right now, and MemoWagon lets one goal at a time work on the project's files. Stop it to start this one; what it already wrote stays in your files.")}</p>
        <div class="goal-buttons"><a class="btn" href="#/p/${encodeURIComponent(goal.project_id)}/tasks/${encodeURIComponent(p.goal_id)}">${T("Look at that goal first")}</a>
          <button class="btn primary" type="button" data-goal-stop-other="${esc(p.run_id)}"${disabled}>${T("Stop that goal, then start this one")}</button></div></li>`);
    });
    problems.filter((p) => p.code === "workflow").forEach((p) => {
      items.push(`<li class="goal-problem"><strong>${T("A phase cannot run on its workflow")}</strong>
        <p data-no-i18n>${esc(UI.error(p.message))}</p>
        <div class="goal-buttons"><button class="btn" type="button" data-goal-open-revision${disabled}>${T("Request a revision")}</button></div></li>`);
    });
    return `<div class="goal-problems" role="alert"><p class="goal-problems-title">${T("Fix these before you can start:")}</p><ul>${items.join("")}</ul></div>`;
  }

  function workflowDefault(provider) {
    return UI.translate("Use workflow tool ({tool})").replace("{tool}", toolLabel(provider));
  }

  // A run can start with any Delivery PM; only drafting or revising a plan needs a tool on this computer.
  function plannerReady(settings) {
    return Boolean(selectedTool(settings.planner) || settings.planner_default);
  }

  function plannerCanPlan(settings) {
    const tool = selectedTool(settings.planner) || settings.planner_default;
    return localTool(tool) || tool === "copilot";
  }

  function chatgptRoles(goal) {
    const settings = goal.role_settings;
    return settings.workflows.flatMap((flow) => flow.roles
      .filter((role) => (selectedTool(settings.roles[role.id]) || role.provider) === "chatgpt"));
  }

  function setupChecks(goal) {
    const settings = goal.role_settings;
    const workflows = new Set(settings.workflows.map((flow) => flow.id));
    return [
      { id: "tools", label: "Delivery PM and workflows", done: goal.plan.plan.phases.every((phase) =>
        workflows.has(phase.workflow)) && plannerReady(settings) && !startProblems(goal).length },
      { id: "git", label: "Git baseline", done: settings.git_baseline },
      { id: "access", label: "Write access", done: settings.project_writable },
    ];
  }

  function phaseReason(settings, phase) {
    const id = phase.id;
    const trigger = settings.phase_triggers?.[id];
    const fixed = settings.started_phases?.includes(id);
    const reason = {
      full_sensitive: "Full checks sensitive changes before and after implementation.",
      full_design: "Structural changes need independent design review before implementation.",
      sensitive: "Sensitive changes need the full review sequence.", high: "High risk requires all planned checks.",
      full: "The full workflow keeps design, implementation and independent checks.",
      structure: "Agree on the structure before writing code.", visual: "Check the rendered work after implementation.",
      review: "A separate review checks the scope and acceptance criteria.",
      focused: "Low risk with few criteria. Start with implementation.", custom: "Keep the custom role order.",
      quick: "Quick mode starts with implementation.",
    }[settings.phase_reasons?.[id]] || "Keep the planned team.";
    const tasks = { SA: "Clarify requirements", SD: "Design the solution", RD: "Build and test",
      "SD/RD": "Build and test", REVIEW: "Review the result", SEC: "Check security",
      AR: "Challenge the design", SR: "Check the specification", QA: "Verify acceptance" };
    return `<p>${fixed ? T("Already started. Team locked.") + " " : ""}
      ${trigger ? T("Detected in this phase") + "「" + esc(trigger) + "」 · " : ""}${T(reason)}</p><details class="phase-reason"><summary>${T("Why this order?")}</summary>
      <p>${T("Acceptance checks")} · ${esc(phase.acceptance.length)} · ${esc(phase.acceptance[0]?.statement || "")}</p>
      <ol>${settings.phase_teams[id].map((role, i, team) => {
        const manual = settings.roles?.[role.id];
        const runtime = toolRuntime(role, manual);
        const basis = !manual && ({ history: "Past results", catalog: "Risk and availability" })[role.allocation];
        const task = role.id === "SEC" && team.filter(r => r.id === "SEC").length > 1
          ? (i === team.findIndex(r => r.id === "SEC") ? "Check design risks" : "Check implementation risks") : tasks[role.id];
        return `<li>${esc(roleName(role))}${task ? " · " + T(task) : ""}
          <div class="muted">${esc([TOOLS[runtime.provider] || runtime.provider, runtime.model || UI.translate("Tool default"),
            runtime.effort].filter(Boolean).join(" · "))}${basis ? " · " + T(basis) : role.allocation === "configured" || manual ? " · " + T("Kept tool settings") : ""}</div></li>`;
      }).join("")}</ol></details>`;
  }

  function deliveryHtml(goal, busy) {
    const settings = goal.role_settings;
    if (!settings || goal.state === "CANCELLED") return "";
    const disabled = busy || goal.live_run ? " disabled" : "";
    const files = settings.outputs || [];
    const failure = goal.phase_runs?.find(p => p.status === "NEEDS_HUMAN")?.detail?.failure;
    const warning = failure === "baseline_match" ? "The same test failed before work started. Review the existing failure before changing other files."
      : failure === "delivery_stalled" ? "The last step could not make progress. Check the missing tool or input before retrying." : "";
    const extra = (warning ? `<p role="status">${T(warning)}</p>` : "") + (files.length ? `<details class="goal-page-details">
      <summary>${T("Files produced or updated")} (${files.length})</summary>
      <ul>${files.map(name => `<li><code data-no-i18n>${esc(name)}</code></li>`).join("")}</ul></details>` : "");
    if (goal.goal_run && !["RUNNING", "WAITING_USER", "PAUSED", "VERIFYING"].includes(goal.goal_run.status)) return extra;
    return `${extra}<section class="goal-actions goal-tools" data-key="delivery-settings">
      <label class="goal-tool-field"><span>${T("How should the team work?")}</span>
      <select id="goal-delivery"${disabled}>${[["team", "Keep my team"], ["smart", "Smart · adapt roles and models"],
        ["quick", "Quick · developer first"]].map(([value, label]) =>
        `<option value="${value}"${settings.delivery === value ? " selected" : ""}>${T(label)}</option>`).join("")}</select></label>
      ${settings.delivery === "smart" ? `<div class="smart-tools">
        <p>${T("Smart uses risk and past results to choose roles and supported models. Your settings take priority.")}</p>
        <p class="muted">${Object.keys(settings.detected || {}).length ? T("Models listed by the tool") + " · " +
          Object.entries(settings.detected).map(([key, n]) => esc(TOOLS[key] + " " + n)).join(" / ") :
          T("No model list found. Using your tool settings.")} · ${T("Measured calls")} ${esc(settings.model_sample_count || 0)}</p>
        <details><summary>${T("Advanced diagnostics")}</summary>
        <p>${T("Samples use quota and do not affect selection.")}</p>
        <button class="btn small" type="button" data-smart-refresh${disabled}>${T("Check again")}</button>
        ${["codex", "claude", "gemini"].filter(key => settings.tools?.[key] && settings.detected?.[key]).map(key =>
          `<button class="btn small" type="button" data-model-check="${key}"${disabled}>${T("Try a sample")} · ${esc(TOOLS[key])}</button>`).join(" ")}
        <p role="status" id="model-result"></p></details></div>` : `<p class="muted">${T("Smart keeps a reviewer for medium risk. Quick skips planning roles on ordinary development phases. High-risk and custom teams stay intact.")}</p>`}
      ${goal.plan ? `<p class="muted">${T("Mode changes apply to unstarted phases. Tool access changes apply to the next developer run. Saving will not restart or resume work.")}</p>` : ""}
      ${goal.plan && !goal.goal_run ? Object.keys(settings.tools || {}).filter(tool => settings.tools[tool]).map(tool =>
        `<button type="button" class="btn small" data-delivery-team="${esc(tool)}"${disabled}>${T("Use this AI for the whole team")} · ${esc(TOOLS[tool])}</button>`).join(" ") : ""}
      <label class="goal-tool-field"><span>${T("Time per CLI step (from the next launch)")}</span>
      <select id="goal-minutes"${disabled}>${[0, 30, 60, 120].map(m =>
        `<option value="${m}"${m === (settings.step_minutes || 0) ? " selected" : ""}>${m ? m + " " + T("min") : T("No time limit")}</option>`).join("")}</select></label>
      <p class="muted">${T("Choosing no time limit also removes the overall goal timer. You can still stop work. Running steps keep their previous settings.")}
      ${T("When resuming in the same workspace, reported fixes stay done and the interrupted item comes first.")}</p>
      <label class="checkbox-row"><input type="checkbox" id="goal-local-tools"${settings.local_tools ? " checked" : ""}${disabled}>
      ${T("Let the AI prepare dependencies, build files and run checks for this goal")}</label>
      <p class="muted">${T("Only enable on trusted projects. Developers can use the network and run commands. Claude commands can access files outside the project with your account permissions.")}</p>
    </section>`;
  }

  const correctionDraft = goal => !goal.reading_update && !goal.reading_empty && goal.correction_items?.length && !goal.plan && !goal.live_run && goal.state !== "CANCELLED";
  function planButton(ready, busy) {
    return `<div class="goal-buttons"><button class="btn primary" id="goal-plan" type="button"${ready && !busy ? "" : " disabled"}>${T("Ask the Delivery PM to plan")}</button></div>`;
  }
  function correctionIntro(project, goal, busy, alternative) {
    if (goal.reading_empty) return notice(T("The latest check has no remaining issues."), "");
    if (goal.reading_update) return `<section class="goal-plan" id="xp-new-results">
      <h2>${T("The check results have changed")}</h2>
      ${goal.correction_items?.length ? goal.correction_items.map(i => window.cccExperience.correctionCard(project,i,esc)).join("") +
        '<button class="btn primary" id="xp-use-reading" type="button">'+T("Use the latest list in a new correction task")+'</button><p class="hint">'+T("Keep the current plan. Review the new list before planning again.")+'</p>' :
        T("The latest check has no remaining issues.")}</section>`;
    if (!correctionDraft(goal)) return "";
    const ready = plannerCanPlan(goal.role_settings);
    const message = UI.translate("Please use MemoWagon to plan the fixes for {goal} in project {project}. Show me the plan before making changes.")
      .replace("{goal}", goal.id).replace("{project}", project);
    const handoff = alternative
      ? `<div class="goal-buttons"><button type="button" class="btn primary" id="xp-plan-local"${busy ? " disabled":""}>${esc(UI.translate("Plan the fixes with {tool}").replace("{tool}", TOOLS[alternative]))}</button></div>
         <p class="hint">${T("Use this AI for this task only. Review the plan before making changes.")}</p>`
      : `<div class="goal-buttons"><button type="button" class="btn primary" id="xp-copy-plan"${busy ? " disabled":""}>${T("Copy the request for ChatGPT")}</button></div>
         <p class="hint">${T("Paste this in a ChatGPT conversation connected to MemoWagon and send it.")}</p>
         <p id="xp-plan-message" data-no-i18n>${esc(message)}</p>`;
    return `<section class="goal-plan" id="xp-handoff">
      <h2>${T("Issues to fix")}</h2>
      ${goal.correction_items.map(i => window.cccExperience.correctionCard(project, i, esc)).join("")}
      ${(ready || alternative) && !goal.role_settings.project_writable ? `<p class="hint">${T("AI needs permission to edit files in this project. Confirm the project name to start planning.")}</p>` : ""}
      ${ready ? planButton(true,busy) : handoff}
    </section>
    <details class="goal-page-details" id="xp-options"${goal.last_run?.status === "FAILED" ? " open" : ""}>
      <summary>${T("Advanced correction settings")}</summary>`;
  }
  function plannerHtml(goal, busy) {
    if (goal.goal_run || goal.state === "CANCELLED") return "";
    const settings = goal.role_settings;
    const ready = plannerCanPlan(settings);
    const byChatgpt = (selectedTool(settings.planner) || settings.planner_default) === "chatgpt";
    const defaultLabel = settings.planner_default
      ? UI.translate("Use project tool ({tool})").replace("{tool}", TOOLS[settings.planner_default])
      : UI.translate("Choose Codex, Claude Code or Gemini CLI");
    const last = goal.last_run;
    return `<section class="goal-actions goal-tools goal-planner" aria-labelledby="goal-planner-heading">
      <h2 id="goal-planner-heading" tabindex="-1">${T("Goal planning")}</h2>
      <label class="goal-tool-field" for="goal-planner-provider"><span>${T("Delivery PM")}</span>
        <select id="goal-planner-provider" aria-describedby="goal-planner-help"${busy || goal.live_run ? " disabled" : ""}>
          ${toolOptions(selectedTool(settings.planner), defaultLabel, true, settings, "ChatGPT (no separate analysis)")}
          ${(settings.builtin_models || []).map(m => `<option value="copilot:${esc(m.id)}">Copilot SDK · ${esc(m.label)}</option>`).join("")}
        </select>
      </label>
      <p class="muted" id="goal-planner-help">${ready
        ? T("This tool drafts the plan and handles repairs for this goal.")
        : byChatgpt
          ? T("ChatGPT is the Delivery PM: ask it in your chat to write the plan. When a step fails, MemoWagon sends the findings straight to the writer, with no separate analysis.")
          : T("Choose a local AI tool to plan this goal. This setting is separate from the workflow.")}</p>
      ${settings.planner_runtime ? modelSettingsHtml(toolRuntime(settings.planner_runtime, settings.planner),
        'id="goal-planner-model"', UI.translate("Delivery PM"), busy || goal.live_run) : ""}
      ${last?.status === "FAILED" && !goal.live_run ? `<p class="goal-inline-error" role="alert">
        ${T(FAILURE[last.failure_kind] || FAILURE.ERROR)} ${last.error ? esc(UI.error(last.error)) : ""}
      </p>` : ""}
      ${goal.live_run ? `<div class="goal-working"><span class="status-dot pending"></span>
        <span role="status">${T("The Delivery PM is planning. This can take a few minutes.")}</span>
        <button class="btn small" id="goal-stop-plan" type="button"${busy ? " disabled" : ""}>${T("Stop planning")}</button></div>` : !goal.plan && !correctionDraft(goal) && !goal.reading_empty && !goal.reading_update
        ? planButton(ready, busy)
        : ""}
    </section>`;
  }

  const roleName = (role) => role.custom ? role.name : UI.translate(role.name);

  function roleToolsHtml(goal, busy, readOnly = false) {
    const settings = goal.role_settings;
    if (!settings.workflows.length) return "";
    return `<details id="goal-phase-tools" class="goal-role-details">
        <summary id="goal-phase-tools-summary">${T("Tools for this goal's phases")}</summary>
        <p class="muted">${readOnly ? T("These are the saved tools for this goal.") : `${T("Selections save automatically for this goal.")} ${T("Model and thinking level are optional.")}`}</p>
        ${settings.workflows.map((flow) => `<fieldset class="goal-role-group" data-key="goal-tool-flow-${esc(flow.group)}"${busy || readOnly ? " disabled" : ""}>
        <legend data-no-i18n>${esc(flow.builtin ? UI.translate(flow.name) : flow.name)}${flow.phase ? ` · ${esc(flow.phase)}` : ""}</legend>
        ${flow.roles.map((role) => {
          const runtime = toolRuntime(role, settings.roles[role.id]);
          return `<div class="goal-role-row" data-key="goal-tool-role-${esc(role.id)}">
          <label class="goal-tool-field">
            <span data-no-i18n>${esc(roleName(role))}</span>
            <select data-goal-role="${esc(role.id)}">${toolOptions(selectedTool(settings.roles[role.id]), workflowDefault(role.provider), true, settings)}
            ${(settings.builtin_models || []).map(m => `<option value="copilot:${esc(m.id)}"${runtime.provider === "copilot" && runtime.model === m.id ? " selected" : ""}>Copilot SDK · ${esc(m.label)}</option>`).join("")}</select>
          </label>
          ${toolMissing(settings, runtime.provider) ? `<small class="goal-inline-error">${esc(UI.translate("{tool} is not installed on this computer").replace("{tool}", TOOLS[runtime.provider]))}</small>` : ""}
          ${runtime.provider === "chatgpt" ? `<small class="muted">${T("Choose the model and thinking level in your ChatGPT conversation.")}</small>`
            : runtime.provider !== "copilot" && settings.available_providers ? modelSettingsHtml(runtime,
            `data-goal-model-role="${esc(role.id)}" data-goal-model-workflow="${esc(flow.group)}"`, roleName(role), busy || readOnly) : ""}
        </div>`;
        }).join("")}
        </fieldset>`).join("")}
        ${goal.state === "READY" && !goal.goal_run ? `<div class="goal-buttons"><button id="goal-return-to-setup" class="btn" type="button">${T("Back to start controls")}</button></div>` : ""}
      </details>`;
  }

  function currentSetupHtml(goal, next, busy) {
    const settings = goal.role_settings;
    const disabled = busy ? " disabled" : "";
    const step = (title, content) => `<div class="goal-current-step" data-key="setup-${next.id}">
      <h3 id="goal-current-step" tabindex="-1">${T(title)}</h3>${content}
    </div>`;
    if (next.id === "git") return step("Create the first Git commit", `
      <p>${T("Git saves a starting point so the console can show what changed.")}</p>
      <div class="goal-buttons">
        <button id="goal-make-git" class="btn primary" type="button"${disabled}>${T("Create it for me")}</button>
      </div>
      <p class="muted">${T("MemoWagon starts a repository if there is none, leaves out keys, passwords and very large files, and saves the first commit.")}</p>
      <details class="goal-git-manual"><summary>${T("Or do it yourself in a Git app")}</summary>
        <ol class="goal-git-steps">
          <li>${T("Open this project’s folder in your Git app. Initialize a repository if it does not have one.")}</li>
          <li>${T("Review the files, then save the first commit.")}</li>
          <li>${T("Return here and select Check again.")}</li>
        </ol>
        <div class="goal-buttons">
          <button id="goal-check-git" class="btn" type="button"${disabled}>${T("Check again")}</button>
          <a class="btn" href="#/p/${encodeURIComponent(goal.project_id)}/overview">${T("View project folder path")}</a>
        </div>
      </details>`);
    if (next.id === "access") return step("Allow this project to run", `
      <p>${T("Write access lets MemoWagon edit the project and run its test command.")}</p>
      <div class="goal-buttons"><button class="btn primary" type="button" id="goal-enable-write"${disabled}>${T("Enable write")}</button></div>`);

    if (startProblems(goal).length) return step("Fix what stops the start", problemsHtml(goal, busy));
    if (!plannerReady(settings)) return step("Choose a Delivery PM", `
      <p>${T("The Delivery PM helps repair failed steps during the run.")}</p>
      <div class="goal-buttons"><button class="btn primary" type="button" id="goal-find-planner">${T("Go to goal planning")}</button></div>`);
    return step("Choose an available workflow", `
      <p>${T("Ask for a revision that uses an available workflow.")}</p>
      <div class="goal-buttons"><button class="btn primary" type="button" id="goal-open-revision">${T("Request a revision")}</button></div>`);
  }

  function executionHtml(goal, busy, feedback) {
    if (goal.state !== "READY" || goal.goal_run) return "";
    const checks = setupChecks(goal);
    const next = checks.find((item) => !item.done);
    const assisted = chatgptRoles(goal);
    const assistedNames = [...new Set(assisted.map(roleName))].join(UI.getLocale() === "zh-TW" ? "、" : ", ");
    const heading = next ? "Prepare to start" : "Ready to start";
    return `<section class="goal-actions goal-launch" aria-labelledby="goal-execution-heading">
      <div class="goal-launch-header">
        <div>
          <h2 id="goal-execution-heading" tabindex="-1">${T(heading)}</h2>
          <p id="goal-start-help">${T(next
            ? "Finish the next step below to unlock Start execution."
            : "Select Start execution to run the approved plan. You can track progress on this page.")}</p>
        </div>
        <button class="btn primary" id="goalrun-start" type="button" aria-describedby="goal-start-help"${busy || next ? " disabled" : ""}>${T("Start execution")}</button>
      </div>
      ${confirmEachHtml()}${securityStartHtml(goal)}
      <p class="goal-launch-feedback" id="goal-launch-feedback" role="status">${T(feedback)}</p>
      <div class="goal-launch-body">
        <ol class="goal-setup-checks" aria-label="${T("Run checklist")}">
          ${checks.map((item) => `<li class="${item.done ? "is-done" : item === next ? "is-next" : ""}"${item === next ? ' aria-current="step"' : ""}>
            <span>${T(item.label)}</span>
            <span class="goal-check-status">${T(item.done ? "Complete" : item === next ? "Next step" : "To do")}</span>
          </li>`).join("")}
        </ol>
        ${next ? currentSetupHtml(goal, next, busy) : `<div class="goal-current-step" data-key="setup-ready">
          <h3 id="goal-current-step" tabindex="-1">${T(assisted.length ? "ChatGPT-assisted execution" : "Setup complete")}</h3>
          ${assisted.length ? `
            <p>${T("Start now. When it is a ChatGPT role’s turn, this page will show a prompt to copy into ChatGPT. The goal continues when ChatGPT submits the result.")}</p>
            <p class="muted" data-no-i18n>${esc(assistedNames)}</p>
            <details><summary>${T("Run all roles automatically (optional)")}</summary>
              <div class="goal-buttons">
                <button class="btn" type="button" data-goal-fill-tool="codex"${busy ? " disabled" : ""}>${T("Use Codex for these roles")}</button>
                <button class="btn" type="button" data-goal-fill-tool="claude"${busy ? " disabled" : ""}>${T("Use Claude Code for these roles")}</button>
                <button class="btn" type="button" data-goal-fill-tool="gemini"${busy ? " disabled" : ""}>${T("Use Gemini CLI for these roles")}</button>
              </div>
            </details>` : `<p>${T("The console will run the phases in order and verify their results with the project tests.")}</p>`}
        </div>`}
      </div>
      ${roleToolsHtml(goal, busy)}
    </section>`;
  }

  // The one thing to do now. Every button here hands over to the real control further down, so there is
  // one place a click is handled; while work is running there is nothing to press but Pause.
  // The role that would redo the work if a reviewer's rejection is answered (null when nobody can).
  function sendBackRole(goal, runs) {
    if (goal.live_run || goal.goal_run?.revision) return null;      // a new plan is in play: Resume continues under it
    const id = goal.goal_run?.detail?.phase_run_id;
    const key = (runs || []).find((item) => item.id === id)?.review_blocker?.send_back_to;
    if (!key) return null;
    const role = goal.role_settings.workflows.flatMap((flow) => flow.roles).find((item) => item.id === key);
    return role ? roleName(role) : key;
  }

  // A role's display name from its id, as the workflow lists it.
  function roleLabel(goal, key) {
    if (!key) return null;
    const role = goal.role_settings.workflows.flatMap((flow) => flow.roles).find((item) => item.id === key);
    return role ? roleName(role) : key;
  }

  // What the role that stopped says: how far it got, what is missing, and what it proposes. Agent text,
  // shown as written; the lists scroll so the card never covers the page.
  const askedPlain = new Set();   // stops whose plain version this page has already asked for

  // What the goal's tools have left and what the goal has used. Asked for apart from the page's own look,
  // which comes every few seconds: this changes slowly and adds up many records.
  const spending = new Map();     // goal run id -> { at, data }
  const SPENDING_EVERY = 30000;

  function evidenceHtml(data) {
    const rows = data.evidence || [];
    if (!rows.length) return "";
    const a = data.automatic || {};
    const states = { inventory: T("Management or listing only"), empty: T("Empty result"), ok: T("Nonempty result reported"), failed: T("Call failed"), unknown: T("Outcome unknown") };
    const list = (label, names) => names?.length ? `<div>${T(label)} · <span data-no-i18n>${esc(names.join(", "))}</span></div>` : "";
    const purpose = (c) => {
      if (!["codebase-memory", "codebase-memory-mcp"].includes(c.server)) return "";
      const name = c.tool.replaceAll("-", "_");
      if (["search_graph", "query_graph", "search_code"].includes(name)) return T("Find code and references");
      if (["get_architecture", "get_graph_schema"].includes(name)) return T("Inspect project structure");
      if (name === "get_code_snippet") return T("Read code");
      if (name === "trace_call_path") return T("Trace calls");
      return "";
    };
    const callList = (calls, checked) => (calls || []).map((c) => `<div data-no-i18n>${esc(c.server)}.${esc(c.tool)} × ${esc(c.count)} · ${c.state === "ok" && !checked ? T("Call succeeded") : states[c.state]} ${purpose(c)}</div>`).join("");
    const steps = rows.map((step) => {
      const info = step.resources;
      const calls = callList(info?.calls, info?.checked_content);
      const previous = (info?.previous_launches || []).map((attempt, index) =>
        `<details><summary>${T("Previous launch, excluded from this check")} #${index + 1}</summary>
          ${attempt.edit_before_call ? T("An edit was reported before the required MCP call.") : ""}
          ${callList(attempt.calls, true) || T("No confirmed MCP calls")}</details>`).join("");
      return `<li data-key="proof-${esc(step.id)}"><strong data-no-i18n>${esc(step.phase)} · ${esc(step.role)} · ${esc(step.agent)} · ${esc(step.id)}</strong>
        ${info?.index_matches ? `<div>${T("Index matches verified against project files")} · ${esc(info.index_matches)}</div>` : ""}
        ${list("Index differs or cannot be verified. Read these files again.", info?.index_stale)}
        ${info?.edit_before_call ? `<strong>${T("An edit was reported before the required MCP call.")}</strong>` : ""}
        ${info?.required ? list("Required for this step", Object.values(info.required)) : ""}
        ${info ? list("MCP in request", info.servers) + list("MCP unavailable", info.excluded)
          + list("Skill text in request", info.included) + list("Skill text missing", info.omitted)
          + list("Skill index only", info.guide_indexes)
          + list("Selected sections only", info.excerpts) + list("Confirmed Skill scripts", info.skill_scripts)
          + list("Script mentioned in a command, result unconfirmed", info.script_mentions) : ""}
        ${calls || `<div class="muted">${T("No confirmed MCP calls")}</div>`}${previous}</li>`;
    }).join("");
    return `${data.cli_starts ? `<p>${T("Recorded local AI launches")} · ${esc(data.cli_starts)}</p>` : ""}
      <p>${T("Automatic continuations")} ${esc(a.phase_step_continued || 0)} · ${T("Timeout extensions")} ${esc(a.phase_step_given_more_time || 0)} ·
      ${T("Automatic decisions")} ${esc(a.phase_step_decided || 0)} · ${T("Automatic resumes")} ${esc(a.phase_auto_resumed || 0)}</p>
      <details data-key="goal-proof"><summary>${T("MCP and Skills by completed step")} (${rows.length})</summary>
      <p class="muted">${T("Calls come from CLI events. Missing events leave usage unknown. Including Skill text does not prove the AI followed it.")}</p>
      <p class="muted">${T("A result cannot prove that the tool was relevant to this task.")}</p>
      <ol>${steps}</ol></details>`;
  }

  function contextHtml(data) {
    const { lineage: chain, index, reference: ref, token_limit: cap } = data;
    const history = chain?.restarts || chain?.continuations ? `<p data-key="goal-lineage">
      ${T("This goal")} ${esc(chain.current)} · ${T("Reported tokens including previous goals")} <strong>${esc(chain.used)}</strong>
      · ${T("Restarts")} ${esc(chain.restarts)} · ${T("Continuations")} ${esc(chain.continuations)}
      · ${T("Steps without figures")} ${esc(chain.missing)}</p>` : "";
    const risk = ref && cap && cap.left < ref.median ? `<p role="status" class="warning">
      <strong>${T("A similar step may exceed the remaining tokens.")}</strong>
      ${T("Tokens left")} ${esc(cap.left)} · ${T("Median for similar calls")} ${esc(ref.median)}
      (${esc(ref.samples)} · <span data-no-i18n>${esc(ref.agent)} / ${esc(ref.role)} / ${esc(ref.model)}</span>).
      ${T("This estimate does not pause work.")}</p>` : "";
    const stale = index?.recheck_from_source || [];
    const preview = index ? `<p data-key="goal-index"><strong>Codebase Memory</strong> ·
      ${index.indexed_at ? whenHtml(index.indexed_at) : T("Local index unavailable")}
      ${index.verified_in_project?.length ? T("Index matches verified against project files") + " " + esc(index.verified_in_project.length)
        : index.indexed_at && !stale.length ? T("No matching symbols to verify") : ""}
      ${stale.length ? T("Index differs or cannot be verified. Read these files again.") + " " + esc(stale.join(", ")) : ""}</p>
      ${stale.length || !index.indexed_at ? `<details data-key="index-help"><summary>${T("How to refresh the index")}</summary>
        <p>${T("Run this in the project folder, then reload this page. This does not start an AI step.")}</p>
        <code data-no-i18n>codebase-memory-mcp cli index_repository '{"repo_path":"."}'</code></details>` : ""}` : "";
    return history + risk + preview;
  }

  function compareHtml(data) {
    if (!data.finished) return "";
    const seconds = Math.round((Date.parse(data.finished) - Date.parse(data.started)) / 1000);
    const chain = data.lineage;
    if (!(seconds > 0) || !chain?.used || chain.missing || chain.incomplete) {
      return `<p class="muted">${T("Incomplete figures. Direct comparison unavailable.")}</p>`;
    }
    return `<details data-key="compare-direct"><summary>${T("Compare with a direct run")}</summary>
      <p>${T("Use a passing run with the same task, starting revision, model and checks. Include planning, restarts and waiting. Values stay on this page.")}</p>
      <p>MemoWagon · ${esc(chain.used)} Token · ${esc(seconds)} ${T("Seconds")}</p>
      <label>${T("Direct run tokens")} <input type="number" min="1" step="1" data-baseline="${esc(chain.used)}"></label>
      <label>${T("Direct run seconds")} <input type="number" min="0.01" step="any" data-baseline="${esc(seconds)}"></label>
      <p><output aria-live="polite"></output></p></details>`;
  }

  function compareDirect(box) {
    const panel = box.querySelector("[data-key=compare-direct]");
    if (!panel) return;
    panel.oninput = () => {
      const fields = [...panel.querySelectorAll("[data-baseline]")];
      const changes = fields.map((field) => {
        const delta = (Number(field.dataset.baseline) / field.valueAsNumber - 1) * 100;
        return (delta > 0 ? "+" : "") + delta.toFixed(1) + "%";
      });
      panel.querySelector("output").textContent = fields.every(f => f.validity.valid && f.valueAsNumber > 0)
        ? UI.translate("Change from direct run") + " · Token " + changes[0] + " · " + UI.translate("Time") + " " + changes[1] : "";
    };
    panel.oninput();
  }

  function spendingHtml(data) {
    if (!data) return "";
    const { short, fill, quotaHtml } = window.cccUsage(esc, UI);
    const names = { codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)" };
    const limits = (data.tools || []).map((tool) => `<div class="goal-usage-tool"><strong data-no-i18n>${esc(names[tool] || tool)}</strong>
      ${quotaHtml(data.quota?.[tool], tool, tool === "claude" ? "Waiting for Claude Code to report limits during a task or chat." : "No limit figures yet.")}</div>`).join("");
    const spent = data.spent;
    const total = spent?.steps ? `<p data-no-i18n>${esc(fill("This goal so far: {input} read ({cached} from cache), {output} written, in {steps} AI steps.", {
      input: short(spent.input), cached: short(spent.cached), output: short(spent.output), steps: spent.steps }))}${spent.without ? ` <span class="muted">${esc(fill("{n} steps reported no figure (ChatGPT steps never do).", { n: spent.without }))}</span>` : ""}</p>`
      : spent?.without ? `<p class="muted" data-no-i18n>${esc(fill("The {n} AI steps so far reported no token figures (ChatGPT steps never do).", { n: spent.without }))}</p>` : "";
    const limit = data.token_limit;
    const warning = limit && limit.used >= limit.max ? T("Token limit reached. New AI steps will stop.")
      : limit && limit.used >= limit.max * 0.9 ? T("At least 90% used. Review before continuing.")
      : limit && limit.used >= limit.max * 0.7 ? T("At least 70% used.") : "";
    const usage = limit ? `<p><strong>${T("Reported tokens")} ${esc(limit.used)} / ${esc(limit.max)}</strong> ${warning}
      · ${T("Steps without figures")} ${esc(limit.missing)}</p>`
      : !total && data.lineage ? `<p>${T("Reported tokens")} ${esc(data.lineage.current)}
        · ${T("Steps without figures")} ${esc(data.lineage.missing)}</p>` : "";
    const labels = { phase: "Phase work", planning: "Planning", security: "Security review",
      probe_usage: "Model check", repair: "Repair analysis", plain_usage: "Plain-language explanations", translation_usage: "Card translations" };
    const costs = Object.entries(data.costs || {}).map(([key, value]) =>
      `<li>${T(labels[key])} · ${esc(value)} Token</li>`).join("");
    const accounting = (data.lineage?.estimated ? `<p class="muted">${T("Estimated steps including previous goals")} · ${esc(data.lineage.estimated)}</p>` : "")
      + (data.lineage?.incomplete ? `<p role="status">${T("Some steps have only partial figures. Actual usage may be higher.")}</p>` : "")
      + (costs ? `<details data-key="cost-breakdown"><summary>${T("Tokens by activity for this goal")} · ${esc(data.lineage.current)}</summary><ul>${costs}</ul></details>` : "");
    const attempts = (data.history || []).filter(item => item.failed.length);
    const trend = attempts.length ? `<details data-key="repair-trend"><summary>${T("Failed checks by attempt")}</summary>
      <p class="muted">${T("Only names found in the test output are shown. A missing name does not prove a pass.")}</p>
      <p class="muted">${T("Recover saved text changes to a new folder with the execution ID below.")} <code data-no-i18n>memowagon --project ${esc(data.project_id)} goal recover-files EXEC-ID NEW-FOLDER</code></p>
      <ol>${attempts.map(item => `<li><span data-no-i18n>${esc(item.phase)} #${esc(item.attempt)} · ${esc(item.failed.join(", "))}</span>
      ${item.builder_tokens != null ? ` · ${T("Developer tokens")} ${esc(item.builder_tokens)}` : ""}
      ${item.failure_delta != null ? `<strong>${T("Change in pytest failures")} ${item.failure_delta > 0 ? "+" : ""}${esc(item.failure_delta)}</strong>` : ""}
      ${item.fewest ? `<strong>${T("Fewest reported failures for this check")}</strong>` : ""}
      ${item.regressions.length ? `<strong>${T("Failed again")} · ${esc(item.regressions.join(", "))}</strong>` : ""}
      <code data-no-i18n>${esc(item.execution || "")}</code></li>`).join("")}</ol></details>` : "";
    const proof = usage + accounting + contextHtml(data) + compareHtml(data) + trend + evidenceHtml(data);
    return limits || total || proof ? `<h3>${T("Usage and limits")}</h3>${total}${proof}${limits}` : "";
  }

  async function showSpending(sheet, goal, project) {
    const run = goal.goal_run;
    const box = () => sheet.querySelector(".goal-usage");
    if (!box()) return;
    const key = JSON.stringify([project, goal.id, run?.id]);
    const kept = spending.get(key) || { at: 0, data: null };
    spending.set(key, kept);
    if (spending.size > 48) spending.delete(spending.keys().next().value);
    const paint = () => {
      if (!box() || !kept.data) return;
      const waiting = Object.keys(goal.required_tools || {}).length && !kept.data.evidence?.length
        ? `<p class="muted">${T("No completed step has reported tool usage yet. The requirement alone does not confirm use.")}</p>` : "";
      window.cccMorph.morph(box(), spendingHtml(kept.data) + waiting);
      compareDirect(box());
    };
    if (!box().childElementCount) paint();
    const revision = [run?.status, run?.budget?.dispatches?.used, goal.state,
      goal.limits?.planning_runs_used, goal.live_run?.status, goal.plan?.version,
      run?.plain?.status, run?.translating?.status].join("/");
    if (kept.revision === revision && Date.now() - kept.at < SPENDING_EVERY) return;
    kept.revision = revision;
    kept.at = Date.now();
    const path = run ? `/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(run.id)}`
      : `${base(project)}/${encodeURIComponent(goal.id)}`;
    try {
      const data = await api(`${path}/usage`);
      if (revision !== kept.revision || box()?.dataset.owner !== (run?.id || goal.id)) return;
      kept.data = data;
    } catch (_) {
      if (box()?.dataset.owner === (run?.id || goal.id) && revision === kept.revision) {
        kept.data = null;
        box().textContent = UI.translate("Usage unavailable. Retrying shortly.");
      }
      return;
    }
    paint();
  }

  function flaggedHtml(detail) {
    const part = (title, body) => (body ? `<h3>${T(title)}</h3>${body}` : "");
    const list = (items) => (items?.length ? `<ul data-no-i18n>${items.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>` : "");
    // The tags a step writes for the machine are said in words.
    const tagged = (item) => {
      const found = /^\s*\[(blocker|major|minor)\]\s*(\[env\]\s*)?/i.exec(item);
      if (!found) return esc(item);
      const level = { blocker: "Must fix", major: "Important", minor: "Small" }[found[1].toLowerCase()];
      return `<span class="goal-tag is-${esc(found[1].toLowerCase())}">${esc(UI.translate(level))}</span>${found[2] ? `<span class="goal-tag is-env">${esc(UI.translate("This computer cannot do it"))}</span>` : ""}${esc(item.slice(found[0].length))}`;
    };
    const risks = (items) => (items?.length ? `<ul data-no-i18n>${items.map((item) => `<li>${tagged(item)}</li>`).join("")}</ul>` : "");
    return `<div class="goal-next-report">
      ${part("What it asks for or proposes next", detail.next_action ? `<p data-no-i18n>${esc(detail.next_action)}</p>` : "")}
      ${part("What is missing or at risk", risks(detail.risks))}
      ${part("How far it got", detail.said ? `<p data-no-i18n>${esc(detail.said)}</p>` : "")}
      ${detail.done?.length ? `<details><summary>${T(detail.asked_role === "SA" ? "What it found" : "What it changed")}</summary>${list(detail.done)}</details>` : ""}
    </div>`;
  }

  // Before accepting a stage: what was done, how it was checked, and what is left to the person.
  function finishedHtml(goal, detail) {
    const done = detail.finished;
    const part = (title, items) => (items?.length
      ? `<h3>${T(title)}</h3><ul data-no-i18n>${items.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>` : "");
    const reviewers = (done.reviewed || []).map((role) => roleLabel(goal, role) || role);
    const checks = [detail.tested ? UI.translate("The tests passed on your computer") : UI.translate("No code test was run"),
      reviewers.length ? UI.translate("Passed review: {roles}").replace("{roles}", reviewers.join(UI.getLocale() === "zh-TW" ? "、" : ", ")) : ""].filter(Boolean);
    return `<div class="goal-next-report goal-next-done">
      ${done.title ? `<p data-no-i18n><strong>${esc(done.title)}</strong></p>` : ""}
      ${part("Delivered (from the approved plan)", done.delivered)}
      ${part("How it was checked", checks)}
      ${part("Yours to judge", done.yours)}
      ${done.unverified?.length ? `<details><summary>${T("Not verified yet")} (${done.unverified.length})</summary><ul data-no-i18n>${done.unverified.map((item) => `<li>${esc(item)}</li>`).join("")}</ul></details>` : ""}
    </div>`;
  }

  // Small cards beside the stage, and on the page of everything put off. Red can be fixed here; orange is
  // the environment's. A card is dragged (or added) into a box, given a way to deal with it, and the whole
  // box is sent at once.
  const solveDrafts = new Map();          // box key -> Map(issue id -> {mode, text}); survives every repaint
  const ANSWER_MAX = 100000;      // infra/config.py LONG_TEXT
  const countText = (length) => `${length} / ${ANSWER_MAX}`;
  // What the box holds, for the main button of a stop: one press sends the person's answer and the box together.
  ctx.boxPicks = (runId) => [...(solveDrafts.get(runId) || [])].map(([id, answer]) => ({
    id, mode: answer.mode, ...(answer.mode === "mine" ? { text: answer.text.trim() } : {}) }));
  ctx.boxClear = (runId) => { solveDrafts.get(runId)?.clear(); };
  const draftOf = (key, items) => {
    if (!solveDrafts.has(key)) solveDrafts.set(key, new Map());
    const draft = solveDrafts.get(key);
    const known = new Set(items.map((item) => item.id));
    for (const id of draft.keys()) if (!known.has(id)) draft.delete(id);
    return draft;
  };
  const ISSUE_STATE = { let_through: "Let through for now", open: "Not fixed yet", passed: "Passed for now",
    waiting: "Waiting to be solved", in_progress: "Being solved", solved: "Solved",
    yours: "Not sent yet", sent: "Sent, being worked on", tried: "Worked on, not checked yet",
    planned: "Written into the new plan, waiting for your approval", send_failed: "The last send did not go through" };
  // How urgent, as a lamp that goes from orange to red: the more lit, the sooner it needs a fix.
  const LAMP_WORDS = { 1: "Can wait", 2: "Should be fixed", 3: "Fix soon", 4: "Stops the work" };
  const lampOf = (item) => {
    if (!item.rated) return `<span class="goal-lamp is-none">${T("Not graded")}</span>`;
    const level = Math.min(4, Math.max(1, Number(item.urgency) || 1));
    const word = UI.translate(LAMP_WORDS[level]);
    return `<span class="goal-lamp" data-lamp="${level}" role="img" aria-label="${esc(UI.translate("Urgency {n} of 4").replace("{n}", level))}: ${esc(word)}">`
      + `${[1, 2, 3, 4].map((n) => `<i${n <= level ? ' class="on"' : ""}></i>`).join("")}<b>${esc(word)}</b></span>`;
  };
  const issueKind = (item) => item.check_id ? "First-use check" : item.role === "person" ? "Your card"
    : item.role === "test_change" ? "Tests were changed after they failed: check they were not made easier"
    : item.kind === "heads_up" ? "Worth a look before you accept: it does not hold the stage"
    : item.environment ? "Does not hold the stage: this computer's problem"
    : item.rated ? "Holds the stage until it is fixed" : "Not sorted yet";
  const progressWords = {
    active: "Working on this now", done: "AI reports fixed · awaiting review",
    pending: "In this batch · waiting for an update", waiting: "Blocked", unconfirmed: "No individual result"
  };
  function batchProgress(items) {
    const batch = items.filter(i => i.progress);
    if (!batch.length) return "";
    const done = batch.filter(i => i.progress === "done").length;
    const active = batch.filter(i => i.progress === "active");
    const label = UI.translate("AI reports {n} of {total} fixed").replace("{n}", done).replace("{total}", batch.length);
    return `<section class="issue-batch" role="status"><strong>${esc(label)}</strong>
      <progress max="${batch.length}" value="${done}" aria-label="${esc(label)}"></progress>
      ${active.map(i => `<p><b>${T(progressWords.active)}</b> <span data-no-i18n>${esc(i.translation || i.text || i.title)}</span></p>`).join("")}
      ${!active.length && batch.some(i => i.progress === "pending") ? T("Waiting for the AI to identify the current item.") : ""}
      <small class="muted">${T("Green means the AI reported a fix. Review confirms resolution.")}</small></section>`;
  }
  const issueHead = (item) => item.progress
    ? `<p class="goal-issue-head"><strong>${item.progress === "done" ? "✓" : "●"} ${T(progressWords[item.progress])}</strong></p>`
    : `<p class="goal-issue-head">${lampOf(item)}
    <span class="goal-issue-kind">${T(issueKind(item))}</span>
    ${item.kind === "heads_up" ? "" : `<span class="${item.state === "send_failed" ? "goal-send-failed" : "muted"}">${T(item.role === "test_change" && item.state === "passed"
      ? "The stage went on; nobody has checked this yet" : ISSUE_STATE[item.state])}</span>`}</p>`;
  const issueClass = (item) => `goal-issue ${item.progress ? "progress-" + item.progress : ""} ${item.environment ? "is-environment" : item.rated ? "is-fix" : "is-unsorted"}${item.rated ? ` lamp-${Math.min(4, Math.max(1, Number(item.urgency) || 1))}` : ""}`;
  // A card written in another language than the project's now comes with its translation; the original is kept under it.
  const issueBody = (goal, item) => `<details><summary><span class="goal-issue-text" data-no-i18n>${esc(item.translation || item.text)}</span></summary>
    ${item.check_id ? `<a href="#/p/${encodeURIComponent(item.project_id)}/tasks/${encodeURIComponent(item.goal_id)}">${T("Screenshots")} · ${esc(item.goal_id)}</a>` : ""}
    ${item.translation ? `<p class="goal-issue-original muted"><strong>${T("The AI's own words")}</strong> <span data-no-i18n>${esc(item.text)}</span></p>` : ""}
    <p class="muted mono" data-no-i18n>${esc(item.goal_title ? `${item.goal_title} · ` : "")}${esc(item.phase_id)} · ${esc(item.role === "host_test" ? UI.translate("Host test") : item.role === "person" ? UI.translate("Written by you") : item.role === "test_change" ? UI.translate("Changed tests") : goal ? roleLabel(goal, item.role) : item.role)}${item.evidence ? ` · ${esc(item.evidence)}` : ""}</p></details>`;

  // The box a person fills, and the cards not in it yet. `more` is whatever else belongs under the send button.
  function boxHtml(goal, key, items, { blocked = "", more = "", guide = false } = {}) {
    const draft = draftOf(key, items);
    const picked = [...draft.keys()].map((id) => items.find((item) => item.id === id));
    const choice = (item) => {
      const answer = draft.get(item.id);
      const radio = (mode, label) => `<label><input type="radio" name="solve-${esc(item.id)}" value="${mode}" data-solve-mode="${esc(item.id)}"${answer.mode === mode ? " checked" : ""}> ${T(label)}</label>`;
      return `<li class="${issueClass(item)}" data-key="solve-${esc(item.id)}">${issueHead(item)}${issueBody(goal, item)}
        <div class="goal-solve-choice">${radio("ai", "Let the AI solve it")}${radio("mine", "Do it my way")}</div>
        ${answer.mode === "mine" ? `<textarea data-solve-text="${esc(item.id)}" rows="6" aria-label="${T("How to solve it")}" placeholder="${T("How to solve it")}">${esc(answer.text)}</textarea>
          <small class="goal-solve-count${answer.text.length > ANSWER_MAX ? " is-over" : ""}" data-count="${esc(item.id)}">${countText(answer.text.length)}</small>` : ""}
        <button type="button" class="btn small quiet" data-solve-remove="${esc(item.id)}">${T("Take it out")}</button></li>`;
    };
    return `<section class="goal-solve" data-solve-drop data-key="solve-box" aria-label="${T("To solve")}">
        <h4>${esc(UI.translate("To solve ({n})").replace("{n}", picked.length))}</h4>
        ${guide ? `<p class="muted goal-solve-guide">${T("These are sent when you press the green button on the left, together with your answer. “Solve these” below sends only the box, without an answer.")}</p>` : ""}
        ${picked.length ? `<ul>${picked.map(choice).join("")}</ul>` : blocked ? "" : `<p class="goal-solve-empty">${T("Drag cards here, or press “Add to the box” on a card.")}</p>`}
        ${blocked && !picked.length ? "" : `<button type="button" class="btn primary" data-solve-send${picked.length && !blocked ? "" : " disabled"}>${esc(UI.translate("Solve these ({n})").replace("{n}", picked.length))}</button>`}
        ${blocked ? `<p class="muted">${T(blocked)}</p>` : ""}${more}
      </section>`;
  }
  function cardsHtml(goal, key, items, extra = () => "", listed = () => true, { sendable = true } = {}) {
    const draft = draftOf(key, items);
    return `<ul class="goal-issue-list">${items.filter((item) => !draft.has(item.id) && listed(item)).map((item) =>
      `<li class="${issueClass(item)}" data-key="issue-${esc(item.id)}"${sendable ? ' draggable="true"' : ""} data-issue="${esc(item.id)}" data-urgency="${esc(item.urgency)}">
        ${issueHead(item)}${issueBody(goal, item)}
        ${sendable ? `<button type="button" class="btn small quiet" data-solve-add="${esc(item.id)}">${T("Add to the box")}</button>` : ""}${extra(item)}</li>`).join("")}</ul>`;
  }
  // Handlers are properties, so binding again after a repaint is harmless.
  function bindBox(root, key, items, redraw, onSend) {
    const draft = draftOf(key, items);
    // What was typed for a send that did not go through comes back with the card.
    const put = (id) => {
      const item = items.find((one) => one.id === id);
      if (!item || draft.has(id)) return;
      const typed = item.state === "send_failed" ? item.last_answer || "" : "";
      draft.set(id, { mode: typed ? "mine" : "ai", text: typed });
      redraw();
    };
    root.querySelectorAll("[data-issue]").forEach((el) => {
      el.ondragstart = (event) => { event.dataTransfer.setData("text/plain", el.dataset.issue); event.dataTransfer.effectAllowed = "move"; };
    });
    const target = root.querySelector("[data-solve-drop]");
    target.ondragover = (event) => { event.preventDefault(); target.classList.add("is-over"); };
    target.ondragleave = (event) => { if (!target.contains(event.relatedTarget)) target.classList.remove("is-over"); };
    target.ondrop = (event) => { event.preventDefault(); target.classList.remove("is-over"); put(event.dataTransfer.getData("text/plain")); };
    root.querySelectorAll("[data-solve-add]").forEach((el) => { el.onclick = () => put(el.dataset.solveAdd); });
    root.querySelectorAll("[data-solve-remove]").forEach((el) => { el.onclick = () => { draft.delete(el.dataset.solveRemove); redraw(); }; });
    root.querySelectorAll("[data-solve-mode]").forEach((el) => {
      el.onchange = () => { draft.get(el.dataset.solveMode).mode = el.value; redraw(); };
    });
    // Nothing typed or pasted is ever cut silently: the count turns red and sending waits.
    root.querySelectorAll("[data-solve-text]").forEach((el) => {
      el.oninput = () => {
        draft.get(el.dataset.solveText).text = el.value;
        const count = root.querySelector(`[data-count="${el.dataset.solveText}"]`);
        if (count) { count.textContent = countText(el.value.length); count.classList.toggle("is-over", el.value.length > ANSWER_MAX); }
      };
    });
    const send = root.querySelector("[data-solve-send]");
    if (!send) return;                 // nothing can be sent now: the box only says why
    send.onclick = async () => {
      const answers = [...draft].map(([id, answer]) => ({ id, mode: answer.mode, ...(answer.mode === "mine" ? { text: answer.text.trim() } : {}) }));
      if (answers.some((answer) => answer.mode === "mine" && !answer.text)) { toast("Write how to solve each card you chose to answer yourself.", true); return; }
      if (answers.some((answer) => (answer.text || "").length > ANSWER_MAX)) { toast("An answer is too long. Keep each within 100000 characters, or save the text to a file in the project and give its path.", true); return; }
      send.disabled = true;
      try { await onSend(answers); draft.clear(); redraw(); } catch (error) { toast(error.message, true); send.disabled = false; }
    };
  }

  // What shows a problem is solved, in the person's words.
  const SOLVED_BY = { review: "The reviewer passed it", sent: "You sent it to be solved and the stage passed",
    task: "A task finished it", chat: "Reported solved in a chat (not verified)" };
  // Solved cards are kept, out of the way: closed until opened.
  function solvedHtml(goal, items) {
    if (!items.length) return "";
    return `<details class="goal-solved" data-key="goal-solved"><summary>${esc(UI.translate("Solved ({n})").replace("{n}", items.length))}</summary>
      <ul class="goal-issue-list">${items.map((item) => `<li class="goal-issue is-solved" data-key="solved-${esc(item.id)}">
        <p class="goal-issue-head"><span class="goal-issue-done">\u2713 ${T("Solved")}</span>
          <span class="muted">${T(SOLVED_BY[item.how] || "Solved")}</span>${item.at ? whenHtml(item.at) : ""}</p>
        ${item.source_goal ? `<a class="mono" href="#/p/${encodeURIComponent(goal.project_id)}/tasks/${encodeURIComponent(item.source_goal)}">${T("Original goal")} ${esc(item.source_goal)}</a>` : ""}
        ${issueBody(goal?.role_settings ? goal : null, item)}
        ${item.note ? `<p class="muted" data-no-i18n>${esc(item.note)}</p>` : ""}
        ${item.solver && goal ? `<p><a href="#/p/${encodeURIComponent(goal.project_id)}/tasks/${encodeURIComponent(item.solver)}">${T("Open the task")} <span class="mono">${esc(item.solver)}</span></a></p>` : ""}</li>`).join("")}</ul></details>`;
  }

  // What the person accepted as it is: out of the way, still readable, and it can be taken back.
  function acceptedHtml(goal, items) {
    if (!items.length) return "";
    return `<details class="goal-solved goal-accepted" data-key="goal-accepted"><summary>${esc(UI.translate("You accepted ({n})").replace("{n}", items.length))}</summary>
      <ul class="goal-issue-list">${items.map((item) => `<li class="goal-issue is-solved" data-key="accepted-${esc(item.id)}">
        <p class="goal-issue-head"><span class="goal-issue-done">\u2713 ${T("Accepted by you")}</span></p>
        ${issueBody(goal, item)}
        <button type="button" class="btn small quiet" data-unaccept-issue="${esc(item.id)}">${T("Take it back")}</button></li>`).join("")}</ul></details>`;
  }

  const addCardHtml = () => `<button type="button" class="btn small goal-add-issue" data-add-issue>＋ ${T("Write a card of my own")}</button>`;

  // Sent and being worked on: shown as such, with nothing to drag or press.
  function inflightHtml(goal, items) {
    if (!items.length) return "";
    return `<section class="goal-inflight" data-key="goal-inflight"><h4><span class="status-dot pending" aria-hidden="true"></span> ${esc(UI.translate("Being worked on now ({n})").replace("{n}", items.length))}</h4>
      ${batchProgress(items)}
      <ul class="goal-issue-list">${items.map((item) => `<li class="${issueClass(item)} is-inflight" data-key="inflight-${esc(item.id)}">
        ${item.progress ? "" : `<p class="goal-inflight-mark">${item.state === "planned" ? "✓" : `<span class="goal-spinner" aria-hidden="true"></span>`} ${T(ISSUE_STATE[item.state])}</p>`}
        ${issueHead(item)}${issueBody(goal, item)}</li>`).join("")}</ul></section>`;
  }
  // Worked on once and waiting for the check: it may be sent again, or deleted when it is the person's own.
  function triedHtml(goal, key, items, extra) {
    const draft = solveDrafts.get(key) || new Map();
    const waiting = items.filter((item) => !draft.has(item.id));
    if (!waiting.length) return "";
    return `<section class="goal-tried" data-key="goal-tried"><h4>${esc(UI.translate("Worked on, waiting to be checked ({n})").replace("{n}", waiting.length))}</h4>
      <ul class="goal-issue-list">${waiting.map((item) => `<li class="${issueClass(item)}" data-key="tried-${esc(item.id)}">${issueHead(item)}${issueBody(goal, item)}
        <button type="button" class="btn small quiet" data-solve-add="${esc(item.id)}">${T("Send it again")}</button>
        ${extra(item)}</li>`).join("")}</ul></section>`;
  }

  const FYI_WORDS = { host: "MemoWagon does this itself after the step: nothing to do", note: "Only a remark: nothing to change",
    env: "This computer lacks something MemoWagon cannot change: it does not hold the stage",
    later: "Noticed while checking a fix: it does not hold the stage" };
  function fyiHtml(items) {
    if (!items.length) return "";
    return `<details class="goal-fyi" data-key="goal-fyi"><summary>${esc(UI.translate("Notes, nothing for you to do ({n})").replace("{n}", items.length))}</summary>
      <ul>${items.map((item) => `<li><span class="muted">${T(FYI_WORDS[item.kind] || FYI_WORDS.env)}</span>
        <span data-no-i18n>${esc(item.translation || item.text)}</span></li>`).join("")}</ul></details>`;
  }

  function issuesHtml(goal, run, sendsBox) {
    const fixes = window.cccExperience.requiredFixes(run.experience);
    const all = run.issues || [];
    const inflight = all.filter((item) => item.state === "sent" || item.state === "planned");
    const tried = all.filter((item) => item.state === "tried");
    // What nobody can fix by working on it (this computer lacks something, MemoWagon does it itself, only a remark)
    // is not a problem to solve: it is listed apart, folded, and never offered for the box.
    const fyi = all.filter((item) => item.environment && !["sent", "planned", "tried"].includes(item.state));
    const issues = all.filter((item) => !item.environment && !["sent", "planned", "tried"].includes(item.state));
    const sendable = issues.concat(tried);
    const accepting = run.reason === "PHASE_AWAITING_ACCEPTANCE";
    const solved = run.resolved || [];
    const accepted = acceptedHtml(goal, run.accepted || []);
    // Keep the card column stable even before the first issue arrives.
    if (!sendable.length && !inflight.length) {
      return `<aside class="goal-issues" aria-labelledby="goal-issues-title">
        <h3 id="goal-issues-title">${fixes ? esc(fixes) : T("Nothing here for you to solve")}</h3>
        ${fyiHtml(fyi)}${addCardHtml()}${accepted}${solvedHtml(goal, solved)}</aside>`;
    }
    // The stage these came from was replaced by a new plan. Urgency, "holds the stage" and "accept" would all
    // be about a stage that no longer exists, so they are only kept to be read.
    if (run.stage_replaced && (run.revision || run.reason === "STAGE_REPLACED")) {
      return `<aside class="goal-issues" aria-labelledby="goal-issues-title">
        <h3 id="goal-issues-title">${fixes ? esc(fixes) : T("Nothing here for you to solve")}</h3>
        ${fyiHtml(fyi)}${addCardHtml()}${accepted}${solvedHtml(goal, solved)}</aside>`;
    }
    const accept = (item) => item.role === "host_test" ? ""
      : item.role === "person" ? `<button type="button" class="btn small quiet" data-remove-issue="${esc(item.id)}">${T("Delete this card")}</button>`
      : `<button type="button" class="btn small quiet" data-accept-issue="${esc(item.id)}">${T("Accept it, no fix needed")}</button>`;
    const has = (name) => run.actions.includes(name);
    const blocked = goal.live_run ? "The Delivery PM is writing a new plan. Send these after it."
      : run.status === "WAITING_USER" && (has("resume") || has("revise")) ? ""
        : ["RUNNING", "VERIFYING", "PAUSED"].includes(run.status) ? "The work is running. You can send these once it stops."
          : run.status === "WAITING_USER" && run.reason === "CHATGPT_HANDOFF" ? "ChatGPT is doing a step now. You can send these once its answer is back."
            : run.status === "WAITING_USER" ? "You can send these the next time the work stops and asks you."
              : "This work has ended. Start a new task to deal with these.";
    const defer = run.can_defer || {};
    const more = (defer.ok && !goal.live_run
      ? `<button type="button" class="btn" data-solve-defer>${esc(UI.translate("Pass the current problems for now ({n})").replace("{n}", defer.count))}</button>`
      : defer.reason ? `<p class="muted">${T(defer.reason)}</p>` : "")
      + `<p><a href="#/backlog/${encodeURIComponent(goal.project_id)}">${T("Problems to be solved later")}</a></p>`;
    return `<aside class="goal-issues" aria-labelledby="goal-issues-title">
      <h3 id="goal-issues-title">${esc(UI.translate(accepting ? "Worth a look before you accept ({n})" : "Open issues ({n})").replace("{n}", issues.length))}</h3>
      <p class="muted">${T(accepting ? "The stage is finished, tested and reviewed: nothing here holds it. Look at these, then accept. To have one of them fixed first, put it in the box and press “Solve these”."
        : "The more lights are lit, the more urgent it is. The green button on the left already works on all of these, most urgent first, so you do not have to sort them. Use the box only to say how one of them should be solved.")}</p>
      ${addCardHtml()}
      ${inflightHtml(goal, inflight)}
      ${sendable.length || !inflight.length ? boxHtml(goal, run.id, sendable, { blocked, more, guide: Boolean(sendsBox) }) : ""}
      ${triedHtml(goal, run.id, tried, accept)}
      ${cardsHtml(goal, run.id, sendable, blocked ? () => "" : accept, (item) => item.state !== "tried", { sendable: !blocked })}
      ${fyiHtml(fyi)}
      ${accepted}${solvedHtml(goal, solved)}</aside>`;
  }

  // Everything put off, from every project, with one box per project: what is picked becomes a new piece of work.
  async function renderBacklog() {
    const gen = getGen();
    layout(loadingView());
    const only = parseRoute().project;      // opened from a project's Tasks page: show that project's problems only
    const fetchItems = async () => (await api("/deferred-issues")).filter((item) => !only || item.project_id === only);
    let items;
    try { items = await fetchItems(); } catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    const key = (project) => `backlog:${project}`;
    const projects = () => [...new Set(items.map((item) => item.project_id))];
    const of = (project, waiting) => items.filter((item) => item.project_id === project && (item.state === "waiting") === waiting);
    const dismiss = (item) => `<button type="button" class="btn small quiet" data-dismiss="${esc(item.id)}">${T("No need to solve")}</button>`;
    const later = (project, items) => items.length ? `<details data-key="doing-${esc(project)}"><summary>${esc(UI.translate("Being solved ({n})").replace("{n}", items.length))}</summary>
      <ul class="goal-issue-list">${items.map((item) => `<li class="${issueClass(item)}">${issueHead(item)}${issueBody(null, item)}
        <p><a href="#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(item.solver)}">${T("Open the task")} <span class="mono">${esc(item.solver)}</span></a></p></li>`).join("")}</ul></details>` : "";
    const html = () => `<div class="title-row"><div><h1>${T("Problems to be solved later")}</h1>
        <div class="sub">${T("What you passed for now is kept here. Drag the ones you want into the box and send them: they become a new task, which you approve before anything runs.")}</div>
        ${only ? `<div class="sub"><span class="mono" data-no-i18n>${esc(only)}</span> · <a href="#/backlog">${T("Show every project")}</a></div>` : ""}</div></div>
      ${items.length ? projects().map((project) => {
        const waiting = of(project, true), done = of(project, false);
        return `<section class="backlog" data-key="backlog-${esc(project)}" data-project="${esc(project)}">
          <h2 data-no-i18n>${esc(project)}</h2>
          ${waiting.length ? `<div class="backlog-columns"><div>${cardsHtml(null, key(project), waiting, dismiss)}</div>${boxHtml(null, key(project), waiting)}</div>`
            : `<p class="muted">${T("Nothing is waiting.")}</p>`}
          ${later(project, done.filter((item) => item.state !== "solved"))}
          ${solvedHtml({ project_id: project }, done.filter((item) => item.state === "solved")
            .map((item) => ({ ...item, how: "chat" in item ? "chat" : "task", at: item.solved_at, note: item.chat || "" })))}
        </section>`;
      }).join("") : `<div class="empty">${T("Nothing has been put off.")}</div>`}`;
    let painted = false;
    const reload = async () => { try { items = await fetchItems(); } catch (err) { toast(err.message, true); } if (!stale(gen)) draw(); };
    const draw = () => {
      if (painted) morphContent(html()); else { layout(html()); painted = true; }
      document.querySelectorAll(".backlog[data-project]").forEach((root) => {
        const project = root.dataset.project;
        const base = `/projects/${encodeURIComponent(project)}/deferred-issues`;
        if (root.querySelector("[data-solve-drop]")) bindBox(root, key(project), of(project, true), draw, async (answers) => {
          const made = await api(`${base}/solve`, { method: "POST", body: { answers } });
          toast("A new task was made. Plan and approve it to start.");
          navTo(`/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(made.goal_id)}`);
        });
        root.querySelectorAll("[data-dismiss]").forEach((el) => {
          el.onclick = () => showModal({
            title: "No need to solve", body: "This card is removed from the list. It stays in the history.", confirmLabel: "Remove",
            onSubmit: async () => { await api(`${base}/dismiss`, { method: "POST", body: { ids: [el.dataset.dismiss] } }); await reload(); },
          });
        });
      });
    };
    draw();
  }

  // Where the run is: which stage, how many are left, and how many tries are left before it stops and waits.
  // Where the stage's own steps stand (analyst, designer, reviewers, developer...), so a long wait shows movement.
  function stepsHtml(run) {
    const steps = run.status === "RUNNING" ? run.current?.steps || [] : [];
    if (steps.length < 2) return "";
    // a role that appears twice (the security review before and after the developer) is told apart by its number
    const total = {};
    steps.forEach((step) => { total[step.name] = (total[step.name] || 0) + 1; });
    const seen = {};
    const named = steps.map((step) => {
      seen[step.name] = (seen[step.name] || 0) + 1;
      return { ...step, label: UI.translate(step.name) + (total[step.name] > 1 ? ` (${seen[step.name]}/${total[step.name]})` : "") };
    });
    const at = named.findIndex((step) => step.state === "now");
    if (at < 0) return `<p class="muted">${T("Waiting for the final checks.")}</p>`;
    const now = named[at];
    const again = run.current?.working && now.rounds > 0 ? ` · ${UI.translate("Run {n}").replace("{n}", now.rounds + 1)}` : "";
    const say = UI.translate(run.current?.handoff ? "Next step {i} of {n}: {name}" : "Step {i} of {n}: {name}").replace("{i}", at + 1).replace("{n}", named.length).replace("{name}", now.label);
    return `<div class="goal-steps" data-key="goal-steps">
      <p class="goal-steps-text"><strong data-no-i18n>${esc(say)}</strong><span class="muted" data-no-i18n>${esc(again)}</span></p>
      <ol class="goal-steps-bar" aria-label="${T("Steps of this stage")}">${named.map((step) =>
        `<li class="is-${step.state}"${step.state === "now" ? ' aria-current="step"' : ""} title="${esc(step.label)}"><i aria-hidden="true"></i><span data-no-i18n>${esc(step.label)}${step.rounds > 1 ? ` ×${step.rounds}` : ""}</span></li>`).join("")}</ol>
    </div>`;
  }

  function progressHtml(run) {
    const stages = (run.phases || []).filter((phase) => phase.state !== "CANCELLED");
    // a withdrawn stage is not counted, so "2 of 2 passed" would read as finished
    if (!stages.length || run.status === "PASSED" || run.stage_replaced) return "";
    const passed = stages.filter((phase) => phase.state === "PASSED").length;
    const nowAt = stages.findIndex((phase) => phase.state !== "PASSED" && phase.state !== "BLOCKED");
    const at = nowAt >= 0 ? nowAt : stages.findIndex((phase) => phase.state !== "PASSED");
    const now = at >= 0 ? stages[at] : null;
    const after = stages.length - passed - (now ? 1 : 0);
    const tries = ["MANUAL_CHECK", "TIME_BUDGET", "DISPATCH_BUDGET"].includes(run.reason) ? null : now?.attempts;
    const used = tries ? Math.max(tries.used, now.state === "READY" ? 0 : 1) : 0;
    const say = now ? UI.translate("Stage {i} of {n}: {title}").replace("{i}", at + 1).replace("{n}", stages.length).replace("{title}", now.title) : "";
    // Done and only waiting for the person: tries used are no news, and "6 of 6" next to "passed" reads as a failure.
    const accepting = run.reason === "PHASE_AWAITING_ACCEPTANCE";
    const rest = accepting ? UI.translate("This stage is done: the tests passed and the reviewers passed it. Only your acceptance is left.")
      : now && tries && !tries.max ? UI.translate("Stage attempts: {used}. Repeated failures pause work.").replace("{used}", used)
      : now && tries
      ? UI.translate("Stage attempts: {used} of {max}. Repeated failures pause work.")
        .replace("{used}", used).replace("{max}", tries.max) : "";
    return `<div class="goal-progress" data-key="goal-progress">
      <ol class="goal-progress-bar" aria-label="${T("Stages")}">${stages.map((phase, index) =>
        `<li class="${phase.state === "PASSED" ? "is-done" : index === at ? "is-now" : "is-todo"}" title="${esc(phase.title)}"${index === at ? ' aria-current="step"' : ""}></li>`).join("")}</ol>
      <p class="goal-progress-text"><strong data-no-i18n>${esc(say)}</strong>
        <span class="muted">${esc(UI.translate("{n} of {m} stages passed").replace("{n}", passed).replace("{m}", stages.length))}${after > 0 ? esc(" · " + UI.translate("{n} more after this one").replace("{n}", after)) : ""}</span></p>
      ${rest ? `<p class="muted goal-progress-tries">${esc(rest)}</p>` : ""}
      ${(run.splits || []).map((item) => `<p class="muted goal-progress-tries">${esc(UI.translate("Stage {id} was split into {pieces}, which is why there are {n} stages now.")
        .replace("{id}", item.phase_id).replace("{pieces}", item.into.join(", ")).replace("{n}", stages.length))}</p>`).join("")}</div>`;
  }

  // How each earlier try of the stage ended, so pasting the same step again does not look like going round in circles.
  function outputAgo(updated) {
    if (!updated) return UI.translate("Nothing printed yet. Some test tools (go test, for one) print only when a whole package is done, so it can stay quiet for a while.");
    const ago = Math.max(0, Math.round((Date.now() - Date.parse(updated)) / 1000));
    return UI.translate("Last output {time} ago.").replace("{time}", ago >= 60
      ? UI.translate("{m} min {s} s").replace("{m}", Math.floor(ago / 60)).replace("{s}", ago % 60) : UI.translate("{s} s").replace("{s}", ago));
  }

  // How far the running project test is, read from what it printed: a bar when the tool says how far (pytest) or the
  // last run says how many there were, the counts, how long ago it last printed, and its last lines.
  function testLiveHtml(live) {
    if (!live) return "";
    const n = (value) => Number(value) || 0;
    const packs = live.packages || {};
    const packsDone = n(packs.passed) + n(packs.failed);
    const tests = n(live.passed) + n(live.failed) + n(live.skipped);
    const before = live.last_counted || {};
    let percent = Number.isInteger(live.percent) ? live.percent : null;
    let about = false;
    if (percent === null && packsDone && n(before.packages)) { percent = Math.min(99, Math.round(packsDone / n(before.packages) * 100)); about = true; }
    else if (percent === null && tests && !packsDone && n(before.tests)) { percent = Math.min(99, Math.round(tests / n(before.tests) * 100)); about = true; }
    const parts = [];
    if (live.runner || live.current) {
      parts.push(`<p class="test-live-count"><strong>${esc(UI.translate("Host verification"))} · ${esc([live.runner, live.current].filter(Boolean).join(" · "))}</strong></p>`);
    }
    if (live.cached) parts.push(`<p class="muted">${esc(UI.translate("Reused results for {n} packages.").replace("{n}", n(live.cached)))}</p>`);
    if (percent !== null) {
      parts.push(`<div class="test-live-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}"><i style="width:${percent}%"></i></div>`
        + `<p class="test-live-count"><strong>${esc(UI.translate(about ? "About {n}% done (compared with the last run)" : "{n}% done").replace("{n}", percent))}</strong></p>`);
    }
    if (packsDone) {
      parts.push(`<p class="test-live-count">${esc(UI.translate("{done} packages finished: {ok} passed, {bad} failed.").replace("{done}", packsDone).replace("{ok}", n(packs.passed)).replace("{bad}", n(packs.failed)))}${n(before.packages) ? " " + esc(UI.translate("The last run had {n}.").replace("{n}", before.packages)) : ""}</p>`);
    }
    if (tests || live.current) {
      parts.push(`<p class="test-live-count">${esc(UI.translate("Tests so far: {ok} passed, {bad} failed").replace("{ok}", n(live.passed)).replace("{bad}", n(live.failed)))}${n(live.skipped) ? esc(UI.translate(", {n} skipped").replace("{n}", live.skipped)) : ""}${UI.getLocale() === "zh-TW" ? "。" : "."}</p>`);
    }
    if ((live.failed_names || []).length) {
      parts.push(`<p class="test-live-count is-bad">${esc(UI.translate("Failing: {names}").replace("{names}", live.failed_names.join(", ")))}</p>`);
    }
    parts.push(`<p class="muted test-live-ago"${live.updated ? ` data-since="${esc(live.updated)}"` : ""}>${esc(outputAgo(live.updated))}</p>`);
    if ((live.lines || []).length) {
      parts.push(`<details class="test-live-lines" data-key="test-live-lines"><summary>${esc(UI.translate("Show the test output (last {n} lines)").replace("{n}", live.lines.length))}</summary>`
        + `<pre class="mono" data-no-i18n>${esc(live.lines.join("\n"))}</pre></details>`);
    }
    return `<div class="test-live">${parts.join("")}</div>`;
  }

  function triesHtml(tries) {
    if (!tries?.length) return "";
    const line = (t) => (t.outcome === "host_test_failed"
      ? (t.failed_count ? UI.translate("Try {n}: {k} tests failed").replace("{k}", t.failed_count) : UI.translate("Try {n}: the tests did not pass"))
      : t.outcome === "review_not_passed" ? UI.translate("Try {n}: the reviewer did not pass it")
      : UI.translate("Try {n}: it did not pass")).replace("{n}", t.number);
    const [before, last] = tries.slice(-2).length === 2 ? tries.slice(-2) : [null, tries[tries.length - 1]];
    const counted = (t) => t?.outcome === "host_test_failed" && t.failed_count > 0;
    const trend = counted(before) && counted(last)
      ? last.failed_count < before.failed_count ? "Fewer tests fail than in the try before: it is moving forward."
        : last.failed_count === before.failed_count ? "As many tests fail as in the try before." : "More tests fail than in the try before."
      : "";
    const names = last.failed || [];
    const still = names.length ? UI.translate("Still failing: {names}").replace("{names}",
      names.slice(0, 3).join(", ") + (last.failed_count > 3 ? ` +${last.failed_count - 3}` : "")) : "";
    return `<div class="goal-next-fact goal-next-tries"><strong>${T("This stage so far")}</strong>
      <ul>${tries.map((t) => `<li data-no-i18n>${esc(line(t))}</li>`).join("")}</ul>
      ${trend ? `<p>${T(trend)}</p>` : ""}${still ? `<p class="muted" data-no-i18n>${esc(still)}</p>` : ""}</div>`;
  }

  // Tie the question to this exact draft. Refreshes preserve typing, a different version never inherits it.
  function designReview(run, goal) {
    return run?.events.find(event => event.kind === "goal_run_revision_requested" && event.detail?.replacement &&
      event.detail?.phase_run_id === run.detail?.phase_run_id && event.detail?.planning_run === goal.last_run?.id)?.detail;
  }

  function designQuestion(goal, draft) {
    const run = goal.goal_run;
    const decision = draft && goal.plan.plan.decisions_needed?.[0];
    const choices = decision ? decision.options.map((option, index) => [String(index), option]) :
      draft ? [["approve", UI.translate("Use this approach and continue")]] :
        [["revise", UI.translate("Find a different way to meet the same requirements")]];
    const custom = UI.translate(draft ? "I want a different approach" : "I know how to fix this within the current plan");
    const question = decision?.question || UI.translate(draft ? "Does this approach work for you?" : "What should the team try next?");
    return `<form class="design-question" data-key="design-${esc(run.detail.phase_run_id)}-${esc(goal.plan.version)}" data-morph-skip>
      <fieldset><legend data-no-i18n>${esc(question)}</legend>
      ${choices.map(([key, label], i) => `<label><input type="radio" name="choice" value="${key}"${i ? "" : " checked"}>
        <span data-no-i18n>${esc(label)}</span>${!i && !decision ? `<small>${T("Recommended")}</small>` : ""}</label>`).join("")}
      <label><input type="radio" name="choice" value="custom"${choices.length ? "" : " checked"}><span>${esc(custom)}</span></label>
      <textarea name="answer" rows="2" aria-label="${T("Your answer")}" placeholder="${T("Or type your own answer here")}"></textarea>
      </fieldset><button class="btn primary" type="submit">${T("Continue")}</button></form>`;
  }

  function nextHtml(goal, runs, busy) {
    const run = goal.goal_run;
    if (!run || goal.state === "CANCELLED") return "";
    const disabled = busy ? " disabled" : "";
    const via = (selector) => `data-next-click='${selector}'`;
    const rev = run.revision;
    const design = designReview(run, goal);
    let question = "";
    const live = Boolean(goal.live_run);
    const approved = Boolean(rev && goal.approved_version === rev.version);
    const asked = run.events.some((event) => event.kind === "goal_run_revision_requested");
    const last = goal.last_run;
    const failedPlan = asked && !rev && !live && last?.status === "FAILED";
    const has = (name) => run.actions.includes(name);
    const button = (label, attrs, primary) =>
      `<button class="btn ${primary ? "primary" : "quiet"}" type="button" ${attrs}${disabled}>${T(label)}</button>`;
    let tone = "accent", title, text = "", buttons = [], steps = null, extra = "", lead = "", since = null;
    let shown = 0;   // when set, only this many buttons stay on the card; the rest go under "Other ways"
    let explain = false;   // say under the buttons what each of them will do
    const problemText = (item) => UI.translate(item.code === "REUSED_ID"
      ? "Phase {phase} already ran and cannot run again, but the new plan still uses that name."
      : "Phase {phase} already passed, but the new plan changed it.").replace("{phase}", item.phase);
    const xp = run.experience;
    const fixes = window.cccExperience.requiredFixes(xp);
    if (fixes && !live && !rev && (has("accept") || run.status === "PASSED")) {
      title = fixes;
      tone = "attention";
      if (xp.solver) {
        buttons = [button("Open the correction task",via(".xp .xp-next [data-xp=solver]"),true)];
      } else if (xp.expired || xp.dismissed) {
        buttons = [button("Run first-use check again",via(".xp [data-xp=retry]"),true)];
      } else if (!xp.documents && xp.repair_reason === "readonly") {
        buttons = [button("Allow corrections",via(".xp .xp-next [data-xp=repair]"),true)];
      } else {
        buttons = [button("Create correction task",via(".xp .xp-next [data-xp=solve]"),true)];
        text = "Bring the issues and screenshots into a new task. You can review the plan first.";
      }
      if (has("accept")) buttons.push(button("Review and accept the result",via('[data-grun-act="accept"]'),false));
      shown = 1;
    } else if (live && (run.status === "WAITING_USER" || run.status === "PAUSED")) {
      tone = "working"; title = "The Delivery PM is writing a new plan";
      text = design ? "The design could not pass review. Checking it against your request and keeping completed stages."
        : run.split?.asked
        ? UI.translate("Stage {id} was still not done, so it is being split into small stages, one thing each. Nothing for you to do.").replace("{id}", run.split.phase_id)
        : "Nothing for you to do. This page updates by itself.";
      since = goal.live_run.started || goal.live_run.created;
      buttons = [button("Stop planning", 'id="goal-stop-plan"', false)];
      steps = 0;
    } else if (run.status === "VERIFYING" && run.security?.state === "running") {
      tone = run.security.manual ? "attention" : "working";
      title = "Security review";
      text = run.security.manual ? "You selected ChatGPT for security. Ask it to review {task}."
        : run.verifications.at(-1)?.status === "FAILED"
        ? "The project tests failed. A read-only security review is running. It cannot override the test results."
        : "Both development and verification are complete. The security review continues automatically.";
      lead = `<p>${esc(UI.translate(text).replace("{task}", goal.id + "-SECURITY"))}</p>`;
      buttons = [];
    } else if (run.status === "RUNNING" || run.status === "VERIFYING") {
      tone = "working";
      title = run.status === "VERIFYING" ? "Testing the whole project" : "Working on your goal";
      text = "Nothing for you to do. This page updates by itself.";
      const workingTask = (run.phases || []).find((phase) => phase.working && phase.task_id)?.task_id;
      const nowPhase = (runs || []).find((item) => item.id === run.current?.phase_run_id);
      const nowEntry = (run.phases || []).find((phase) => phase.phase_run_id === run.current?.phase_run_id);
      lead = `<p class="run-status-message">${goalRunUi.headline(run, runs || [])}</p><p class="muted">${T(text)}</p>${nowPhase?.host_test_running ? testLiveHtml(nowPhase.host_test_live) : ""}${triesHtml(nowEntry?.tries)}${workingTask ? window.cccAlive.html(goal.project_id, workingTask, UI, esc) : ""}`;
      // While the project test runs, the clock shows how long the test itself has been going.
      since = (nowPhase?.host_test_running && nowPhase.host_test_started) || run.current?.working?.created || run.verifications.at(-1)?.started || run.updated;
      if (run.status === "VERIFYING") {
        const test = run.final_test;
        title = test?.host_test_stage === "testing" ? "The test program is running"
          : test?.host_test_stage === "installing" ? "Preparing test dependencies" : "Checking the result";
        const message = test ? "All stages passed. The project tests are separate. No action is needed."
          : "Checking the final evidence. This page updates automatically.";
        lead = `<p role="status">${T(message)}</p>${test ? testLiveHtml(test.host_test_live || {}) : ""}`;
        since = test?.host_test_started || since;
      }
      if (run.stalled) {
        // It is not working, whatever its status says: no process is on it. Say that, and offer the way on.
        tone = "stuck"; title = "Nothing is running right now"; since = null;
        lead = `<p role="status">${goalRunUi.headline(run, runs || [])}</p><p class="muted">${T("Checking status uses no tokens. Continuing may start the next AI step.")}</p>`;
      }
      buttons = run.stalled
        ? [button("Check status only", via('[data-grun-act="check-status"]'), true),
           button("Continue from saved progress", via('[data-grun-act="recover"]'), false)]
        : has("pause") ? [button("Pause", via('[data-grun-act="pause"]'), false)] : [];
    } else if (run.status === "WAITING_USER") {
      tone = "attention";
      // What the Delivery PM answered with the new plan: often the very thing that was asked.
      const pmSaid = rev && goal.plan?.version === rev.version && goal.plan.message
        ? `<p class="goal-next-fact">${T("What the Delivery PM says")}</p><p class="goal-next-said" data-no-i18n>${esc(goal.plan.message)}</p>` : "";
      // First of all, because asking for a new plan ends the stage that was open: the stop recorded
      // before it (an acceptance, a question) can no longer be acted on.
      if (!rev && run.reason === "MANUAL_CHECK" && run.detail.manual) {
        const check = run.detail.manual;
        title = "Waiting for your test results";
        text = "No AI will run while you check. Waiting uses no time or tokens.";
        const device = check.targets.length
          ? UI.translate("This computer runs {host}. Check on {target}.").replace("{host}", check.host).replace("{target}", check.targets.join(" / "))
          : UI.translate("This computer runs {host}.").replace("{host}", check.host);
        extra = `<p class="goal-next-fact"><strong>${esc(device)}</strong></p>
          <ul class="goal-next-list">${check.checks.map(item => `<li data-no-i18n>${esc(item)}</li>`).join("")}</ul>
          <details><summary>${T("How to check and what to record")}</summary><p data-no-i18n>${esc(check.instructions)}</p>
          <ul>${check.outputs.map(item => `<li data-no-i18n>${esc(item)}</li>`).join("")}</ul></details>
          ${run.budget.minutes.left <= 0 ? `<p class="muted">${T("You can record results now. Final checks will wait for more time.")}</p>` : ""}`;
        buttons = [button("Record successful checks", via('[data-phase-act="accept"]'), true)];
      } else if (!rev && has("accept")) {
        const unseen = run.detail?.problems?.some(p => p.code === "VISUAL_UNVERIFIED");
        title = unseen ? "Visual review is incomplete" : "Your decision is needed";
        text = unseen ? "Run the first-use check again to verify the rendered pages."
          : run.detail?.exception ? "The listed test failures were accepted as exceptions. Confirm the remaining checks."
          : "Everything the computer can check has passed. Some criteria only you can judge.";
        buttons = [button(run.detail?.exception ? "Review remaining checks" : "Review and accept the result", via('[data-grun-act="accept"]'), true)];
        shown = 1;
      } else if (!rev && run.reason === "TIME_BUDGET") {
        title = "Time is up. Progress saved.";
        text = "Continue from this point when ready. Completed stages will not run again.";
        extra = `<p class="goal-next-fact">${esc(UI.translate("Used {used} of {max} minutes across all stages.")
          .replace("{used}", run.budget.minutes.used).replace("{max}", run.budget.minutes.max))}</p>`;
        buttons = [button("Continue without a time limit", 'id="goal-unlimit-time"', true),
          button("Add 30 minutes and continue", 'id="goal-extend-time"')];
      } else if (rev && rev.problems.length) {
        title = "The new plan cannot continue this run";
        extra = `<ul class="goal-next-list">${rev.problems.map((item) => `<li>${esc(problemText(item))}</li>`).join("")}</ul>${pmSaid}`;
        text = "Ask the Delivery PM again. Or stop the whole goal: then you can continue with only the stages that are left, from the plan you approved.";
        buttons = [button("Ask the Delivery PM again", via('[data-grun-act="revise"]'), true),
          button("Stop the whole goal", via('[data-grun-act="cancel"]'), false)];
        steps = 0;
      } else if (rev && approved) {
        title = "The new plan is approved. It is not running yet";
        text = "Press the button to continue. Phases that already passed are not run again.";
        buttons = [button("Resume the run", via('[data-grun-act="resume"]'), true),
          button("Keep discussing the plan", via('[data-grun-act="revise"]'), false)];
        steps = 2;
      } else if (rev && design && goal.plan.plan.phases.some(item => item.id === design.replacement)) {
        const stage = goal.plan.plan.phases.find(item => item.id === design.replacement);
        title = "A new approach is ready";
        text = "Completed stages and acceptance checks stay the same. You can review the change before work continues.";
        extra = `<p class="goal-next-fact" data-no-i18n><strong>${esc(stage.title)}</strong></p>
          <details><summary>${T("What will change")}</summary><p data-no-i18n>${esc(stage.scope)}</p>
            <ul>${stage.outputs.map(output => `<li data-no-i18n>${esc(output)}</li>`).join("")}</ul></details>
          <details><summary>${T("Checks kept from the approved plan")}</summary>
            <ul>${stage.acceptance.map(check => `<li data-no-i18n>${esc(check.id)} · ${esc(check.statement)}</li>`).join("")}</ul></details>
          ${pmSaid ? `<details><summary>${T("Planner notes (only the changes listed above apply)")}</summary>${pmSaid}</details>` : ""}`;
        question = designQuestion(goal, true);
        buttons = [button("View plan", 'id="goal-revision-view"', false)];
      } else if (rev) {
        title = UI.translate("Not finished yet: a new plan (version {version}) is ready").replace("{version}", rev.version);
        const split = run.split?.asked;
        text = split
          ? UI.translate("The AI stopped before finishing stage {id}, even after being sent on again, so it was split into small stages. What is written stays; none of it has been tested yet. Approve this plan and the work carries on.").replace("{id}", run.split.phase_id)
          : "Read it, then approve exactly that version.";
        const planned = goal.plan?.plan?.phases || [];
        const before = run.phases || [];      // the stage being split counts too: it ended, it was not removed
        const known = new Set((run.phases || []).map((phase) => phase.id));
        const added = planned.filter((phase) => !known.has(phase.id)).length;
        if (split && planned.length && added) {
          text = UI.translate(text) + " " + UI.translate("Stage {id} becomes {k} stages, so the goal goes from {m} to {n} stages.")
            .replace("{id}", run.split.phase_id).replace("{k}", added).replace("{m}", before.length).replace("{n}", planned.length);
        }
        const unfinished = run.stage_replaced ? (run.issues || []).filter((item) => !item.environment) : [];
        extra = `${unfinished.length ? `<p class="goal-next-fact">${T("Why it is not finished")}</p><ul class="goal-next-list" data-no-i18n>${unfinished.map((item) => `<li>${esc(item.translation || item.text)}</li>`).join("")}</ul>` : ""}${planned.length ? `<p class="goal-next-fact">${T("What will be done")}</p><ul class="goal-next-list" data-no-i18n>${planned.map((phase) => `<li><strong>${esc(phase.id)}</strong> ${esc(phase.title)}</li>`).join("")}</ul>` : ""}${pmSaid ? `<details data-key="goal-next-pm"><summary>${T("What the Delivery PM says")}</summary>${pmSaid}</details>` : ""}`;
        buttons = [button("View plan", 'id="goal-revision-view"', false),
          button("Keep discussing the plan", via('[data-grun-act="revise"]'), false),
          `<button class="btn primary" id="goal-approve" type="button"${disabled}>${T(split ? "Approve and continue" : "Approve this plan")}</button>`];
        steps = split ? null : 1;
      } else if (failedPlan && design && sendBackRole(goal, runs)) {
        title = "The Delivery PM could not write a new plan";
        text = "Your original stage is still available. You can try a different approach or add your own instructions.";
        extra = `<p role="alert">${T(FAILURE[last.failure_kind] || FAILURE.ERROR)} ${esc(UI.error(last.error || ""))}</p>`;
        question = designQuestion(goal, false);
      } else if (failedPlan) {
        title = "The Delivery PM could not write a new plan";
        extra = `<p class="goal-inline-error" role="alert">${T(FAILURE[last.failure_kind] || FAILURE.ERROR)} ${last.error ? esc(UI.error(last.error)) : ""}</p>`;
        // cards that went into that plan: what the person wrote for them is kept and goes again as it was
        const unsent = (run.issues || []).filter((item) => item.state === "send_failed");
        if (unsent.length) extra += `<p><strong>${esc(UI.translate("Nothing was done. What you wrote for your cards ({n}) is kept: send it again as it was.").replace("{n}", unsent.length))}</strong></p>
          ${unsent.filter((item) => item.last_answer).map((item) => `<details><summary>${T("What you wrote")}</summary><p class="goal-kept-answer" data-no-i18n>${esc(item.last_answer)}</p></details>`).join("")}`;
        buttons = [...(unsent.length ? [button("Send it again as it was", "data-resend-cards", true)] : []),
          button("Ask the Delivery PM again", via('[data-grun-act="revise"]'), !unsent.length)];
        steps = 0;
      } else if (run.reason === "STAGE_REPLACED") {
        title = "The old stage was withdrawn and there is no new plan yet";
        text = "Nothing is running. Ask the Delivery PM for a plan, or stop the whole goal.";
        buttons = [button("Ask the Delivery PM again", via('[data-grun-act="revise"]'), true),
          button("Stop the whole goal", via('[data-grun-act="cancel"]'), false)];
        steps = 0;
      } else if (run.detail?.bad_model) {
        const { tool, model } = run.detail.bad_model, name = TOOLS[tool];
        const saved = Boolean(run.detail.tools_changed);
        title = UI.translate("{tool} cannot use the model {model}").replace("{tool}", name).replace("{model}", model);
        text = UI.translate("A step did not run. Usually the {tool} on this computer is too old for this model, or your account does not have it. Nothing is wrong with your request or your code.").replace("{tool}", name);
        extra = `<p class="muted">${T("Choose another model for the role, then run the step again. Files already changed stay as they are.")}</p>${tool === "codex" ? `<p class="muted">${T("To keep this model, update Codex first. If it was installed with npm:")} <code data-no-i18n>npm install -g @openai/codex@latest</code></p>` : ""}`;
        buttons = [...(has("switch_tools") ? [button("Change AI tool", via('[data-grun-act="switch-tools"]'), !saved)] : []),
          button(saved ? "Try again with the new settings" : "Do the step again", via('[data-grun-act="resume"]'), saved)];
        shown = 2;
      } else if (run.detail?.sign_in) {
        // The step did not run because the tool's sign-in is gone. Nothing was judged and nothing is lost.
        const tool = run.detail.sign_in, name = window.cccSignIn.name(tool);
        title = UI.translate("{tool} needs you to sign in again").replace("{tool}", name);
        text = UI.translate("A step did not run because {tool} could not sign in. Nothing is wrong with your request or your code.").replace("{tool}", name);
        extra = `<p class="muted">${T("Only the step that did not run is done again. Files already changed stay as they are.")}</p>${window.cccSignIn.box(tool, UI, esc)}`;
        buttons = [
          window.cccSignIn.only(tool, "out", `<a class="btn primary" href="#/settings/cli">${esc(UI.translate("Go to sign in"))}</a>`),
          window.cccSignIn.only(tool, "in", button("Do the step again", via('[data-grun-act="resume"]'), true)),
        ];
        shown = 2;
      } else if (run.reason === "PHASE_CHECKPOINT") {
        const d = run.detail || {};
        title = UI.translate("Stage “{title}” is done").replace("{title}", d.phase_title || d.phase_id);
        text = "Look at what it produced, then continue. The tests passed on your computer.";
        const files = [...(d.created || []), ...(d.changed || [])];
        extra = `${files.length ? `<details class="goal-next-files"><summary>${esc(UI.translate("{n} files written or changed").replace("{n}", files.length))}</summary>
          <ul class="mono">${files.slice(0, 20).map((file) => `<li>${esc(file)}</li>`).join("")}</ul></details>` : ""}
          ${d.next?.length ? `<p class="muted">${T("Next stage")}: <span class="mono">${esc(d.next.join(", "))}</span></p>` : ""}`;
        buttons = [button("Looks good, continue", via('[data-grun-act="resume"]'), true),
          button("Stop here", via('[data-grun-act="cancel"]'), false)];
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.handoff) {
        title = "The report is saved. Handoff stopped.";
        text = "Continue with the saved report. This does not ask the previous role to redo its work.";
        if (run.detail.next_action) extra = `<p data-no-i18n>${esc(run.detail.next_action)}</p>`;
        buttons = has("resume") ? [button("Continue from saved progress", via('[data-grun-act="resume"]'), true)] : [];
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.phase_reason === "TASK_NEEDS_DECISION" && run.detail.unfinished) {
        // It asked nothing, it just has not finished: say that, not "something it cannot decide".
        const role = roleLabel(goal, run.detail.asked_role);
        title = UI.translate("{role} has not finished yet").replace("{role}", role);
        // Sent on by itself and still not done: the same round again would only repeat.
        const stuck = run.detail.auto > 0 && has("revise");
        const small = run.detail.can_split !== false;
        text = stuck && !small
          ? "This is already a small piece of a split stage, so MemoWagon does not split it again by itself."
          : "It asked you nothing: part of the work is still unwritten. This is not a test or a review failing.";
        const again = run.detail.auto ? ["MemoWagon already sent it on by itself {n} times and it is still not done.", run.detail.auto]
          : run.detail.times > 1 ? ["It has reported this {n} times in a row.", run.detail.times] : null;
        extra = `<p class="goal-inline-error" role="alert"><strong>${T("This stage is not done. What it was meant to fix is not fixed.")}</strong></p>`
          + (again ? `<p class="goal-next-fact">${esc(UI.translate(again[0]).replace("{n}", again[1]))}</p>` : "")
          + (run.split?.error ? `<p class="goal-inline-error" role="alert">${T("The stage could not be split by itself.")} <span data-no-i18n>${esc(run.split.error)}</span></p>` : "")
          + (stuck && small ? `<p class="goal-next-fact">${esc(UI.translate("Splitting replaces stage {id} with 2 to 5 smaller stages, so the goal will have more stages than now. You see the new plan and approve it before anything runs.").replace("{id}", run.detail.phase_id || ""))}</p>` : "")
          + flaggedHtml(run.detail);
        explain = true;
        const asIs = (primary) => button("Skip what is not done, test the rest", via('[data-grun-act="take-as-is"]'), primary);
        const answer = `<button class="btn quiet" type="button" ${via('[data-grun-act="resume"]')}${disabled}>${esc(UI.translate("Answer {role}").replace("{role}", role))}</button>`;
        // The green button is always one that gets the work done, never one that leaves part of it out.
        buttons = !stuck ? [button("Let it keep writing", 'data-next-assume', true), asIs(false), answer]
          : [button(small ? "Split into smaller stages" : "Split it again", via('[data-grun-act="revise"]'), small),
            ...(has("switch_tools") ? [button("Change AI tool", via('[data-grun-act="switch-tools"]'), !small)] : []),
            asIs(false), answer];
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.phase_reason === "TASK_NEEDS_DECISION" && run.detail.asked_role) {
        const role = roleLabel(goal, run.detail.asked_role);
        title = UI.translate("{role} flagged something it could not settle").replace("{role}", role);
        text = "Answer it, or let it carry on with its own assumptions. Either way the same stage continues.";
        extra = flaggedHtml(run.detail);
        explain = true;
        buttons = [
          `<button class="btn primary" type="button" ${via('[data-grun-act="resume"]')}${disabled}>${esc(UI.translate("Answer {role}").replace("{role}", role))}</button>`,
          button("Let it use its own assumptions", 'data-next-assume', false),
        ];
        // A developer that keeps saying "not done" would be asked again and again: this is the way out.
        if (["RD", "SD/RD"].includes(run.detail.asked_role)) {
          buttons.push(button("Skip what is not done, test the rest", via('[data-grun-act="take-as-is"]'), false));
        }
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.phase_reason === "PLAN_REVIEW_NEEDED" && run.detail.asked_role) {
        const role = roleLabel(goal, run.detail.asked_role);
        title = UI.translate("{role} has questions before it can plan").replace("{role}", role);
        text = "Answer what you can, or go on without answering: what has no approved answer stays blocked.";
        extra = flaggedHtml(run.detail);
        buttons = [
          `<button class="btn primary" type="button" ${via('[data-grun-act="resume"]')}${disabled}>${esc(UI.translate("Answer {role}").replace("{role}", role))}</button>`,
          button("Go on without answering", via('[data-grun-act="take-as-is"]'), false),
        ];
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.phase_reason === "COMMENT_REVIEW_NEEDED") {
        const files = run.detail.files || [];
        title = "The developer finished, but a person has to look at some files";
        const gone = run.detail.removed || [];
        text = gone.length
          ? "Some comments that were there are gone. Look before it goes on. Nothing failed."
          : "MemoWagon checks that comments were kept in Python and Go files. Changes to other existing files wait for you. Nothing failed.";
        const tried = (run.issues || []).some((item) => item.role === "person" && item.state === "tried");
        const left = run.detail?.left || [];
        extra = `${tried ? `<p><strong>${T("Your card was worked on, but not checked yet: after you press continue, the reviewer checks it.")}</strong></p>` : ""}
          ${run.detail?.said ? `<p class="goal-next-fact">${T("What the developer says it just did")}</p><p data-no-i18n>${esc(run.detail.said)}</p>` : ""}
          ${left.length ? `<details><summary>${esc(UI.translate("What it says is left or at risk ({n})").replace("{n}", left.length))}</summary><ul class="goal-next-list" data-no-i18n>${left.map((item) => `<li>${esc(item)}</li>`).join("")}</ul></details>` : ""}
          <p class="goal-next-fact">${T("Files waiting for you")}</p>
          ${files.length ? `<ul class="goal-next-list mono" data-no-i18n>${files.map((file) => `<li>${esc(file)}</li>`).join("")}</ul>` : ""}
          ${gone.length ? `<p class="goal-next-fact">${T("Comments that are gone")}</p><ul class="goal-next-list" data-no-i18n>${gone.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>` : ""}
          <p class="muted">${T("Look at the change in your project. If it is right, accept it: the developer's result is kept, the phase goes on, and these files are not asked about again until they change. If it is wrong, restore the file (git checkout -- file) and redo the step.")}</p>`;
        buttons = [button("I looked at the files: continue", via('[data-grun-act="accept-files"]'), true),
          button("Write this step again (uses more AI time)", `${via('[data-grun-act="resume"]')} data-redo`, false),
          button("Stop here", via('[data-grun-act="cancel"]'), false)];
        shown = 1;
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.platform_unavailable) {
        title = "This check needs another operating system";
        text = "The check did not pass. Your work is saved. Retry only when the target environment is available.";
        buttons = [button("Retry verification", via('[data-grun-act="resume"]'), false)];
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.tool_blocked) {
        title = "Required tool check failed";
        text = run.detail.tool_blocked === "missing" ? "Required developer tools are unavailable. Check the provider and Skill text."
          : "Required MCP call not confirmed. Check the tool before retrying.";
        buttons = [button("Retry the developer step", via('[data-grun-act="resume"]'), false)];
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.phase_reason === "NO_PROGRESS") {
        title = "Automatic repairs stopped";
        if (run.detail.failing_lines?.length) extra = `<pre class="goal-next-said mono" data-no-i18n>${esc(run.detail.failing_lines.join("\n"))}</pre>`;
        if (run.detail.objections?.length) {
          extra += `<p class="goal-next-fact">${T("What the reviewer objected to")}</p><ul class="goal-next-list">${run.detail.objections.map((item) => `<li data-no-i18n>${esc(item)}</li>`).join("")}</ul>`;
        }
        text = "The same problem remains. Your changes are saved. No more AI calls will run automatically.";
        buttons = [button("Let the team fix it", 'data-next-assume', true),
          button("Add my own instruction", via('[data-grun-act="resume"]'), false)];
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.phase_reason === "ATTEMPTS_EXHAUSTED") {
        const d = run.detail;
        title = UI.translate("This stage tried {n} times and has not passed").replace("{n}", d.tries || "?");
        text = "Nothing is lost and nothing more runs by itself. Press the green button to let the team try again with a fresh set of tries; you do not need to type anything.";
        extra = `${d.failing_lines?.length ? `<pre class="goal-next-said mono" data-no-i18n>${esc(d.failing_lines.join("\n"))}</pre>` : ""}
          ${d.objections?.length ? `<p class="goal-next-fact">${T("What the reviewer objected to")}</p><ul class="goal-next-list" data-no-i18n>${d.objections.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>` : ""}
          ${d.said || d.next_action || d.risks?.length ? flaggedHtml(d) : ""}`;
        buttons = [button("Let it try again", 'data-next-assume', true),
          button("Tell it what to do", via('[data-grun-act="resume"]'), false),
          button("Ask for a new plan", via('[data-grun-act="revise"]'), false)];
        shown = 2;
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.phase_reason === "PM_NEEDS_HUMAN") {
        const d = run.detail;
        title = "The tests could not pass, and the Delivery PM found no safe fix";
        text = "Press the green button. You do not need to type anything: the team decides whether the code or the test is wrong and fixes it. If you already changed files yourself, the test is run first and a pass goes straight on.";
        extra = `${d.test_command?.length ? `<p class="goal-next-fact">${T("Test command")}: <code class="mono">${esc(d.test_command.join(" "))}</code></p>` : ""}
          ${d.failing_lines?.length ? `<pre class="goal-next-said mono" data-no-i18n>${esc(d.failing_lines.join("\n"))}</pre>` : ""}
          ${d.why ? `<p class="goal-next-fact" data-no-i18n>${esc(d.why)}</p>` : ""}`;
        buttons = [
          button("Let the team fix it", "data-next-fix", true),
          button("Tell the team what to do", via('[data-grun-act="resume"]'), false),
          button("Ask for a new plan", via('[data-grun-act="revise"]'), false),
        ];
        shown = 2;
      } else if (run.reason === "PHASE_AWAITING_ACCEPTANCE") {
        const d = run.detail || {};
        title = "A stage is done and waits for your confirmation";
        text = d.tested
          ? "The tests passed on your computer and its reviewers passed it. Some criteria only you can judge."
          : "Its reviewers passed it. No code test was run for this stage, so you decide whether it is good enough.";
        extra = d.finished ? finishedHtml(goal, d)
          : d.criteria?.length ? `<p class="muted">${T("You decide")}: <span class="mono">${esc(d.criteria.join(", "))}</span></p>` : "";
        buttons = [button("Review and accept", via('[data-phase-act="accept"]'), true),
          button("Ask the Delivery PM for a revised plan", via('[data-grun-act="revise"]'), false)];
      } else if (run.reason === "PHASE_NEEDS_PERSON" && TOOL_STOPS.includes(run.detail?.phase_reason)) {
        // The work was not judged here: an AI tool failed. Pressing the team's button again would loop.
        const d = run.detail;
        const pm = d.phase_reason.startsWith("PM_");
        title = d.phase_reason === "PM_QUOTA" ? "The Delivery PM's tool has no usage left"
          : pm ? "The Delivery PM could not run"
          : d.phase_reason === "QUOTA_EXHAUSTED" ? "An AI tool has no usage left" : "An AI tool could not do its step";
        text = pm
          ? "The Delivery PM has to read the result before the team can go on, and its tool failed. A common reason is that its usage ran out. Change its tool, or wait and try again. Nothing is lost."
          : "A step did not run because its tool failed. A common reason is that its usage ran out. Change the tool, or wait and try again. Nothing is lost.";
        const names = { codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)", chatgpt: "ChatGPT" };
        extra = (pm && run.pm_tool?.provider ? `<p class="goal-next-fact">${esc(UI.translate("The Delivery PM now uses {tool}.").replace("{tool}", names[run.pm_tool.provider] || run.pm_tool.provider))}</p>` : "")
          + (d.error ? `<p class="muted mono" data-no-i18n>${esc(d.error)}</p>` : "");
        const saved = d.tools_changed || !has("switch_tools");
        buttons = [...(has("switch_tools") ? [button("Change AI tool", via('[data-grun-act="switch-tools"]'), !saved)] : []),
          button(d.tools_changed ? "Try again with the new settings" : "Try again without changing", via('[data-grun-act="resume"]'), saved)];
      } else if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.gate) {
        const gate = run.detail.gate;
        const reviewer = roleLabel(goal, gate.role) || gate.role;
        title = UI.translate("{role} asked for changes").replace("{role}", reviewer);
        text = "The reviewer did not pass the work. Press the button and the team fixes it: the Delivery PM reads the findings and the writer redoes the work.";
        extra = gate.findings?.length ? `<ul class="goal-next-list" data-no-i18n>${gate.findings.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>` : "";
        buttons = [button("Let the team fix it", 'data-next-assume', true),
          button("Add my own instruction", via('[data-grun-act="resume"]'), false),
          button("Ask for a new plan", via('[data-grun-act="revise"]'), false)];
      } else if (run.reason === "CHATGPT_HANDOFF") {
        const h = run.chatgpt_handoff;
        const team = (h && goal.role_settings.phase_teams?.[h.phase_id]) || [];
        const phaseRun = h ? (runs || []).find((item) => item.id === run.phases.find((p) => p.id === h.phase_id)?.phase_run_id) : null;
        const exec = phaseRun?.executions?.find((item) => item.id === h.execution_id);
        const found = team.findIndex((member) => member.id === h?.role);
        const at = Number.isInteger(exec?.flow_step) ? exec.flow_step : found;
        const providerOf = (member) => selectedTool(goal.role_settings.roles[member.id]) || member.provider;
        const mine = team[at] ? roleName(team[at]) : h?.role;
        title = mine ? UI.translate("Your turn: ChatGPT does the {role} step").replace("{role}", mine) : "Your turn: continue this step in ChatGPT";
        text = "Copy the prompt, paste it into ChatGPT, and this page carries on by itself when ChatGPT answers.";
        if (team.length && at >= 0) {
          steps = at;
          extra = `<ol class="goal-next-steps goal-next-team" aria-label="${T("This stage's team")}">${team.map((member, index) => {
            const state = index < at ? "is-done" : index === at ? "is-now" : "is-todo";
            const label = index < at ? "Finished" : index === at ? "Current step" : "To do";
            return `<li class="${state}"${index === at ? ' aria-current="step"' : ""}><span class="team-mark" aria-hidden="true">${index < at ? "\u2713" : index + 1}</span>`
              + `<span class="team-name" data-no-i18n>${esc(roleName(member))}</span>`
              + `${providerOf(member) === "chatgpt" ? '<small class="team-via" data-no-i18n>ChatGPT</small>' : ""}`
              + `<small class="team-state">${T(label)}</small></li>`;
          }).join("")}</ol>`;
          steps = null;       // the list above is the whole stepper
        }
        extra += triesHtml(h?.tries);
        // Say why there is pasting at all, and what ends it.
        const tools = ["codex", "claude", "gemini"].filter((name) => goal.role_settings.tools?.[name]);
        extra += `<p class="goal-next-fact">${T("Why you have to paste: MemoWagon cannot send messages into a ChatGPT conversation, so every ChatGPT role needs its own copy and paste. Fully automatic runs need those roles played by Codex, Claude Code or Gemini CLI on this computer.")}</p>`;
        if (!tools.length) extra += `<p class="muted">${T("No native CLI was found on this computer. Install one on the Settings page to run automatically.")}</p>`;
        const switches = [...tools.map((name) => [name, name === "gemini" ? "Full auto with Gemini CLI" : name === "codex" ? "Full auto with Codex" : "Full auto with Claude Code"]),
          ...(tools.length > 1 ? [["mixed", "Choose a CLI for each role"]] : [])];
        // A tool on this computer was saved for the waiting role: running it is a press of its own.
        const given = (run.run_roles || []).find((item) => item.id === h?.role);
        const rerun = has("switch_tools") && given && given.provider !== "chatgpt";
        buttons = [...(rerun ? [button("Run this step with the new tool", via('[data-grun-act="run-handoff"]'), true)] : []),
          button("Copy ChatGPT handoff prompt", 'id="goal-next-copy"', !rerun),
          ...(has("automate") ? switches.map(([name, label]) => button(label, via(`[data-grun-act="automate"][data-tool="${name}"]`), false)) : [])];
      } else if (run.reason === "PRE_IMPLEMENTATION_REVIEW" && has("resume") && sendBackRole(goal, runs)) {
        title = "The design still needs a decision";
        text = "The team tried twice. No code changed in this stage. A different approach needs your approval before work starts.";
        extra = (run.detail.failing || []).map(item => `<p class="goal-next-said" data-no-i18n>${esc(item)}</p>`).join("");
        question = designQuestion(goal, false);
      } else if (run.reason === "SECURITY_REVIEW_READY") {
        // The score, the problems and both answers are in the security review below.
        title = "The security review is done";
        text = "Tick the problems to fix in the security review below, or finish the goal.";
        buttons = [];
      } else if (run.reason === "FINAL_VERIFICATION_FAILED") {
        title = "Project tests failed after the stages passed";
        const host = run.verifications.at(-1)?.evidence?.host_test;
        const summary = host?.stdout?.trim().split("\n").at(-1) || "";
        const counts = [...summary.matchAll(/(\d+) (failed|passed|skipped|errors?)\b/g)];
        const checks = (host?.stdout || "").split("\n").map(line => /^(?:FAILED|ERROR) (\S+)/.exec(line)?.[1]).filter(Boolean);
        const files = [...new Set(checks.map(name => name.split("::")[0]))];
        lead = `<p role="status">${T("Progress is saved. Automatic repairs have stopped. No new plan has been started.")}</p>
          <p>${counts.map(([, n, word]) => esc(n) + " " + T(({failed:"Failed", passed:"Passed", skipped:"Skipped"})[word] || "Error")).join(" · ")}</p>
          ${files.length ? `<p>${T("Tests reporting failures")} <code data-no-i18n>${esc(files.join(", "))}</code></p>` : ""}
          <details data-key="final-failures"><summary>${T("View failed checks")}</summary><pre data-no-i18n>${esc((checks.length ? checks : run.detail?.failing || []).join("\n"))}</pre></details>`;
        lead += `<p>${T("Review the failed checks. If they are expected, explain what must stay unchanged. Otherwise ask for a repair plan.")}</p>
          <div class="goal-next-actions">${button("Choose how to proceed", 'id="goal-next-failed"', true)}</div>`;
        buttons = [];
      } else if (run.reason === "PRE_IMPLEMENTATION_REVIEW" || run.reason === "PLAN_REVISION_NEEDED") {
        title = "The plan needs a change";
        text = run.reason === "PRE_IMPLEMENTATION_REVIEW"
          ? "A reviewer sent the plan back before any code was written. Nothing was changed in your files."
          : "The run cannot finish with the approved plan as it is.";
        if (run.reason === "PLAN_REVISION_NEEDED") {
          const reason = [run.detail?.why, run.detail?.plan_change_summary].filter(Boolean);
          extra = reason.map(note => `<p data-no-i18n>${esc(note)}</p>`).join("");
          if (/^SEC-/.test(run.detail?.phase_id || "")) {
            extra += `<p>${T("The draft will focus on remaining security issues. Review it before work continues.")}</p>`;
          }
        }
        buttons = [button("Ask the Delivery PM for a revised plan", via('[data-grun-act="revise"]'), true)];
        steps = 0;
      } else if (run.reason === "HOST_TEST_INTERRUPTED") {
        title = "Whole-project tests were interrupted";
        text = "Passed stages are saved. Resume to check the previous results and run tests only if needed.";
        buttons = has("resume") ? [button("Resume the run", via('[data-grun-act="resume"]'), true)] : [];
      } else {
        title = "The run is waiting for you";
        text = run.reason_text || "";
        // Never "deal with it" without saying what "it" is.
        if (run.detail?.phase_message) extra = `<p class="goal-next-fact">${T(run.detail.phase_message)}</p>`;
        buttons = has("resume") ? [button("Resume the run", via('[data-grun-act="resume"]'), true)] : [];
      }
    } else if (run.status === "PAUSED") {
      tone = "attention"; title = "Paused"; text = "Nothing runs until you resume.";
      buttons = has("resume") ? [button("Resume the run", via('[data-grun-act="resume"]'), true)] : [];
    } else if (run.delivery_state && run.delivery_state !== run.status) {
      tone = "attention"; title = run.delivery_state; text = "First-use check";
    } else if (run.status === "PASSED" && run.newer_stages?.length) {
      // Saved after the goal had passed: shown here, where the person looks, with the one way to run it.
      tone = "attention";
      title = UI.translate("Plan version {n} has stages that have not run").replace("{n}", goal.plan?.version ?? "");
      text = "This goal already ended, so it cannot run them. The button puts them in a new goal; you approve that once.";
      extra = `<ul class="goal-next-list" data-no-i18n>${(run.phases || []).filter((phase) => phase.state === "PASSED").map((phase) => `<li>✓ ${esc(phase.id)} <span class="muted">${T("Already passed")}</span></li>`).join("")}${run.newer_stages.map((stage) => `<li><strong>${esc(stage.id)}</strong> ${esc(stage.title)}${stage.scope ? `<details data-key="stage-${esc(stage.id)}"><summary>${T("What it will do")}</summary><p class="muted">${esc(stage?.scope || "")}</p></details>` : ""}</li>`).join("")}</ul>`;
      buttons = [button(goal.restart_draft_id ? "Open the new goal" : "Make a new goal for these stages", via('[data-grun-act="restart-rest"]'), true)];
    } else if (run.status === "PASSED" && (run.phases || []).some((phase) => phase.left_undone)) {
      // "Done" alone would say the problem is fixed when a part of it was skipped.
      tone = "attention";
      title = "Ended, but some parts were skipped and are not done";
      text = "The tests passed, but what was skipped is not fixed. It is on the list of problems to be solved later.";
      extra = `<ul class="goal-next-list" data-no-i18n>${run.phases.filter((phase) => phase.left_undone).map((phase) => `<li><strong>${esc(phase.id)}</strong> ${esc(phase.title)}</li>`).join("")}</ul>`;
    } else if (run.status === "PASSED") {
      tone = "done"; title = "Done: the goal passed";
      const phases = goal.plan?.plan?.phases || [];
      if (phases.length && phases.every((phase) => phase.workflow === "spec"
          && !(phase.acceptance || []).some((item) => item.verify?.kind === "host_test"))) {
        // A document is the end of this goal, not of the project: say where it is and how to build from it.
        text = "The document is written into your project folder (docs/). Nothing was built yet: a document is not code.";
        extra = `<p class="goal-next-fact">${T("To build it, start a new task from the Tasks page. The language the document names is set up for you.")}</p>`;
        buttons = [`<button class="btn primary" type="button" data-next-build="${esc(goal.id)}" data-no-i18n>${T("Build from this document")}</button>`];
      } else {
        const source = run.verifications?.at(-1)?.evidence?.host_test?.reused_from;
        if (source) extra = `<p class="goal-next-fact">${T("Reused the matching host test result without rerunning the suite.")} <code class="test-source">${esc(source)}</code></p>`;
        text = run.detail?.exception ? "Accepted with documented exceptions." : "Every phase passed and the whole project passed its test.";
      }
    } else {
      tone = "stopped";
      title = run.status === "CANCELLED" ? "You stopped this goal" : "The run stopped";
      text = "Try again copies the plan and your tool choices into a new draft. You confirm it once.";
      buttons = [button(goal.restart_draft_id ? "Open the retry" : "Try again", via('[data-grun-act="restart"]'), true)];
      if (has("continue_rest")) {
        // Stopped part way: the stages that passed are kept, and the rest goes on in a new draft.
        const passed = (run.phases || []).filter((phase) => phase.state === "PASSED").length;
        const spent = run.status === "EXHAUSTED";
        title = run.reason === "DISPATCH_BUDGET" ? "This plan reached its AI call limit" : spent ? "The goal used up its budget part way" : "The goal stopped part way";
        text = "Nothing that passed is lost. You can carry on with the stages that are left: they go into a new draft, you approve it once, and the passed stages are not run again.";
        extra = `<p class="goal-next-fact">${esc(UI.translate("{n} of {m} stages passed").replace("{n}", passed).replace("{m}", (run.phases || []).length))}</p>`;
        buttons = [button("Continue with the stages that are left", via('[data-grun-act="restart-rest"]'), true),
          button("Start over instead", via('[data-grun-act="restart"]'), false)];
      }
    }
    // Which AI does the work can be changed at any stop, not only by starting over.
    if (!question && run.reason !== "FINAL_VERIFICATION_FAILED" && run.status !== "PASSED" && has("switch_tools") && run.reason !== "CHATGPT_HANDOFF" && run.run_roles?.length && !live && !run.detail?.bad_model
        && !TOOL_STOPS.includes(run.detail?.phase_reason) && !(run.detail?.unfinished && run.detail.auto > 0)) {
      buttons.push(button("Change AI tool", via('[data-grun-act="switch-tools"]'), false));
    }
    // Tools saved on a stage that was not finished: trying again is the person's next press, not saving's.
    if (run.detail?.tools_changed && run.detail.unfinished && run.detail.auto > 0 && run.status === "WAITING_USER" && has("resume") && !live) {
      buttons = [button("Try again with the new settings", "data-next-assume", true),
        ...buttons.map((item) => item.replace('class="btn primary"', 'class="btn quiet"'))];
    }
    // Passing the current problems is offered on the card itself, not only beside it. It does what "test and
    // review what is done" did and keeps the problems on the list, so it takes that button's place.
    if (run.can_defer?.ok && !live && !run.detail?.sign_in && !run.detail?.bad_model) {
      const asIs = buttons.findIndex((item) => item.includes('data-grun-act="take-as-is"'));
      const pass = `<button class="btn quiet" type="button" data-solve-defer${disabled}>${esc(UI.translate("Skip these {n} unfinished items").replace("{n}", run.can_defer.count))}</button>`;
      if (asIs >= 0) buttons.splice(asIs, 1, pass);
      else buttons.push(pass);
    }
    // Fewer choices in sight: the rest stay one click away, each saying when it is the right one.
    const other = shown ? buttons.splice(shown) : [];
    // A failure of this computer is not the team's to fix: skipping it stays in sight, never as the green button.
    if (run.can_skip_test && !live && !run.detail?.sign_in) {
      buttons.push(`<button class="btn quiet" type="button" data-skip-test${disabled}>${T("It is this computer's problem: skip this test")}</button>`);
    }
    const whenToUse = (item) => item.includes("data-redo") ? "Costs more AI time: the developer writes the whole step again. Use it only if the files above are wrong."
      : item.includes('data-grun-act="revise"') ? "Use when this stage itself should be different."
      : item.includes('data-grun-act="switch-tools"') ? "Use when you want another AI to do it." : "";
    const effect = (item) => item.includes("data-next-assume")
        ? (run.detail?.unfinished ? "Nothing to type: the AI carries on and finishes what is left. Choose this if you are not sure."
          : "Nothing to type: the AI makes its own choice and carries on.")
      : item.includes("data-solve-defer") || item.includes('data-grun-act="take-as-is"')
        ? "The items above are left for later; what is written is tested and reviewed now."
      : item.includes('data-grun-act="resume"') ? "Use this when you want to say how it should be done."
      : item.includes("data-skip-test") ? "Use when a tool or package is missing on this computer. The code is not tested by this check."
      : item.includes('data-grun-act="switch-tools"') ? "Use this to try another AI when this one keeps failing to finish."
      : item.includes('data-grun-act="revise"') ? "The Delivery PM writes a new plan; you approve it before anything runs." : "";
    const effects = !explain ? "" : buttons.map((item) => {
      const label = />([^<]+)<\/button>/.exec(item)?.[1];
      return label && effect(item) ? `<li><strong>${label}</strong>：${T(effect(item))}</li>` : "";
    }).join("");
    // Where a card has much to read, it says which button to press: written here from the green button
    // itself, so it can never name a different one.
    const green = buttons.find((item) => item.includes('class="btn primary"'));
    const greenLabel = />([^<]+)<\/button>/.exec(green || "")?.[1];
    // Whether pressing the green button also sends what is in the box: only where it carries the stage on itself.
    const sendsBox = run.status === "WAITING_USER" && /data-next-assume|data-grun-act="resume"/.test(green || "");
    const recommended = run.status === "WAITING_USER" && run.plain && greenLabel
      ? `<p class="goal-next-recommend">${T("Not sure? Press the green button:")} <strong>${greenLabel}</strong></p>${sendsBox && (run.issues || []).length ? `<ol class="goal-send-steps"><li>${T("Optional: put the problems you want solved in a particular way into the box on the right (drag a card, or press “Add to the box”). Leave it empty and the team decides.")}</li><li>${T("Press the green button. It sends your answer together with what is in the box.")}</li></ol>` : ""}` : "";
    // The same thing in everyday words first; the team's own words stay one click away.
    // the plain version words the stop, not a plan that failed afterwards: that card says why itself
    // nor a plan that is waiting: the stop it would reword belongs to the stage that plan replaces
    const plain = !fixes && !question && !live && !failedPlan && !run.revision && !run.stage_replaced && run.status === "WAITING_USER" ? run.plain : null;
    if (plain && extra) {
      if (plain.status === "ok") {
        const mark = { must: "❗", important: "❗", info: "ℹ️", no_action: "⚪" };
        const items = plain.items.map((item) => item.level === "must" || item.level === "important"
          ? `<li class="is-${esc(item.level)}"><strong data-no-i18n>${mark[item.level]} ${esc(item.title)}</strong>
              <span>${T("What it means")}：<span data-no-i18n>${esc(item.effect)}</span></span>
              <span>${T("What to do")}：<span data-no-i18n>${esc(item.action)}</span></span></li>`
          : `<li class="is-${esc(item.level)}" data-no-i18n>${mark[item.level] || ""} <strong>${esc(item.title)}</strong>：${esc(item.action || item.effect)}</li>`).join("");
        extra = `<div class="goal-plain"><p class="goal-plain-summary" data-no-i18n>${esc(plain.summary)}</p><ul>${items}</ul></div>
          <details class="goal-plain-original" data-key="goal-next-original"><summary>${T("The engineer's version (the original words)")}</summary>${extra}</details>`;
      } else if (plain.status === "failed") {
        extra = `<p class="muted">${T("A plain version could not be written this time. The original is below.")} <button class="btn small quiet" type="button" data-plain-retry>${T("Try again")}</button></p>${extra}`;
      } else if (plain.status === "pending") {
        extra = `<p class="goal-plain-wait" role="status">${T("Writing a plain-language version… the original is below meanwhile.")}</p>${extra}`;
      }
    }
    // One step from the card to what the team actually said, for the stage this is about.
    const started = (run.phases || []).filter((phase) => phase.task_id);
    // While it runs, that is the stage being worked on: the record of an earlier stop still names its own stage.
    const about = (run.status === "RUNNING" && (started.find((phase) => phase.working) || started.find((phase) => phase.state === "RUNNING")))
      || started.find((phase) => phase.phase_run_id === run.detail?.phase_run_id || phase.id === run.detail?.phase_id)
      || started[started.length - 1];
    const talk = about ? `<p class="goal-next-fact"><a class="goal-next-talk" href="#/p/${encodeURIComponent(goal.project_id)}/tasks/${encodeURIComponent(about.task_id)}">${esc(UI.translate("Open the conversation of stage {id}").replace("{id}", about.id))}</a>
      <a class="goal-next-talk goal-next-changes" data-see-changes="${esc(about.task_id)}" href="#/p/${encodeURIComponent(goal.project_id)}/tasks/${encodeURIComponent(about.task_id)}">${T("See which files it changed")}</a></p>` : "";
    const labels = ["The Delivery PM writes the new plan", "You approve that exact version", "You resume the run"];
    const stepper = steps === null ? "" : `<ol class="goal-next-steps" aria-label="${T("Steps")}">${labels.map((label, index) =>
      `<li class="${index < steps ? "is-done" : index === steps ? "is-now" : ""}"${index === steps ? ' aria-current="step"' : ""}>${T(label)}</li>`).join("")}</ol>`;
    const state = {
      working: ["running", "Running now"], stuck: ["stopped", "Not running: it stopped moving"],
      attention: ["idle", "Not running: waiting for you"],
      accent: ["idle", "Not running: waiting for you"], stopped: ["stopped", "Stopped"], done: ["done", "Finished"],
    }[tone];
    const issues = !run.id ? "" : question || ["MANUAL_CHECK", "TIME_BUDGET"].includes(run.reason)
      ? `<aside class="goal-issues" data-key="goal-own-add">${addCardHtml()}${solvedHtml(goal, run.resolved || [])}</aside>`
      : issuesHtml(goal, run, sendsBox);
    const going = (run.issues || []).filter((item) => item.state === "sent").length;
    const progress = batchProgress(run.issues || []);
    if (progress) extra = progress + extra;
    else if (going) extra = `<p class="goal-next-sent"><span class="goal-spinner" aria-hidden="true"></span> <strong>${esc(UI.translate("The cards you sent ({n}) are being worked on.").replace("{n}", going))}</strong>${run.current?.working ? ` <span class="muted" data-no-i18n>${esc(UI.translate("All of them are handled together in this step: {role}").replace("{role}", UI.translate((run.current.steps || []).find((step) => step.state === "now")?.name || run.current.working.role)))}</span>` : ""}</p>${extra}`;
    if (since) {
      lead = (lead || (text ? `<p>${T(text)}</p>` : "")) + `<p class="goal-next-elapsed"><span class="goal-next-pulse" aria-hidden="true"></span>${T("Running for")} <time data-since="${esc(since)}"></time></p>`;
    }
    const decision = run.detail?.exception;
    if (decision) {
      extra += `<details data-key="goal-exceptions"><summary>${esc(UI.translate("Exceptions for this goal: {tests} tests and {items} security findings")
        .replace("{tests}", decision.tests.length).replace("{items}", decision.findings.length))} · <code>${esc(decision.file)}</code></summary>
        <p>${T("Excluded from the score. The original results remain in the record.")}</p>
        <pre data-no-i18n>${esc(decision.tests.join("\n"))}</pre></details>`;
    }
    extra += securityPanelHtml(run);
    if (run.skipped_tests?.length) extra += `<details class="goal-skipped" data-key="goal-skipped"><summary>${esc(UI.translate("Tests you skipped ({n}): not verified").replace("{n}", run.skipped_tests.length))}</summary>${run.skipped_tests.map((lines) => `<pre data-no-i18n>${esc(lines.join("\n"))}</pre>`).join("")}</details>`;
    return `<div class="goal-next-wrap${issues ? " has-issues" : ""}"><section class="goal-next is-${tone}${steps === null ? "" : " goal-revision-card"}" aria-labelledby="goal-next-title">
      <div class="goal-next-main">
        <p class="goal-next-state is-${state[0]}"><span class="goal-next-dot" aria-hidden="true"></span>${T(state[1])}</p>
        <h2 id="goal-next-title" tabindex="-1">${T(title)}</h2>
        ${progressHtml(run)}${stepsHtml(run)}
        ${lead || (text ? `<p>${T(text)}</p>` : "")}${extra}${question}${talk}${stepper}
      </div>
      ${buttons.length ? `<div class="goal-next-actions">${recommended}${buttons.join("")}</div>` : ""}
      ${effects ? `<div class="goal-next-effects"><p>${T("What each button does")}</p><ul>${effects}</ul></div>` : ""}
      ${other.length ? `<details class="goal-next-other" data-key="goal-next-other"><summary>${T("Other ways")}</summary>${other.map((item) => `<div class="goal-next-other-row">${item}${whenToUse(item) ? `<small class="muted">${T(whenToUse(item))}</small>` : ""}</div>`).join("")}</details>` : ""}
    </section>${issues}</div>${run.id ? `<section class="goal-usage" data-owner="${esc(run.id)}" data-key="goal-usage" data-morph-skip></section>` : ""}`;
  }

  // The final security review: ticked when it was asked for with the work, off otherwise.
  const securityChecked = () => document.getElementById("goal-security-review")?.checked ?? false;
  function securityStartHtml(goal) {
    const selected = selectedTool(goal.role_settings?.roles?.SEC) || "";
    const picker = goal.role_settings?.workflows?.some(flow => flow.roles.some(role => role.id === "SEC")) ? "" :
      `<label class="goal-tool-field"><span>${T("Security reviewer")}</span>
       <select id="goal-security-provider">${[["", "Automatic · native CLI"], ["codex", "Codex"],
         ["claude", "Claude Code"], ["gemini", "Gemini CLI (Beta)"], ["chatgpt", "ChatGPT (manual handoff)"]].map(([value, label]) =>
         `<option value="${value}"${value === selected ? " selected" : ""}>${T(label)}</option>`).join("")}</select></label>`;
    return `${picker}<label class="goal-confirm-each"><input type="checkbox" id="goal-security-review"${goal.security_review ? " checked" : ""}>
      <span>${T("Add a security review when everything is done")}</span>
      <small class="muted">${T("After the last stage, a security reviewer checks what this goal changed and gives a score out of 100. You choose which problems to fix.")}</small></label>`;
  }

  // The security review at the end: its score, what it found and what fixing each would give back.
  const securityPicked = new Set();
  function fixLabel(sec, picked) {
    if (!picked.length) return UI.translate("Choose the problems to fix");
    // Calculate from the remaining deductions. The displayed score already has a zero floor.
    const remaining = sec.items.reduce((sum, item) => sum + (securityPicked.has(item.id) ? 0 : item.points), 0);
    const label = sec.late ? "Fix {n} in a new goal (estimated score {p}/100)" : "Fix {n} (estimated score {p}/100)";
    return UI.translate(label).replace("{n}", picked.length).replace("{p}", Math.max(0, 100 - remaining));
  }
  const SEVERITY_WORD = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
  const BAND_WORD = { green: "Safe", yellow: "Needs attention", red: "Risky" };
  function securityPanelHtml(run) {
    const sec = run.security;
    if (!sec) return "";
    const live = ["RUNNING", "VERIFYING", "WAITING_USER", "PAUSED"].includes(run.status);
    const switcher = live && ["off", "waiting"].includes(sec.state)
      ? `<label class="goal-sec-switch"><input type="checkbox" data-sec-switch${sec.enabled ? " checked" : ""}> <span>${T("Run a security review at the end")}</span></label>` : "";
    const rules = sec.exceptions || [];
    const excluded = sec.excluded || [];
    const head = `<h3 class="goal-sec-title">${T("Security review")}</h3>
      ${excluded.length ? `<p class="muted">${esc(UI.translate("Detected {n} accepted risks. No points deducted and no fixes requested.").replace("{n}", excluded.length))}</p>` : ""}
      ${rules.length ? `<details data-key="security-exceptions"><summary>${T("Project exceptions")} (${rules.length})</summary>
        ${excluded.map(item => `<p data-no-i18n>${esc(item.title)} · ${esc(item.file)}</p>`).join("")}
        ${rules.map(rule => `<p>${T(rule.scope === "file" ? "Entire file" : "Same finding")} · <strong data-no-i18n>${esc(rule.target)}</strong>
          <span data-no-i18n>${esc(rule.note)}</span> <button class="btn small quiet" type="button" data-sec-remove="${esc(rule.id)}">${T("Remove exception")}</button></p>`).join("")}
      </details>` : ""}`;
    // A goal that has passed cannot be changed, but a review of what it changed can still be asked for.
    const later = sec.can_add
      ? `<p><button class="btn" type="button" data-sec-late>${T("Add a security review now")}</button></p>
         <p class="muted">${T("A security reviewer checks what this goal changed and gives a score out of 100. You choose which problems to fix; the fixes become a new goal.")}</p>` : "";
    if (sec.state === "off") return switcher || rules.length ? `<section class="goal-sec is-off" data-key="goal-sec">${switcher}</section>`
      : later ? `<section class="goal-sec is-off" data-key="goal-sec">${head}${later}</section>` : "";
    if (sec.state === "waiting") {
      return `<section class="goal-sec" data-key="goal-sec">${head}<p class="muted">${T("It runs once, after every stage and the final check have passed. It looks only at what this goal changed.")}</p>${switcher}</section>`;
    }
    if (sec.state === "running" && run.status === "VERIFYING") return "";
    if (sec.state === "running" && sec.manual) return `<p>${esc(UI.translate("You selected ChatGPT for security. Ask it to review {task}.").replace("{task}", run.goal_id + "-SECURITY"))}</p>`;
    if (sec.state === "running") {
      return `<section class="goal-sec" data-key="goal-sec">${head}<p><span class="goal-spinner" aria-hidden="true"></span> ${T("The security reviewer is reading what this goal changed. Nothing is needed from you.")}</p></section>`;
    }
    if (sec.state === "failed") {
      return `<section class="goal-sec" data-key="goal-sec">${head}<p>${T(sec.late ? "The security review could not be done." : "The security review could not be done, so the goal went on without it.")}</p>${sec.error ? `<p class="muted">${esc(UI.error(sec.error))}</p>` : ""}${later}</section>`;
    }
    const ready = sec.state === "ready" && ((run.status === "WAITING_USER" && run.reason === "SECURITY_REVIEW_READY")
      || (run.status === "PASSED" && sec.late));
    const items = [...(sec.items || [])].sort((a, b) => b.points - a.points);
    for (const id of [...securityPicked]) if (!items.some((item) => item.id === id)) securityPicked.delete(id);
    const history = (sec.history || []).filter(review => review.files !== 0);
    const earlier = history.at(-2)?.score ?? null;
    const deductions = history.slice(-2).map((review, index, list) => {
      const parts = Object.entries(review.deductions || {}).filter(([, n]) => n > 0)
        .map(([level, n]) => T(SEVERITY_WORD[level]) + " −" + Number(n));
      return parts.length ? `<p class="muted">${T(index === list.length - 1 ? "Latest deductions" : "Previous deductions")} · ${parts.join(" · ")}</p>` : "";
    }).join("");
    const checks = sec.pending_checks || [];
    const pending = checks.length ? `<p>${T("Pending platform checks do not deduct points.")}</p>
      <ul>${checks.map(check => `<li data-no-i18n>${esc(check)}</li>`).join("")}</ul>` : "";
    if (checks.length && sec.score == null) {
      return `<section class="goal-sec" data-key="goal-sec">${head}<p>${T("Verification incomplete. No score yet.")}</p>${pending}${later}</section>`;
    }
    const stale = sec.state === "fixing" && !sec.late;
    const estimate = Number.isFinite(sec.estimated_score)
      ? `<div class="goal-sec-score"><strong>${esc(sec.estimated_score)}</strong><span>/ 100</span>
          <em>${T("Estimated score")}</em></div>
         <p>${T("Estimate based on reported fixes. Security review is pending.")}</p>`
      : `<strong>${T("Awaiting security recheck. No current score.")}</strong>`;
    const score = stale ? `${estimate}
      <details data-key="security-history"><summary>${T("Score before fixes")} · ${esc(sec.score)} / 100</summary>${deductions}</details>${pending}`
      : `<div class="goal-sec-score is-${esc(sec.band || "green")}" role="img" aria-label="${esc(UI.translate("Security score {n} out of 100").replace("{n}", sec.score))}">
        <strong>${esc(sec.score)}</strong><span>/ 100</span><em>${T(BAND_WORD[sec.band] || "")}</em></div>
      ${earlier !== null ? `<p class="muted">${esc(UI.translate("Last time {a}, now {b}.").replace("{a}", earlier).replace("{b}", sec.score))}</p>` : ""}
      ${deductions}
      ${pending}`;
    if (!items.length && sec.files === 0) {
      return `<section class="goal-sec" data-key="goal-sec">${head}<p>${T("No changed files were listed for this review. The score cannot confirm the safety of the deliverables.")}</p>${later}</section>`;
    }
    if (!items.length) {
      return `<section class="goal-sec" data-key="goal-sec">${head}${score}<p>${T(excluded.length ? "No other findings." : "No security problem was found in what this goal changed.")}</p>${later}</section>`;
    }
    const rows = items.map((item) => `<li class="goal-sec-item${item.progress ? " progress-" + item.progress : ""}">
        ${item.progress ? `<strong class="sec-progress">${item.progress === "done" ? "✓" : "●"} ${T(progressWords[item.progress])}</strong>` : ""}
        <label>${ready ? `<input type="checkbox" data-sec-pick="${esc(item.id)}"${securityPicked.has(item.id) ? " checked" : ""}>` : ""}
          <span class="goal-sec-sev is-${esc(item.severity)}">${T(SEVERITY_WORD[item.severity] || item.severity)}</span>
          <span class="goal-sec-text" data-no-i18n>${esc(item.title)}</span>
          <span class="goal-sec-gain">${esc(UI.translate(stale && item.progress === "done" ? "Included in estimate" : "Deduction: {n}").replace("{n}", item.points))}</span></label>
        ${item.previous_severity && item.previous_severity !== item.severity
          ? `<p>${T("Risk level changed")} · ${T(SEVERITY_WORD[item.previous_severity])} → ${T(SEVERITY_WORD[item.severity])}
            <span data-no-i18n>${item.reason ? esc(item.reason) : T("The reviewer did not explain the change.")}</span></p>` : ""}
        ${item.file ? `<p class="goal-sec-file" data-no-i18n>${esc(item.file)}</p>` : ""}
        ${item.fix ? `<p class="goal-sec-fix"><span>${T("How to fix:")}</span> <span data-no-i18n>${esc(item.fix)}</span></p>` : ""}
        ${!stale ? `<button type="button" class="btn small quiet" data-sec-except="${esc(item.id)}">${T("Accept risk as exception")}</button>` : ""}</li>`).join("");
    const picked = items.filter((item) => securityPicked.has(item.id));
    const actions = ready ? `<div class="goal-sec-actions">
        <button class="btn primary" type="button" data-sec-fix${picked.length ? "" : " disabled"}>${esc(fixLabel(sec, picked))}</button>
        <button class="btn" type="button" data-sec-finish>${T(sec.late ? "No, put them on the list" : "No, finish the goal")}</button></div>
      <p class="muted">${T(sec.late
        ? "Fixing: a new goal is made for the chosen problems. A developer fixes them, the code reviewer checks the change, the project tests run, then its own security review scores it. Not fixing: the problems go to the list to solve later."
        : "Fixing: a developer fixes them, the code reviewer checks the change, the project tests run, then the security review scores it again. Finishing: what was not fixed goes to the list to solve later.")}</p>` :
      sec.state === "fixing" ? (sec.late
        ? `<p>${esc(UI.translate("The goal {id} was made to fix the chosen problems. Its own security review scores it.").replace("{id}", sec.fixing || ""))}</p>`
        : run.status !== "RUNNING" ? ""
        : `<p><span class="goal-spinner" aria-hidden="true"></span> ${esc(UI.translate("Stage {id} is fixing the chosen problems; the review runs again after it.").replace("{id}", sec.fixing || ""))}</p>`)
      : sec.state === "done" ? later : "";
    return `<section class="goal-sec" data-key="goal-sec">${head}${score}
      ${ready ? `<p>${T("Each item shows its deduction. Scores start at 100 and cannot fall below zero. Select fixes to see the estimated score.")}</p>` : ""}
      ${batchProgress(items)}<ul class="goal-sec-list">${rows}</ul>${actions}</section>`;
  }

  // Asking to confirm each stage is on unless the person turns it off.
  const confirmEachChecked = () => document.getElementById("goal-confirm-each")?.checked ?? true;
  function confirmEachHtml() {
    return `<label class="goal-confirm-each"><input type="checkbox" id="goal-confirm-each" checked>
      <span>${T("Ask me to confirm after each stage")}</span>
      <small class="muted">${T("Recommended: the run stops after every stage so you can look at the result before it goes on.")}</small></label>`;
  }

  function statePill(state) {
    const [tone, label] = STATE[state] || ["neutral", state];
    return `<span class="pill ${tone}">${T(label)}</span>`;
  }

  function journeyHtml(goal) {
    if (goal.state === "CANCELLED" && !goal.goal_run) return "";
    const current = goal.goal_run ? 3 : goal.state === "READY" ? 2 : goal.plan && !goal.live_run ? 1 : 0;
    return `<ol class="goal-journey" aria-label="${T("Goal progress")}">
      ${["Plan", "Approve", "Prepare", "Execute"].map((label, index) => `<li
        class="${index < current ? "is-done" : index === current ? "is-current" : ""}"${index === current ? ' aria-current="step"' : ""}>
        <button class="goal-journey-link" type="button" data-goal-step="${index}"${index > 0 && (!goal.plan || (index === 3 && current < 2)) ? " disabled" : ""}>
          <span class="goal-journey-number" aria-hidden="true">${index + 1}</span> ${T(label)}
          ${index < current ? `<span class="sr-only">${T("Complete")}</span>` : ""}
        </button>
      </li>`).join("")}
    </ol>`;
  }

  function reviewHtml(goal, busy) {
    if (goal.state !== "AWAITING_APPROVAL" || goal.goal_run) return "";
    const copied = goal.restarted_from && goal.current_version === 1;
    const findings = copied ? goal.restarted_from.review?.findings || [] : [];
    const canStart = setupChecks(goal).every((check) => check.done);
    return `<section class="goal-actions goal-launch goal-review" aria-labelledby="goal-review-heading">
      <h2 id="goal-review-heading" tabindex="-1">${T(copied && !goal.restarted_from.continued ? "Review the restart plan" : "Review and approve the plan")}</h2>
      <p>${T(copied && goal.restarted_from.continued ? "This holds only the stages that are not done yet; what passed before is kept. If nothing needs to change, approve and start below."
        : copied ? "This is a retry. The request, the plan and the tool choices were copied from the run that stopped. If nothing needs to change, approve and start below."
        : "Review what the goal will deliver. Approving takes you to the setup and start controls.")}</p>
      ${findings.length ? `<div class="run-review-finding">
        <strong>${T("Why the previous run stopped")}</strong>${listHtml(findings)}
      </div>` : ""}
      ${startProblems(goal).length ? problemsHtml(goal, busy) : ""}
      <div class="goal-buttons">
        <button class="btn" id="goal-review-plan" type="button">${T("View plan")}</button>
        ${copied ? `<button class="btn ${findings.length ? "primary" : ""}" id="goal-open-revision" type="button">${T("Request a revision")}</button>` : ""}
        <button class="btn ${findings.length || canStart ? "" : "primary"}" id="goal-approve" type="button"${busy ? " disabled" : ""}>${T(canStart ? "Approve only" : "Approve this plan")}</button>
        ${canStart ? `<button class="btn ${findings.length ? "" : "primary"}" id="goal-approve-start" type="button"${busy ? " disabled" : ""}>${T("Approve and start")}</button>` : ""}
      </div>
      ${canStart ? `${confirmEachHtml()}${securityStartHtml(goal)}<p class="muted">${T("Approve and start confirms this exact plan once, then begins the run. Everything it needs is already set.")}</p>` : ""}
    </section>`;
  }

  function setupRecordHtml(goal, busy) {
    if (!goal.plan || (goal.state === "READY" && !goal.goal_run)) return "";
    return `<section class="goal-plan" aria-labelledby="goal-setup-record-heading">
      <h2 id="goal-setup-record-heading" tabindex="-1">${T("Prepare to run")}</h2>
      ${goal.goal_run ? "" : `<p>${T("Approve the plan to start. The AI tools can be chosen now.")}</p>`}
      ${roleToolsHtml(goal, busy, Boolean(goal.goal_run) || goal.state === "CANCELLED")}
    </section>`;
  }

  const canEditOrder = (goal) => !goal.goal_run && !goal.phase_runs?.length && goal.state !== "CANCELLED";

  // ---- the plan ----------------------------------------------------------------------------

  function criterionHtml(criterion) {
    const verify = criterion.verify;
    const how = verify.command && verify.command.length
      ? `<code class="mono">${esc(verify.command.join(" "))}</code>`
      : `<span class="muted">${esc(verify.description || "")}</span>`;
    return `<li><span>${esc(criterion.statement)}</span>
      <span class="goal-verify"><span class="pill neutral">${T(KIND[verify.kind] || verify.kind)}</span> ${how}</span></li>`;
  }

  function listHtml(items) {
    return items && items.length ? `<ul>${items.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>` : `<p class="muted">—</p>`;
  }

  function planHtml(plan, goal, busy) {
    const body = plan.plan;
    const summary = goal.design_direction?.length ? window.cccExperience.summaryWithoutDirection(body.summary) : body.summary;
    return `
      <section class="goal-plan">
        <h2 id="goal-plan-heading" tabindex="-1">${T("The plan")} <small>${T("Version")} ${esc(plan.version)} · ${esc(body.phases.length)} ${T("phases")}</small></h2>
        ${goalRunUi.canRestart(goal.goal_run) ? `<div class="goal-buttons">
          <button id="goal-restart-to-edit" class="btn" type="button">${T("Restart to edit roles")}</button>
        </div>` : ""}
        ${summary ? `<p>${esc(summary)}</p>` : ""}
        ${window.cccExperience.direction(goal.design_direction, esc)}
        <div class="goal-cols">
          <div><h3>${T("In scope")}</h3>${listHtml(body.in_scope)}</div>
          <div><h3>${T("Out of scope")}</h3>${listHtml(body.out_of_scope)}</div>
        </div>
        <ol class="goal-phases">${body.phases.map((phase) => `
          <li class="goal-phase">
            <div class="goal-phase-head">
              <strong>${esc(phase.title)}</strong>
              <span class="pill neutral mono">${esc(phase.id)}</span>
              <span class="pill ${phase.risk === "high" ? "negative" : phase.risk === "medium" ? "accent" : "neutral"}">${T("Risk")}: ${T(phase.risk)}</span>
              ${phase.depends_on.length ? `<span class="muted">${T("after")} ${phase.depends_on.map(esc).join(", ")}</span>` : `<span class="muted">${T("can start first")}</span>`}
            </div>
            <p>${esc(phase.scope)}</p>
            <h4>${T("Delivers")}</h4>${listHtml(phase.outputs)}
            <h4>${T("Accepted when")}</h4><ul class="goal-criteria">${phase.acceptance.map(criterionHtml).join("")}</ul>
            <div class="muted">${T("Original team")} · <span data-no-i18n>${esc(plan.teams?.[phase.workflow]?.builtin
                ? UI.translate(plan.teams[phase.workflow].name) : plan.teams?.[phase.workflow]?.name || phase.workflow)}</span>${phase.provider_hint ? ` · ${T("Suggested provider")}: ${esc(phase.provider_hint)}` : ""}</div>
            ${(goal.role_settings.phase_teams?.[phase.id] || []).length ? `
              <strong>${T("Actual steps")} · ${esc(goal.role_settings.phase_teams[phase.id].length)}</strong>
              <ol class="goal-phase-order" aria-label="${T("Role order")}">${goal.role_settings.phase_teams[phase.id].map((role) => `<li data-no-i18n>${esc(roleName(role))}</li>`).join("")}</ol>
              ${phaseReason(goal.role_settings, phase)}
              ${canEditOrder(goal) ? `<button class="btn" data-goal-edit-phase="${esc(phase.id)}" type="button"${busy || goal.live_run ? " disabled" : ""}>${T("Edit role order")}</button>` : ""}
            ` : ""}
          </li>`).join("")}</ol>
        <h3>${T("The whole goal is accepted when")}</h3>
        <ul class="goal-criteria">${body.final_acceptance.map(criterionHtml).join("")}</ul>
        ${body.decisions_needed.length ? `<h3>${T("Decisions for you")}</h3><ul>${body.decisions_needed.map((d) => `<li>${esc(d.question)}${d.options.length ? ` <span class="muted">(${d.options.map(esc).join(" / ")})</span>` : ""}</li>`).join("")}</ul>` : ""}
        <div class="goal-cols">
          <div><h3>${T("Assumptions")}</h3>${listHtml(body.assumptions)}</div>
          <div><h3>${T("Risks")}</h3>${listHtml(body.risks)}</div>
        </div>
        <p class="goal-budget muted">${T("Limits when a phase runs")}: ${body.budget.max_attempts_per_phase ? esc(body.budget.max_attempts_per_phase) : T("no limit")} ${T("tries per phase")}${body.budget.max_agent_dispatches ? `, ${esc(body.budget.max_agent_dispatches)} ${T("agent runs")}` : `, ${T("no limit on agent runs")}`}${body.budget.max_wall_clock_minutes && !goal.goal_run?.budget?.minutes?.unlimited ? `, ${esc(body.budget.max_wall_clock_minutes)} ${T("minutes")}` : `, ${T("no limit on minutes")}`}. ${T("The program enforces these limits; a plan cannot switch them off.")}</p>
      </section>`;
  }

  // ---- the conversation ----------------------------------------------------------------------

  function post(who, name, bodyHtml, when, tone) {
    const user = who === "user";
    return `<article class="chat-post ${user ? "is-user" : ""} ${tone === "error" ? "has-error" : ""}">
      <div class="chat-avatar goal-avatar" aria-hidden="true" data-no-i18n>${user ? T("You") : "PM"}</div>
      <div class="chat-post-body"><div class="chat-post-meta"><strong data-no-i18n>${esc(name)}</strong>${when ? `<time>${whenHtml(when)}</time>` : ""}</div>
      <div class="chat-bubble">${bodyHtml}</div></div></article>`;
  }

  function notice(text, when, negative) {
    return `<div class="chat-system-entry ${negative ? "is-negative" : ""}"><div class="chat-notice"><span class="chat-notice-dot" aria-hidden="true"></span><span>${text}</span>${when ? ` <time>${whenHtml(when)}</time>` : ""}</div></div>`;
  }

  function eventHtml(event) {
    const d = event.detail || {};
    if (event.kind === "repository_located") return notice(T("Found the tests in the requested folder. Retrying there with the same plan."), event.created);
    if (event.kind === "goal_created") return post("user", UI.translate("You"), `<p>${esc(d.requirement)}</p>`, event.created);
    if (event.kind === "plan_requested") {
      return d.change_request
        ? post("user", UI.translate("You"), `<p><strong>${T("Please change the plan:")}</strong></p><p>${esc(d.change_request)}</p>`, event.created)
        : notice(T("Asked the Delivery PM to plan this goal."), event.created);
    }
    if (event.kind === "plan_version_created") {
      const manual = d.source === "manual";
      const who = manual ? UI.translate("Imported plan") : UI.translate("Delivery PM");
      return post("pm", who,
        `${d.message ? `<p>${esc(UI.translate(d.message))}</p>` : ""}<p class="muted">${T("Version")} ${esc(d.version)} · ${esc(d.phases)} ${T("phases")}${manual ? ` · ${T("written outside MemoWagon, not by the Delivery PM")}` : ""}</p>`,
        event.created);
    }
    if (event.kind === "plan_run_failed") {
      return notice(`${T(FAILURE[d.failure_kind] || FAILURE.ERROR)} <span class="muted">${d.error ? esc(UI.error(d.error)) : ""}</span>`, event.created, true);
    }
    if (event.kind === "plan_run_cancelled") return notice(T("Planning was stopped."), event.created);
    if (event.kind === "approved") {
      return notice(`${T("You approved version")} ${esc(d.version)}.`, event.created);
    }
    if (event.kind === "goal_cancelled") return notice(T("This goal was cancelled."), event.created, true);
    return "";
  }

  // ---- the page ------------------------------------------------------------------------------

  function versionsHtml(goal) {
    if (!goal.versions.length) return "";
    return `<details class="goal-versions"><summary>${T("Versions")} (${esc(goal.versions.length)})</summary>
      <ul>${goal.versions.slice().reverse().map((v) => `
        <li>v${esc(v.version)} · ${v.version === 1 && goal.restarted_from ? T("Copied for restart")
          : v.source === "provider" ? T("Delivery PM") : T("Imported")} · ${esc(v.phase_count)} ${T("phases")}
          ${v.approved ? `<span class="pill positive">${T("Approved")}</span>` : ""}
          ${v.version === goal.current_version ? `<span class="pill accent">${T("Current")}</span>` : ""}
          ${whenHtml(v.created)}</li>`).join("")}</ul></details>`;
  }

  function advancedHtml(goal) {
    const rows = [["Goal ID", goal.id], ["Plan version", goal.current_version || "—"],
      ["Plan hash (sha256)", goal.plan ? goal.plan.sha256 : "—"],
      ["Approval", goal.approval ? goal.approval.id + " · " + goal.approval.identity : "—"],
      ["Planning runs used", goal.limits.planning_runs_used]];
    return `<details class="goal-advanced"><summary>${T("Advanced")}</summary>
      <dl>${rows.map(([k, v]) => `<dt>${T(k)}</dt><dd class="mono">${esc(v)}</dd>`).join("")}</dl></details>`;
  }

  // Any work can be deleted (hidden, history kept); one that is not finished is stopped first, and the dialog says so.
  const REMOVABLE_GOAL = ["DRAFT", "AWAITING_APPROVAL", "READY", "PASSED", "EXHAUSTED", "FAILED", "CANCELLED"];
  function deleteHtml(goal, busy) {
    return `<div class="goal-buttons end goal-delete-row"><button class="btn danger small" id="goal-delete" type="button"${busy ? " disabled" : ""}>${T("Delete this work")}</button></div>`;
  }

  function planDetailsHtml(goal, busy) {
    return `<details class="goal-page-details" id="goal-plan-details"${goal.state === "AWAITING_APPROVAL" && !goal.restarted_from && !goal.goal_run ? " open" : ""}>
      <summary>${T("Plan and phase details")}</summary>${planHtml(goal.plan, goal, busy)}
      ${goal.state === "AWAITING_APPROVAL" && !goal.goal_run
        ? `<div class="goal-buttons"><button id="goal-return-to-review" class="btn" type="button">${T("Back to plan approval")}</button></div>` : ""}
    </details>`;
  }

  function actionsHtml(goal, busy) {
    if (goal.state === "CANCELLED") return "";
    const planning = Boolean(goal.live_run);
    const hasPlan = Boolean(goal.plan);
    const working = Boolean(goal.goal_run);                  // a goal run exists: it owns what happens next
    const revision = working ? "" : `<div class="goal-revision">
      <label for="goal-change">${T("Ask for changes")}</label>
      <textarea id="goal-change" rows="3" maxlength="100000" placeholder="${esc(UI.translate("For example: split the first phase, or add a security review."))}"></textarea>
      <div class="goal-buttons">
        <button class="btn" id="goal-revise" type="button"${!busy && plannerCanPlan(goal.role_settings) ? "" : " disabled"}>${T("Ask the Delivery PM to revise")}</button>
      </div>
    </div>`;
    return `
      <section class="goal-actions">
        ${!planning && hasPlan ? `
            ${goal.state === "READY"
              ? `<details id="goal-revision"><summary>${T("Revise the approved plan")}</summary>${revision}</details>` : revision}
          ` : ""}
        ${working && ["RUNNING", "VERIFYING"].includes(goal.goal_run.status) ? "" : `<div class="goal-buttons end"><button class="btn danger small" id="goal-cancel" type="button">${T("Cancel goal")}</button></div>`}
      </section>`;
  }

  function signature(goal, runs) {
    return JSON.stringify([goal.state, goal.current_version, goal.events.length, goal.reading_run, goal.reading_update, goal.restart_draft_id, goalRunUi.signature(goal),
      goal.live_run && goal.live_run.status, goal.approved_version, goal.role_settings, goal.reading_settings,
      (goal.phase_runs || []).map((r) => [r.id, r.status]), phasesUi.signature(runs || []),
      // the plain version arrives later than the stop it rewords
      goal.goal_run?.plain && [goal.goal_run.plain.status, goal.goal_run.plain.key],
      // translated cards arrive later than the cards themselves
      goal.goal_run?.translating && [goal.goal_run.translating.status, goal.goal_run.translating.key],
      (goal.goal_run?.issues || []).filter((item) => item.translation).length]);
  }

  async function renderGoalDetail() {
    const gen = getGen();
    const route = parseRoute();
    const project = route.project;
    const goalId = route.sub;
    const path = `${base(project)}/${encodeURIComponent(goalId)}`;
    layout(loadingView());
    let goal;
    let runs = [];
    let busy = false;
    let writeEpoch = 0;
    let feedback = "";
    try { goal = await api(path); runs = await phasesUi.load(path, goal); }
    catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;

    let notify = false;
    let previous = "";
    const health = () => {
      const run = goal.goal_run, budget = run?.budget, policy = goal.run_policy;
      if (!policy) return "";
      const mode = {standard: "Standard mode", quick: "Quick mode", custom: "Autonomous mode"}[policy.mode];
      const active = ["RUNNING", "VERIFYING", "STARTING"].includes(run?.status);
      const status = run?.status === "VERIFYING" ? "Checking the result"
        : active && (budget?.dispatches?.unlimited || budget?.minutes?.unlimited) ? "Running without a time or dispatch limit"
        : active ? "Running within the approved limits" : run?.status === "WAITING_USER" ? "Waiting for your decision" : "";
      return `<div class="muted" data-key="goal-safety">${T(mode)}
        ${policy.token_limit ? ` · ${T("Token limit")} ${esc(policy.token_limit)}` : ""}
        ${status ? " · " + T(status) : ""}
        ${budget ? ` · ${T("Agent runs")} ${esc(budget.dispatches.used)} / ${esc(budget.dispatches.max || "∞")}
          · ${T("Minutes")} ${esc(budget.minutes.used)} / ${esc(budget.minutes.max || "∞")}` : ""}
        ${"Notification" in window ? `<button type="button" class="btn small quiet" id="goal-notify">${T(notify ? "Disable notifications" : "Notify while this page is open")}</button>` : ""}
      </div>`;
    };
    const readingHelp = () => {
      const prefs = goal.reading_settings || {};
      const run = goal.goal_run;
      const capped = goal.run_policy?.token_limit;
      const automatic = !capped && (prefs.explain || prefs.translate);
      return `<div class="muted" data-key="reading-aids">
        ${T(automatic ? "Automatic AI help is on and may use tokens." : "Viewing progress starts no AI calls.")}
        <button id="reading-options" class="btn small quiet" type="button">${T("AI reading settings")}</button>
        ${run?.plain?.status === "none" && (capped || !prefs.explain)
          ? `<button class="btn small quiet" type="button" data-plain-retry>${T("Ask AI to explain (uses tokens)")}</button>` : ""}
        ${run?.translating?.status === "none" && (capped || !prefs.translate || !run.translating.foreign)
          ? `<button class="btn small quiet" type="button" id="reading-translate">${T("Rewrite cards with AI (uses tokens)")}</button>` : ""}
        ${run?.translating?.status === "pending" ? T("Rewriting the cards…") : ""}
        ${run?.translating?.status === "failed" ? T("The cards could not be rewritten. Check the selected AI and try later.") : ""}
      </div>`;
    };
    let correctionPlanner = "";
    const pageHtml = () => `
        <div class="title-row"><div>
          <a class="muted" href="#/p/${encodeURIComponent(project)}/tasks">${T("All tasks")}</a>
          <h1 id="goal-heading" tabindex="-1"><span data-no-i18n>${esc(goal.title)}</span> ${statePill(goal.goal_run?.delivery_state || goal.state)}
            <button type="button" class="btn small quiet" id="goal-rename">${T("Rename")}</button></h1>
          <p class="muted mono" data-no-i18n>${esc(goal.id)}${goal.plan ? ` · V${esc(goal.plan.version)}` : ""}</p>
          ${goal.working_directory && goal.working_directory !== "." ? `<p>${T("Working directory")} <code data-no-i18n>${esc(goal.working_directory)}</code></p>` : ""}
          ${goal.state === "CANCELLED" ? `<div class="sub">${T(goal.next_action)}</div>` : ""}
          ${goal.restarted_from ? `<div class="sub"><a href="#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(goal.restarted_from.goal_id)}">${T("Previous execution")} <span class="mono">${esc(goal.restarted_from.goal_id)}</span></a></div>` : ""}</div></div>
        ${correctionIntro(project,goal,busy,correctionPlanner)}
        ${health()}
        ${Object.keys(goal.required_tools || {}).length ? `<div data-key="goal-required">${T("Required for local development")} · <strong data-no-i18n>${esc(Object.entries(goal.required_tools).map(([key, name]) => UI.translate(key === "mcp" ? "MCP" : "Skill") + " / " + name).join(" · "))}</strong></div>` : ""}
        ${readingHelp()}
        ${!goal.goal_run ? `<div class="muted">${T("Planning attempts")} ${esc(goal.limits?.planning_runs_used || 0)}</div>
          <section class="goal-usage" data-owner="${esc(goal.id)}" data-key="plan-usage" data-morph-skip></section>` : ""}
        ${journeyHtml(goal)}
        ${reviewHtml(goal, busy)}
        ${nextHtml(goal, runs, busy)}
        ${deliveryHtml(goal, busy)}
        ${executionHtml(goal, busy, feedback)}
        ${goal.goal_run ? goalRunUi.panelHtml(goal.goal_run, goal, runs) : ""}
        ${goal.goal_run ? "" : setupRecordHtml(goal, busy)}
        ${goal.plan && !goal.live_run && !goal.goal_run && goal.state !== "CANCELLED"
          ? `<details class="goal-page-details" id="goal-planner-details"><summary>${T("Delivery PM settings")}</summary>${plannerHtml(goal, busy)}</details>`
          : plannerHtml(goal, busy)}
        ${goal.plan && !goal.goal_run ? planDetailsHtml(goal, busy) : ""}
        ${goal.goal_run ? "" : actionsHtml(goal, busy)}
        <details class="goal-page-details" id="goal-more"><summary>${T("More details")}</summary>
          ${goal.goal_run ? `${goal.approval ? `<details class="goal-page-details" id="goal-approval-record">
            <summary id="goal-approval-record-heading">${T("Plan approval")}</summary>
            <p>${T("You approved version")} ${esc(goal.approval.plan_version)} · ${whenHtml(goal.approval.created)}</p>
          </details>` : ""}
          ${roleToolsHtml(goal, busy, true)}
          ${goal.plan ? planDetailsHtml(goal, busy) : ""}
          ${runs.length ? `<details class="goal-page-details" id="goal-phase-details"><summary>${T("What each phase did")}</summary>${runs.map(phasesUi.panelHtml).join("")}</details>` : ""}
          ${actionsHtml(goal, busy)}` : ""}
          <details class="goal-page-details" id="goal-history"><summary>${T("Request and activity")}</summary>
            <section class="chat-thread goal-thread" aria-label="${T("Conversation")}">${goal.events.map(event => eventHtml(goal.reading_run && event.kind === "goal_created" ? {...event, detail:{requirement:goal.requirement}} : event)).join("")}</section>
          </details>
          ${versionsHtml(goal)}
          ${advancedHtml(goal)}
        </details>
        ${correctionDraft(goal) ? "</details>" : ""}
        ${deleteHtml(goal, busy)}
      `;
    // The "running for" clock counts on this page, so it moves even when the server has nothing new.
    const tick = () => {
      document.querySelectorAll("time[data-since]").forEach((el) => {
        const total = Math.max(0, Math.floor((Date.now() - Date.parse(el.dataset.since)) / 1000));
        const [h, m, sec] = [Math.floor(total / 3600), Math.floor((total % 3600) / 60), total % 60];
        el.textContent = UI.translate(h ? "{h} h {m} min" : m ? "{m} min {s} s" : "{s} s")
          .replace("{h}", h).replace("{m}", m).replace("{s}", sec);
      });
      // and the running test's "last output" line
      document.querySelectorAll(".test-live-ago[data-since]").forEach((el) => { el.textContent = outputAgo(el.dataset.since); });
    };
    const runClock = () => { if (stale(gen)) return; tick(); setTimeout(runClock, 1000); };
    runClock();
    // The first paint builds the page; every later one patches it in place, so what the person is
    // typing, reading or has open stays exactly as it is.
    let painted = false;
    const draw = () => {
      if (painted) {
        const setup = document.querySelector('.goal-launch[aria-labelledby="goal-execution-heading"]');
        if (setup?.contains(document.activeElement)) {
          // The morph preserves fields in use. Release focus before removing a completed step.
          if (goal.state !== "READY" || goal.goal_run) {
            document.getElementById("goal-heading")?.focus({ preventScroll: true });
          } else {
            const step = setup.querySelector(".goal-current-step");
            const next = setupChecks(goal).find((check) => !check.done);
            if (step?.contains(document.activeElement) && step.dataset.key !== `setup-${next?.id || "ready"}`) {
              document.getElementById("goal-execution-heading")?.focus({ preventScroll: true });
            }
          }
        }
        morphContent(pageHtml());
      } else {
        layout(pageHtml());
        if (correctionDraft(goal)) window.scrollTo(0, 0);
        painted = true;
      }
      bind();
      tick();
    };

    const reload = async () => {
      let loaded = false;
      try { goal = await api(path); runs = await phasesUi.load(path, goal); loaded = true; }
      catch (err) { toast(err.message, true); }
      if (!stale(gen)) draw();
      return loaded && !stale(gen);
    };
    const call = async (suffix, body) => {
      if (busy) return;
      busy = true;
      writeEpoch += 1;
      draw();
      try { await api(`${path}${suffix}`, { method: "POST", body: body || {} }); }
      catch (err) { toast(err.message, true); }
      finally { busy = false; }
      await reload();
    };
    const focusSection = (id, detailsId) => {
      if (detailsId) {
        const details = document.getElementById(detailsId);
        if (details) details.open = true;
      }
      const target = document.getElementById(id);
      for (let node = target?.closest("details"); node; node = node.parentElement?.closest("details")) node.open = true;
      target?.focus({ preventScroll: true });
      target?.scrollIntoView({ block: "start" });
    };
    const focusNextSetup = () => {
      if (goal.state === "READY" && !goal.goal_run) {
        focusSection(setupChecks(goal).every((check) => check.done) ? "goalrun-start" : "goal-current-step");
      }
    };
    const saveTools = async (changes, advance = false, editingModel = false) => {
      if (busy) return;
      busy = true;
      writeEpoch += 1;
      feedback = "";
      draw();
      try {
        goal.role_settings = await api(`${path}/role-settings`, { method: "POST", body: changes });
      } catch (err) {
        feedback = err.message;
        busy = false;
        if (!stale(gen)) draw();
        if (editingModel) throw err;
        toast(err.message, true);
        return;
      }
      feedback = editingModel ? "Model settings saved for this goal." : "AI tools saved for this goal.";
      busy = false;
      if (!stale(gen)) {
        draw();
        if (editingModel) toast(feedback);
        if ("step_minutes" in changes || "delivery" in changes || "local_tools" in changes) toast("Goal execution settings saved.");
        if (advance && goal.state === "READY") focusNextSetup();
        return true;
      }
    };

    function bindIssues() {
      const box = document.querySelector(".goal-issues");
      const run = goal.goal_run;
      if (!run) return;
      const url = (action) => `/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(run.id)}/${action}`;
      document.querySelectorAll("[data-add-issue]").forEach((button) => { button.onclick = () => showModal({
        title: "Write a card of my own",
        body: "Describe the problem you found. It is put in the box on the right: press “Solve these” to send it to the AI.",
        fields: [
          { label: UI.translate("What is the problem?"), type: "textarea" },
          { label: UI.translate("How urgent is it?"), type: "select", value: "3",
            options: [["4", UI.translate("4 — most urgent")], ["3", "3"], ["2", "2"], ["1", UI.translate("1 — least urgent")]] },
        ],
        confirmLabel: "Make the card", pendingLabel: "Saving…",
        onSubmit: async ([text, urgency]) => {
          if (!text.trim()) throw new Error(UI.translate("Write what the problem is"));
          const done = await api(url("own-issue"), { method: "POST", body: { text: text.trim(), urgency: Number(urgency) } });
          await reload();
          if (done.went === "backlog") { toast("This work is over, so the card is on the list to be solved later."); return; }
          // already in the box: one more press sends it
          if (!solveDrafts.has(run.id)) solveDrafts.set(run.id, new Map());
          solveDrafts.get(run.id).set(done.added, { mode: "ai", text: "" });
          draw();
          toast("Card made. It is in the box.");
        },
      }); });
      if (!box) return;
      box.querySelectorAll("[data-remove-issue]").forEach((button) => { button.onclick = () => showModal({
        title: "Delete this card?", body: "The card you wrote is removed. It stays in the history.", confirmLabel: "Delete", danger: true,
        onSubmit: async () => { await api(url("own-issue"), { method: "POST", body: { remove: button.dataset.removeIssue } }); await reload(); },
      }); });
      const accept = (body) => api(url("accept-issue"), { method: "POST", body });
      box.querySelectorAll("[data-accept-issue]").forEach((button) => { button.onclick = () => showModal({
        title: "Accept this item?",
        body: "It will no longer be fixed. Later steps are told you accepted it, and a reviewer cannot stop the work over it. If the stage is stopped only because of accepted items, it goes on now. The tests still have to pass. You can take it back.",
        confirmLabel: "Accept it",
        onSubmit: async () => {
          const done = await accept({ id: button.dataset.acceptIssue });
          toast(done.went_on ? "Accepted. The stage is going on." : "Accepted. It counts from the next step.");
          await reload();
        },
      }); });
      box.querySelectorAll("[data-unaccept-issue]").forEach((button) => { button.onclick = async () => {
        button.disabled = true;
        try { await accept({ id: button.dataset.unacceptIssue, withdraw: true }); await reload(); }
        catch (error) { toast(error.message, true); button.disabled = false; }
      }; });
      if (!box.querySelector("[data-solve-drop]")) return;   // nothing open, nothing to send or pass
      bindBox(box, run.id, (run.issues || []).filter((item) => item.state !== "sent" && item.state !== "planned"), draw, async (answers) => {
        const done = await api(url("solve"), { method: "POST", body: { answers } });
        toast(done.sent === "plan" ? "Asked the Delivery PM to add the work. Approve the new plan when it is ready." : "Sent. The developer is working on them.");
        await reload();
      });
      document.querySelectorAll("[data-solve-defer]").forEach((defer) => { defer.onclick = () => showModal({
        title: "Pass the current problems for now",
        // Plain text for the dialog, which escapes the whole of it: joined, never templated.
        body: [UI.translate("Skipping does not fix them. Even if the tests pass, they stay not done and the stage is marked as partly done. They are moved to “Problems to be solved later”."),
          ...(goal.goal_run?.issues || []).filter((item) => !item.environment).map((item) => "• " + (item.translation || item.text))].join("\n"),
        confirmLabel: "Pass for now",
        onSubmit: async () => {
          await api(url("defer"), { method: "POST", body: {} });
          toast("Passed. They are on the list to be solved later.");
          await reload();
        },
      }); });
    }

    function bindSecurity() {
      const url = `/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(goal.goal_run?.id || "")}/security`;
      const send = async (body, done) => {
        try { await api(url, { method: "POST", body }); if (done) toast(done); await reload(); }
        catch (error) { toast(error.message, true); }
      };
      document.querySelectorAll("[data-sec-switch]").forEach((box) => { box.onchange = () =>
        send({ action: "switch", on: box.checked }, box.checked ? "The security review will run at the end." : "The security review is off."); });
      const sec = goal.goal_run?.security;
      document.querySelectorAll("[data-sec-except]").forEach(button => { button.onclick = () => {
        const item = sec.items.find(i => i.id === button.dataset.secExcept);
        const path = (item.file || "").replace(/:\d+(?::\d+|-\d+)?$/, "");
        showModal({
          title: "Accept risk as exception",
          body: item.title + "\n\n" + UI.translate("Applies to future reviews in this repository. File exceptions include new findings. You can remove them later. Tests stay enabled."),
          fields: [{label: UI.translate("Scope"), type: "select", value: "rule",
            options: [["rule", UI.translate("Same finding")], ...(path ? [["file", UI.translate("Entire file") + " · " + path]] : [])]},
            {label: UI.translate("Reason (optional, no secrets)"), type: "textarea"}],
          confirmLabel: "Accept risk as exception",
          onSubmit: async ([scope, note]) => {
            await send({action: "exception", scope, key: item.id, review_seq: sec.review_seq, note}, "Exception saved.");
          },
        });
      }; });
      document.querySelectorAll("[data-sec-remove]").forEach(button => { button.onclick = () =>
        send({action: "exception", scope: "remove", key: button.dataset.secRemove}, "Exception removed."); });
      document.querySelectorAll("[data-sec-pick]").forEach((box) => { box.onchange = () => {
        if (box.checked) securityPicked.add(box.dataset.secPick); else securityPicked.delete(box.dataset.secPick);
        const picked = (sec?.items || []).filter((item) => securityPicked.has(item.id));
        const button = document.querySelector("[data-sec-fix]");
        if (!button) return;
        button.disabled = !picked.length;
        button.textContent = fixLabel(sec, picked);
      }; });
      document.querySelectorAll("[data-sec-fix]").forEach((button) => { button.onclick = async () => {
        button.disabled = true;
        const items = [...securityPicked];
        securityPicked.clear();
        await send({ action: "fix", items }, sec?.late ? "A new goal was made to fix them." : "Sent: a developer is fixing them.");
      }; });
      document.querySelectorAll("[data-sec-late]").forEach((button) => { button.onclick = async () => {
        button.disabled = true;
        await send({ action: "late" }, "The security reviewer is reading what this goal changed.");
      }; });
      document.querySelectorAll("[data-sec-finish]").forEach((button) => { button.onclick = () => showModal(sec?.late ? {
        title: "Put the problems on the list",
        body: "Nothing is fixed now. The problems go to the list to solve later.",
        confirmLabel: "Put them on the list",
        onSubmit: async () => { securityPicked.clear(); await send({ action: "finish" }, "They are on the list to be solved later."); },
      } : {
        title: "Finish the goal",
        body: "The goal finishes with this security score. The problems that were not fixed go to the list to solve later.",
        confirmLabel: "Finish the goal",
        onSubmit: async () => { securityPicked.clear(); await send({ action: "finish" }, "The goal is finishing."); },
      }); });
    }

    function bind() {
      const state = goal.goal_run?.status || goal.state;
      if (notify && previous && previous !== state && ["PASSED","FAILED","EXHAUSTED","WAITING_USER","AWAITING_APPROVAL","PAUSED"].includes(state)) {
        try { new Notification("MemoWagon", { body: UI.translate(state === "PASSED" ? "Goal completed" : "Please review your goal"), tag: goalId }); }
        catch (_) { notify = false; }
      }
      previous = state;
      const bell = document.getElementById("goal-notify");
      if (bell) bell.onclick = async () => {
        try { notify = !notify && await Notification.requestPermission() === "granted"; }
        catch (_) { notify = false; }
        if (!notify && Notification.permission !== "granted") toast("Browser notifications are unavailable.", true);
        if (!stale(gen)) draw();
      };
      bindIssues();
      bindSecurity();
      document.querySelectorAll("[data-skip-test]").forEach((button) => { button.onclick = () => showModal({
        title: "Skip this test",
        body: "Only do this when the failure comes from this computer, such as a missing tool or package. This stage ends here and the next one starts; the tests are not run again. You confirm it yourself at the end: the code is not verified by this test.",
        confirmLabel: "Skip and go on",
        onSubmit: async () => {
          await api(`/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(goal.goal_run.id)}/skip-test`, { method: "POST", body: {} });
          toast("Skipped. The work is going on.");
          await reload();
        },
      }); });
      document.querySelectorAll("[data-resend-cards]").forEach((button) => { button.onclick = async () => {
        button.disabled = true;
        const answers = (goal.goal_run.issues || []).filter((item) => item.state === "send_failed")
          .map((item) => item.last_answer ? { id: item.id, mode: "mine", text: item.last_answer } : { id: item.id, mode: "ai" });
        try {
          await api(`/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(goal.goal_run.id)}/solve`, { method: "POST", body: { answers } });
          toast("Sent again.");
          await reload();
        } catch (error) { toast(error.message, true); button.disabled = false; }
      }; });
      document.querySelectorAll("[data-see-changes]").forEach((link) => {
        link.onclick = () => { try { sessionStorage.setItem("ccc_task_pane", link.dataset.seeChanges); } catch (e) {} };
      });
      const on = (id, handler) => { const el = document.getElementById(id); if (el) el.onclick = handler; };
      const sheet = document.getElementById("sheet");
      phasesUi.bind(sheet, { project, reload, runs, focusSection });
      goalRunUi.bind(sheet, { goal, project, reload, focusSection, assisted: chatgptRoles(goal).length > 0,
        sendBackTo: sendBackRole(goal, runs), confirmEach: confirmEachChecked, securityReview: securityChecked,
        askedRole: roleLabel(goal, goal.goal_run?.detail?.asked_role) });
      sheet.querySelectorAll("[data-goal-step]").forEach((button) => {
        button.onclick = () => {
          switch (button.dataset.goalStep) {
            case "0":
              if (goal.plan) focusSection("goal-plan-heading", "goal-plan-details");
              else focusSection("goal-planner-heading");
              break;
            case "1":
              if (goal.approval) focusSection("goal-approval-record-heading", "goal-approval-record");
              else focusSection(goal.goal_run ? "goal-approve" : "goal-review-heading");
              break;
            case "2":
              if (goal.state === "READY" && !goal.goal_run) focusSection("goal-execution-heading");
              else focusSection("goal-phase-tools-summary", "goal-phase-tools");
              break;
            case "3": focusSection(goal.goal_run ? "goal-run-heading" : "goal-execution-heading"); break;
          }
        };
      });
      sheet.querySelectorAll("[data-goal-edit-phase]").forEach((button) => {
        button.onclick = async () => {
          const id = button.dataset.goalEditPhase;
          const version = goal.plan.version;
          const phase = goal.plan.plan.phases.find((item) => item.id === id);
          const roles = goal.role_settings.phase_teams[id];
          try {
            const overview = await api(`/projects/${encodeURIComponent(project)}/settings`);
            if (stale(gen)) return;
            const pinned = new Set(roles.filter((role) => role.custom).map((role) => role.id));
            overview.custom_roles = (overview.custom_roles || []).map((role) => pinned.has(role.id) ? { ...role, status: "active" } : role);
            editWorkflowSteps("Edit role order", overview, roles.map((role) => role.custom ? { role_ref: role.id } : { role: role.id }), {
              intro: `<p data-no-i18n>${esc(phase.title)} · ${esc(id)}</p>`,
              guidance: "Roles run from top to bottom. Move or replace them for this phase, then approve the new plan version.",
              saveLabel: "Save role order",
              save: async (steps) => {
                busy = true;
                writeEpoch += 1;
                let result;
                try {
                  result = await api(`${path}/phases/${encodeURIComponent(id)}/team`, { method: "POST", body: { base_version: version, steps } });
                } finally { busy = false; }
                if (await reload() && result.changed) toast("Role order saved. The new plan version needs approval.");
              },
            });
          } catch (err) { toast(err.message, true); }
        };
      });
      document.querySelectorAll("[data-delivery-team]").forEach(button => {
        button.onclick = () => {
          const provider = button.dataset.deliveryTeam;
          const roles = goal.role_settings.workflows.flatMap(flow => flow.roles.map(role => [role.id, provider]));
          saveTools({ planner: provider, roles: Object.fromEntries(roles) });
        };
      });
      const reviewer = document.getElementById("goal-security-provider");
      if (reviewer) reviewer.onchange = () => saveTools({ roles: { SEC: reviewer.value || null } }, false);
      const delivery = document.getElementById("goal-delivery");
      const refresh = document.querySelector("[data-smart-refresh]");
      if (refresh) refresh.onclick = () => saveTools({ delivery: "smart" });
      document.querySelectorAll("[data-model-check]").forEach(button => {
        button.onclick = () => showModal({
          title: "Run a sample using your quota?",
          body: "The tool will answer two short expressions without project files. This checks basic accuracy and speed only.",
          confirmLabel: "Run sample", pendingLabel: "Checking answers…",
          onSubmit: async () => {
            const provider = button.dataset.modelCheck;
            const result = await api(path + "/model-check", { method: "POST", body: { provider, confirm: true } });
            const tokens = result.counts?.every(Boolean) && result.counts.length
              ? result.counts.reduce((sum, c) => sum + c.total, 0).toLocaleString() + " Token" : "";
            const message = [TOOLS[provider], result.model || UI.translate("Tool default"), result.effort,
              UI.translate(result.passed ? "Both answers correct" : "Check failed. Review tool settings."),
              result.seconds + " s", tokens].filter(Boolean).join(" · ");
            const output = document.getElementById("model-result");
            if (output) output.textContent = message;
            toast(message);
          },
        });
      });
      if (delivery) delivery.onchange = () => saveTools({ delivery: delivery.value });
      const local = document.getElementById("goal-local-tools");
      const minutes = document.getElementById("goal-minutes");
      if (minutes) minutes.onchange = () => saveTools({ step_minutes: Number(minutes.value) });
      if (local) local.onchange = () => saveTools({ local_tools: local.checked });
      const planner = document.getElementById("goal-planner-provider");
      if (planner) {
        const choice = goal.role_settings.planner;
        if (!busy) planner.value = choice?.provider === "copilot" ? "copilot:" + choice.model : selectedTool(choice);
        planner.onchange = () => saveTools({ planner: planner.value.startsWith("copilot:")
          ? { provider:"copilot", model:planner.value.slice(8) } : planner.value || null }, goal.state === "READY");
      }
      on("goal-planner-model", () => {
        const settings = goal.role_settings;
        editModelSettings(UI.translate("Delivery PM"), settings.available_providers,
          toolRuntime(settings.planner_runtime, settings.planner),
          (runtime) => saveTools({ planner: runtime }, false, true));
      });
      sheet.querySelectorAll("[data-goal-role]").forEach((select) => {
        const key = select.dataset.goalRole;
        const choice = goal.role_settings.roles[key];
        if (!busy) select.value = choice?.provider === "copilot" ? "copilot:" + choice.model : selectedTool(choice);
        select.onchange = () => saveTools({ roles: { [key]: select.value.startsWith("copilot:")
          ? { provider:"copilot", model:select.value.slice(8) } : select.value || null } });
      });
      sheet.querySelectorAll("[data-goal-model-role]").forEach((button) => {
        button.onclick = () => {
          const settings = goal.role_settings;
          const key = button.dataset.goalModelRole;
          const flow = settings.workflows.find((item) => item.group === button.dataset.goalModelWorkflow);
          const role = flow.roles.find((item) => item.id === key);
          editModelSettings(roleName(role), settings.available_providers,
            toolRuntime(role, settings.roles[key]), (runtime) => saveTools({ roles: { [key]: runtime } }, false, true));
        };
      });
      sheet.querySelectorAll("[data-goal-fix-planner]").forEach((button) => {
        button.onclick = () => saveTools({ planner: button.dataset.goalFixPlanner }, goal.state === "READY");
      });
      sheet.querySelectorAll("[data-goal-fix-from]").forEach((button) => {
        button.onclick = () => saveTools({
          roles: Object.fromEntries(startProblems(goal)
            .filter((p) => p.code === "role_tool_missing" && p.tool === button.dataset.goalFixFrom)
            .map((p) => [p.role, button.dataset.goalFixTo])),
        }, goal.state === "READY");
      });
      sheet.querySelectorAll("[data-goal-stop-other]").forEach((button) => {
        button.onclick = async () => {
          button.disabled = true;
          try {
            await api(`/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(button.dataset.goalStopOther)}/cancel`, { method: "POST", body: {} });
            toast("The other goal is stopped. You can start this one now.");
            await reload();
          } catch (err) { button.disabled = false; toast(err.message, true); }
        };
      });
      sheet.querySelectorAll("[data-goal-open-revision]").forEach((button) => {
        button.onclick = () => document.getElementById("goal-open-revision")?.click() || focusSection("goal-change", "goal-revision");
      });
      on("goal-approve-start", () => {
        const { version, sha256 } = goal.plan;
        const challenge = "APPROVE " + goal.id + " v" + version;
        showModal({
          title: "Approve and start",
          body: "You approve this exact plan version and the run starts right away. The developer roles will change project files. The AI chooses relevant checks for each phase. Nothing is committed, pushed or released.",
          fields: [{ label: `${UI.translate("Type")} ${challenge} ${UI.translate("to confirm")}`, placeholder: challenge }],
          confirmLabel: "Approve and start",
          onSubmit: async ([typed]) => {
            if (typed !== challenge) throw new Error(UI.translate("Confirmation text did not match."));
            await api(`${path}/approve`, { method: "POST", body: { version, sha256, confirm: typed } });
            try {
              await api(`${path}/run`, { method: "POST", body: { allow_chatgpt: chatgptRoles(goal).length > 0, confirm_each_phase: confirmEachChecked(), security_review: securityChecked() } });
              toast("The goal is running.");
            } catch (err) {
              toast(`${UI.translate("The plan is approved, but the run did not start:")} ${err.message}`, true);
            }
            if (await reload() && goal.goal_run) focusSection("goal-next-title");
          },
        });
      });
      on("goal-revision-view", () => focusSection("goal-plan-heading", "goal-plan-details"));
      on("goal-next-copy", () => document.getElementById("goalrun-copy-handoff")?.click());
      sheet.querySelectorAll("[data-next-build]").forEach((button) => {
        button.onclick = () => {
          const text = UI.translate("Build what the specification written by {goal} describes. It is in this project's docs/ folder. Read it first and follow the language and tools it names.").replace("{goal}", button.dataset.nextBuild);
          try { sessionStorage.setItem("ccc-work-prefill:" + project, text); } catch (err) { /* the person can type it */ }
          navTo(`/p/${encodeURIComponent(project)}/tasks`);
        };
      });
      window.cccSignIn.watch(api);
      window.cccAlive.watch(api, UI, esc);
      sheet.querySelectorAll("[data-next-nav]").forEach((button) => {
        button.onclick = () => navTo(`/p/${encodeURIComponent(project)}/${button.dataset.nextNav}`);
      });
      showSpending(sheet, goal, project);
      const prefs = goal.reading_settings || {};
      on("reading-options", () => showModal({
        title: "AI reading settings",
        body: "Applies to this project. Automatic calls can use tokens on opening a goal. A goal with a token limit always requires a click.",
        fields: [
          { type: "checkbox", label: UI.translate("Automatically explain stops"), checked: prefs.explain },
          { type: "checkbox", label: UI.translate("Automatically translate cards in another language"), checked: prefs.translate },
          { type: "checkbox", label: UI.translate("Allow another local AI if the selected AI is unavailable"), checked: prefs.fallback },
        ],
        confirmLabel: "Save",
        onSubmit: async ([explain, translate, fallback]) => {
          await api(`/projects/${encodeURIComponent(project)}/reading-settings`, {
            method: "POST", body: { explain, translate, fallback },
          });
          await reload();
        },
      }));
      const wording = goal.goal_run?.plain;
      const translating = goal.goal_run?.translating;
      const ask = (kind, automatic) => api(`/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(goal.goal_run.id)}/${kind}`,
        { method: "POST", body: { automatic, retry: !automatic && kind === "plain" && wording?.status === "failed" } });
      const auto = (kind, state) => {
        if (goal.run_policy?.token_limit || state?.status !== "none") return;
        const key = JSON.stringify([project, goal.id, kind, state.key]);
        if (askedPlain.has(key)) return;
        askedPlain.add(key);
        ask(kind, true).catch((err) => toast(err.message, true));
      };
      if (prefs.explain) auto("plain", wording);
      if (prefs.translate && translating?.foreign) auto("translate", translating);
      sheet.querySelectorAll("[data-plain-retry], #reading-translate").forEach((button) => {
        button.onclick = async () => {
          button.disabled = true;
          try { await ask(button.id === "reading-translate" ? "translate" : "plain", false); }
          catch (err) { toast(err.message, true); }
          finally { button.disabled = false; }
          await reload();
        };
      });
      // One press: the team is asked, in the person's name, to work the failing test out itself.
      sheet.querySelectorAll("[data-next-fix]").forEach((button) => {
        button.onclick = async () => {
          if (busy) return;
          button.disabled = true;
          try {
            await api(`/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(goal.goal_run.id)}/resume`, { method: "POST", body: { note: UI.translate("Decide yourself whether the code or the test is wrong, and fix it.") } });
            toast("Continuing.");
          } catch (err) { toast(err.message, true); }
          await reload();
          focusSection("goal-next-title");
        };
      });
      sheet.querySelectorAll("[data-next-assume]").forEach((button) => {
        button.onclick = async () => {
          if (busy) return;
          try {
            // what is in the box goes along with this press
            const runBase = `/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(goal.goal_run.id)}`;
            const answers = ctx.boxPicks(goal.goal_run.id);
            if (answers.length) { await api(`${runBase}/solve`, { method: "POST", body: { answers, note: "" } }); ctx.boxClear(goal.goal_run.id); }
            else await api(`${runBase}/resume`, { method: "POST", body: { note: "" } });
            toast("Continuing.");
          } catch (err) { toast(err.message, true); }
          await reload();
          focusSection("goal-next-title");
        };
      });
      const designForm = sheet.querySelector(".design-question");
      if (designForm) {
        const note = designForm.elements.answer;
        note.oninput = () => {
          note.setCustomValidity("");
          designForm.elements.choice.value = "custom";
        };
        designForm.onchange = () => note.setCustomValidity("");
        designForm.onsubmit = async (event) => {
          event.preventDefault();
          const submit = designForm.querySelector("button");
          if (busy || submit.disabled) return;
          const run = goal.goal_run;
          const value = designForm.elements.choice.value;
          if (value === "approve") return approvePlan();
          if (value === "revise") return sheet.querySelector('[data-grun-act="revise"]').click();
          const decision = goal.plan.plan.decisions_needed?.[0];
          const answer = value === "custom" ? note.value.trim() : decision.options[Number(value)];
          if (!answer) {
            note.setCustomValidity(UI.translate("Write your answer first."));
            return note.reportValidity();
          }
          const action = run.revision ? "revise" : "resume";
          const body = run.revision ? { change_request: decision ? decision.question + "\n" + answer : answer } : { note: answer };
          submit.disabled = true;
          submit.textContent = UI.translate("Sending…");
          try {
            await api(`/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(run.id)}/${action}`, { method: "POST", body });
            await reload();
            focusSection("goal-next-title");
          } catch (err) { toast(err.message, true); }
          finally { submit.disabled = false; submit.textContent = UI.translate("Continue"); }
        };
      }
      sheet.querySelectorAll("[data-next-click]").forEach((button) => {
        button.onclick = () => sheet.querySelector(button.dataset.nextClick)?.click();
      });
      on("goal-next-failed", () => {
        const risks = sheet.querySelector("[data-sec-except]");
        showModal({
          title: "Choose how to proceed",
          body: UI.translate("Completed stages are kept. Security exceptions do not mark failed tests as passed."),
          fields: [{label: UI.translate("Next step"), type: "select", value: "checks", options: [
            ["checks", UI.translate("Inspect the failed checks")],
            ...(risks ? [["risk", UI.translate("Review security exceptions")]] : []),
            ["repair", UI.translate("Describe a repair or a constraint")],
          ]}],
          confirmLabel: "Continue",
          onSubmit: async ([choice]) => {
            if (choice === "repair") return setTimeout(() => sheet.querySelector('[data-grun-act="revise"]')?.click(), 0);
            const target = choice === "risk" ? risks : sheet.querySelector('[data-key="final-failures"]');
            if (choice === "checks") target.open = true;
            setTimeout(() => { target.focus(); target.scrollIntoView({block: "center"}); }, 0);
          },
        });
      });
      on("goal-review-plan", () => focusSection("goal-plan-heading", "goal-plan-details"));
      on("goal-restart-to-edit", () => sheet.querySelector('[data-grun-act="restart"]')?.click());
      on("goal-return-to-review", () => focusSection("goal-approve"));
      on("goal-return-to-setup", () => focusSection("goal-execution-heading"));
      on("goal-find-planner", () => focusSection("goal-planner-provider", "goal-planner-details"));
      on("goal-open-revision", () => {
        const field = document.getElementById("goal-change");
        const findings = goal.current_version === 1 ? goal.restarted_from?.review?.findings : null;
        if (field && !field.value.trim() && findings?.length) {
          field.value = `${UI.translate("Address these review findings before implementation.")}\n\n${findings.map((item) => `- ${item}`).join("\n")}`;
        }
        focusSection("goal-change", "goal-revision");
      });
      on("goal-enable-write", () => promptAuthorize(project, async () => {
        feedback = "Write authorization enabled.";
        if (await reload()) focusNextSetup();
      }));
      on("goal-make-git", async () => {
        if (busy) return;
        busy = true;
        writeEpoch += 1;
        feedback = "Creating the first Git commit…";
        draw();
        let made = null;
        try { made = await api(`/projects/${encodeURIComponent(project)}/git-baseline`, { method: "POST", body: { goal_id: goal.id } }); }
        catch (err) { toast(err.message, true); }
        const checked = await reload();
        busy = false;
        if (!stale(gen)) {
          const out = (made?.left_out || []).map((item) => item.path);
          feedback = !made ? "Could not create the first Git commit."
            : `${UI.translate("First Git commit saved ({n} files).").replace("{n}", made.files)}${out.length
              ? ` ${UI.translate("Left out because they look like keys, passwords or very large files: {names}").replace("{names}", out.join(", "))}` : ""}`;
          draw();
          if (checked && made) focusNextSetup();
        }
      });
      on("goal-check-git", async () => {
        if (busy) return;
        busy = true;
        writeEpoch += 1;
        feedback = "Checking Git…";
        draw();
        const checked = await reload();
        busy = false;
        if (!stale(gen)) {
          feedback = checked ? goal.role_settings.git_baseline
            ? "Git baseline found." : "No commit yet. Make the first commit and check again." : "Could not check Git. Try again.";
          draw();
          if (checked) focusNextSetup();
        }
      });
      sheet.querySelectorAll("[data-goal-fill-tool]").forEach((button) => {
        button.onclick = () => saveTools({
          roles: Object.fromEntries(chatgptRoles(goal).map((role) => [role.id, button.dataset.goalFillTool])),
        }, true);
      });
      on("goal-delete", () => confirmDeleteGoal(project, goal.id, goal.title, () => navTo(`/p/${encodeURIComponent(project)}/tasks`), !REMOVABLE_GOAL.includes(goal.state)));
      on("goal-rename", () => showModal({
        title: "Rename this work", body: "Only the name changes. The request and the plan stay as they were.",
        fields: [{ label: UI.translate("Name"), value: goal.title }], confirmLabel: "Rename",
        onSubmit: async ([title]) => { await api(`${path}/rename`, { method: "POST", body: { title } }); await reload(); },
      }));
      on("xp-use-reading", async () => {
        if (busy) return;
        busy = true;
        try {
          const made = await api(`${path}/use-reading`, {method:"POST",body:{run:goal.reading_update}});
          if (!stale(gen)) navTo(`/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(made.goal_id)}`);
        } catch(err) { toast(err.message,true); }
        finally { busy=false; }
      });
      const planCorrection = planner => {
        const start = async () => {
          if (busy || stale(gen)) return;
          busy = true;
          writeEpoch++;
          draw();
          try {
            if (planner) {
              const saved = await api(`${path}/role-settings`, {method:"POST", body:{planner}});
              if (stale(gen)) return;
              goal.role_settings = saved;
              planner = selectedTool(saved.planner) || planner;
            }
            await api(`${path}/plan`, {method:"POST", body:planner ? {provider:planner} : {}});
          } catch (err) { toast(err.message,true); }
          finally { busy = false; }
          if (!stale(gen)) await reload();
        };
        if (!goal.role_settings.project_writable) {
          promptAuthorize(project, start, "Allow AI to edit files in this project and start planning now. You can turn off writing on the project page.");
        } else start();
      };
      on("goal-plan", () => correctionDraft(goal) ? planCorrection(null) : call("/plan"));
      on("xp-plan-local", () => planCorrection(correctionPlanner));
      on("xp-copy-plan", async () => {
        const text = document.getElementById("xp-plan-message");
        try {
          await navigator.clipboard.writeText(text.textContent);
          toast(UI.translate("Copied. Paste it into ChatGPT and send."));
        } catch (_) {
          const range = document.createRange();
          range.selectNodeContents(text);
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
          toast(UI.translate("Copy the selected request and paste it into ChatGPT."));
        }
      });
      on("goal-revise", () => {
        const text = document.getElementById("goal-change").value.trim();
        if (!text) { toast("Describe what to change first.", true); return; }
        call("/plan", { change_request: text, base_version: goal.current_version });
      });
      on("goal-unlimit-time", async () => {
        const run = goal.goal_run;
        try {
          await api(`/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(run.id)}/extend-time`,
            { method: "POST", body: { stopped_at: run.updated, confirm: "EXTEND " + goal.id + " UNLIMITED" } });
          await reload();
        } catch (error) { toast(error.message, true); }
      });
      on("goal-extend-time", () => {
        const run = goal.goal_run;
        const challenge = "EXTEND " + goal.id + " 30";
        showModal({
          title: "Add 30 minutes and continue",
          body: "This grants 30 more minutes starting now. The limits on AI calls, tokens and attempts stay the same.",
          fields: [{ label: `${UI.translate("Type")} ${challenge} ${UI.translate("to confirm")}`, placeholder: challenge }],
          confirmLabel: "Continue",
          onSubmit: async ([typed]) => {
            if (typed !== challenge) throw new Error(UI.translate("Confirmation text did not match."));
            await api(`/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(run.id)}/extend-time`,
              { method: "POST", body: { stopped_at: run.updated, confirm: typed } });
            await reload();
          },
        });
      });
      on("goal-stop-plan", () => call("/plan/cancel"));
      function approvePlan() {
        const { version, sha256 } = goal.plan;
        const challenge = "APPROVE " + goal.id + " v" + version;
        const fields = [{ label: `${UI.translate("Type")} ${challenge} ${UI.translate("to confirm")}`, placeholder: challenge }];
        // A split asked for because a stage could not be finished: approving it is the one thing left to do.
        const run = goal.goal_run;
        const carryOn = Boolean((run?.split?.asked || designReview(run, goal)) && run.revision && !run.revision.problems.length);
        showModal({
          title: "Approve this plan",
          body: designReview(run, goal) ? "Approving this version continues work automatically. Completed stages stay done."
            : carryOn ? "Approve this version of the plan. The work then carries on with the small stages."
            : goal.goal_run
            ? "Approve this version of the plan. You can start or resume work separately."
            : "Approve this version of the plan. You will then see how to prepare and start execution.",
          fields,
          confirmLabel: "Approve",
          onSubmit: async ([typed]) => {
            if (typed !== challenge) throw new Error(UI.translate("Confirmation text did not match."));
            await api(`${path}/approve`, { method: "POST", body: { version, sha256, confirm: typed } });
            toast("Plan approved.");
            if (carryOn) {
              // The plan stays approved if this fails; the page then offers to resume.
              try {
                await api(`/projects/${encodeURIComponent(project)}/goal-runs/${encodeURIComponent(run.id)}/resume`, { method: "POST", body: { note: "" } });
              } catch (error) { toast(error.message, true); }
            }
            if (await reload() && !goal.goal_run) focusSection("goal-execution-heading");
          },
        });
      }
      on("goal-approve", approvePlan);
      on("goal-cancel", () => {
        showModal({
          title: "Cancel this work", body: "Cancelled work cannot be reopened. Its history is kept.",
          fields: [{ type: "textarea", label: UI.translate("Reason (optional)"), placeholder: "" }], confirmLabel: "Cancel work", danger: true,
          onSubmit: async ([reason]) => { await api(`${path}/cancel`, { method: "POST", body: { reason } }); await reload(); },
        });
      });
    }

    draw();
    if (correctionDraft(goal) && !plannerCanPlan(goal.role_settings) && ctx.signedInTools) {
      ctx.signedInTools(goal.role_settings).then(tools => {
        if (stale(gen) || busy || !correctionDraft(goal)) return;
        correctionPlanner = ["codex", "claude"].find(tool => tools[tool]) || "";
        if (correctionPlanner) draw();
      }).catch(() => {}); // Copying the ChatGPT request remains available offline.
    }
    const check = ctx.watchExperience(gen, path, fresh => {
      goal = fresh;
      draw();
      return goal.goal_run?.experience;
    });
    livePoll(gen, async () => {
      if (busy || check.active) return;
      const checkEpoch = check.epoch;
      const epoch = writeEpoch;
      const fresh = await api(path);
      const freshRuns = await phasesUi.load(path, fresh);
      if (stale(gen) || busy || epoch !== writeEpoch || checkEpoch !== check.epoch) return;
      if (signature(fresh, freshRuns) !== signature(goal, runs)) { goal = fresh; runs = freshRuns; draw(); }
      const shown = document.querySelector(".goal-usage");
      if (shown) showSpending(shown.parentElement, goal, goal.project_id);
    });
  }

  return { renderGoalDetail, renderBacklog };
};
