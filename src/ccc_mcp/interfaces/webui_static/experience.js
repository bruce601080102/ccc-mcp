window.cccExperience = (() => {
  "use strict";
  const tr = (key) => window.cccI18n.translate(key);
  const readingText = value => window.cccI18n.readingText(value);
  const reasons = {
    office_open: "{app} still has the check copy {copy} open. Close that copy without saving, then select Check again. Save a separate copy first if you want to keep your edits.",
    office_busy: "{app} did not respond. Finish editing or close any open dialog, then select Check again.",
    office_lost: "An open document is missing after conversion. The check stopped. Check recent documents and recovered files in the app before continuing.",
    office_inventory: "The app could not confirm which files are open. Check your documents before trying again.",
    office_copy: "The temporary copy could not be identified safely. The check stopped. Check the open documents before retrying.",
    office_timeout: "Office took too long. Check for an access request in Office. No other app was used.",
    office_permission: "Office could not access this file. Allow access when Office asks, then try again.",
    office_export: "Office could not export this file. Check that the original opens normally.",
    keynote_chart: "Keynote left out a chart. Open the slides in PowerPoint and export a PDF to check the original chart.",
    office_missing: "Install LibreOffice or open this file in its original app and export a PDF.",
    apple_missing: "This Apple file needs its original app on a Mac. You can also deliver a PDF.",
    document_corrupt: "This file may be damaged. Generate it again or create a correction task.",
    document_render: "The conversion did not finish. Check whether the file opens and whether the app needs permission.",
    document_mismatch: "The exported pages do not match the source. Export a PDF from the original app.",
    document_fonts: "Some characters were lost during conversion. Install the missing fonts or export a PDF.",
    document_missing: "This file is missing. Restore the delivered file and try again.",
    document_size: "This file is too large. Split it into smaller files and try again.",
    document_limit: "Some sheets need more than 30 printed pages. Adjust the print area and try again.",
    document_links: "This document contains linked data or active content. Export a self-contained PDF.",
    load: "The page did not open. Check that the page or local preview is available.",
    blank: "The page opened without readable content.",
    read: "The page opened but its contents could not be read.",
    chrome: "Install Chrome or Edge to check this page.",
    install: "The browser component is missing. Reinstall MemoWagon and try again.",
    budget: "The check reached its limit of actions or screenshots.",
    limit: "This goal has reached its AI allowance.",
    save: "Could not save the screenshot. Check the available disk space.",
    provider: "Choose a signed-in Claude Code or Codex for this project.",
    model: "The AI could not reply. Check sign-in and network access.",
    readonly: "This project is read-only. No automatic changes were made. The findings are listed below.",
    write: "The change could not be saved safely. The findings are listed below.",
    unchanged: "The AI proposed no changes. The findings are listed below.",
    repair_timeout: "There was not enough time to finish the correction and check it again. No files were changed.",
    timeout: "The check stopped after ten minutes. Earlier steps and screenshots are saved.",
    changed: "The project changed during the check. Try again after work stops.",
    control: "The checker could not operate a control. This does not confirm a page defect.",
    stopped: "The check was stopped. The original acceptance result still stands.",
    restore: "Some files still need to be restored. See the list below.",
    regression: "The original tests did not pass. Changes were rolled back.",
    builder: "The original AI is not available for this correction.",
    source: "The files to change could not be identified safely.",
    scope: "The proposed fix also changed unrelated content. No files were changed. Create a task to review the changes.",
    patch: "The proposed change did not match the files. Nothing was changed.",
    answer: "The check could not read the result. Try checking again.",
    partial: "Some steps did not have enough evidence."
  };
  const stages = {rendering:"Rendering the pages", reading:"Reading as the intended audience", local:"Checking desktop and phone layouts", checking:"Trying the page as a new visitor",
    repair:"Correcting issues once", rechecking:"Trying the affected steps again"};
  const phrase = (key, fields) => tr(key).replace(/\{(\w+)\}/g, (_, k) => fields[k]);
  const screenName = width => tr(width === 375 ? "Phone screen" : "Computer screen");
  const stageName = stage => tr(stage === "recheck" ? "Check after correction" : "First check");
  const flowName = flow => {
    const name = (flow || "").replace(/^\s*新手要能完成\s*[：:]\s*/, "").trim();
    return name === "打開頁面" ? tr("Open the page") : name;
  };
  function reproduce(group, pics, esc) {
    if (group[0].document) return '<p class="muted">'+esc(phrase("Where to look: {where}",{where:readingText(group[0].steps)}))+'</p>';
    const steps = group[0].measure ? pics.map(s => s.flow || group[0].steps) : group.map(i => i.steps);
    const paths = [...new Set(steps.map(flowName).filter(Boolean))];
    if (paths.includes(tr("Open the page")))
      return `<p class="muted">${esc(tr("Visible as soon as the page opens"))}</p>`;
    if (paths.length <= 1)
      return `<p class="muted">${esc(phrase("How to see this issue: {steps}", {steps: paths[0] || ""}))}</p>`;
    return `<p class="muted">${esc(phrase("Visible in all {n} scenarios:", {n: paths.length}))}</p>
      <ul>${paths.map(p => `<li>${esc(p)}</li>`).join("")}</ul>`;
  }
  function modelName(value) {
    if (value === "codex" || value === "claude") return value === "codex" ? "Codex" : "Claude Code";
    const match = /^(?:claude[- ](?:\d[.\d-]*[- ])?)?(haiku|opus|sonnet)(?:[- .]|$)/i.exec(value || "");
    return match ? "Claude " + match[1][0].toUpperCase() + match[1].slice(1).toLowerCase() : value || "";
  }
  const cardTitle = i => i.document && i.title ? readingText(i.title) : i.type === "和需求不符" ? tr("Does not match your request") : i.type;
  const shots = item => [item, ...(item.also || []).map(s => ({width: item.width, ...s}))];
  function grouped(items) {
    const groups = [];
    for (const item of items || []) {
      const same = i => item.measure
        ? i.measure?.type === item.measure.type && shots(i).some(s => shots(item).some(t => t.shot === s.shot))
        : !i.measure && i.type === item.type && i.observed === item.observed &&
          i.document === item.document && (!i.document || (i.steps === item.steps && String(i.bounds) === String(item.bounds)));
      const matches = groups.filter(g => g.some(same));
      if (!matches.length) groups.push([item]);
      else {
        matches[0].push(item);
        for (const group of matches.slice(1)) {
          matches[0].push(...group);
          groups.splice(groups.indexOf(group), 1);
        }
      }
    }
    return groups.sort((a,b) => priority[b[0].type] - priority[a[0].type]);
  }
  function affected(m) {
    const targets = m.targets?.length ? m.targets : [{label: m.type === "overflow" ? "" : m.text}];
    return targets.map(({label, tag}) => {
      const chars = Array.from((label || "").trim());
      const name = chars.slice(0, 15).join("") + (chars.length > 15 ? "…" : "");
      if (m.type === "overflow" && (tag === "body" || tag === "html" || name === "html")) return tr("Page content");
      if (tag === "form" && !name) return tr("Form fields");
      if (tag === "input" || tag === "textarea") return name ? phrase("“{name}” field", {name}) : tr("Input field");
      if (tag === "select") return name ? phrase("“{name}” menu", {name}) : tr("Selection menu");
      if (tag === "heading") return phrase("“{name}” heading", {name});
      if (!name) return tr("Page content");
      const pattern = (tag === "button" || (!tag && m.type === "target_size" && name === "×")) ? "“{name}” button" : tag === "a" ? "“{name}” link" :
        tag === "header" ? "“{name}” header" : "“{name}”";
      return phrase(pattern, {name});
    });
  }
  function observation(group, esc) {
    const item = group[0], type = item.measure.type;
    const parts = group.flatMap(i => i.measure.targets || []);
    const visible = parts.filter(t => t.rank < 5).sort((a,b) => a.rank - b.rank);
    const named = type === "overflow" && visible.length;
    const subjects = named ? [...new Set(affected({type, targets: visible}))].slice(0, 3)
      : [...new Set(group.flatMap(i => affected(i.measure)))];
    const overflow = {
      left: "On the {screen}, {what} extends past the left edge. Part of it may be hidden.",
      right: "On the {screen}, {what} extends past the right edge. Part of it may be hidden.",
      both: "On the {screen}, {what} extends past the screen. Part of it may be hidden."
    };
    const sides = new Set((named ? visible : parts).map(t => t.side));
    const clipped = {
      left:"On the {screen}, the left side of {what} is cut off.",
      right:"On the {screen}, the right side of {what} is cut off.",
      both:"On the {screen}, part of {what} is cut off."
    };
    const patterns = named ? clipped : overflow;
    const pattern = type === "contrast" ? "On the {screen}, {what} blends into the background and is hard to read."
      : type === "target_size" ? "On the {screen}, {what} is small and easy to miss with a finger."
      : patterns[sides.size === 1 ? [...sides][0] : "both"] || patterns.both;
    const what = named && subjects.length === 3 ? phrase("{a}, {b} and {c}", {a:subjects[0], b:subjects[1], c:subjects[2]})
      : subjects.length > 2 ? phrase("{first} and others ({count} areas)", {first: subjects[0], count: subjects.length})
      : subjects.length === 2 ? phrase("{first} and {second}", {first: subjects[0], second: subjects[1]}) : subjects[0];
    const summary = phrase(pattern, {screen: screenName(item.width), what});
    const list = !named && subjects.length > 2 ? `<ul>${subjects.map(s => `<li>${esc(s)}</li>`).join("")}</ul>` : "";
    const metric = {contrast:"Contrast {value}, minimum {limit}", target_size:"Tap area {value}, recommended {limit}",
      overflow:"Extends {value} beyond the screen"};
    return `<p>${esc(summary)}</p>${list}<details><summary>${esc(tr("Measurement details"))}</summary>
      ${group.map(({measure:m}) => `<p>${esc(affected(m).join(" · "))} · ${esc(phrase(type === "overflow" && m.limit !== "0px" ? "Page width {value}, screen width {limit}" : metric[type], m))}</p>`).join("")}</details>`;
  }
  const markedForRepair = i => i.document && i.severity ? i.severity === "must" : i.severity === "must" || i.type !== "外觀瑕疵";
  const priority = {"死路":4,"和需求不符":4,"卡住":3,"看不懂":2,"外觀瑕疵":1};
  const taskURL = (p, id) => "#/p/" + encodeURIComponent(p) + "/tasks" + (id ? "/" + encodeURIComponent(id) : "");
  const secondary = (r, esc) => {
    if (r.status === "running" || r.status === "skipped" || r.resolved || r.unconfirmed && r.reason !== "restore") return "";
    const retry = r.reason === "restore" ? "disabled" : "";
    const more = r.reason === "chrome" || (r.status === "incomplete" && !retry);
    return more ? "" : `<button type="button" data-xp="retry" class="btn small" ${retry}>${esc(tr("Run first-use check again"))}</button>`;
  };
  const waiting = "Still stopping. The result will update automatically.";
  let waitingRun, progressToast;
  function slowStop(run) {
    waitingRun = run;
    const button = document.querySelector('.xp [data-xp="stop"]');
    if (button?.closest(".xp").dataset.run === run)
      button.nextElementSibling.textContent = tr(waiting);
  }
  function clockLabel(stage, started, minimum) {
    const seconds = Math.max(minimum, Math.floor(Date.now()/1000 - started));
    return phrase(stage ? "Step {i} of 4 · {seconds}s elapsed · up to 10 minutes" : "{seconds}s elapsed · up to 10 minutes",
      {i:stage, seconds});
  }
  // The result can reuse a running card. Only the mounted clock owns a timer.
  customElements.define("ccc-xp-clock", class extends HTMLElement {
    connectedCallback() {
      this.timer = window.setInterval(() => {
        const {stage, started, minimum} = this.dataset;
        this.textContent = clockLabel(Number(stage), Number(started), Number(minimum));
      }, 1000);
    }
    disconnectedCallback() {
      window.clearInterval(this.timer);
    }
  });
  function nextAction(r, project, esc) {
    const t = key => esc(tr(key)), n = grouped(r.issues).length;
    const main = (action, label, hint, disabled=false) =>
      `<div class="xp-next" data-key="xp-${action}"><button type="button" class="btn primary" data-xp="${action}" ${disabled ? "disabled" : ""}>${esc(phrase(label,{n}))}</button><div class="hint">${t(hint)}</div></div>`;
    if (r.status === "running") {
      const stages = ["local","checking","repair","rechecking"];
      const stage = r.documents ? 0 : Math.max(0, stages.indexOf(r.stage)) + 1;
      const started = Number(r.started) || Date.now()/1000;
      const minimum = Math.max(0, Math.floor(r.seconds || 0));
      return `<p data-key="xp-clock"><ccc-xp-clock data-xp-clock data-stage="${stage}" data-started="${started}" data-minimum="${minimum}">${esc(clockLabel(stage,started,minimum))}</ccc-xp-clock></p>` +
        main("stop",r.stopping ? "Stopping…" : "Stop this check",
          waitingRun === r.id ? waiting : "Keep screenshots and findings. The original acceptance result stays the same.",r.stopping);
    }
    if (r.reason === "restore") {
      if (r.files?.some(f => f.state === "conflict") && !r.files.some(f => f.state === "pending")) return "";
      return main("restore","Restore files to before this check",
        "Restore unchanged files first, then choose how to handle other changes.", !r.files?.length);
    }
    if (r.reason === "chrome") return `<a href="https://www.google.com/chrome/" target="_blank" rel="noopener noreferrer">${t("Download Chrome from Google")} ↗</a>` +
      main("browser","Continue after installation","Look for Chrome or Edge again and start the check if found.");
    if (["model","provider"].includes(r.reason)) {
      queueMicrotask(() => offerAI(project, r.id));
      return `<div data-xp-provider>${main("setup","Check AI sign-in","Find a signed-in AI and continue the check.")}</div>`;
    }
    if (r.status === "incomplete" && ["office_timeout","office_inventory","office_open","office_busy"].includes(r.reason))
      return main("retry","Check again","Look for a saved check copy, close it if found, then check the original again.");
    if (r.status === "incomplete" && ["office_permission","office_export","office_lost","office_copy"].includes(r.reason))
      return main("retry","Try Office again","Open the file in Office again and check the pages after conversion.");
    if (r.status === "incomplete" && r.documents && /^(office_missing|apple_missing|document_|keynote_chart)/.test(r.reason)) {
      if (r.reason === "document_corrupt") return main("retry","Check the replacement file","Generate the file again and save it in the same place before checking.") +
        '<button type="button" class="btn small" data-xp="solve">'+t("Create correction task")+'</button>';
      const download = r.reason === "office_missing" ?
        '<a href="https://www.libreoffice.org/download/" target="_blank" rel="noopener noreferrer">'+t("Download LibreOffice")+' ↗</a>' : "";
      return download+main("retry","Detect and continue","Check the available tools again and continue reading.");
    }
    if (r.status === "incomplete" && r.reason === "answer" && !r.expired && !r.dismissed &&
        r.design?.some(c => !c.advisory && !c.document))
      return (r.solver ? main("solver","Open the correction task","Review the plan and progress of the task already created.") :
        main("solve","Create correction task","Fix the measured design issues while keeping the current acceptance result.")) +
        `<button class="btn small" data-xp="retry" type="button">${t("Run first-use check again")}</button>`;
    if (r.status === "incomplete" || r.unconfirmed || r.resolved) return main("retry","Run first-use check again",
      "Try the check once. Keep the accepted work and earlier evidence.");
    const designFailed = (r.repair_reason || r.repaired) && !r.undone && r.design?.some(c => !c.advisory && !c.document);
    if (n && !r.documents && r.repair_reason === "readonly" && !r.solver && !r.dismissed && !r.expired) return main("repair","Let AI fix {n} issues",
      r.needs_write === false ? "Fix once and try only the affected steps again." : "You will first be asked to let AI edit files in this project.");
    if (n || designFailed) {
      if (r.solver) return main("solver","Open the correction task","Review the plan and progress of the task already created.");
      if (r.dismissed) return `<p>${t("No further action is needed.")}</p>`;
      return main("solve","Create correction task",r.documents ? "Include the file, page location and picture. Review the plan before the AI makes changes." : "Include the unresolved issues, screenshots and steps. Review the plan before it runs.");
    }
    if (missed(r).length) return main("retry","Run first-use check again",
      "Try the check once. Keep the accepted work and earlier evidence.");
    return `<p>${t("No further action is needed.")}</p>`;
  }
  function corrections(r, esc) {
    const t = key => esc(tr(key));
    const failed = r.failed_test;
    const test = failed ? `<details><summary>${t("Test output")}</summary>
      <p>${t("Test that did not pass")} · ${esc(failed.name || tr("Project tests"))}</p>
      ${failed.output ? `<pre>${esc(failed.output)}</pre>` : ""}</details>` : "";
    const conflict = r.files?.some(f => f.state !== "pending");
    const conflicts = r.files?.filter(f => f.state === "conflict").map(f => f.path) || [];
    const warning = conflicts.length && r.reason === "restore" ? `<p role="status">${t("Choose what to keep for each changed file below.")}</p>` : "";
    const resolve = f => {
      if (r.reason !== "restore" || f.state !== "conflict") return "";
      const missing = f.version === "missing";
      return `<div class="xp-choices" data-file="${esc(f.path)}" data-version="${esc(f.version)}">
        <div><button class="btn small" type="button" data-xp="keep">${t(missing ? "Keep the current state" : "Keep the current version")}</button>
          <div class="hint">${t(missing ? "The file will stay missing at this location." : "Keep the file as it is, including later changes.")}</div></div>
        ${f.can_replace ? `<div><button class="btn small" type="button" data-xp="replace">${t("Restore the version before the check")}</button>
          <div class="hint">${t(missing ? "Recreate this file here with its original content." : "Restore the file to before the AI edit. Later changes will be lost.")}</div></div>` : ""}</div>`;
    };
    const comparison = f => {
      const original = f.diff ? `<p class="muted">${t("Minus shows the previous lines. Plus shows the changes.")}</p><pre>${esc(f.diff)}</pre>` : t("No saved difference is available.");
      if (f.state !== "conflict") return original;
      const current = f.version === "missing" ? `<p>${t("This file no longer exists here.")}</p>`
        : f.current_diff ? `<p>${t("− Before the check　+ Current version")}</p><pre class="xp-versions">${esc(f.current_diff.replace(/^@@ .*?@@\n/, "").replace(/^@@ .*?@@$/gm, "…"))}</pre>`
        : `<p>${t("Cannot compare these versions. Check the file in the project before deciding.")}</p>`;
      return current + `<details><summary>${t("What the AI changed at the time")}</summary>${original}</details>`;
    };
    const undo = r.repaired && r.reason !== "restore" && r.files?.length && r.status !== "running";
    const state = {kept:"Kept as is", pending: undo ? (r.local_fonts && !r.repair ? "Changed locally" : "Changed by AI") : "Not restored yet", restored:"Restored", conflict:"Changed since the check"};
    const files = (r.files || []).map(f => `${f.summary && r.repaired ? `<p>${esc(f.summary)}</p>` : ""}
      <details><summary>${esc(f.path)} · ${t(f.state === "conflict" && f.version === "missing" ? "This file was removed or moved." : state[f.state])}</summary>
      ${comparison(f)}</details>${resolve(f)}`).join("");
    const old = !files && r.changed?.length ? `<p>${r.changed.map(esc).join(" · ")} · ${t("No saved difference is available.")}</p>` : "";
    return test + warning + files + old + (undo ? `<button type="button" data-xp="undo" class="btn small" ${conflict ? "disabled" : ""}>${t("Undo this automatic correction")}</button>
      ${conflict ? `<p>${t("Files have changed. Nothing was undone.")}</p>` : ""}` : "");
  }
  let offerAI, resumeAI;
  function requiredFixes(r) {
    if (!r || !["done","reused"].includes(r.status) || r.unconfirmed || r.resolved) return "";
    const cards = grouped((r.issues || []).filter(markedForRepair));
    if (!cards.length) return "";
    const pages = new Map((r.shots || []).map(s => [s.name, s.page]));
    const files = new Set(cards.flat().map(i=>i.document));
    const numbers = new Set(cards.flat().flatMap(i => shots(i).map(s=>pages.get(s.shot))));
    const page = [...numbers][0];
    const where = files.size === 1 && /\.(pptx|key)$/i.test([...files][0]) && numbers.size === 1 && page;
    if (where) return phrase(cards.length === 1 ? "Slide {page} has one issue to fix" :
      "Slide {page} has {n} issues to fix", {page,n:cards.length});
    return phrase(cards.length === 1 ? "One issue to fix from the first-use check" :
      "{n} issues to fix from the first-use check",{n:cards.length});
  }
  function missed(r) {
    const latest = new Map();
    for (const f of r.flows || []) latest.set(f.width + "/" + f.flow, f);
    return [...latest.values()].filter(f => f.status === "沒驗到" &&
      !(f.width === 375 && (f.keyboard_only || /鍵盤|keyboard|\btab\b/i.test(f.flow))));
  }
  function fixedCount(r) {
    return r.repaired && !r.unconfirmed && !r.undone && !r.restored && r.initial_design?.filter(
      c => !c.advisory && !r.design?.some(current => current.kind === c.kind)).length;
  }
  const fixedText = n => phrase(n === 1 ? "Fixed one design issue" : "Fixed {n} design issues",{n});
  function summary(r) {
    if (r.reason === "restore") return tr("File recovery needed");
    if (r.resolved) return tr("All files handled. Check the result again.");
    if (r.reason === "stopped") return tr("Check stopped");
    if (r.undone) return tr("Correction undone") + " · " + tr("Issues found") + " " + grouped(r.issues).length;
    if (r.restored && !r.repair_reason && !r.reason) return tr("Previous files restored.");
    if (r.status === "skipped") return tr("No screen to try this time.");
    if (r.documents && r.status === "incomplete") return tr("Not verified");
    if (r.documents && r.status === "reused") return tr("The file has not changed. Using the previous reading check.") + (r.issues.length ? " · "+tr("Issues found")+" "+grouped(r.issues).length : "");
    if (r.status === "incomplete") return tr("The first-use check did not finish.");
    if (r.status === "reused") return tr("The screen has not changed. Using the previous check.") +
      (r.issues.length ? " · " + (r.issues.some(markedForRepair) ? tr("Issues found") + " " + grouped(r.issues).length :
        phrase("{n} small issues remain",{n:grouped(r.issues).length})) : "");
    if (r.status === "running") return tr(stages[r.stage] || "EXPERIENCE_RUNNING");
    const n = grouped(r.issues).length;
    if (r.documents) return (r.reading?.some(f=>f.skipped || f.sheets?.some(s=>s.skipped)) ? tr("Sampled pages only")+" · " : "") +
      (n ? tr("Issues found")+" "+n : tr("No new issues on the pages reviewed"));
    if (n && !r.issues.some(markedForRepair))
      return (r.repair_reason ? tr("No automatic correction") + " · " : "") + phrase("{n} small issues remain",{n});
    if (!n && !r.repair_reason && !r.unconfirmed) {
      const gaps = missed(r), fixed = fixedCount(r);
      const main = fixed ? fixedText(fixed) : "";
      const result = gaps.length ? gaps.map(f => phrase("{screen} not checked: {flow}",
        {screen:screenName(f.width),flow:flowName(f.flow)})).join(" · ") :
        fixed && r.flows?.some(f=>f.status==="完成") && !r.flows.some(f=>f.status==="沒完成")
          ? tr("Main flows passed") : "";
      if (main || result) return [main,result].filter(Boolean).join(" · ");
    }
    if (r.repair_reason && !n) return tr("No automatic correction");
    if (r.repair_reason) return tr("No automatic correction") + " · " + tr("Issues found") + " " + n;
    return n ? tr("Issues remaining") + " " + n : tr("No outstanding issues found");
  }
  const step = (r, esc) => !r ? "" : `<button type="button" data-xp="results" class="btn small xp-step">
    ${esc(tr("First-use check"))} · ${esc(summary(r))} →</button>`;
  function fileError(f) {
    const ext = (f.name || "").split(".").pop().toLowerCase();
    const app = {xlsx:"Excel",pptx:"PowerPoint",docx:"Word"}[ext];
    if (app && ["office_inventory","office_busy","office_timeout"].includes(f.error)) {
      if (app === "Excel") return tr("Excel did not respond. Finish editing the cell or close any open dialog, then select Check again.");
      return phrase(reasons.office_busy,{app});
    }
    if (app && f.error === "office_open") return phrase(reasons.office_open,{app,copy:"ccc-reader-"+ext+"."+ext});
    return tr(reasons[f.error] || reasons.document_render);
  }
  function reading(r,esc) {
    const t=key=>esc(tr(key));
    return (r.reading || []).map(f=>{
      const sheets=f.sheets?.length;
      const count=sheets || f.seen?.length || 0;
      const overview=phrase(sheets ? "{count} of {total} worksheets viewed" : "{count} of {total} pages viewed",{count,total:f.total});
      const skipped=f.skipped ? phrase(sheets ? "Worksheets not inspected: {pages}" : "Not inspected: {pages}",{pages:f.skipped}) : "";
      const alternate=f.renderer==="LibreOffice" || (f.renderer==="Keynote" && /\.pptx$/i.test(f.name));
      return `<div class="xp-flow"><strong>${esc(f.name)}</strong> · ${esc(f.renderer || tr("Not verified"))}
        ${f.total ? " · "+esc(overview) : ""}${f.reused ? " · "+t("Unchanged file. Previous review used.") : ""}
        ${f.error ? "<p>"+esc(fileError(f))+"</p>" : ""}
        ${skipped ? "<p>"+esc(skipped)+"</p>" : ""}
        ${f.blank_pages?.length ? '<p class="muted">'+esc(phrase("{pages} intentionally left blank. No correction needed.",{pages:f.blank_pages.map(readingText).join("、")}))+'</p>' : ""}
        ${alternate ? '<p class="muted">'+t("This image was converted using another app. Check suspected layout changes in the original file.")+'</p>' : ""}
        ${(f.sheets||[]).map(s=>`<p>${esc(s.name)} · ${t(s.frozen ? "Row or column frozen":"No frozen rows or columns")} · ${t("Print area")} ${esc(s.area || tr("Automatic range"))}${s.skipped ? " · "+esc(phrase("Not inspected: {pages}",{pages:s.skipped})) : ""}</p>`).join("")}
        ${f.tasks?.length ? `<details><summary>${t("Reader tasks and answers")}</summary>
          ${f.tasks.map(a=>`<p><strong>${esc(a.question)}</strong> · ${esc(readingText(a.page))}<br>${esc(a.answer)}</p>`).join("")}</details>` : ""}</div>`;
    }).join("");
  }
  const suggestions = {
    alignment: ["Edges almost line up", "Align the start of these rows."],
    margins: ["Page edges shift as you read", "Use the same margin on comparable pages."],
    spacing: ["Uneven gaps obscure groups", "Reuse similar gaps and prefer multiples of four."],
    colors: ["Too many colors compete for attention", "Reuse colors that serve the same purpose."],
    fonts: ["Too many typefaces interrupt reading", "Keep one family for text and at most one for headings."],
    sizes: ["Too many type sizes hide the hierarchy", "Group similar sizes into a few clear levels."],
    headings: ["A skipped heading level makes sections hard to follow", "Use the next level for a subsection."],
    layouts: ["Repeated slide layouts hide changes of topic", "Use a comparison or an example when the argument changes."],
    icons: ["Icons repeat the job of bullets", "Keep one marker per item."],
    cards: ["Identical cards make different choices look alike", "Show the differences in a side-by-side comparison."],
    gradient_text: ["Gradient lettering distracts from the headline", "Try a solid text color and emphasize one key word."],
    glass: ["Repeated frosted panels blur the hierarchy", "Reserve the effect for one overlay."],
    glow: ["Colored glows make ordinary items look selected", "Use a subtle neutral shadow."],
    gradient: ["A familiar purple-blue wash masks the theme", "Try a color from the subject or brand."],
    emoji: ["Emoji icons look different across devices", "Use a single set of matching icons."],
    hero: ["Centering everything makes the opening look generic", "Align the headline with a real example."],
  };

  const designMeasures = {
    "alignment": "Row edges differ by {value}. Aim for {limit}.",
    "margins": "The margins differ by {value} of the page width. Aim for at most {limit}.",
    "spacing": "{value} gap sizes. Use up to {limit}.",
    "colors": "{value} accent colors. Use up to {limit}.",
    "fonts": "{value} font families. Use up to {limit}.",
    "sizes": "{value} type sizes. Use up to {limit}.",
    "headings": "Heading level {value} where level {limit} is expected.",
    "layouts": "{value} consecutive slides share a layout. Try varying it after {limit}.",
    "cards": "{value} identical cards in a row.",
    "glass": "At least {value} panels use this effect.",
    gradient: "A purple-blue gradient covers {coverage}% of the visible screen.",
    hero: "The headline and its supporting text are centered across {coverage}% of the screen.",
    gradient_text: "The lettering changes color within the same line.",
    glow: "A colored shadow makes this element appear to glow.",
    emoji: "A pictograph stands in for an icon here.",
    icons: "The illustration sits beside an existing bullet."
  };
  function designCards(items, esc, button, expired) {
    if (!items?.length) return "";
    const t = key => esc(tr(key));
    const needsFix = items.some(card => !card.advisory);
    return (needsFix ? `<h3>${t("Design issues to correct")}</h3>` :
      `<h3>${t("Design suggestions")}</h3><p class="hint">${t("Does not affect acceptance.")}</p>`) +
      items.map(card => {
        const m = card.measure, target = m.targets?.[0] || {}, [title, advice] = suggestions[card.kind] || [];
        if (!title) return "";
        const where = card.document ? card.document+(m.scope==="document" ? "" : " · "+readingText(card.flow)) : screenName(card.width);
        const side = {left:"Left side",center:"Center",right:"Right side"}[target.side];
        const position = m.scope==="page" ? t("Whole page") : m.scope==="document" ? t("Whole document") : t(side)+" · "+esc(target.label);
        const common = !m.added?.length && m.values?.length ? t("Common values")+" · "+esc(m.values.slice(0,4).join(", ")) : "";
        const added = m.added?.length ? esc(phrase("{n} new values in this delivery",{n:m.added.length}))+" · "+esc(m.added.slice(0,4).join(", ")) : "";
        const again = Object.entries(card.also || {}).map(([w,shot])=>button("view",esc(screenName(Number(w))),shot));
        return `<article class="goal-issue is-unsorted" data-design="${esc(card.kind)}">
          <strong>${t(m.inconsistent ? "New values differ from the existing style" : title)}</strong>
          <p>${esc(where)} · ${position}</p>
          ${common ? `<p>${common}</p>` : ""}${added ? `<p>${added}</p>` : ""}
          ${m.inconsistent ? "" : `<p>${esc(phrase(designMeasures[card.kind], {coverage:0,...m}))}</p>`}
          <p>${t(m.inconsistent ? "Use the original style for the new values listed above." : advice)} ${card.advisory ? t("Adjust manually if appropriate.") : ""}</p>
          ${expired ? "" : button("view",esc(where),card.shot)+" "+again.join(" ")}
        </article>`;
      }).join("");
  }
  const reviewAxes = ["Fit for the audience","Visual focus","Distinctive character","Clarity of information","Care in the details","Helps people achieve their goal"];
  const purposes = {identity:"Brand and impression",decision:"Making a decision",learning:"Learning and explanation",interaction:"Using the interface",general:"Balanced review"};
  const focusKey = "ccc_visual_review_focus";
  function savedFocus() {
    try { return localStorage.getItem(focusKey) || ""; } catch { return ""; }
  }
  function visualReview(r, file, esc, button) {
    const result = (file || r).visual_review;
    if (result === undefined || !["done","reused"].includes(r.status)) return "";
    const t = key => esc(tr(key));
    const label = file ? esc(file.name) : t("Web page");
    const previous = !file && (r.repaired || r.unconfirmed) && !r.undone;
    if (!result || r.expired) return '<p class="muted">'+label+' · '+t("No visual score. The images or ratings could not be verified.")+'</p>';
    const title = previous ? "Visual score before correction" : file?.skipped ? "Visual score for sampled pages" : "Visual score";
    const focus = savedFocus();
    const options = result.items.map((item,i) => {
      const extra = Math.round((result.total * .9 + item.points / item.limit * 10) * 10) / 10;
      return `<option value="${i}" ${focus===String(i)?"selected":""}>${t(reviewAxes[i])} · ${extra} / 100</option>`;
    });
    return `<details class="xp-rating"><summary>${t(title)} · <strong>${esc(result.total)} / 100</strong> · ${label}</summary>
      ${window.cccVisualReview?.radar(result) || ""}
      <p class="muted">${result.purposes.map(p=>t(purposes[p])).join(" + ")} · Claude Haiku 5.5</p>
      <p>${t("The request sets the weight of each item. This score cannot change acceptance or trigger a correction.")}</p>
      ${result.items.map((item,i) => {
        const shot = r.shots.find(s=>file ? s.document===file.name && s.page===item.picture : s.name===item.picture);
        const link = shot ? button("view",esc(file ? readingText(shot.flow) : screenName(shot.width)),shot.name) : "";
        return `<div class="xp-flow"><div class="xp-row"><strong>${t(reviewAxes[i])} · ${esc(item.points)} / ${esc(item.limit)}</strong>${link}</div>
          <span>${esc(item.note)}</span></div>`;
      }).join("")}
      <div class="xp-flow"><label>${t("Compare with a personal preference")}
        <select data-review-focus><option value="">${t("Use only the standard score")}</option>${options.join("")}</select>
      </label><p class="muted">${t("This optional comparison uses 90% of the standard score and 10% of the selected rating. Only this browser remembers your choice.")}</p></div>
    </details>`;
  }
  function html(project, r, esc) {
    if (!r) return "";
    const t = key => esc(tr(key));
    const button = (act, label, name = "") => `<button class="btn small" type="button" data-xp="${act}" data-name="${esc(name)}" title="${esc(name)}">${label}</button>`;
    const model = value => `<span title="${esc(value || "")}">${esc(modelName(value))}</span>`;
    const cost = (label, c) => !c ? "" : `<div><strong>${t(label)}</strong>
      <span>${model(c.model || c.provider)} · ${!c.tokens && c.unknown ? t("Usage not reported") : c.tokens.toLocaleString()+" Token"}${c.tokens && c.unknown ? " (" + t("Partial usage") + ")" : ""} · ${esc(c.seconds)} s</span></div>`;
    const cards = items => grouped(items).map(group => {
      const i = group[0], must = markedForRepair(i);
      const pics = [...new Map(group.flatMap(shots).map(s => [s.shot, s])).values()];
      const buttons = pics.map((s, index) => {
        if (i.document) return s.shot ? button("view",esc(readingText(s.flow)),s.shot) : "";
        const nth = pics.slice(0, index + 1).filter(p => p.width === s.width).length;
        const suffix = pics.filter(p => p.width === s.width).length > 1 ? " " + nth : "";
        return button("view", esc(screenName(s.width) + suffix), s.shot);
      });
      return `<article class="goal-issue ${must ? "is-fix" : "is-unsorted"}">
        <strong>${t(must ? "Needs correction" : "Suggested improvement")} · ${esc(cardTitle(i))}</strong>
        ${i.specified ? '<p>'+esc(phrase("You requested {size} pt. This can be hard to read on a projector. To enlarge it, try 14 pt and leave more space.",{size:i.specified}))+'</p>' :
          i.measure ? observation(group, esc) : `<p>${esc(i.document ? readingText(i.observed) : i.observed)}</p>`}
        ${i.reader_note ? `<p>${t("Reader feedback")} · ${esc(i.reader_note)}</p>` : ""}
        ${reproduce(group, pics, esc)}
        ${expectation(i, esc)}
        <div class="xp-row"><div>${r.expired ? "" : buttons.join(" ")}</div>
        ${!running && !r.unconfirmed && i.issue_id && !r.backlog?.[i.issue_id] ?
          `<button type="button" class="btn small" data-xp="solve" data-issue="${esc(i.issue_id)}">${t("Create a task for this issue")}</button>` : ""}</div>
      </article>`;
    }).join("");
    const currentModel = r.stage === "repair" ? r.repair?.model || r.repair_model || r.repair?.provider : r.check?.model || r.model;
    const running = r.status === "running", skip = r.status === "skipped";
    if (!running && progressToast && progressToast.run === r.id) {
      progressToast.dismiss?.();
      progressToast = null;
    }
    const reason = r.documents && !r.web && ["load","read","blank","control","target"].includes(r.reason) ?
      tr("The document could not be read. Check that the file opens, then try again.") :
      r.documents && r.reason==="chrome" ? tr("Install Chrome or Edge to view the document pages.") :
      ["office_open","office_busy","office_inventory","office_timeout"].includes(r.reason) && r.documents?.length === 1 ?
        fileError({name:r.documents[0],error:r.reason}) :
        tr((["office_open","office_busy"].includes(r.reason) ? reasons.office_inventory : reasons[r.reason]) || "The check was interrupted. The original acceptance still stands.");
    const first = grouped(r.initial || r.issues).length;
    const fixed = !running && fixedCount(r);
    return `<section data-no-i18n class="task-result-card xp" data-key="xp-${esc(r.id)}" data-project="${esc(project)}" data-kind="${esc(r.kind)}" data-work="${esc(r.work)}" data-run="${esc(r.id)}" data-needs-write="${!!r.needs_write}" data-solver="${esc(r.solver || "")}">
      <div class="xp-row"><h2>${t(r.documents && !r.web ? "Reading check" : "First-use check")}</h2>
        ${secondary(r,esc)}</div>
      <p role="status"><strong>${esc(summary(r))}</strong>${running ? (currentModel ? " · " + model(currentModel) : "") + (r.documents ? "" : " · " + r.steps.length + " " + t("actions")) : ""}</p>
      ${r.documents && r.status==="incomplete" && !["stopped","provider","model","answer","limit"].includes(r.reason) ? "<p>"+t("No rendered view is available. This file has not been visually verified.")+"</p>" : ""}
      ${r.reason && r.reason !== "restore" && !r.reading?.some(f=>f.error===r.reason) ? `<p data-xp-reason>${esc(reason)}</p>` : ""}
      ${r.repair_reason ? `<p>${t(r.repair_reason === "answer" ? "The AI did not return usable changes. The files are unchanged." : reasons[r.repair_reason] || reasons.write)}</p>` : ""}
      ${r.reused ? `<p>${t("No new AI use. Costs below are from the original check.")}</p>` : ""}
      ${reading(r,esc)}
      ${r.issues.some(i=>i.document) ? '<p class="hint">'+t("Document corrections are not automatic yet. Create a correction task for AI to fix the issues.")+'</p>' : ""}
      ${nextAction(r,project,esc)}
      ${r.repaired && !running && !r.undone && r.design?.some(c=>!c.advisory && !c.document) ? "<p>"+t("Some design changes still need attention. Create a task to finish them.")+"</p>" : ""}
      ${r.local_fonts && r.repaired && !r.undone && !r.restored ? "<p>"+t(r.repair ? "Restored the original fonts locally." : "Restored the original fonts locally. No AI was needed for this edit.")+"</p>" : ""}
      ${r.attempted && (!fixed || r.issues?.length) && !r.reason && !r.repair_reason && !r.undone && !r.restored && !r.resolved ? `<p>${first ? t("Issues found")+" "+first+" · " : ""}${fixed ? esc(fixedText(fixed)) : t(r.repaired ? "Corrected once" : running ? "Correcting issues once" : "One attempt made without applying changes")}</p>` : ""}
      ${r.scope_rejected ? "<p>"+t("Only the font fix was applied. Other changes were outside the requested scope.")+"</p>" : ""}
      ${corrections(r,esc)}
      ${r.unconfirmed && r.issues?.length ? `<p>${t("These earlier issues still need confirmation.")}</p>` : ""}
      ${skip ? "" : `<div class="xp-cost">${cost("First-use check", r.check)}${cost("Automatic correction", r.repair)}
        <div><strong>${t("Elapsed time")}</strong> ${esc(r.seconds || 0)} s</div></div>`}
      ${visualReview(r,null,esc,button)}
      ${(r.reading || []).map(file => visualReview(r,file,esc,button)).join("")}
      ${cards(r.issues)}
      ${designCards(r.design,esc,button,r.expired)}
      ${r.initial_design?.length ? `<details><summary>${t("Before correction: design suggestions")}</summary>${designCards(r.initial_design,esc,button,r.expired)}</details>` : ""}
      ${r.flows?.length ? `<details><summary>${t("What the visitor tried")} (${r.flows.length})</summary>
        ${r.flows.map(f => `<div class="xp-flow"><strong>${esc(stageName(f.stage))} · ${esc(screenName(f.width))} · ${f.status==="不適用" ? t("Not applicable") : f.status==="沒驗到" ? t("Not checked") : esc(f.status)}</strong>
          <p>${esc(flowName(f.flow))}</p><span class="muted">${f.status==="不適用" ? t("This step does not apply to the request or the screen.") : f.status==="沒驗到" ? t("The check could not operate this control. Other steps were checked separately.") : esc(f.evidence)}</span></div>`).join("")}</details>` : ""}
      ${r.initial?.length ? `<details><summary>${t("Before correction")} (${first})</summary>${cards(r.initial)}</details>` : ""}
      ${r.expired ? `<p>${t("Earlier screenshots have expired.")}</p>` : ""}
      ${r.shots.length ? `<details class="xp-shots"><summary>${t(r.documents && !r.web ? "Page images" : "Screenshots")} (${r.shots.length})</summary>${r.shots.map(s =>
        `<div class="xp-row"><span title="${esc(s.name)}">${s.document ? esc(s.document) : esc(screenName(s.width))+" · "+esc(stageName(s.stage))} · ${esc(s.document ? readingText(s.flow) : flowName(s.flow))}</span>
          <div>${button("view", t("View picture"), s.name)} ${button("copy", t("Copy to project"), s.name)}</div></div>`).join("")}</details>` : ""}
      ${r.steps.length ? `<details><summary>${esc(phrase("Actions taken ({n} steps)", {n:r.steps.length}))}</summary><ol>
        ${r.steps.map(s => `<li>${esc(screenName(s.width))} · ${t("action." + s.action[0])}
          ${s.action[0] === "width" ? "" : esc(s.action.slice(1).filter(x => x !== "page").join(" · "))}
          ${s.error ? t("Not performed") : ""}</li>`).join("")}</ol></details>` : ""}
    </section>`;
  }
  function expectation(i, esc) {
    const result = i.document ? readingText(i.expected) ||
      tr("Add the missing information here so readers can complete the task.") : i.expected;
    return result ? `<p>${esc(tr("Expected result"))} · ${esc(result)}</p>` : "";
  }
  function correctionCard(project, item, esc) {
    const i = item.issue;
    const details = i.measure ? observation([i], esc) : `<p>${esc(i.document ? readingText(i.observed) : i.observed)}</p>`;
    const images = item.shots.map((s, n) => `<button class="btn small" type="button"
      data-xp="view" data-name="${esc(s.name)}">${esc(s.document ? readingText(s.flow) : screenName(s.width)+" "+(n+1))}</button>`).join(" ");
    return `<article class="goal-issue xp" data-project="${esc(project)}" data-run="${esc(item.run)}">
      <strong>${esc(cardTitle(i))}</strong>${details}${i.document ? expectation(i, esc) : ""}
      ${i.reader_note ? `<p>${esc(tr("Reader feedback"))} · ${esc(i.reader_note)}</p>` : ""}
      ${i.steps ? `<p class="muted">${esc(i.document ? phrase("Where to look: {where}",{where:readingText(i.steps)}) : phrase("How to see this issue: {steps}", {steps:flowName(i.steps)}))}</p>` : ""}
      <div class="goal-buttons">${images || (i.document && !i.shot ? "" : esc(tr("The screenshot is no longer available.")))}</div></article>`;
  }
  function bind(api, toast, promptAuthorize, showModal) {
    document.addEventListener("change", event => {
      if (!event.target.matches("[data-review-focus]")) return;
      const value = event.target.value;
      document.querySelectorAll("[data-review-focus]").forEach(select => { select.value = value; });
      try {
        if (value) localStorage.setItem(focusKey,value);
        else localStorage.removeItem(focusKey);
      } catch { /* Browser storage can be disabled. */ }
    });
    const post = {method:"POST",body:{}};
    const endpoint = (p,id,action) => "/projects/" + encodeURIComponent(p) + "/experience/" + encodeURIComponent(id) + "/action/" + action;
    const resumeKey = "ccc_experience_resume";
    async function readiness(project) {
      const [{providers}, settings] = await Promise.all([api("/connect/providers",{timeout:35000}), api("/projects/"+encodeURIComponent(project)+"/settings")]);
      const native = ["codex","claude"];
      const projectTools = Object.values(settings.editable.roles).map(r => r.provider);
      const installed = native.filter(k => providers[k]?.installed);
      const ready = installed.filter(k => providers[k].logged_in);
      return {ready:ready.find(k => projectTools.includes(k)), needsTeam:!!ready.length,
        tool:installed.find(k => projectTools.includes(k)) || installed[0]};
    }
    offerAI = async (project,run) => {
      const slot = [...document.querySelectorAll(".xp")].find(el=>el.dataset.run===run)?.querySelector("[data-xp-provider]");
      if (!slot) return;
      try {
        const {ready,needsTeam,tool} = await readiness(project);
        const button = slot.querySelector("button");
        button.textContent = ready ? tr("Run first-use check again") : needsTeam ? tr("Choose an AI for this project") :
          tool ? phrase("Sign in to {tool}",{tool:tool === "codex" ? "Codex":"Claude Code"}) : tr("Set up a local AI");
        if (ready) {
          const reason = slot.closest(".xp").querySelector("[data-xp-reason]");
          if (reason) reason.textContent = phrase("You can check again now. {tool} is signed in and available.",{tool:ready === "codex" ? "Codex" : "Claude Code"});
          button.dataset.provider = ready;
        }
        button.dataset.xp = ready ? "retry" : "setup";
        button.dataset.destination = needsTeam ? "#/p/"+encodeURIComponent(project)+"/overview/team" : "#/settings/cli"+(tool ? "-"+tool : "");
        slot.querySelector(".hint").textContent = tr(ready ? "Try the check once. Keep the accepted work and earlier evidence." :
          needsTeam ? "Choose a signed-in AI and save. The check will resume automatically." : "After sign-in the check will resume. You may need to choose the AI for this project.");
      } catch (e) { slot.querySelector(".hint").textContent = tr("Could not check sign-in. Open AI settings and try again."); }
    };
    resumeAI = async project => {
      const saved = sessionStorage.getItem(resumeKey);
      if (!saved) return;
      const {p,id,work,at} = JSON.parse(saved);
      if (project && project !== p) return;
      if (Date.now()-at > 600000) { sessionStorage.removeItem(resumeKey); return; }
      try {
        const {ready,needsTeam} = await readiness(p);
        if (sessionStorage.getItem(resumeKey) !== saved) return;
        if (!ready) {
          if (needsTeam) location.hash = "#/p/"+encodeURIComponent(p)+"/overview/team";
          return;
        }
        sessionStorage.removeItem(resumeKey);
        await api(endpoint(p,id,"resume-"+ready),post);
        location.hash = taskURL(p,work);
      } catch(e) { toast(e.message,true); }
    };

    document.addEventListener("click", async event => {
      const button = event.target.closest("[data-xp]");
      if (!button || button.disabled) return;
      const act = button.dataset.xp;
      if (act === "results") {
        document.querySelector('[data-task-pane="results"]')?.click();
        document.querySelector(".xp")?.scrollIntoView({block:"nearest"});
        return;
      }
      const r = button.closest(".xp").dataset;
      const choice = button.closest("[data-file]")?.dataset;
      const enc = encodeURIComponent;
      const base = "/projects/" + enc(r.project) + "/experience/";
      const path = base + enc(r.run) + "/images/" + enc(button.dataset.name);
      const post = {method:"POST", body:{}};
      button.disabled = true;
      let sent = false;
      if (act === "stop") button.textContent = tr("Stopping…");
      try {
        if (act === "setup") {
          if (!button.dataset.destination) await offerAI(r.project,r.run);
          sessionStorage.setItem(resumeKey,JSON.stringify({p:r.project,id:r.run,work:r.work,at:Date.now()}));
          location.hash = button.dataset.destination || "#/settings/cli";
        } else if (act === "solver") {
          location.hash = taskURL(r.project,r.solver);
        } else if (["repair","retry","browser","stop","restore","undo","keep","replace","solve"].includes(act)) {
          const execute = async () => {
            const action = act === "retry" && button.dataset.provider ? "resume-"+button.dataset.provider : act;
            if (button.dataset.issue) post.body={issue:button.dataset.issue};
            if (choice) post.body = {path:choice.file, version:choice.version, confirmed:act === "replace"};
            const result = await api(endpoint(r.project,r.run,action),post);
            sent = true;
            if (result.goal_id) { location.hash = taskURL(r.project,result.goal_id); return; }
            if (choice || (result.resolved && act !== "undo"))
              toast(tr(result.remaining ? "File choice saved." : "All files handled. Check the result again."));
            else if (result.restored === false) toast(tr("Some files were not restored. Review the marked files."),true);
            else if (result.restored) toast(tr("Previous files restored."));
            else {
              const message = result.stopping ? "Stopping…" : act === "repair" ? "Automatic correction started." : "First-use check started.";
              progressToast = {run:result.id || r.run, dismiss:toast(tr(message))};
            }
            document.dispatchEvent(new CustomEvent("xp-refresh", {detail:{run:r.run, action:act}}));
          };
          const confirm = () => act === "replace" ? showModal({
            title:tr("Restore the version before the check"), danger:true, confirmLabel:tr("Confirm replacement"),
            body:phrase(choice.version === "missing" ? "Recreate {path} using the version saved before the check?" :
              "This replaces later changes to {path} with the version saved before the check. Continue?",{path:choice.file}),
            onSubmit:execute
          }) : act === "undo" ? showModal({title:"Undo this automatic correction",
            body:"Restore all files changed by this correction and show the original issues again?",confirmLabel:"Undo correction",onSubmit:execute}) : execute();
          if (r.needsWrite === "true" && ["repair","restore","undo","replace"].includes(act)) {
            promptAuthorize(r.project, () => Promise.resolve(confirm()).catch(err => toast(err.message,true)),
              "Allow AI to edit files in this project until you turn off writing on the project page.");
          } else await confirm();
        } else if (act === "copy") {
          const result = await api(path, post);
          toast(tr("Picture saved in the project.") + " " + result.path);
        } else {
          const result = await api(path);
          const dialog = document.createElement("dialog");
          dialog.className = "xp-preview";
          const close = document.createElement("button"), img = document.createElement("img");
          close.className = "btn small";
          close.textContent = tr("Close");
          close.onclick = () => dialog.close();
          img.alt = button.dataset.name;
          img.src = "data:image/png;base64," + result.image;
          dialog.append(close, img);
          dialog.onclose = () => dialog.remove();
          document.body.append(dialog);
          dialog.showModal();
        }
      } catch (err) { toast(window.cccI18n.error(err.message), true); }
      finally {
        if (act !== "stop" || !sent) button.disabled = false;
        if (act === "stop" && !sent) button.textContent = tr("Stop this check");
      }
    });
  }
  function summaryWithoutDirection(text) {
    return text.split("\n").filter(line =>
      !/^\s*(?:(?:[-*]|\d+[.)、])\s*)?(?:設計依據|設計方向|Design direction)\s*[:：]/i.test(line)
    ).join("\n").trim();
  }
  function direction(lines, esc) {
    if (!lines?.length) return "";
    const basis = new Set();
    const points = lines.map(line => line.replace(/^((?:「[^」]+」\s*)+)·\s+/, (_, quoted) => {
      for (const q of quoted.match(/「[^」]+」/g)) basis.add(q);
      return "";
    }));
    return `<section class="task-result-card"><h3>${esc(tr("Design direction"))}</h3>
      ${basis.size ? `<p class="muted">${esc(tr("From your request"))} · ${esc([...basis].join(" "))}</p>` : ""}
      <ul>${points.map(line => `<li>${esc(line)}</li>`).join("")}</ul></section>`;
  }
  return { reviewAxes, purposes, reasons, requiredFixes, direction, summaryWithoutDirection, html, bind, step, slowStop, correctionCard, resume: project => resumeAI(project) };
})();
