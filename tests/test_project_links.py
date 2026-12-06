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
