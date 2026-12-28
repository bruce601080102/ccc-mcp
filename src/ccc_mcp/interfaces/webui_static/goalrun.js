// Goal runs (Stage C), shown on a goal's page: the whole approved goal, phase by phase. The story is
// first ("phase 1 failed its test, the Delivery PM found the cause, the developer fixed it, phase 1
// passed, phase 2 started with what phase 1 delivered, the whole project was tested, the goal passed");
// ids, hashes and raw records are in the expandable evidence under it. Every limit shown is the
// whole goal's, not a phase's. Everything that comes from the server is put into the page through
// esc(), never as raw markup.
window.cccGoalRun = function (ctx) {
  "use strict";
  // Assigning onclick replaces the previous handler, so binding again after an in-place update never stacks them.
  const click = (element, handler) => { element.onclick = handler; };
  const { api, esc, UI, toast, showModal, whenHtml, navTo, automateDialog } = ctx;
  const T = (text) => esc(UI.translate(text));

  const RUN_STATE = {
    EXPERIENCE_RUNNING: ["accent", "EXPERIENCE_RUNNING"],
    DELIVERED_WITH_ISSUES: ["negative", "DELIVERED_WITH_ISSUES"],
    RUNNING: ["accent", "Working"],
    VERIFYING: ["accent", "Verifying the whole goal"],
    WAITING_USER: ["negative", "Waiting for you"],
    PAUSED: ["neutral", "Paused"],
    PASSED: ["positive", "Passed"],
    EXHAUSTED: ["negative", "Stopped: a limit was reached"],
    FAILED: ["negative", "Could not be completed"],
    CANCELLED: ["neutral", "Stopped by you"],
  };
  const PHASE_STATE = {
    READY: ["neutral", "Ready"],
    BLOCKED: ["neutral", "Waits for an earlier phase"],
    STARTING: ["accent", "Starting"],
    RUNNING: ["accent", "Working"],
    PAUSED: ["neutral", "Paused"],
    NEEDS_HUMAN: ["negative", "Waiting for you"],
    AWAITING_ACCEPTANCE: ["accent", "Waiting for your acceptance"],
    PASSED: ["positive", "Passed"],
    EXHAUSTED: ["negative", "Stopped: a limit was reached"],
    CANCELLED: ["neutral", "Stopped by you"],
  };
  const LIVE = ["RUNNING", "VERIFYING", "WAITING_USER", "PAUSED"];
  const ACTIVE = ["RUNNING", "VERIFYING"];
  // A stage stopped because an AI tool did not run (goal_orchestrator.TOOL_STOPS).
  const TOOL_STOPS = ["PM_QUOTA", "PM_UNAVAILABLE", "PM_TIMEOUT", "PM_INVALID_OUTPUT", "QUOTA_EXHAUSTED", "PROVIDER_UNAVAILABLE"];
  const PM_ROW = "__pm__";    // the Delivery PM's row in the change-tool dialog; no role can have this id
  const canRestart = (run) => Boolean(run && !LIVE.includes(run.status));
  const PROBLEM = {
    TREE_CHANGED: "The files changed after the last phase passed, outside any recorded run.",
    VISUAL_UNVERIFIED: "Run the first-use check again to verify the rendered pages.",
    UNREPORTED_FILES: "Some changed files were not reported by any phase.",
    HOST_TEST_SKIPPED: "The host test did not pass; you skipped it as a problem of this computer.",
    PROTECTED_PATHS: "Protected files differ from the last commit.",
    TESTS_REMOVED: "Test files that a phase reported are gone.",
    OPEN_REVIEW_FINDINGS: "There are unresolved review findings.",
    DEVIATION_ACKNOWLEDGED: "A phase was continued after protected files were changed.",
  };

  const agentName = (agent) => (agent === "codex" ? "Codex" : agent === "gemini" ? "Gemini CLI (Beta)" : agent === "claude" ? "Claude Code" : agent || "");
  const pill = (tone, label) => `<span class="pill ${tone}">${T(label)}</span>`;
  const statePill = (map, status) => { const [tone, label] = map[status] || ["neutral", status]; return pill(tone, label); };

  function notice(html, when, negative) {
    return `<div class="chat-system-entry ${negative ? "is-negative" : ""}"><div class="chat-notice"><span class="chat-notice-dot" aria-hidden="true"></span><span>${html}</span>${when ? ` <time>${whenHtml(when)}</time>` : ""}</div></div>`;
  }

  function codeBlock(text) {
    return `<pre class="phase-code mono">${esc(text)}</pre>`;
  }

  // ---- the story ---------------------------------------------------------------------------------

  function eventHtml(event, run) {
    const d = event.detail || {};
    const id = `<span class="mono">${esc(d.phase_id || "")}</span>`;
    switch (event.kind) {
      case "goal_run_started":
        return notice(`${T("You started the whole goal.")} ${esc((d.phases || []).length)} ${T("phases run one at a time, in the order their dependencies allow.")}`, event.created);
      case "phase_run_started":
        return notice(d.handoff_sha256
          ? `${T("Phase")} ${id} ${T("was started by the goal run, with what the earlier phases delivered.")}`
          : `${T("Phase")} ${id} ${T("was started by the goal run.")}`, event.created);
      case "goal_phase_recorded":
        return notice(`${T("Phase")} ${id} ${T("passed. Who did the work, the test result and the files were saved.")}`, event.created);
      case "goal_run_verifying":
        return notice(T("Every phase passed. The whole project is being tested again."), event.created);
      case "goal_verification_finished": {
        const text = {
          PASSED: "The whole project passed the host test.",
          FAILED: "The whole project failed the host test although every phase had passed.",
          NEEDS_PERSON: "The host test passed, but something needs your decision.",
          INTERRUPTED: "The final host test did not run to a result.",
        }[d.status];
        return notice(T(text || "The final verification finished."), event.created, d.status === "FAILED" || d.status === "INTERRUPTED");
      }
      case "goal_integration_requested":
        return notice(`${T("One integration fix was started inside the approved plan:")} <span class="mono">${esc(d.phase_id)}</span>`, event.created, true);
      case "goal_run_paused": return notice(T("The goal run was paused."), event.created);
      case "goal_run_resumed": return notice(T("The goal run was resumed."), event.created);
      case "goal_run_automated":
        return notice(`${T(d.scope === "stage" ? "You switched one stage to full auto." : "You switched this run to full auto.")} <span class="mono">${esc([d.tool, d.scope === "stage" ? d.phase_id : ""].filter(Boolean).join(" · "))}</span>`, event.created);
      case "goal_run_tools_switched":
        return notice(`${T("You changed the AI tools.")} <span class="mono">${esc(Object.entries(d.choices || {}).map(([role, value]) => `${role}: ${value.provider || value}`).join(" · "))}</span>`, event.created);
      case "goal_run_plan_adopted":
        return notice(`${T("The goal run continues under plan version")} ${esc(d.to_version)}, ${T("which you approved.")}`, event.created);
      case "goal_run_revision_requested":
        return notice(T("The Delivery PM was asked to draft a revised plan. Nothing changes until you approve it."), event.created);
      case "goal_run_recovered":
        return notice(T("The goal run was picked up again from its saved state."), event.created);
      case "goal_run_waiting_user":
      case "goal_run_exhausted":
      case "goal_run_failed":
        return notice(`${esc(UI.system(d.detail?.message || "The goal run stopped.", "The goal run stopped."))}`, event.created, true);
      case "goal_run_cancelled": return notice(T("The goal run was stopped."), event.created, true);
      case "goal_run_passed": return notice(T("The goal passed its final verification."), event.created);
      default: return "";
    }
  }

  function headline(run, phases) {
    if (run.delivery_state && run.delivery_state !== run.status) return T(run.delivery_state);
    const detail = run.detail || {};
    if (ACTIVE.includes(run.status)) {
      const current = run.current;
      if (run.status === "VERIFYING") return T("Every phase passed. The whole project is being verified.");
      const phase = phases.find((item) => item.id === current?.phase_run_id);
      if (phase?.host_test_running) {
        const last = phase.host_test_last_seconds;
        const took = Number.isInteger(last) ? " " + esc(UI.translate("The last test run took {time}.")
          .replace("{time}", last >= 60 ? UI.translate("{m} min {s} s").replace("{m}", Math.floor(last / 60)).replace("{s}", last % 60)
            : UI.translate("{s} s").replace("{s}", last))) : "";
        const limit = phase.host_test_limit_seconds;
        const cap = Number.isInteger(limit) ? " " + esc(UI.translate("It is stopped after {n} minutes.").replace("{n}", Math.round(limit / 60))) : "";
        const stage = phase.host_test_stage === "installing"
          ? "Installing the packages the project needs. The first run takes longer, often a few minutes."
          : phase.host_test_stage === "starting" ? "Preparing the host test." : "The project test is running.";
        return T(stage) + took + cap + " " + T("The next role starts once the tests pass.");
      }
      if (current && current.working) {
        const state = current.working.status === "QUEUED" ? "is queued for phase" : "is working on phase";
        return `${esc(agentName(current.working.agent))} · <span class="mono">${esc(current.working.role)}</span> ${T(state)} <span class="mono">${esc(current.phase_id)}</span>.`;
      }
      if (current?.handoff) {
        const done = current.handoff;
        const name = role => UI.translate(current.steps.find(s => s.role === role)?.name || role);
        const next = done.next_role ? UI.translate("{role} has not started yet.").replace("{role}", name(done.next_role))
          : UI.translate("Waiting for the final checks.");
        return esc(UI.translate("{role} submitted a report at {time}.").replace("{role}", name(done.role))
          .replace("{time}", new Date(done.finished).toLocaleString())) + " " + esc(next)
          + (done.simulated ? " " + T("The report mentions simulation. Unverified checks are still open.") : "");
      }
      if (run.stalled || phase?.stalled) return T("No active worker was detected. The last saved step is kept.");
      if (run.events.at(-1)?.kind === "goal_run_resumed") return T("Resume requested. Checking where work can continue.");
      if (current) return `${T("Phase")} <span class="mono">${esc(current.phase_id)}</span> ${T("is between two steps.")}`;
      return T("Choosing the next phase.");
    }
    if (run.status === "PAUSED") return T("Paused. Nothing new will start until you resume.");
    if (run.status === "PASSED") return T("The goal passed its final verification.");
    if (run.status === "CANCELLED") return T("You stopped this goal.");
    if (run.reason === "PHASE_CANCELLED") return T("Phase {phase} was stopped. The goal has ended.")
      .replace("{phase}", esc(detail.phase_id || ""));
    const why = run.reason_text || detail.message || "The goal run stopped.";
    const phase = detail.phase_id ? ` (${T("phase")} <span class="mono">${esc(detail.phase_id)}</span>)` : "";
    return `${esc(UI.system(why, "The goal run stopped."))}${phase}`;
  }

  // ---- the phases --------------------------------------------------------------------------------

  function phasesHtml(run, project) {
    // Phases that cannot start yet are one folded line, so what is happening now is not buried.
    const fold = run.phases.length > 3;
    const waiting = fold ? run.phases.filter((phase) => phase.state === "BLOCKED") : [];
    const passed = run.phases.filter((phase) => phase.state === "PASSED").length;
    const waitingHtml = waiting.length ? `<details class="goalrun-waiting"><summary>${esc(UI.translate("{n} phases are waiting for earlier ones").replace("{n}", waiting.length))}</summary>
      <ul>${waiting.map((phase) => `<li><span data-no-i18n>${esc(phase.title)}</span> <span class="pill neutral mono">${esc(phase.id)}</span>
        <span class="muted">${T("Waits for")} ${phase.waiting_for.map(esc).join(", ")}</span></li>`).join("")}</ul></details>` : "";
    return `<p class="goalrun-summary muted">${esc(UI.translate("{passed} of {total} phases passed").replace("{passed}", passed).replace("{total}", run.phases.length))}</p>
      <ol class="goal-phases goalrun-phases">${run.phases.filter((phase) => !waiting.includes(phase)).map((phase) => `
      <li class="goal-phase" data-grun-phase="${esc(phase.id)}">
        <div class="goal-phase-head">
          <strong>${esc(phase.title)}</strong>
          <span class="pill neutral mono">${esc(phase.id)}</span>
          ${phase.kind === "INTEGRATION" ? pill("accent", "Integration fix") : ""}
          ${phase.state === "CANCELLED" && phase.reason === "SUPERSEDED_BY_PLAN_REVISION" ? pill("neutral", "Stopped for plan revision") : statePill(PHASE_STATE, phase.state)}${phase.left_undone ? ` ${pill("warning", "Partly skipped")}` : ""}
          ${phase.attempts && phase.reason !== "MANUAL_CHECK" ? `<span class="muted">${T("Attempt")} ${esc(Math.max(phase.attempts.used, phase.state === "READY" ? 0 : 1))} / ${phase.attempts.max ? esc(phase.attempts.max) : T("no limit")}</span>` : ""}
          ${phase.recorded ? `<span class="muted">${T("evidence saved")}</span>` : ""}
          ${phase.working ? `<span class="muted">${esc(agentName(phase.working.agent))} · ${esc(phase.working.role)}</span>` : ""}
        </div>
        ${phase.state === "BLOCKED" && phase.waiting_for.length ? `<div class="muted">${T("Waits for")} ${phase.waiting_for.map(esc).join(", ")}</div>` : ""}
        ${phase.reason_text && ["EXHAUSTED"].includes(phase.state) ? `<div class="muted">${T(phase.reason_text)}</div>` : ""}
        ${phase.phase_run_id ? `<button class="btn small" data-phase-show="${esc(phase.phase_run_id)}" type="button">${T("Show what happened")}</button>` : ""}
        ${phase.task_id ? `<a class="btn small quiet" href="#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(phase.task_id)}">${T("Open the conversation")}</a>` : ""}
      </li>`).join("")}</ol>${waitingHtml}`;
  }

  // ---- the budget of the whole goal ------------------------------------------------------------------

  function meter(label, used, max, unit, unlimited) {
    if (unlimited) return `<div class="phase-meter"><span>${T(label)}</span><span class="mono">${esc(used)}${unit ? " " + T(unit) : ""} · ${T("no limit")}</span></div>`;
    const pct = max ? Math.min(100, Math.round((used / max) * 100)) : 0;
    return `<div class="phase-meter"><span>${T(label)}</span><span class="mono">${esc(used)} / ${esc(max)}${unit ? " " + T(unit) : ""}</span>
      <div class="phase-bar" aria-hidden="true"><div style="width:${pct}%"></div></div></div>`;
  }

  function budgetHtml(run) {
    const b = run.budget;
    const l = run.limits;
    return `<div class="phase-budget">
      ${meter("Agent runs (whole goal)", b.dispatches.used, b.dispatches.max, null, b.dispatches.unlimited)}
      ${meter("Minutes (whole goal)", b.minutes.used, b.minutes.max, null, b.minutes.unlimited)}
      <div class="muted">${T("Tries per phase")}: ${l.max_attempts_per_phase ? esc(l.max_attempts_per_phase) : T("no limit")}${b.dispatches.unlimited && b.minutes.unlimited ? "" : ` · ${T("Left")}: ${b.dispatches.unlimited ? T("no limit") : esc(b.dispatches.left)} ${T("agent runs")}, ${b.minutes.unlimited ? T("no limit") : esc(b.minutes.left)} ${T("minutes")}`}</div>
      ${b.dispatches.unlimited && b.minutes.unlimited ? "" : `<p class="muted">${T("These limits belong to the whole goal. Starting a new phase never adds to them, and resuming never adds to them.")}</p>`}
      <p class="muted">${T("Time counts while a phase works or the final verification runs. Waiting for you and a pause do not count; a computer that sleeps while the goal works does.")}</p>
      <p class="muted">${T("Tokens and cost: unknown. The providers' command-line tools do not report them.")}</p></div>`;
  }

  // ---- the final verification -------------------------------------------------------------------------

  function verificationHtml(run) {
    if (!run.verifications.length) return "";
    const [latest, ...earlier] = [...run.verifications].sort((a,b)=>b.seq-a.seq);
    function verification(v) {
      const e = v.evidence || {};
      const xp = v === latest ? run.experience : null;
      const fixes = !["FAILED", "RUNNING"].includes(v.status) && window.cccExperience.requiredFixes(xp);
      const pages = (kind) => !["done","reused"].includes(xp?.status) ? 0 :
        (xp.reading || []).filter(f => !f.error && (kind === "slides" ? /\.(pptx|key)$/i :
          kind === "document" ? /\.(docx|pages|pdf)$/i : /$^/).test(f.name))
          .reduce((n,f)=>n+(f.seen?.length || 0),0);
      // Older plans counted a headless rendering tool as a second, web deliverable.
      const documentsOnly = xp?.web === false && xp.documents?.length && (pages("slides") || pages("document"));
      const checks = (e.visual || []).filter(c => !(documentsOnly && c.kind === "ui" && !c.evidence?.length));
      const covered = checks.length && checks.every(c => pages(c.kind) || c.evidence?.length);
      const host = e.host_test || {};
      const tone = v.status === "PASSED" ? "positive" : v.status === "RUNNING" ? "accent" : "negative";
      const problems = (e.problems || []).filter(p=>p.code !== "VISUAL_UNVERIFIED" || !covered).map((p) => `<li>${T(PROBLEM[p.code] || p.code)} <span class="muted">${p.detail ? esc(UI.system(p.detail, "Details are available in the technical record.")) : ""}</span></li>`).join("");
      const criteria = (e.criteria || []).map((c) => `<li>${esc(c.statement)} ${pill(c.coverage === "host_test" ? "positive" : "neutral", c.coverage === "host_test" ? "Checked by the host test" : "Needs you")}</li>`).join("");
      return `<div class="goalrun-verification">
        <p>${T("Check")} ${esc(v.seq)}: ${fixes ? pill("negative","Needs correction") : pill(tone, v.status === "PASSED" ? "Passed" : v.status === "FAILED" ? "Failed" : v.status === "NEEDS_PERSON" ? "Needs you" : v.status === "RUNNING" ? "Working" : "No result")}
        <span class="muted">${fixes ? esc(fixes) : v.outcome ? T(v.outcome) : ""}</span></p>
        ${host.command ? `<p class="mono">${esc((host.command || []).join(" "))} · ${host.passed ? T("passed") : T("did not pass")}</p>` : ""}
        ${checks.map(check => pages(check.kind) ? `<p>${T("The reading check reviewed {n} pages.").replace("{n}",pages(check.kind))}</p>` : `<p>${T("Rendered previews seen")} · ${esc(check.kind)} · ${esc(check.evidence.at(-1)?.views || 0)}</p>`).join("")}
        ${problems ? `<ul>${problems}</ul>` : ""}
        ${criteria ? `<h4>${T("Final criteria")}</h4><ul class="goal-criteria">${criteria}</ul>` : ""}
        ${host.stdout || host.stderr ? `<details><summary>${T("Host test output")}</summary>${codeBlock((host.stdout || "") + (host.stderr ? "\n" + host.stderr : ""))}</details>` : ""}
      </div>`;
    }
    return `<h3>${T("Final verification")}</h3>` + verification(latest) +
      (earlier.length ? `<details><summary>${T("Previous verification results")}</summary>${earlier.map(verification).join("")}</details>` : "");
  }

  function evidenceHtml(run) {
    const rows = [["Goal run", run.id], ["Plan version", run.plan_version], ["Plan hash (sha256)", run.plan_sha256],
      ["Approval", run.approval_id], ["Test command", (run.test_command || []).join(" ")],
      ["Starting point (git)", (run.base && run.base.head) || "—"], ["Supervisor process", run.supervisor_alive ? "running" : "none right now"]];
    const ledger = run.ledger.map((r) => `<li class="mono">${esc(r.phase_id)} · ${esc(r.task_id)} · ${T("evidence hash")} ${esc(r.evidence_sha256)}
      <details><summary>${T("What was saved")}</summary>${codeBlock(JSON.stringify(r.evidence, null, 2))}</details>
      ${r.handoff ? `<details><summary>${T("Context given to the next phase")}</summary>${codeBlock(r.handoff)}</details>` : ""}</li>`).join("");
    return `<details class="goal-advanced phase-evidence"><summary>${T("Technical evidence")}</summary>
      <dl>${rows.map(([k, v]) => `<dt>${T(k)}</dt><dd class="mono">${esc(v)}</dd>`).join("")}</dl>
      ${ledger ? `<h4>${T("Passed phases")}</h4><ul>${ledger}</ul>` : ""}
      <h4>${T("Record")}</h4>${codeBlock(run.events.map((e) => [e.created, e.kind, e.actor].join("  ")).join("\n"))}</details>`;
  }

  // ---- controls ------------------------------------------------------------------------------------

  function controlsHtml(run, goal) {
    if (canRestart(run)) {
      const label = goal.restart_draft_id ? "Open the retry" : run.status === "PASSED" ? "Run again" : "Try again";
      const rest = run.actions.includes("continue_rest") || (run.newer_stages?.length && goal.restart_draft_id)
        ? `<button class="btn primary" data-grun-act="restart-rest" type="button">${T(run.newer_stages?.length ? (goal.restart_draft_id ? "Open the new goal" : "Make a new goal for these stages") : "Continue with the stages that are left")}</button>` : "";
      return `<div class="goal-buttons">${rest}<button class="btn" data-grun-act="restart" type="button">${T(label)}</button></div>`;
    }
    const buttons = [];
    const has = (name) => run.actions.includes(name);
    const planning = Boolean(goal.live_run);
    const revised = goal.plan && goal.plan.version !== run.plan_version;
    const brokenRevision = Boolean(run.revision && run.revision.problems.length);
    if (has("pause")) buttons.push(`<button class="btn" data-grun-act="pause" type="button">${T("Pause")}</button>`);
    const approvedRevision = revised && goal.approved_version === goal.plan.version;
    // Resume only when it can work: not while a plan is being written, and not for a plan the run cannot use.
    if (!planning && !brokenRevision && ((!revised && has("resume")) || (approvedRevision && run.status === "WAITING_USER" && run.reason !== "CHATGPT_HANDOFF"))) buttons.push(`<button class="btn primary" data-grun-act="resume" type="button">${T("Resume")}</button>`);
    if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.phase_reason === "COMMENT_REVIEW_NEEDED" && has("resume")) buttons.push(`<button class="btn primary" data-grun-act="accept-files" type="button">${T("I looked at the files: continue")}</button>`);
    if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.phase_reason === "TASK_NEEDS_DECISION" && ["RD", "SD/RD"].includes(run.detail.asked_role) && has("resume")) buttons.push(`<button class="btn" data-grun-act="take-as-is" type="button">${T("Skip what is not done, test the rest")}</button>`);
    if (run.reason === "PHASE_NEEDS_PERSON" && run.detail?.phase_reason === "PLAN_REVIEW_NEEDED" && run.detail.asked_role && has("resume")) buttons.push(`<button class="btn" data-grun-act="take-as-is" type="button">${T("Go on without answering")}</button>`);
    // The waiting ChatGPT step was given a tool on this computer: running it is a press of its own.
    const handoffRole = run.reason === "CHATGPT_HANDOFF" && run.chatgpt_handoff && (run.run_roles || []).find((item) => item.id === run.chatgpt_handoff.role);
    if (has("switch_tools") && handoffRole && handoffRole.provider !== "chatgpt") buttons.push(`<button class="btn" data-grun-act="run-handoff" type="button">${T("Run this step with the new tool")}</button>`);
    if (has("switch_tools") && !planning && run.run_roles?.length) buttons.push(`<button class="btn" data-grun-act="switch-tools" type="button">${T("Change AI tool")}</button>`);
    if (has("automate")) {
      const installed = goal.role_settings.tools || {};
      for (const [tool, label, ready] of [["codex", "Full auto with Codex", installed.codex],
        ["claude", "Full auto with Claude Code", installed.claude],
        ["gemini", "Full auto with Gemini CLI", installed.gemini],
        ["mixed", "Choose a CLI for each role", [installed.codex, installed.claude, installed.gemini].filter(Boolean).length > 1]]) {
        if (ready) buttons.push(`<button class="btn" data-grun-act="automate" data-tool="${tool}" type="button">${T(label)}</button>`);
      }
    }
    if (has("continue_rest")) buttons.push(`<button class="btn primary" data-grun-act="restart-rest" type="button">${T("Continue with the stages that are left")}</button>`);
    if (has("accept") && !planning) buttons.push(`<button class="btn primary" data-grun-act="accept" type="button">${T(run.detail?.exception ? "Review remaining checks" : "Review and accept the result")}</button>`);
    // With a new draft on the table the same request is a reply to it: ask, or say what to change.
    if (has("revise") && !planning) buttons.push(`<button class="btn ${run.reason === "PRE_IMPLEMENTATION_REVIEW" && !revised ? "primary" : ""}" data-grun-act="revise" type="button">${T(revised && !brokenRevision ? "Keep discussing the plan" : "Ask the Delivery PM for a revised plan")}</button>`);
    if (run.stalled) buttons.push(`<button class="btn" data-grun-act="check-status" type="button">${T("Check status only")}</button>`);
    if (run.stalled) buttons.push(`<button class="btn" data-grun-act="recover" type="button">${T("Continue from saved progress")}</button>`);
    buttons.push(`<button class="btn danger small" data-grun-act="cancel" type="button">${T("Stop the whole goal")}</button>`);
    return `<div class="goal-buttons">${buttons.join("")}</div>`;
  }

  function handoffHtml(run, goal) {
    const handoff = run.chatgpt_handoff;
    if (!handoff) return "";
    const match = goal.role_settings.workflows.flatMap((flow) => flow.roles).find((role) => role.id === handoff.role);
    const role = match ? (match.custom ? match.name : UI.translate(match.name)) : handoff.role;
    const phase = run.phases.find((item) => item.id === handoff.phase_id);
    return `<section class="goalrun-handoff goal-current-step" data-key="handoff-${esc(handoff.execution_id)}" aria-labelledby="goalrun-handoff-title">
      <h3 id="goalrun-handoff-title">${T("Continue this step in ChatGPT")}</h3>
      <p class="muted" data-no-i18n>${esc(phase?.title || handoff.phase_id)} · ${esc(role)}</p>
      <ol class="goal-git-steps">
        <li>${T("Copy the handoff prompt below.")}</li>
        <li>${T("Open a ChatGPT conversation with the MemoWagon connection selected. Choose your model and thinking level there, then paste and send the prompt.")}</li>
        <li>${T("Return to this page. The goal resumes automatically once ChatGPT submits its result.")}</li>
      </ol>
      <div class="goal-buttons"><button class="btn primary" type="button" id="goalrun-copy-handoff">${T("Copy ChatGPT handoff prompt")}</button></div>
      <textarea id="goalrun-handoff-text" aria-label="${T("ChatGPT handoff prompt")}" rows="5" readonly hidden></textarea>
    </section>`;
  }

  function panelHtml(run, goal, phases) {
    const phase = phases.find((item) => item.id === run.detail?.phase_run_id);
    const blocker = phase?.review_blocker;
    const lastResume = run.events.findLast((event) => event.kind === "goal_run_resumed");
    const stoppedAfterResume = run.reason === "PHASE_CANCELLED" && lastResume && phase?.finished < lastResume.created &&
      !phases.some((item) => item.executions.some((execution) => execution.created >= lastResume.created));
    const newer = goal.plan && goal.plan.version !== run.plan_version;
    const ended = ["PASSED", "EXHAUSTED", "FAILED", "CANCELLED"].includes(run.status);
    const waitingForPlan = !ended && (goal.live_run || newer);
    const revising = Boolean(waitingForPlan);
    return `<section class="goal-plan goal-run" data-grun="${esc(run.id)}">
      <h2 id="goal-run-heading" tabindex="-1">${T("Execution progress")} ${run.stalled ? pill("negative", "Not moving") : statePill(RUN_STATE, run.delivery_state || run.status)}</h2>
      ${run.chatgpt_handoff && run.reason === "CHATGPT_HANDOFF" ? handoffHtml(run, goal) : `<div class="run-status-summary">
        <div role="status" aria-live="polite" aria-atomic="true">
          <p class="run-status-message">${revising
            ? T(goal.live_run ? "Waiting for the new plan. Nothing is running." : "Nothing is running. The old phase was stopped; the run continues under the new plan once you resume.")
            : headline(run, phases)}</p>
          ${stoppedAfterResume ? `<p class="muted">${T("The last resume did not start a new agent run.")}</p>` : ""}
        </div>
        ${blocker && run.status === "WAITING_USER" && !revising ? `<details class="run-review-finding">
          <summary>${T("What the reviewer found")}${blocker.findings?.length ? ` (${esc(blocker.findings.length)})` : ""}</summary>
          ${blocker.findings?.length ? `<ul>${blocker.findings.slice(0, 2).map((item) => `<li data-no-i18n>${esc(item)}</li>`).join("")}</ul>` : ""}
          <p>${T("Development did not start. The project test did not run.")}</p>
          ${waitingForPlan ? "" : `<p>${T("Ask for a revised plan, then review and approve it before resuming.")}</p>`}
        </details>` : ""}
      </div>`}
      ${window.cccExperience.html(goal.project_id, run.experience, esc)}
      ${phasesHtml(run, goal.project_id)}
      <details class="goalrun-actions"><summary>${T("Other actions")}</summary>${controlsHtml(run, goal)}</details>
      <details class="phase-history"><summary>${T("Execution history")}</summary>
        <section class="chat-thread phase-thread">${run.events.map((e) => eventHtml(e, run)).join("")}</section>
        ${budgetHtml(run)}
        <p class="muted">${T("A phase starts by itself when the ones it depends on have passed. Nothing is committed, pushed or released, and no limit is raised by the goal run.")}</p>
        <p class="muted">${T("The goal keeps going without this page. If every process dies, it waits until the console starts again or you pick it up.")}</p>
      </details>
      ${verificationHtml(run)}
      ${evidenceHtml(run)}</section>`;
  }

  // ---- what the plan list needs -------------------------------------------------------------------------

  function signature(goal) {
    const run = goal.goal_run;
    if (!run) return "";
    return JSON.stringify([run.status, run.experience, run.reason, run.plan_version, run.events.length, run.stalled, (run.issues || []).map(i => [i.id, i.progress]),
      run.security?.state, run.security?.exceptions?.map(r => r.id), run.security?.items?.map(i => [i.id, i.progress]), run.current?.handoff, run.current?.working?.status, run.chatgpt_handoff?.execution_id,
      run.phases.map((p) => [p.id, p.state, p.attempts && p.attempts.used, p.working && p.working.role]),
      run.budget.dispatches.used, run.budget.minutes.used, run.verifications.map((v) => v.status),
      run.final_test?.host_test_stage, run.final_test?.host_test_live?.updated]);
  }

  // ---- buttons ------------------------------------------------------------------------------------------

  function bind(root, env) {
    const { goal, project, reload, focusSection, assisted, sendBackTo, askedRole } = env;
    const base = `/projects/${encodeURIComponent(project)}`;
    const start = document.getElementById("goalrun-start");
    if (start) {
      click(start, () => showModal({
        title: "Start execution",
        body: assisted
          ? "This goal uses ChatGPT for some roles. When one is ready, copy its prompt into a ChatGPT conversation with the MemoWagon connection selected. The goal resumes when ChatGPT submits the result. The AI chooses relevant checks for each phase."
          : "The developer roles will change project files. The AI chooses relevant checks for each phase. One set of limits (agent runs and minutes) covers the whole goal. Nothing is committed, pushed or released.",
        confirmLabel: "Start execution",
        onSubmit: async () => {
          await api(`${base}/goals/${encodeURIComponent(goal.id)}/run`, { method: "POST", body: { allow_chatgpt: assisted, confirm_each_phase: env.confirmEach ? env.confirmEach() : false, security_review: env.securityReview ? env.securityReview() : false } });
          toast("The goal is running.");
          if (await reload()) focusSection("goal-next-title");
        },
      }));
    }
    const run = goal.goal_run;
    if (!run) return;
    const copy = document.getElementById("goalrun-copy-handoff");
    if (copy) click(copy, async () => {
      const { task_id, execution_id } = run.chatgpt_handoff;
      try {
        const handoff = await api(`${base}/tasks/${encodeURIComponent(task_id)}/handoff`);
        if (handoff.execution_id !== execution_id || !handoff.chatgpt_prompt) {
          toast("The handoff has changed. Check the latest execution progress.");
          await reload();
          return;
        }
        try {
          await navigator.clipboard.writeText(handoff.chatgpt_prompt);
          toast("Prompt copied.");
        } catch {
          const field = document.getElementById("goalrun-handoff-text");
          if (!copy.isConnected || !field) return;
          field.value = handoff.chatgpt_prompt;
          field.hidden = false;
          field.focus();
          field.select();
          toast("Could not copy. Select the text and copy it manually.", true);
        }
      } catch (err) {
        toast(err.message, true);
        await reload();
      }
    });
    const url = (action) => `${base}/goal-runs/${encodeURIComponent(run.id)}/${action}`;
    // The box of problems on the page and the main button are one send: what is in the box goes with the answer.
    const picks = () => (ctx.boxPicks ? ctx.boxPicks(run.id) : []);
    const sendWithBox = async (note) => {
      const answers = picks();
      if (!answers.length) return api(url("resume"), { method: "POST", body: { note } });
      const sent = await api(url("solve"), { method: "POST", body: { answers, note } });
      ctx.boxClear(run.id);
      return sent;
    };
    const askResume = (options) => {
      const ids = new Set(picks().map((pick) => pick.id));
      const cards = (run.issues || []).filter((item) => ids.has(item.id));
      const along = cards.length ? [UI.translate("These problems from the box on the right are sent together with it:"),
        ...cards.map((item) => "• " + item.text.slice(0, 140))].join("\n") : "";
      return showModal({ ...options, body: [UI.translate(options.body), along].filter(Boolean).join("\n\n") });
    };
    const send = async (target, body) => {
      try { await api(target, { method: "POST", body: body || {} }); }
      catch (err) { toast(err.message, true); }
      await reload();
    };
    root.querySelectorAll("[data-grun-act]").forEach((button) => {
      click(button, () => {
        const act = button.dataset.grunAct;
        if (act === "restart") {
          const open = (id) => navTo(`/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(id)}`);
          if (goal.restart_draft_id) { open(goal.restart_draft_id); return; }
          showModal({
            title: "Try again",
            body: "This makes a new draft with the same request, plan and tool choices. You will confirm it once on the next page (Approve and start). Files already written stay as they are.",
            confirmLabel: "Prepare the retry",
            pendingLabel: "Preparing the retry…",
            onSubmit: () => api(`${base}/goals/${encodeURIComponent(goal.id)}/restart`, { method: "POST", body: {} }),
            onSuccess: ({ id }) => open(id),
          });
        } else if (act === "automate") {
          const tool = button.dataset.tool;
          const name = { codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)", mixed: UI.translate("Choose a CLI for each role") }[tool];
          const documents = (goal.plan?.plan?.phases || []).every((phase) => phase.workflow === "spec");
          const lines = [
            UI.translate("The roles ChatGPT plays are run by {tool} on this computer instead, so there is nothing to copy and paste. It uses your quota there and changes the project's files.").replace("{tool}", name),
            UI.translate("It still stops when something needs your judgement: a failure, a file only you can check, or criteria only a person can accept."),
          ];
          if (documents) lines.push(UI.translate("This goal writes documents, which no test can check, so each stage still waits for you to accept it."));
          const roles = (run.chatgpt_roles || []).map((role) => ({
            id: role.id, name: role.custom ? role.name : UI.translate(role.name), thisStage: role.this_stage }));
          // One dialog: what the switch does, for which stages, and what runs each role.
          automateDialog({
            title: UI.translate("Full auto with {tool}").replace("{tool}", name),
            intro: lines.map((line) => `<p>${esc(line)}</p>`).join(""),
            tool, roles, canStage: roles.some((role) => role.thisStage),
            tools: ["codex", "claude", "gemini"].filter((item) => goal.role_settings.tools?.[item]),
            availableProviders: goal.role_settings.available_providers,
          }, async (choice) => {
            await api(url("automate"), { method: "POST", body: choice });
            if (await reload()) focusSection("goal-next-title");
          });
        } else if (act === "run-handoff") {
          const role = (run.run_roles || []).find((item) => item.id === run.chatgpt_handoff?.role);
          if (!role) return;
          api(url("tools"), { method: "POST", body: { start: true, roles: { [role.id]: { provider: role.provider,
            ...(role.model ? { model: role.model } : {}), ...(role.effort ? { effort: role.effort } : {}) } } } })
            .then(async () => { toast("Continuing."); await reload(); })
            .catch((error) => toast(error.message, true));
        } else if (act === "switch-tools") {
          const now = run.run_roles || [];
          const local = ["codex", "claude", "gemini"].filter((item) => goal.role_settings.tools?.[item]);
          // The Delivery PM comes first. ChatGPT for it means no analysis: the findings go to the writer.
          // After its tool failed, another one is chosen to begin with.
          const failed = String(run.detail?.phase_reason || "").startsWith("PM_");
          const usingChatGpt = now.length && now.every((role) => role.provider === "chatgpt");
          const other = usingChatGpt ? "chatgpt" : local.find((item) => item !== run.pm_tool?.provider) || "chatgpt";
          const pm = [{ id: PM_ROW, name: "Delivery PM", provider: run.pm_tool?.provider,
            model: run.pm_tool?.model, effort: run.pm_tool?.effort,
            suggest: failed ? other : undefined, tools: local.concat("chatgpt"),
            labels: { chatgpt: UI.translate("ChatGPT (no analysis)") } }];
          const roles = pm.concat(now.map((role) => ({
            id: role.id, name: role.custom ? role.name : UI.translate(role.name), thisStage: role.this_stage,
            provider: role.provider, model: role.model, effort: role.effort })));
          automateDialog({
            title: UI.translate("Change AI tool"),
            intro: [
              UI.translate("Applies from the next step on, to the stages that are left. A role you leave as it is keeps its current settings. With ChatGPT you copy and paste each of its steps."),
              UI.translate("Saving only saves: nothing starts until you press the next step yourself."),
              UI.translate("Your choices are saved: they are shown here next time, and become this project's defaults for new work."),
              UI.translate("The Delivery PM turns a failure into instructions. With ChatGPT it does no analysis: the reviewer's findings and the test output go straight to the writer. Writing a new plan still needs Codex, Claude Code or Gemini CLI."),
            ].map((line) => `<p>${esc(line)}</p>`).join(""),
            tool: "mixed", roles, tools: local.concat(goal.role_settings.builtin_models?.length ? ["copilot", "chatgpt"] : ["chatgpt"]), scoped: false, confirmLabel: "Save",
            availableProviders: goal.role_settings.available_providers,
          }, async (choice) => {
            // Only what the person actually changed, so an untouched role keeps its model and thinking level.
            const changed = {};
            for (const [id, value] of Object.entries(choice.roles)) {
              const was = roles.find((role) => role.id === id) || {};
              if (value.provider === was.provider && (value.model || null) === (was.model || null)
                  && (value.effort || null) === (was.effort || null)) continue;
              // Choosing Default over a saved model is a change too, and has to be said.
              changed[id] = { provider: value.provider,
                ...(value.model || was.model ? { model: value.model || null } : {}),
                ...(value.effort || was.effort ? { effort: value.effort || null } : {}) };
            }
            // Saving with nothing changed saves what is shown, so it becomes the project's default too: never a
            // dead end.
            const { [PM_ROW]: pmChoice, ...edited } = changed;
            const byRole = Object.keys(changed).length ? edited
              : Object.fromEntries(roles.filter((role) => role.id !== PM_ROW).map((role) => [role.id, {
                provider: role.provider, ...(role.model ? { model: role.model } : {}), ...(role.effort ? { effort: role.effort } : {}) }]));
            const changedNow = Object.keys(byRole).length || pmChoice
              ? await api(url("tools"), { method: "POST", body: { roles: byRole, ...(pmChoice ? { pm: pmChoice } : {}) } }) : null;
            toast(changedNow?.running_role ? "The tools were changed. The step working now finishes first; the new tool is used from the next step."
              : run.status === "RUNNING" ? "Saved." : "Saved. Nothing runs until you press the next step.");
            if (await reload()) focusSection("goal-next-title");
            // The step working now still uses the old tool: offer to do it again with the new one right away.
            if (changedNow?.stale) {
              const mine = byRole[changedNow.running_role];
              showModal({
                title: "The step that is working still uses the old tool",
                body: UI.translate("Your change is saved, but a step that has already started finishes with the tool it began with. To use the new tool now, MemoWagon can stop that step and do it again from the files as they are now. What it already wrote stays. This takes a short moment."),
                confirmLabel: "Stop it and redo it with the new tool", pendingLabel: "Redoing…", cancelLabel: "Keep waiting for it",
                onSubmit: async () => {
                  const done = await api(url("tools"), { method: "POST", body: { redo_now: true, roles: { [changedNow.running_role]: mine } } });
                  toast(done.redone ? "Done: the step is running again with the new tool." : "The step is stopping. Press the green button when the page asks.");
                  return await reload();
                },
                onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
              });
            }
          });
        } else if (act === "restart-rest") {
          const open = (id) => navTo(`/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(id)}`);
          if (goal.restart_draft_id) { open(goal.restart_draft_id); return; }
          const kept = (run.phases || []).filter((phase) => phase.state === "PASSED").map((phase) => phase.id).join(", ");
          showModal({
            title: run.newer_stages?.length ? "Make a new goal for these stages" : "Continue with the stages that are left",
            body: (run.reason === "DISPATCH_BUDGET" ? UI.translate("The new draft removes the AI call limit.") + " " : "") + UI.translate("This makes a new draft with only the stages that did not pass. Stages {kept} are kept and not run again; their files stay in the project. You approve the new draft once on the next page. The same limits start over for this draft, including any unlimited settings.").replace("{kept}", kept),
            confirmLabel: "Prepare the draft", pendingLabel: "Preparing the draft…",
            onSubmit: () => api(`${base}/goals/${encodeURIComponent(goal.id)}/restart`, { method: "POST", body: { continue_rest: true, remove_dispatch_limit: run.reason === "DISPATCH_BUDGET" } }),
            onSuccess: ({ id }) => open(id),
          });
        } else if (act === "accept-files") {
          const files = run.detail?.files || [];
          showModal({
            title: "Accept these changes",
            body: [UI.translate((run.detail?.removed || []).length
              ? "Some comments are gone from these files. You looked at the changes and accept them. The developer's result is kept and the phase goes on from there. This is written to the history."
              : "MemoWagon could not check whether these existing files lost comments. You looked at the changes and accept them. The developer's result is kept and the phase goes on from there. This is written to the history."),
              files.join("\n"), (run.detail?.removed || []).join("\n")].filter(Boolean).join("\n\n"),
            fields: [{ type: "textarea", label: UI.translate("A note for the history (optional)"), placeholder: "" }],
            confirmLabel: "Accept and continue", pendingLabel: "Continuing…",
            onSubmit: async ([note]) => { await api(url("resume"), { method: "POST", body: { note: (note || "").trim(), acknowledge: "comment-review" } }); return await reload(); },
            onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
          });
        } else if (act === "take-as-is") {
          const missing = run.detail?.risks || [];
          const planning = run.detail?.phase_reason === "PLAN_REVIEW_NEEDED";
          showModal({
            title: planning ? "Go on without answering" : "Skip what is not done, test the rest",
            // Plain text for the dialog, which escapes the whole of it: joined, never templated.
            body: [UI.translate(planning
              ? "The team designs and builds the approved stage without these answers. What has no approved answer stays blocked and is listed as a risk. The host test and the review still run, and you still accept the stage at the end."
              : "Skipping does not finish it. What is listed below stays not done even if the tests pass, and the stage is marked as partly done. The host test and the review still run. You still accept the stage at the end."),
              missing.length ? [UI.translate("What is missing or at risk"), ...missing.map((item) => "• " + item)].join("\n") : ""].filter(Boolean).join("\n\n"),
            fields: [{ type: "textarea", label: UI.translate("A note for the history (optional)"), placeholder: "" }],
            confirmLabel: planning ? "Go on without answering" : "Go on to test and review", pendingLabel: "Continuing…",
            onSubmit: async ([note]) => { await api(url("resume"), { method: "POST", body: { note: (note || "").trim(), acknowledge: "take-as-is" } }); return await reload(); },
            onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
          });
        } else if (act === "pause") send(url("pause"), {interrupt:true});
        else if (act === "check-status") {
          button.disabled = true;
          reload().then(loaded => { if (loaded) toast("Status refreshed. No AI was started."); })
            .catch(err => toast(err.message, true)).finally(() => { button.disabled = false; });
        } else if (act === "resume" && run.detail?.handoff) {
          send(url("resume"));
        } else if (act === "recover") {
          // Say at once that something is happening: this can take a while and may change nothing visible at first.
          const pressed = [button, document.querySelector(".goal-next-actions .btn.primary")].filter(Boolean);
          const labels = pressed.map((item) => item.textContent);
          pressed.forEach((item) => { item.disabled = true; item.textContent = UI.translate("Picking it up…"); });
          toast("Checking what is unfinished…");
          (async () => {
            try {
              await api(`${base}/goal-runs/recover`, { method: "POST", body: {run_id:run.id} });
              toast("Checked. The card at the top shows what happens now.");
            } catch (err) { toast(err.message, true); }
            await reload();
            pressed.forEach((item, index) => {
              if (item.isConnected) { item.disabled = false; item.textContent = labels[index]; }
            });
          })();
        }
        else if (act === "resume" && run.reason === "PHASE_NEEDS_PERSON" && run.detail?.gate
          && !["PM_NEEDS_HUMAN", "ATTEMPTS_EXHAUSTED", ...TOOL_STOPS].includes(run.detail?.phase_reason)) {
          askResume({
            title: "Add an instruction",
            body: "The Delivery PM reads the reviewer's findings and what you write, then the writer redoes the work. Leave it empty to let the team decide.",
            fields: [{ type: "textarea", label: UI.translate("Your instruction (optional)"), placeholder: "" }],
            confirmLabel: "Send", pendingLabel: "Sending…",
            onSubmit: async ([note]) => { await sendWithBox((note || "").trim()); return await reload(); },
            onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
          });
        } else if (act === "resume" && run.detail?.needs_acknowledgement) {
          askResume({
            title: "Resume the run",
            body: [UI.translate("A change touched git's or MemoWagon's own files. Look at them before you continue."),
              ...(run.detail.files || []).map((name) => "• " + name)].join("\n"),
            fields: [{ type: "textarea", label: UI.translate("A note for the Delivery PM (optional)"), placeholder: "" }],
            confirmLabel: "I looked at the files: continue", pendingLabel: "Sending…",
            onSubmit: async ([note]) => { await api(url("resume"), { method: "POST", body: { note: (note || "").trim(), acknowledge: "protected-paths" } }); return await reload(); },
            onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
          });
        } else if (act === "resume" && run.detail?.phase_reason === "ATTEMPTS_EXHAUSTED") {
          askResume({
            title: "Tell it what to do",
            body: "The stage gets a fresh set of tries and carries on with what you write. Leave it empty to let it try again as before.",
            fields: [{ type: "textarea", label: UI.translate("What should it do differently? (optional)"), placeholder: "" }],
            confirmLabel: "Send", pendingLabel: "Sending…",
            onSubmit: async ([note]) => { await sendWithBox((note || "").trim()); return await reload(); },
            onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
          });
        } else if (act === "resume" && run.detail?.phase_reason === "PM_NEEDS_HUMAN") {
          askResume({
            title: "Tell the team what to do",
            body: "The Delivery PM reads what you write and tries again. A short instruction is enough, for example what to change or that you fixed the cause.",
            fields: [{ type: "textarea", label: UI.translate("What should it do?"), placeholder: "" }],
            confirmLabel: "Send", pendingLabel: "Sending…",
            onSubmit: async ([note]) => {
              if (!(note || "").trim()) throw new Error(UI.translate("Write what it should do first."));
              await sendWithBox(note.trim());
              return await reload();
            },
            onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
          });
        } else if (act === "resume" && ["TASK_NEEDS_DECISION", "PLAN_REVIEW_NEEDED"].includes(run.detail?.phase_reason) && askedRole) {
          const role = askedRole;
          const tries = (run.phases || []).find((phase) => phase.phase_run_id === run.detail.phase_run_id)?.attempts;
          // Already sent on once and still not done: saying nothing would only run the same round again.
          const stuck = Boolean(run.detail.unfinished && run.detail.auto > 0);
          askResume({
            title: UI.translate("Answer {role}").replace("{role}", role),
            // What it is asking about stays in view while the answer is typed.
            body: [UI.translate(stuck
              ? "It was already sent on once and is still not done, so say what it should do differently. The {role} redoes its step with your words."
              : "Your answer goes to the {role}, who redoes its step with it. Leave it empty to let the {role} carry on with its own assumptions.").split("{role}").join(role),
              tries && tries.left < 1 ? UI.translate("This stage has used all its tries. Replying gives it a fresh set.") : "",
              // Plain text for the dialog, which escapes the whole of it: joined, never templated.
              run.detail.next_action ? [UI.translate("What it asks for or proposes next"), run.detail.next_action].join("\n") : "",
              run.detail.risks?.length ? [UI.translate("What is missing or at risk"),
                ...run.detail.risks.map((item) => "• " + item)].join("\n") : ""].filter(Boolean).join("\n\n"),
            fields: [{ type: "textarea", label: UI.translate(stuck ? "What should it do differently?" : "Your answer (optional)"),
              placeholder: UI.translate("For example: finish what you can, and mark what is missing as BLOCKED with what it needs.") }],
            confirmLabel: "Send answer", pendingLabel: "Sending…",
            onSubmit: async ([note]) => {
              if (stuck && !(note || "").trim() && !picks().length) throw new Error(UI.translate("Write what it should do differently first."));
              await sendWithBox(note || ""); return await reload();
            },
            onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
          });
        } else if (act === "resume" && run.reason === "PHASE_CHECKPOINT") {
          api(url("resume"), { method: "POST", body: { note: "" } })
            .then(async () => { toast("Continuing with the next stage."); await reload(); focusSection("goal-next-title"); })
            .catch(async (err) => { toast(err.message, true); await reload(); });
        } else if (act === "resume" && run.reason === "PRE_IMPLEMENTATION_REVIEW" && sendBackTo) {
          const role = sendBackTo;
          askResume({
            title: "Reply to the reviewer",
            body: UI.translate("The reviewer's findings go back to the {role} together with what you write below. The same phase carries on; nothing starts over and no plan changes.").replace("{role}", role),
            fields: [{ type: "textarea", label: UI.translate("Your reply to the {role} (optional)").replace("{role}", role), placeholder: "" }],
            confirmLabel: "Send back", pendingLabel: "Sending back…",
            onSubmit: async ([note]) => { await sendWithBox(note || ""); return await reload(); },
            onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
          });
        } else if (act === "resume" && goal.plan && goal.plan.version !== run.plan_version) {
          askResume({
            title: "Resume the run",
            body: UI.translate("The run continues under plan version {version}. Phases that already passed are not run again, and the stopped phase is not rerun.").replace("{version}", goal.plan.version),
            fields: [{ type: "textarea", label: UI.translate("A note for the Delivery PM (optional)"), placeholder: "" }],
            confirmLabel: "Resume the run", pendingLabel: "Rechecking execution…",
            onSubmit: async ([note]) => { await sendWithBox(note || ""); return await reload(); },
            onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
          });
        } else if (act === "resume") {
          askResume({
            title: "Resume the goal",
            body: "The console will recheck the goal and show whether work can continue.",
            fields: [{ type: "textarea", label: UI.translate("A note for the Delivery PM (optional)"), placeholder: "" }],
            confirmLabel: "Resume", pendingLabel: "Rechecking execution…",
            onSubmit: async ([note]) => { await sendWithBox(note || ""); return await reload(); },
            onSuccess: (loaded) => { if (loaded) focusSection("goal-next-title"); },
          });
        } else if (act === "revise" && run.revision && !run.revision.problems.length) {
          showModal({
            title: "Keep discussing the plan",
            // Plain text for the dialog, which escapes the whole of it: joined, never templated.
            body: [UI.translate("Ask a question or say what to change. The Delivery PM answers and writes the next draft; nothing runs until you approve one."),
              goal.plan?.message ? [UI.translate("What the Delivery PM says"), goal.plan.message].join("\n") : ""].filter(Boolean).join("\n\n"),
            fields: [{ type: "textarea", label: UI.translate("Your question or change"), placeholder: "" }],
            confirmLabel: "Send", pendingLabel: "Sending…",
            onSubmit: async ([text]) => {
              if (!(text || "").trim()) throw new Error(UI.translate("Write your question or change first."));
              await api(url("revise"), { method: "POST", body: { change_request: text.trim() } });
              toast("Asked the Delivery PM.");
              await reload();
            },
          });
        } else if (act === "revise") {
          const open = (run.phases || []).find((phase) => ["AWAITING_ACCEPTANCE", "NEEDS_HUMAN", "PAUSED"].includes(phase.state));
          const draft = UI.translate("The Delivery PM drafts a new version of the plan. It is only a draft: nothing continues until you read it and approve exactly that version. The request counts as one agent run of this goal.");
          const split = Boolean(open && run.detail?.unfinished && run.detail.auto > 0);
          showModal({
            title: split ? "Split into smaller stages" : "Ask the Delivery PM for a revised plan",
            // Plain text for the dialog, which escapes the whole of it: joined, never templated.
            body: split
              ? UI.translate("This ends stage {id} and asks the Delivery PM to split what is left into small stages, one thing each, so the goal will have more stages than now. What is already written stays. Nothing continues until you approve the new plan.").replace("{id}", open.id)
              : [open ? UI.translate("This ends stage {id} now, and it cannot be undone: even finished work that waits for you has to be run again as a new stage. Its files stay. Do not use this to ask a question.").replace("{id}", open.id) : "",
                draft].filter(Boolean).join("\n\n"),
            danger: Boolean(open) && !split,
            fields: [{ type: "textarea", label: UI.translate(split ? "Anything it should keep in mind? (optional)" : "What should change? (optional)"), placeholder: "" }],
            confirmLabel: split ? "Split" : open ? "End the stage and ask" : "Ask",
            onSubmit: async ([text]) => { await api(url("revise"), { method: "POST", body: { change_request: text || undefined } }); toast("Asked the Delivery PM."); await reload(); },
          });
        } else if (act === "cancel") {
          showModal({
            title: "Stop the whole goal", body: "The goal run ends, the open phase and its task are stopped, and nothing more is started. What was already written to the files stays.",
            fields: [{ type: "textarea", label: UI.translate("Reason (optional)"), placeholder: "" }], confirmLabel: "Stop the whole goal", danger: true,
            onSubmit: async ([reason]) => { await api(url("cancel"), { method: "POST", body: { reason } }); await reload(); },
          });
        } else if (act === "accept") {
          // The verification is out of date (the stages changed): MemoWagon checks again by itself.
          const checkingAgain = async () => {
            toast("The project changed after the last check. Checking everything again now; accept once it has passed.");
            await reload();
          };
          api(url("accept-preview")).then((info) => {
            if (info.reverifying) return checkingAgain();
            const challenge = info.challenge;
            const list = (info.criteria || []).map((c) => c.id + "  " + c.statement)
              .concat((info.problems || []).map((p) => UI.translate(PROBLEM[p.code] || "The operation reported a problem.")))
              .map(line => "\n\n• " + line).join("");
            showModal({
              title: "Accept the final result",
              // Edited after the check (by you, usually): said plainly, and you may still accept.
              body: UI.translate(run.detail?.exception ? "The listed test failures were accepted as exceptions. Confirm the remaining checks." : "All stages and the project test passed. Review each item before accepting.") + list
                + (info.changed_since ? "\n\n" + UI.translate("Note: files were changed after that check{files}. The tests ran on the version before the change. You can still accept; this is written to the history.")
                  .replace("{files}", info.changed_since.length ? ` (${info.changed_since.join(", ")})` : "") : ""),
              fields: [{ label: `${UI.translate("Type")} ${challenge} ${UI.translate("to confirm")}`, placeholder: challenge }],
              confirmLabel: "Accept",
              onSubmit: async ([typed]) => {
                if (typed !== challenge) throw new Error(UI.translate("Confirmation text did not match."));
                const done = await api(url("accept"), { method: "POST", body: { confirm: typed } });
                if (done.reverifying) return checkingAgain();
                toast("The goal was accepted.");
                await reload();
              },
            });
          }).catch((err) => toast(err.message, true));
        }
      });
    });
  }

  return { panelHtml, signature, bind, canRestart, headline };
};
