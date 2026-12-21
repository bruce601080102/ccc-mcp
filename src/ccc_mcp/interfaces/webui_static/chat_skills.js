// Only the names and descriptions already supplied by chat-options are needed here.
// These are search topics, not promises about what an unfamiliar skill can do.
window.cccChatSkills = (() => {
  "use strict";
  const topics = [
    [/\b(pptx?|powerpoint|slides?|decks?|presentations?)\b|簡報|投影片/i, "Presentation slides"],
    [/\b(excel|xlsx?|spreadsheets?|csv)\b|試算表|試算資料/i, "Spreadsheets"],
    [/\b(docx?|word|documents?)\b|文件|文書/i, "Documents"],
    [/\bpdfs?\b/i, "PDF files"],
    [/\b(ui|ux|frontend|front end|interfaces?|websites?|web pages?)\b|介面|網站|網頁/i, "Web and UI design"],
    [/\b(design|branding|brand|typography|layouts?)\b|設計|品牌|排版/i, "Visual design"],
    [/\b(images?|photos?|illustrations?|imagegen)\b|圖像|圖片|照片/i, "Images"],
    [/\b(videos?|animations?|movies?)\b|影片|動畫/i, "Video and animation"],
    [/\b(diagrams?|charts?|visualization|drawio|flowcharts?)\b|圖表|流程圖/i, "Charts and diagrams"],
    [/\b(data analysis|analytics|datasets?|sql|databases?)\b|資料分析|資料庫/i, "Data and analysis"],
    [/\b(reviews?|pull requests?|code audit)\b|程式碼審查|審閱/i, "Reviews"],
    [/\b(testing|tests?|pytest|playwright|qa)\b|測試|驗收/i, "Testing"],
    [/\b(debugging|debug|bugs?|troubleshoot\w*)\b|除錯|排錯/i, "Debugging"],
    [/\b(security|vulnerabilities|permissions?)\b|資安|權限/i, "Security"],
    [/\b(git|github|commits?)\b|版本控制/i, "Version control"],
    [/\b(releases?|deploy\w*|ci cd)\b|部署|發布/i, "Releases and deployment"],
    [/\b(translation|translat\w+|i18n|localization)\b|翻譯|在地化/i, "Translation"],
    [/\b(writing|copywriting|articles?|emails?|reports?)\b|寫作|文案|報告|郵件/i, "Writing and copy"],
    [/\b(search|research|sources?)\b|研究|查詢|搜尋/i, "Research and search"],
    [/\b(invoices?|payments?|finance|reconciliation)\b|發票|對帳|財務/i, "Finance"],
    [/\b(skills?|plugins?)\s+(creator|installer|development)\b|技能管理/i, "Skill management"]
  ];
  const translations = new Map(); // Only this console tab. Never write project text to disk.
  function describe(skill, UI) {
    const locale = UI.getLocale();
    const original = (skill.description || "").trim();
    const key = JSON.stringify([locale, original]);
    const chinese = /[\u3400-\u9fff]/.test(original);
    const sameLanguage = chinese === (locale === "zh-TW");
    const text = (skill.name + " " + original).replace(/[-_]/g, " ");
    const matching = topics.filter(([pattern]) => pattern.test(text));
    const keywords = matching.slice(0, 3).map(row => UI.translate(row[1])).join(" · ");
    const authored = skill.descriptions?.[locale];
    const local = skill.name === "ppt-master" && /powerpoint|pptx|presentations?|slides?|簡報/i.test(original)
      ? UI.translate("Makes editable PowerPoint decks from a document or a topic.") : "";
    const summary = authored || local || translations.get(key) || (sameLanguage && original) || keywords || original;
    return {skill, key, original, summary, search: [skill.name, skill.source, original, summary,
      ...Object.values(skill.descriptions || {}), ...matching.flatMap(row => [row[1], UI.translate(row[1])])].join(" ").toLowerCase(),
      needsTranslation: !!original && !authored && !local && !sameLanguage && !translations.has(key)};
  }

  // Never initiate a language-pack download or fall back to a remote translation service.
  async function translate(rows, dialog, UI, changed) {
    const pending = rows.filter(row => row.needsTranslation);
    if (!pending.length || !window.Translator) return;
    const pair = UI.getLocale() === "en" ? {sourceLanguage: "zh-Hant", targetLanguage: "en"}
      : {sourceLanguage: "en", targetLanguage: "zh-Hant"};
    let translator;
    try {
      if (await window.Translator.availability(pair) !== "available" || !dialog.open) return;
      translator = await window.Translator.create(pair);
      for (const row of pending) {
        if (!dialog.isConnected || !dialog.open) break;
        const result = translations.get(row.key) || (await translator.translate(row.original)).trim();
        if (!result) continue;
        translations.set(row.key, result);
        row.summary = result;
        row.search += " " + result.toLowerCase();
        changed(row);
      }
    } catch { /* Keep the offline topics and original text. */ }
    finally { translator?.destroy?.(); }
  }

  function open(host, skills, choose, UI, esc) {
    const T = text => esc(UI.translate(text));
    const rows = skills.map(skill => describe(skill, UI));
    const dialog = document.createElement("dialog");
    dialog.className = "skill-picker";
    dialog.setAttribute("aria-labelledby", "skill-picker-title");
    dialog.innerHTML = `<header><h2 id="skill-picker-title">${T("Available skills")} <small>${rows.length}</small></h2>
      <button type="button" class="chat-copy" aria-label="${T("Close")}">×</button></header>
      <p>${T("Choose a skill to add it to your draft. Nothing runs until you send.")}</p>
      <input type="search" autofocus placeholder="${T("Search by name or purpose")}" aria-label="${T("Search skills")}">
      <div class="skill-picker-list"></div>
      <p class="skill-picker-empty" role="status">${rows.length ? T("No matching skills. Try another word.") : T("No skills available in this project.")}</p>
      <footer><a href="#/skills">${T("Manage skills")}</a><span>${T("Local descriptions and keywords · No AI quota used")}</span></footer>`;
    host.replaceChildren(dialog);
    const input = dialog.querySelector("input");
    const list = dialog.querySelector(".skill-picker-list");
    list.innerHTML = rows.map(({skill, original, summary}, index) =>
      `<article data-no-i18n>
        <button type="button" data-pick="${index}">
          <strong>/${esc(skill.name)}</strong><small>${T(skill.source)}</small>
          <span>${esc(summary || UI.translate("No description provided."))}</span>
        </button>
        ${original ? `<details${summary === original ? " hidden" : ""}><summary>${T("Original")}</summary>${esc(original)}</details>` : ""}
      </article>`).join("");
    const filter = () => {
      const words = input.value.toLowerCase().trim().split(/\s+/);
      let hits = 0;
      rows.forEach((row, index) => {
        const match = words.every(word => row.search.includes(word));
        list.children[index].hidden = !match;
        if (match) hits++;
      });
      dialog.querySelector(".skill-picker-empty").hidden = hits > 0;
    };
    input.oninput = () => { filter(); list.scrollTop = 0; };
    list.onclick = event => {
      const button = event.target.closest("[data-pick]");
      if (!button) return;
      dialog.close();
      choose(rows[button.dataset.pick].skill.name);
    };
    dialog.querySelector("header button").onclick = () => dialog.close();
    dialog.querySelector("a").onclick = () => dialog.close();
    dialog.onclose = () => dialog.remove();
    filter();
    dialog.showModal();
    translate(rows, dialog, UI, row => {
      const item = list.children[rows.indexOf(row)];
      item.querySelector("span").textContent = row.summary;
      item.querySelector("details").hidden = row.summary === row.original;
      if (input.value) filter();
    });
  }
  return {describe, open};
})();
