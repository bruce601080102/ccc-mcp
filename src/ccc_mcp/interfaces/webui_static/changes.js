// What a step changed, the way an editor shows it: the files with a coloured letter each, and the
// chosen file's lines with their numbers, added ones green and removed ones red.
// Everything from the server goes through esc() before it is put into the page.
window.cccChanges = function (esc, UI) {
  "use strict";
  const T = (text) => esc(UI.translate(text));
  const KIND = {
    added: ["A", "Added"], modified: ["M", "Modified"], deleted: ["D", "Deleted"], renamed: ["R", "Renamed"],
  };
  const MAX_ROWS = 3000;      // one file; a longer one says so
  const chosen = new Map();   // task key -> path the person clicked
  const scopes = new Map();   // task key -> "round" | "all"
  const shut = new Set();     // "task key\nfolder" the person folded; every other folder is open
  const MODE_KEY = "ccc_changes_view";
  const mode = () => { try { return localStorage.getItem(MODE_KEY) === "folders" ? "folders" : "list"; } catch (e) { return "list"; } };

  // The lines of one file's diff as [kind, old number, new number, text].
  function rows(diff) {
    const lines = diff.split("\n");
    const out = [];
    let before = 0;
    let after = 0;
    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];
      const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@ ?(.*)$/.exec(line);
      if (hunk) {
        before = Number(hunk[1]);
        after = Number(hunk[2]);
        if (before > 1 || after > 1 || hunk[3]) out.push(["gap", "", "", hunk[3]]);
        continue;
      }
      if (line.startsWith("\\")) continue;      // "No newline at end of file"
      // the same text removed and added back only because the file's last line gained a line break
      if (line.startsWith("-") && (lines[i + 1] || "").startsWith("\\") && lines[i + 2] === `+${line.slice(1)}`) {
        out.push(["same", before++, after++, line.slice(1)]);
        i += 2;
        continue;
      }
      if (line.startsWith("+")) out.push(["add", "", after++, line.slice(1)]);
      else if (line.startsWith("-")) out.push(["del", before++, "", line.slice(1)]);
      else out.push(["same", before++, after++, line.slice(1)]);
    }
    return out;
  }

  function badge(status) {
    const [letter, word] = KIND[status] || KIND.modified;
    return `<span class="change-badge is-${esc(status)}" title="${T(word)}" aria-label="${T(word)}">${letter}</span>`;
  }

  function fileHtml(file) {
    const all = file.binary ? [] : rows(file.diff || "");
    const sign = { add: "+", del: "−", same: "", gap: "" };
    const body = all.slice(0, MAX_ROWS).map(([kind, before, after, text]) => kind === "gap"
      ? `<tr class="is-gap"><td></td><td></td><td></td><td data-no-i18n>⋯ ${esc(text)}</td></tr>`
      : `<tr class="is-${kind}"><td>${before}</td><td>${after}</td><td>${sign[kind]}</td><td data-no-i18n>${esc(text) || " "}</td></tr>`).join("");
    const note = file.binary ? "This file is not text, or too large to keep, so its content cannot be shown."
      : !all.length ? (file.status === "renamed" ? "Only the name changed." : "There is no line to show: the file is empty or only its settings changed.")
        : file.truncated || all.length > MAX_ROWS ? "The file is long: only the first part is shown." : "";
    return `<div class="change-head">${badge(file.status)}<span class="mono" data-no-i18n>${file.old_path ? `${esc(file.old_path)} → ` : ""}${esc(file.path)}</span><span class="muted">${T((KIND[file.status] || KIND.modified)[1])}</span></div>
      ${note ? `<p class="muted change-note">${T(note)}</p>` : ""}
      ${body ? `<div class="change-scroll" tabindex="0"><table class="change-lines"><tbody>${body}</tbody></table></div>` : ""}`;
  }

  // What the latest step wrote, when there is any; otherwise everything.
  const scopeOf = (key, all) => (all.some((file) => file.this_round) ? scopes.get(key) || "round" : "all");
  const shown = (key, all) => (scopeOf(key, all) === "round" ? all.filter((file) => file.this_round) : all);

  function current(key, files) {
    return files.find((file) => file.path === chosen.get(key)) || files.find((file) => !file.binary) || files[0];
  }

  function fileItem(file, picked, nested) {
    const cut = file.path.lastIndexOf("/");
    return `<li><button type="button" class="change-file is-${esc(file.status)}" data-change-file="${esc(file.path)}" aria-current="${file === picked}" title="${esc(file.path)}">
      ${badge(file.status)}<span class="change-name" data-no-i18n>${esc(file.path.slice(cut + 1))}${nested ? "" : `<small>${esc(file.path.slice(0, cut + 1))}</small>`}</span>
      <span class="change-count" data-no-i18n>${file.additions ? `<b class="plus">+${file.additions}</b>` : ""}${file.deletions ? `<b class="minus">−${file.deletions}</b>` : ""}</span></button></li>`;
  }

  // The files as folders inside folders: {dirs: name -> node, files, all: every file below}.
  function tree(files) {
    const root = { dirs: new Map(), files: [], all: [] };
    for (const file of files) {
      const parts = file.path.split("/");
      let node = root;
      for (const part of parts.slice(0, -1)) {
        if (!node.dirs.has(part)) node.dirs.set(part, { dirs: new Map(), files: [], all: [] });
        node = node.dirs.get(part);
        node.all.push(file);
      }
      node.files.push(file);
    }
    return root;
  }

  // How many files under a folder, and how many of each kind.
  function folderCount(files) {
    const kinds = Object.keys(KIND).map((status) => [status, files.filter((file) => file.status === status).length])
      .filter(([, n]) => n).map(([status, n]) => `<b class="change-total is-${status}" title="${T(KIND[status][1])} ${n}">${KIND[status][0]} ${n}</b>`).join("");
    return `<span class="change-folder-count"><span>${esc(UI.translate("{n} files").replace("{n}", files.length))}</span><span data-no-i18n>${kinds}</span></span>`;
  }

  function folderItems(key, node, prefix, picked) {
    const folders = [...node.dirs].sort(([a], [b]) => a.localeCompare(b)).map(([name, child]) => {
      // a folder that only holds one folder is shown on the same line, as editors do
      let label = name;
      let inner = child;
      while (!inner.files.length && inner.dirs.size === 1) {
        const [[next, only]] = inner.dirs;
        label += `/${next}`;
        inner = only;
      }
      const path = `${prefix}${label}/`;
      const open = !shut.has(`${key}\n${path}`);
      return `<li><button type="button" class="change-folder" data-change-folder="${esc(path)}" aria-expanded="${open}" title="${esc(path)}">
          <span class="change-twist" aria-hidden="true">${open ? "▾" : "▸"}</span><span class="change-name" data-no-i18n>${esc(label)}</span>${folderCount(child.all)}</button>
        <ul${open ? "" : " hidden"}>${folderItems(key, inner, path, picked)}</ul></li>`;
    }).join("");
    return folders + node.files.map((file) => fileItem(file, picked, true)).join("");
  }

  function listHtml(key, files) {
    const picked = current(key, files);
    return mode() === "folders" ? folderItems(key, tree(files), "", picked) : files.map((file) => fileItem(file, picked, false)).join("");
  }

  function html(key, changes) {
    return `<div class="changes-root">${inner(key, changes)}</div>`;
  }

  function inner(key, changes) {
    const all = changes?.files || [];
    const files = shown(key, all);
    if (!files.length) return `<p class="muted">${T(changes?.recorded ? "This step changed no file." : "No saved diff yet.")}</p>`;
    const picked = current(key, files);
    const count = (status) => files.filter((file) => file.status === status).length;
    const total = Object.keys(KIND).filter(count).map((status) => `<span class="change-total is-${status}">${T(KIND[status][1])} ${count(status)}</span>`).join("");
    const modes = [["list", "List"], ["folders", "Folder"]].map(([value, word]) =>
      `<button type="button" class="btn small" data-change-mode="${value}" aria-pressed="${mode() === value}">${T(word)}</button>`).join("");
    const round = all.filter((file) => file.this_round).length;
    const scope = scopeOf(key, all);
    const pick = (value, word, n) => `<button type="button" class="btn small" data-change-scope="${value}" aria-pressed="${scope === value}">${esc(UI.translate(word).replace("{n}", n))}</button>`;
    const which = round && round < all.length
      ? `<div class="view-switch change-scope" role="group" aria-label="${T("Which changes to show")}">${pick("round", "Changed this round ({n})", round)}${pick("all", "Everything ({n})", all.length)}</div>` : "";
    const nested = (changes.nested || []).map((name) => `<p class="change-nested">${esc(UI.translate("{name} is a Git repository of its own inside this folder. Its changes are shown as the files are now; the comment check and the saved record do not cover it.").replace("{name}", name))}</p>`).join("");
    return `${which}${nested}<p class="muted">${T(scope === "round"
        ? "Files written while the latest step was working. The lines are compared with the last commit. Press a file to see them."
        : "Everything that differs from the last commit, including what earlier steps left uncommitted. Press a file to see its lines.")}</p>
      <div class="change-bar"><div class="change-totals">${total}</div><div class="view-switch" role="group" aria-label="${T("How to list the files")}">${modes}</div></div>
      <div class="changes"><ul class="change-list">${listHtml(key, files)}</ul><div class="change-view">${fileHtml(picked)}</div></div>`;
  }

  // One handler on a box that stays: the list and the view inside it come and go.
  function bind(box, key, changes) {
    const files = () => shown(key, changes()?.files || []);
    box.addEventListener("click", (event) => {
      const scope = event.target.closest("[data-change-scope]");
      if (scope) {
        scopes.set(key, scope.dataset.changeScope);
        const root = box.querySelector(".changes-root");
        root.innerHTML = inner(key, changes());
        UI.localize(root);
        return;
      }
      const way = event.target.closest("[data-change-mode]");
      if (way) {
        try { localStorage.setItem(MODE_KEY, way.dataset.changeMode); } catch (e) {}
        box.querySelectorAll("[data-change-mode]").forEach((other) => other.setAttribute("aria-pressed", String(other === way)));
        const list = box.querySelector(".change-list");
        list.innerHTML = listHtml(key, files());
        UI.localize(list);
        return;
      }
      const folder = event.target.closest("[data-change-folder]");
      if (folder) {
        const id = `${key}\n${folder.dataset.changeFolder}`;
        const open = shut.has(id);
        if (open) shut.delete(id); else shut.add(id);
        folder.setAttribute("aria-expanded", String(open));
        folder.querySelector(".change-twist").textContent = open ? "▾" : "▸";
        folder.nextElementSibling.hidden = !open;
        return;
      }
      const button = event.target.closest("[data-change-file]");
      if (!button) return;
      const file = files().find((item) => item.path === button.dataset.changeFile);
      if (!file) return;
      chosen.set(key, file.path);
      box.querySelectorAll("[data-change-file]").forEach((other) => other.setAttribute("aria-current", String(other === button)));
      const view = box.querySelector(".change-view");
      view.innerHTML = fileHtml(file);
      UI.localize(view);
    });
  }

  return { html, bind };
};
