"""Supply the single-task reviewer with two real views of the edited static page."""

import hashlib
import json
from pathlib import Path

from ..core import delivery
from ..core.visual_delivery import external_inspection, visual_identity, web_outputs
from ..core.workspace import allowed_path
from ..infra.errors import AgentCancelled, BridgeError
from ..infra.security import canonical

WIDTHS = (1280, 375)
# The independent experience check already exercises tall windows. Show the
# reviewer a compact phone and a laptop so controls cannot rely on that height.
HEIGHTS = {1280: 720, 375: 667}


def measure(page, width):
    """Only return bounded measurements. Never return labels, input values or page-provided strings."""
    from ..interfaces.walk import CHECKS

    readings = []
    for check in page.evaluate(CHECKS, False)[:10]:
        if not isinstance(check, dict) or check.get("type") not in ("overflow", "contrast", "target_size"):
            continue
        if not all(type(check.get(k)) is int and abs(check[k]) < 100000 for k in ("x", "y")):
            continue
        value = check.get("value")
        if isinstance(value, str) and len(value) <= 24 and not value.strip("0123456789.:×px"):
            readings.append([width, check["type"], check["x"], check["y"], value])
    return readings[:5]


def responsive_changes(page, width, feedback=None):
    """Exercise adjacent valid choices after capture in a disposable offline context. No submit or free text."""
    if width != min(WIDTHS):
        return []
    trials = page.evaluate(r"""() => {
        const root = document.documentElement, before = root.scrollWidth;
        if (before > innerWidth) return {changes: [], feedback: []};
        const changes = [], feedback = [];
        const controls = document.querySelectorAll('input[type=date],input[type=number],input[type=range],select');
        function update(el) {
            for (const name of ['input','change']) el.dispatchEvent(new Event(name, {bubbles:true}));
        }
        function onScreen(b) {
            return b.top >= 0 && b.bottom <= innerHeight && b.left >= 0 && b.right <= innerWidth;
        }
        function observe(index, el) {
            if (!onScreen(el.getBoundingClientRect())) return update(el);
            // Only synchronous numeric text changes. Keep all page content in the browser.
            const watcher = new MutationObserver(()=>{});
            watcher.observe(document.body,{subtree:true,childList:true,characterData:true});
            let records;
            try { update(el); }
            finally { records=watcher.takeRecords(); watcher.disconnect(); }
            const nodes = new Set();
            for (const m of records.slice(0,100)) {
                if (m.type==='characterData') nodes.add(m.target);
                for (const child of m.addedNodes) {
                    if (nodes.size>=100) break;
                    if (child.nodeType===Node.TEXT_NODE) nodes.add(child);
                }
            }
            let inside=0, outside=0;
            for (const n of nodes) {
                const parent=n.parentElement;
                if (!n.isConnected || !parent || parent.closest('button,select,textarea,script,style') ||
                    !/\d/.test(n.data.slice(0,120)) ||
                    (parent.checkVisibility && !parent.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))) continue;
                const range=document.createRange();
                range.selectNodeContents(n);
                const box=range.getBoundingClientRect();
                if (box.width<1 || box.height<1) continue;
                if (onScreen(box)) inside++; else outside++;
            }
            if (inside || outside) feedback.push([index+1,inside,outside]);
        }
        for (const [index, el] of Array.from(controls).slice(0,8).entries()) {
            if (!el.isConnected || el.matches(':disabled') || el.readOnly || el.multiple ||
                !el.value || !el.validity.valid || !el.getClientRects().length) continue;
            const old = el.value;
            try {
                if (el.localName === 'select') {
                    const opt = Array.from(el.options).find(o=>o.value && o.value!==old && !o.matches(':disabled'));
                    if (!opt) continue;
                    el.value = opt.value;
                } else el.stepUp();
                if (old === el.value || !el.validity.valid) { el.value = old; continue; }
                observe(index, el);
                const after = root.scrollWidth;
                if (after > innerWidth + 1) changes.push([index+1, el.type, before, after]);
                if (!el.isConnected) break;
                el.value = old;
                update(el);
                if (root.scrollWidth !== before) break;
            } catch { break; }
        }
        return {changes, feedback};
    }""")
    if not isinstance(trials, dict) or not all(isinstance(trials.get(key), list) for key in ("feedback", "changes")):
        return []
    if feedback is not None:
        feedback.extend(row for row in trials["feedback"][:8] if isinstance(row, list) and len(row) == 3
                        and all(type(v) is int and 0 <= v <= 100 for v in row))
    return [row for row in trials["changes"] if isinstance(row, list) and len(row) == 4
            and row[1] in ("date", "number", "range", "select-one")
            and all(type(v) is int and 0 < v <= 100000 for v in (row[0], row[2], row[3]))][:3]


def visible_media(page, width):
    """First-view media, not an aesthetic threshold. CSS illustration may have no media node."""
    boxes = page.locator("img,svg,canvas,video,[role=img]").evaluate_all("""nodes => nodes.slice(0,500).map(el=>{
        if (el.checkVisibility && !el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) return null;
        const b = el.getBoundingClientRect();
        const w = Math.round(Math.min(b.right,innerWidth)-Math.max(0,b.left));
        const h = Math.round(Math.min(b.bottom,innerHeight)-Math.max(0,b.top));
        return w>0 && h>0 ? [w,h] : null;
    }).filter(Boolean).sort((a,b)=>b[0]*b[1]-a[0]*a[1]).slice(0,3)""")
    return [box for box in boxes if isinstance(box, list) and len(box) == 2
            and all(type(x) is int and x > 0 for x in box) and box[0] <= width and box[1] <= 900][:3]


def separated_controls(page, width, partial=None):
    """Distinguish impossible fit from an initially cropped result. Never click a control."""
    data = page.evaluate("""() => {
        function rect(el) {
            if (el.checkVisibility && !el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) return;
            for (let n=el;n && n!==document.body;n=n.parentElement) {
                const style=getComputedStyle(n);
                if (['sticky','fixed'].includes(style.position) ||
                    (['scroll','auto'].includes(style.overflowY) && n.scrollHeight>n.clientHeight)) return;
            }
            const b=el.getBoundingClientRect();
            if (b.width>=16 && b.height>=16 && b.right>0 && b.left<innerWidth) return b;
        }
        const media=Array.from(document.querySelectorAll('svg,canvas,img,[role=img]')).slice(0,40)
            .map(rect).filter(b=>b && b.width>=innerWidth*.25 && b.height>=120 && b.top<innerHeight)
            .sort((a,b)=>b.width*b.height-a.width*a.height)[0];
        if (!media) return [];
        const result=[], partial=[];
        const els=document.querySelectorAll('button,[role=button],input[type=range]');
        for (const [i,el] of Array.from(els).slice(0,30).entries()) {
            const b=rect(el);
            if (!b || el.matches(':disabled') || el.closest('nav,footer')) continue;
            const span=Math.ceil(Math.max(media.bottom,b.bottom)-Math.min(media.top,b.top));
            if (span>innerHeight) result.push([i+1,span]);
            else if (b.top>=0 && b.bottom<=innerHeight && media.bottom>innerHeight &&
                     media.top>b.bottom) partial.push([i+1,Math.round(media.top),Math.ceil(media.bottom)]);
        }
        return {spans:result.slice(-3),partial:partial.slice(-3)};
    }""")
    if not isinstance(data, dict):
        return []
    height = page.viewport_size["height"]
    if partial is not None:
        partial.extend([width, height, *row] for row in data["partial"][:3]
                       if isinstance(row, list) and len(row) == 3 and all(type(v) is int for v in row)
                       and 1 <= row[0] <= 30 and 0 < row[1] < height < row[2] < 100000)
    return [[width, height, *row] for row in data["spans"][:3] if isinstance(row, list) and len(row) == 2
            and all(type(v) is int for v in row) and 1 <= row[0] <= 30 and height < row[1] < 100000]


def toggle_clipping(page, width):
    """Check short, painted text after local toggles. Return geometry only, never page text."""
    data = page.evaluate("""() => {
        const choices = Array.from(document.querySelectorAll(
            'button[type=button][aria-pressed=false]:enabled')).slice(0, 32).filter(b =>
            !b.form && !b.closest('[hidden],[inert],[aria-disabled=true]') &&
            b.offsetWidth >= 16 && b.offsetHeight >= 16 && b.checkVisibility?.({
                checkOpacity:true, checkVisibilityCSS:true})).slice(0,4);
        if (!choices.length) return [];
        function clipping() {
            const found = new Map();
            for (const e of Array.from(document.body.querySelectorAll('*')).slice(0, 1200)) {
                if (e.childElementCount || !e.firstChild || e.firstChild.nodeType !== Node.TEXT_NODE ||
                    !(e instanceof HTMLElement) || e.clientWidth < 4 || e.clientHeight < 8 || e.scrollWidth <= e.clientWidth + 2 ||
                    e.closest('script,style,template,svg,[hidden],[inert]') ||
                    !e.checkVisibility?.({checkOpacity:true,checkVisibilityCSS:true})) continue;
                const style = getComputedStyle(e);
                if (!['hidden','clip'].includes(style.overflowX) || style.textOverflow === 'ellipsis' ||
                    style.clipPath !== 'none' || style.clip !== 'auto') continue;
                const r = e.getBoundingClientRect(), text = document.createRange();
                text.selectNodeContents(e);
                const size = text.getBoundingClientRect().width;
                if (size > r.width+2 && r.left >= 0 && r.right <= innerWidth)
                    found.set(e, [r.left,r.top,r.width,size].map(Math.round));
            }
            return found;
        }
        const initial = clipping();
        let pressed = 0;
        for (const b of choices) {
            if (!b.isConnected || b.disabled || b.form || b.type !== 'button' ||
                b.getAttribute('aria-pressed') !== 'false') continue;
            b.click();
            pressed++;
            for (const [e, row] of clipping()) {
                if (initial.has(e) && initial.get(e)[2] === row[2] && initial.get(e)[3] === row[3]) continue;
                return [[pressed,...row]];
            }
        }
        return [];
    }""")
    return [[width, *row] for row in data[:1] if isinstance(row, list) and len(row) == 5
            and all(type(v) is int and abs(v) < 100000 for v in row)]


def clipped_groups(page, width):
    """Report geometry to the reviewer, not a defect. Cropping a decorative bleed is legitimate."""
    data = page.evaluate("""() => {
        const result=[];
        for (const [i,svg] of Array.from(document.querySelectorAll('svg[viewBox]')).slice(0,30).entries()) {
            if (svg.ownerSVGElement || svg.closest('[aria-hidden=true]') ||
                svg.preserveAspectRatio?.baseVal.meetOrSlice!==2 || getComputedStyle(svg).overflow==='visible') continue;
            const frame=svg.getBoundingClientRect();
            if (frame.width<80 || frame.height<40 || frame.bottom<=0 || frame.top>=innerHeight) continue;
            const groups=svg.querySelectorAll('g[id],g[aria-label],g[aria-labelledby],g[role=img]');
            for (const [j,g] of Array.from(groups).slice(0,60).entries()) {
                if (g.closest('defs,mask,pattern,clipPath,symbol,[aria-hidden=true]') ||
                    (g.checkVisibility && !g.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))) continue;
                const box=g.getBoundingClientRect();
                if (box.width<1 || box.height<1) continue;
                if (box.right<=frame.left || box.left>=frame.right ||
                    box.bottom<=frame.top || box.top>=frame.bottom) result.push([i+1,j+1]);
                if (result.length===4) return result;
            }
        }
        return result;
    }""")
    return [[width, *pair] for pair in data[:4] if isinstance(pair, list) and len(pair) == 2
            and all(type(v) is int and 0 < v <= 60 for v in pair)]


def review(bridge, project, task, workspace, content, cancelled, media=None, metrics=None):
    from ..core import chat_review

    request = (content.get("task") or {}).get("requirement", "")
    if ("ui" not in content.get("visual_formats", ()) or external_inspection(request)
            or bridge._phase_run_of_task(project, task) or not delivery.task_enabled(bridge, project, task)):
        return []
    build = bridge.store.one(
        "SELECT e.result FROM agent_executions e JOIN task_flows f ON e.project_id=f.project_id "
        "AND e.task_id=f.task_id WHERE e.project_id=? AND e.task_id=? AND e.created>=f.created "
        "AND e.role IN ('RD','SD/RD') AND e.status='SUCCEEDED' AND e.adapter='real' "
        "ORDER BY e.rowid DESC LIMIT 1", (project, task))
    if not build:
        return []
    result = json.loads(build["result"] or "{}")
    names = {name for key in ("changed_files", "untracked_files") for name in result.get(key) or []
             if isinstance(name, str) and Path(name).suffix.lower() in chat_review.WEB}
    if not names:
        return []
    names.intersection_update(web_outputs(bridge, project, "task", task, None))
    if len(names) != 1:
        return []
    name = names.pop()
    try:
        path = allowed_path(workspace, name)
        if not chat_review.supported(path, name, request):
            return []
        if cancelled():
            raise AgentCancelled("Execution cancelled before preview")
        with path.open("rb") as stream:
            before = hashlib.file_digest(stream, "sha256").digest()
        views, checks, changes, feedback, cropped, spans, partial = {}, [], [], [], [], [], []
        toggles = []

        def observe(page, width):
            from playwright.sync_api import Error

            try:
                if media is not None and visual_identity(request):
                    views[width] = visible_media(page, width)
                if metrics is not None:
                    checks.extend(measure(page, width))
                    cropped.extend(clipped_groups(page, width))
                    spans.extend(separated_controls(page, width, partial))
                    changes.extend(responsive_changes(page, width, feedback))
                    toggles.extend(toggle_clipping(page, width))
            except (Error, TypeError, ValueError):
                # An optional probe must not discard a valid screenshot, e.g. if change caused navigation.
                return

        kwargs = {"observe": observe, "heights": HEIGHTS} if metrics is not None or media is not None else {}
        pictures, count = chat_review.render(workspace, path, cancelled, **kwargs)
        if cancelled():
            raise AgentCancelled("Execution cancelled during preview")
        with allowed_path(workspace, name).open("rb") as stream:
            if before != hashlib.file_digest(stream, "sha256").digest():
                return []
        if (count == len(WIDTHS) and set(pictures) == set(WIDTHS)
                and sum(map(len, pictures.values())) <= 5_000_000
                and all(data.startswith(b"\x89PNG\r\n\x1a\n") for data in pictures.values())):
            if media is not None:
                media.update(views)
            if metrics is not None and (checks or changes):
                metrics.update(initial=checks, changes=changes)
            if metrics is not None and feedback:
                metrics["feedback"] = feedback
            if metrics is not None and cropped:
                metrics["cropped"] = cropped
            if metrics is not None and spans:
                metrics["spans"] = spans
            if metrics is not None and toggles:
                metrics["toggles"] = toggles
            if metrics is not None and partial:
                metrics["partial"] = partial
            return [pictures[width] for width in WIDTHS]
    except AgentCancelled:
        raise
    except (BridgeError, chat_review.RenderError, ImportError, OSError, ValueError):
        pass
    return []


def attach(bridge, project, task, workspace, content, cancelled, adapter, resources, instruction):
    """Attach bounded observations to the existing review call, preserving its original scope."""
    media, metrics = {}, {}
    images = review(bridge, project, task, workspace, content, cancelled, media, metrics)
    if images:
        adapter.review_images = images
        adapter.web_widths = WIDTHS
        resources["draft_widths"] = list(WIDTHS)
        resources["draft_heights"] = [HEIGHTS[w] for w in WIDTHS]
        instruction += (
            "\nBrowser evidence at " + " and ".join(f"{w}x{HEIGHTS[w]}" for w in WIDTHS)
            + ". A requirement to see the effect while operating is functional. "
            "If a control is visible and its changing output is hidden until a separate scroll, "
            "check the handler for auto-reveal. When the brief requires simultaneous visibility "
            "and source confirms it fails, report [major] and request revision.")
        if metrics:
            resources["draft_measurements"] = metrics
            if metrics.get("toggles"):
                instruction += (
                    "\nAfter local toggles, short text clips inside its box. Rows [viewport, toggles pressed, "
                    "x, y, box width, text width]. Trace the handler and identify the label. If meaningful "
                    "information is lost, request a readable equivalent that preserves the design and "
                    "explains how the result is calculated. Ignore decorative or accessible-only text.")
            if metrics.get("partial"):
                instruction += (
                    "\nPartial rows [width,height,ordinal among buttons/role=button/range,graphic top,bottom]. "
                    "Control fully in view but graphic partly below. Trace what changes on activation and "
                    "whether the page brings it into view. If immediate visual feedback is required, inspect "
                    "whether a first click can hide the effect on a shorter display. Do not flag ordinary "
                    "scrollable reading or decorative images.")
            if metrics.get("spans"):
                width, height, _, span = max(metrics["spans"], key=lambda row: row[3]-row[1])
                instruction += (
                    f"\nMeasured at {width}x{height}: showing the full main graphic together with "
                    f"a control would require {span}px vertically. Check whether the control changes "
                    "that graphic and the user requires seeing it while operating. If both hold, this "
                    "is a demonstrated major gap. Otherwise ignore. Spans list [width, height, "
                    "ordinal among buttons/role=button/range, combined height in px].")
            instruction += (
                "\nLocal observations: initial [viewport,type,x,y,value], changes after screenshot "
                "[control ordinal among date/number/range/select, type, page width before, "
                "after one step or alternate choice on mobile]. Feedback rows give [control "
                "ordinal, numeric text changes in view, outside view] for visible inputs. "
                "Check which changes actually matter. For live comparisons, can a user "
                "see the key outcome without losing their place? Do not infer failure "
                "from counts alone. Cropped rows [width, SVG ordinal, named group ordinal] "
                "indicate whole groups lost to viewBox slicing. Compare with the other "
                "width, caption and actual diagram. Flag missing meaningful objects only. "
                "Verify against source and "
                "brief. A new horizontal page scroll hiding content is material. Exclude "
                "inactive controls and intentional scroll regions. Keep unrelated work intact. "
                + canonical(metrics))
        if media:
            resources["draft_media"] = media
            instruction += (
                "\nFirst-view media (viewport width to largest visible image sizes in px): "
                + canonical(media)
                + ". Check the actual attached images and source too: CSS art may not be listed. "
                "Where a scene is explicitly requested, identify its visible subject, action "
                "and setting in the summary. A logo or isolated icon showing only equipment "
                "cannot replace a requested scene. A demonstrably absent requested subject "
                "is a major omission. Fix only the missing content. Never judge by size alone.")
    return instruction
