// Run once for the current viewport. Do not return markup, form values or offscreen text.
(compareStyles = false) => {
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
    // Bind proposed CSS changes to selectors that actually match the affected box.
    if (element && !type.startsWith("design_")) {
      const scope = result.scope ||= [];
      for (const key of [element.localName, ...Array.from(element.classList, v=>"."+v), element.id && "#"+element.id])
        if (key && key.length <= 64 && scope.length < 16 && !scope.includes(key)) scope.push(key);
    }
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
  // A Range retains the full text width even inside a clipped live region.
  function concealed(p,s) {
    if (s.width === "0px" && s.height === "0px" && s.display !== "contents" &&
        p !== doc && p !== document.body) return true;
    if (s.clip !== "auto" && /^rect\((?:0(?:px)?[, ]*){4}\)$/.test(s.clip)) return true;
    if (/^inset\(50%(?: 50%){0,3}\)$/.test(s.clipPath)) return true;
    if (s.overflowX !== "hidden" && s.overflowX !== "clip") return false;
    const b = p.getBoundingClientRect();
    return b.width <= 1 && b.height <= 1;
  }
  function visible(e, r, whole = false) {
    if (!r.width || !r.height || (!whole && (r.bottom <= 0 || r.top >= H)) || r.right <= 0 || r.left >= W ||
        css(e).visibility !== "visible") return false;
    for (let p = e; p; p = p.parentElement) {
      const s = css(p);
      if (Number(s.opacity) === 0 || s.display === "none" || s.contentVisibility === "hidden" || concealed(p,s)) return false;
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
    if (extra < .5 || e.closest('[aria-hidden="true" i]')) return;
    // An illustration can draw beyond its own canvas. Still check the canvas,
    // visible overflow, text, foreignObject and interactive marks.
    if (e.ownerSVGElement && e.matches("path,rect,circle,ellipse,polygon,polyline,line,g") &&
        !e.closest('a,[tabindex],[role=button],[role=link]') &&
        ["hidden","clip"].includes(css(e.ownerSVGElement).overflowX)) return;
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
  // Keep optional design hints separate from usability defects and their ten-item budget.
  const limits = {spacing:8, innerSpace:48, offGrid:.5, grid:4, fonts:2, sizes:8, colors:8, minOffset:2, offset:3, row:3, glass:3,
    chroma:32, minAlpha:.25, minGlow:6, heroWidth:.6, sample:2500};
  const sampled=[];
  for (const e of document.querySelectorAll("body, body *")) {
    const r = e.getBoundingClientRect();
    if (!visible(e, r)) continue;
    if (sampled.length<limits.sample) sampled.push(e);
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
  if (doc.scrollWidth > W && !clipped.size && [...document.body.querySelectorAll("*")].some(e => {
    const r = e.getBoundingClientRect();
    return r.right > W && r.width && r.height && !e.closest('[aria-hidden="true" i]') &&
      visible(e, {...r.toJSON(), left: Math.min(W-1,r.left)}, true);
  })) {
    record("overflow", "html", doc.getBoundingClientRect(), doc.scrollWidth + "px", W + "px", doc.scrollWidth - W, doc);
  }
  const ranked = [...groups.values()].sort((a, b) => b.score - a.score);
  const seen = new Set(), first = [], rest = [];
  for (const {issue} of ranked) {
    (seen.has(issue.type) ? rest : first).push(issue);
    seen.add(issue.type);
  }
  const spaces=new Map();
  const counts = {spacing:new Map(), fonts:new Map(), sizes:new Map(), colors:new Map()};
  const hints = new Map(), siblings = new Map(), rows = new Map();
  const rgb = s => (s.match(/[\d.]+/g)||[]).map(Number);
  function colored([r,g,b,a=1]) {
    return a >= limits.minAlpha && Math.max(r,g,b)-Math.min(r,g,b) >= limits.chroma;
  }
  const remember = (key,v) => counts[key].set(v,(counts[key].get(v)||0)+1);
  function hint(key,e,value,limit,advisory=false) {
    const r=e.getBoundingClientRect(), raw=name(e).trim().replace(/\s+/g," ");
    const label=raw.length>32 ? raw.slice(0,31).trimEnd()+"…" : raw;
    const side=r.left+r.width/2 < W/3 ? "left" : r.left+r.width/2 > 2*W/3 ? "right" : "center";
    const width=Math.max(0,Math.min(W,r.right)-Math.max(0,r.left));
    const height=Math.max(0,Math.min(H,r.bottom)-Math.max(0,r.top));
    const coverage=Math.round(100*width*height/(W*H));
    // A treatment across the first screen is more noticeable than a count for the whole site.
    const score=key in counts ? Math.min(18,10*value/limit) :
      20 + coverage + (r.top < H/2 ? 5 : 0) + (key==="hero" || key==="gradient" ? 4 : 0);
    if (hints.get(key)?.score >= score) return;
    hints.set(key,{score,coverage,type:"design_"+key,text:label,value:String(value),limit:String(limit),
      x:Math.round(r.left),y:Math.round(r.top),advisory,
      targets:[{tag:e.localName,label,side}]});
  }
  let glass=0;
  for (const e of sampled) {
    const s=css(e), r=e.getBoundingClientRect(), parent=e.parentElement;
    const text=[...e.childNodes].some(n=>n.nodeType===3 && n.data.trim());
    if (text || e.matches("input,textarea,select")) {
      remember("fonts",s.fontFamily.split(",")[0].replace(/["']/g,"").toLowerCase());
      remember("sizes",Math.round(parseFloat(s.fontSize))+"px");
      if (s.backgroundClip==="text" && s.backgroundImage.includes("gradient(")) hint("gradient_text",e,1,0,true);
      if (e.matches("button,a,[role=button],li,h1,h2,h3,span") &&
          /^\p{Extended_Pictographic}/u.test(e.innerText?.trim()||"")) hint("emoji",e,1,0,true);
    }
    // Resolved auto margins are viewport leftovers, not authored spacing steps.
    const computed=e.computedStyleMap?.();
    for (const prop of ["margin-top","margin-right","margin-bottom","margin-left","padding-top","padding-right",
                         "padding-bottom","padding-left","row-gap","column-gap"]) {
      if (computed?.get(prop)?.value==="auto") continue;
      const v=s.getPropertyValue(prop);
      // Compare siblings within a component. Large section breaks and fractional
      // layout leftovers are not a set of competing spacing choices.
      const size=parseFloat(v);
      if (!v.endsWith("px") || !Number.isInteger(size) || size<=0 || size>limits.innerSpace) continue;
      if (!spaces.has(e.parentElement)) spaces.set(e.parentElement,new Map());
      const group=spaces.get(e.parentElement);
      group.set(v,(group.get(v)||0)+1);
    }
    const colors=[s.backgroundColor];
    if (text) colors.push(s.color);
    for(const edge of ["Top","Right","Bottom","Left"]) {
      if (parseFloat(s["border"+edge+"Width"])) colors.push(s["border"+edge+"Color"]);
    }
    for(const v of colors) if(colored(rgb(v))) remember("colors","#"+rgb(v).slice(0,3).map(x=>x.toString(16).padStart(2,"0")).join(""));
    if (s.display==="block" && !["absolute","fixed"].includes(s.position) && parent &&
        !/flex|grid/.test(css(parent).display)) {
      const last=siblings.get(parent);
      if(last && last.bottom<=r.top && last.width>0) {
        const diff=Math.abs(r.left-last.left);
        if (diff>=limits.minOffset && diff<=limits.offset) hint("alignment",e,diff+"px","0px");
      }
      siblings.set(parent,r);
    }
    if (s.backgroundImage.includes("gradient(")) {
      const stops=(s.backgroundImage.match(/rgba?\([^)]+\)/g)||[]).map(rgb).filter(colored);
      if (stops.some(([r,g,b])=>b>r && r>g && r>b*.45) &&
          stops.some(([r,g,b])=>b>g && b>r && r<=b*.45)) hint("gradient",e,1,0,true);
    }
    if ([s.boxShadow,s.textShadow].some(shadow=>
        [...shadow.matchAll(/(rgba?\([^)]+\)) -?[\d.]+px -?[\d.]+px ([\d.]+)px/g)]
        .some(m=>colored(rgb(m[1])) && +m[2]>=limits.minGlow))) hint("glow",e,1,0,true);
    if (s.backdropFilter?.includes("blur(") && ++glass>=limits.glass) hint("glass",e,glass,limits.glass-1,true);
    if (e.matches("article,div,li,section") && e.querySelector(":scope > :is(svg,img,i,[role=img])")
        && e.querySelector(":scope > :is(h2,h3,h4)") && e.querySelector(":scope > p")) {
      const row=rows.get(parent)||new Map(), top=Math.round(r.top);
      row.set(top,(row.get(top)||0)+1);
      rows.set(parent,row);
      if (row.get(top)>=limits.row) hint("cards",e,row.get(top),limits.row-1,true);
    }
    if (s.textAlign==="center" && r.width>=W*limits.heroWidth && r.top<H/2 &&
        e.querySelector(":scope > h1") && e.querySelector(":scope > p") &&
        [...e.children].every(c=>css(c).textAlign==="center")) hint("hero",e,1,0,true);
  }
  for (const group of spaces.values()) {
    if (group.size>counts.spacing.size &&
        [...group.keys()].filter(v=>parseFloat(v)%limits.grid!==0).length > group.size*limits.offGrid)
      counts.spacing=group;
  }
  // In an existing site a new footer can be below both first screens. Only
  // include its computed palette and typefaces, never offscreen text or controls.
  if (compareStyles) {
    let remaining=limits.sample;
    for (const e of document.querySelectorAll("body *")) {
      if (--remaining < 0) break;
      const r=e.getBoundingClientRect();
      if ((r.bottom>0 && r.top<H) || !visible(e,r,true)) continue;
      const s=css(e), text=[...e.childNodes].some(n=>n.nodeType===3 && n.data.trim());
      if (text) remember("fonts",s.fontFamily.split(",")[0].replace(/["']/g,"").trim().toLowerCase());
      for (const v of [s.backgroundColor, ...(text ? [s.color] : [])])
        if (colored(rgb(v))) remember("colors","#"+rgb(v).slice(0,3).map(x=>x.toString(16).padStart(2,"0")).join(""));
    }
  }
  for (const [key,items] of Object.entries(counts)) {
    if (items.size<=limits[key]) continue;
    const values=[...items.keys()].sort((a,b)=>items.get(b)-items.get(a));
    hint(key,document.body,items.size,limits[key]);
    Object.assign(hints.get(key),{scope:"page",text:"",targets:[],values:values.slice(0,64)});
  }
  return first.concat(rest).slice(0,10).concat([...hints.values()].sort((a,b)=>b.score-a.score));
}
