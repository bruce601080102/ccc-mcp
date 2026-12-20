// Phase runs (Stage B), shown on a goal's page: one phase at a time, told as a conversation. The
// story is first ("the test failed, the Delivery PM found the cause, the developer fixed it, the
// test passed"); ids, hashes and raw records are in the expandable evidence under it. Nothing here
// says the next phase will start by itself, because it does not. Everything that comes from the
// server is put into the page through esc(), never as raw markup.
window.cccPhases = function (ctx) {
  "use strict";
  // Assigning onclick replaces the previous handler, so binding again after an in-place update never stacks them.
  const click = (element, handler) => { element.onclick = handler; };
  const { api, esc, UI, toast, showModal, whenHtml } = ctx;
  const T = (text) => esc(UI.translate(text));

  const RUN_STATE = {
    STARTING: ["accent", "Starting"],
    RUNNING: ["accent", "Working"],
    PAUSED: ["neutral", "Paused"],
    NEEDS_HUMAN: ["negative", "Waiting for you"],
    AWAITING_ACCEPTANCE: ["accent", "Waiting for your acceptance"],
    PASSED: ["positive", "Passed"],
    EXHAUSTED: ["negative", "Stopped: a limit was reached"],
    CANCELLED: ["neutral", "Stopped by you"],
  };
  const OPEN = ["STARTING", "RUNNING", "PAUSED", "NEEDS_HUMAN", "AWAITING_ACCEPTANCE"];
  const ACTIVE = ["STARTING", "RUNNING"];
  const GATE = { PASS: "positive", NEEDS_REVISION: "negative", REJECT: "negative" };

  const agentName = (agent) => (agent === "codex" ? "Codex" : agent === "gemini" ? "Gemini CLI (Beta)" : agent === "claude" ? "Claude Code" : agent || "");
  const roleName = (role) => UI.translate({ SA: "System Analyst", SD: "System Designer", RD: "Developer",
    "SD/RD": "Developer", AR: "Adversarial Reviewer", SR: "Specification Reviewer",
    SEC: "Security Reviewer", REVIEW: "Code Reviewer", QA: "Quality Assurance" }[role] || role);
  const pill = (tone, label) => `<span class="pill ${tone}">${T(label)}</span>`;
  const runPill = (status) => { const [tone, label] = RUN_STATE[status] || ["neutral", status]; return pill(tone, label); };

  function post(name, avatar, bodyHtml, when, tone) {
    return `<article class="chat-post ${tone === "error" ? "has-error" : ""}">
      <div class="chat-avatar goal-avatar" aria-hidden="true" data-no-i18n>${esc(avatar)}</div>
      <div class="chat-post-body"><div class="chat-post-meta"><strong data-no-i18n>${esc(name)}</strong>${when ? `<time>${whenHtml(when)}</time>` : ""}</div>
      <div class="chat-bubble">${bodyHtml}</div></div></article>`;
  }

  function notice(html, when, negative) {
    return `<div class="chat-system-entry ${negative ? "is-negative" : ""}"><div class="chat-notice"><span class="chat-notice-dot" aria-hidden="true"></span><span>${html}</span>${when ? ` <time>${whenHtml(when)}</time>` : ""}</div></div>`;
  }

  function codeBlock(text) {
    return `<pre class="phase-code mono">${esc(text)}</pre>`;
  }

  // ---- what to say about one attempt -----------------------------------------------------------

  function pmPost(repair, run) {
    const spec = repair.spec || {};
    if (repair.status === "FAILED" || repair.status === "INTERRUPTED") {
      return post(UI.translate("Delivery PM"), "PM",
        `<p>${T("I could not produce a usable repair.")}</p><p class="muted">${esc(repair.error || "")}</p>`, repair.finished, "error");
    }
    const causes = (spec.root_causes || []).map((cause) => `
      <li>${pill(cause.confidence === "confirmed" ? "positive" : "neutral", cause.confidence === "confirmed" ? "Confirmed" : "Hypothesis")}
        ${esc(cause.statement)}${(cause.evidence || []).map((item) => `<div class="phase-quote mono">${esc(item.quote)}${item.verified ? "" : ` <span class="muted">(${T("not found in the evidence")})</span>`}</div>`).join("")}</li>`).join("");
    const scope = (spec.change_scope || []).length ? `<p>${T("Where to change")}: <code class="mono">${(spec.change_scope || []).map(esc).join(", ")}</code></p>` : "";
    const decision = spec.decision === "needs_human"
      ? `<p><strong>${T("I need a person to look at this.")}</strong> ${esc(spec.needs_human_reason || "")}</p>`
      : `<p>${T("Sent back to the developer. The host will run the same tests again.")}${spec.needs_reanalysis ? ` ${T("The analysis and design are redone first.")}` : ""}</p>`;
    return post(UI.translate("Delivery PM"), "PM",
      `${spec.message ? `<p>${esc(spec.message)}</p>` : ""}<p>${esc(spec.diagnosis || "")}</p>${causes ? `<ul class="phase-causes">${causes}</ul>` : ""}${scope}${decision}`,
      repair.finished);
  }

  function storyHtml(run) {
    const max = run.budget.attempts.max || UI.translate("no limit");
    const builders = run.executions.filter((e) => e.implementation && !e.fallback_from && !e.sent_on);
    const parts = [notice(`${T("Phase")} <span class="mono">${esc(run.phase_id)}</span> ${run.goal_run_id ? T("was started by the goal run.") : T("was started by you.")}`, run.created)];
    run.attempts.forEach((att) => {
      const dev = builders[att.number - 1];
      if (!dev) return;
      const evidence = att.evidence || {};
      const files = evidence.changed_files || [];
      const who = agentName(dev.agent) + " · " + roleName(dev.role);
      parts.push(post(who, "DEV",
        `<p>${T("Attempt")} ${esc(att.number)} / ${esc(max)}${att.kind === "REPAIR" ? ` · ${T("a repair")}` : ""}</p>${files.length
          ? `<p>${T("Changed files")}: <code class="mono">${files.map(esc).join(", ")}</code></p>`
          : (att.status === "RUNNING" ? "" : `<p class="muted">${T("No changed files were recorded.")}</p>`)}`, att.started));
      if (att.status === "PASSED") {
        parts.push(notice(T("The host test passed."), att.finished));
      } else if (evidence.kind === "host_test_failed" || evidence.kind === "no_tests_collected") {
        parts.push(notice(`${T("The host test failed.")}${(evidence.failing_lines || evidence.signature_lines || []).length ? codeBlock((evidence.failing_lines || evidence.signature_lines).slice(0, 5).join("\n")) : ""}`, att.finished, true));
      } else if (evidence.kind === "review_not_passed") {
        parts.push(notice(T("The host test passed, but the review did not."), att.finished, true));
      } else if (att.status === "FAILED" && att.outcome) {
        parts.push(notice(T("This attempt ended without a result"), att.finished, true));
      }
      run.repairs.filter((r) => r.after_attempt === att.number).forEach((repair) => parts.push(pmPost(repair, run)));
    });
    if (run.gates && run.gates.length) {
      parts.push(notice(run.gates.map((g) => `${esc(roleName(g.role))} ${pill(GATE[g.verdict] || "neutral", g.verdict === "PASS" ? "Passed" : "Sent back")}`).join(" · "), null));
    }
    const closing = {
      PASSED: run.detail?.manual_evidence ? "Manual results confirmed by a person." : "The phase passed: the host test passed, the review passed and nothing protected was touched.",
      AWAITING_ACCEPTANCE: run.detail?.manual ? "Waiting for your test results" : "The tests passed. The remaining criteria can only be judged by you.",
    }[run.status];
    if (closing) parts.push(notice(T(closing), run.finished || run.updated));
    else if (run.status === "EXHAUSTED") parts.push(notice(`${T("Stopped.")} ${T(run.reason_text || "A limit was reached.")}`, run.finished, true));
    else if (run.status === "PAUSED") parts.push(notice(T("Paused."), run.updated));
    else if (run.status === "CANCELLED") parts.push(notice(T(run.reason === "SUPERSEDED_BY_PLAN_REVISION" ? "This phase was stopped to revise the plan." : "You stopped this phase."), run.finished));
    return `<section class="chat-thread phase-thread">${parts.join("")}</section>`;
  }

  // ---- the panel ------------------------------------------------------------------------------

  function meter(label, used, max, unit, unlimited) {
    if (unlimited) return `<div class="phase-meter"><span>${T(label)}</span><span class="mono">${esc(used)}${unit ? " " + T(unit) : ""} · ${T("no limit")}</span></div>`;
    const pct = max ? Math.min(100, Math.round((used / max) * 100)) : 0;
    return `<div class="phase-meter"><span>${T(label)}</span><span class="mono">${esc(used)} / ${esc(max)}${unit ? " " + T(unit) : ""}</span>
      <div class="phase-bar" aria-hidden="true"><div style="width:${pct}%"></div></div></div>`;
  }

  function budgetHtml(run) {
    const b = run.budget;
    return `<div class="phase-budget">
      ${meter("Development attempts used", b.attempts.used, b.attempts.max, null, !b.attempts.max)}
      ${meter("Agent runs", b.dispatches.used, b.dispatches.max, null, b.dispatches.unlimited)}
      ${meter("Minutes", b.minutes.used, b.minutes.max, null, b.minutes.unlimited)}
      <p class="muted">${T("These limits are enforced by the program. Resuming never adds to them.")}</p></div>`;
  }

  function evidenceHtml(run) {
    const host = run.host_test;
    const rows = [["Run", run.id], ["Task", run.task_id], ["Plan version", run.plan_version],
      ["Plan hash (sha256)", run.plan_sha256], ["Approval", run.approval_id],
      ["Workflow", run.workflow_id], ["Test command", (run.test_command || []).join(" ")]];
    const executions = run.executions.map((e) => `<tr><td class="mono">${esc(e.id)}</td><td>${esc(e.role)}</td><td>${esc(e.agent)}</td><td>${esc(e.status)}</td></tr>`).join("");
    const repairs = run.repairs.map((r) => `<li class="mono">${esc(r.id)} · ${T(r.status)} · ${T("evidence hash")} ${esc(r.input_sha256)}${r.message_to_developer ? `<details><summary>${T("What the developer was told")}</summary>${codeBlock(r.message_to_developer)}</details>` : ""}</li>`).join("");
    return `<details class="goal-advanced phase-evidence"><summary>${T("Technical evidence")}</summary>
      <dl>${rows.map(([k, v]) => `<dt>${T(k)}</dt><dd class="mono">${esc(v)}</dd>`).join("")}</dl>
      ${host ? `<h4>${T("Latest host test")}</h4><p class="mono">${esc((host.command || []).join(" "))} · ${host.passed ? T("passed") : T("did not pass")}</p>${codeBlock((host.stdout || "") + (host.stderr ? "\n" + host.stderr : ""))}` : ""}
      ${executions ? `<h4>${T("Agent runs")}</h4><table class="task-table"><tbody>${executions}</tbody></table>` : ""}
      ${repairs ? `<h4>${T("Delivery PM analyses")}</h4><ul>${repairs}</ul>` : ""}
      <h4>${T("Record")}</h4>${codeBlock(run.events.map((e) => [e.created, e.kind, e.actor].join("  ")).join("\n"))}</details>`;
  }

  function controlsHtml(run) {
    const open = OPEN.includes(run.status);
    if (!open) return "";
    const buttons = [];
    if (ACTIVE.includes(run.status)) buttons.push(`<button class="btn" data-phase-act="pause" type="button">${T("Pause")}</button>`);
    if (run.status === "PAUSED" || (run.status === "NEEDS_HUMAN" && run.resumable)) {
      buttons.push(`<button class="btn primary" data-phase-act="resume" type="button">${T(run.reason === "PRE_IMPLEMENTATION_REVIEW" ? "Reply and send back" : "Resume")}</button>`);
    }
    if (run.status === "AWAITING_ACCEPTANCE") buttons.push(`<button class="btn primary" data-phase-act="accept" type="button">${T("Review and accept")}</button>`);
    if (run.reason === "PRE_IMPLEMENTATION_REVIEW") buttons.push(`<button class="btn" data-phase-act="revise-plan" type="button">${T("Go to plan revision")}</button>`);
    if (run.stalled) buttons.push(`<button class="btn" data-phase-act="recover" type="button">${T("Pick this up again")}</button>`);
    buttons.push(`<button class="btn danger small" data-phase-act="cancel" type="button">${T(run.goal_run_id ? "Stop phase and end goal run" : "Stop this phase")}</button>`);
    return `<div class="goal-buttons">${buttons.join("")}</div>
      ${run.stalled ? `<p class="muted">${T("Nothing has moved for a while and no process is working on it.")}</p>` : ""}`;
  }

  function statusHtml(run) {
    const active = run.active_execution;
    const review = run.review_blocker;
    const lastResume = [...run.events].reverse().find((event) => event.kind === "phase_run_resumed");
    const resumedWork = lastResume && run.executions.some((execution) => execution.created >= lastResume.created);
    let current = run.detail?.manual_evidence ? "Manual results confirmed by a person." : run.reason_text;
    if (run.status === "CANCELLED" && !current) current = "This phase has ended. No further steps will run.";
    if (run.status === "PASSED" && !run.detail?.manual_evidence) current = "The phase passed: the host test passed, the review passed and nothing protected was touched.";
    if (run.status === "AWAITING_ACCEPTANCE" && !run.detail?.manual) current = "The tests passed. The remaining criteria can only be judged by you.";
    if (ACTIVE.includes(run.status)) {
      current = run.stalled ? "No worker is currently active. Pick this up again to check for unfinished work."
        : run.host_test_running ? "The project test is running."
        : active ? (active.status === "QUEUED" ? "Waiting for the assigned role to start." : "The assigned role is running.")
        : run.repairs.some((repair) => repair.status === "RUNNING") ? "The Delivery PM is reviewing the evidence."
        : lastResume && !resumedWork ? "Resume requested. Checking where work can continue."
        : "Preparing the next step.";
    }
    const previous = run.executions.filter((execution) => ["SUCCEEDED", "FAILED", "CANCELLED"].includes(execution.status)).at(-1);
    return `<div class="run-status-summary" id="phase-status-${esc(run.id)}" tabindex="-1">
      <div role="status" aria-live="polite" aria-atomic="true">
        ${current ? `<p class="run-status-message">${T(current)}</p>` : ""}
        ${active ? `<p>${esc(roleName(active.role))} · ${esc(agentName(active.agent))}</p>` : ""}
        ${!ACTIVE.includes(run.status) && lastResume && !resumedWork ? `<p class="muted">${T("The last resume did not start a new agent run.")}</p>` : ""}
      </div>
      ${review ? `<div class="run-review-finding">
        <strong>${T("Changes requested by {role}").replace("{role}", esc(roleName(review.role)))}</strong>
        ${review.findings?.length ? `<ul>${review.findings.map((finding) => `<li data-no-i18n>${esc(finding)}</li>`).join("")}</ul>` : ""}
        <p>${T("Development did not start. The project test did not run.")}</p>
      </div>` : previous && !active ? `<p class="muted">${T("Last agent result: {role} · {status}")
        .replace("{role}", esc(roleName(previous.role))).replace("{status}", T(previous.status === "SUCCEEDED" ? "Finished" : previous.status))}</p>` : ""}
    </div>`;
  }

  function panelHtml(run) {
    return `<section class="goal-plan phase-run" data-run="${esc(run.id)}">
      <h2>${T("Phase")} <span class="mono">${esc(run.phase_id)}</span> ${run.stalled ? `<span class="pill negative">${T("Not moving")}</span>` : runPill(run.status)}</h2>
      ${statusHtml(run)}
      ${controlsHtml(run)}
      <details class="phase-history"><summary>${T("Execution history")}</summary>${storyHtml(run)}${budgetHtml(run)}</details>
      ${evidenceHtml(run)}</section>`;
  }

  // ---- what the plan list needs ------------------------------------------------------------------

  function runsOf(goal) { return goal.phase_runs || []; }

  // A stage that is over does not change any more: it is fetched once, not on every look. A goal with
  // twenty stages used to ask for all twenty every few seconds, which kept the console busy for everything.
  const over = new Map();

  async function load(path, goal) {
    return Promise.all(runsOf(goal).map(async (listed) => {
      const key = `${goal.project_id}/${listed.id}/${listed.status}/${listed.updated}`;
      const kept = over.get(key);
      // The budget is the whole goal's and does move: it comes with the list each time.
      if (kept) return { ...kept, budget: listed.budget };
      const run = await api(`/projects/${encodeURIComponent(goal.project_id)}/phase-runs/${encodeURIComponent(listed.id)}`);
      if (["PASSED", "CANCELLED"].includes(listed.status) && run.status === listed.status) over.set(key, run);
      return run;
    }));
  }

  function signature(runs) {
    return JSON.stringify(runs.map((r) => [r.id, r.status, r.reason, r.attempts.length,
      r.repairs.map((x) => x.status + (x.restart_execution_id || "")).join(), r.executions.map((e) => e.status).join(),
      r.budget.dispatches.used, r.stalled, r.host_test_running, r.host_test_stage, r.events.length,
      // what the running test printed: counts and its last line change while it runs
      r.host_test_live && [r.host_test_live.updated, r.host_test_live.lines?.length]]));
  }

  function anyActive(runs) { return runs.some((r) => ACTIVE.includes(r.status)); }

  // ---- buttons ------------------------------------------------------------------------------------

  function bind(root, env) {
    const { project, reload, focusSection } = env;
    const base = `/projects/${encodeURIComponent(project)}`;
    const send = async (url, body) => {
      try { await api(url, { method: "POST", body: body || {} }); }
      catch (err) { toast(err.message, true); }
      await reload();
    };
    root.querySelectorAll("[data-phase-show]").forEach((button) => {
      click(button, () => {
        const panel = root.querySelector(`[data-run="${CSS.escape(button.dataset.phaseShow)}"]`);
        if (panel) focusSection(`phase-status-${panel.dataset.run}`);
      });
    });
    root.querySelectorAll("[data-run]").forEach((panel) => {
      const id = panel.dataset.run;
      const url = (action) => `${base}/phase-runs/${encodeURIComponent(id)}/${action}`;
      const run = (env.runs || []).find((r) => r.id === id) || {};
      panel.querySelectorAll("[data-phase-act]").forEach((button) => {
        click(button, () => {
          const act = button.dataset.phaseAct;
          if (act === "pause") send(url("pause"));
          else if (act === "revise-plan") {
            const revise = root.querySelector('[data-grun-act="revise"]');
            if (revise) revise.click();
            else if (run.goal_run_id) focusSection("goal-run-heading");
            else focusSection("goal-change", "goal-revision");
          }
          else if (act === "recover") send(`${base}/phase-runs/recover`);
          else if (act === "resume") {
            const protectedPaths = run.reason === "PROTECTED_PATH";
            showModal({
              title: run.reason === "PRE_IMPLEMENTATION_REVIEW" ? "Reply to the reviewer" : "Resume this phase",
              body: run.reason === "PRE_IMPLEMENTATION_REVIEW"
                ? "The reviewer's findings go back to the role that wrote the work, together with what you write below. The same phase carries on."
                : "The console will recheck the phase and show whether work can continue.",
              fields: [{ type: "textarea", label: UI.translate(run.reason === "PRE_IMPLEMENTATION_REVIEW" ? "Your reply (optional)" : "A note for the Delivery PM (optional)"), placeholder: "" },
                ...(protectedPaths ? [{ label: UI.translate("Protected files were changed. Type protected-paths to continue anyway"), placeholder: "protected-paths" }] : [])],
              confirmLabel: "Resume", pendingLabel: "Rechecking execution…",
              onSubmit: async ([note, ack]) => {
                await api(url("resume"), { method: "POST", body: { note: note || "", acknowledge: protectedPaths ? ack : undefined } });
                return await reload();
              },
              onSuccess: (loaded) => { if (loaded) focusSection(run.goal_run_id ? "goal-next-title" : `phase-status-${id}`); },
            });
          } else if (act === "cancel") {
            const label = run.goal_run_id ? "Stop phase and end goal run" : "Stop this phase";
            showModal({
              title: label, body: run.goal_run_id ? "Stopping this phase ends the entire goal run. Files already written are kept."
                : "The phase ends and its task is stopped. What was already written to the files stays.",
              fields: [{ type: "textarea", label: UI.translate("Reason (optional)"), placeholder: "" }], confirmLabel: label, danger: true,
              onSubmit: async ([reason]) => { await api(url("cancel"), { method: "POST", body: { reason } }); await reload(); },
            });
          } else if (act === "accept") {
            api(`${url("accept-preview")}`).then((info) => {
              const challenge = info.challenge;
              showModal({
                title: "Accept the remaining criteria",
                body: info.manual ? UI.translate("Only confirm after all listed checks pass. Include the computer, results and a log reference. Leave out passwords and keys.") + "\n" + info.criteria.map(c => c.statement).join("\n")
                  : "The tests and the review passed. By accepting you say that you checked the criteria below yourself: " + (info.criteria || []).map((c) => c.id + " " + c.statement).join("; "),
                fields: [{ label: `${UI.translate("Type")} ${challenge} ${UI.translate("to confirm")}`, placeholder: challenge },
                  ...(info.manual ? [{ type: "textarea", label: UI.translate("Manual check results or log reference") }] : [])],
                confirmLabel: "Accept",
                onSubmit: async ([typed, evidence]) => {
                  if (info.manual && !evidence?.trim()) throw new Error(UI.translate("Enter the actual checks and results before confirming."));
                  if (typed !== challenge) throw new Error(UI.translate("Confirmation text did not match."));
                  await api(url("accept"), { method: "POST", body: { confirm: typed, evidence } });
                  toast("Phase accepted.");
                  await reload();
                },
              });
            }).catch((err) => toast(err.message, true));
          }
        });
      });
    });
  }

  return { panelHtml, load, signature, anyActive, bind, runsOf };
};
