import os
import sqlite3
import sys
import threading
import time

import pytest
from conftest import approve, dispatch

from ccc_mcp.adapters.agents.base import parse_report, run_process
from ccc_mcp.core.approval import confirm_local
from ccc_mcp.core.context import identifier
from ccc_mcp.infra.errors import AgentCancelled, AgentTimeout, BridgeError, PermissionDenied
from ccc_mcp.infra.security import atomic_write, comment_check, redact, safe_path
from ccc_mcp.worker import run_execution


@pytest.mark.parametrize(
    "path",
    [
        "../secret",
        "a/../../secret",
        "C:\\secret",
        "C:secret",
        "/etc/passwd",
        "a:stream",
        "..\\secret",
    ],
)
def test_path_traversal(bridge, path):
    with pytest.raises(BridgeError):
        bridge.source_ref("demo", path)


@pytest.mark.parametrize(
    "value",
    [
        "../TASK-0001",
        "TASK-0001/../other",
        "..\\TASK-0001",
        "/etc/passwd",
        "C:\\Windows",
        "TASK 0001",
        "TASK/0001",
        "",
    ],
)
def test_identifier_rejects_path_escaping_values(value):
    """Regression (P0-3): task_id/project_id gate every worktree and artifact path
    (task_worktree, save_artifact, ...) that pins a dispatched Agent's cwd inside the
    intended directory. A crafted id must never be able to smuggle a path segment."""
    with pytest.raises(BridgeError):
        identifier(value)


def test_task_worktree_rejects_a_crafted_task_id(bridge):
    with pytest.raises(BridgeError):
        bridge.task_worktree("demo", "../escape")


def test_unregistered_project(bridge):
    with pytest.raises(BridgeError, match="not registered"):
        bridge.bootstrap_project("unknown")


def test_symlink_escape(tmp_path):
    inside = tmp_path / "inside"
    inside.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = inside / "link"
    if os.name == "nt":
        # Junctions do not require Windows developer-mode symlink privileges.
        # Paths here come exclusively from pytest's temporary directory.
        import subprocess

        script = (
            "New-Item -ItemType Junction -Path '"
            + str(link).replace("'", "''")
            + "' -Target '"
            + str(outside).replace("'", "''")
            + "'"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", script], capture_output=True, check=False
        )
        if not link.exists():
            # Python's symlink may still be supported on configured hosts.
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError:
                pytest.skip("Host cannot create symlink or junction")
    else:
        link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(BridgeError):
        safe_path(inside, "link/private.txt")


def test_atomic_write_does_not_destroy_old_file(tmp_path, monkeypatch):
    target = tmp_path / "data.md"
    atomic_write(target, "old")

    def interrupted(*args):
        raise OSError("interrupted")

    monkeypatch.setattr("ccc_mcp.infra.security.os.replace", interrupted)
    with pytest.raises(OSError):
        atomic_write(target, "new")
    assert target.read_text() == "old"
    assert not list(tmp_path.glob(".bridge-*"))


def test_atomic_write_retries_transient_windows_permission_error(tmp_path, monkeypatch):
    target = tmp_path / "data.md"
    atomic_write(target, "old")

    calls = []
    real_replace = os.replace

    def flaky_replace(src, dst):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("[WinError 5] Access is denied")
        real_replace(src, dst)

    monkeypatch.setattr("ccc_mcp.infra.security.os.replace", flaky_replace)
    monkeypatch.setattr("ccc_mcp.infra.security.time.sleep", lambda seconds: None)

    atomic_write(target, "new")

    assert target.read_text() == "new"
    assert len(calls) == 3


def test_atomic_write_gives_up_after_repeated_permission_errors(tmp_path, monkeypatch):
    target = tmp_path / "data.md"
    atomic_write(target, "old")

    def always_denied(*args):
        raise PermissionError("[WinError 5] Access is denied")

    monkeypatch.setattr("ccc_mcp.infra.security.os.replace", always_denied)
    monkeypatch.setattr("ccc_mcp.infra.security.time.sleep", lambda seconds: None)

    with pytest.raises(PermissionError):
        atomic_write(target, "new")
    assert target.read_text() == "old"


def test_comment_preservation():
    old = {"x.py": b"# keep me\nx = 1  # and me\n"}
    assert comment_check(old, {"x.py": b"# keep me\nx = 2  # and me\n# additional\n"})["ok"]
    assert comment_check(old, {"x.py": b"# rewritten\nx = 2  # and me\n"})["violations"] == ["x.py"]
    assert comment_check(old, {})["violations"] == ["x.py"]
    assert comment_check({"x.js": b"// keep\n"}, {"x.js": b"// change\n"})["requires_human_review"]


def test_comment_check_handles_git_text_line_endings():
    assert comment_check({"README.md": b"# keep\n"}, {"README.md": b"# keep\r\n"})["ok"]
    assert comment_check({"x.js": b"// keep\r\n"}, {"x.js": b"// keep\n"})["ok"]
    assert comment_check({"x.js": b"// keep\n"}, {"x.js": b"// changed\r\n"})[
        "requires_human_review"
    ]
    assert comment_check({"x.bin": b"\0a\n"}, {"x.bin": b"\0a\r\n"})["requires_human_review"]
    assert comment_check({"x.bin": b"\xff\n"}, {"x.bin": b"\xff\r\n"})["requires_human_review"]


def test_immutable_decisions_database(bridge, human):
    bridge.create_task("demo", "requirement")
    approve(bridge)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        bridge.store.execute("UPDATE decisions SET status='Rejected'")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        bridge.store.execute("DELETE FROM context_versions")


def test_noninteractive_approval_rejected():
    with pytest.raises(PermissionDenied, match="interactive"):
        confirm_local("Approve", "TASK-0001")


def test_secret_filters_and_context_rejection(bridge):
    for text in [
        "password=hello",
        "token: abcdef",
        "sk-abcdefghijklmnopqrstuvwxyz",
        "Bearer abc.def.123",
        "-----BEGIN PRIVATE KEY-----\nvery private\n-----END PRIVATE KEY-----",
    ]:
        assert "REDACTED" in redact(text)
    with pytest.raises(BridgeError, match="secret"):
        bridge.create_task("demo", "use sk-abcdefghijklmnopqrstuvwxyz123456 here")


def test_subprocess_timeout_and_cancel(tmp_path):
    command = [sys.executable, "-c", "import time; time.sleep(10)"]
    with pytest.raises(AgentTimeout):
        run_process(command, tmp_path, "", 0.1, lambda: False)
    with pytest.raises(AgentCancelled):
        run_process(command, tmp_path, "", 10, lambda: True)


def test_invalid_structured_output():
    with pytest.raises(BridgeError, match="invalid structured"):
        parse_report("not JSON")


def test_worker_lease_not_marked_interrupted(bridge):
    bridge.create_task("demo", "Analyze")
    queued = dispatch(bridge, fake_delay=0.5)
    thread = threading.Thread(target=run_execution, args=(bridge, queued["execution_id"]))
    thread.start()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if bridge.get_task_result("demo", "TASK-0001")[-1]["status"] == "RUNNING":
            break
        time.sleep(0.01)
    assert bridge.recover_workers("demo")["interrupted_executions"] == []
    bridge.cancel_task("demo", "TASK-0001")
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert bridge.get_task_result("demo", "TASK-0001")[-1]["status"] == "CANCELLED"


def test_ai_output_blocks_real_credentials_but_not_ordinary_code():
    from ccc_mcp.infra.security import reject_credentials

    ordinary = [
        {"summary": "Reads token = os.getenv('DISCORD_TOKEN') and password: ask the user"},
        "+    token = settings.discord_token\n+    secret = None\n+    api_key: str = Field(...)",
        'password = "<redacted>"  # filled in at deploy time',
        {"findings": ["token: 缺少時不發送", "webhook_url = config.DISCORD_WEBHOOK_URL"]},
    ]
    for value in ordinary:
        reject_credentials(value)
    real = [
        {"summary": "key sk-" + "a1" * 15},
        "+API_KEY = 'a1b2c3d4e5f6g7h8i9j0k1'",
        {"note": 'secret: "Zx9Qw8Er7Ty6Ui5Op4As3"'},
        "https://discord.com/api/webhooks/123456789012/" + "AbCdEf-" * 5,
        "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----",
        "token=ghp_" + "a" * 36,
    ]
    for value in real:
        with pytest.raises(BridgeError, match="secret"):
            reject_credentials(value)


def test_ai_report_mentioning_token_variables_is_saved_not_failed(bridge):
    from conftest import dispatch

    bridge.create_task("demo", "讓 Discord 發報在沒有名單時也通知")
    execution = dispatch(bridge, "SA")["execution_id"]
    report = {
        "summary": "設定檔用 token = os.getenv('DISCORD_TOKEN')，password: 由部署環境提供",
        "findings": ["webhook_token = settings.webhook_token"],
        "risks": [],
        "next_action": "讀取 secret: 不要寫進程式",
        "context_updates": [],
    }
    bridge.finish_execution(execution, report=report)
    row = bridge.store.one("SELECT status, error FROM agent_executions WHERE id=?", (execution,))
    assert (row["status"], row["error"]) == ("SUCCEEDED", None)


GO_BEFORE = (b'// Package notes keeps notes.\npackage notes\n\n/* Limit is the most allowed.\n * Do not raise it.\n */\n'
             b'const Limit = 3 // per run\nvar url = "http://not-a-comment"\nvar raw = `/* not one either */`\n'
             b"var slash = '/'\n")


def test_a_go_file_that_keeps_its_comments_needs_nobody_to_look():
    after = (b'// Package notes keeps notes.\npackage notes\n\n/*\n\tLimit is the most allowed.\n\tDo not raise it.\n*/\n'
             b'const Limit = 4 // per run\n// Added later.\nvar url = "https://other"\nvar raw = `x`\n'
             b"var slash = '\\\\'\n")
    assert comment_check({"n.go": GO_BEFORE}, {"n.go": after}) == {
        "ok": True, "violations": [], "requires_human_review": []}


def test_a_go_comment_that_is_gone_stops_for_a_person_and_is_named():
    after = GO_BEFORE.replace(b" * Do not raise it.\n", b"").replace(b" // per run", b"")
    result = comment_check({"n.go": GO_BEFORE}, {"n.go": after})
    assert result["requires_human_review"] == ["n.go"] and result["violations"] == [], result
    assert sorted(result["removed"]["n.go"]) == ["Do not raise it.", "per run"], result
    # a deleted file loses all of them; a file that cannot be read as Go is for a person to judge
    assert comment_check({"n.go": GO_BEFORE}, {})["requires_human_review"] == ["n.go"]
    # a result that cannot be read as Go is never called fine, even when the old file had nothing to lose
    assert comment_check({"n.go": b"x := 1\n"}, {"n.go": b'x := "unterminated\n'})["requires_human_review"] == ["n.go"]
    assert comment_check({"n.go": b"// a\n"}, {"n.go": b"/* never closed\n"})["requires_human_review"] == ["n.go"]
