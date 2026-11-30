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
            raise BridgeError("Symlink/junction path is forbidden")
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


def reject_credentials(value) -> None:
    """Refuse AI output that contains what looks like a real credential."""
    serialized = canonical(value).replace('\\"', '"').replace("\\n", "\n")
    if any(pattern.search(serialized) for pattern in _CREDENTIAL_PATTERNS):
        raise BridgeError("Possible secret detected; remove credentials before saving")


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
