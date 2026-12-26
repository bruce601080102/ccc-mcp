"""Give an existing local reviewer the current draft, without opening desktop apps."""
import hashlib
import io
import json
import os
import shutil
import tempfile
from pathlib import Path

from ..core import delivery
from ..core.visual_delivery import delivery_outputs, external_inspection
from ..core.workspace import allowed_path
from ..infra.errors import AgentCancelled, AgentTimeout, BridgeError
from . import reader_export
from .agents.base import run_process


def _tool(name, root, workspace):
    # No PATH entry relative to the project, including a Windows current-directory match.
    for part in os.get_exec_path():
        if not os.path.isabs(part):
            continue
        path = shutil.which(str(Path(part) / name))
        if path and not any(Path(path).resolve().is_relative_to(folder.resolve()) for folder in (root, workspace)):
            return path
    return None


def pages(root, workspace, name, count, cancelled, *, retry_timeout=False):
    """Fail open to the regular reader on tool or media errors. Never attach a partial set."""
    # A Word document's page count depends on the renderer. Request one extra
    # page to detect truncation, never submit a prefix as a complete review.
    word = name.lower().endswith(".docx") and count is None
    if not word and (not name.lower().endswith(".pptx") or count is None or not 1 <= count <= 12):
        return []
    try:
        deck = allowed_path(workspace, name)
        if not deck.is_file() or deck.stat().st_size > 40_000_000:
            return []
        office = _tool("soffice", root, workspace) or _tool("libreoffice", root, workspace)
        raster = _tool("pdftoppm", root, workspace)
        if not office or not raster:
            return []
        with tempfile.TemporaryDirectory(prefix="ccc-proof-") as tmp:
            folder = Path(tmp).resolve()
            source, pdf = folder / ("draft.docx" if word else "draft.pptx"), folder / "draft.pdf"
            shutil.copyfile(deck, source)
            reader_export.validate(source)
            reader_export.convert("LibreOffice", office, source, pdf, cancelled)
            if not pdf.is_file() or pdf.stat().st_size > reader_export.LIMIT:
                return []
            run_process([raster, "-scale-to", "1240" if word else "960", "-l", str(13 if word else count + 1), "-png",
                         "draft.pdf", "page"], folder, "", 12, cancelled)
            files = sorted(folder.glob("page-*.png"), key=lambda f: int(f.stem[5:]))
            expected = len(files) if word else count
            if not 1 <= expected <= 12 or [int(f.stem[5:]) for f in files] != list(range(1, expected + 1)):
                return []
            if sum(f.stat().st_size for f in files) > 8_000_000:
                return []
            if allowed_path(workspace, name).read_bytes() != source.read_bytes():
                return []
            images = [p.read_bytes() for p in files]
            return images if all(data.startswith(b"\x89PNG\r\n\x1a\n") for data in images) else []
    except AgentCancelled:
        raise
    except AgentTimeout:
        # A busy machine may miss the headless conversion window. Never
        # reuse a partial file, retry a bad document or relaunch desktop apps.
        if retry_timeout:
            if cancelled():
                raise AgentCancelled("Preview cancelled")
            return pages(root, workspace, name, count, cancelled)
        return []
    except (reader_export.RenderError, BridgeError, OSError, ValueError):
        return []


def review(bridge, project, task, root, workspace, content, cancelled):
    decks = content.get("slide_objects_by_page", {})
    word = not decks and content.get("visual_formats") == ["word"]
    requirement = (content.get("task") or {}).get("requirement", "")
    if (not word and len(decks) != 1) or external_inspection(requirement):
        return []
    phase = bridge._phase_run_of_task(project, task)
    if phase:
        if word or not delivery.enabled(bridge, project, phase["goal_id"]):
            return []
    elif not delivery.task_enabled(bridge, project, task):
        return []
    if word:
        names = [name for name in delivery_outputs(bridge, project, "task", task, None, requirement)
                 if name.lower().endswith(".docx")]
        if len(names) != 1:
            return []
        return pages(root, workspace, names[0], None, cancelled)
    name, slides = next(iter(decks.items()))
    return pages(root, workspace, name, len(slides), cancelled, retry_timeout=not phase)


def _visible_detail(data):
    """Share of a small projected page with strong local contrast, per thousand. Optional hint only."""
    try:
        from PIL import Image, ImageChops, ImageFilter
    except (ImportError, OSError):
        return None
    try:
        with Image.open(io.BytesIO(data), formats=["PNG"]) as source:
            if max(source.size) > 960:
                return None
            grey = source.convert("L")
            grey.thumbnail((384, 384), Image.Resampling.BICUBIC)
            blurred = grey.filter(ImageFilter.GaussianBlur(5))
            histogram = ImageChops.difference(grey, blurred).histogram()
            return round(1000 * sum(histogram[45:]) / sum(histogram))
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _detail_changes(before, after):
    if not before or len(before) != len(after):
        return []
    # Ignore modest contrast adjustments and very sparse pages. A simpler image
    # can be an improvement, so these are inspection locations, never a verdict.
    return [(i, old, new) for i, (old, new) in enumerate(zip(before, after), 1)
            if isinstance(old, int) and isinstance(new, int) and old - new >= 40 and new <= .6 * old]


def revision_evidence(store, project, task, name, images, resources):
    """Record only digests. Never treat an unchanged render as proof about source data."""
    current = {"file": hashlib.sha256(name.encode()).hexdigest(),
               "pages": [hashlib.sha256(image).hexdigest() for image in images]}
    detail = [_visible_detail(image) for image in images]
    if any(value is not None for value in detail):
        current["contrast_per_mille"] = detail
    resources["slide_proof"] = current
    row = store.one(
        "SELECT json_extract(e.result,'$.invocation.resources.slide_proof') AS proof "
        "FROM agent_executions e JOIN task_flows f ON f.project_id=e.project_id AND f.task_id=e.task_id "
        "WHERE e.project_id=? AND e.task_id=? AND e.created>=f.created AND e.role='REVIEW' "
        "AND e.adapter='real' AND e.status='SUCCEEDED' AND e.role_ref IS NULL "
        "AND NOT coalesce(json_extract(e.result,'$.report.simulated'),0) ORDER BY e.rowid DESC LIMIT 1",
        (project, task))
    if not row or not row["proof"]:
        return ""
    previous = json.loads(row["proof"])
    if not isinstance(previous, dict) or previous.get("file") != current["file"] or not isinstance(previous.get("pages"), list):
        return ""
    before = previous["pages"]
    if len(before) != len(images):
        change = f"page count changed from {len(before)} to {len(images)}"
    else:
        changed = [i for i, pair in enumerate(zip(before, current["pages"]), 1) if pair[0] != pair[1]]
        change = f"render bytes changed at positions {changed}" if changed else "all page renders are identical"
        if losses := _detail_changes(previous.get("contrast_per_mille"), detail):
            change += (f". Strong local contrast fell sharply [page, previous, current] per thousand "
                       f"projected pixels: {losses}. Verify thin details are still distinguishable")
    return (
        f"\nCompared to the last reviewed draft, {change}. Check the requested correction and preservation "
        "of facts, visual distinctions and readability on affected pages. For a repaired illustration, "
        "try to solve its visual task at normal size without the caption. If the revision obscured "
        "the answer, report the regression against that same item and explain what remains unseen. "
        "Rendering differences alone "
        "are not defects. An unchanged picture cannot establish that source data is unchanged.")


def correction_pages(bridge, project, task, root, workspace, content, cancelled):
    """Only return renders identical to the just-rejected draft of this local task."""
    if (not content.get("author_request_last") or content.get("visual_formats") != ["slides"]
            or external_inspection(content["task"]["requirement"])):
        return []
    row = bridge.store.one(
        "SELECT json_extract(e.result,'$.invocation.resources.slide_proof') AS proof, "
        "json_extract(e.package,'$.content.slide_objects_by_page') AS decks "
        "FROM agent_executions e JOIN task_flows f ON f.project_id=e.project_id AND f.task_id=e.task_id "
        "JOIN flow_gate_results g ON g.source_execution_id=e.id AND g.project_id=e.project_id AND g.task_id=e.task_id "
        "WHERE e.project_id=? AND e.task_id=? AND e.created>=f.created AND e.role='REVIEW' "
        "AND e.adapter='real' AND e.status='SUCCEEDED' AND e.role_ref IS NULL "
        "AND NOT coalesce(json_extract(e.result,'$.report.simulated'),0) "
        "AND g.verdict='NEEDS_REVISION' AND e.rowid=(SELECT MAX(a.rowid) FROM agent_executions a "
        "WHERE a.project_id=e.project_id AND a.task_id=e.task_id AND a.status='SUCCEEDED')",
        (project, task))
    if not row or not row["proof"] or not row["decks"]:
        return []
    proof, decks = json.loads(row["proof"]), json.loads(row["decks"])
    if not isinstance(decks, dict) or len(decks) != 1 or not isinstance(proof, dict):
        return []
    name = next(iter(decks))
    if proof.get("file") != hashlib.sha256(name.encode()).hexdigest() or not isinstance(decks[name], dict):
        return []
    images = review(bridge, project, task, root, workspace, {**content, "slide_objects_by_page": decks}, cancelled)
    return images if [hashlib.sha256(image).hexdigest() for image in images] == proof.get("pages") else []
