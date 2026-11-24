// One piece of work in detail (a Goal): the request, the plan, approval, the run and its steps. It lives
// under Tasks. Nothing here starts work by itself: approving a plan starts nothing, and a person (or
// ChatGPT, once the plan is approved) starts it. The page updates in place and never reloads.
// Everything that comes from the server is put into the page through esc(), or as an element's value.
window.cccGoals = function (ctx) {
  "use strict";
  const { api, esc, UI, layout, navTo, toast, showModal, parseRoute, stale, getGen, livePoll,
    morphContent, whenHtml, loadingView, errorView, promptAuthorize, editModelSettings, editWorkflowSteps } = ctx;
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
  const TOOLS = { chatgpt: "ChatGPT", codex: "Codex", claude: "Claude Code" };
  const localTool = (provider) => provider === "codex" || provider === "claude";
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

  function toolOptions(value, defaultLabel, includeChatGPT = false) {
    const tools = includeChatGPT ? ["codex", "claude", "chatgpt"] : ["codex", "claude"];
    return `<option value="">${esc(defaultLabel)}</option>${tools.map((tool) =>
      `<option value="${tool}"${value === tool ? " selected" : ""}>${esc(toolLabel(tool))}</option>`).join("")}`;
  }

  function workflowDefault(provider) {
    return UI.translate("Use workflow tool ({tool})").replace("{tool}", toolLabel(provider));
  }

  function plannerReady(settings) {
    return localTool(selectedTool(settings.planner) || settings.planner_default);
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
        workflows.has(phase.workflow)) && plannerReady(settings) },
      { id: "test", label: "Test command", done: settings.test_command_configured },
      { id: "git", label: "Git baseline", done: settings.git_baseline },
      { id: "access", label: "Write access", done: settings.project_writable },
    ];
  }

  function plannerHtml(goal, busy) {
    if (goal.goal_run || goal.state === "CANCELLED") return "";
    const settings = goal.role_settings;
    const ready = plannerReady(settings);
    const defaultLabel = localTool(settings.planner_default)
      ? UI.translate("Use project tool ({tool})").replace("{tool}", TOOLS[settings.planner_default])
      : UI.translate("Choose Codex or Claude Code");
    const last = goal.last_run;
    return `<section class="goal-actions goal-tools goal-planner" aria-labelledby="goal-planner-heading">
      <h2 id="goal-planner-heading" tabindex="-1">${T("Goal planning")}</h2>
      <label class="goal-tool-field" for="goal-planner-provider"><span>${T("Delivery PM")}</span>
        <select id="goal-planner-provider" aria-describedby="goal-planner-help"${busy || goal.live_run ? " disabled" : ""}>
          ${toolOptions(selectedTool(settings.planner), defaultLabel)}
        </select>
      </label>
      <p class="muted" id="goal-planner-help">${ready
        ? T("This tool drafts the plan and handles repairs for this goal.")
        : T("Choose a local AI tool to plan this goal. This setting is separate from the workflow.")}</p>
      ${settings.planner_runtime ? modelSettingsHtml(toolRuntime(settings.planner_runtime, settings.planner),
        'id="goal-planner-model"', UI.translate("Delivery PM"), busy || goal.live_run) : ""}
      ${last?.status === "FAILED" && !goal.live_run ? `<p class="goal-inline-error" role="alert">
        ${T(FAILURE[last.failure_kind] || FAILURE.ERROR)} ${last.error ? esc(UI.error(last.error)) : ""}
      </p>` : ""}
      ${goal.live_run ? `<div class="goal-working"><span class="status-dot pending"></span>
        <span role="status">${T("The Delivery PM is planning. This can take a few minutes.")}</span>
        <button class="btn small" id="goal-stop-plan" type="button"${busy ? " disabled" : ""}>${T("Stop planning")}</button></div>` : !goal.plan
        ? `<div class="goal-buttons"><button class="btn primary" id="goal-plan" type="button"${ready && !busy ? "" : " disabled"}>${T("Ask the Delivery PM to plan")}</button></div>`
        : ""}
    </section>`;
  }

  const roleName = (role) => role.custom ? role.name : UI.translate(role.name);

  function suggestedTest(goal) {
    const plan = goal.plan.plan;
    const commands = [...plan.final_acceptance, ...plan.phases.flatMap((phase) => phase.acceptance)]
      .filter(({ verify }) => verify.kind === "host_test" && verify.command?.length)
      .map(({ verify }) => JSON.stringify(verify.command));
    const unique = [...new Set(commands)];
    return unique.length === 1 ? JSON.parse(unique[0]) : null;
  }

  function testSetupHtml(goal, busy) {
    const suggested = suggestedTest(goal);
    return `<form id="goal-test-setup" class="goal-step-form">
      <p class="muted" id="goal-test-help">${T("Enter the command ccc-mcp should run to verify this project after each phase.")}</p>
      ${suggested ? `<div class="goal-suggested-test">
        <code data-no-i18n>${esc(suggested.join(" "))}</code>
        <button id="goal-fill-test" class="btn small quiet" type="button"${busy ? " disabled" : ""}>${T("Fill in the plan’s test command")}</button>
      </div>` : ""}
      <label for="goal-test-command">${T("Project test command")}</label>
      <div class="goal-setup-form">
        <input id="goal-test-command" aria-describedby="goal-test-help" type="text" class="mono" required
          autocomplete="off" spellcheck="false"${busy ? " disabled" : ""} />
        <button class="btn primary" type="submit"${busy ? " disabled" : ""}>${T("Save and continue")}</button>
      </div>
    </form>`;
  }

  function roleToolsHtml(goal, busy, readOnly = false) {
    const settings = goal.role_settings;
    if (!settings.workflows.length) return "";
    return `<details id="goal-phase-tools" class="goal-role-details">
        <summary>${T("Tools for this goal's phases")}</summary>
        <p class="muted">${readOnly ? T("These are the saved tools for this goal.") : `${T("Selections save automatically for this goal.")} ${T("Model and thinking level are optional.")}`}</p>
        ${settings.workflows.map((flow) => `<fieldset class="goal-role-group" data-key="goal-tool-flow-${esc(flow.group)}"${busy || readOnly ? " disabled" : ""}>
        <legend data-no-i18n>${esc(flow.builtin ? UI.translate(flow.name) : flow.name)}${flow.phase ? ` · ${esc(flow.phase)}` : ""}</legend>
        ${flow.roles.map((role) => {
          const runtime = toolRuntime(role, settings.roles[role.id]);
          return `<div class="goal-role-row" data-key="goal-tool-role-${esc(role.id)}">
          <label class="goal-tool-field">
            <span data-no-i18n>${esc(roleName(role))}</span>
            <select data-goal-role="${esc(role.id)}">${toolOptions(selectedTool(settings.roles[role.id]), workflowDefault(role.provider), true)}</select>
          </label>
          ${runtime.provider === "chatgpt" ? `<small class="muted">${T("Choose the model and thinking level in your ChatGPT conversation.")}</small>`
            : settings.available_providers ? modelSettingsHtml(runtime,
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
    if (next.id === "test") return step("Set the project test command", testSetupHtml(goal, busy));
    if (next.id === "git") return step("Create the first Git commit", `
      <p>${T("Git saves a starting point so the console can show what changed.")}</p>
      <ol class="goal-git-steps">
        <li>${T("Open this project’s folder in your Git app. Initialize a repository if it does not have one.")}</li>
        <li>${T("Review the files, then save the first commit.")}</li>
        <li>${T("Return here and select Check again.")}</li>
      </ol>
      <div class="goal-buttons">
        <button id="goal-check-git" class="btn primary" type="button"${disabled}>${T("Check again")}</button>
        <a class="btn" href="#/p/${encodeURIComponent(goal.project_id)}/overview">${T("View project folder path")}</a>
      </div>`);
    if (next.id === "access") return step("Allow this project to run", `
      <p>${T("Write access lets ccc-mcp edit the project and run its test command.")}</p>
      <div class="goal-buttons"><button class="btn primary" type="button" id="goal-enable-write"${disabled}>${T("Enable write")}</button></div>`);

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
              </div>
            </details>` : `<p>${T("The console will run the phases in order and verify their results with the project tests.")}</p>`}
        </div>`}
      </div>
      ${roleToolsHtml(goal, busy)}
    </section>`;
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
    return `<section class="goal-actions goal-launch goal-review" aria-labelledby="goal-review-heading">
      <h2 id="goal-review-heading" tabindex="-1">${T(copied ? "Review the restart plan" : "Review and approve the plan")}</h2>
      <p>${T(copied ? "The previous plan was copied into a new draft. You can revise it before approving."
        : "Review what the goal will deliver. Approving takes you to the setup and start controls.")}</p>
      ${findings.length ? `<div class="run-review-finding">
        <strong>${T("Why the previous run stopped")}</strong>${listHtml(findings)}
      </div>` : ""}
      <div class="goal-buttons">
        <button class="btn" id="goal-review-plan" type="button">${T("View plan")}</button>
        ${copied ? `<button class="btn ${findings.length ? "primary" : ""}" id="goal-open-revision" type="button">${T("Request a revision")}</button>` : ""}
        <button class="btn ${findings.length ? "" : "primary"}" id="goal-approve" type="button"${busy ? " disabled" : ""}>${T("Approve this plan")}</button>
      </div>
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
    return `
      <section class="goal-plan">
        <h2 id="goal-plan-heading" tabindex="-1">${T("The plan")} <small>${T("Version")} ${esc(plan.version)} · ${esc(body.phases.length)} ${T("phases")}</small></h2>
        ${goalRunUi.canRestart(goal.goal_run) ? `<div class="goal-buttons">
          <button id="goal-restart-to-edit" class="btn" type="button">${T("Restart to edit roles")}</button>
        </div>` : ""}
        <p>${esc(body.summary)}</p>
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
            <div class="muted">${T("Workflow")}: <span data-no-i18n>${esc(plan.teams?.[phase.workflow]?.builtin
                ? UI.translate(plan.teams[phase.workflow].name) : plan.teams?.[phase.workflow]?.name || phase.workflow)}</span>${phase.provider_hint ? ` · ${T("Suggested provider")}: ${esc(phase.provider_hint)}` : ""}</div>
            ${(goal.role_settings.phase_teams?.[phase.id] || []).length ? `
              <ol class="goal-phase-order" aria-label="${T("Role order")}">${goal.role_settings.phase_teams[phase.id].map((role) => `<li data-no-i18n>${esc(roleName(role))}</li>`).join("")}</ol>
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
        <p class="goal-budget muted">${T("Limits when a phase runs")}: ${esc(body.budget.max_attempts_per_phase)} ${T("tries per phase")}, ${esc(body.budget.max_agent_dispatches)} ${T("agent runs")}, ${esc(body.budget.max_wall_clock_minutes)} ${T("minutes")}. ${T("The program enforces these limits; a plan cannot switch them off.")}</p>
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
        `${d.message ? `<p>${esc(UI.translate(d.message))}</p>` : ""}<p class="muted">${T("Version")} ${esc(d.version)} · ${esc(d.phases)} ${T("phases")}${manual ? ` · ${T("written outside ccc-mcp, not by the Delivery PM")}` : ""}</p>`,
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
      ["Planning runs used", goal.limits.planning_runs_used + " / " + goal.limits.max_planning_runs]];
    return `<details class="goal-advanced"><summary>${T("Advanced")}</summary>
      <dl>${rows.map(([k, v]) => `<dt>${T(k)}</dt><dd class="mono">${esc(v)}</dd>`).join("")}</dl></details>`;
  }

  function actionsHtml(goal, busy) {
    if (goal.state === "CANCELLED") return "";
    const planning = Boolean(goal.live_run);
    const hasPlan = Boolean(goal.plan);
    const needsApproval = hasPlan && goal.approved_version !== goal.plan.version;
    const working = Boolean(goal.goal_run);                  // a goal run exists: it owns what happens next
    const revision = working ? "" : `<div class="goal-revision">
      <label for="goal-change">${T("Ask for changes")}</label>
      <textarea id="goal-change" rows="3" maxlength="4000" placeholder="${esc(UI.translate("For example: split the first phase, or add a security review."))}"></textarea>
      <div class="goal-buttons">
        <button class="btn" id="goal-revise" type="button"${!busy && plannerReady(goal.role_settings) ? "" : " disabled"}>${T("Ask the Delivery PM to revise")}</button>
      </div>
    </div>`;
    return `
      <section class="goal-actions">
        ${!planning && hasPlan ? `
            ${goal.state === "READY"
              ? `<details id="goal-revision"><summary>${T("Revise the approved plan")}</summary>${revision}</details>` : revision}
            ${working && needsApproval ? `<div class="goal-buttons"><button class="btn primary" id="goal-approve" type="button"${busy ? " disabled" : ""}>${T("Approve this plan")}</button></div>` : ""}
          ` : ""}
        <div class="goal-buttons end"><button class="btn danger small" id="goal-cancel" type="button">${T("Cancel goal")}</button></div>
      </section>`;
  }

  function signature(goal, runs) {
    return JSON.stringify([goal.state, goal.current_version, goal.events.length, goal.restart_draft_id, goalRunUi.signature(goal),
      goal.live_run && goal.live_run.status, goal.approved_version, goal.role_settings,
      (goal.phase_runs || []).map((r) => [r.id, r.status]), phasesUi.signature(runs || [])]);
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

    const pageHtml = () => `
        <div class="title-row"><div>
          <a class="muted" href="#/p/${encodeURIComponent(project)}/tasks">${T("All tasks")}</a>
          <h1 id="goal-heading" tabindex="-1"><span data-no-i18n>${esc(goal.title)}</span> ${statePill(goal.state)}
            <button type="button" class="btn small quiet" id="goal-rename">${T("Rename")}</button></h1>
          ${goal.state === "CANCELLED" ? `<div class="sub">${T(goal.next_action)}</div>` : ""}
          ${goal.restarted_from ? `<div class="sub"><a href="#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(goal.restarted_from.goal_id)}">${T("Previous execution")} <span class="mono">${esc(goal.restarted_from.goal_id)}</span></a></div>` : ""}</div></div>
        ${journeyHtml(goal)}
        ${reviewHtml(goal, busy)}
        ${executionHtml(goal, busy, feedback)}
        ${goal.goal_run ? goalRunUi.panelHtml(goal.goal_run, goal, runs) : ""}
        ${goal.approval ? `<details class="goal-page-details" id="goal-approval-record">
          <summary id="goal-approval-record-heading">${T("Plan approval")}</summary>
          <p>${T("You approved version")} ${esc(goal.approval.plan_version)} · ${whenHtml(goal.approval.created)}</p>
        </details>` : ""}
        ${setupRecordHtml(goal, busy)}
        ${goal.plan && !goal.live_run && !goal.goal_run && goal.state !== "CANCELLED"
          ? `<details class="goal-page-details" id="goal-planner-details"><summary>${T("Delivery PM settings")}</summary>${plannerHtml(goal, busy)}</details>`
          : plannerHtml(goal, busy)}
        ${goal.plan ? `<details class="goal-page-details" id="goal-plan-details"${goal.state === "AWAITING_APPROVAL" ? " open" : ""}>
          <summary>${T("Plan and phase details")}</summary>${planHtml(goal.plan, goal, busy)}
          ${goal.state === "AWAITING_APPROVAL" && !goal.goal_run
            ? `<div class="goal-buttons"><button id="goal-return-to-review" class="btn" type="button">${T("Back to plan approval")}</button></div>` : ""}
        </details>` : ""}
        <details class="goal-page-details" id="goal-history"><summary>${T("Request and activity")}</summary>
          <section class="chat-thread goal-thread" aria-label="${T("Conversation")}">${goal.events.map(eventHtml).join("")}</section>
        </details>
        ${runs.map(phasesUi.panelHtml).join("")}
        ${actionsHtml(goal, busy)}
        ${versionsHtml(goal)}
        ${advancedHtml(goal)}
      `;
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
        painted = true;
      }
      bind();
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
        if (advance && goal.state === "READY") focusNextSetup();
      }
    };

    function bind() {
      const on = (id, handler) => { const el = document.getElementById(id); if (el) el.onclick = handler; };
      const sheet = document.getElementById("sheet");
      phasesUi.bind(sheet, { project, reload, runs, focusSection });
      goalRunUi.bind(sheet, { goal, project, reload, focusSection, assisted: chatgptRoles(goal).length > 0 });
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
              else focusSection("goal-setup-record-heading", "goal-phase-tools");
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
      const planner = document.getElementById("goal-planner-provider");
      if (planner) {
        if (!busy) planner.value = selectedTool(goal.role_settings.planner);
        planner.onchange = () => saveTools({ planner: planner.value || null }, goal.state === "READY");
      }
      on("goal-planner-model", () => {
        const settings = goal.role_settings;
        editModelSettings(UI.translate("Delivery PM"), settings.available_providers,
          toolRuntime(settings.planner_runtime, settings.planner),
          (runtime) => saveTools({ planner: runtime }, false, true));
      });
      sheet.querySelectorAll("[data-goal-role]").forEach((select) => {
        const key = select.dataset.goalRole;
        if (!busy) select.value = selectedTool(goal.role_settings.roles[key]);
        select.onchange = () => saveTools({ roles: { [key]: select.value || null } });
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
      const testForm = document.getElementById("goal-test-setup");
      if (testForm) {
        const testField = document.getElementById("goal-test-command");
        const suggestion = suggestedTest(goal);
        on("goal-fill-test", () => {
          testField.value = suggestion.join(" ");
          testField.focus();
        });
        testForm.onsubmit = async (event) => {
          event.preventDefault();
          const typed = testField.value.trim();
          if (!typed) { testField.focus(); return; }
          if (busy) return;
          busy = true;
          writeEpoch += 1;
          feedback = "";
          draw();
          try {
            const command = suggestion?.join(" ") === typed ? suggestion : typed.split(/\s+/);
            await api(`/projects/${encodeURIComponent(project)}/config/test-command`, {
              method: "POST", body: { command },
            });
            feedback = "Test command saved.";
          } catch (err) {
            feedback = err.message;
            busy = false;
            if (!stale(gen)) draw();
            return;
          }
          if (!stale(gen)) document.getElementById("goal-execution-heading")?.focus({ preventScroll: true });
          busy = false;
          if (await reload()) focusNextSetup();
        };
      }
      on("goal-rename", () => showModal({
        title: "Rename this work", body: "Only the name changes. The request and the plan stay as they were.",
        fields: [{ label: UI.translate("Name"), value: goal.title }], confirmLabel: "Rename",
        onSubmit: async ([title]) => { await api(`${path}/rename`, { method: "POST", body: { title } }); await reload(); },
      }));
      on("goal-plan", () => call("/plan"));
      on("goal-revise", () => {
        const text = document.getElementById("goal-change").value.trim();
        if (!text) { toast("Describe what to change first.", true); return; }
        call("/plan", { change_request: text, base_version: goal.current_version });
      });
      on("goal-stop-plan", () => call("/plan/cancel"));
      on("goal-approve", () => {
        const { version, sha256 } = goal.plan;
        const challenge = "APPROVE " + goal.id + " v" + version;
        const fields = [{ label: `${UI.translate("Type")} ${challenge} ${UI.translate("to confirm")}`, placeholder: challenge }];
        showModal({
          title: "Approve this plan",
          body: goal.goal_run
            ? "Approve this version of the plan. You can start or resume work separately."
            : "Approve this version of the plan. You will then see how to prepare and start execution.",
          fields,
          confirmLabel: "Approve",
          onSubmit: async ([typed]) => {
            if (typed !== challenge) throw new Error(UI.translate("Confirmation text did not match."));
            await api(`${path}/approve`, { method: "POST", body: { version, sha256, confirm: typed } });
            toast("Plan approved.");
            if (await reload() && !goal.goal_run) focusSection("goal-execution-heading");
          },
        });
      });
      on("goal-cancel", () => {
        showModal({
          title: "Cancel this work", body: "Cancelled work cannot be reopened. Its history is kept.",
          fields: [{ label: UI.translate("Reason (optional)"), placeholder: "" }], confirmLabel: "Cancel work", danger: true,
          onSubmit: async ([reason]) => { await api(`${path}/cancel`, { method: "POST", body: { reason } }); await reload(); },
        });
      });
    }

    draw();
    livePoll(gen, async () => {
      if (busy) return;
      const epoch = writeEpoch;
      const fresh = await api(path);
      const freshRuns = await phasesUi.load(path, fresh);
      if (stale(gen) || busy || epoch !== writeEpoch) return;
      if (signature(fresh, freshRuns) !== signature(goal, runs)) { goal = fresh; runs = freshRuns; draw(); }
    });
  }

  return { renderGoalDetail };
};
