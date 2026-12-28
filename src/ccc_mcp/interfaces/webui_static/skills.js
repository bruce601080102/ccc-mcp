// "Skills & MCP": the two ways to give the AI team more to work with.
//
// * A Skill is a written guide (a SKILL.md file) that is added to every role's briefing. It is installed
//   once and shared by every project.
// * An MCP server is a small local program that gives the AI extra abilities. It is installed for one
//   project, and only the tools you tick may be used.
//
// Everything from the server is put into the page through esc().
window.cccSkills = function (ctx) {
  "use strict";
  const { api, esc, UI, layout, toast, showModal, confirmTextModal, mountModal, closeModal, stale, getGen,
    loadingView, errorView, rememberedProject, pageCard } = ctx;
  const T = (text) => esc(UI.translate(text));
  let chosenProject = "";
  // Looking through the computer for skills and programs: far slower on some machines (Windows) than other reads.
  const slow = { timeout: 90000 };
  const marketChip = () => `<span class="pill is-market">${T("From the market")}</span>`;
  let tab = "skills";                 // which half of the page is shown
  const opened = new Set();           // rows and folds the person opened: a repaint keeps them open

  async function render() {
    const gen = getGen();
    layout(loadingView());
    let installed = [], discovered = [], projects = [], builtin = { skills: [], tools: {}, job: { state: "idle" } };
    try {
      [installed, discovered, projects, builtin] = await Promise.all([api("/skills"), api("/skills/discover", slow), api("/projects"), api("/skills/builtin", slow)]);
    } catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    // what is on this computer, by folder name: the cards ask whether a skill is only writing, and whether shared
    builtin.local = Object.fromEntries(discovered.filter((item) => item.usable).map((item) => [skillKey(item), item]));
    // who may have which skill run: read before the cards are drawn, so a ticked switch shows as ticked
    builtin.access = Object.fromEntries(discovered.filter((item) => item.chatgpt).map((item) => [skillKey(item), item.chatgpt]));
    const wanted = chosenProject || rememberedProject();
    const projectId = (projects.find((p) => p.id === wanted) || projects[0] || {}).id || "";
    chosenProject = projectId;
    let mcp = { discovered: [], installed: {} };
    let calls = [];
    let mcpFailed = "";
    if (projectId) {
      try {
        [mcp, calls] = await Promise.all([api(`/projects/${encodeURIComponent(projectId)}/mcp`, slow), api("/mcp/calls")]);
      } catch (err) { mcpFailed = err.message; }      // the skills half of the page still works
      if (stale(gen)) return;
    }

    // -- Skills: one row per skill, however many places it is in
    const skillRows = mySkills(builtin, discovered, installed);

    // -- MCP servers
    const servers = Object.entries(mcp.installed || {});
    const serverRows = servers.map(([name, spec]) => `
      <tr>
        <td><strong>${esc(name)}</strong> ${String(spec.source || "").startsWith("registry:") ? marketChip() : ""}<div class="table-sub mono">${esc(spec.command || "")}</div></td>
        <td><span class="pill ${spec.scope === "global" ? "neutral" : "accent"}">${T(spec.scope === "global" ? "Global" : "Project only")}</span></td>
        <td class="num">${esc((spec.allowed_tools || []).length)}</td>
        <td>${spec.command_exists ? `<span class="pill positive">${T("found")}</span>` : `<span class="pill negative">${T("missing")}</span>`}</td>
        <td class="table-actions"><button type="button" class="btn small" data-tools="${esc(name)}" ${spec.command_exists ? "" : "disabled"}>${T("Tools")}</button>${spec.scope === "project" ? `<button type="button" class="btn small danger" data-remove-server="${esc(name)}">${T("Remove")}</button>` : `<span class="muted" title="${esc(UI.translate("This server is installed globally. Remove it with the CLI if you intend to affect every project."))}"> · ${T("Global")}</span>`}</td>
      </tr>`).join("");
    const found = (mcp.discovered || []).filter((item) => item.transport === "stdio");
    const foundRows = found.map((item, index) => `
      <li class="server-row">
        <span class="server-avatar" aria-hidden="true">${esc((item.name || "?").slice(0, 1).toUpperCase())}</span>
        <div class="server-main"><strong>${esc(item.name)}</strong><span class="server-client">${T(item.client)}</span><code class="server-command" title="${esc(item.command || "")}">${esc(item.command || "")}</code></div>
        ${item.has_env ? `<span class="pill warning">env</span>` : `<span class="pill neutral">stdio</span>`}
        <button type="button" class="btn small" data-install="${index}">${T("Install")}</button>
      </li>`).join("");
    const recent = calls.filter((entry) => entry.project === projectId).slice(-8).reverse();
    const callRows = recent.map((entry) => `
      <tr><td class="mono">${esc(entry.ts || "")}</td><td>${esc(entry.server || "")}</td><td class="mono">${esc(entry.tool || "")}</td>
        <td>${entry.error || entry.is_error ? `<span class="pill negative">${T("Error")}</span>` : `<span class="pill positive">${T("Succeeded")}</span>`}</td></tr>`).join("");

    const picker = projects.length ? `
      <div class="team-flow-row">
        <label class="team-flow-label" for="skills-project">${T("Project")}</label>
        <select id="skills-project">${projects.map((p) => `<option value="${esc(p.id)}"${p.id === projectId ? " selected" : ""} data-no-i18n>${esc(p.id)}</option>`).join("")}</select>
      </div>` : "";
    const mcpBody = servers.length
      ? `<div class="table-wrap"><table><thead><tr><th>${T("Name")}</th><th>${T("Scope")}</th><th class="num">${T("Tools")}</th><th>${T("Status")}</th><th></th></tr></thead><tbody>${serverRows}</tbody></table></div>`
      : `<div class="empty">${T("Nothing installed yet. Search below and press Install.")}</div>`;

    const fold = (key, title, body) => `<details class="skill-fold" data-more="${key}"${opened.has(key) ? " open" : ""}><summary>${title}</summary><div class="skill-fold-body">${body}</div></details>`;
    const tabButton = (key, label, count) => `<button type="button" class="tab${tab === key ? " active" : ""}" role="tab" id="skills-tab-${key}" aria-controls="skills-pane-${key}" aria-selected="${tab === key}" data-skills-tab="${key}">${label}${count ? ` <span class="tab-count" data-no-i18n>${count}</span>` : ""}</button>`;
    const pane = (key, body) => `<div class="settings-stack" role="tabpanel" id="skills-pane-${key}" aria-labelledby="skills-tab-${key}" data-skills-pane="${key}"${tab === key ? "" : " hidden"}>${body}</div>`;
    const mcpPane = !projectId
      ? `<div class="empty">${T("Add a project on the Projects page first. MCP servers are installed for a project.")} <a href="#/">${T("Open Projects")}</a></div>`
      : `${picker}
        ${mcpFailed ? `<p class="builtin-note is-bad">${T("The MCP servers of this computer could not be listed. Press Refresh to try again.")} <span data-no-i18n>${esc(mcpFailed)}</span></p>` : ""}
        ${pageCard("server", "Installed in this project", "", mcpBody, "", { flush: servers.length > 0 })}
        ${pageCard("search", "Add a server", "", mcpSearchHtml())}
        ${fold("mcp-found", `${T("Found on this computer")} <span class="tab-count" data-no-i18n>${found.length}</span>`,
          `${found.length ? `<ul class="server-list">${foundRows}</ul>` : `<div class="empty">${T("No local MCP servers were discovered.")}</div>`}
           <p class="skill-fold-foot"><button type="button" class="btn small" id="mcp-install-by-name">${T("Install by name…")}</button></p>`)}
        ${recent.length ? fold("mcp-calls", `${T("Recent MCP calls")} <span class="tab-count" data-no-i18n>${recent.length}</span>`,
          `<div class="table-wrap"><table><thead><tr><th>${T("Time")}</th><th>${T("Server")}</th><th>${T("Tool")}</th><th>${T("Status")}</th></tr></thead><tbody>${callRows}</tbody></table></div>`) : ""}`;

    layout(`
      <div class="title-row"><div><h1>Skills &amp; MCP</h1><div class="sub">${T("Extra guidance and local tools your AI team can use.")}</div></div>
        <div class="title-actions"><button type="button" class="btn" id="skills-refresh">${T("Refresh")}</button></div></div>
      <div class="tabs skills-tabs" role="tablist">${tabButton("skills", T("Skills"), skillRows.count)}${tabButton("mcp", "MCP", servers.length)}</div>
      ${pane("skills", `
        ${pageCard("search", "Add a skill", "", searchHtml())}
        ${pageCard("package", "My skills", skillRows.count ? T("Choose a skill to manage who can use it.") : "",
          `${skillRows.waiting}<div class="my-skills">${skillRows.html || `<div class="empty">${T("No Skills are installed yet. Search above to add one.")}</div>`}</div>`, "", { flush: true })}
        ${skillRows.recommended ? pageCard("package", "Recommended skills", "", `<div class="my-skills">${skillRows.recommended}</div>`) : ""}`)}
      ${pane("mcp", mcpPane)}`);

    document.querySelectorAll("[data-skills-tab]").forEach((button) => {
      button.onclick = () => {
        tab = button.dataset.skillsTab;
        document.querySelectorAll("[data-skills-tab]").forEach((other) => {
          other.classList.toggle("active", other === button);
          other.setAttribute("aria-selected", String(other === button));
        });
        document.querySelectorAll("[data-skills-pane]").forEach((each) => { each.hidden = each.dataset.skillsPane !== tab; });
      };
    });
    document.querySelectorAll("details[data-more]").forEach((box) => {
      box.ontoggle = () => { if (box.open) opened.add(box.dataset.more); else opened.delete(box.dataset.more); };
    });
    document.querySelectorAll("[data-give-roles]").forEach((button) => {
      button.onclick = async () => {
        button.disabled = true;
        const skill = discovered[Number(button.dataset.giveRoles)];
        try {
          await api("/skills/install-discovered", { method: "POST", body: { id: skill.id, path: skill.path } });
          toast("Every AI role can now read this skill's guide.");
        } catch (err) { toast(err.message, true); }
        await render();
      };
    });
    document.getElementById("skills-refresh").onclick = render;
    bindBuiltin(builtin);
    bindSearch(builtin);
    bindChatgpt(render);
    bindShare(render);
    bindCopy(discovered, render);
    bindMcpSearch(projectId, mcp.installed || {});
    const picked = document.getElementById("skills-project");
    if (picked) picked.onchange = () => { chosenProject = picked.value; render(); };

    document.querySelectorAll("[data-remove-skill]").forEach((button) => {
      button.onclick = () => {
        const skillId = button.dataset.removeSkill;
        confirmTextModal({
          title: "Remove Skill",
          description: `${skillId}\n\n${UI.translate("This removes the Skill from every project's future handoffs. Source files on your computer remain unchanged.")}`,
          challenge: `REMOVE SKILL ${skillId}`, confirmLabel: "Remove",
          onConfirm: async (typed) => {
            await api(`/skills/${encodeURIComponent(skillId)}/remove`, { method: "POST", body: { confirm: typed } });
            toast("Skill removed.");
            await render();
          },
        });
      };
    });

    document.querySelectorAll("[data-install]").forEach((button) => {
      button.onclick = () => openMcpInstall(projectId, found[Number(button.dataset.install)]);
    });
    const byName = document.getElementById("mcp-install-by-name");
    if (byName) byName.onclick = () => openMcpInstallByName(projectId);
    document.querySelectorAll("[data-tools]").forEach((button) => {
      button.onclick = () => openMcpTools(projectId, button.dataset.tools);
    });
    document.querySelectorAll("[data-remove-server]").forEach((button) => {
      button.onclick = () => {
        const name = button.dataset.removeServer;
        showModal({
          title: "Remove from project",
          body: `${name}\n${UI.translate("This removes this project's MCP access. The MCP program itself stays installed on your computer.")}`,
          confirmLabel: "Remove",
          danger: true,
          onSubmit: async () => {
            await api(`/projects/${encodeURIComponent(projectId)}/mcp/${encodeURIComponent(name)}/remove`, { method: "POST" });
            toast("MCP server removed.");
            await render();
          },
        });
      };
    });
  }

  // ---- built-in skills ------------------------------------------------------------------------------
  // "ChatGPT may have this run by the AI on this computer": one switch per skill, with the tool that runs it.
  // the folder's name; Windows writes paths with backslashes
  const baseName = (path) => String(path || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop();
  // a skill's name on this page: its folder, or the name a GitHub Copilot prompt file becomes
  const skillKey = (item) => item.key || baseName(item.path);
  const TOOL_NAMES = { gemini: "Gemini CLI (Beta)", "claude-code": "Claude Code", codex: "Codex", copilot: "GitHub Copilot" };

  // Copy a skill found for one AI tool to the others; a Copilot prompt file is converted to a SKILL.md on the way.
  function copyButtons(item) {
    if (!item) return "";
    const missing = Object.keys(TOOL_NAMES).filter((tool) => !(item.in_tools || []).includes(tool));
    const note = item.format === "copilot-prompt"
      ? `<p class="muted skill-why">${T("This is a GitHub Copilot prompt file. Copying it turns it into a skill the other tools can read; the questions VS Code would ask become questions the AI asks you.")}</p>` : "";
    if (!missing.length) return note;
    return `${note}<p class="skill-copy"><span class="muted">${T("Also use it in:")}</span> ${missing.map((tool) => `<button type="button" class="btn small" data-copy-skill="${item.index}" data-copy-tool="${tool}"><span data-no-i18n>${esc(TOOL_NAMES[tool])}</span></button>`).join(" ")}</p>`;
  }

  function bindCopy(discovered, render) {
    document.querySelectorAll("[data-copy-skill]").forEach((button) => {
      button.onclick = async () => {
        const skill = discovered[Number(button.dataset.copySkill)];
        const tool = button.dataset.copyTool;
        button.disabled = true;
        try {
          await api("/skills/copy", { method: "POST", body: { id: skill.id, path: skill.path, tool } });
          toast(UI.translate("Copied. {tool} can use it the next time it starts.").replace("{tool}", TOOL_NAMES[tool]));
        } catch (err) { toast(err.message, true); }
        await render();
      };
    });
  }
  function chatgptSwitch(name, access) {
    return `<label class="chatgpt-allow checkbox-row"><input type="checkbox" data-chatgpt-skill="${esc(name)}" ${access ? "checked" : ""} />
      <span>${T("ChatGPT may have this run on this computer")}</span>${access ? ` <span class="pill positive">${T("Run by")} <span data-no-i18n>${esc({ claude: "Claude Code", gemini: "Gemini CLI (Beta)", codex: "Codex" }[access.tool] || access.tool)}</span></span>` : ""}</label>`;
  }

  // A skill that is only writing can be read by ChatGPT itself; one with programs has to be run here.
  function shareSwitch(item) {
    if (!item) return "";
    if (!item.text_only) return `<p class="muted skill-why">${T("This skill runs programs, so ChatGPT cannot use it by itself. It can ask the AI on this computer to run it.")}</p>`;
    return `<label class="chatgpt-allow checkbox-row"><input type="checkbox" data-share-skill="${esc(item.id)}" data-share-path="${esc(item.path)}" ${item.has_commands ? "data-share-commands" : ""} ${item.already_installed ? "checked" : ""} />
      <span>${T("ChatGPT can use it directly in the chat")}</span></label>${item.has_commands ? `<p class="muted skill-why">${T("Its guide says to run some commands. ChatGPT can read them but cannot run them.")}</p>` : ""}`;
  }

  function bindShare(render) {
    document.querySelectorAll("[data-share-skill]").forEach((box) => {
      box.onchange = () => {
        const body = { id: box.dataset.shareSkill, path: box.dataset.sharePath };
        const share = (shared) => api("/skills/share", { method: "POST", body: { ...body, shared } });
        if (!box.checked) {
          share(false).then(() => { toast("ChatGPT no longer reads this skill."); return render(); })
            .catch((err) => { toast(err.message, true); render(); });
          return;
        }
        box.checked = false;      // it turns on only when the person says yes in the dialog
        showModal({
          title: "Let ChatGPT use this skill directly?",
          body: `${body.id}\n\n${UI.translate("Its written instructions are given to ChatGPT and to every AI role, in every project. Nothing is run by this. Only its main guide (SKILL.md) is read.")}${box.hasAttribute("data-share-commands") ? `\n\n${UI.translate("Its guide says to run some commands. ChatGPT can read them but cannot run them.")}` : ""}`,
          confirmLabel: "Allow",
          onSubmit: async () => {
            await share(true);
            toast("ChatGPT can now use this skill. Start a new ChatGPT chat if it does not see it.");
            await render();
          },
        });
      };
    });
  }

  function bindChatgpt(render) {
    document.querySelectorAll("[data-chatgpt-skill]").forEach((box) => {
      box.onchange = () => {
        const name = box.dataset.chatgptSkill;
        if (!box.checked) {
          api(`/skills/access/${encodeURIComponent(name)}`, { method: "POST", body: { allowed: false } })
            .then(() => { toast("ChatGPT can no longer have this skill run."); return render(); })
            .catch((err) => { toast(err.message, true); render(); });
          return;
        }
        box.checked = false;      // it turns on only when the person says yes in the dialog
        showModal({
          title: "Let ChatGPT have this skill run?",
          body: `${name}\n\n${UI.translate("From then on ChatGPT can ask the AI on this computer to run this skill, without asking you each time. The AI runs commands in a project folder that has write access; Claude Code has no sandbox. What it is asked to do is decided by ChatGPT and may come from web pages or documents nobody checked. Each run appears on the Chat page, where you can watch and stop it.")}`,
          fields: [{ type: "select", label: UI.translate("Which AI runs it"), value: "claude",
            options: [["claude", "Claude Code"], ["gemini", "Gemini CLI (Beta)"], ["codex", `Codex (${UI.translate("no network")})`]] }],
          confirmLabel: "Allow",
          onSubmit: async ([tool]) => {
            await api(`/skills/access/${encodeURIComponent(name)}`, { method: "POST", body: { allowed: true, tool } });
            toast("ChatGPT can now have this skill run.");
            await render();
          },
        });
      };
    });
  }

  // What was searched stays while the page is repainted (after an install, or when coming back to it).
  const found = { query: "", results: null, error: "", busy: false };

  function searchHtml() {
    return `<form class="skill-search" id="skill-search-form" role="search">
        <input type="search" id="skill-search-text" maxlength="100" value="${esc(found.query)}" placeholder="${esc(UI.translate("For example: ppt, pdf, code review"))}" aria-label="${esc(UI.translate("Search skills"))}" />
        <button type="submit" class="btn primary" ${found.busy ? "disabled" : ""}>${T(found.busy ? "Searching…" : "Search")}</button>
      </form>
      <p class="hint">${T("Searches skills.sh, where anyone can publish: look before installing.")}</p>
      <div id="skill-search-results">${resultsHtml()}</div>`;
  }

  function resultsHtml() {
    if (found.error) return `<p class="builtin-note is-bad">${esc(UI.error(found.error))}</p>`;
    if (!found.results) return "";
    if (!found.results.length) return `<div class="empty">${T("No skills matched. Try other words (English works best).")}</div>`;
    return `<ul class="server-list skill-results">${found.results.map((item, index) => {
      const have = Object.values(item.installed || {}).some(Boolean);
      return `<li class="server-row">
        <span class="server-avatar" aria-hidden="true">${esc(item.name.slice(0, 1).toUpperCase())}</span>
        <div class="server-main"><strong data-no-i18n>${esc(item.name)}</strong>
          <span class="server-client" data-no-i18n>${esc(item.repo)}</span>
          <span class="muted">${esc(UI.translate("{n} installs").replace("{n}", Number(item.installs).toLocaleString()))}</span>
          <span class="skill-links"><a href="${esc(item.page || `https://github.com/${item.repo}`)}" target="_blank" rel="noreferrer noopener">${T("Read about it")}</a>
          <a href="https://github.com/${esc(item.repo)}" target="_blank" rel="noreferrer noopener">GitHub</a></span></div>
        ${have ? `<span class="pill positive">${T("Installed")}</span>` : ""}
        <button type="button" class="btn small" data-found-install="${index}">${T(have ? "Reinstall" : "Install")}</button>
      </li>`;
    }).join("")}</ul>`;
  }

  function bindSearch(builtin) {
    const form = document.getElementById("skill-search-form");
    if (!form) return;
    form.onsubmit = async (event) => {
      event.preventDefault();
      const words = document.getElementById("skill-search-text").value.trim();
      if (words.length < 2) { toast("Type at least two characters to search.", true); return; }
      Object.assign(found, { query: words, busy: true, error: "" });
      form.querySelector("button").disabled = true;
      try { found.results = (await api(`/skills/search?q=${encodeURIComponent(words)}`)).results; }
      catch (err) { found.results = null; found.error = err.message; }
      found.busy = false;
      await render();
    };
    document.querySelectorAll("[data-found-install]").forEach((button) => {
      button.onclick = () => installFound(builtin, found.results[Number(button.dataset.foundInstall)]);
    });
  }

  function installFound(builtin, item) {
    const tools = Object.entries(builtin.tools);
    const have = Object.values(item.installed || {}).some(Boolean);
    const places = { gemini: `~/.gemini/skills/${item.name}`, "claude-code": `~/.claude/skills/${item.name}`, codex: `~/.agents/skills/${item.name}` };
    // A skill on the recommended list is known to need its packages, so they are ticked for it.
    const listed = builtin.skills.some((skill) => skill.listed && skill.id === item.name && skill.repo === item.repo);
    showModal({
      title: "Install this skill?",
      body: `${item.name}  (github.com/${item.repo})\n\n${UI.translate("This downloads software from the internet and runs on this computer. It is made by others, not by MemoWagon.")} ${UI.translate("Its instructions are given to an AI that can change files here, so install only what you trust.")}\n\n${tools.map(([tool]) => places[tool]).join("\n")}${have ? `\n\n${UI.translate("A skill of this name is already there. Its copy is kept in MemoWagon's backups and replaced.")}` : ""}`,
      fields: [
        ...tools.map(([, name]) => ({ type: "checkbox", label: name, checked: true })),
        { type: "checkbox", label: UI.translate("Also install its Python packages, if it has any"), checked: listed,
          hint: UI.translate("Installing packages runs their installers. They go into their own environment, not your own Python.") },
      ],
      confirmLabel: "Install",
      onSubmit: async (values) => {
        const chosen = tools.map(([tool]) => tool).filter((_, index) => values[index]);
        if (!chosen.length) throw new Error(UI.translate("Choose at least one AI tool to install this skill for."));
        await api(`/skills/builtin/${encodeURIComponent(item.name)}/install`, { method: "POST",
          body: { repo: item.repo, tools: chosen, replace: have, packages: values[tools.length] } });
        await render();
      },
    });
  }

  // The skills, one row each: what it is and who may use it. Everything else is inside the row.
  function mySkills(builtin, discovered, stored) {
    const job = builtin.job || { state: "idle" };
    const rows = new Map();
    const row = (name) => rows.get(name) || rows.set(name, { name, found: [] }).get(name);
    (builtin.skills || []).forEach((skill) => { row(skill.id).listed = skill; });
    discovered.forEach((item, index) => {
      if (item.usable) row(skillKey(item)).found.push({ ...item, index });
    });
    const claimed = new Set([...rows.values()].flatMap((r) => r.found.map((item) => item.id)).concat([...rows.keys()]));
    stored.filter((skill) => !claimed.has(skill.id)).forEach((skill) => { row(skill.id).stored = skill; });
    rows.forEach((r) => { r.stored = r.stored || stored.find((skill) => skill.id === (r.found[0]?.id || r.name)); });
    const waiting = job.skill && !(builtin.skills || []).some((skill) => skill.id === job.skill) && job.state !== "idle"
      ? `<div class="builtin-skill is-waiting"><div class="builtin-head"><strong data-no-i18n>${esc(job.skill)}</strong></div>
          <p class="builtin-note ${job.state === "failed" ? "is-bad" : ""}">${job.state === "failed" ? `${T("Not installed:")} <span data-no-i18n>${esc(job.error || "")}</span>` : T("Installing…")}</p>
          ${job.log?.length ? `<pre class="builtin-log mono" data-no-i18n>${esc(job.log.slice(-12).join("\n"))}</pre>` : ""}</div>` : "";
    // what came from the market first, so it is not lost among what the computer already had
    const list = [...rows.values()].sort((a, b) => Number(!!b.listed?.from_market) - Number(!!a.listed?.from_market) || a.name.localeCompare(b.name));
    const recommended = list.filter(r => r.listed && !r.found.length && !r.stored && !Object.values(r.listed.installed).some(Boolean));
    const renderRows = rows => rows.map(r => skillRow(builtin, r, job)).join("");
    return { waiting, count: list.length - recommended.length, html: renderRows(list.filter(r => !recommended.includes(r))),
      recommended: renderRows(recommended) };
  }

  function skillRow(builtin, r, job) {
    const { listed, found, stored } = r;
    const item = found[0];
    const names = builtin.tools || {};
    const where = listed ? Object.keys(names).filter((tool) => listed.installed[tool]).map((tool) => names[tool])
      : [...new Set(found.map((each) => each.provider))];
    const access = builtin.access?.[r.name];
    const missing = listed && !stored && !found.length && !where.length;
    const chip = (kind, text) => `<span class="pill ${kind}">${text}</span>`;
    const chips = [
      listed?.from_market ? marketChip() : "",
      ...where.map((name) => chip("neutral", `<span data-no-i18n>${esc(name)}</span>`)),
      stored ? chip("positive", T(!item || item.text_only ? "ChatGPT can read it" : "AI roles read its guide")) : "",
      access ? chip("accent", T("ChatGPT may ask to run it")) : "",
      missing ? chip("neutral", T("Not installed")) : "",
    ].join("");
    const summary = listed?.summary ? UI.translate(listed.summary) : item?.description || stored?.description || "";
    // sharing: the guide itself (everyone reads it), and running it here
    const share = item ? shareSwitch(item) : "";
    const guide = item && !item.text_only && !item.already_installed
      ? `<p><button type="button" class="btn small" data-give-roles="${item.index}">${T("Let AI roles read its guide")}</button></p>` : "";
    const unshare = stored && (!item || !item.text_only)
      ? `<p><button type="button" class="btn small danger" data-remove-skill="${esc(stored.id)}">${T(item ? "Stop AI roles reading it" : "Remove")}</button></p>` : "";
    // a Copilot prompt file is no installed skill yet: it can be run once it is copied to Claude Code or Codex
    const runnable = found.some((each) => each.format !== "copilot-prompt");
    const run = (item && runnable) || (listed && where.length) ? chatgptSwitch(r.name, access) : "";
    const copy = listed ? "" : copyButtons(found.find((each) => each.format === "skill") || item);
    const busy = job.skill === r.name && job.state !== "idle";
    const key = r.name;
    return `<details class="skill-row${listed?.from_market ? " is-market" : ""}" data-more="${esc(key)}"${listed ? ` data-builtin="${esc(listed.id)}"` : ""}${opened.has(key) || busy ? " open" : ""}>
        <summary><span class="skill-row-main"><strong data-no-i18n>${esc(listed?.name || r.name)}</strong><span class="skill-row-summary" data-no-i18n>${esc(summary)}</span></span><span class="skill-row-chips">${chips}</span></summary>
        <div class="skill-more">
          ${summary ? `<p class="muted" data-no-i18n>${esc(summary)}</p>` : ""}
          ${share}${copy}${guide}${run}${unshare}
          ${listed ? builtinDetail(builtin, listed, job) : item ? `<p class="muted mono" data-no-i18n>${found.map((each) => esc(each.path)).join("<br>")}</p>` : ""}
        </div>
      </details>`;
  }

  // Installing, reinstalling and removing a skill MemoWagon knows the source of.
  function builtinDetail(builtin, skill, job) {
    const tools = Object.entries(builtin.tools);
    const mine = job.skill === skill.id ? job : null;
    const running = job.state === "running";
    const have = Object.values(skill.installed).some(Boolean);
    const how = skill.method === "npx"
      ? UI.translate("Installed with the npx skills command.")
      : UI.translate("This computer's Node ({node}) is older than {needed}, so MemoWagon downloads the skill from GitHub itself and puts it in the same places.").replace("{node}", builtin.node || UI.translate("not found")).replace("{needed}", builtin.needed_node);
    const packages = !skill.needs_python ? "" : skill.python ? UI.translate("Python packages: ready.") : UI.translate("Its Python packages are installed into their own environment; your own Python is not changed.");
    const result = mine && mine.state === "done"
      ? mine.result?.packages === false
        ? `<p class="builtin-note is-bad">${esc(UI.translate("The skill was installed, but its Python packages were not:"))} <span data-no-i18n>${esc(mine.result.packages_error || "")}</span></p>`
        : `<p class="builtin-note is-good">${T("Installed. Open the Chat page and type /{name}.".replace("{name}", skill.id))}</p>`
      : mine && mine.state === "failed" ? `<p class="builtin-note is-bad">${T("Not installed:")} <span data-no-i18n>${esc(mine.error || "")}</span></p>` : "";
    return `<div class="skill-install">
        <div class="builtin-tools">${tools.map(([tool, name]) => `<label class="checkbox-row"><input type="checkbox" data-builtin-tool="${esc(tool)}" ${skill.installed[tool] ? "" : "checked"} ${running ? "disabled" : ""}/><span data-no-i18n>${esc(name)}</span> ${skill.installed[tool] ? `<span class="pill positive">${T("Installed")}</span>` : ""}</label>`).join("")}</div>
        <div class="builtin-actions"><button type="button" class="btn small primary" data-builtin-install ${running ? "disabled" : ""}>${T(running && mine ? "Installing…" : have ? "Install or reinstall" : "Install")}</button>
          ${have ? `<button type="button" class="btn small danger" data-builtin-remove ${running ? "disabled" : ""}>${T("Remove")}</button>` : ""}</div>
        <p class="muted skill-source">${T("From")} <a href="https://github.com/${esc(skill.repo)}" target="_blank" rel="noreferrer noopener" data-no-i18n>github.com/${esc(skill.repo)}</a>${skill.license ? ` · ${T("License")} ${T(skill.license)}` : ""} · <span data-no-i18n>${esc(how)} ${esc(packages)}</span></p>
        ${result}
        ${mine && mine.state !== "done" && mine.log?.length ? `<pre class="builtin-log mono" data-no-i18n>${esc(mine.log.slice(-12).join("\n"))}</pre>` : ""}
      </div>`;
  }

  function bindBuiltin(builtin) {
    const picked = (box) => [...box.querySelectorAll("[data-builtin-tool]:checked")].map((input) => input.dataset.builtinTool);
    document.querySelectorAll("[data-builtin]").forEach((box) => {
      const skill = builtin.skills.find((item) => item.id === box.dataset.builtin);
      const install = box.querySelector("[data-builtin-install]");
      if (install) install.onclick = () => {
        const tools = picked(box);
        if (!tools.length) { toast("Choose at least one AI tool to install this skill for.", true); return; }
        const replace = tools.some((tool) => skill.installed[tool]);
        const steps = tools.map((tool) => skill.plan[tool]).concat(skill.needs_python ? [`pip install -r requirements.txt → ${skill.env_dir}`] : []);
        showModal({
          title: "Install this skill?",
          body: `${UI.translate("This downloads software from the internet and runs on this computer. It is made by others, not by MemoWagon.")}\n\n${steps.join("\n")}${replace ? `\n\n${UI.translate("The copy already there is kept in MemoWagon's backups and replaced.")}` : ""}`,
          confirmLabel: "Install",
          onSubmit: async () => {
            await api(`/skills/builtin/${encodeURIComponent(skill.id)}/install`, { method: "POST", body: { repo: skill.repo, tools, replace } });
            await render();
          },
        });
      };
      const remove = box.querySelector("[data-builtin-remove]");
      if (remove) remove.onclick = () => {
        const tools = Object.keys(builtin.tools).filter((tool) => skill.installed[tool]);
        showModal({
          title: "Remove this skill?", danger: true,
          body: `${UI.translate("It is taken out of Claude Code and Codex. The files are moved to MemoWagon's backups, not deleted.")}\n\n${tools.map((tool) => skill.paths[tool]).join("\n")}`,
          confirmLabel: "Remove",
          onSubmit: async () => {
            await api(`/skills/builtin/${encodeURIComponent(skill.id)}/remove`, { method: "POST", body: { tools } });
            toast("Skill removed.");
            await render();
          },
        });
      };
    });
    // While something installs, look again every two seconds and repaint when it moves on.
    if (builtin.job?.state === "running") {
      const gen = getGen();
      setTimeout(async function watch() {
        if (stale(gen) || !document.querySelector("[data-builtin]")) return;
        let latest;
        try { latest = await api("/skills/builtin"); } catch (_) { setTimeout(watch, 2000); return; }
        if (stale(gen)) return;
        if (latest.job.state !== "running") { await render(); return; }
        const log = document.querySelector(".builtin-log");
        if (log) log.textContent = latest.job.log.slice(-12).join("\n");
        setTimeout(watch, 2000);
      }, 2000);
    }
  }

  // ---- find an MCP server and install it -------------------------------------------------------------
  const mcpFound = { query: "", results: null, error: "", busy: false };

  function mcpSearchHtml() {
    const list = mcpFound.error ? `<p class="builtin-note is-bad">${esc(UI.error(mcpFound.error))}</p>`
      : !mcpFound.results ? ""
        : !mcpFound.results.length ? `<div class="empty">${T("No MCP server matched. The registry searches names only (English).")}</div>`
          : `${mcpFound.results.some((item) => item.stars !== null) ? "" : `<p class="muted">${T("GitHub gave no star counts just now, so these are not sorted by stars. Try again in a minute.")}</p>`}<ul class="server-list skill-results">${mcpFound.results.map((item, index) => `<li class="server-row">
              <span class="server-avatar" aria-hidden="true">${esc(item.name.slice(0, 1).toUpperCase())}</span>
              <div class="server-main"><strong data-no-i18n>${esc(item.name)}</strong>
                <span class="server-client" data-no-i18n>${esc(item.registry_name)}</span>
                <span class="muted" data-no-i18n>${esc(item.description)}</span>
                ${item.stars === null || item.stars === undefined ? "" : `<span class="muted"><span data-no-i18n>★ ${esc(Number(item.stars).toLocaleString())}</span>${item.own_repo ? "" : ` ${T("(stars of a repository it points to; not confirmed to be the same author)")}`}</span>`}
                ${item.ok ? "" : `<span class="muted">${T(item.why)}</span>`}
                ${item.repo ? `<span class="skill-links"><a href="${esc(item.repo)}" target="_blank" rel="noreferrer noopener">${T("Read about it")}</a></span>` : ""}</div>
              <button type="button" class="btn small" data-mcp-found="${index}" ${item.ok ? "" : "disabled"}>${T(item.ok ? "Install" : "Cannot install")}</button>
            </li>`).join("")}</ul>`;
    return `<form class="skill-search" id="mcp-search-form" role="search">
        <input type="search" id="mcp-search-text" maxlength="100" value="${esc(mcpFound.query)}" placeholder="${esc(UI.translate("For example: playwright, filesystem, postgres"))}" aria-label="${esc(UI.translate("Search MCP servers"))}" />
        <button type="submit" class="btn primary" ${mcpFound.busy ? "disabled" : ""}>${T(mcpFound.busy ? "Searching…" : "Search")}</button>
      </form>
      <p class="hint">${T("Searches the official MCP registry, ordered by GitHub stars. Anyone can publish there: look before installing.")}</p>
      <div>${list}</div>`;
  }

  function bindMcpSearch(projectId, installed) {
    const form = document.getElementById("mcp-search-form");
    if (!form) return;
    form.onsubmit = async (event) => {
      event.preventDefault();
      const words = document.getElementById("mcp-search-text").value.trim();
      if (words.length < 2) { toast("Type at least two characters to search.", true); return; }
      Object.assign(mcpFound, { query: words, busy: true, error: "" });
      form.querySelector("button").disabled = true;
      try { mcpFound.results = await api(`/mcp/search?q=${encodeURIComponent(words)}`); }
      catch (err) { mcpFound.results = null; mcpFound.error = err.message; }
      mcpFound.busy = false;
      await render();
    };
    document.querySelectorAll("[data-mcp-found]").forEach((button) => {
      button.onclick = () => installCatalogServer(projectId, mcpFound.results[Number(button.dataset.mcpFound)], installed);
    });
  }

  function installCatalogServer(projectId, item, installed) {
    const base = `/projects/${encodeURIComponent(projectId)}/mcp/catalog`;
    let chosen = null;
    showModal({
      title: "Install this MCP server?",
      body: `${item.registry_name}  (${item.kind}: ${item.identifier} ${item.version})\n${UI.translate("Project")}: ${projectId}\n\n${UI.translate("This downloads software from the internet and runs on this computer. It is made by others, not by MemoWagon.")} ${UI.translate("After it starts you choose which of its tools the AI may use.")}${installed[item.name] ? `\n\n${UI.translate("A server of this name is already installed here and will be replaced.")}` : ""}`,
      fields: item.arguments.map((arg) => ({ label: arg.label, hint: arg.description })),
      confirmLabel: "Download and check",
      pendingLabel: "Downloading and checking…",
      onSubmit: async (values) => {
        chosen = { registry_name: item.registry_name, values };
        const asked = chosen;
        return whileChecking(document.querySelector("#modal-overlay .modal"), item.name, () => api(`${base}/probe`, { method: "POST", body: asked }),
          installLater(`${base}/install`, () => asked));
      },
      onSuccess: (preview) => preview && pickTools(preview, async (tools) => {
        await api(`${base}/install`, { method: "POST", body: { ...chosen, tools } });
        if (!overlay.isConnected) return;
        closeModal();
        toast("MCP server installed. Opening its tools now…");
        await render();
        openMcpTools(projectId, preview.name);
      }),
    });
  }

  // Which of a started server's tools the AI may use: nothing is ticked for the person.
  function pickTools(preview, install) {
    closeModal();
    const tools = preview.tools || [];
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    overlay.innerHTML = `
      <div class="modal modal-wide" role="dialog" aria-modal="true">
        <h2 data-no-i18n>${esc(preview.name)}</h2>
        <div class="mcp-command mono" data-no-i18n>${esc(preview.command)}</div>
        <div class="field"><label>${esc(UI.translate("Select tools to enable"))} <span class="muted">(${tools.length})</span></label>
          <label class="checkbox-row"><input type="checkbox" id="mcp-all" /><span>${T("Select all")}</span></label></div>
        <div class="tool-list">${tools.length ? tools.map((tool, index) => `<label class="tool-choice"><input type="checkbox" data-tool="${index}" /><span><strong data-no-i18n>${esc(tool.name)} <em class="tool-risk ${tool.read_only ? "read" : "write"}">${esc(UI.translate(tool.read_only ? "Read only" : "Can change data"))}</em></strong><small data-no-i18n>${esc(tool.description || "")}</small></span></label>`).join("") : `<div class="empty">${esc(UI.translate("No tools were exposed by this server."))}</div>`}</div>
        <div class="actions"><button class="btn" id="mcp-pick-cancel">${esc(UI.translate("Cancel"))}</button><button class="btn primary" id="mcp-pick-confirm" ${tools.length ? "" : "disabled"}>${esc(UI.translate("Install to project"))}</button></div>
      </div>`;
    mountModal(overlay);
    overlay.querySelector("#mcp-pick-cancel").onclick = closeModal;
    overlay.querySelector("#mcp-all").onchange = (event) => overlay.querySelectorAll("[data-tool]").forEach((box) => { box.checked = event.target.checked; });
    overlay.querySelector("#mcp-pick-confirm").onclick = async (event) => {
      const allowed = [...overlay.querySelectorAll("[data-tool]:checked")].map((input) => tools[Number(input.dataset.tool)].name);
      if (!allowed.length) { toast("No tools are selected. Choose at least one.", true); return; }
      const button = event.currentTarget;
      button.disabled = true;
      try { await install(allowed); } catch (err) { toast(err.message, true); button.disabled = false; }
    };
  }

  // ---- install and try an MCP server ---------------------------------------------------------------

  const megabytes = (bytes) => `${(bytes / 1048576).toFixed(1)} MB`;

  // Starting a server for the first time may mean downloading it. While it is checked, the dialog shows a moving bar,
  // how much has arrived, and what the server says. Closing the dialog stops the check and its download; "Run in
  // background" moves the bar to a corner of the console instead, and offers the tools when the server is ready.
  let inBackground = false;          // one at a time: the console reports on one check

  function whileChecking(dialog, name, request, later) {
    if (inBackground) return Promise.reject(new Error(UI.translate("Another server is still being prepared in the background. Wait for it or stop it first.")));
    const box = document.createElement("div");
    box.className = "mcp-check";
    box.innerHTML = `<div class="load-bar" role="progressbar" aria-label="${esc(UI.translate("Preparing the server"))}"><span></span></div>
      <p class="mcp-check-state">${esc(UI.translate("Checking server and tools…"))}</p>
      <p class="mcp-check-said muted mono" data-no-i18n></p>
      <p class="muted">${esc(UI.translate("A server may download its program the first time, so this can take up to 4 minutes."))}</p>`;
    const actions = dialog.querySelector(".actions");
    dialog.insertBefore(box, actions);
    const cancel = dialog.querySelector("#modal-cancel");
    if (cancel) cancel.disabled = false;
    const away = document.createElement("button");
    away.type = "button";
    away.className = "btn mcp-check-away";
    away.textContent = UI.translate("Run in background");
    actions.insertBefore(away, actions.lastElementChild);

    let done = false, first = null, dock = null;
    const button = (text, press, primary) => {
      const made = document.createElement("button");
      made.type = "button";
      made.className = `btn small${primary ? " primary" : ""}`;
      made.textContent = UI.translate(text);
      made.onclick = press;
      return made;
    };
    const leave = () => { dock.remove(); inBackground = false; };
    const tick = async () => {
      if (done) return;
      if (!box.isConnected) { api("/mcp/checking/stop", { method: "POST" }).catch(() => {}); return; }
      let now = {};
      try { now = await api("/mcp/checking"); } catch (err) { /* the next second asks again */ }
      if (done) return;
      if (now.seconds !== undefined) {
        if (now.bytes && !first) first = now;
        const speed = first && now.seconds > first.seconds ? Math.max(0, now.bytes - first.bytes) / (now.seconds - first.seconds) : 0;
        const words = !now.bytes ? UI.translate("Starting the server · {seconds} s")
          : speed ? UI.translate("Downloading: {done} so far · {speed} KB/s · {seconds} s") : UI.translate("Downloading: {done} so far · {seconds} s");
        box.querySelector(".mcp-check-state").textContent = words.replace("{done}", megabytes(now.bytes))
          .replace("{speed}", Math.round(speed / 1024)).replace("{seconds}", now.seconds);
        box.querySelector(".mcp-check-said").textContent = now.said;
      }
      setTimeout(tick, 1000);
    };
    setTimeout(tick, 500);

    return new Promise((resolve, reject) => {
      away.onclick = () => {
        inBackground = true;
        dock = document.createElement("aside");
        dock.className = "mcp-dock";
        dock.innerHTML = `<strong data-no-i18n>${esc(name)}</strong><div class="actions"></div>`;
        dock.insertBefore(box, dock.lastElementChild);
        dock.lastElementChild.appendChild(button("Stop", () => { done = true; leave(); api("/mcp/checking/stop", { method: "POST" }).catch(() => {}); }));
        document.body.appendChild(dock);
        resolve(null);                        // the dialog's part is over
        closeModal();
      };
      request().then((preview) => {
        done = true;
        if (!dock) { box.remove(); away.remove(); resolve(preview); return; }
        if (!dock.isConnected) return;        // stopped
        box.remove();
        const said = document.createElement("p");
        said.textContent = UI.translate("Ready. Choose which tools the AI may use.");
        dock.insertBefore(said, dock.lastElementChild);
        dock.lastElementChild.replaceChildren(button("Dismiss", leave), button("Choose tools", () => { leave(); later(preview); }, true));
      }, (err) => {
        const stopped = done;
        done = true;
        if (!dock) { box.remove(); away.remove(); reject(err); return; }
        if (!stopped) { leave(); toast(err.message, true); }
      });
    });
  }

  // After a check that ran in the background: pick the tools and install, wherever the person is by then.
  function installLater(url, chosen) {
    return (preview) => pickTools(preview, async (tools) => {
      await api(url, { method: "POST", body: { ...chosen(preview), tools } });
      closeModal();
      toast("MCP server installed. Opening its tools now…");
      if (location.hash.startsWith("#/skills")) await render();
      openMcpTools(decodeURIComponent(url.split("/")[2]), preview.name);
    });
  }

  async function openMcpInstall(projectId, server) {
    if (!server) return;
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    overlay.innerHTML = `<div class="modal modal-wide" role="dialog" aria-modal="true"><h2>${esc(UI.translate("Preparing the server"))}</h2>
      <div class="actions"><button class="btn" id="mcp-check-cancel">${esc(UI.translate("Cancel"))}</button></div></div>`;
    closeModal();
    mountModal(overlay);
    document.getElementById("mcp-check-cancel").addEventListener("click", closeModal);
    const selected = { name: server.name, client: server.client, source_file: server.source_file };
    let preview;
    try {
      const base = `/projects/${encodeURIComponent(projectId)}`;
      preview = await whileChecking(overlay.querySelector(".modal"), server.name, () => api(`${base}/mcp/probe`, { method: "POST", body: selected }),
        installLater(`${base}/mcp/install`, () => selected));
    } catch (err) {
      if (overlay.isConnected) { closeModal(); toast(err.message, true); }      // not after the person cancelled
      return;
    }
    if (!preview || !overlay.isConnected) return;
    const tools = preview.tools || [];
    overlay.innerHTML = `
      <div class="modal modal-wide" role="dialog" aria-modal="true">
        <h2>${esc(server.name)}</h2>
        <div class="body">${esc(UI.translate("The MCP process will be started to verify its tools. Only selected tools will be available to this project's agents."))}</div>
        <div class="mcp-command mono">${esc(preview.command)}</div>
        ${server.has_env ? `<div class="notice">${esc(UI.translate("The server defines environment variables in another client. They are not copied into MemoWagon."))}</div>` : ""}
        <div class="field"><label>${esc(UI.translate("Select tools to enable"))} <span class="muted">(${tools.length})</span></label></div>
        <div class="tool-list">${tools.length ? tools.map((tool, index) => `<label class="tool-choice"><input type="checkbox" data-tool="${index}" /><span><strong>${esc(tool.name)} <em class="tool-risk ${tool.read_only ? "read" : "write"}">${esc(UI.translate(tool.read_only ? "Read only" : "Can change data"))}</em></strong><small>${esc(tool.description || "")}</small></span></label>`).join("") : `<div class="empty">${esc(UI.translate("No tools were exposed by this server."))}</div>`}</div>
        <div class="actions"><button class="btn" id="mcp-cancel">${esc(UI.translate("Cancel"))}</button><button class="btn primary" id="mcp-confirm" ${tools.length ? "" : "disabled"}>${esc(UI.translate("Install to project"))}</button></div>
      </div>`;
    overlay.addEventListener("click", (event) => { if (event.target === overlay) closeModal(); });
    document.getElementById("mcp-cancel").addEventListener("click", closeModal);
    mountModal(overlay);
    const firstTool = overlay.querySelector("[data-tool]");
    if (firstTool) firstTool.focus();
    document.getElementById("mcp-confirm").addEventListener("click", async (event) => {
      const allowed = [...overlay.querySelectorAll("[data-tool]:checked")].map((input) => tools[Number(input.dataset.tool)].name);
      if (!allowed.length) { toast("No tools are selected. Choose at least one.", true); return; }
      const submitButton = event.currentTarget;
      submitButton.disabled = true;
      try {
        await api(`/projects/${encodeURIComponent(projectId)}/mcp/install`, { method: "POST", body: { ...selected, tools: allowed } });
        closeModal();
        toast("MCP server installed. Opening its tools now…");
        await render();
        // Installing only grants access; it does not call anything. Open the Tools
        // dialog immediately so "install, then separately find Tools" is one
        // continuous action instead of two — this is what was confusing before.
        openMcpTools(projectId, selected.name);
      } catch (err) { toast(err.message, true); submitButton.disabled = false; }
    });
  }

  // Manual fallback for an executable whose name does not match the discovery pattern,
  // or one outside PATH, the running Python environment, and the project's venv.
  function openMcpInstallByName(projectId) {
    closeModal();
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    overlay.innerHTML = `
      <div class="modal modal-wide" role="dialog" aria-modal="true">
        <h2>${esc(UI.translate("Install by name…"))}</h2>
        <div class="body">${esc(UI.translate("Resolves the same way as `skill install mcp <name>`: a client's config, or a PATH command named <name>, <name>-mcp or <name>-server."))}</div>
        <div class="field"><label for="mcp-name-input">${esc(UI.translate("Name"))}</label><input type="text" id="mcp-name-input" placeholder="codebase-memory" autocomplete="off" /></div>
        <div class="field"><label for="mcp-command-input">${esc(UI.translate("Command path (optional)"))}</label><input type="text" id="mcp-command-input" placeholder="${esc(UI.translate("leave empty to resolve from PATH or a client's config"))}" autocomplete="off" /></div>
        <div class="actions"><button class="btn" id="mcp-name-cancel">${esc(UI.translate("Cancel"))}</button><button class="btn primary" id="mcp-name-check">${esc(UI.translate("Check"))}</button></div>
      </div>`;
    mountModal(overlay);
    overlay.addEventListener("click", (event) => { if (event.target === overlay) closeModal(); });
    document.getElementById("mcp-name-cancel").addEventListener("click", closeModal);
    const nameInput = document.getElementById("mcp-name-input");
    nameInput.focus();
    const check = async () => {
      const name = nameInput.value.trim();
      const command = document.getElementById("mcp-command-input").value.trim();
      if (!name) { toast(UI.translate("Enter an MCP server name"), true); return; }
      const button = document.getElementById("mcp-name-check");
      if (button.disabled) return;
      button.disabled = true;
      let preview;
      try {
        const base = `/projects/${encodeURIComponent(projectId)}`;
        preview = await whileChecking(overlay.querySelector(".modal"), name, () => api(`${base}/mcp/probe-by-name`, { method: "POST", body: { name, command } }),
          installLater(`${base}/mcp/install-by-name`, (found) => ({ name: found.name, command })));
      } catch (err) { if (overlay.isConnected) { toast(err.message, true); button.disabled = false; } return; }
      if (!preview || !overlay.isConnected) return;
      const tools = preview.tools || [];
      overlay.innerHTML = `
        <div class="modal modal-wide" role="dialog" aria-modal="true">
          <h2>${esc(preview.name)}</h2>
          <div class="body">${esc(UI.translate("The MCP process will be started to verify its tools. Only selected tools will be available to this project's agents."))}</div>
          <div class="mcp-command mono">${esc(preview.command)}</div>
          <div class="table-sub">${esc(UI.translate("Source"))}: ${esc(preview.source || "")}</div>
          ${(preview.warnings || []).map((w) => `<div class="notice">${esc(w)}</div>`).join("")}
          <div class="field"><label>${esc(UI.translate("Select tools to enable"))} <span class="muted">(${tools.length})</span></label></div>
          <div class="tool-list">${tools.length ? tools.map((tool, index) => `<label class="tool-choice"><input type="checkbox" data-tool="${index}" /><span><strong>${esc(tool.name)} <em class="tool-risk ${tool.read_only ? "read" : "write"}">${esc(UI.translate(tool.read_only ? "Read only" : "Can change data"))}</em></strong><small>${esc(tool.description || "")}</small></span></label>`).join("") : `<div class="empty">${esc(UI.translate("No tools were exposed by this server."))}</div>`}</div>
          <div class="actions"><button class="btn" id="mcp-name-cancel2">${esc(UI.translate("Cancel"))}</button><button class="btn primary" id="mcp-name-confirm" ${tools.length ? "" : "disabled"}>${esc(UI.translate("Install to project"))}</button></div>
        </div>`;
      mountModal(overlay);
      document.getElementById("mcp-name-cancel2").addEventListener("click", closeModal);
      document.getElementById("mcp-name-confirm").addEventListener("click", async (event) => {
        const allowed = [...overlay.querySelectorAll("[data-tool]:checked")].map((input) => tools[Number(input.dataset.tool)].name);
        if (!allowed.length) { toast("No tools are selected. Choose at least one.", true); return; }
        const submitButton = event.currentTarget;
        submitButton.disabled = true;
        try {
          await api(`/projects/${encodeURIComponent(projectId)}/mcp/install-by-name`, { method: "POST", body: { name: preview.name, command, tools: allowed } });
          if (!overlay.isConnected) return;
          closeModal();
          toast("MCP server installed. Opening its tools now…");
          await render();
          openMcpTools(projectId, preview.name);
        } catch (err) { toast(err.message, true); submitButton.disabled = false; }
      });
    };
    document.getElementById("mcp-name-check").addEventListener("click", check);
    nameInput.addEventListener("keydown", (event) => { if (event.key === "Enter" && !event.isComposing && event.keyCode !== 229) check(); });
  }

  async function openMcpTools(projectId, serverName) {
    closeModal();
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    overlay.innerHTML = `<div class="modal modal-wide" role="dialog" aria-modal="true"><h2>${esc(serverName)}</h2><div class="body">${esc(UI.translate("Checking server and tools…"))}</div></div>`;
    mountModal(overlay);
    let tools, projectRoot = "";
    try {
      const [availableTools, projects] = await Promise.all([
        api(`/projects/${encodeURIComponent(projectId)}/mcp/${encodeURIComponent(serverName)}/tools`),
        api("/projects"),
      ]);
      tools = availableTools;
      projectRoot = projects.find((project) => project.id === projectId)?.root || "";
    } catch (err) { closeModal(); toast(err.message, true); return; }
    if (!overlay.isConnected) return;
    overlay.innerHTML = `
      <div class="modal modal-wide" role="dialog" aria-modal="true">
        <h2>${esc(serverName)}</h2>
        <div class="body">${esc(UI.translate("Choose a tool and fill in its required fields. The result appears here and is not saved by this page."))}</div>
        ${tools.length ? `
          <div class="field"><label for="mcp-tool-select">${esc(UI.translate("Tool"))}</label><select id="mcp-tool-select">${tools.map((tool, index) => `<option value="${index}">${esc(tool.name)}</option>`).join("")}</select></div>
          <div id="mcp-tool-fields"></div>
          <div id="mcp-tool-validation" class="mcp-tool-validation" role="alert"></div>
          <details class="schema-details"><summary>${esc(UI.translate("About this tool"))}</summary><div id="mcp-tool-description" class="mcp-tool-description"></div></details>
          <details class="schema-details"><summary>${esc(UI.translate("Optional parameters (JSON)"))}</summary>
            <div class="hint">${esc(UI.translate("Leave {} to use the tool's defaults. Add optional fields as a JSON object."))}</div>
            <label for="mcp-tool-arguments">${esc(UI.translate("Optional arguments"))}</label><textarea id="mcp-tool-arguments" spellcheck="false">{}</textarea>
          </details>
          <details class="schema-details"><summary>${esc(UI.translate("Input schema"))}</summary><pre id="mcp-tool-schema" class="panel mono"></pre></details>
          <div id="mcp-tool-result" aria-live="polite"></div>
        ` : `<div class="empty">${esc(UI.translate("No enabled tools are available."))}</div>`}
        <div class="actions"><button class="btn" id="mcp-tool-close">${esc(UI.translate("Close"))}</button>${tools.length ? `<button class="btn primary" id="mcp-tool-run">${esc(UI.translate("Run tool"))}</button>` : ""}</div>
      </div>`;
    overlay.addEventListener("click", (event) => { if (event.target === overlay) closeModal(); });
    mountModal(overlay);
    document.getElementById("mcp-tool-close").addEventListener("click", closeModal);
    if (!tools.length) return;
    const select = document.getElementById("mcp-tool-select");
    const requiredFields = (tool) => {
      const schema = tool.input_schema || {};
      const required = Array.isArray(schema.required) ? schema.required : [];
      const properties = schema.properties || {};
      if (!required.length) return `<p class="mcp-tool-empty">${esc(UI.translate("This tool has no required parameters. Open Optional parameters to add any settings."))}</p>`;
      return `<div class="mcp-tool-fields-title">${esc(UI.translate("Required parameters"))}</div>` + required.map((name, index) => {
        const spec = properties[name] || {};
        const kind = Array.isArray(spec.type) ? spec.type.find((type) => type !== "null") : spec.type;
        const value = name === "repo_path" && projectRoot ? projectRoot : spec.default;
        const label = name === "repo_path" ? UI.translate("Repository path (repo_path)") : (spec.title ? `${spec.title} (${name})` : name);
        const fieldId = `mcp-required-${index}`;
        let control;
        if (Array.isArray(spec.enum)) {
          control = `<select id="${fieldId}" data-required-index="${index}"><option value="">${esc(UI.translate("Choose a value"))}</option>${spec.enum.map((option) => `<option value="${esc(option)}" ${option === value ? "selected" : ""}>${esc(option)}</option>`).join("")}</select>`;
        } else if (kind === "boolean") {
          control = `<select id="${fieldId}" data-required-index="${index}"><option value="">${esc(UI.translate("Choose a value"))}</option><option value="true" ${value === true ? "selected" : ""}>true</option><option value="false" ${value === false ? "selected" : ""}>false</option></select>`;
        } else if (kind === "object" || kind === "array") {
          control = `<textarea id="${fieldId}" data-required-index="${index}" spellcheck="false">${esc(value === undefined ? "" : JSON.stringify(value, null, 2))}</textarea>`;
        } else {
          control = `<input id="${fieldId}" data-required-index="${index}" type="${kind === "number" || kind === "integer" ? "number" : "text"}" ${kind === "number" ? 'step="any"' : ""} value="${esc(value === undefined ? "" : value)}" />`;
        }
        const hint = name === "repo_path" && projectRoot
          ? UI.translate("Current project folder is filled in. Change it to use another repository.")
          : spec.description || "";
        return `<div class="field mcp-required-field"><label for="${fieldId}">${esc(label)} <span class="required-mark">${esc(UI.translate("Required"))}</span></label>${control}${hint ? `<div class="hint">${esc(hint)}</div>` : ""}</div>`;
      }).join("");
    };
    const refreshTool = () => {
      const tool = tools[Number(select.value)];
      document.getElementById("mcp-tool-description").textContent = tool.description || "";
      document.getElementById("mcp-tool-schema").textContent = JSON.stringify(tool.input_schema || {}, null, 2);
      document.getElementById("mcp-tool-fields").innerHTML = requiredFields(tool);
      document.getElementById("mcp-tool-arguments").value = "{}";
      document.getElementById("mcp-tool-validation").textContent = "";
      document.getElementById("mcp-tool-result").replaceChildren();
    };
    select.addEventListener("change", refreshTool);
    refreshTool();
    select.focus();
    document.getElementById("mcp-tool-run").addEventListener("click", async (event) => {
      const tool = tools[Number(select.value)];
      const schema = tool.input_schema || {};
      const required = Array.isArray(schema.required) ? schema.required : [];
      const properties = schema.properties || {};
      const validation = document.getElementById("mcp-tool-validation");
      validation.textContent = "";
      let argumentsValue, invalidField = null;
      try {
        argumentsValue = JSON.parse(document.getElementById("mcp-tool-arguments").value || "{}");
        if (!argumentsValue || Array.isArray(argumentsValue) || typeof argumentsValue !== "object") throw new Error();
      } catch (_) {
        validation.textContent = UI.translate("Optional parameters must be a JSON object, such as {}.");
        const optionalInput = document.getElementById("mcp-tool-arguments");
        optionalInput.closest("details").open = true;
        optionalInput.focus();
        return;
      }
      for (const [index, name] of required.entries()) {
        const input = document.getElementById(`mcp-required-${index}`);
        const raw = input.value.trim();
        input.removeAttribute("aria-invalid");
        if (!raw) {
          validation.textContent = `${name}: ${UI.translate("This field is required.")}`;
          invalidField = input;
          break;
        }
        const spec = properties[name] || {};
        const kind = Array.isArray(spec.type) ? spec.type.find((type) => type !== "null") : spec.type;
        if (kind === "integer" || kind === "number") {
          const number = Number(raw);
          if (!Number.isFinite(number) || kind === "integer" && !Number.isInteger(number)) {
            validation.textContent = `${name}: ${UI.translate(kind === "integer" ? "Enter a whole number." : "Enter a number.")}`;
            invalidField = input;
            break;
          }
          argumentsValue[name] = number;
        } else if (kind === "boolean") {
          argumentsValue[name] = raw === "true";
        } else if (kind === "object" || kind === "array") {
          try {
            const value = JSON.parse(raw);
            if (kind === "array" ? !Array.isArray(value) : !value || Array.isArray(value) || typeof value !== "object") throw new Error();
            argumentsValue[name] = value;
          } catch (_) {
            validation.textContent = `${name}: ${UI.translate(kind === "array" ? "Enter a JSON array." : "Enter a JSON object.")}`;
            invalidField = input;
            break;
          }
        } else argumentsValue[name] = raw;
      }
      if (invalidField) {
        invalidField.setAttribute("aria-invalid", "true");
        invalidField.focus();
        return;
      }
      const button = event.currentTarget;
      button.disabled = true;
      const result = document.getElementById("mcp-tool-result");
      result.textContent = UI.translate("Running tool…");
      try {
        const response = await api(`/projects/${encodeURIComponent(projectId)}/mcp/${encodeURIComponent(serverName)}/tools/${encodeURIComponent(tool.name)}/call`, { method: "POST", body: { arguments: argumentsValue } });
        result.innerHTML = `<div class="result-label ${response.is_error ? "error-text" : ""}">${esc(UI.translate(response.is_error ? "Tool returned an error" : "Tool result"))}${response.truncated ? ` · ${esc(UI.translate("truncated"))}` : ""}</div><pre class="log-panel" id="mcp-result-text"></pre>`;
        document.getElementById("mcp-result-text").textContent = response.text || "";
      } catch (err) { result.innerHTML = `<div class="notice">${esc(err.message)}</div>`; }
      button.disabled = false;
    });
  }

  return { render };
};
