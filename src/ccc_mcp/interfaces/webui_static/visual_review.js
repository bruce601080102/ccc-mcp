// A review reads the finished work. It never posts another chat message.
window.cccVisualReview = (() => {
  "use strict";
  const tr = key => window.cccI18n.translate(key);
  const short = ["Audience","Focus","Originality","Clarity","Craft","Purpose"];
  const round = n => Math.round(n * 10) / 10;
  function radar(score, earlier) {
    const point = (i,k) => [180+Math.sin(i*Math.PI/3)*k,142-Math.cos(i*Math.PI/3)*k].map(round);
    const grid = k => short.map((_,i) => point(i,k)).join(" ");
    const shape = (s,cls) => {
      const points = s.items.map((it,i) => point(i,108*it.points/it.limit));
      return `<g class="${cls}"><polygon points="${points.join(" ")}"/>${points.map(([x,y])=>`<circle cx="${x}" cy="${y}" r="3"/>`).join("")}</g>`;
    };
    return `<svg class="vr-radar" role="img" viewBox="0 0 360 284" aria-label="${tr('Visual score')} ${score.total} / 100">
      <g class="vr-grid">${[1,2,3,4,5].map(n=>`<polygon points="${grid(n*21.6)}"/>`).join("")}
      ${short.map((_,i)=>`<path d="M180 142L${point(i,108)}"/>`).join("")}</g>
      ${earlier ? shape(earlier,"vr-old") : ""}${shape(score,"vr-main")}
      <circle class="vr-core" cx="180" cy="142" r="33"/>
      <text class="vr-total" x="180" y="145">${score.total}</text><text class="vr-max" x="180" y="160">/ 100</text>
      ${short.map((label,i)=>{
        const [x,y] = point(i,108);
        return `<text x="${x+(i%3 ? (i<3?10:-10) : 0)}" y="${y+(i%3 ? 5 : (i===0?-15:25))}" style="text-anchor:${i%3 ? (i<3?"start":"end") : "middle"}">${tr(label)}</text>`;
      }).join("")}</svg>`;
  }

  function chat(api, url, esc, gone) {
    const t = label=>esc(tr(label));
    const post = body => api(url, {method:"POST",body});
    const supported = f => /\.(?:html?|pptx|key|docx|pages|pdf)$/i.test(f);
    let checked, targets = [], history = false, pending = false;
    const aliases = new Map(), rendered = new Set();
    const key = (turn,path) => JSON.stringify([turn,path]);
    async function discover(info, refs, draw) {
      if (!info || info.running) return;
      const done = info.turns.filter(r=>r.status==="DONE");
      const signature = done.map(r=>r.id).join(",");
      if (checked===signature) return;
      checked=signature;
      const candidates = new Map();
      const add = (turn,path) => {
        if (supported(path)) candidates.set(key(turn,path),{turn,path});
      };
      const ids = new Set(done.map(r=>r.id));
      for (const {turn,path} of refs.values()) if (ids.has(turn)) add(turn,path);
      for (const row of done) for (const path of row.files) add(row.id,path);
      const links = [...candidates.values()];
      if (!done.length || (!links.length && !history)) {
        if (targets.length || history) {
          targets=[];
          aliases.clear();
          history=false;
          draw();
        }
        return;
      }
      try {
        const data = [], matches = [];
        // Batch the local eligibility check, once per completed turn, never during streaming.
        for (let start=0;start<Math.max(1,links.length);start+=64) {
          const result = await post({action:"discover",links:links.slice(start,start+64)});
          if (gone() || signature!==checked) return;
          history = result.history;
          for (const m of result.matches) matches.push({path:m.path,ref:links[start+m.index]});
        }
        aliases.clear();
        for (const {id} of done) for (const m of matches) if (m.ref.turn===id) {
          aliases.set(key(id,m.ref.path),m.path);
          const index = data.findIndex(item=>item.path===m.path);
          if (index<0) data.push(m); else data[index]=m;
        }
        targets=data;
        draw();
      } catch { if (signature===checked) checked=null; }
    }
    function button(path, turn) {
      const canonical = turn ? aliases.get(key(turn,path)) : path;
      const i = targets.findIndex(m=>m.path===canonical && (!turn || turn===m.ref.turn));
      if (i<0 || (turn && rendered.has(canonical))) return "";
      rendered.add(canonical);
      return `<button type="button" class="vr-start" data-review="${i}" title="${t("Review the current file with Haiku 5.5. This will not change it.")}" ${pending?"disabled":""}>${t(pending?"Review in progress…":"Review this work")}</button>`;
    }
    function remaining(fileLink) {
      const unseen = targets.filter(m=>!rendered.has(m.path));
      return unseen.map(m=>`<div class="chat-item vr-extra">${fileLink(m.path,"",null)}</div>`).join("")+
        (history?`<div class="chat-item vr-extra"><button type="button" class="btn small" data-review="history">${t("Review history and comparison")}</button></div>`:"");
    }
    function results(host, data) {
      const all = data.versions;
      if (!all.length) {host.textContent=tr("No saved reviews yet.");return;}
      let a=all.find(v=>v.id===data.current)||all[0], b=all.find(v=>v.path===a.path && v.id<a.id);
      const name=v=>tr("Version {n}").replace("{n}",v.version)+" · "+v.path;
      const option=(v,sel)=>`<option value="${v.id}" ${sel===v?"selected":""}>${esc(name(v))}</option>`;
      const frame=(v,n)=>esc(v.web?tr(n===375?"Phone screen":"Computer screen"):tr("Page {n}").replace("{n}",n));
      const diff=n=>n>0?"+"+round(n):String(round(n));
      const figure=(v,cls)=>`<figure class="${cls}"><figcaption>${esc(name(v))}</figcaption>
        <select aria-label="${t("View evidence")}">${v.frames.map(n=>`<option value="${n}">${frame(v,n)}</option>`).join("")}</select>
        <button type="button" class="vr-picture" title="${t("Enlarge image")}"><img alt="${t("View evidence")}"></button>
        <small>${esc(new Date(v.created*1000).toLocaleString())} · ${v.tokens==null?t("Usage not reported"):v.tokens.toLocaleString()+" Token"} · ${v.seconds} s</small>
        <small>${v.web?t("Desktop and phone first screens only"):esc(tr("Scored {n} of {total} pages").replace("{n}",v.frames.length).replace("{total}",v.total))}</small></figure>`;
      function draw() {
        const relevant=all.filter(v=>v.id!==a.id && v.web===a.web);
        const score=a.score;
        const changed=b && (a.path!==b.path || score.version!==b.score.version || score.items.some((it,i)=>it.limit!==b.score.items[i].limit));
        host.innerHTML=`<div class="vr-selects"><label>${t("Selected version")}<select id="vr-current">${all.map(v=>option(v,a)).join("")}</select></label>
          ${relevant.length?`<label>${t("Compare with")}<select id="vr-compare"><option value="">${t("Show one version")}</option>${relevant.map(v=>option(v,b)).join("")}</select></label>`:""}</div>
          ${data.reused && a.id===data.current?`<p class="muted">${t("Same work. Reused the saved score without another AI call.")}</p>`:""}
          <div class="vr-body"><div>${radar(score,b?.score)}
            <div class="vr-legend"><strong>${t("Selected version")} ${score.total}</strong>${b?`<span>${t("Comparison")} ${b.score.total}</span>`:""}</div>
            ${b&&!changed?`<div class="vr-delta">${t("Score change")}　${diff(score.total-b.score.total)}</div>`:""}
            <p class="muted">${score.purposes.map(p=>t(cccExperience.purposes[p])).join(" + ")} · ${t("Each axis shows the share of its possible points.")}</p></div>
            <div class="vr-breakdown">${score.items.map((it,i)=>{
              const other=b?.score.items[i];
              return `<div class="vr-axis"><span>${t(cccExperience.reviewAxes[i])}</span><b>${it.points} / ${it.limit}</b>${other?`<small>${other.points} / ${other.limit}</small>`:""}</div>`;
            }).join("")}
            <p class="muted">${t(changed?"Different files or scoring rules. Compare individual strengths rather than totals.":b?"Solid lines show the selected version. Dashed lines show the comparison.":"Review a new version in this chat to compare scores.")}</p></div>
          </div>
          <section class="vr-proofs">${figure(a,"vr-new")}${b?figure(b,"vr-prior"):""}</section>
          <h3>${t("Reasons for the scores")}</h3>
          ${score.items.map((it,i)=>`<section class="vr-notes"><b>${t(cccExperience.reviewAxes[i])}</b>${[a,b].filter(Boolean).map((v,j)=>{
             const item=v.score.items[i];
             return `<p><button class="btn small" data-proof="${j}" data-frame="${item.picture}">${esc(tr("Version {n}").replace("{n}",v.version))} · ${frame(v,item.picture)}</button> ${esc(item.note)}</p>`;
          }).join("")}</section>`).join("")}
          <p class="muted">${t("This chat keeps the last 10 rated versions. Reviewing never edits your files.")}</p>`;
        host.querySelector("#vr-current").onchange=e=>{
          const prev=a;
          a=all.find(v=>v.id===Number(e.target.value));
          b=prev.path===a.path?prev:all.find(v=>v.path===a.path && v.id<a.id);
          draw();
        };
        const compare=host.querySelector("#vr-compare");
        if (compare) compare.onchange=e=>{b=all.find(v=>v.id===Number(e.target.value));draw();};
        const figures=host.querySelectorAll("figure");
        figures.forEach((fig,i)=>{
          const v=i?b:a, select=fig.querySelector("select"), img=fig.querySelector("img");
          select.onchange=async()=>{
            const frame=Number(select.value);
            img.removeAttribute("src");
            try {
              const data=await post({action:"image",id:v.id,frame});
              if (Number(select.value)===frame) img.src="data:image/png;base64,"+data.image;
            } catch { img.alt=tr("This preview is no longer available."); }
          };
          select.onchange();
          fig.querySelector("button").onclick=()=>fig.classList.toggle("vr-wide");
        });
        host.querySelectorAll("[data-proof]").forEach(el=>el.onclick=()=>{
          const fig=figures[Number(el.dataset.proof)], select=fig.querySelector("select");
          select.value=el.dataset.frame;
          select.onchange();
          fig.scrollIntoView({block:"center"});
        });
      }
      draw();
    }
    async function open(button, draw) {
      const isHistory=button.dataset.review==="history";
      const target=targets[Number(button.dataset.review)];
      if (!isHistory && (pending || !target)) return;
      const dialog=document.createElement("dialog");
      dialog.className="vr-dialog modal";
      dialog.setAttribute("aria-labelledby","vr-title");
      dialog.setAttribute("data-no-i18n","");
      dialog.innerHTML=`<header><div><h2 id="vr-title">${t("Visual score")}</h2><span>Claude Haiku 5.5</span></div>
        <button class="btn small" type="button" autofocus>${t("Close")}</button></header><div class="vr-content" role="status"></div>`;
      document.body.append(dialog);
      const close=()=>dialog.close();
      window.addEventListener("hashchange",close);
      dialog.onclose=()=>{window.removeEventListener("hashchange",close);dialog.remove();};
      dialog.querySelector("button").onclick=close;
      dialog.showModal();
      const host=dialog.querySelector(".vr-content");
      host.textContent=isHistory?tr("Loading…"):target.path+" · "+tr("Reviewing the current file. You can close this window and check the history later.");
      if (!isHistory) {pending=true;draw();}
      try {
        const data=await post(isHistory?{action:"history"}:{action:"review",...target.ref});
        if (data.reason) {
          const message={model:"Could not verify a Haiku 5.5 review. Check Claude Code sign-in and access, then try again.",
            answer:"Haiku did not return six scores with matching images. Please try again.",
            busy:"A review is already running in this chat. Check the history shortly.",
            unavailable:"This work cannot be previewed. Check the file and its viewing app, then try again."}[data.reason]||cccExperience.reasons[data.reason];
          host.textContent=tr(message&&!message.includes("{")?message:"This work cannot be previewed. Check the file and its viewing app, then try again.");
          return;
        }
        history=!!data.versions.length;
        if (dialog.open) results(host,data);
      } catch {host.textContent=tr("Could not finish the review. Check the file and the console connection and try again.");}
      finally {
        if (!isHistory) {pending=false;if(!gone())draw();}
      }
    }
    return {discover,button,remaining,open,reset:()=>rendered.clear()};
  }
  return {radar,chat};
})();

