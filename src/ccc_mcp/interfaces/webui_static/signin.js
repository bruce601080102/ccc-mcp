// An AI tool whose sign-in has expired: the same words and the same live check on the task page and on the
// goal page. The server says which tool (infra/telemetry.sign_in_tool); this asks whether that tool is signed
// in right now, so the green button on the card is always the thing to do next:
//   not signed in -> "Go to sign in" (the Settings page)      signed in -> the button that carries on.
window.cccSignIn = (function () {
  "use strict";
  const NAMES = { codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI (Beta)" };
  const COMMANDS = { codex: "codex login", claude: "claude auth login", gemini: "gemini" };
  const known = {};            // tool -> true (signed in) | false | undefined (not asked yet, or could not tell)
  const EVERY = 8000;          // how often to look while a card waits for the person to sign in
  let ask = null, asking = false, last = 0, timer = null;

  const shows = (tool, when) => ({
    in: known[tool] === true,
    out: known[tool] !== true,
    checking: known[tool] === undefined,
    no: known[tool] === false,
    yes: known[tool] === true,
  })[when];

  function paint() {
    document.querySelectorAll("[data-signin-when]").forEach((el) => {
      el.hidden = !shows(el.dataset.signinTool, el.dataset.signinWhen);
    });
  }

  async function look() {
    const open = [...document.querySelectorAll("[data-signin-box]")].map((el) => el.dataset.signinTool);
    if (!open.length || !ask) { timer = null; return; }
    if (!asking && !document.hidden) {
      asking = true;
      last = Date.now();
      try {
        const result = await ask("/connect/providers");
        for (const [tool, info] of Object.entries(result.providers || {})) known[tool] = Boolean(info.logged_in);
        paint();
      } catch (_) { /* the sign-in button stays; the next look tries again */ }
      asking = false;
    }
    // Once everything on screen is signed in there is nothing left to wait for.
    timer = open.every((tool) => known[tool] === true) ? null : setTimeout(look, EVERY);
  }

  // Call after a card was painted: looks now (at most every few seconds) and keeps looking while it is open.
  function watch(api) {
    ask = api;
    if (!document.querySelector("[data-signin-box]")) return;
    if (Date.now() - last > 3000 && !asking) look();
    else if (!timer) timer = setTimeout(look, EVERY);
  }

  // The part of the card both pages share: what to do, the live state, the terminal way.
  function box(tool, UI, esc) {
    const name = NAMES[tool] || tool;
    const fill = (text) => UI.translate(text).replace("{tool}", name);
    const hide = (when) => (shows(tool, when) ? "" : " hidden");
    const attrs = (when) => `data-signin-tool="${esc(tool)}" data-signin-when="${when}"${hide(when)}`;
    return `<div class="signin-box" data-signin-box data-signin-tool="${esc(tool)}" data-no-i18n>`
      + `<ol class="signin-steps"><li>${esc(fill("On the Settings page, press Sign in for {tool}."))}</li>`
      + `<li>${esc(UI.translate("Come back to this page. It notices by itself that you are signed in and shows the button to go on."))}</li></ol>`
      + `<p class="signin-command">${esc(UI.translate("Or run this in a terminal"))}: <code class="mono">${esc(COMMANDS[tool] || "")}</code></p>`
      + `<p class="signin-state" role="status">`
      + `<span ${attrs("checking")}>${esc(UI.translate("Checking whether you are signed in…"))}</span>`
      + `<span ${attrs("no")}>${esc(UI.translate("Right now: not signed in."))}</span>`
      + `<span ${attrs("yes")}>${esc(UI.translate("Right now: signed in. You can go on."))}</span></p></div>`;
  }

  // A button or link that belongs to one of the two states; `html` is the finished element, with a data-* hook set here.
  function only(tool, when, html) {
    const attrs = `data-signin-tool="${tool}" data-signin-when="${when}"${shows(tool, when) ? "" : " hidden"}`;
    return html.replace(/^<(\w+)/, `<$1 ${attrs}`);
  }

  return { watch, box, only, name: (tool) => NAMES[tool] || tool };
})();
