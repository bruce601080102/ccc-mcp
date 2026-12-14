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

  // The limits of one tool as it last reported them, and when each comes back.
  function quotaHtml(quota, tool, empty) {
    if (!quota?.windows?.length) return `<p class="hint">${esc(UI.translate(empty))}</p>`;
    const names = { five_hour: "5-hour limit", weekly: "Weekly limit" };
    const rows = quota.windows.map((item) => {
      const name = UI.translate(names[item.kind] || "Limit");
      const over = item.resets_at && item.resets_at * 1000 < Date.now();
      const left = typeof item.used_percent === "number" ? Math.max(0, Math.round(100 - item.used_percent)) : null;
      const state = over ? UI.translate("has reset since; no newer figure")
        : left !== null ? fill("{left}% left", { left })
        : UI.translate({ allowed: "can be used", allowed_warning: "nearly used up", rejected: "used up" }[item.status] || "state unknown");
      const reset = item.resets_at && !over ? fill("resets {time}", { time: when(item.resets_at) }) : "";
      const bar = !over && left !== null
        ? `<span class="chat-quota-bar${left <= 15 ? " is-low" : ""}"><span style="width:${left}%"></span></span>` : "";
      const stamp = item.captured_at ? fill("as of {time}", { time: when(item.captured_at) }) : "";
      return `<li data-no-i18n><strong>${esc(name)}</strong>${bar}<span>${esc([state, reset, stamp].filter(Boolean).join(" · "))}</span></li>`;
    }).join("");
    const note = [tool !== "claude" && quota.captured_at ? fill("as of {time}", { time: when(quota.captured_at) }) : "",
      tool === "claude" ? UI.translate("Updated when Claude Code reports limits. Some notices only include status.")
        : UI.translate("Plans report percentages, not a number of tokens.")].filter(Boolean).join(" · ");
    return `<div class="chat-quota" aria-label="${esc(UI.translate("Limits"))}"><ul>${rows}</ul><small class="muted" data-no-i18n>${esc(note)}</small></div>`;
  }

  return { short, fill, when, quotaHtml };
};
