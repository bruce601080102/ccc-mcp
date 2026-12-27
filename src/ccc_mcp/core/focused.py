"""A single producer with a conditional review, only for bounded automatic work."""

import re

from .flows import change_signals, flow_definition
from .visual_delivery import formats

_SOURCE = re.compile(r"(?<![\w./-])([A-Za-z0-9_./-]+\.(?:py|go|rs|ts|js|java|cs|rb|php|cpp|c|kt))(?![a-z])", re.I)
_RISK = re.compile(
    r"刪除|清空|部署|發[佈布]|跨檔|跨模組|並行|共用介面|相容性變更|連線|付款|敏感|憑證|金鑰|獨立審查|需要審查|"
    r"\b(?:api|deploy|publish|async|concurren\w*|credentials?|delete|remove|shell|network|"
    r"security|review|crypto|production|migration|subprocess|dependencies|billing|jwt|password)\b", re.I)


def _shared_builder(flow, scope, command, settings):
    """Combine design and implementation only for a bounded, compatible code edit.

    Keep a separate analyst, host test and independent reviewer. A different
    runtime for either job, or a new contract, needs the selected design step.
    """
    if flow["id"] != "standard" or len(scope) > 1500:
        return None
    if not re.search(r"(?:保留|沿用|維持|保持).{0,12}(?:介面|界面|簽名|格式|相容)|"
                     r"\b(?:keep|preserve|retain)\b.{0,28}\b(?:signatures?|interfaces?|formats?|compatibility)\b", scope, re.I):
        return None
    if (not re.search(r"修正|修好|改善|修改|調整|修復|\b(?:fix|modify|update|improve)\b", scope, re.I)
            or re.search(r"獨立設計|分開設計|架構|重構|遷移|權限|\b(?:architect\w*|refactor\w*|separate design)\b", scope, re.I)):
        return None
    names = {s.removeprefix("./") for s in _SOURCE.findall(scope)} - set(command)
    if not 2 <= len(names) <= 3 or any(n.startswith(("/", ".")) or ".." in n.split("/") for n in names):
        return None
    roles = settings["roles"]
    builder = roles.get("SD/RD")
    if not builder or builder.get("provider") != "claude" or not builder.get("model"):
        return None
    if any(builder != roles.get(r) for r in ("SD", "RD")):
        return None
    combined = flow_definition("classic")
    for step in combined["steps"]:
        step["runtime"] = roles[step["role"]]
    return {**flow, **combined, "legacy": False,
            "reason": "The same AI can design and make this change. A separate reviewer will check it."}


def _local_signature(root, text, command):
    """Disambiguate a declaration from an outbound action only for a shared builder.

    Check exact parameter names from a named source. Never run project code.
    Keep every other risk signal and do not enable the single-role fast path.
    """
    import ast
    from pathlib import Path

    from ..infra.errors import BridgeError
    from .code_brief import references
    from .workspace import allowed_path

    match = re.search(r"\b(publish|deploy)\(([a-zA-Z_]\w*(?:, *[a-zA-Z_]\w*)*)\)", text)
    if not match or re.search(
            r"發布|發佈|部署|上傳|發行|上線|執行|呼叫|推送|對外|遠端|"
            r"\b(?:upload|release|push|run (?:the )?(?:deploy|publish)|execute|call|invoke|remote|registry|prod)\b",
            text, re.I):
        return False
    if _RISK.search(text[:match.start()] + " " + text[match.end(1):]) or not references(root, text):
        return False
    expected = [arg.strip() for arg in match[2].split(",")]
    for name in set(_SOURCE.findall(text)) - set(command):
        if not name.endswith(".py"):
            continue
        try:
            with allowed_path(Path(root), name).open("rb") as source:
                raw = source.read(8193)
            if len(raw) > 8192:
                return False
            for node in ast.parse(raw.decode("utf-8-sig")).body:
                if isinstance(node, ast.FunctionDef) and node.name == match[1]:
                    args = node.args
                    return (not (args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg)
                            and [arg.arg for arg in args.args] == expected)
        except (BridgeError, OSError, ValueError, SyntaxError, RecursionError):
            return False
    return False


def candidate(flow, text, acceptance, settings, *, root=None):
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
    if any(change_signals(scope)) or formats(scope):
        return flow
    combined = _shared_builder(flow, scope, command, settings)
    if _RISK.search(scope):
        if not (combined and root and not acceptance and _local_signature(root, text, command)):
            return flow
    if combined:
        return combined
    if (not re.search(r"只(?:修改|改動?|動)|僅(?:修改|改動?)|\bonly (?:edit|modify|change|touch)\b", text, re.I)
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
