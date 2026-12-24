"""Give an existing local reviewer the current draft, without opening desktop apps."""
import os
import shutil
import tempfile
from pathlib import Path

from ..core import delivery
from ..core.visual_delivery import external_inspection
from ..core.workspace import allowed_path
from ..infra.errors import AgentCancelled, BridgeError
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


def pages(root, workspace, name, count, cancelled):
    """Fail open to the regular reader on tool or media errors. Never attach a partial set."""
    if not name.lower().endswith(".pptx") or not 1 <= count <= 12:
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
            source, pdf = folder / "draft.pptx", folder / "draft.pdf"
            shutil.copyfile(deck, source)
            reader_export.validate(source)
            reader_export.convert("LibreOffice", office, source, pdf, cancelled)
            if not pdf.is_file() or pdf.stat().st_size > reader_export.LIMIT:
                return []
            run_process([raster, "-scale-to", "960", "-l", str(count + 1), "-png",
                         "draft.pdf", "page"], folder, "", 12, cancelled)
            files = sorted(folder.glob("page-*.png"), key=lambda f: int(f.stem[5:]))
            if len(files) != count or sum(f.stat().st_size for f in files) > 8_000_000:
                return []
            if allowed_path(workspace, name).read_bytes() != source.read_bytes():
                return []
            images = [p.read_bytes() for p in files]
            return images if all(data.startswith(b"\x89PNG\r\n\x1a\n") for data in images) else []
    except AgentCancelled:
        raise
    except (reader_export.RenderError, BridgeError, OSError, ValueError):
        return []


def review(bridge, project, task, root, workspace, content, cancelled):
    decks = content.get("slide_objects_by_page", {})
    if len(decks) != 1 or external_inspection(content["task"]["requirement"]):
        return []
    phase = bridge._phase_run_of_task(project, task)
    if phase:
        if not delivery.enabled(bridge, project, phase["goal_id"]):
            return []
    elif not delivery.task_enabled(bridge, project, task):
        return []
    name, slides = next(iter(decks.items()))
    return pages(root, workspace, name, len(slides), cancelled)
