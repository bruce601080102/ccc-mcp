"""Bounded, read-only checks for a failed test or a developer's version question."""
import hashlib
import os
import re
import subprocess
import time
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.security import safe_path
from .goal_repair import protected_reason, settings_changes

_INTEGRITY = re.compile(r"sha-?256|checksum|hash mismatch|digest mismatch|frozen|雜湊|哈希|凍結|校驗碼", re.I)
_PATH = re.compile(r"(?<![\w./-])(?:[\w.-]+/){0,12}[\w.-]+\.[a-zA-Z0-9]{1,10}(?![\w./-])", re.ASCII)
_LIMIT = 512 * 1024


def _git(repo, deadline, *args):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    result = subprocess.run(
        ["git", "-c", "core.hooksPath=", "-c", "core.fsmonitor=false", *(() if args[0] == "check-ignore" else ("--literal-pathspecs",)),
         "-C", str(repo), *args], check=False, stdin=subprocess.DEVNULL, capture_output=True, timeout=remaining,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    return result.stdout if result.returncode == 0 else None


def _candidates(root, paths, deadline):
    # An ignored nested repository is invisible to the parent's git ls-files.
    skip = {".git", "node_modules", "vendor", "__pycache__", "target", "dist", "build"}
    for n, (directory, dirs, files) in enumerate(os.walk(root)):
        if n >= 800 or time.monotonic() >= deadline:
            return
        here = Path(directory)
        dirs[:] = sorted((d for d in dirs if d not in skip and not d.startswith(".")
                          and not (here / d).is_symlink() and not getattr(here / d, "is_junction", lambda: False)()),
                         key=lambda d: (d in {"artifacts", "out"}, d)) if len(here.relative_to(root).parts) < 10 else []
        for path in paths:
            if path.name in files and (here / path.name).relative_to(root).as_posix().endswith("/" + path.as_posix()):
                yield here / path.name, path
            elif here / path.name == root / path and path.name in files:
                yield here / path.name, path


def _historical_match(root, file, hint, deadline):
    if file.is_symlink() or not file.is_file() or file.stat().st_size > _LIMIT:
        return
    repo = next((p for p in file.parents if (p == root or root in p.parents) and (p / ".git").exists()), None)
    if not repo or (repo / ".git").is_symlink():
        return
    name = file.relative_to(repo).as_posix()
    display = file.relative_to(root).as_posix()
    if (not _PATH.fullmatch(display) or not name.endswith(hint.as_posix())
            or protected_reason(display) or protected_reason(name) or settings_changes([name, display])):
        return

    def git(*args):
        return _git(repo, deadline, *args)

    if int(git("cat-file", "-s", "HEAD:" + name) or b"0") > _LIMIT:
        return
    current = file.read_bytes()
    if b"\0" in current or git("cat-file", "blob", "HEAD:" + name) != current:
        return
    if git("diff-index", "--cached", "--quiet", "HEAD", "--", name) is None:
        return
    # A stale document must not supersede another pin, or a locally edited manifest.
    sources = git("grep", "-IlF", "-e", hint.as_posix(), "HEAD", "--")
    if not sources or len(sources.splitlines()) > 40:
        return
    pair = re.compile(rb'(?<![\w./-])' + re.escape(hint.as_posix().encode()) + rb'(?![\w./-])')
    pins = {}
    for source in sources.splitlines():
        pin = source.decode("utf-8", "replace").removeprefix("HEAD:")
        if not _PATH.fullmatch(pin) or int(git("cat-file", "-s", "HEAD:" + pin) or b"0") > _LIMIT:
            return
        data = git("cat-file", "blob", "HEAD:" + pin)
        if not data:
            return
        for line in data.splitlines():
            if pair.search(line):
                for digest in re.findall(rb"(?<![a-fA-F0-9])[a-fA-F0-9]{64}(?![a-fA-F0-9])", line):
                    if git("diff-index", "--quiet", "HEAD", "--", pin) is None:
                        return
                    pins[digest.decode().lower()] = pin
    if len(pins) != 1 or hashlib.sha256(current).hexdigest() in pins:
        return
    revisions = git("log", "-n", "12", "--format=%H", "--", name) or b""
    for rev in revisions.splitlines()[1:]:
        obj = rev.decode("ascii") + ":" + name
        if int(git("cat-file", "-s", obj) or b"0") > _LIMIT:
            continue
        old = git("cat-file", "blob", obj)
        if not old or old == current:
            continue
        # Exact bytes are authoritative. Whitespace is never normalized for the hash comparison.
        if re.sub(rb"(?m)^[ \t]+(?=\r?$)", b"", old) != re.sub(rb"(?m)^[ \t]+(?=\r?$)", b"", current):
            continue
        sha = hashlib.sha256(old).hexdigest()
        if sha in pins:
            return {"file": display, "repo": repo.relative_to(root).as_posix(),
                    "revision": rev.decode("ascii"), "sha256": sha, "pin": pins[sha]}


def diagnose(root, text):
    """Return facts only. Never edit files, run test-provided commands or waive a failure."""
    facts = {}
    deadline = time.monotonic() + 3
    try:
        root = Path(root).resolve()
        packages = re.findall(r"(?m)^FAIL\s+([\w./-]+)", text, re.ASCII)
        if packages and (root / "go.mod").is_file():
            with safe_path(root, "go.mod").open(encoding="utf-8") as stream:
                module = re.search(r"(?m)^module\s+([^\s]+)", stream.read(4096))
            for package in list(dict.fromkeys(packages))[:12]:
                if not module or not package.startswith(module[1] + "/"):
                    continue
                rel = package[len(module[1]) + 1:]
                if not rel or ".." in rel.split("/") or not safe_path(root, rel).is_dir():
                    continue
                if _git(root, deadline, "check-ignore", "-q", "--", rel) is not None:
                    facts.setdefault("ignored_packages", []).append(rel)
        if _INTEGRITY.search(text):
            paths = []
            for line in text.splitlines():
                if _INTEGRITY.search(line):
                    paths.extend(Path(m) for m in _PATH.findall(line) if "/" in m and ".." not in m.split("/"))
            if paths:
                for file, hint in _candidates(root, list(dict.fromkeys(paths))[:8], deadline):
                    match = _historical_match(root, file, hint, deadline)
                    if match and match not in facts.get("matches", []):
                        facts.setdefault("matches", []).append(match)
                        if len(facts["matches"]) >= 4:
                            break
    except (OSError, ValueError, subprocess.TimeoutExpired, BridgeError):
        pass  # Incomplete local evidence never blocks the normal repair or authorizes a change.
    return facts


GUIDANCE = (
    "For checksum failures inspect the owning Git repository, including ignored nested repos. "
    "Compare the pinned full digest with historical blobs and inspect the actual diff. "
    "For duplicate failures compare test discovery with tracked sources and generated snapshots. "
    "Fix verified in-scope causes before asking. Never change pins, overwrite user edits, exclude tests "
    "or alter acceptance scope without approval. Report any remaining decision with concrete evidence."
)
