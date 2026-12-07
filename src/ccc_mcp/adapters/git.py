import os
import subprocess
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.security import safe_path


def git(root, *args, check=True):
    # Ignore repository-provided Git hooks for commands initiated by the service.
    result = subprocess.run(
        ["git", "-c", "core.hooksPath=", "-C", str(root), *args],
        capture_output=True,
        stdin=subprocess.DEVNULL,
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
    # Always compare to the original commit, including after a blocked revision.
    git(root, "rev-parse", "--verify", "HEAD")          # a project with no commit has nothing to compare with
    result = {}
    for path, mode in _committed(root).items():
        if path.startswith((".ccc-mcp/", ".agentbridge/")):
            continue
        if mode == _NESTED_REPOSITORY_MODE:
            continue            # `git show HEAD:<it>` is a "bad object": its files belong to the repository inside it
        if mode != _LINK_MODE:
            safe_path(Path(root), path)
        content = git(root, "show", f"HEAD:{path}").stdout
        result[path] = _own_link(root, path, content) if mode == _LINK_MODE else content
    return result


def working_snapshot(root):
    paths = (
        git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        .stdout.decode("utf-8")
        .split("\0")
    )
    result, committed = {}, None
    for path in filter(None, paths):
        if path.startswith((".ccc-mcp/", ".agentbridge/")):
            continue
        link = Path(root) / path
        if link.is_symlink():
            # only a link the last commit already had, still pointing where it did: a new or changed one is refused
            committed = _committed(root) if committed is None else committed
            target_text = os.readlink(link).replace(os.sep, "/").encode("utf-8", "surrogateescape")
            if committed.get(path) != _LINK_MODE or git(root, "show", f"HEAD:{path}").stdout != target_text:
                raise BridgeError(f"Symlink/junction path is forbidden: {path}")
            result[path] = _own_link(root, path, target_text)
            continue
        target = safe_path(Path(root), path)
        if target.is_file():
            result[path] = target.read_bytes()
    return result
