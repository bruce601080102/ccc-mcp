"""What a step changed, file by file, for the console: the saved git diff cut at each file, plus the new
files git's diff does not mention because nobody has added them yet. A project folder may also hold other Git
repositories (often ignored by the outer one); what changed in those is read from the folder as it is now."""

import difflib
import os
import re
from pathlib import Path

from ..adapters.git import git, revision
from ..infra.config import PROJECT_RECORDS, RECORD_PREFIXES
from ..infra.errors import BridgeError
from ..infra.security import redact

# One file's diff beyond this is cut: a browser cannot usefully show more.
FILE_DIFF_MAX = 200_000
# the same line removed and added back only because the file's last line gained a line break: not a change
_SAME_LINE = re.compile(r"^-(.*)\n\\ [^\n]*\n\+\1$", re.MULTILINE)
_HEADER = re.compile(r'^diff --git (?:"a/(?:[^"\\]|\\.)*"|a/.*?) (?:"b/(?P<quoted>(?:[^"\\]|\\.)*)"|b/(?P<plain>.*))$')


def _name(text):
    """A path as git printed it: quoted with octal escapes when it holds anything outside ASCII."""
    text = text.rstrip("\t")
    if len(text) > 1 and text[0] == text[-1] == '"':
        text = text[1:-1].encode("ascii", "backslashreplace").decode("unicode_escape")
        text = text.encode("latin-1", "replace").decode("utf-8", "replace")
    return text


def _side(line):
    """The path of a `--- a/x` or `+++ b/x` line, or None for /dev/null."""
    path = _name(line[4:])
    return None if path == "/dev/null" else path[2:]


def _entry(path, status, body, *, old_path=None, binary=False):
    lines = _SAME_LINE.sub("", body).split("\n") if body else []
    return {"path": path, "old_path": old_path, "status": status, "binary": binary,
            "additions": sum(1 for line in lines if line.startswith("+")),
            "deletions": sum(1 for line in lines if line.startswith("-")),
            "diff": body[:FILE_DIFF_MAX], "truncated": len(body) > FILE_DIFF_MAX}


def split_changes(diff, untracked=(), contents=None):
    """[{path, old_path, status, binary, additions, deletions, diff, truncated}] sorted by path. `diff` is
    `git diff HEAD`; `untracked` and `contents` are the new files the step's report recorded."""
    found = {}
    sections = []
    for line in (diff or "").split("\n"):
        if line.startswith("diff --git "):
            sections.append([line])
        elif sections:
            sections[-1].append(line)
    for lines in sections:
        header = _HEADER.match(lines[0])
        path = None
        if header:
            path = _name(f'"{header["quoted"]}"') if header["quoted"] is not None else header["plain"]
        start = next((i for i, line in enumerate(lines) if line.startswith("@@")), len(lines))
        status, old_path, binary = "modified", None, False
        for line in lines[1:start]:
            if line.startswith("new file mode"):
                status = "added"
            elif line.startswith("deleted file mode"):
                status = "deleted"
            elif line.startswith("rename from "):
                status, old_path = "renamed", _name(line[12:])
            elif line.startswith("rename to "):
                path = _name(line[10:])
            elif line.startswith(("Binary files ", "GIT binary patch")):
                binary = True
            elif line.startswith("--- ") and status == "deleted":
                path = _side(line) or path
            elif line.startswith("+++ "):
                path = _side(line) or path
        if path:
            found[path] = _entry(path, status, "\n".join(lines[start:]).rstrip("\n"),
                                 old_path=old_path, binary=binary)
    for path in untracked or ():
        if path in found:
            continue
        text = (contents or {}).get(path)
        binary = text is None or "\x00" in text      # not kept (too large) or not text
        body = ""
        if text and not binary:
            rows = text.removesuffix("\n").split("\n")
            body = f"@@ -0,0 +1,{len(rows)} @@\n" + "\n".join(f"+{row}" for row in rows)
        found[path] = _entry(path, "added", body, binary=binary)
    return [found[path] for path in sorted(found) if not path.startswith(RECORD_PREFIXES)]


# Not looked into for repositories of their own.
_SKIP = {".git", *PROJECT_RECORDS, ".codegraph", "node_modules", ".venv", "venv", "__pycache__", "dist",
         "build", "target", "vendor"}
_SECRET_NAME = re.compile(r"(^\.env)|(\.(pem|key|p12|pfx)$)|(^id_(rsa|ed25519))")
_NESTED_MAX = 200


def nested_repositories(root, depth=3, look=3000, *, descend=False):
    """Folders below `root`, at most `depth` deep, that are Git repositories of their own, as relative paths."""
    found, level, seen = [], [Path(root)], 0
    for _ in range(depth):
        deeper = []
        for folder in level:
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for entry in entries:
                seen += 1
                if seen > look:
                    return found
                if (entry.name in _SKIP or not entry.is_dir(follow_symlinks=False)
                        or (hasattr(os.path, "isjunction") and os.path.isjunction(entry.path))):
                    continue
                if descend and (entry.name.startswith(".") or entry.name in {"__pypackages__", "site-packages"}):
                    continue
                if os.path.exists(os.path.join(entry.path, ".git")):
                    found.append(Path(entry.path).relative_to(root).as_posix())
                    if not descend:
                        continue
                deeper.append(Path(entry.path))
        level = deeper
    return sorted(found)


def _listed(repo, *args):
    # fsmonitor is a command a repository's own configuration could name: never run it
    out = git(repo, "-c", "core.fsmonitor=false", "ls-files", "-z", *args, check=False).stdout
    return [item for item in out.decode("utf-8", "replace").split("\0") if item]


def touched(path, since, until=None):
    """Whether the file was last written inside that time (seconds since the epoch)."""
    try:
        written = os.lstat(path).st_mtime
    except OSError:
        return False
    return written >= since and (until is None or written <= until)


def nested_changes(root, name, since):
    """What differs from its own last commit in the repository `root/name`, among files written at or after
    `since`, and files it tracks that are gone. Read with plumbing only (no `git diff`): a diff would run
    whatever filters that repository's configuration names."""
    repo = Path(root) / name
    try:
        committed = revision(repo) != "UNBORN"
        tracked = set(_listed(repo, "--cached")) if committed else set()
        files = sorted(tracked | set(_listed(repo, "--others", "--exclude-standard")))[:5000]
    except (BridgeError, OSError):
        return []
    found = []
    for path in files:
        target = repo / path
        gone = path in tracked and not os.path.lexists(target)
        if len(found) >= _NESTED_MAX or not (gone or touched(target, since)):
            continue
        before = git(repo, "cat-file", "blob", f"HEAD:{path}", check=False) if path in tracked else None
        old = before.stdout if before is not None and before.returncode == 0 else None
        try:
            new = None if gone or target.is_symlink() or target.stat().st_size > FILE_DIFF_MAX else target.read_bytes()
        except OSError:
            continue
        if new is not None and old == new:
            continue
        hidden = bool(_SECRET_NAME.search(target.name)) or b"\0" in (old or b"") + (new or b"") or (
            new is None and not gone)
        body = ""
        if not hidden:
            lines = difflib.unified_diff((old or b"").decode("utf-8", "replace").splitlines(),
                                         (new or b"").decode("utf-8", "replace").splitlines(), lineterm="")
            body = redact("\n".join(list(lines)[2:]))
        status = "deleted" if gone else "modified" if old is not None else "added"
        found.append({**_entry(f"{name}/{path}", status, body, binary=hidden), "nested": name})
    return found
