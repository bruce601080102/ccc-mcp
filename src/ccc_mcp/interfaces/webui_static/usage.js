// What is left of a plan, and token counts, said the same way wherever they appear (chat, goal page).
window.cccUsage = function (esc, UI) {
  "use strict";
  // 54321 -> "54.3k": token counts are large, and their exact last digits tell nobody anything.
  const short = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n || 0);
  const fill = (text, values) => Object.entries(values).reduce((out, [key, value]) => out.replace(`{${key}}`, value), UI.translate(text));
  const when = (seconds) => {
    const date = new Date(seconds * 1000);
    const locale = UI.getLocale() === "zh-TW" ? "zh-TW" : "en-US";
    const time = date.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit", hour12: false });
    return date.toDateString() === new Date().toDateString() ? time : `${date.getMonth() + 1}/${date.getDate()} ${time}`;
  };

  const expired = w => !!w.resets_at && w.resets_at * 1000 <= Date.now();
  const states = { allowed: "can be used", allowed_warning: "nearly used up", rejected: "used up" };
  // The limits of one tool as it last reported them, and when each comes back.
  function quotaHtml(quota, tool, empty) {
    if (tool === "gemini" && empty !== "Local usage unavailable") {
      const message = quota?.limited ? "Gemini reported a limit. Check /stats model in Gemini CLI before retrying."
        : "Gemini CLI reports usage per run. For account limits, open Gemini CLI and enter /stats model.";
      const last = Number.isFinite(quota?.last_tokens) ? fill("Last run · {n} tokens", {n: short(quota.last_tokens)}) : "";
      const rows = (quota?.windows || []).filter(w => !expired(w) && Number.isFinite(w.used_percent))
        .map(w => `<li>${esc(w.kind)} · ${esc(fill("{left}% left", {left: Math.round(100 - w.used_percent)}))} · ${esc(fill("resets {time}", {time:when(w.resets_at)}))}</li>`).join("");
      return `<div class="chat-quota" data-no-i18n><ul>${rows}</ul>${esc(last)}<small>${esc(UI.translate(message))}</small></div>`;
    }
    if (!quota?.windows?.length) return `<p class="hint">${esc(UI.translate(empty))}</p>`;
    const names = { five_hour: "5-hour limit", weekly: "Weekly limit" };
    const rows = quota.windows.map((item) => {
      const name = UI.translate(names[item.kind] || "Limit");
      const over = expired(item);
      const left = Number.isFinite(item.used_percent) ? Math.min(100, Math.max(0, Math.round(100 - item.used_percent))) : null;
      const state = over ? fill("Reset {time} · no report since", { time: when(item.resets_at) })
        : left !== null ? fill("{left}% left", { left })
        : UI.translate(states[item.status] || "state unknown");
      const reset = item.resets_at && !over ? fill("resets {time}", { time: when(item.resets_at) }) : "";
      const bar = !over && left !== null
        ? `<span class="chat-quota-bar${left <= 15 ? " is-low" : ""}"><span style="width:${left}%"></span></span>` : "";
      const stamp = item.captured_at ? fill("as of {time}", { time: when(item.captured_at) }) : "";
      return `<li data-no-i18n><strong>${esc(name)}</strong>${bar}<span>${esc([state, reset, stamp].filter(Boolean).join(" · "))}</span></li>`;
    }).join("");
    const hasPercent = quota.windows.some(w => !expired(w) && Number.isFinite(w.used_percent));
    const note = [tool !== "claude" && quota.captured_at ? fill("as of {time}", { time: when(quota.captured_at) }) : "",
      tool === "claude" && !hasPercent ? UI.translate("Claude Code sometimes reports only a status. Enter /usage in Claude Code to check your plan limits.")
        : UI.translate("Plans report percentages, not a number of tokens.")].filter(Boolean).join(" · ");
    return `<div class="chat-quota" aria-label="${esc(UI.translate("Limits"))}"><ul>${rows}</ul><small class="muted" data-no-i18n>${esc(note)}</small></div>`;
  }

/* OpenAI, Claude and GitHub Copilot icons via https://github.com/lobehub/lobe-icons
MIT License

Copyright (c) 2023 LobeHub

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
*/
  // Account percentages and session tokens have different denominators. Never convert one to the other.
  function meter(root, api) {
    const logos = {"codex": "<path d=\"M9.205 8.658v-2.26c0-.19.072-.333.238-.428l4.543-2.616c.619-.357 1.356-.523 2.117-.523 2.854 0 4.662 2.212 4.662 4.566 0 .167 0 .357-.024.547l-4.71-2.759a.797.797 0 00-.856 0l-5.97 3.473zm10.609 8.8V12.06c0-.333-.143-.57-.429-.737l-5.97-3.473 1.95-1.118a.433.433 0 01.476 0l4.543 2.617c1.309.76 2.189 2.378 2.189 3.948 0 1.808-1.07 3.473-2.76 4.163zM7.802 12.703l-1.95-1.142c-.167-.095-.239-.238-.239-.428V5.899c0-2.545 1.95-4.472 4.591-4.472 1 0 1.927.333 2.712.928L8.23 5.067c-.285.166-.428.404-.428.737v6.898zM12 15.128l-2.795-1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 0-1.927-.332-2.712-.927l4.686-2.712c.285-.166.428-.404.428-.737v-6.898l1.974 1.142c.167.095.238.238.238.428v5.233c0 2.545-1.974 4.472-4.614 4.472zm-5.637-5.303l-4.544-2.617c-1.308-.761-2.188-2.378-2.188-3.948A4.482 4.482 0 014.21 6.327v5.423c0 .333.143.571.428.738l5.947 3.449-1.95 1.118a.432.432 0 01-.476 0zm-.262 3.9c-2.688 0-4.662-2.021-4.662-4.519 0-.19.024-.38.047-.57l4.686 2.71c.286.167.571.167.856 0l5.97-3.448v2.26c0 .19-.07.333-.237.428l-4.543 2.616c-.619.357-1.356.523-2.117.523zm5.899 2.83a5.947 5.947 0 005.827-4.756C22.287 18.339 24 15.84 24 13.296c0-1.665-.713-3.282-1.998-4.448.119-.5.19-.999.19-1.498 0-3.401-2.759-5.947-5.946-5.947-.642 0-1.26.095-1.88.31A5.962 5.962 0 0010.205 0a5.947 5.947 0 00-5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666.713 3.283 1.998 4.448-.119.5-.19 1-.19 1.499 0 3.401 2.759 5.946 5.946 5.946.642 0 1.26-.095 1.88-.309a5.96 5.96 0 004.162 1.713z\"/>", "claude": "<path d=\"M4.709 15.955l4.72-2.647.08-.23-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.266-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06 1.52.103 2.278.158 1.652.097 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1.336-.972-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.491 1.833.365.304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.17-.619a2.97 2.97 0 01-.104-.729L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01l.128-1.706.237-2.095.23-2.695.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-.364 1.942h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-.34 1.166-1.064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.543-.28 1.841-.315.833.388.091.395-.328.807-1.969.486-2.309.462-3.439.813-.042.03.049.061 1.549.146.662.036h1.622l3.02.225.79.522.474.638-.079.485-1.215.62-1.64-.389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.127.578-.322.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521.122 1.08-.17.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-.674 7.254-.316.37-.729.28-.607-.461-.322-.747.322-1.476.389-1.924.315-1.53.286-1.9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945-1.726 1.845-.414.164-.717-.37.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.132 18.56l-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z\"/>"};
    logos.gemini = '<path d="M12 0C13.3 7.6 16.4 10.7 24 12C16.4 13.3 13.3 16.4 12 24C10.7 16.4 7.6 13.3 0 12C7.6 10.7 10.7 7.6 12 0Z"/>';
    logos.copilot = '<path d="M19.245 5.364c1.322 1.36 1.877 3.216 2.11 5.817.622 0 1.2.135 1.592.654l.73.964c.21.278.323.61.323.955v2.62c0 .339-.173.669-.453.868C20.239 19.602 16.157 21.5 12 21.5c-4.6 0-9.205-2.583-11.547-4.258-.28-.2-.452-.53-.453-.868v-2.62c0-.345.113-.679.321-.956l.73-.963c.392-.517.974-.654 1.593-.654l.029-.297c.25-2.446.81-4.213 2.082-5.52 2.461-2.54 5.71-2.851 7.146-2.864h.198c1.436.013 4.685.323 7.146 2.864zm-7.244 4.328c-.284 0-.613.016-.962.05-.123.447-.305.85-.57 1.108-1.05 1.023-2.316 1.18-2.994 1.18-.638 0-1.306-.13-1.851-.464-.516.165-1.012.403-1.044.996a65.882 65.882 0 00-.063 2.884l-.002.48c-.002.563-.005 1.126-.013 1.69.002.326.204.63.51.765 2.482 1.102 4.83 1.657 6.99 1.657 2.156 0 4.504-.555 6.985-1.657a.854.854 0 00.51-.766c.03-1.682.006-3.372-.076-5.053-.031-.596-.528-.83-1.046-.996-.546.333-1.212.464-1.85.464-.677 0-1.942-.157-2.993-1.18-.266-.258-.447-.661-.57-1.108-.32-.032-.64-.049-.96-.05zm-2.525 4.013c.539 0 .976.426.976.95v1.753c0 .525-.437.95-.976.95a.964.964 0 01-.976-.95v-1.752c0-.525.437-.951.976-.951zm5 0c.539 0 .976.426.976.95v1.753c0 .525-.437.95-.976.95a.964.964 0 01-.976-.95v-1.752c0-.525.437-.951.976-.951zM7.635 5.087c-1.05.102-1.935.438-2.385.906-.975 1.037-.765 3.668-.21 4.224.405.394 1.17.657 1.995.657h.09c.649-.013 1.785-.176 2.73-1.11.435-.41.705-1.433.675-2.47-.03-.834-.27-1.52-.63-1.813-.39-.336-1.275-.482-2.265-.394zm6.465.394c-.36.292-.6.98-.63 1.813-.03 1.037.24 2.06.675 2.47.968.957 2.136 1.104 2.776 1.11h.044c.825 0 1.59-.263 1.995-.657.555-.556.765-3.187-.21-4.224-.45-.468-1.335-.804-2.385-.906-.99-.088-1.875.058-2.265.394zM12 7.615c-.24 0-.525.015-.84.044.03.16.045.336.06.526l-.001.159a2.94 2.94 0 01-.014.25c.225-.022.425-.027.612-.028h.366c.187 0 .387.006.612.028-.015-.146-.015-.277-.015-.409.015-.19.03-.365.06-.526a9.29 9.29 0 00-.84-.044z"/>';
    let copilot, generation = 0;
    let data = {}, chatReports, space = "", pending = false, failed = false, last = 0, previous;
    const t = key => esc(UI.translate(key));
    root.innerHTML = `<details><summary></summary><div class="meter-panel"></div></details>`;
    const details = root.firstChild;
    function compact(tool) {
      const windows = data[tool]?.windows || [];
      const valid = w => !expired(w);
      const blocked = windows.find(w => valid(w) && w.status === "rejected");
      const item = !blocked && (tool === "gemini" ? windows.map(w => w.kind) : ["five_hour", "weekly"]).map(kind => windows.find(w => w.kind === kind && valid(w) && Number.isFinite(w.used_percent))).find(Boolean);
      const at = item?.captured_at || data[tool]?.captured_at;
      const stamp = at && (failed || item?.stale || Date.now() - at * 1000 >= 300000)
        ? " · " + esc(fill("as of {time}", {time: when(at)})) : "";
      const left = item && Math.min(100, Math.max(0, Math.round(100 - item.used_percent)));
      const status = blocked || windows.find(w => valid(w) && w.status);
      const missing = failed ? "Local usage unavailable" : windows.length && !windows.some(valid) ? "Reset · no new report"
        : tool === "gemini" ? (data.gemini?.limited ? "Limit reported" : "See /stats model")
        : tool === "claude" && status?.status === "allowed" ? "Available · no % reported"
        : states[status?.status] || "No report yet";
      return `<span class="meter-tool"><svg viewBox="0 0 24 24" fill="currentColor" fill-rule="evenodd" aria-hidden="true" class="${tool}">${logos[tool]}</svg>
        <b>${tool === "gemini" ? "Gemini" : tool === "codex" ? "Codex" : "Claude"}</b>
        ${item ? `<span class="meter-track"><i class="${left <= 15 ? "low" : ""}" style="width:${left}%"></i></span>
          <span>${tool === "gemini" ? esc(item.kind) : t(item.kind === "weekly" ? "Week" : "5h")} · ${fill("{left}% left", {left})}${stamp}</span>` : `<span>${tool === "gemini" && missing === "See /stats model" && Number.isFinite(data.gemini?.last_tokens) ? esc(fill("Last run · {n} tokens", {n: short(data.gemini.last_tokens)})) : t(missing)}</span>`}</span>`;
    }
    function copilotMeter(full) {
      const editor = copilot?.editor;
      if (!editor) return quotaRows(copilot, full, false);
      const direct = copilot.status === "signed_out" ? "" : quotaRows(copilot, full, false);
      return quotaRows(editor, full, true) + (full && direct ? "<h3>GitHub Copilot</h3>" : "") + direct;
    }
    function quotaRows(copilot, full, editor) {
      const icon = `<svg viewBox="0 0 24 24" fill="currentColor" fill-rule="evenodd" aria-hidden="true" class="copilot-icon">${logos.copilot}</svg>`;
      const label = editor ? "Copilot · VS Code" : "Copilot";
      const windows = copilot?.windows || [];
      if (!windows.length) {
        const signedOut = copilot?.status === "signed_out";
        if (!full) return !copilot || signedOut ? "" : `<span class="meter-tool copilot">${icon}<b>${label}</b> ${t("No report yet")}</span>`;
        if (editor) return `<div class="hint">${t(copilot.status === "unauthorized"
          ? "Reconnect in VS Code and allow GitHub profile access to see the quota."
          : "VS Code could not read your quota. Check Copilot access and the proxy in that window.")}</div>`;
        if (!copilot) return t("Checking…");
        return `<div class="hint">${t(signedOut ? "Sign in here to see your Copilot quota. Local models do not use it."
          : "Could not read your Copilot quota. Check your GitHub sign-in and network.")} <a href="#/settings/assistant">${t("GitHub settings")} →</a></div>`;
      }
      const names = {ai_credits: "AI credits", premium_interactions: "Premium requests", chat: "Chat requests", completions: "Code completions"};
      // 0.1.0 only emitted these three buckets, in this order. A partial list is ambiguous.
      const legacy = editor && windows.length === 3 && windows.every(w => w.kind === "ai_credits" && !w.category);
      const buckets = windows.map((w, i) => legacy ? {...w, category:["premium_interactions", "chat", "completions"][i]} : w);
      const primary = buckets.find(w => w.category === "chat") || buckets[0];
      if (!full && buckets.length > 1 && primary.kind === "ai_credits" && !primary.category) {
        return `<span class="meter-tool copilot">${icon}<b>${label}</b> ${t("View quota details")}</span>`;
      }
      const rows = (full ? buckets : [primary]).map((w, index) => {
        const left = expired(w) || w.unlimited ? null : Math.round((100 - w.used_percent) * 10) / 10;
        const state = expired(w) ? t("Reset · no new report") : w.unlimited ? t("Unlimited") :
          esc(fill("{left}% left", {left: left === 0 && w.used_percent < 100 ? "<0.1" : left}));
        const bar = left === null ? "" : `<span class="meter-track"><i class="${left <= 15 ? "low" : ""}" style="width:${left}%"></i></span>`;
        const kind = w.category || w.kind;
        const name = Object.hasOwn(names, kind) ? t(names[kind]) : esc(kind.replaceAll("_", " "));
        const kindLabel = kind === "ai_credits" && buckets.length > 1 ? `${name} ${index + 1}` : name;
        if (!full) return `<span class="meter-tool copilot" data-no-i18n>${icon}<b>${label}</b>${bar}<span>${buckets.length > 1 ? kindLabel + " · " : ""}${state}</span></span>`;
        const count = !expired(w) && !w.unlimited && w.total > 0 && Number.isFinite(w.used) ? fill("{used} of {total} used", w) : "";
        const reset = !expired(w) && w.resets_at ? fill("resets {time}", {time: when(w.resets_at)}) : "";
        return `<li><strong>${kindLabel}</strong>${bar}<span>${state}</span><span>${esc([count, reset].filter(Boolean).join(" · "))}</span></li>`;
      }).join("");
      return full ? `<div class="chat-quota copilot-quota" data-no-i18n><ul>${rows}</ul><small class="muted">${esc(fill("as of {time}", {time: when(copilot.captured_at)}))} · ${t(buckets.some(w => w.kind === "ai_credits" && !w.category) && buckets.length > 1
          ? "Update the VS Code extension to identify each quota." : "Local models do not use this quota.")}</small></div>` : rows;
    }
    async function refreshCopilot() {
      const request = ++generation;
      let result;
      try { result = await api("/copilot-quota", {timeout: 20000}); }
      catch (_) { result = {status: "unavailable"}; }
      if (request === generation) {
        copilot = result;
        render();
      }
    }
    function render() {
      const summary = `<span class="meter-label">${t("Quota remaining")}</span>${compact("codex")}${compact("claude")}${copilotMeter(false)}${"gemini" in data ? compact("gemini") : ""}${space ? `<span class="meter-space">${esc(space)}</span>` : ""}`;
      if (summary !== previous) details.firstChild.innerHTML = previous = summary;
      if (details.open) {
        details.lastChild.innerHTML = `<strong>${t("Quota remaining")}</strong>
          ${["codex", "claude", "gemini"].filter(tool => tool !== "gemini" || tool in data).map(tool => `<h3>${tool === "gemini" ? "Gemini CLI (Beta)" : tool === "codex" ? "Codex" : "Claude Code"}</h3>${quotaHtml(data[tool], tool, failed ? "Local usage unavailable" : tool === "claude" ? "No report yet. Updates when Claude Code reports limits during a chat or task here." : "No report yet")}`).join("")}
          <h3>GitHub Copilot${copilot?.editor ? " · VS Code" : ""}</h3>${copilotMeter(true)}
          ${space ? `<div class="meter-chat"><strong>${esc(space)}</strong>
            <small>${t("Turn totals include cached input. Chat space measures how much more fits in this conversation. Neither tells you your remaining plan quota.")}</small></div>` : ""}`;
      }
    }
    function updateReports(incoming, fromChat = false) {
      // Chat options and the independent footer request can arrive in either order.
      const next = {...incoming};
      for (const tool of ["codex", "claude"]) {
        if ((fromChat || next[tool]) && data[tool]?.captured_at > (next[tool]?.captured_at || 0)
            && Date.now() - data[tool].captured_at * 1000 < 600000) next[tool] = data[tool];
      }
      data = next;
      failed = false;
    }
    async function refresh() {
      if (pending || document.hidden || Date.now() - last < 30000) return;
      pending = true;
      refreshCopilot();
      try {
        updateReports(await api("/agent-usage", {timeout: 27000}));
        const panel = document.getElementById("chat-claude-quota");
        if (panel && root.isConnected) panel.innerHTML = quotaHtml(data.claude, "claude", "No limit figures yet: they appear after a message is answered.");
      } catch (error) {
        failed = true;
        if (error.status === 401 || error.status === 403) data = {};
        for (const tool of ["codex", "claude", "gemini"]) {
          if (data[tool]) data[tool] = {...data[tool], windows: data[tool].windows?.filter(
            w => Date.now() - (w.captured_at || data[tool].captured_at) * 1000 < 600000)};
        }
      }
      finally { last = Date.now(); pending = false; render(); }
    }
    const toggle = () => { render(); if (details.open) refresh(); };
    details.lastChild.addEventListener("click", e => { if (e.target.closest("a")) details.open = false; });
    const close = e => { if (!root.contains(e.target)) details.open = false; };
    details.addEventListener("toggle", toggle);
    details.addEventListener("keydown", e => { if (e.key === "Escape") details.open = false; });
    document.addEventListener("pointerdown", close);
    render();
    refresh();
    return {
      refresh,
      refreshCopilot,
      claudeQuota: () => data.claude,
      context(tool, raw, usage, model) {
        if (usage && usage !== chatReports) {
          chatReports = usage;
          updateReports(usage, true);
        }
        space = "";
        if (tool && raw) {
          try {
            const report = JSON.parse(raw);
            if (report?.tool === tool && (report.model || "") === (model || "")) {
              const { turn, context: ctx } = report;
              const counts = [];
              // Cached reads are already included in input. The window tracks only the latest context.
              if (Number.isFinite(turn?.input) && Number.isFinite(turn.output)) {
                counts.push(fill("This turn · {n} tokens", {n: short(turn.input + turn.output)}));
              }
              if (ctx?.window > 0 && Number.isFinite(ctx.used)) {
                counts.push(fill("Chat space · {left} tokens left", {left: short(Math.max(0, ctx.window - ctx.used))}));
              }
              space = counts.join(" · ");
            }
          } catch (_) { /* No measured context. */ }
        }
        render();
      },
      dispose() {
        document.removeEventListener("pointerdown", close);
      }
    };
  }

  return { short, fill, when, quotaHtml, meter };

};
