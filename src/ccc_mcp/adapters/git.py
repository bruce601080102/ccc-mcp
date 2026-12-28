import os
import subprocess
from pathlib import Path

from ..infra.config import PROJECT_RECORDS, RECORD_IGNORE, RECORD_PREFIXES
from ..infra.errors import BridgeError
from ..infra.security import atomic_write, safe_path


def git(root, *args, check=True, payload=None):
    # Ignore repository-provided Git hooks for commands initiated by the service.
    result = subprocess.run(
        ["git", "-c", "core.hooksPath=", "-C", str(root), *args],
        capture_output=True,
        stdin=subprocess.DEVNULL if payload is None else None, input=payload,
        timeout=30,
        shell=False,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if check and result.returncode:
        raise BridgeError(
            "Git operation failed: " + result.stderr.decode("utf-8", "replace")[:1000]
        )
    return result


def revision(root):
    result = git(root, "rev-parse", "HEAD", check=False)
    return result.stdout.decode().strip() if result.returncode == 0 else "UNBORN"


def worktree(home, root, project_id, task_id, worktree_root=None):
    target = safe_path(
        Path(worktree_root) if worktree_root else home / "worktrees", f"{project_id}/{task_id}"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    if revision(root) == "UNBORN":
        raise BridgeError("Implementation requires an initial Git commit")
    if target.exists():
        entries = git(root, "worktree", "list", "--porcelain").stdout.decode("utf-8", "replace")
        if f"worktree {target.as_posix()}" not in entries.replace("\\", "/"):
            raise BridgeError("Existing directory is not the managed task worktree")
        return target
    git(root, "worktree", "add", "--detach", str(target), "HEAD")
    return target


_LINK_MODE = "120000"
_NESTED_REPOSITORY_MODE = "160000"      # a folder that is another git repository (a submodule): not a file of this one


def _committed(root):
    """{path: mode} of every file in the last commit. {} before the first one."""
    listed = git(root, "ls-tree", "-r", "-z", "HEAD", check=False).stdout.decode("utf-8")
    return {entry.split("\t", 1)[1]: entry.split(" ", 1)[0] for entry in listed.split("\0") if entry}


def _own_link(root, path, target):
    """The content of a symlink the project itself committed, checked: it must stay inside the project (and out of
    .git). It is recorded as the target text, as git stores it, and never followed."""
    if len(Path(path).parts) > 1:
        safe_path(Path(root), Path(path).parent.as_posix())
    base = Path(root).resolve()
    pointed = (base / path).parent / target.decode("utf-8", "surrogateescape")
    resolved = pointed.resolve()
    if not resolved.is_relative_to(base) or ".git" in resolved.relative_to(base).parts:
        raise BridgeError(f"Symlink/junction path is forbidden: {path}")
    return target


def tracked_snapshot(root):
    """Read committed blobs by object id, with one Git process per batch instead of per path."""
    entries = git(root, "ls-tree", "-r", "-z", "-l", "HEAD").stdout.split(b"\0")
    result = {}
    batch = []
    size = 0

    def flush():
        data = git(root, "cat-file", "--batch", payload=b"".join(oid + b"\n" for _, _, oid in batch)).stdout
        offset = 0
        for path, mode, oid in batch:
            end = data.find(b"\n", offset)
            header = data[offset:end].split()
            if end < 0 or len(header) != 3 or header[:2] != [oid, b"blob"] or not header[2].isdigit():
                raise BridgeError("Git could not read a committed file")
            offset = end + 1 + int(header[2])
            if data[offset:offset + 1] != b"\n":
                raise BridgeError("Git returned an incomplete file")
            content = data[end + 1:offset]
            result[path] = _own_link(root, path, content) if mode == _LINK_MODE else content
            offset += 1
        batch.clear()

    for entry in filter(None, entries):
        meta, raw = entry.split(b"\t", 1)
        mode, _, oid, length = meta.split()
        mode, path = mode.decode(), raw.decode("utf-8")
        if mode == _NESTED_REPOSITORY_MODE or path.startswith(RECORD_PREFIXES):
            continue
        if mode != _LINK_MODE:
            safe_path(Path(root), path)
        if batch and (len(batch) >= 1024 or size + int(length) > 8_000_000):
            flush()
            size = 0
        batch.append((path, mode, oid))
        size += int(length)
    if batch:
        flush()
    return result


def working_snapshot(root):
    return {name: source if isinstance(source, bytes) else source.read_bytes()
            for name, source in working_files(root)}


def working_files(root):
    """Yield validated paths or the bytes of a checked link. Never follow a link for content."""
    paths = (
        git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        .stdout.decode("utf-8")
        .split("\0")
    )
    committed = None
    for path in filter(None, paths):
        if path.startswith(RECORD_PREFIXES):
            continue
        link = Path(root) / path
        if link.is_symlink():
            # only a link the last commit already had, still pointing where it did: a new or changed one is refused
            committed = _committed(root) if committed is None else committed
            target_text = os.readlink(link).replace(os.sep, "/").encode("utf-8", "surrogateescape")
            if committed.get(path) != _LINK_MODE or git(root, "show", f"HEAD:{path}").stdout != target_text:
                raise BridgeError(f"Symlink/junction path is forbidden: {path}")
            yield path, _own_link(root, path, target_text)
            continue
        target = safe_path(Path(root), path)
        if target.is_file():
            yield path, target


_DEFAULT_IGNORE = RECORD_IGNORE + ".env\n.venv/\n__pycache__/\n.pytest_cache/\nnode_modules/\n"
_SECRET_NAMES = {".env", ".npmrc", ".pypirc", "credentials.json", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
_SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".keystore", ".jks")
_EXAMPLE_ENDINGS = (".example", ".sample", ".template", ".dist")
_BIGGEST_FILE = 5_000_000


def _unsafe_for_first_commit(root, mode, path):
    """Why a file is left out of the first commit, or None. A key or password file would sit in the history for
    good, a very large file makes every later look slow, and a link that leaves the project is refused by every
    later run."""
    name = Path(path).name.lower()
    full = Path(root) / path
    if mode == _NESTED_REPOSITORY_MODE:
        return None
    if mode == _LINK_MODE:
        base = Path(root).resolve()
        try:
            if not (full.parent / os.readlink(full)).resolve().is_relative_to(base):
                return "link"
        except OSError:
            return "link"
        return None
    if name in _SECRET_NAMES or name.endswith(_SECRET_SUFFIXES) or (
            name.startswith(".env.") and not name.endswith(_EXAMPLE_ENDINGS)):
        return "secret"
    try:
        if full.stat().st_size > _BIGGEST_FILE:
            return "large"
        if full.stat().st_size and b"PRIVATE KEY-----" in full.read_bytes():
            return "secret"
    except OSError:
        pass
    return None


def first_commit(root):
    """Give a folder with no commit its first one, the way a person would: start a repository when there is none,
    keep `.env`, keys and the like out, and commit what is left. Returns how many files went in and which were left
    out. A folder inside someone else's repository is refused: committing there would commit that whole project."""
    root = Path(root)
    top = git(root, "rev-parse", "--show-toplevel", check=False)
    if top.returncode == 0:
        if Path(top.stdout.decode("utf-8", "replace").strip()).resolve() != root.resolve():
            raise BridgeError("This folder is inside another Git repository, so MemoWagon will not commit for it")
        if revision(root) != "UNBORN":
            return {"created": False, "files": 0, "left_out": []}
    else:
        git(root, "init")
    if not (root / ".gitignore").exists():
        atomic_write(root / ".gitignore", _DEFAULT_IGNORE)
    # Git rejects even a negative literal pathspec when that directory is
    # ignored. Match its contents without naming an ignored path explicitly.
    excluded = [f":(exclude,glob)**/{name}/**" for name in PROJECT_RECORDS]
    git(root, "add", "-A", "--", ".", *excluded)
    left_out = []
    for entry in git(root, "ls-files", "-s", "-z").stdout.decode("utf-8", "surrogateescape").split("\0"):
        if not entry:
            continue
        mode, _, rest = entry.partition(" ")
        path = rest.split("\t", 1)[1] if "\t" in rest else ""
        if path.startswith(RECORD_PREFIXES):
            git(root, "rm", "--cached", "-q", "-f", "--", path)
            continue
        why = _unsafe_for_first_commit(root, mode, path) if path else None
        if why:
            git(root, "rm", "--cached", "-q", "-f", "--", path)
            left_out.append({"path": path, "why": why})
    # a person's own name is used when Git has one; otherwise a plain stand-in, so the commit never stops on it
    identity = []
    for key, fallback in (("user.name", "MemoWagon"), ("user.email", "memowagon@localhost")):
        if not git(root, "config", key, check=False).stdout.strip():
            identity += ["-c", f"{key}={fallback}"]
    git(root, *identity, "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-q", "-m", "Initial commit")
    count = len(git(root, "ls-tree", "-r", "--name-only", "HEAD").stdout.decode("utf-8", "replace").splitlines())
    return {"created": True, "files": count, "left_out": left_out[:20]}
