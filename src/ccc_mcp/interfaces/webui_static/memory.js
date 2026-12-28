// The project's memory: what every AI reads before it starts work, in words a first-time user can follow.
//
// What the person may change is on cards with their own buttons; the history and what MemoWagon collected from
// evidence are only shown. Saving makes a new version recorded as theirs; the files under the project record directory are written
// from it, so they are never edited by hand. Everything from the server is put into the page through esc().
window.cccMemory = function (ctx) {
  "use strict";
  const { api, esc, UI, layout, toast, showModal, mountModal, closeModal, stale, getGen, loadingView, errorView,
    parseRoute, projectTabs } = ctx;
  // The files the roles hand each other, by what they are rather than by file name.
  const DOCUMENTS = {
    "REQUIREMENT.md": "Requirement", "SA-REPORT.md": "Analyst's report", "APPROVED-PLAN.md": "Approved plan",
    "SD-REPORT.md": "Designer's report", "SD-DESIGN.md": "Design", "IMPLEMENTATION.md": "Development record",
    "REVIEW.md": "Review", "TEST-RESULT.md": "Test result", "CONTEXT-UPDATES.md": "Suggested memory changes",
  };
  const documentName = (name) => (DOCUMENTS[name] ? UI.translate(DOCUMENTS[name]) : name.replace(/\.md$/, ""));
  let allTasks = false;

  // One saved document, in a dialog with only a way out: these are records.
  async function openDocument(project, title, query) {
    let saved;
    try { saved = await api(`/projects/${encodeURIComponent(project)}/memory/document?${query}`); }
    catch (err) { toast(err.message, true); return; }
    closeModal();
    const overlay = document.createElement("div");
    overlay.id = "modal-overlay";
    overlay.className = "modal-overlay";
    overlay.innerHTML = `<div class="modal modal-wide memory-document" role="dialog" aria-modal="true">
        <h2 data-no-i18n>${esc(title)}</h2>
        ${saved.by ? `<p class="muted">${esc(UI.translate("Written by {who}").replace("{who}", saved.by))}</p>` : ""}
        <div class="memory-document-body">${saved.parts.map((part) => `${part.title ? `<h3>${T(part.title)}</h3>` : ""}<p class="memory-text" data-no-i18n>${esc(part.text)}</p>`).join("")}</div>
        <div class="actions"><button type="button" class="btn" id="memory-document-close">${T("Close")}</button></div></div>`;
    overlay.addEventListener("click", (event) => { if (event.target === overlay) closeModal(); });
    mountModal(overlay);
    overlay.querySelector("#memory-document-close").onclick = closeModal;
  }
  const T = (text) => esc(UI.translate(text));
  const when = (value) => (value ? new Date(value).toLocaleString(UI.getLocale()) : "");
  const words = (text) => `<p class="memory-text" data-no-i18n>${esc(text)}</p>`;

  async function render() {
    const gen = getGen();
    const project = parseRoute().project;
    layout(loadingView());
    let memory;
    try { memory = await api(`/projects/${encodeURIComponent(project)}/memory`); }
    catch (err) { if (!stale(gen)) errorView(err); return; }
    if (stale(gen)) return;
    const free = !memory.busy;
    const button = (act, label, index, extra = "") => (free
      ? `<button type="button" class="btn small${extra}" data-memory="${act}"${index === undefined ? "" : ` data-index="${index}"`}>${T(label)}</button>` : "");
    const card = (title, hint, action, body) => `<section class="settings-card memory-card">
        <header class="memory-head"><div><h2>${T(title)}</h2>${hint ? `<p class="muted">${T(hint)}</p>` : ""}</div>${action}</header>${body}</section>`;
    const rows = (items, kind, empty) => (items.length
      ? `<ul class="memory-list">${items.map((item, index) => `<li><span data-no-i18n>${esc(item.text)}</span><span class="memory-actions">${item.locked
        ? `<span class="pill neutral">${T("Built in, cannot be removed")}</span>`
        : `${button(`edit-${kind}`, "Edit", index, " quiet")}${button(`remove-${kind}`, "Delete", index, " quiet")}`}</span></li>`).join("")}</ul>`
      : `<p class="muted">${T(empty)}</p>`);
    const questions = memory.questions.map((text) => ({ text }));
    const busy = !memory.busy ? "" : `<div class="notice memory-busy" role="status">${esc(UI.translate(memory.busy.waiting_for_chatgpt
      ? "A step of {task} is waiting for ChatGPT. Finish or stop it, then the memory can be changed."
      : "An AI is working on {task}. The memory can be changed when it is done or stopped.").replace("{task}", memory.busy.task_id))}
        <a href="#/p/${encodeURIComponent(project)}/tasks/${encodeURIComponent(memory.busy.task_id)}">${T("Open it")}</a></div>`;
    const history = memory.history.map((item) => `<li><span class="mono" data-no-i18n>#${item.version}</span>
        <span>${T(item.by === "operator" ? "You" : item.by === "PM" ? "ChatGPT (PM)" : "MemoWagon")}</span>
        <span class="muted">${esc(when(item.created))}</span></li>`).join("");
    const shownTasks = allTasks ? memory.tasks : memory.tasks.slice(0, 5);
    const shared = card("Shared context", "What the AI roles hand each other. These are records: read only.",
      `<button type="button" class="btn small" data-handoff>${T("What the next AI is given")}</button>`,
      `${shownTasks.length ? shownTasks.map((task, index) => `<details class="memory-task"${index === 0 ? " open" : ""}>
          <summary><span class="mono" data-no-i18n>${esc(task.id)}</span> <span class="memory-task-title" data-no-i18n>${esc(task.requirement)}</span> <span class="pill neutral">${T(task.state)}</span></summary>
          ${task.documents.length ? `<div class="memory-documents">${task.documents.map((name) => `<button type="button" class="btn small quiet" data-document="${esc(name)}" data-task="${esc(task.id)}">${esc(documentName(name))}</button>`).join("")}</div>`
        : `<p class="muted">${T("Nothing saved yet.")}</p>`}</details>`).join("") : `<p class="muted">${T("No task yet. What each task saves will appear here.")}</p>`}
        ${memory.tasks.length > shownTasks.length ? `<button type="button" class="btn small quiet" data-all-tasks>${esc(UI.translate("Show all {n} tasks").replace("{n}", memory.tasks.length))}</button>` : ""}`);
    layout(`<div class="title-row"><div><h1 data-no-i18n>${esc(project)}</h1>
        <p class="sub">${esc(UI.translate("Every AI reads this before it starts work. Version {n}, updated {time}.").replace("{n}", memory.version).replace("{time}", when(memory.updated)))}</p></div></div>
      ${projectTabs(project, "memory")}${busy}${shared}
      ${card("Where things stand", "", button("progress", "Edit"), `<p class="memory-lead" data-no-i18n>${esc(memory.status)}</p>${words(memory.summary)}`)}
      ${card("What to do next", "", button("next", "Edit"), words(memory.next_action))}
      ${card("What every AI must always do", "Write one rule per entry, as you would tell a new colleague.", button("add-rule", "Add"), rows(memory.rules, "rule", "No rules yet."))}
      ${card("Not decided yet", "Questions still open. The AI is told they are not settled.", button("add-question", "Add"), rows(questions, "question", "Nothing for now."))}
      <details class="settings-more memory-more"><summary>${T("Only for reading: purpose, decisions, structure, history")}</summary>
        <h3>${T("What this project is for")}</h3>${words(memory.purpose)}
        <h3>${T("Decisions made")}</h3>${memory.decisions.length ? `<ul class="memory-list">${memory.decisions.map((item) => `<li><span data-no-i18n>${esc(item.content)}</span><span class="muted">${esc(when(item.created))}</span></li>`).join("")}</ul>` : `<p class="muted">${T("None yet.")}</p>`}
        <h3>${T("How the project is built")}</h3>${memory.architecture.length ? `<ul class="memory-list">${memory.architecture.map((text) => `<li><span data-no-i18n>${esc(text)}</span></li>`).join("")}</ul>` : `<p class="muted">${T("None yet.")}</p>`}
        <h3>${T("Who changed the memory")}</h3><ul class="memory-list memory-history">${history}</ul>
      </details>`);

    const save = async (changes) => {
      await api(`/projects/${encodeURIComponent(project)}/memory`, { method: "POST", body: { base_version: memory.version, changes } });
      toast("Saved. The next AI that starts reads this.");
      await render();
    };
    const ask = (title, fields, change) => showModal({
      title, body: "", confirmLabel: "Save", pendingLabel: "Saving…",
      fields: fields.map(([label, value]) => ({ type: "textarea", label, value })),
      onSubmit: (values) => save(change(values.map((value) => value.trim()))),
    });
    const remove = (text, changes) => showModal({
      title: "Delete this entry?", body: text, confirmLabel: "Delete", danger: true, pendingLabel: "Deleting…",
      onSubmit: () => save(changes),
    });
    const rules = memory.rules.map(({ id, text }) => ({ id, text }));
    const without = (list, index) => list.filter((_, at) => at !== index);
    const replaced = (list, index, value) => list.map((item, at) => (at === index ? value : item));
    const actions = {
      progress: () => ask("Where things stand", [["In one sentence", memory.status], ["In more detail", memory.summary]],
        ([status, summary]) => ({ status, summary })),
      next: () => ask("What to do next", [["What to do next", memory.next_action]], ([next_action]) => ({ next_action })),
      "add-rule": () => ask("Add a rule", [["Rule", ""]], ([text]) => ({ rules: [...rules, { text }] })),
      "edit-rule": (at) => ask("Edit rule", [["Rule", rules[at].text]], ([text]) => ({ rules: replaced(rules, at, { ...rules[at], text }) })),
      "remove-rule": (at) => remove(rules[at].text, { rules: without(rules, at) }),
      "add-question": () => ask("Add a question", [["Question", ""]], ([text]) => ({ questions: [...memory.questions, text] })),
      "edit-question": (at) => ask("Edit question", [["Question", memory.questions[at]]], ([text]) => ({ questions: replaced(memory.questions, at, text) })),
      "remove-question": (at) => remove(memory.questions[at], { questions: without(memory.questions, at) }),
    };
    document.querySelector("[data-handoff]").onclick = () => openDocument(project, UI.translate("What the next AI is given"), "");
    document.querySelectorAll("[data-document]").forEach((el) => {
      el.onclick = () => openDocument(project, `${el.dataset.task} · ${documentName(el.dataset.document)}`,
        `task=${encodeURIComponent(el.dataset.task)}&name=${encodeURIComponent(el.dataset.document)}`);
    });
    const more = document.querySelector("[data-all-tasks]");
    if (more) more.onclick = () => { allTasks = true; render(); };
    document.querySelectorAll("[data-memory]").forEach((el) => {
      el.onclick = () => actions[el.dataset.memory](el.dataset.index === undefined ? undefined : Number(el.dataset.index));
    });
  }

  return { render };
};
