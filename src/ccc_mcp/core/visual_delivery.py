"""Presentation quality belongs to the deliverable, regardless of who produced it."""
import json
import re
import zipfile

from ..infra.errors import BridgeError
from ..infra.security import safe_path

TYPES = {
    "ui": r"(?<![a-z])(?:uiux|ui(?:\s*/\s*ux)?|ux|landing page|dashboard|webpage|website|user interface)(?![a-z])|介面|首頁|網頁|儀表板|操作畫面",
    "slides": r"(?<![a-z])(?:pptx?|powerpoint|slide deck|slides|presentation)(?![a-z])|簡報|投影片",
    "document": r"(?<![a-z])(?:docx|pdf|xlsx|excel|spreadsheet|infographic|poster)(?![a-z])|圖表|海報|試算表|文件排版|視覺設計",
}
SKILLS = {"ui": ("impeccable", "ui-ux-pro-max", "ui-styling", "design-system"),
          "slides": ("presentations", "ppt-master", "slides"),
          "document": ("documents", "spreadsheets", "pdf", "design")}
DESIGN = (
    "Design for this audience and existing brand. Use purposeful hierarchy, typography, spacing and "
    "natural copy. Avoid generic AI templates, filler, decorative gradients and repeated card grids. "
    "Use relevant installed skills and permitted tools. Inspect the rendered result, fix visible faults. "
    "Never infer visual quality from a build. If unavailable, report what is unverified."
)
CHECK = {
    "ui": "Exercise the main interaction, check focus, readability, clipping and responsive layout. "
          "View desktop (>=960px wide) and narrow (<=600px wide) screenshots. Report VISUAL_UI: followed by both sizes and what you tested.",
    "slides": "Deliver editable slides. Render and view every slide. Check legibility, narrative, overlap, "
              "alignment and figures. Report VISUAL_SLIDES: N followed by observations, N = slides viewed.",
    "document": "Render and view every page or sheet. Check labels, page breaks, typography, numbers and "
                "charts. Report VISUAL_DOCUMENT: N followed by observations, N = pages or sheets viewed.",
}


def kinds(text):
    if not isinstance(text, str):
        return []
    text = re.sub(r"\b(?:pdf|xlsx|pptx?|docx|excel)\s*(?:parser|reader|import|extract|解析|讀取|匯入)\w*", "", text, flags=re.I)
    action = re.search(r"設計|製作|做一|做個|產[出生]|新增|修正|重做|建立|排版|改[善版]|優化|美化|調整|呈現|顯示|"
                       r"\b(?:create|build|design|redesign|improve|style|make|draft|layout|polish|render)\b", text, re.I)
    return [key for key, regex in TYPES.items() if re.search(regex, text, re.I) and (
        action or re.search(r"UI\s*/?\s*UX|簡報製作|\.pptx\b|文件排版|視覺設計", text, re.I))]


def phase_kinds(phase):
    data = phase if isinstance(phase, dict) else vars(phase)
    text = " ".join((data.get("title", ""), data.get("scope", ""), *data.get("outputs", [])))
    return kinds(text) or kinds("Create " + " ".join(data.get("outputs", [])))


def guidance(types):
    return DESIGN + " " + " ".join(CHECK[k] for k in types) if types else ""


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
        "json_extract(e.result,'$.report.summary') AS summary FROM goal_phase_runs p JOIN agent_executions e "
        "ON e.project_id=p.project_id AND e.task_id=p.task_id WHERE p.goal_run_id=? AND e.status='SUCCEEDED' "
        "AND e.role IN ('RD','SD/RD','REVIEW','QA') ORDER BY e.created,e.rowid", (run["id"],))
    checks = []
    for kind in sorted(needed):
        relevant = {phase for phase, ts in targets.items() if kind in ts}
        proof = []
        for row in rows:
            if relevant and row["phase_id"] not in relevant:
                continue
            if row["role"] in ("RD", "SD/RD"):
                proof.clear()
            text = row["summary"] or ""
            pattern = r": *()(.+)" if kind == "ui" else r": *(\d{1,4}) +(.+)"
            match = re.search(r"VISUAL_" + kind.upper() + pattern, text)
            if not match or len(match[2].strip()) < 8:
                continue
            count = 2 if kind == "ui" else int(match[1] or 0)
            views = row["views"] or 0
            if not isinstance(views, int) or not 0 < count <= views:
                continue
            if kind == "ui":
                widths = [int(w) for w in re.findall(r"(\d{3,4})\s*[×x]\s*\d{3,4}", match[0])]
                notes = re.sub(r"\d{3,4}\s*[×x]\s*\d{3,4}", "", match[2])
                if not widths or min(widths) > 600 or max(widths) < 960 or len(notes.strip()) < 8:
                    continue
            if kind == "slides":
                files = set(records(bridge, project, goal))
                for entry in rows:
                    for key in ("added", "changed"):
                        files.update(json.loads(entry[key] or "[]"))
                decks = [p for p in files if p.lower().endswith(".pptx")]
                try:
                    pages = 0
                    for name in decks:
                        with zipfile.ZipFile(safe_path(root, name)) as deck:
                            pages += sum(bool(re.fullmatch(r"ppt/slides/slide\d+\.xml", n)) for n in deck.namelist())
                    if not pages or count != pages:
                        continue
                except (OSError, ValueError, BridgeError, zipfile.BadZipFile):
                    continue
            proof.append({"execution": row["id"], "views": views, "reported": count})
        checks.append({"kind": kind, "evidence": proof})
    return checks
