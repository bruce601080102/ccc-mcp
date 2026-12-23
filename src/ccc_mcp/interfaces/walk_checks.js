// Run once for the current viewport. Do not return markup, form values or offscreen text.
() => {
  const W = innerWidth, H = innerHeight, doc = document.documentElement;
  const groups = new Map(), styles = new Map();
  const css = e => {
    if (!styles.has(e)) styles.set(e, getComputedStyle(e));
    return styles.get(e);
  };
  const name = e => e.getAttribute("aria-label") || e.labels?.[0]?.innerText ||
    e.getAttribute("alt") || e.innerText || e.localName;
  function record(type, text, rect, value, limit, score, element, clippedTargets) {
    const issue = {type, text: text.trim().replace(/\s+/g, " ").slice(0, 40),
      value, limit, x: Math.floor(rect.left), y: Math.floor(rect.top)};
    // Group repeated styles, keeping one location and a count. Rank the worst of each type first.
    const key = type + "/" + value + "/" + limit;
    if (!groups.has(key)) groups.set(key, {issue: {...issue, count: 0, targets: []}, score});
    const result = groups.get(key).issue;
    result.count++;
    if (clippedTargets) {
      for (const t of clippedTargets) {
        if (!result.targets.some(a => a.tag === t.tag && a.label === t.label)) result.targets.push(t);
      }
      result.targets.sort((a, b) => a.rank - b.rank);
      result.targets = result.targets.slice(0, 3);
      result.text = result.targets[0].label || result.targets[0].tag;
      return;
    }
    if (result.targets.length >= 4) return;
    const tag = element.localName;
    const label = issue.text;
    const target = {tag, label: Array.from(label.trim().replace(/\s+/g, " ")).slice(0, 16).join("")};
    if (type === "overflow") target.side = rect.left < 0 ? (rect.right > W ? "both" : "left") : "right";
    if (!result.targets.some(t => t.tag === tag && t.label === target.label && t.side === target.side))
      result.targets.push(target);
  }
  function visible(e, r) {
    if (!r.width || !r.height || r.bottom <= 0 || r.top >= H || r.right <= 0 || r.left >= W ||
        css(e).visibility !== "visible") return false;
    for (let p = e; p; p = p.parentElement) {
      const s = css(p);
      if (Number(s.opacity) === 0 || s.display === "none" || s.contentVisibility === "hidden") return false;
      if (p !== e && p !== document.body && p !== doc && s.overflow !== "visible") {
        const b = p.getBoundingClientRect();
        if ((s.overflowX !== "visible" && (r.right <= b.left || r.left >= b.right)) ||
            (s.overflowY !== "visible" && (r.bottom <= b.top || r.top >= b.bottom))) return false;
      }
    }
    return true;
  }
  const colors = new Map();
  function rgba(value) {
    if (!/^rgba?\(/.test(value)) return null;
    if (!colors.has(value)) {
      const [r, g, b, a = 1] = value.match(/[\d.]+/g).map(Number);
      colors.set(value, [r, g, b, a]);
    }
    return colors.get(value);
  }
  function over(a, b) {
    const alpha = a[3] + b[3] * (1 - a[3]);
    if (!alpha) return [0, 0, 0, 0];
    const channel = i => (a[i] * a[3] + b[i] * b[3] * (1 - a[3])) / alpha;
    return [channel(0), channel(1), channel(2), alpha];
  }
  function luminance(rgb) {
    const [r, g, b] = rgb.map(v => v / 255).map(v =>
      v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4);
    return .2126 * r + .7152 * g + .0722 * b;
  }
  function contrast(e, text, rect) {
    const style = css(e), size = parseFloat(style.fontSize);
    if (!size) return;
    let ink = rgba(style.webkitTextFillColor || style.color), paper = [0, 0, 0, 0];
    if (!ink || ink[3] === 0) return;
    // Composite the text and the same background without text through each opacity group.
    for (let p = e; p; p = p.parentElement) {
      const s = css(p), bg = rgba(s.backgroundColor);
      if (s.mixBlendMode !== "normal" || s.filter !== "none") return;
      if (paper[3] < 1 && (!bg || s.backgroundImage !== "none")) return;
      if (paper[3] < 1) {
        ink = over(ink, bg);
        paper = over(paper, bg);
      }
      ink[3] *= Number(s.opacity);
      paper[3] *= Number(s.opacity);
    }
    const canvas = [255, 255, 255, 1];
    const a = luminance(over(ink, canvas)), b = luminance(over(paper, canvas));
    const ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    const min = size >= 24 || (size >= 56 / 3 && parseFloat(style.fontWeight) >= 700) ? 3 : 4.5;
    if (ratio < min) record("contrast", text, rect, ratio.toFixed(2) + ":1", min + ":1", min / ratio, e);
  }
  // Measure each overflowing box once. Attribute it to the actual controls or
  // lines crossing the edge, not every word inside the box.
  const clipped = new Map();
  const control = 'button,a[href],input,textarea,select,[role=button],[role=link],[role=combobox],[role=textbox]';
  function controlName(e) {
    const words = node => {
      if (!node) return "";
      const copy = node.cloneNode(true);
      copy.querySelectorAll("textarea,select,input,script,style,[hidden]").forEach(child => child.remove());
      return copy.textContent.trim();
    };
    const labelled = (e.getAttribute("aria-labelledby") || "").split(/\s+/)
      .map(id => words(document.getElementById(id))).filter(Boolean).join(" ");
    return labelled || e.getAttribute("aria-label") || words(e.labels?.[0]) ||
      (e.matches('button,a,[role=button],[role=link]') ? e.innerText : "") ||
      e.getAttribute("placeholder") || e.getAttribute("title") || "";
  }
  function overflow(e, r, text) {
    const extra = Math.max(-r.left, r.right - W);
    if (extra < .5) return;
    let box = clipped.get(e);
    for (let p = e.parentElement; !box && p && p !== document.body && p !== doc; p = p.parentElement) {
      if (["scroll","auto"].includes(css(p).overflowX)) return;
      box = clipped.get(p);
    }
    if (!box) {
      box = {e, r, extra, targets: []};
      clipped.set(e, box);
    }
    let tag, label, rank;
    if (e.matches(control)) {
      tag = e.matches('button,[role=button],input[type=submit],input[type=button]') ? "button"
        : e.matches('a,[role=link]') ? "a" : e.matches('select,[role=combobox]') ? "select" : "input";
      rank = tag === "button" ? 0 : tag === "a" ? 1 : 2;
      label = controlName(e);
    } else if (text && !e.closest(control)) {
      tag = e.closest("h1,h2,h3,h4,h5,h6,[role=heading]") ? "heading" : "text";
      rank = tag === "heading" ? 3 : 4;
      label = text;
    } else return;
    label = Array.from(label.trim().replace(/\s+/g, " ")).slice(0, 16).join("");
    const side = r.left < 0 ? (r.right > W ? "both" : "left") : "right";
    if (!box.targets.some(t => t.tag === tag && t.label === label)) {
      box.targets.push({tag, label, side, rank});
      box.targets.sort((a, b) => a.rank - b.rank);
      box.targets.length = Math.min(box.targets.length, 3);
    }
  }
  const range = document.createRange();
  // Only text links sharing a line of prose get the inline exception. A row
  // of links, an icon or a control in a paragraph still has its own target.
  function inSentence(link) {
    const words = /[\p{L}\p{N}]/u;
    if (!link.matches('a[href]:not([role=button])') || !words.test(link.innerText)) return false;
    for (let e = link; e.parentElement && css(e).display === "inline"; e = e.parentElement) {
      for (const side of ["previousSibling", "nextSibling"]) {
        for (let n = e[side]; n; n = n[side]) {
          if (n.nodeType === Node.TEXT_NODE) {
            if (!words.test(n.nodeValue)) continue;
            range.selectNodeContents(n);
            if (range.getClientRects().length) return true;
          } else if (n.nodeType === Node.ELEMENT_NODE) {
            if (css(n).display === "none") continue;
            if (css(n).display !== "inline" || n.matches("br,a,button,[role]") ||
                n.querySelector("a,button,input,select,textarea,[role]")) break;
            if (css(n).visibility === "visible" && words.test(n.innerText)) return true;
          }
        }
      }
    }
    return false;
  }
  const targets = [];
  // WCAG 2.5.8: small targets get a 12px radius. For larger neighbours use
  // their actual rectangles. Tangency at the required spacing is sufficient.
  function crowded({e, r, x, y}) {
    return targets.some(other => {
      if (e === other.e || e.contains(other.e) || other.e.contains(e)) return false;
      if (other.small && Math.hypot(x - other.x, y - other.y) < 24) return true;
      return other.rects.some(b => Math.hypot(
        Math.max(b.left - x, 0, x - b.right), Math.max(b.top - y, 0, y - b.bottom)
      ) < 12);
    });
  }
  for (const e of document.querySelectorAll("body, body *")) {
    const r = e.getBoundingClientRect();
    if (!visible(e, r)) continue;
    overflow(e, r);
    if (W <= 375 && e.matches("button, a[href], input, select, textarea, [role=button], [role=checkbox], [role=radio]") &&
        !e.matches(":disabled,[aria-disabled=true]") && css(e).pointerEvents !== "none") {
      const small = r.width < 24 || r.height < 24;
      const exempt = !small || inSentence(e) || [...(e.labels || [])].some(l => {
        const b = l.getBoundingClientRect();
        return visible(l, b) && b.width >= 24 && b.height >= 24;
      });
      targets.push({e, r, small, exempt, rects: [...e.getClientRects()],
        x: r.left + r.width / 2, y: r.top + r.height / 2});
    }
    if (e.matches("script,style,textarea,select,option")) continue;
    for (const n of e.childNodes) {
      if (n.nodeType !== Node.TEXT_NODE || !n.nodeValue.trim()) continue;
      range.selectNodeContents(n);
      for (const line of range.getClientRects()) {
        if (!visible(e, line)) continue;
        const top = document.elementFromPoint((Math.max(0,line.left) + Math.min(W,line.right))/2,
          (Math.max(0,line.top) + Math.min(H,line.bottom))/2);
        if (top && top !== e && !e.contains(top) && !top.contains(e)) continue;
        overflow(e, line, n.nodeValue);
        contrast(e, n.nodeValue, line);
        break;
      }
    }
  }
  for (const {e, r, extra, targets: parts} of clipped.values()) {
    const fallback = {tag: e.matches("form") ? "form" : "body", label: "", rank: 5,
      side: r.left < 0 ? (r.right > W ? "both" : "left") : "right"};
    record("overflow", "", r, Math.ceil(extra) + "px", "0px", extra, e, parts.length ? parts : [fallback]);
  }
  for (const target of targets) {
    if (target.exempt || !crowded(target)) continue;
    const {e, r} = target;
    record("target_size", name(e), r, Math.round(r.width*10)/10 + "×" + Math.round(r.height*10)/10 + "px",
           "24×24px", 24 / Math.min(r.width, r.height), e);
  }
  if (doc.scrollWidth > W && !clipped.size) {
    record("overflow", "html", doc.getBoundingClientRect(), doc.scrollWidth + "px", W + "px", doc.scrollWidth - W, doc);
  }
  const ranked = [...groups.values()].sort((a, b) => b.score - a.score);
  const seen = new Set(), first = [], rest = [];
  for (const {issue} of ranked) {
    (seen.has(issue.type) ? rest : first).push(issue);
    seen.add(issue.type);
  }
  return first.concat(rest).slice(0, 10);
}
