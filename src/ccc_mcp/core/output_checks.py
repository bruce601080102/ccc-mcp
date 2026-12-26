"""Local checks for explicitly requested deliverables. Never execute a generated build script."""
import os
import re
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from ..infra.errors import BridgeError
from ..infra.security import safe_path

_OFFICE = {"pptx": "ppt/presentation.xml", "docx": "word/document.xml", "xlsx": "xl/workbook.xml"}
_EXT = r"(?:pptx|docx|xlsx|pdf|html?|svg|drawio|odp|odt|ods)"
_PART = r"[A-Za-z0-9_-]+(?:[.][A-Za-z0-9_-]+)*"
_FILE = re.compile(
    rf"(?<![A-Za-z0-9_./\\-])((?:{_PART}/)*{_PART}[.]{_EXT})(?![A-Za-z0-9_/-]|[.]\w)", re.I)
_QUOTED = re.compile(rf"[`「『\"]([\w][\w ./-]*[.]{_EXT})[`」』\"]", re.I)
_ACTION = re.compile(
    r"交付|製作|制作|設計(?!稿|師|圖檔|規範|文件|說明)|设计(?!稿|师|图档|规范|文件|说明)|輸出|產生|建立|新增|生成|匯出|"
    r"做\s*(?:一|個|个|份|張|张|套|出|成|[\d一二三四五六七八九十百兩两]+\s*[頁页份張张個个套])|"
    r"deliver|create|build|produce|export|write|save|\bdesign\b(?! (?:spec|guide|file|doc))", re.I)
_SOURCE = re.compile(
    rf"(?:新增|建立|交付|產生|生成|輸出|\b(?:create|write|add|deliver|generate)\b)\s*[`「『\"]?"
    rf"((?:{_PART}/)*{_PART}[.](?:py|go|js|mjs|jsx|ts|tsx|java|cs|rs|rb|php|swift|kt|c|cpp|h|sh))"
    r"(?![A-Za-z0-9_/-]|[.]\w)", re.I)
_INPUT = re.compile(r"不要|不得|不需|勿|參考|讀取|範例|範本|來源|模板|例如|\b(?:read|input|example|template|from|not)\b", re.I)


def outputs(text, *, declared=False):
    names = []
    for clause in re.split(r"[。；;，,\n]", text):
        if _INPUT.search(clause) or not (declared or _ACTION.search(clause)):
            continue
        matches = _QUOTED.findall(clause) + _FILE.findall(_QUOTED.sub(" ", clause))
        for name in matches:
            if name not in names and ".." not in Path(name).parts:
                names.append(name)
    return names


def problem(root, name):
    try:
        path = safe_path(root, name)
        if not path.is_file() or path.resolve() != Path(root).resolve() / name or not path.stat().st_size:
            return "missing or empty"
        kind = path.suffix.lower()[1:]
        if kind in _OFFICE:
            with ZipFile(path) as archive:
                member = _OFFICE[kind]
                with archive.open(member) as source:
                    parser = ElementTree.iterparse(source, events=("start", "end"))
                    first = next(parser)[1].tag
                    for event, element in parser:
                        if event == "end":
                            element.clear()
                if first.split("}")[-1] != Path(member).stem:
                    return "invalid document root"
                if kind == "pptx" and not any(re.fullmatch(r"ppt/slides/slide\d+\.xml", n)
                                              for n in archive.namelist()):
                    return "no slides"
        elif kind in ("html", "htm", "pdf"):
            with path.open("rb") as stream:
                prefix = stream.read(8192)
            if kind == "pdf" and not prefix.startswith(b"%PDF-"):
                return "invalid PDF header"
            if kind != "pdf" and not re.search(rb"<(?:!doctype|[a-z][a-z0-9-]*)[\s>]", prefix, re.I):
                return "no HTML markup"
    except (OSError, ValueError, LookupError, BridgeError, KeyError, BadZipFile, RuntimeError, ElementTree.ParseError):
        return "unreadable or malformed"
    return None


def expected(bridge, project, task, *, include_sources=False):
    phase = bridge._phase_run_of_task(project, task)
    if phase:
        goal, _, spec, plan = bridge._bound_phase(phase)
        declared = "\n".join(spec.get("outputs", []))
        names = outputs(declared, declared=True)
        request = declared
        if not phase.get("synthetic") and len(plan["phases"]) == 1:
            request = goal["requirement"]
            if not names:
                names = outputs(request)
    else:
        request = bridge.task(project, task)["requirement"]
        names = outputs(request)
    if include_sources:
        # Explicitly required code must exist, but existence cannot replace running code tests.
        for clause in re.split(r"[。；;，,\n]", request):
            if not _INPUT.search(clause):
                names.extend(_SOURCE.findall(clause))
    folder = bridge.repository_path(project, "task", task)
    return list(dict.fromkeys(name.removeprefix(folder + "/") for name in names))


def inspect_outputs(root, paths):
    return [f"{name} ({why})" for name in paths if (why := problem(root, name))]


def delivered_documents(changed, requirement):
    """Unnamed document deliveries only. Never let a sample file exempt code from its tests."""
    from .visual_delivery import formats, reader_target

    if not changed or _SOURCE.search(requirement) or _FILE.search(requirement) or _QUOTED.search(requirement):
        return []
    # With a measured file delta, a brief may name just the document type.
    kinds = set(formats(requirement, output=True))
    allowed = {".pptx": "slides", ".pdf": "pdf", ".docx": "word", ".xlsx": "sheet"}
    if not kinds or kinds != {allowed.get(Path(name).suffix.lower()) for name in changed}:
        return []
    if not all(reader_target(name, requirement) for name in changed):
        return []
    return changed


def has_python_tests(root):
    for _, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in {"node_modules", "__pycache__"}]
        if any(f.endswith("_test.py") or f.startswith("test") and f.endswith(".py") for f in files):
            return True
    return False


def script_check(root, requirement):
    """A user-named, existing local Python check, with no flags, substitutions or extra arguments."""
    candidates = set()
    for line in re.split(r"[。；;\n]", requirement):
        # A host assignment can be followed by a separate instruction to the agent.
        # Keep negatives in the command clause, including a prohibition after its name.
        if len(re.findall(r"python3?\s+", line, re.I)) == 1:
            line = re.sub(
                r"((?:由|交給)主機(?:來|負責)?(?:跑|執行)\s*python3?\s+[\w/-]+\.py[，,])"
                r"\s*(?:不需要?|不用)自行(?:跑|執行)測試(?=\s*[,，、！!]|\s*$)", r"\1", line, flags=re.I)
        if re.search(r"不要|不得|禁止|勿|不執行|不需|不用|避免|\b(?:not|never|avoid|skip)\b", line, re.I):
            continue
        for match in re.finditer(
            r"(?<![A-Za-z0-9_./-])python3?\s+((?:[\w-]+/)*(?:[\w-]+[_-])?(?:checks?|tests?|verify|validate)(?:[_-][\w-]+)?\.py)"
            r"(?=\s*(?:[。，,！!、`]|$|\.$))", line, re.I
        ):
            name = match[1]
            if name.startswith("-"):
                continue
            path = Path(root) / name
            if path.is_file() and path.resolve() == Path(root).resolve() / name:
                candidates.add(name)
    return ["python", candidates.pop()] if len(candidates) == 1 else None


def assertion_failure(result):
    """Return diagnostic lines for a real failing assertion, never for incomplete or setup runs."""
    from .goal_repair import failure_signature

    if (result.get("passed") is not False or not result.get("executed_by_host")
            or any(result.get(k) for k in ("timed_out", "runtime_blocked", "interrupted",
                                           "no_tests_collected", "failed_before_time_limit"))
            or (result.get("dependencies") or {}).get("installed") is False):
        return None
    out, err = result.get("stdout") or "", result.get("stderr") or ""
    if not re.search(r"^(?:E\s+assert |AssertionError(?:$|:)|--- FAIL: |FAIL +\S+\.test\.)", out + "\n" + err, re.M):
        return None
    return "\n".join(failure_signature(out, err)[2])
