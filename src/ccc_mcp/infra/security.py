import hashlib
import io
import json
import os
import re
import tempfile
import time
import tokenize
from collections import Counter
from pathlib import Path, PureWindowsPath

from .errors import BridgeError


def safe_path(root: Path, relative: str) -> Path:
    """Reject traversal, symlinks and Windows junction/reparse points, even inside root."""
    win = PureWindowsPath(relative)
    path = Path(relative)
    if (
        not relative
        or path.is_absolute()
        or win.is_absolute()
        or win.drive
        or ".." in path.parts
        or ".." in win.parts
        or ":" in relative
    ):
        raise BridgeError("Unsafe relative path")
    root = root.resolve()
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
            raise BridgeError(f"Symlink/junction path is forbidden: {relative}")
    resolved = current.resolve()
    if not resolved.is_relative_to(root):
        raise BridgeError("Path escapes registered root")
    return current


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".bridge-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        # Windows briefly denies rename-over when an AV scanner, search indexer or
        # sync client has the destination open; that clears on its own within ~1s.
        for attempt, delay in enumerate((0.05, 0.1, 0.2, 0.4, 0.8)):
            try:
                os.replace(temp, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(delay)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def redact(text: str) -> str:
    text = re.sub(
        r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
        "[REDACTED PRIVATE KEY]",
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r"\b(?:sk-[\w-]{12,}|gh[pousr]_[\w]{20,})\b", "[REDACTED]", text)
    text = re.sub(r"(?i)(bearer\s+)[\w.\-]+", r"\1[REDACTED]", text)
    return re.sub(
        r"""(?i)(["']?(?:api[_-]?key|token|password|secret)["']?\s*[:=]\s*["']?)[^\s,"'<>}]+""",
        r"\1[REDACTED]",
        text,
    )


def reject_secrets(value) -> None:
    serialized = canonical(value)
    if redact(serialized) != serialized:
        raise BridgeError("Possible secret detected; remove credentials before saving")


# Output written by an AI role or produced by its edits is mostly source code and prose, where a
# word such as `token = os.getenv(...)` or "password: ask the user" is ordinary. Only text that
# looks like an actual credential is refused there; user-entered text keeps the stricter check.
_CREDENTIAL_PATTERNS = (
    re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----"),
    re.compile(r"\bsk-[\w-]{20,}"),
    re.compile(r"\bgh[pousr]_\w{30,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[\w-]{10,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{24,}"),
    re.compile(r"(?i)/api/webhooks/\d+/[\w-]{20,}"),
    # name = "literal": the value must be a long mixed letters-and-digits string, not a variable,
    # a call, a path or a sentence.
    re.compile(
        r"""(?i)["']?(?:api[_-]?key|token|password|secret)["']?\s*[:=]\s*["']?"""
        r"""(?=[A-Za-z0-9+/_=-]*\d)(?=[A-Za-z0-9+/_=-]*[A-Za-z])[A-Za-z0-9+/_=-]{16,}(?![\w.(\[])"""
    ),
)


# what each pattern above looks for, in the same order, in words a person reads on the console
_CREDENTIAL_RULES = ("private key", "API key (sk-)", "GitHub token", "AWS access key", "Slack token",
                     "bearer token", "webhook address", "password or key written as text")
_KEY_BODY = re.compile(r"[A-Za-z0-9+/=]{40,}")


class CredentialDetected(BridgeError):
    """AI output that looks like it holds a credential. `findings` say where, with the matched text hidden."""

    def __init__(self, findings):
        super().__init__("Possible secret detected; remove credentials before saving")
        self.findings = findings


def credential_findings(value, allowed=frozenset()):
    """Every line that looks like it holds a credential and was not allowed by the person. A line is known by the
    fingerprint of its whole text, so allowing it allows that exact text only, never "anything of this kind"."""
    serialized = canonical(value).replace('\\"', '"').replace("\\n", "\n")
    found = {}
    for rule, pattern in zip(_CREDENTIAL_RULES, _CREDENTIAL_PATTERNS, strict=True):
        for match in pattern.finditer(serialized):
            start = serialized.rfind("\n", 0, match.start()) + 1
            end = serialized.find("\n", match.end())
            end = len(serialized) if end < 0 else end
            line = serialized[start:end]
            # without the diff's one +/- and the quotes of the serialization, so both sides of a diff read the same
            # (a key header's own dashes stay)
            text = line.removeprefix('"')
            if text.startswith("+") or (text.startswith("-") and not text.startswith("-----BEGIN")):
                text = text[1:]
            text = text.strip().strip('"\\,').strip()
            mark = digest(text.encode("utf-8"))
            if mark in allowed or mark in found:
                continue
            headers = re.findall(r'(?m)^"?\+\+\+ (.+)$', serialized[:start])
            file = headers[-1].removeprefix("b/") if headers else ""
            following = serialized[end + 1:end + 200].split("\n")[0].lstrip("+- ")
            # a key header with nothing else on its line, or with key material after it, is no false positive
            real_key = rule == "private key" and (text == match.group(0) or bool(_KEY_BODY.match(following)))
            hidden = text
            for other in _CREDENTIAL_PATTERNS:
                hidden = other.sub("«…»", hidden)
            found[mark] = {"rule": rule, "fingerprint": mark, "file": file.strip()[:300],
                           "preview": redact(hidden)[:160], "allowable": not real_key}
            if len(found) >= 40:
                return list(found.values())
    return list(found.values())


def reject_credentials(value, allowed=frozenset()) -> None:
    """Refuse AI output that contains what looks like a real credential."""
    findings = credential_findings(value, allowed)
    if findings:
        raise CredentialDetected(findings)


def same_text_content(old: bytes, new: bytes | None) -> bool:
    """Match bytes or UTF-8 text differing only in Windows line endings."""
    if new is None:
        return False
    if old == new:
        return True
    if b"\0" in old or b"\0" in new:
        return False
    try:
        old.decode("utf-8")
        new.decode("utf-8")
    except UnicodeError:
        return False
    return old.replace(b"\r\n", b"\n") == new.replace(b"\r\n", b"\n")


# In Go a comment marker inside a string, raw string or rune literal is not a comment, so those are matched
# first and skipped. Go has nothing else (no regex literals) that could hide one.
_GO_TOKEN = re.compile(
    r"(?P<line>//[^\n]*)|(?P<block>/\*.*?\*/)|\"(?:\\.|[^\"\\\n])*\"|`[^`]*`|'(?:\\.|[^'\\\n])*'|(?P<open>/\*|\"|`|')",
    re.DOTALL)


def go_comments(data: bytes) -> Counter:
    """The text of each comment in a Go file. Layout is ignored (gofmt re-indents and reflows doc comments);
    empty comment lines say nothing and are not counted. ValueError for a file that cannot be read this way."""
    found = Counter()
    for match in _GO_TOKEN.finditer(data.decode("utf-8")):
        if match["open"]:
            raise ValueError("unterminated comment or literal")
        comment = match["line"][2:] if match["line"] else match["block"][2:-2] if match["block"] else None
        if comment is not None:
            for line in comment.split("\n"):
                text = " ".join(line.strip().lstrip("*").split())
                if text:
                    found[text] += 1
    return found


def change_mark(before: dict[str, bytes], after: dict[str, bytes], path: str) -> str:
    """One exact change to one file: what it was in the original commit and what it is now."""
    return ":".join(
        hashlib.sha256(data[path]).hexdigest() if path in data else "-" for data in (before, after))


def without_accepted(check: dict, before, after, accepted) -> dict:
    """Leave out the files whose exact change a person has already looked at and accepted, so they are not
    asked about again until they change. A violation (lost Python comments) is never left out."""
    seen = [path for path in check["requires_human_review"] if (path, change_mark(before, after, path)) in accepted]
    if not seen:
        return check
    left = [path for path in check["requires_human_review"] if path not in seen]
    return {**check, "requires_human_review": left, "ok": not check["violations"] and not left,
            "already_accepted": seen}


def comment_check(before: dict[str, bytes], after: dict[str, bytes]) -> dict:
    """Comments must survive a change. Python is checked exactly and a lost comment is a violation. Go is
    checked too: nothing to look at when every comment is still there, and a person looks (and is told what
    is gone) when one is not. Other changed languages always need a person."""
    violations, uncertain, removed = [], [], {}
    for path, old in before.items():
        new = after.get(path, b"")
        if same_text_content(old, new):
            continue
        if Path(path).suffix == ".go":
            try:
                lost = go_comments(old) - go_comments(new)
            except (ValueError, UnicodeError):
                uncertain.append(path)
                continue
            if lost:
                uncertain.append(path)
                removed[path] = [redact(text)[:200] for text in list(lost)[:10]]
            continue
        if Path(path).suffix != ".py":
            uncertain.append(path)
            continue
        try:

            def comments(data):
                return Counter(
                    t.string
                    for t in tokenize.tokenize(io.BytesIO(data).readline)
                    if t.type == tokenize.COMMENT
                )

            if comments(old) - comments(new):
                violations.append(path)
        except (tokenize.TokenError, SyntaxError, UnicodeError):
            uncertain.append(path)
    return {
        "ok": not violations and not uncertain,
        "violations": violations,
        "requires_human_review": uncertain,
        **({"removed": removed} if removed else {}),
    }
