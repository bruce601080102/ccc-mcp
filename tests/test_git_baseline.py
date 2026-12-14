"""The first Git commit the console makes for a project that has none (the goal's start checklist)."""

import os
import subprocess

import pytest

from ccc_mcp.adapters.git import first_commit, revision
from ccc_mcp.infra.errors import BridgeError


def _tracked(root):
    out = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "--name-only", "HEAD"],
                         capture_output=True, text=True, check=True).stdout
    return set(out.split())


def test_a_plain_folder_gets_a_repository_and_a_first_commit_without_keys_or_passwords(tmp_path):
    (tmp_path / "app.py").write_text("print('hi')\n")
    (tmp_path / ".env").write_text("TOKEN=abc\n")
    (tmp_path / ".env.example").write_text("TOKEN=\n")
    (tmp_path / "server.pem").write_text("x\n")
    (tmp_path / "notes.txt").write_text("-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.js").write_text("x\n")
    result = first_commit(tmp_path)
    assert result["created"] is True
    assert revision(tmp_path) != "UNBORN"
    tracked = _tracked(tmp_path)
    assert {"app.py", ".env.example", ".gitignore"} <= tracked
    assert not tracked & {".env", "server.pem", "notes.txt", "node_modules/dep.js"}
    assert {item["path"] for item in result["left_out"]} == {"server.pem", "notes.txt"}
    assert all(item["why"] == "secret" for item in result["left_out"])
    # the files themselves are untouched
    assert (tmp_path / ".env").read_text() == "TOKEN=abc\n"


def test_a_very_large_file_is_left_out(tmp_path):
    (tmp_path / "small.txt").write_text("ok\n")
    with open(tmp_path / "big.bin", "wb") as big:
        big.truncate(5_000_001)
    result = first_commit(tmp_path)
    assert _tracked(tmp_path) >= {"small.txt"} and "big.bin" not in _tracked(tmp_path)
    assert result["left_out"] == [{"path": "big.bin", "why": "large"}]


def test_an_empty_folder_still_gets_its_first_commit(tmp_path):
    first_commit(tmp_path)
    assert revision(tmp_path) != "UNBORN"


def test_a_repository_without_a_commit_keeps_its_own_ignore_file(tmp_path):
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    (tmp_path / ".gitignore").write_text("secret.txt\n")
    (tmp_path / "secret.txt").write_text("x\n")
    (tmp_path / "main.go").write_text("package main\n")
    first_commit(tmp_path)
    assert (tmp_path / ".gitignore").read_text() == "secret.txt\n"
    assert _tracked(tmp_path) == {".gitignore", "main.go"}


def test_a_folder_that_already_has_a_commit_is_left_alone(tmp_path):
    first_commit(tmp_path)
    before = revision(tmp_path)
    (tmp_path / "later.py").write_text("x = 1\n")
    assert first_commit(tmp_path)["created"] is False
    assert revision(tmp_path) == before


def test_a_folder_inside_another_repository_is_refused(tmp_path):
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    inner = tmp_path / "inner"
    inner.mkdir()
    (inner / "a.py").write_text("x\n")
    with pytest.raises(BridgeError, match="inside another Git repository"):
        first_commit(inner)
    assert revision(tmp_path) == "UNBORN"


@pytest.mark.skipif(os.name == "nt", reason="creating a symlink needs a privilege on Windows")
def test_a_link_that_leaves_the_project_is_left_out_and_one_inside_stays(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "real.txt").write_text("x\n")
    (root / "inside").symlink_to("real.txt")
    (tmp_path / "outside.txt").write_text("y\n")
    (root / "outside").symlink_to("../outside.txt")
    result = first_commit(root)
    assert "inside" in _tracked(root) and "outside" not in _tracked(root)
    assert result["left_out"] == [{"path": "outside", "why": "link"}]
