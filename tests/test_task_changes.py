"""The saved diff is shown file by file, new files included."""

import subprocess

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
    assert bridge.task_changes("demo", task) == {"recorded": False, "at": None, "files": []}
