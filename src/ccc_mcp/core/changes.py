"""What a step changed, file by file, for the console: the saved git diff cut at each file, plus the new
files git's diff does not mention because nobody has added them yet."""

import re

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
    return [found[path] for path in sorted(found) if not path.startswith((".ccc-mcp/", ".agentbridge/"))]
