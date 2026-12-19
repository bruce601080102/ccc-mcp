"""A single producer with a conditional review, only for bounded automatic work."""

import re

from .flows import change_signals
from .visual_delivery import formats

_SOURCE = re.compile(r"(?<![\w./-])([A-Za-z0-9_./-]+\.(?:py|go|rs|ts|js|java|cs|rb|php|cpp|c|kt))(?![a-z])", re.I)
_RISK = re.compile(
    r"刪除|清空|部署|發[佈布]|跨檔|跨模組|並行|共用介面|相容性變更|連線|付款|敏感|憑證|金鑰|獨立審查|需要審查|"
    r"\b(?:api|deploy|publish|async|concurren\w*|credentials?|delete|remove|shell|network|"
    r"security|review|crypto|production|migration|subprocess|dependencies|billing|jwt|password)\b", re.I)


def candidate(flow, text, acceptance, settings):
    """Keep the normal team unless the person names a specific unit and a narrow edit."""
    if (flow["selected_by"] != "auto" or flow["id"] not in ("classic", "standard")
            or settings["workflow"] != flow["id"] or not flow["builtin"]
            or settings["review_gate"]["ar_strictness"] != "normal"):
        return flow
    command = settings.get("test_command")
    if not command or any(arg in ("-c", "-e", "--help", "--version") for arg in command):
        return flow
    if not isinstance(acceptance, list) or not all(isinstance(item, str) for item in acceptance):
        return flow
    scope = "\n".join([text, *acceptance])
    if (any(change_signals(scope)) or _RISK.search(scope) or formats(scope)
            or not re.search(r"只(?:修改|改動?|動)|僅(?:修改|改動?)|\bonly (?:edit|modify|change|touch)\b", text, re.I)
            or not re.search(r"函式|函數|方法|\b(?:function|method)\b|[a-z_]\w*\([^()]*\)", text, re.I)):
        return flow
    sources = set(_SOURCE.findall(scope)) - set(command)
    if not set(_SOURCE.findall(text)) & sources:
        return flow
    if len(sources) != 1 or re.search(r"\.(?:json|sh|ya?ml|toml|sql|env|xml)\b", scope, re.I):
        return flow
    path = sources.pop().removeprefix("./")
    if path.startswith("/") or ".." in path.split("/") or re.search(r"(?:^|/)(?:tests?/|test_)|_test\.", path):
        return flow
    return {**flow, "legacy": False, "focused_file": path, "focused_test": command,
            "steps": [s for s in flow["steps"] if s["role"] in ("RD", "SD/RD", "REVIEW")],
            "reason": f"Single function in {path}. Run host tests and request review if scope or evidence changes."}


def verified(flow, result, evidence):
    """A successful process alone does not prove the requested work was checked."""
    report = result.get("report") or {}
    paths = set(result.get("changed_files", [])) | set(result.get("untracked_files", []))
    paths.update(result.get("line_ending_only_files", []))
    output = (evidence.get("stdout") or "") + "\n" + (evidence.get("stderr") or "")
    return bool(
        paths == {flow["focused_file"]} and report.get("summary", "").strip() and not report.get("simulated")
        and result.get("comment_check", {}).get("ok", True)
        and not report.get("needs_revision") and not report.get("findings") and not report.get("risks")
        and evidence.get("command") == flow["focused_test"] and evidence.get("executed_by_host")
        and evidence.get("passed") and not evidence.get("no_tests_collected")
        and not re.search(r"\b[1-9]\d* (?:failed|errors?|skipped|xfailed|deselected|pending)\b|"
                          r"\b(?:skipped|failures|errors|failed|pending|fail)\s*[:=]?\s*[1-9]|"
                          r"^\s*(?:FAIL(?:ED)?|--- (?:FAIL|SKIP))\b", output, re.I | re.M)
        and not evidence.get("interrupted") and not evidence.get("runtime_blocked")
        and re.search(r"\b[1-9]\d*\s+(?:(?:tests?|checks?)\s+)?passed\b|\bRan [1-9]\d* tests?\b|"
                      r"\bok\s+\S+\s+\d+\.\d+s\b", output, re.I)
    )


def current_source(package, root, tracked):
    """Supply one short, explicitly named source to patch-capable Codex, only in memory."""
    from ..infra.errors import BridgeError
    from ..infra.security import credential_findings, redact, safe_path

    name = package.get("focused_file")
    if (not name or package.get("target_agent") != "codex" or package.get("token_budget") is not None
            or package.get("read_only") or package.get("mcp_servers") or name not in tracked
            or any(part.startswith(".") for part in name.split("/"))
            or re.search(r"secret|passwd|password|credential|token|private.?key", name, re.I)):
        return None
    blob = tracked[name]
    if not blob or len(blob) > 4096 or b"\0" in blob:
        return None
    try:
        text = blob.decode("utf-8")
        path = safe_path(root, name)
        if not path.is_file() or path.stat().st_size != len(blob) or path.read_bytes() != blob:
            return None
    except (BridgeError, UnicodeError, OSError):
        return None
    if redact(text) != text or credential_findings(text):
        return None
    return text
