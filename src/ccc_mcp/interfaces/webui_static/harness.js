// "Your harness": one file holding what you installed and how your team is set up, to take to another computer.
// The card lives on the Settings page. Everything from the server or from an uploaded file goes through esc().
window.cccHarness = function (ctx) {
  "use strict";
  const { api, request, esc, UI, toast, showModal, pageCard } = ctx;
  const T = (text) => esc(UI.translate(text));
  const tr = (text, values = {}) => Object.entries(values).reduce((out, [key, value]) => out.replace(`{${key}}`, value), UI.translate(text));
  const TOOL = { ccc: "MemoWagon", "claude-code": "Claude Code", codex: "Codex", gemini: "Gemini CLI (Beta)" };

  const box = () => document.getElementById("harness-card");

  function jobHtml(job) {
    if (!job || job.state === "idle") return "";
    const failed = job.result?.failed || [];
    const head = job.state === "running" ? T("Importing…")
      : job.state === "failed" ? `${T("The import did not finish:")} <span data-no-i18n>${esc(job.error || "")}</span>`
        : esc(tr("Import finished: {done} done, {failed} not done.", { done: (job.result?.done || []).length, failed: failed.length }));
    return `<p class="builtin-note ${job.state === "failed" || failed.length ? "is-bad" : job.state === "done" ? "is-good" : ""}" role="status">${head}</p>
      ${failed.length ? `<ul class="harness-failed" data-no-i18n>${failed.map((item) => `<li>${esc(item.item)}：${esc(item.why)}</li>`).join("")}</ul>` : ""}
      ${job.state === "running" && job.log?.length ? `<pre class="builtin-log mono" data-no-i18n>${esc(job.log.slice(-10).join("\n"))}</pre>` : ""}`;
  }

  function cardHtml(have) {
    const projects = have.projects.map((item) => `<option value="${esc(item.id)}" data-no-i18n>${esc(item.id)}</option>`).join("");
    const team = have.template
      ? `<div class="harness-team">
          <span>${esc(tr("An imported team template is ready ({roles} custom roles, {workflows} workflows).", have.template))}</span>
          <select id="harness-apply-project" aria-label="${T("Project")}">${projects}</select>
          <button type="button" class="btn small" id="harness-apply" ${have.projects.length ? "" : "disabled"}>${T("Apply to this project")}</button>
        </div>` : "";
    return pageCard("download", "Your harness",
      esc(UI.translate("Pack what you have installed and how your team is set up into one file, and bring it back on another computer. Projects, sign-ins and API keys are never included.")),
      `<div class="harness-actions">
        <button type="button" class="btn primary" id="harness-export">${T("Export…")}</button>
        <button type="button" class="btn" id="harness-import">${T("Import…")}</button>
        <input type="file" id="harness-file" accept=".zip,application/zip" hidden />
      </div>${team}<div id="harness-job">${jobHtml(have.job)}</div>`);
  }

  async function render() {
    if (!box()) return;
    let have;
    try { have = await api("/harness", { timeout: 20000 }); } catch (err) { if (box()) box().textContent = err.message; return; }
    if (!box()) return;
    box().innerHTML = cardHtml(have);
    UI.localize(box());
    bind(have);
    if (have.job.state === "running") watch();
  }

  function watch() {
    setTimeout(async function again() {
      if (!box()) return;
      let have;
      try { have = await api("/harness", { timeout: 20000 }); } catch (_) { setTimeout(again, 2000); return; }
      if (!box()) return;
      if (have.job.state !== "running") { await render(); return; }
      const target = document.getElementById("harness-job");
      if (target) target.innerHTML = jobHtml(have.job);
      setTimeout(again, 2000);
    }, 1500);
  }

  // ---- export ----------------------------------------------------------------------------------------
  function exportDialog(have) {
    const rows = [
      ...have.ccc_skills.map((item) => ["ccc_skills", item.id, `${UI.translate("MemoWagon skill")}：${item.id}`, true]),
      ...have.installed.map((item) => ["installed", item.id, `${UI.translate("From the directory")}：${item.id}（${item.repo}）`, true]),
      ...have.mcp.map((item) => ["mcp", item.name, `MCP：${item.name}（${item.command}）`, true]),
      ...have.global_skills.map((item) => ["global_skills", item.key, `${UI.translate("Other skill")}（${TOOL[item.tool]}）：${item.name}`, false]),
    ];
    const options = [["", UI.translate("Do not include a team set-up")], ...have.projects.map((item) =>
      [item.id, tr("The team of {id} ({roles} custom roles, {workflows} workflows)", item)])];
    showModal({
      title: "Export your harness",
      body: UI.translate("Tick what goes into the file. Skills you installed yourself are left unticked: they may hold your own or your company's information. Check before you share the file."),
      fields: [
        ...rows.map(([, , label, checked]) => ({ type: "checkbox", label, checked })),
        { type: "select", label: UI.translate("Team template"), value: have.projects[0]?.id || "", options },
      ],
      confirmLabel: "Export",
      onSubmit: async (values) => {
        const selection = { ccc_skills: [], installed: [], mcp: [], global_skills: [], team: values[rows.length] || null };
        rows.forEach(([group, id], index) => { if (values[index]) selection[group].push(id); });
        const response = await request("/harness/export", { method: "POST", json: { selection } });
        const left = Number(response.headers.get("X-CCC-Harness-Left-Out") || 0);
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = url;
        link.download = `memowagon-harness-${new Date().toISOString().slice(0, 10)}.zip`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        toast(left ? tr("Exported. {n} files that may hold keys or are too large were left out.", { n: left }) : "Exported.");
      },
    });
  }

  // ---- import ----------------------------------------------------------------------------------------
  function importDialog(seen) {
    const there = (item) => item.exists ? `（${UI.translate("already here: replaced, old copy kept")}）` : "";
    const rows = [
      ...seen.skills.map((item) => ["skills", item.key, `${TOOL[item.area]}：${item.name}${there(item)}`, !item.exists]),
      ...seen.installed.map((item) => ["installed", item.id,
        `${UI.translate("Download again")}：${item.id}（${item.repo}）${there(item)}`, !item.exists]),
      ...seen.mcp.map((item) => ["mcp", item.name,
        `MCP：${item.name}（${[item.command, ...item.args].join(" ")}）${item.found ? "" : `（${UI.translate("its program is not installed here")}）`}`,
        item.found && !item.exists]),
    ];
    if (seen.team) rows.push(["team", "team", tr("Team template ({roles} custom roles, {workflows} workflows)", seen.team), true]);
    showModal({
      title: "Import a harness",
      body: UI.translate("Only import a file you made or trust: its skills give instructions to an AI that can change files here, and MCP servers are programs that run. Tick what to bring in."),
      fields: rows.map(([, , label, checked]) => ({ type: "checkbox", label, checked })),
      confirmLabel: "Import",
      onSubmit: async (values) => {
        const selection = { skills: [], installed: [], mcp: [], team: false };
        rows.forEach(([group, id], index) => {
          if (!values[index]) return;
          if (group === "team") selection.team = true; else selection[group].push(id);
        });
        await api("/harness/import", { method: "POST", body: { selection } });
        await render();
      },
    });
  }

  function bind(have) {
    document.getElementById("harness-export").onclick = () => exportDialog(have);
    const file = document.getElementById("harness-file");
    document.getElementById("harness-import").onclick = () => file.click();
    file.onchange = async () => {
      if (!file.files[0]) return;
      try {
        const response = await request("/harness/inspect", { method: "POST", body: file.files[0] });
        importDialog(await response.json());
      } catch (err) { toast(err.message, true); }
      file.value = "";
    };
    const apply = document.getElementById("harness-apply");
    if (apply) apply.onclick = () => {
      const project = document.getElementById("harness-apply-project").value;
      showModal({
        title: "Apply the team template?",
        body: tr("This replaces the team, workflows and review settings of {id}. Its folder, test command and tasks already started are not touched. Imported custom roles do nothing until you confirm them on the project page.", { id: project }),
        confirmLabel: "Apply to this project",
        onSubmit: async () => {
          const result = await api("/harness/apply-team", { method: "POST", body: { project_id: project } });
          toast(result.roles_to_confirm.length
            ? tr("Applied. {n} imported roles wait for you to confirm them on the project page.", { n: result.roles_to_confirm.length })
            : "Applied.");
        },
      });
    };
  }

  return { render };
};
