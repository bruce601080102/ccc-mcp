"""Presentation quality belongs to the deliverable, regardless of who produced it."""
import hashlib
import json
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.security import safe_path

# Identifying a format and deciding how to verify it are separate. For example,
# spreadsheets and PDF need different guides, but both require inspecting every page/sheet.
_PAGE_TERMS = r"菜單頁|菜单页|首頁|首页|登入頁|登录页|表單|表单|頁面|页面|網站|网站|按鈕|按钮|選單|选单"
_FORMATS = {
    "ui": r"ui[ /-]*ux|ui|ux|landing page|dashboard|web ?page|website|user interface|design system|"
          rf"網頁遊戲|報名頁|預約頁|{_PAGE_TERMS}|registration page|booking page|(?:單檔|單一)?\s*index\.html|"
          r"browser game|介面|界面|網頁|网页|儀表板|仪表盘|操作畫面|設計系統",
    "slides": r"pptx?|powerpoint|slide decks?|slides?|presentations?|簡報|简报|投影片|幻灯片",
    "sheet": r"xlsx?|excel|spreadsheet|workbook|試算表|电子表格|工作表",
    "pdf": r"pdf",
    "word": r"docx|word documents?|word\s*文件|文件排版|文件設計|報告排版",
    "banner": r"banner|橫幅|横幅",
    "graphic": r"draw\.io|infographics?|posters?|logo|標誌設計|商標|charts?|海報|海报|圖表|图表|資訊圖|視覺設計",
}
_SKILLS = {
    "ui": ("ui-ux-pro-max", "impeccable", "ui-styling", "design-system", "design"),
    "slides": ("ppt-master", "presentations", "slides"),
    "sheet": ("spreadsheets", "spreadsheet", "excel"),
    "pdf": ("pdf", "documents", "design"),
    "word": ("documents", "docx"),
    "banner": ("banner-design", "design"),
    "graphic": ("design", "brand"),
}
VISUAL_IDS = frozenset(name for names in _SKILLS.values() for name in names)
_ACTION = re.compile(
    r"設計|设计|製作|制作|做[一個份張套个]|幫我做|做(?=簡報|投影片|海報|網頁|圖表|ppt|ui)|產[出生]|生成|新增|修正|重做|建立|排版|改[善版]|優化|优化|"
    r"改成|做成|繪圖|翻新|重繪|美化|調整|呈現|顯示|繪製|畫一|整理成|轉成|输出|輸出|匯出|"
    r"\b(?:create|build|design|redesign|improve|style|make|draft|layout|polish|render|produce|generate|draw|format)\b", re.I)
_DATA_ONLY = re.compile(
    r"(?:pdf|pptx?|excel|xlsx?|docx|試算表|簡報)\s*(?=(?:的資料)?(?:整理|改|做|轉)(?:換)?成)|"
    r"(?:from|parse|read|extract from)\s+(?:an?\s+)?(?:pdf|xlsx?|pptx?|docx|excel|powerpoint)|"
    r"(?:pdf|xlsx?|pptx?|docx|excel|powerpoint)[ -]*(?:parser|reader|import|extract|解析|讀取|匯入|擷取|轉文字)|"
    r"(?:解析|讀取|匯入|擷取|從)\s*(?:pdf|xlsx?|pptx?|docx|excel)|"
    r"(?:api|cli|程式|命令列|命令行|指令列|終端機?|服務|資料庫|網路|函式|函數|函数|方法|模組|模块|套件|類別|類庫|"
    r"類型|型別|呼叫|调用|協定|协议|參數|参数|後端|后端|SDK|RPC|ABI)(?:\s*的)?\s*(?:公開|對外|查詢|操作|輸入輸出|管理)?[介界]面|"
    r"(?:api|cli)\s+(?:ui|interface)\s+parser", re.I)
_PATTERNS = {key: re.compile(r"(?<![a-z])(?:" + pattern + r")(?![a-z])", re.I)
             for key, pattern in _FORMATS.items()}


def formats(text, *, output=False):
    if not isinstance(text, str):
        return []
    text = _DATA_ONLY.sub(" ", text)
    text = re.sub(r"(?:網站|網頁|首頁|website|web)\s*(?=橫幅|banner)", " ", text, flags=re.I)
    text = re.sub(r"(?:不要|不需|不用|勿|do not |don't )(?:改動?|修改|製作|動|設計|change|edit|make|create)?"
                  rf"\s*(?:ui(?:/ux)?|簡報|介面|slides?|pdf|pptx?|網頁|{_PAGE_TERMS})", " ", text, flags=re.I)
    # A page of a report and an interactive page are different deliverables.
    document = r"(?:報告|簡報|投影片|頁碼|頁數|印刷|列印|文件|試算表|工作表|excel|xlsx?|word|pdf|docx?|pptx?|readme)"
    text = re.sub(document + r"\s*(?:裡|中)?的?\s*(?:首頁|首页|頁面|页面|表單|表单)",
                  lambda m: m[0][:-2], text, flags=re.I)
    text = re.sub(r"(?:頁面|页面)(?=\s*(?:排版|列印|頁碼|頁數|邊界))", "", text)
    text = re.sub(r"(?:表單|表单)(?=\s*的?\s*(?:填寫|申請|操作|使用)?(?:流程說明|流程文件|操作手冊|填寫說明))", "", text)
    # Short Chinese requests often omit a design verb, or use only 改 / 加.
    if not output and not (re.search(_PAGE_TERMS, text) or _ACTION.search(text)
                           or re.search(r"UI\s*/?\s*UX|\.(?:pptx|xlsx|docx)\b", text, re.I)):
        return []
    found = [key for key, pattern in _PATTERNS.items() if pattern.search(text)]
    # A chart in a dashboard or deck is part of that deliverable.
    if len(found) > 1 and "graphic" in found and not re.search(r"poster|logo|海報|海报|商標|資訊圖|infographic", text, re.I):
        found.remove("graphic")
    return found


def _kinds(formats_found):
    return list(dict.fromkeys(k if k in ("ui", "slides") else "document" for k in formats_found))


def kinds(text):
    return _kinds(formats(text))


def phase_formats(phase, requirement=""):
    data = phase if isinstance(phase, dict) else vars(phase)
    outputs = data.get("outputs") or []
    found = formats(" ".join((data.get("title", ""), data.get("scope", ""))))
    for item in outputs:
        found.extend(formats(item, output=True))
    if not found and not data.get("depends_on") and not outputs:
        return formats(requirement)
    return list(dict.fromkeys(found))


def phase_kinds(phase):
    return _kinds(phase_formats(phase))


_WEB = (".html", ".htm", ".vue", ".svelte", ".astro", ".jsx", ".tsx", ".cshtml", ".razor")


def _web_source(name):
    return name.lower().endswith(_WEB) or bool(re.search(
        r"(?:^|/)(?:pages/(?:[^/]+/)*[^/]+|app/(?:[^/]+/)*page|routes/(?:[^/]+/)*\+page)\.js$", name))


READABLE = (".pdf", ".xlsx", ".docx", ".pptx", ".numbers", ".pages", ".key")


def reader_target(name, requirement):
    if not name.lower().endswith(READABLE) or Path(name).name.startswith(("~$", ".")):
        return False
    if name.lower().endswith(".key") and not re.search(r"keynote|簡報|投影片|presentation|slides?", requirement, re.I):
        return False
    if set(Path(name).parts) & {"test", "tests", "fixtures", "__tests__"}:
        return False
    if _DATA_ONLY.search(requirement) and not set(formats(requirement)) & {"sheet", "pdf", "word", "slides"}:
        return False
    return not re.search(r"(?:解析|讀取|擷取|匯入).{0,6}(?:PDF|Excel|試算表|簡報).*?(?:程式|函式|工具|套件)", requirement, re.I)


def web_outputs(hub, project, kind, work, source):
    return delivery_outputs(hub, project, kind, work, source, None)


def delivery_outputs(hub, project, kind, work, source, requirement):
    """Use evidence for this delivery only, not every unrelated page in the repository."""
    from .workspace import DENIED, allowed_path

    def wanted(name):
        return _web_source(name) or (requirement is not None and reader_target(name, requirement))

    if kind == "task":
        root = Path(hub.task_root(project, work))
        started = hub.task(project, work)["created"]
        tasks = [work]
    else:
        root = Path(hub.goal_root(project, work))
        run = hub._goal_run(source)
        started = run["created"]
        tasks = [r["task_id"] for r in hub.store.all(
            "SELECT task_id FROM goal_phase_runs WHERE project_id=? AND goal_id=? AND plan_version=?",
            (project, work, run["plan_version"]))]
    outputs = set()
    recorded = False
    for task in tasks:
        baseline = None
        for row in hub.store.all("SELECT options,result FROM agent_executions WHERE project_id=? AND task_id=? "
                                 "AND status='SUCCEEDED' ORDER BY created", (project, task)):
            options = json.loads(row["options"])
            if baseline is None and options.get("files_before"):
                baseline = options["files_before"].get("files", {})
            result = json.loads(row["result"] or "{}") or {}
            recorded |= "changed_files" in result or "untracked_files" in result
            for key in ("changed_files", "untracked_files"):
                for name in result.get(key) or []:
                    if not isinstance(name, str) or not wanted(name):
                        continue
                    try:
                        path = allowed_path(root, name)
                        if not path.is_file():
                            continue
                        if baseline and name in baseline:
                            with path.open("rb") as f:
                                if hashlib.file_digest(f, "sha256").hexdigest() == baseline[name]:
                                    continue
                        outputs.add(path.relative_to(root).as_posix())
                    except (BridgeError, OSError):
                        continue
    if not recorded:
        # A manually accepted delivery may have no developer execution or Git snapshot.
        since = datetime.fromisoformat(started).timestamp()
        if kind == "task":
            event = hub.store.one("SELECT created FROM task_events WHERE project_id=? AND task_id=? AND seq=?",
                                  (project, work, source))
            if not event:
                return []
            accepted = event["created"]
        else:
            accepted = run["finished"]
        until = datetime.fromisoformat(accepted).timestamp() if accepted else float("inf")
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in DENIED and not d.startswith(".")
                       and d not in {"coverage", "vendor", "__pycache__"} and not (Path(folder)/d).is_symlink()]
            for name in files:
                if name.lower().endswith(_WEB + READABLE + (".js",)) and not name.startswith("."):
                    rel = (Path(folder)/name).relative_to(root).as_posix()
                    if not wanted(rel):
                        continue
                    try:
                        path = allowed_path(root, rel)
                        if path.is_file() and since <= path.stat().st_mtime <= until:
                            outputs.add(rel)
                    except (BridgeError, OSError):
                        continue
    return sorted(outputs)


def preferences(targets):
    return [_SKILLS[target] for target in targets]


DESIGN = (
    "Preserve the existing brand and the user's constraints. For new designs or redesigns, silently "
    "compare two different compositions anchored in the audience's actual decision. Pick the one that "
    "communicates the subject even without its logo. Let a distinctive detail from the material shape "
    "the hierarchy, imagery and natural copy. Derive one direction from how the audience uses the result, "
    "the other from the material or process. Vary structure, imagery and rhythm. Reject the first "
    "literal genre motif and its stock palette unless requested. Choose a precise point of view, "
    "use original craft, legible type, whitespace and contrast. Keep natural copy factual. "
    "Apply matching guides within permissions. "
    "Do not control an active desktop window. "
)
INSPECTION = (
    "Use a headless renderer in the workspace. Inspect the rendered result at delivery size, "
    "correct visible defects and recheck. Use evidence tags only after actual inspection. Report missing evidence honestly. A build cannot prove visual quality."
)
CHECK = {
    "ui": "Prioritize the primary action. Exercise it in the running interface. Check focus, loading, empty and error states, "
          "readability, clipping and responsive layout. View desktop (>=960px wide) and narrow (<=600px wide) "
          "screenshots. Check keyboard operation, wrapped headings, and mobile instructions. Name the action or field instead of pointing left or right. Report VISUAL_UI: followed by both sizes, the action tested and its observed result.",
    "slides": "Deliver editable slides. Build a narrative with one takeaway per slide. Use evidence-led titles, "
              "vary composition with the argument and keep margins consistent. Render and view every slide. "
              "Specify actual installed Latin and CJK font families, including for numbers. Leave extra width for "
              "font substitution. Keep numbers with their units on one line. Check the final exported pages for "
              "collisions and isolated punctuation. If editable charts are requested, verify native chart parts "
              "and embedded workbook data in the final PPTX. Compare series, labels and units to the source. "
              "Do not rebuild from scratch on a layout error. Adjust the affected text boxes and verify again. "
              "Report VISUAL_SLIDES: N followed by observations, N = slides viewed.",
    "document": "Use headings, captions and breaks to guide reading. For charts choose a scale that preserves "
                "comparisons, label units and verify figures against source data. Render and view every page or "
                "sheet. Check clipping, legibility and print layout. Report VISUAL_DOCUMENT: N followed by "
                "observations, N = pages or sheets viewed.",
}


def guidance(types):
    return DESIGN + INSPECTION + " " + " ".join(CHECK[k] for k in types) if types else ""


def external_inspection(text):
    """Only delegate a preview when explicitly assigned. A second reviewer alone is insufficient."""
    return bool(re.search(
        r"(?<!不)(?<!勿)(?<!無須)(?:只由外部|交由外部|全由外部)(?:驗收|檢查)|"
        r"外部驗收程式會統一檢查實際畫面|external verifier (?:only|alone)|"
        r"do not (?:render|preview)|不要(?:渲染|預覽)", text, re.I))


def brief(targets, request="", *, external=False):
    if not targets:
        return ""
    if external:
        # Never send both a command to render and a command to delegate the same renders.
        text = DESIGN + (
            "Rendering and visual inspection have been assigned externally. Do not launch a browser, "
            "take screenshots, render or preview. Check source, data, accessibility and output structure together without printing entire files. "
            "Report visual inspection pending without evidence tags. ")
        if "slides" in targets:
            text += ("Check native charts and embedded workbook values for editable charts. Allow font fallback "
                     "and keep numbers with units. ")
    else:
        text = guidance(_kinds(targets))
    if external:
        text += ("For self-contained files, write directly, share repeated structures and run permitted "
                 "source checks in the same operation when possible. Avoid unrequested scaffolding. ")
    if "ui" in targets:
        text += (" Keep the main action easy to reach on mobile. Preserve keyboard access, visible focus, "
                 "contrast, readable labels and space for wrapping. "
                 "Build the visual identity into a functional object or gesture. Group required lookups. ")
        if re.search(r"遊戲|游戏|\bgame\b", request, re.I):
            text += (" Make the playfield itself a tactile instrument. The moving piece should interact "
                     "directly with the material. Make each outcome visibly transform the object in place. "
                     "Avoid static scenery with a separate control strip. Keep progress visible.")
        else:
            text += (" Compose for narrow screens independently. Keep the first useful choice in view. "
                     "Make the actual items people compare or edit the visual centerpiece. "
                     "For small option sets, fit the choices and actions together in the first mobile "
                     "viewport where feasible. Recompose large artwork as cropped details beside labels "
                     "on narrow screens. Preserve legibility and touch targets. Size numeric fields to their "
                     "content. Keep short values and units "
                     "on one line, reflow adjacent controls before splitting or clipping a value.")
    if "word" in targets or "sheet" in targets:
        text += (" Use one source of truth across files. Prefer native editable elements. Reopen saved files "
                 "and reconcile figures independently. Where advice is requested, tie it to a specific "
                 "observation and its limits.")
    if "slides" in targets:
        text += (" Open with the specific decision or insight. Use the source material itself as the visual "
                 "anchor. Give each slide a distinct job and a concrete headline, with a coherent type system. "
                 "For a recommendation, stage one original, finely detailed editorial illustration of the proposed "
                 "change in its actual setting. Make the indicator part of the scene or annotate what to observe. "
                 "Show how the decision follows from the evidence without inventing targets. Avoid a generic "
                 "symbol beside bullets or repeating the preceding layout. "
                 "Reconcile every category, time period, value and unit with the supplied series. "
                 "Resolve shorthand from the enumerated data. Never add an unrequested period or blank category. "
                 "Verify saved slide geometry once per revision using the supplied tool where available. Check against "
                 "other text boxes and page bounds, allowing for margins, line spacing and fallback fonts. "
                 "Keep short headlines on one line with room to spare. Put shared units in the axis or caption "
                 "so chart labels stay numeric. Fix collisions by moving or shortening text, then recheck.")
    if "sheet" in targets:
        text += " Separate inputs and results. Use consistent number formats and inspect formulas and print areas."
    if "graphic" in targets or "banner" in targets:
        text += (" Check the visual hierarchy, crop, typography and legibility at actual placement "
                 "size. Count each standalone image as a page.")
    return text


def visual_check(bridge, run, plan, root):
    """Only count evidence tied to the latest successful build of each relevant stage."""
    from .delivery import records

    project, goal = run["project_id"], run["goal_id"]
    request = bridge.store.one("SELECT requirement FROM goals WHERE project_id=? AND id=?", (project, goal))
    targets = {p["id"]: phase_kinds(p) for p in plan["phases"]}
    needed = set(kinds(request["requirement"] if request else "")) | {t for ts in targets.values() for t in ts}
    if not needed:
        return []
    rows = bridge.store.all(
        "SELECT p.phase_id,e.id,e.role,json_extract(e.result,'$.invocation.resources.visual_views') AS views,"
        "json_extract(e.result,'$.untracked_files') AS added,json_extract(e.result,'$.changed_files') AS changed,"
        "json_extract(e.result,'$.delivery.files') AS products,"
        "json_extract(e.result,'$.report.summary') AS summary FROM goal_phase_runs p JOIN agent_executions e "
        "ON e.project_id=p.project_id AND e.task_id=p.task_id WHERE p.goal_run_id=? AND e.status='SUCCEEDED' "
        "AND e.role IN ('RD','SD/RD','REVIEW','QA') ORDER BY e.created,e.rowid", (run["id"],))
    checks = []
    for kind in sorted(needed):
        phases = [phase for phase, ts in targets.items() if kind in ts]
        for phase in phases or [None]:
            current = []
            for row in rows:
                if phase and row["phase_id"] != phase:
                    continue
                if row["role"] in ("RD", "SD/RD"):
                    current.clear()
                current.append(row)
            files = set()
            if kind != "ui":
                for row in current:
                    for key in ("added", "changed", "products"):
                        files.update(json.loads(dict(row).get(key) or "[]"))
                if not files and len(phases) <= 1 and kind == "slides":
                    files.update(records(bridge, project, goal))
            phase_data = next((p for p in plan["phases"] if p["id"] == phase), {})
            scope = " ".join([request["requirement"] if request else "", phase_data.get("scope", ""),
                              *(a.get("statement", "") for a in phase_data.get("acceptance", []) if isinstance(a, dict))])
            proof = []
            for row in current:
                count = inspected(kind, row["summary"] or "", row["views"], files, root, scope)
                if count:
                    proof.append({"execution": row["id"], "views": row["views"], "reported": count})
            checks.append({"kind": kind, "phase": phase, "evidence": proof})
    return checks


def inspected(kind, text, views, files, root, scope=""):
    """A report needs independent view events. Never use one set for several deliverables."""
    if type(views) is not int or views <= 0:
        return 0
    matches = list(re.finditer(r"VISUAL_(UI|SLIDES|DOCUMENT):[ \t]*([^\n]+)", text))
    counts = {}
    for item in matches:
        label, notes = item[1].lower(), item[2].strip()
        if label in counts or re.search(r"not (?:tested|viewed|verified)|unverified|未(?:檢視|驗證|測試)", notes, re.I):
            return 0
        if label == "ui":
            size = r"(\d{3,4})\s*[×x]\s*\d{3,4}"
            widths = [int(w) for w in re.findall(size, notes)]
            if not widths or min(widths) > 600 or max(widths) < 960:
                return 0
            notes = re.sub(size, "", notes)
            counts[label] = 2
        else:
            number = re.match(r"([1-9]\d{0,8})\s+(.+)", notes)
            if not number:
                return 0
            counts[label], notes = int(number[1]), number[2]
        if len(notes.strip()) < 8:
            return 0
    if kind not in counts or sum(counts.values()) > views:
        return 0
    if kind == "ui":
        return 2
    extension, pattern = ((".pptx", r"ppt/slides/slide\d+\.xml") if kind == "slides" else
                          (".xlsx", r"xl/worksheets/sheet\d+\.xml"))
    paths = [name for name in files if name.lower().endswith(extension)]
    if not paths:
        return 0 if kind == "slides" else counts[kind]
    try:
        pages = 0
        chart = False
        for path in paths:
            with zipfile.ZipFile(safe_path(root, path)) as package:
                units = {n for n in package.namelist() if re.fullmatch(pattern, n)}
                if not units:
                    return 0
                pages += len(units)
                names = package.namelist()
                if (any(re.fullmatch(r"ppt/charts/chart\d+\.xml", n) for n in names)
                        and any(n.startswith("ppt/embeddings/") and n.lower().endswith(".xlsx") for n in names)):
                    chart = True
        if kind == "slides" and native_chart_requested(scope) and not chart:
            return 0
    except (OSError, ValueError, BridgeError, zipfile.BadZipFile):
        return 0
    return pages if pages == counts[kind] else 0


def native_chart_requested(scope):
    scope = re.sub(r"(?:不用|不要|不需要?|無需)\s*(?:原生|可編輯)|"
                   r"\b(?:without|no|do not (?:use|need)) (?:an? )?(?:editable|native)\b", "", scope, flags=re.I)
    return bool(re.search(r"(?:原生|可編輯)[^。；\n]{0,30}(?:圖表|長條圖|折線圖|圓餅圖)|"
                          r"\b(?:editable|native) (?:bar |line |pie )?charts?\b", scope, re.I))
