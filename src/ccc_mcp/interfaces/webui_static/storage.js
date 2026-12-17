// Read local sizes once per overview. No polling, model calls or source-file uploads.
window.cccStorage = async function (box, id, api, UI, esc, toast, showModal, confirmTextModal, refresh) {
  const url = "/projects/" + encodeURIComponent(id) + "/storage";
  const t = text => UI.translate(text);
  const bytes = n => {
    const unit = Math.min(3, Math.floor(Math.log(Math.max(n, 1)) / Math.log(1024)));
    return (n / 1024 ** unit).toLocaleString(undefined, { maximumFractionDigits: 2 }) + " " + ["B", "KiB", "MiB", "GiB"][unit];
  };
  const files = list => list.map(file => `<div class="kv-row"><span class="k mono" data-no-i18n style="overflow-wrap:anywhere">${esc(file.path)}</span><strong class="v">${bytes(file.size)}</strong></div>`).join("");
  async function load() {
    box.textContent = t("Calculating sizes…");
    let data;
    try { data = await api(url, { timeout: 30000 }); }
    catch (error) {
      box.innerHTML = `<button class="btn small">${esc(t("Retry"))}</button> ${esc(error.message)}`;
      box.querySelector("button").onclick = load;
      return;
    }
    if (!box.isConnected) return;
    const groups = data.groups;
    box.innerHTML = `
      <div class="kv-row"><strong>Total project data (estimated)</strong><strong class="v num">${bytes(data.size + data.records)}</strong></div>
      <div class="kv-row"><span>Local files</span><span class="v num">${bytes(data.size)}</span></div>
      <div class="kv-row"><span>Saved history</span><span class="v num">${bytes(data.records)}</span></div>
      <details><summary>Manage files and history</summary>
        <p class="hint">Clearing copies keeps history and backups intact. It does not refund tokens or shorten the current conversation.</p>
        <div class="field"><label for="cleanup-mode">What to remove</label><select id="cleanup-mode">
          <option value="copies">Local copies only (recoverable)</option>
          <option value="permanent">Permanently delete history and copies</option>
        </select></div>
        <div class="field"><label for="cleanup-range">Which records</label><select id="cleanup-range">
          <option value="pick">Choose from the list</option><option value="keep">Keep the newest records</option>
          <option value="all">All eligible records</option>
        </select></div>
        <div class="field" id="cleanup-count" hidden><label for="cleanup-keep">Number to keep, newest first</label><input type="number" min="1" step="1" value="5" id="cleanup-keep"></div>
        <p class="hint">Each goal includes its stages and linked chats. Open work is protected. Expand a row for individual file sizes.</p>
        <div style="max-height:340px;overflow:auto">${groups.map((g,i) => `
          <div class="kv-row" style="align-items:flex-start">
            <input type="checkbox" aria-label="${esc(g.id)}" data-record="${i}">
            <details style="flex:1;min-width:0;overflow-wrap:anywhere"><summary>
              <strong data-no-i18n>${esc(g.id)}</strong> · <span data-no-i18n>${esc(g.title)}</span>
              ${g.protected ? '<span class="pill neutral">Protected</span>' : ''}
              <div class="hint">${esc(g.created.slice(0,10))} · ${esc(t("Local files"))} ${bytes(g.size)} · ${esc(t("Saved history"))} ${bytes(g.records)}</div>
            </summary><div></div></details>
          </div>`).join("")}
          <details id="storage-other"><summary>Shared and other files (kept)</summary><div></div></details>
        </div>
        <p id="cleanup-preview" aria-live="polite"></p>
        <button class="btn" id="cleanup-review">Review cleanup</button>
      </details>
      ${data.hidden ? '<button class="btn small" id="restore-copies">Restore cleared copies</button>' : ''}`;
    UI.localize(box);
    const $ = selector => box.querySelector(selector);
    const controls = [...box.querySelectorAll("[data-record]")];
    const mode = $("#cleanup-mode"), range = $("#cleanup-range"), keep = $("#cleanup-keep");
    const review = $("#cleanup-review");
    const fill = (details, list) => { details.ontoggle = () => {
      if (details.open && !details.lastElementChild.childElementCount) details.lastElementChild.innerHTML = files(list);
    }; };
    controls.forEach((input, i) => fill(input.nextElementSibling, [...groups[i].files, ...groups[i].attachments]));
    fill($("#storage-other"), data.other);
    const chosen = () => groups.filter((_, i) => controls[i].checked);
    const summary = selected => t("Selected records") + " " + selected.length + " · " +
      t("Local files") + " " + bytes(selected.reduce((n,g) => n + g.size, 0)) +
      (mode.value === "permanent" ? " · " + t("Saved history") + " " + bytes(selected.reduce((n,g) => n + g.records, 0)) : "");
    function update() {
      const manual = range.value === "pick", limit = range.value === "keep";
      $("#cleanup-count").hidden = !limit;
      controls.forEach((input, i) => {
        const eligible = !groups[i].protected && (mode.value === "permanent" || groups[i].files.length);
        input.disabled = !eligible || !manual;
        if (!eligible || !manual) input.checked = Boolean(eligible && (range.value === "all" ||
          (limit && keep.valueAsNumber >= 1 && keep.validity.valid && i >= keep.valueAsNumber)));
      });
      const selected = chosen();
      $("#cleanup-preview").textContent = summary(selected);
      review.disabled = !selected.length;
      review.classList.toggle("danger", mode.value === "permanent");
    }
    range.onchange = () => { controls.forEach(input => { input.checked = false; }); update(); };
    mode.onchange = () => { range.value = "pick"; range.onchange(); };
    keep.oninput = update;
    controls.forEach(input => { input.onchange = update; });
    update();
    async function submit(action, ids, confirm) {
      await api(url, { method: "POST", body: { mode: action, ids, revision: data.revision, confirm } });
      toast("Storage updated.");
      if (action === "permanent" && box.isConnected) return refresh();
      await load();
    }
    review.onclick = () => {
      const selected = chosen(), ids = selected.map(g => g.id);
      const text = summary(selected) + "\n" + ids.join(", ") + "\n\n";
      if (mode.value === "permanent") {
        confirmTextModal({ title: "Permanently delete history and copies",
          description: text + t("This cannot be undone. Future backups exclude these records. Shared memory, quotations in other work and older backups may still contain details. Source files stay."),
          challenge: "permanent " + id, confirmLabel: "Delete permanently",
          onConfirm: typed => submit("permanent", ids, typed) });
      } else {
        showModal({ title: "Local copies only (recoverable)", body: text + t("You can restore these files from saved history."),
          fields: [], confirmLabel: "Clear copies", onSubmit: () => submit("copies", ids, "copies " + id) });
      }
    };
    if ($("#restore-copies")) $("#restore-copies").onclick = async event => {
      event.currentTarget.disabled = true;
      try { await submit("restore", [], "restore " + id); } catch (e) { toast(e.message, true); await load(); }
    };
  }
  await load();
};
