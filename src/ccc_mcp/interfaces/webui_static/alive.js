// "Is it really running?" for a step that is working in the background. The record only says RUNNING; this asks the
// computer (GET .../tasks/{id}/liveness: the background process's lock and the AI tool's own process) and shows
// the answer with the time it was looked at, so a line that keeps getting a new time is proof it is being checked.
window.cccAlive = (function () {
  "use strict";
  const NAMES = { codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)" };
  const EVERY = 5000;
  const cache = {};          // "project/task" -> the last answer, or { failed: true }
  let ask = null, ui = null, esc = null, timer = null;

  const fill = (text, values) => Object.entries(values).reduce((out, [key, value]) => out.replace(`{${key}}`, value), ui.translate(text));
  function span(seconds) {
    const s = Math.max(0, Math.round(seconds));
    if (s >= 3600) return fill("{h} h {m} min", { h: Math.floor(s / 3600), m: Math.floor((s % 3600) / 60) });
    if (s >= 60) return fill("{m} min {s} s", { m: Math.floor(s / 60), s: s % 60 });
    return fill("{s} s", { s });
  }

  function body(data) {
    if (!data) return `<span class="alive-dot is-wait" aria-hidden="true"></span><span>${esc(ui.translate("Checking whether it is really running…"))}</span>`;
    if (data.failed) return `<span class="muted">${esc(ui.translate("Could not check right now. The next look is in a few seconds."))}</span>`;
    if (!data.running) return "";
    const tool = NAMES[data.agent] || data.agent || "";
    const time = new Date(data.checked_at * 1000).toLocaleTimeString(ui.getLocale() === "zh-TW" ? "zh-TW" : "en-US", { hour12: false });
    const checked = `<small class="muted">${esc(fill("Checked at {time}. This line is looked at again every few seconds.", { time }))}</small>`;
    const line = (tone, title, text, extra = "") => `<span class="alive-dot is-${tone}" aria-hidden="true"></span><span><strong>${esc(ui.translate(title))}</strong> ${esc(text)}${extra}<br>${checked}</span>`;
    if (data.verdict === "sdk") {
      const events = (data.activity || []).map(item => `<li><code>${esc(item)}</code></li>`).join("");
      return line("ok", "Copilot SDK", span(data.elapsed_seconds), `<ol>${events}</ol>`);
    }
    if (data.verdict === "alive") {
      const tail = data.tool && data.tool.alive
        ? `<br><small class="muted">${esc(fill("Process {pid} · {mb} MB of memory. While an AI waits for its model, little processor time is normal.", { pid: data.tool.pid, mb: data.tool.memory_mb }))}</small>` : "";
      const samples = (data.samples || []).map(s => `<li>${esc(s)}</li>`).join("");
      const limit = data.timeout ? fill("Step limit {limit} · about {left} left", {
        limit: span(data.timeout), left: span(data.timeout - data.elapsed_seconds) }) : "";
      const panel = `<br><strong>${esc(limit)}</strong>
        <details data-key="cli-${esc(data.execution_id)}"><summary style="cursor:pointer">${esc(data.role)} · ${esc(ui.translate("View CLI activity"))}</summary>
        <small>${esc(ui.translate("Recent samples while this page is open. CPU activity and child tools do not confirm progress. No command arguments are shown."))}</small>
        <ol>${samples}</ol></details>`;
      const testing = (data.tool?.tests || []).map(test =>
        `<br><strong>${esc(ui.translate("Developer checks"))} · ${esc(test.runner)} · ${esc(span(test.seconds))}</strong>`
      ).join("");
      const checks = data.tool?.checks;
      const detail = checks ? [checks.current, fill("Developer totals: {ok} passed, {bad} failed", {
        ok: checks.passed, bad: checks.failed
      })].filter(Boolean).join(" · ") : ui.translate("Waiting for test counts from the tool.");
      return line("ok", "Really running.", fill("{tool} has been working for {elapsed}. Its AI tool has used {cpu} s of processor time so far.", {
        tool, elapsed: span(data.elapsed_seconds), cpu: data.tool ? data.tool.cpu_seconds : 0 }), testing + (testing ? `<br>${esc(detail)}` : "") + tail + panel);
    }
    if (data.verdict === "finishing") return line("ok", "Nearly done.", ui.translate("The AI tool has ended and MemoWagon is saving what it produced."));
    if (data.verdict === "starting") return line("wait", "Starting.", fill("The background process was started {elapsed} ago and the AI tool has not begun yet.", { elapsed: span(data.elapsed_seconds) }));
    return line("gone", "Nothing is running.", ui.translate("The record says this step is working, but its background process is gone. The console notices this by itself within about a minute: it starts the step again when that is safe, or asks you."));
  }

  function paint() {
    document.querySelectorAll("[data-alive]").forEach((el) => {
      const html = body(cache[el.dataset.alive]);
      el.hidden = html === "";
      if (window.cccMorph) window.cccMorph.morph(el, html);
      else el.textContent = "";
    });
  }

  async function look() {
    timer = null;
    const keys = [...new Set([...document.querySelectorAll("[data-alive]")].map((el) => el.dataset.alive))];
    if (!keys.length || !ask) return;
    if (!document.hidden) {
      await Promise.all(keys.map(async (key) => {
        const [project, task] = key.split("/");
        try {
          const prior = cache[key];
          const data = await ask(`/projects/${encodeURIComponent(project)}/tasks/${encodeURIComponent(task)}/liveness`);
          if (data.tool?.alive) {
            const history = prior?.execution_id === data.execution_id ? prior.samples || [] : [];
            const stamp = new Date(data.checked_at * 1000).toLocaleTimeString();
            const names = (data.tool.tools || []).join(", ") || "—";
            data.samples = [`${stamp} · CPU ${data.tool.cpu_seconds}s · ${names}`, ...history.slice(0, 11)];
          }
          cache[key] = data;
        }
        catch (_) { cache[key] = { failed: true }; }
      }));
      paint();
    }
    timer = setTimeout(look, EVERY);
  }

  // The element to put where the step is shown as working. Its content comes from the last answer.
  function html(project, task, UI, escape) {
    ui = UI; esc = escape;
    const key = `${project}/${task}`;
    const text = body(cache[key]);
    return `<div class="alive-line" data-alive="${escape(key)}" data-no-i18n${text === "" ? " hidden" : ""}>${text}</div>`;
  }

  // Call after the card was painted: looks now and keeps looking while such an element is on the page.
  function watch(api, UI, escape) {
    ask = api; ui = UI; esc = escape;
    if (!document.querySelector("[data-alive]")) return;
    paint();
    if (!timer) timer = setTimeout(look, 0);
  }

  return { html, watch };
})();
