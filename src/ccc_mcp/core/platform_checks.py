"""Recognise a check that requires another OS, never an observed failure there."""
import platform
import re

_SYSTEMS = {"windows": "Windows", "win32": "Windows", "macos": "Darwin", "darwin": "Darwin", "linux": "Linux"}
_TARGET = re.compile(r"(?<![a-z])(windows|win32|macos|darwin|linux)(?![a-z])", re.I)
_ONLY_CHECK = re.compile(
    r"(?:(?:not (?:yet )?(?:tested|verified|run)|untested|unverified|(?:please )?(?:test|verify)) "
    r"(?:on |under )?(?:a )?(?:real |native )?OS(?: machine)?|"
    r"(?:native |real )?OS(?: (?:tests?|verification))? (?:not (?:yet )?(?:run|tested|verified)|unavailable)|"
    r"(?:請|仍需|需|尚需|尚未|未|無法|還沒)?(?:在|於|到)?(?:實際|真實|原生)?OS(?:上)?(?:實機|環境|機器)?(?:上)?"
    r"(?:仍需|尚未|未|無法|還沒|需要|進行|尚待)*(?:實測|測試|驗證|執行測試)(?:過)?|"
    r"(?:缺少|沒有|無法取得|尚無)(?:可用的|真實的)?OS(?:實機|環境|測試環境))", re.I)


def foreign_check(text):
    claim = re.sub(r"^(?:\s*\[[^\]]{1,18}\])+\s*", "", str(text or ""))
    claim = claim.split(" | evidence:", 1)[0].strip(" .。")
    targets = _TARGET.findall(claim)
    if len(targets) != 1 or _SYSTEMS[targets[0].lower()] == platform.system():
        return False
    normalized = _TARGET.sub("OS", claim)
    if re.search(r"[\u3400-\u9fff]", normalized):
        normalized = re.sub(r"\s+", "", normalized)
    return bool(_ONLY_CHECK.fullmatch(normalized))


def unavailable_target(test):
    """A missing native runner blocks verification. It is never a passing test."""
    if not test or test.get("passed") is not False:
        return False
    error = "\n".join(str(test.get(k) or "") for k in ("stderr", "reason"))[-8000:]
    if platform.system() != "Windows" and re.search(
        r"(?:No module named ['\"](?:winreg|msvcrt)['\"]|"
        r"(?:No such file or directory: |command not found: )['\"]?(?:cmd|powershell)\.exe\b|"
        r"(?:cmd|powershell)\.exe: (?:command )?not found)", error, re.I
    ):
        return True
    match = re.search(r"(?im)^\s*(?:error: )?(?:this (?:test|command) requires |only supported on )"
                      r"(Windows|macOS|Linux)(?: only)?[.!]?\s*$", error)
    return bool(match and _SYSTEMS[match[1].lower()] != platform.system())
