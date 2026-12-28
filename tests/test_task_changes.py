"""The saved diff is shown file by file, new files included."""

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from ccc_mcp.core.changes import split_changes


def run(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args],
                          check=True, capture_output=True).stdout.decode()


def test_a_real_git_diff_is_cut_into_files_with_what_happened_to_each(tmp_path):
    run(tmp_path, "init", "-q")
    (tmp_path / "keep.txt").write_text("one\ntwo\n")
    (tmp_path / "gone.txt").write_text("bye\n")
    (tmp_path / "舊 名.txt").write_text("same\n" * 20)
    (tmp_path / "pic.bin").write_bytes(b"\0\1\2")
    run(tmp_path, "add", ".")
    run(tmp_path, "commit", "-qm", "i")
    (tmp_path / "keep.txt").write_text("one\n-- not a header\nthree\n")
    (tmp_path / "gone.txt").unlink()
    (tmp_path / "舊 名.txt").rename(tmp_path / "新 名.txt")
    (tmp_path / "pic.bin").write_bytes(b"\0\3")
    run(tmp_path, "add", "-A")
    diff = run(tmp_path, "diff", "HEAD", "--no-ext-diff", "--no-textconv")

    files = {item["path"]: item for item in split_changes(
        diff, ["fresh.py", "keep.txt", ".DS_Store", "big.log"],
        {"fresh.py": "a = 1\nb = 2\n", ".DS_Store": "\0x"})}

    assert {path: item["status"] for path, item in files.items()} == {
        "keep.txt": "modified", "gone.txt": "deleted", "新 名.txt": "renamed", "pic.bin": "modified",
        "fresh.py": "added", ".DS_Store": "added", "big.log": "added"}
    assert files["新 名.txt"]["old_path"] == "舊 名.txt"
    assert (files["keep.txt"]["additions"], files["keep.txt"]["deletions"]) == (2, 1)
    assert files["fresh.py"]["diff"] == "@@ -0,0 +1,2 @@\n+a = 1\n+b = 2"
    assert files["pic.bin"]["binary"] and files[".DS_Store"]["binary"] and files["big.log"]["binary"]


def test_a_line_that_only_gained_a_line_break_is_not_counted_as_changed():
    diff = ("diff --git a/.gitignore b/.gitignore\n--- a/.gitignore\n+++ b/.gitignore\n@@ -1 +1,2 @@\n"
            "-da4.exe\n\\ No newline at end of file\n+da4.exe\n+shell-lib\n\\ No newline at end of file\n")
    [file] = split_changes(diff)
    assert (file["additions"], file["deletions"]) == (1, 0)


def test_a_task_without_a_saved_diff_says_so(bridge):
    task = bridge.create_task("demo", "do a thing")["id"]
    assert bridge.task_changes("demo", task) == {"recorded": False, "at": None, "files": [], "nested": []}


def test_a_repository_inside_the_folder_is_shown_and_what_this_round_wrote_is_marked(bridge):
    """The developer edited a nested clone the project's .gitignore hides: Results showed none of it."""
    root = Path(bridge.project("demo")["root"])
    inner = root / "tools"
    inner.mkdir()
    run(inner, "init", "-q")
    (inner / "gen.sh").write_text("echo old\n")
    (inner / "gone.sh").write_text("x\n")
    (inner / "untouched.sh").write_text("same\n")
    run(inner, "add", ".")
    run(inner, "commit", "-qm", "i")
    (root / ".gitignore").write_text("tools\n")
    for path in (inner / "gen.sh", inner / "untouched.sh"):
        os.utime(path, (1_000_000_000, 1_000_000_000))          # long before the task
    task = bridge.create_task("demo", "clean the spaces")["id"]
    saved = f".memowagon/tasks/{task}/executions/EXEC-1/CHANGES.diff"
    bridge.store.execute("INSERT INTO artifacts VALUES(?,?,?,?,?)", ("demo", saved, "", "x", "now"))
    began = datetime.now(UTC)
    (inner / "gen.sh").write_text("echo new\n")
    (inner / "gone.sh").unlink()
    (inner / "new.sh").write_text("echo added\n")
    (inner / ".env").write_text("SECRET=1\n")
    bridge.store.execute(
        "INSERT INTO agent_executions(id,project_id,task_id,agent,role,context_version,instruction,adapter,options,"
        "status,package,result,created,finished) VALUES('EXEC-1','demo',?,'codex','RD',1,'do','fake','{}',"
        "'SUCCEEDED','{}',?,?,?)",
        (task, json.dumps({"diff_reference": saved}), began.isoformat(), datetime.now(UTC).isoformat()))

    shown = bridge.task_changes("demo", task)
    files = {item["path"]: item for item in shown["files"]}
    assert shown["nested"] == ["tools"]
    assert {path: (item["status"], item["this_round"]) for path, item in files.items()} == {
        "tools/gen.sh": ("modified", True), "tools/gone.sh": ("deleted", True),
        "tools/new.sh": ("added", True), "tools/.env": ("added", True)}
    assert "-echo old" in files["tools/gen.sh"]["diff"] and "+echo new" in files["tools/gen.sh"]["diff"]
    assert files["tools/.env"]["binary"] and not files["tools/.env"]["diff"]          # a secret file is only named
