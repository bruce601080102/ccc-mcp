"""A project's own symlinks do not stop a step; new, changed and outward ones still do, and are named."""

import os
import subprocess

import pytest

from ccc_mcp.adapters.git import tracked_snapshot, working_snapshot
from ccc_mcp.infra.errors import BridgeError


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


def link(where, target):
    try:
        os.symlink(target, where)
    except (OSError, NotImplementedError):
        pytest.skip("this system does not let a test create symlinks")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "repo"
    (root / "lib").mkdir(parents=True)
    (root / "bin").mkdir()
    (root / "lib" / "tool.js").write_text("run()\n", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("private\n", encoding="utf-8")
    git(root, "init", "-q")
    git(root, "config", "core.symlinks", "true")
    return root


def commit(root):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "x")


def test_a_committed_link_inside_the_project_is_recorded_as_its_target_and_not_followed(project):
    link(project / "bin" / "tool", "../lib/tool.js")
    commit(project)

    before, after = tracked_snapshot(project), working_snapshot(project)

    assert before["bin/tool"] == after["bin/tool"] == b"../lib/tool.js"      # nothing changed, nothing stops


@pytest.mark.parametrize("target", ["../../outside.txt", "../.git/config"])
def test_a_committed_link_out_of_the_project_or_into_git_is_refused_by_name(project, target):
    link(project / "bin" / "tool", target)
    commit(project)

    for snapshot in (tracked_snapshot, working_snapshot):
        with pytest.raises(BridgeError, match="forbidden: bin/tool"):
            snapshot(project)


def test_a_new_link_is_refused_even_when_it_stays_inside(project):
    commit(project)
    link(project / "bin" / "new", "../lib/tool.js")

    with pytest.raises(BridgeError, match="forbidden: bin/new"):
        working_snapshot(project)


def test_a_link_pointed_somewhere_else_is_refused(project):
    link(project / "bin" / "tool", "../lib/tool.js")
    commit(project)
    (project / "bin" / "tool").unlink()
    link(project / "bin" / "tool", "../../outside.txt")

    with pytest.raises(BridgeError, match="forbidden: bin/tool"):
        working_snapshot(project)


def test_a_removed_link_is_simply_a_change(project):
    link(project / "bin" / "tool", "../lib/tool.js")
    commit(project)
    (project / "bin" / "tool").unlink()

    assert "bin/tool" in tracked_snapshot(project) and "bin/tool" not in working_snapshot(project)


def test_a_folder_that_is_another_git_repository_does_not_stop_a_step(project):
    """Seen: a developer step died with "fatal: bad object HEAD:java_project/..." because the project's last commit listed
    a nested repository as one entry, and its content cannot be read from the outer repository."""
    commit(project)
    sha = "1" * 40                                          # a commit that is not in this repository, as in a nested one
    git(project, "update-index", "--add", "--cacheinfo", f"160000,{sha},java_project/skills")
    git(project, "commit", "-q", "-m", "register the nested repository")

    snapshot = tracked_snapshot(project)

    assert "lib/tool.js" in snapshot and not any(path.startswith("java_project") for path in snapshot)
    assert "lib/tool.js" in working_snapshot(project)


def test_batch_snapshot_preserves_binary_newlines_and_duplicate_blobs(project):
    data = b"\x00\xff\r\n\n123 blob 99\n"
    for path in ("empty", "first binary", "second binary"):
        (project / path).write_bytes(data if path != "empty" else b"")
    git(project, "add", ".")
    git(project, "commit", "-m", "files")
    snapshot = tracked_snapshot(project)
    assert snapshot["empty"] == b""
    assert snapshot["first binary"] == snapshot["second binary"] == data
