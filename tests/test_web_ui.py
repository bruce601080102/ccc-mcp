"""Tests for interfaces/web.py: the local-only `ccc-mcp ui` console.

Covers the token-gated trust boundary, the add/create+enable-write combined
flow, that an existing read-only project is never silently upgraded, and that
delete/clear-history still require the exact typed confirmation text — all
through the real Starlette app, calling the same core bridge methods the CLI
and MCP server use.
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from ccc_mcp import __version__
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.web import create_app

TOKEN = "test-session-token"


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "home", token=TOKEN)
    return TestClient(app, headers={"X-CCC-UI-Token": TOKEN})


def mkrepo(tmp_path, name):
    repo = tmp_path / name
    repo.mkdir()
    (repo / "README.md").write_text("x", encoding="utf-8")
    return repo


def test_session_reports_running_package_version(client):
    response = client.get("/api/session")
    assert response.status_code == 200
    assert response.json()["version"] == __version__


def test_a_newer_version_on_pypi_is_offered_and_installed(client, monkeypatch):
    from ccc_mcp.adapters import self_update

    monkeypatch.setitem(self_update._cache, "at", 0.0)
    assert client.get("/api/version").json()["newer"] is False          # the tests never ask PyPI
    monkeypatch.delenv("CCC_MCP_UPDATE_CHECK")
    monkeypatch.setattr(self_update, "fetch_latest", lambda: "999.0.0")
    monkeypatch.setattr(self_update, "install_kind", lambda: "pip")
    info = client.get("/api/version").json()
    assert (info["current"], info["latest"], info["newer"], info["can_update"]) == (__version__, "999.0.0", True, True)
    assert info["command"] == "pip install --upgrade memowagon"

    assert self_update.update(running_work=2) == {"ok": False, "reason": "busy", "running": 2}
    ran = []
    monkeypatch.setattr(self_update, "update_command", lambda kind, latest: ran.append(latest) or [sys.executable, "-c", "pass"])
    assert client.post("/api/version/update", json={}).json()["ok"] is True
    assert ran == ["999.0.0"]
    monkeypatch.setattr(self_update, "update_command", lambda kind, latest: [sys.executable, "-c", "raise SystemExit('no network')"])
    failed = client.post("/api/version/update", json={}).json()
    assert (failed["ok"], failed["reason"], "no network" in failed["detail"]) == (False, "failed", True)


def test_a_copy_run_from_source_is_never_updated_by_the_console():
    from ccc_mcp.adapters import self_update

    assert self_update.update_command("source", "9.9.9") is None
    assert self_update.shown_command("source", "9.9.9") == "git pull"
    assert self_update.is_newer("0.10.0", "0.9.9") and not self_update.is_newer("0.3.1", "0.3.1")
    assert not self_update.is_newer(None, "0.3.1")


def test_restart_endpoint_sends_a_step_workflow_back_and_is_token_gated(tmp_path, client, human):
    repo = mkrepo(tmp_path, "redo")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "redo"}).status_code == 200
    bridge = client.app.state.bridge
    bridge.authorize_project_local("redo")
    bridge.configure_workflow("redo", "life")
    task_id = bridge.start_project_request("redo", "Plan a trip")["workstream"]["id"]
    base = f"/api/projects/redo/tasks/{task_id}"

    sent = client.post(f"{base}/restart", json={"step": 0, "content": "Start again, shorter"})
    assert sent.status_code == 200
    assert sent.json()["role"] == "PA" and sent.json()["greeting"]
    events = client.get(f"{base}/timeline").json()["events"]
    assert next(e for e in events if e["event_type"] == "role_returned")["role"] == "PA"

    assert client.post(f"{base}/restart", json={"step": 99, "content": "x"}).status_code == 400
    assert client.post(f"{base}/restart", json={"step": 0, "content": " "}).status_code == 400
    assert TestClient(client.app).post(f"{base}/restart", json={"step": 0, "content": "x"}).status_code == 401


def test_task_status_remains_available_while_project_is_locked(tmp_path, client):
    repo = mkrepo(tmp_path, "busy")
    added = client.post("/api/projects/add", json={"path": str(repo), "id": "busy"})
    assert added.status_code == 200
    bridge = client.app.state.bridge
    bridge.create_task("busy", "新增 API", ["API 回傳 200"])

    with bridge.lock("busy"):
        response = client.get("/api/projects/busy/tasks/TASK-0001")

    assert response.status_code == 200
    assert response.json()["brief"]["task_id"] == "TASK-0001"


def test_task_conversation_endpoints_are_persistent_and_token_gated(tmp_path, client):
    repo = mkrepo(tmp_path, "conversation")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "conversation"}).status_code == 200
    bridge = client.app.state.bridge
    task_id = bridge.create_task("conversation", "Fix the parser")["id"]
    base = f"/api/projects/conversation/tasks/{task_id}"
    message = "Use the existing <script>alert(1)</script> function"
    assert client.post(f"{base}/messages", json={"content": message, "pause": True}).status_code == 200
    assert client.get(base).json()["brief"]["control"]["status"] == "PAUSED"
    events = client.get(f"{base}/timeline").json()["events"]
    assert next(e for e in events if e["event_type"] == "user_message")["summary"] == message
    assert client.post(f"{base}/resume", json={}).status_code == 200
    assert client.post(f"{base}/stop", json={"reason": "Wrong goal"}).json()["status"] == "CANCELLED"
    assert client.get(base).json()["brief"]["control"]["stop_reason"] == "Wrong goal"
    assert client.post(f"{base}/messages", json={"content": "late"}).status_code == 400
    no_token = TestClient(client.app)
    for path in (base, f"{base}/timeline", f"{base}/artifacts"):
        assert no_token.get(path).status_code == 401
    for path in ("pause", "resume", "stop", "messages"):
        assert no_token.post(f"{base}/{path}", json={}).status_code == 401
    assert client.get("/api/projects/missing/tasks/TASK-0001/timeline").status_code == 400


def test_a_finished_task_can_be_deleted_from_the_console_but_a_running_one_cannot(tmp_path, client):
    repo = mkrepo(tmp_path, "removal")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "removal"}).status_code == 200
    bridge = client.app.state.bridge
    task_id = bridge.create_task("removal", "Fix the parser")["id"]
    base = f"/api/projects/removal/tasks/{task_id}"

    assert client.post(f"{base}/delete", json={}).status_code == 400
    assert [t["id"] for t in client.get("/api/projects/removal/tasks").json()] == [task_id]

    assert client.post(f"{base}/stop", json={"reason": "not needed"}).status_code == 200
    assert TestClient(client.app).post(f"{base}/delete", json={}).status_code == 401
    assert client.post(f"{base}/delete", json={}).json() == {"deleted": task_id}

    assert client.get("/api/projects/removal/tasks").json() == []
    assert client.get(base).status_code == 400
    assert bridge.create_task("removal", "Next thing")["id"] == "TASK-0002"


def test_remove_project_keeps_folder_by_default_and_checks_confirmation(tmp_path, client):
    repo = mkrepo(tmp_path, "removable")
    assert (
        client.post("/api/projects/add", json={"path": str(repo), "id": "removable"}).status_code
        == 200
    )
    preview = client.get("/api/projects/removable/remove-preview").json()
    assert preview["challenge"] == "REMOVE removable"
    assert "project folder" in preview["description_en"]
    assert "without an archive" in preview["description_en"]
    assert "backed up under archives" in preview["description_en_keep_records"]
    client.app.state.bridge.create_task("removable", "Old task")
    denied = client.post("/api/projects/removable/remove", json={"confirm": "wrong"})
    assert denied.status_code == 400
    assert client.get("/api/projects").json()
    result = client.post(
        "/api/projects/removable/remove",
        json={"confirm": preview["challenge"]},
    )
    assert result.status_code == 200, result.text
    assert result.json()["files_deleted"] is False
    assert result.json()["records_retained"] is False
    assert result.json()["archive"] is None
    assert repo.exists()
    assert client.get("/api/projects").json() == []
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "removable"}).status_code == 200
    assert client.get("/api/projects/removable/tasks").json() == []


def test_remove_project_can_explicitly_keep_records(tmp_path, client):
    repo = mkrepo(tmp_path, "retained")
    client.post("/api/projects/add", json={"path": str(repo), "id": "retained"})
    client.app.state.bridge.create_task("retained", "Old task")
    response = client.post("/api/projects/retained/remove", json={"confirm": "REMOVE retained", "keep_records": True})
    assert response.status_code == 200, response.text
    assert response.json()["records_retained"] is True
    assert (Path(response.json()["archive"]) / "project-metadata").exists()
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "retained"}).status_code == 200
    assert client.get("/api/projects/retained/tasks").json() == []


def test_remove_project_rejects_non_boolean_keep_records(tmp_path, client):
    repo = mkrepo(tmp_path, "invalid-retention")
    client.post("/api/projects/add", json={"path": str(repo), "id": "invalid-retention"})
    response = client.post(
        "/api/projects/invalid-retention/remove",
        json={"confirm": "REMOVE invalid-retention", "keep_records": "false"},
    )
    assert response.status_code == 400
    assert client.get("/api/projects/invalid-retention/tasks").status_code == 200


def test_remove_project_delete_folder_requires_separate_challenge(tmp_path, client):
    repo = mkrepo(tmp_path, "removable")
    client.post("/api/projects/add", json={"path": str(repo), "id": "removable"})
    preview = client.get("/api/projects/removable/remove-preview?delete_files=true").json()
    assert preview["challenge"] == "REMOVE FILES removable"
    denied = client.post(
        "/api/projects/removable/remove",
        json={"confirm": "REMOVE removable", "delete_files": True},
    )
    assert denied.status_code == 400
    assert repo.exists()
    result = client.post(
        "/api/projects/removable/remove",
        json={"confirm": preview["challenge"], "delete_files": True},
    )
    assert result.status_code == 200, result.text
    assert result.json()["files_deleted"] is True
    assert not repo.exists()


# --- Trust boundary --------------------------------------------------------


def test_api_requires_the_session_token(tmp_path):
    app = create_app(tmp_path / "home", token=TOKEN)
    anonymous = TestClient(app)
    assert anonymous.get("/api/projects").status_code == 401
    assert anonymous.get("/api/projects", headers={"X-CCC-UI-Token": "wrong"}).status_code == 401
    assert anonymous.get("/api/projects", headers={"X-CCC-UI-Token": TOKEN}).status_code == 200


def test_static_shell_is_served_without_a_token(tmp_path):
    app = create_app(tmp_path / "home", token=TOKEN)
    anonymous = TestClient(app)
    resp = anonymous.get("/")
    assert resp.status_code == 200
    assert "MemoWagon" in resp.text
    assert anonymous.get("/i18n.js").status_code == 200


def test_each_launch_gets_its_own_random_token(tmp_path):
    first = create_app(tmp_path / "home1")
    second = create_app(tmp_path / "home2")
    assert first.state.ui_token != second.state.ui_token
    assert len(first.state.ui_token) > 20


# --- Add / create a project, combined with enable-write --------------------


def test_add_project_is_read_only_by_default(tmp_path, client):
    repo = mkrepo(tmp_path, "proj1")
    resp = client.post("/api/projects/add", json={"path": str(repo), "id": "demo1"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == "demo1"
    listed = client.get("/api/projects").json()
    assert listed[0]["access"]["mode"] == "read-only"


def test_add_project_with_enable_write_needs_the_exact_typed_project_id(tmp_path, client):
    repo = mkrepo(tmp_path, "proj2")
    resp = client.post(
        "/api/projects/add",
        json={"path": str(repo), "id": "demo2", "enable_write": True, "confirm": "not-the-id"},
    )
    assert resp.status_code == 400
    # Registration itself still happened; only the write grant was refused.
    access = client.get("/api/projects").json()[0]["access"]
    assert access["mode"] == "read-only"


def test_add_project_with_enable_write_and_matching_confirm_grants_write_in_one_call(
    tmp_path, client
):
    repo = mkrepo(tmp_path, "proj3")
    resp = client.post(
        "/api/projects/add",
        json={"path": str(repo), "id": "demo3", "enable_write": True, "confirm": "demo3"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["access"]["mode"] == "read-write"


@pytest.mark.parametrize("available", [(), ("claude",), ("codex", "claude"), ("gemini",)])
def test_console_team_uses_only_signed_in_tools(tmp_path, client, monkeypatch, available):
    monkeypatch.setattr("ccc_mcp.interfaces.web.provider_login_status", lambda: {
        name: {"installed": True, "logged_in": name in available} for name in ("codex", "claude", "gemini")
    })
    created = client.post("/api/projects/create", json={
        "id": "first", "path": str(tmp_path / "first"), "auto_team": True,
    })
    assert created.status_code == 200, created.text
    bridge = client.app.state.bridge
    roles = bridge.get_project_settings("first")["roles"]
    assert {role["provider"] for role in roles.values()} == set(available or ("chatgpt",))
    assert bridge.get_project_access("first")["mode"] == "read-only"
    bridge.save_workflow("first", ["RD"], name="Build", select=True)
    bridge.configure_workflow_selection("first", "fixed")
    for route, role in [("task", "RD"), ("goal", "SA")]:
        response = client.post("/api/projects/first/work/provider", json={"route": route, "requirement": "Build"})
        assert response.json()["provider"] == roles[role]["provider"]
    assert not bridge.list_tasks("first") and not bridge.list_goals("first")


def test_default_projects_directory_keeps_existing_legacy_folder(client):
    bridge = client.app.state.bridge
    assert bridge.projects_directory().name == "memowagon-projects"
    previous = bridge.home.parent / "ccc-mcp-projects"
    previous.mkdir()
    assert bridge.projects_directory() == previous
    old = bridge.home.parent / "ccc-mcpProjects"
    old.mkdir()
    assert bridge.projects_directory() == old


def test_create_project_with_enable_write(tmp_path, client):
    resp = client.post(
        "/api/projects/create",
        json={
            "id": "created1",
            "path": str(tmp_path / "newroot"),
            "enable_write": True,
            "confirm": "created1",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["access"]["mode"] == "read-write"


# --- An existing read-only project is never silently upgraded --------------


def test_existing_readonly_project_stays_readonly_until_explicit_authorize_call(tmp_path, client):
    repo = mkrepo(tmp_path, "proj4")
    client.post("/api/projects/add", json={"path": str(repo), "id": "demo4"})
    # Merely reading the project, its settings or the authorize preview text
    # must never change its access mode.
    client.get("/api/projects")
    preview = client.get("/api/projects/demo4/authorize-preview").json()
    assert preview["challenge"] == "demo4"
    assert "demo4" in preview["description"]
    client.get("/api/projects/demo4/settings")
    access = client.get("/api/projects").json()[0]["access"]
    assert access["mode"] == "read-only"

    resp = client.post("/api/projects/demo4/authorize", json={"confirm": "demo4"})
    assert resp.status_code == 200
    assert resp.json()["mode"] == "read-write"


def test_authorize_wrong_confirmation_text_does_not_grant_write(tmp_path, client):
    repo = mkrepo(tmp_path, "proj5")
    client.post("/api/projects/add", json={"path": str(repo), "id": "demo5"})
    resp = client.post("/api/projects/demo5/authorize", json={"confirm": "demo5x"})
    assert resp.status_code == 400
    assert client.get("/api/projects").json()[0]["access"]["mode"] == "read-only"


def test_revoke_needs_no_confirmation_and_is_idempotent(tmp_path, client):
    repo = mkrepo(tmp_path, "proj6")
    client.post(
        "/api/projects/add",
        json={"path": str(repo), "id": "demo6", "enable_write": True, "confirm": "demo6"},
    )
    assert client.post("/api/projects/demo6/revoke").json()["mode"] == "read-only"
    # Revoking an already read-only project is a harmless no-op.
    assert client.post("/api/projects/demo6/revoke").json()["mode"] == "read-only"


# --- Destructive actions: clear-history and delete --------------------------


def test_clear_history_requires_the_exact_typed_challenge(tmp_path, client):
    repo = mkrepo(tmp_path, "proj7")
    client.post("/api/projects/add", json={"path": str(repo), "id": "demo7"})
    preview = client.get("/api/projects/demo7/clear-history-preview").json()
    assert preview["challenge"] == "CLEAR HISTORY demo7"

    refused = client.post("/api/projects/demo7/clear-history", json={"confirm": "nope"})
    assert refused.status_code == 400

    done = client.post("/api/projects/demo7/clear-history", json={"confirm": "CLEAR HISTORY demo7"})
    assert done.status_code == 200
    assert done.json()["history_cleared"] is True
    assert done.json()["project_files_deleted"] is False


def test_delete_requires_the_exact_typed_challenge_and_never_touches_disk(tmp_path, client):
    repo = mkrepo(tmp_path, "proj8")
    client.post("/api/projects/add", json={"path": str(repo), "id": "demo8"})
    preview = client.get("/api/projects/demo8/delete-preview").json()
    assert preview["challenge"] == "DELETE demo8"

    refused = client.post("/api/projects/demo8/delete", json={"confirm": "DELETE wrong"})
    assert refused.status_code == 400
    assert any(p["id"] == "demo8" for p in client.get("/api/projects").json())

    done = client.post("/api/projects/demo8/delete", json={"confirm": "DELETE demo8"})
    assert done.status_code == 200
    assert not any(p["id"] == "demo8" for p in client.get("/api/projects").json())
    assert repo.exists()
    assert (repo / "README.md").exists()


def test_delete_refuses_while_project_is_still_read_write(tmp_path, client):
    repo = mkrepo(tmp_path, "proj9")
    client.post(
        "/api/projects/add",
        json={"path": str(repo), "id": "demo9", "enable_write": True, "confirm": "demo9"},
    )
    resp = client.post("/api/projects/demo9/delete", json={"confirm": "DELETE demo9"})
    assert resp.status_code == 400
    assert "revoke" in resp.json()["error"].lower()


# --- Path safety for the folder browser -------------------------------------


def test_browse_rejects_a_relative_path(tmp_path, client):
    resp = client.get("/api/browse", params={"path": "relative/path"})
    assert resp.status_code == 400


def test_browse_lists_directories_only_never_file_contents(tmp_path, client):
    d = tmp_path / "root"
    d.mkdir()
    (d / "sub").mkdir()
    (d / "file.txt").write_text("secret contents", encoding="utf-8")
    resp = client.get("/api/browse", params={"path": str(d)})
    assert resp.status_code == 200
    body = resp.json()
    assert body["directories"] == ["sub"]
    assert "secret contents" not in resp.text


# --- Settings -----------------------------------------------------------------


def test_config_endpoints_round_trip(tmp_path, client):
    repo = mkrepo(tmp_path, "proj10")
    client.post("/api/projects/add", json={"path": str(repo), "id": "demo10"})

    resp = client.post("/api/projects/demo10/config/language", json={"language": "en"})
    assert resp.status_code == 200
    assert client.get("/api/projects/demo10/settings").json()["editable"]["language"] == "en"

    resp = client.post(
        "/api/projects/demo10/config/test-command",
        json={"command": ["python", "-m", "pytest", "-q"]},
    )
    assert resp.status_code == 200
    settings = client.get("/api/projects/demo10/settings").json()
    assert settings["editable"]["test_command"] == ["python", "-m", "pytest", "-q"]


# --- Tasks (read-only) --------------------------------------------------------


def test_tasks_list_is_empty_for_a_fresh_project(tmp_path, client):
    repo = mkrepo(tmp_path, "proj11")
    client.post("/api/projects/add", json={"path": str(repo), "id": "demo11"})
    resp = client.get("/api/projects/demo11/tasks")
    assert resp.status_code == 200
    assert resp.json() == []


def test_unknown_project_returns_a_client_error_not_a_crash(tmp_path, client):
    resp = client.get("/api/projects/does-not-exist/tasks")
    assert resp.status_code == 400
    assert "error" in resp.json()


# --- Connect (ChatGPT Tunnel) -------------------------------------------------
#
# The subprocess-lifecycle tests below drive `ConnectionManager` directly with
# `await`, on pytest-asyncio's one function-scoped event loop. Starlette's
# `TestClient` spins up a fresh portal/event loop per call, which tears down any
# background `asyncio.create_task` left over from a previous call — fine for the
# synchronous bridge-method endpoints elsewhere in this file, but wrong for a
# genuinely long-lived background subprocess, so this part tests the manager's
# real async behavior instead of going through repeated HTTP round trips.

TUNNEL = "tunnel_" + "c" * 32


def test_connect_status_reports_disconnected_by_default(tmp_path, client):
    resp = client.get("/api/connect/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["state"] == "disconnected"
    assert body["tunnel_id"] is None
    assert body["remembered_tunnels"] == []
    # provider login status is its own endpoint (shells out to codex/claude, can take
    # a perceptible moment) so it never blocks the fast, local-only status payload.
    assert "providers" not in body


def test_connect_providers_is_a_separate_fast_path_endpoint(tmp_path, client):
    resp = client.get("/api/connect/providers")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["providers"]) == {"codex", "claude", "gemini"}
    for info in body["providers"].values():
        assert set(info) == {"installed", "logged_in", "hint"}


def test_connect_start_without_any_key_is_refused(tmp_path, client):
    resp = client.post("/api/connect/start", json={"tunnel_id": TUNNEL})
    assert resp.status_code == 400
    assert "key" in resp.json()["error"].lower()


def _fake_prepared(tmp_path, body="print('ready', flush=True)\nimport time\ntime.sleep(3)\n"):

    client_script = tmp_path / "fake-tunnel-client"
    client_script.write_text(f"#!{sys.executable}\n{body}")
    client_script.chmod(0o755)
    profile_dir = tmp_path / "tunnel"
    profile_dir.mkdir(exist_ok=True)
    return {
        "client": client_script,
        "profile": "fake-profile",
        "profile_dir": profile_dir,
        "env": dict(os.environ),
    }


@pytest.mark.skipif(sys.platform == "win32", reason="relies on a POSIX shebang script")
async def test_connection_manager_start_and_stop_lifecycle(tmp_path):
    from ccc_mcp.interfaces.web import ConnectionManager

    prepared = _fake_prepared(tmp_path)
    manager = ConnectionManager()
    await manager.start(
        prepared["client"], prepared["profile"], prepared["profile_dir"], prepared["env"], TUNNEL
    )
    assert manager.status() == {"state": "connected", "tunnel_id": TUNNEL, "error": None}

    await manager.stop()
    assert manager.status()["state"] == "disconnected"


@pytest.mark.skipif(sys.platform == "win32", reason="relies on a POSIX shebang script")
async def test_connection_manager_refuses_a_second_connection_while_one_is_live(tmp_path):
    from ccc_mcp.interfaces.web import ConnectionManager

    prepared = _fake_prepared(tmp_path)
    manager = ConnectionManager()
    await manager.start(
        prepared["client"], prepared["profile"], prepared["profile_dir"], prepared["env"], TUNNEL
    )
    with pytest.raises(BridgeError, match="stop"):
        await manager.start(
            prepared["client"],
            prepared["profile"],
            prepared["profile_dir"],
            prepared["env"],
            TUNNEL,
        )
    await manager.stop()


@pytest.mark.skipif(sys.platform == "win32", reason="relies on a POSIX shebang script")
async def test_connection_manager_captures_subprocess_output(tmp_path):
    from ccc_mcp.interfaces.web import ConnectionManager

    prepared = _fake_prepared(tmp_path, body="print('hello from tunnel-client', flush=True)\n")
    manager = ConnectionManager()
    await manager.start(
        prepared["client"], prepared["profile"], prepared["profile_dir"], prepared["env"], TUNNEL
    )
    for _ in range(50):
        if manager.log:
            break
        await asyncio.sleep(0.1)
    assert "hello from tunnel-client" in list(manager.log)
    await manager.stop()


@pytest.mark.skipif(sys.platform == "win32", reason="relies on a POSIX shebang script")
async def test_connection_manager_redacts_runtime_key_from_output(tmp_path):
    from ccc_mcp.interfaces.web import ConnectionManager

    prepared = _fake_prepared(tmp_path, body="print('secret=sk-private', flush=True)\n")
    prepared["env"]["CONTROL_PLANE_API_KEY"] = "sk-private"
    manager = ConnectionManager()
    await manager.start(
        prepared["client"], prepared["profile"], prepared["profile_dir"], prepared["env"], TUNNEL
    )
    for _ in range(50):
        if manager.log:
            break
        await asyncio.sleep(0.1)
    assert "sk-private" not in "\n".join(manager.log)
    assert "[REDACTED]" in "\n".join(manager.log)
    await manager.stop()


@pytest.mark.skipif(sys.platform == "win32", reason="relies on a POSIX shebang script")
async def test_connection_manager_reports_error_state_on_nonzero_exit(tmp_path):
    from ccc_mcp.interfaces.web import ConnectionManager

    prepared = _fake_prepared(tmp_path, body="import sys; sys.exit(3)\n")
    manager = ConnectionManager()
    await manager.start(
        prepared["client"], prepared["profile"], prepared["profile_dir"], prepared["env"], TUNNEL
    )
    for _ in range(50):
        if manager.state != "connected":
            break
        await asyncio.sleep(0.1)
    assert manager.state == "error"
    assert "3" in manager.error


@pytest.mark.skipif(sys.platform == "win32", reason="relies on a POSIX shebang script")
async def test_provider_login_manager_captures_output_and_settles_on_success(tmp_path):
    from ccc_mcp.interfaces.web import ProviderLoginManager

    script = tmp_path / "fake-codex"
    script.write_text(f"#!{sys.executable}\nprint('open https://example.test/auth', flush=True)\n")
    script.chmod(0o755)
    manager = ProviderLoginManager("codex")
    await manager.start(str(script))
    for _ in range(50):
        if manager.state != "running":
            break
        await asyncio.sleep(0.1)
    assert manager.state == "success"
    assert any("https://example.test/auth" in line for line in manager.log)


@pytest.mark.skipif(sys.platform == "win32", reason="relies on a POSIX shebang script")
async def test_provider_login_manager_refuses_a_second_login_while_one_is_running(tmp_path):
    from ccc_mcp.interfaces.web import ProviderLoginManager

    script = tmp_path / "fake-codex"
    script.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(3)\n")
    script.chmod(0o755)
    manager = ProviderLoginManager("codex")
    await manager.start(str(script))
    with pytest.raises(BridgeError, match="already in progress"):
        await manager.start(str(script))
    await manager.cancel()


@pytest.mark.skipif(sys.platform == "win32", reason="relies on a POSIX shebang script")
async def test_provider_login_manager_relays_stdin_to_the_subprocess(tmp_path):
    from ccc_mcp.interfaces.web import ProviderLoginManager

    script = tmp_path / "fake-claude"
    script.write_text(
        f"#!{sys.executable}\n"
        "paste = input()\n"
        "print('got: ' + paste, flush=True)\n"
    )
    script.chmod(0o755)
    manager = ProviderLoginManager("claude")
    await manager.start(str(script))
    await manager.send_input("ABC-123")
    for _ in range(50):
        if manager.state != "running":
            break
        await asyncio.sleep(0.1)
    assert manager.state == "success"
    assert "got: ABC-123" in list(manager.log)


@pytest.mark.skipif(sys.platform == "win32", reason="relies on a POSIX shebang script")
async def test_provider_login_manager_cancel_stops_the_subprocess(tmp_path):
    from ccc_mcp.interfaces.web import ProviderLoginManager

    script = tmp_path / "fake-codex"
    script.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(10)\n")
    script.chmod(0o755)
    manager = ProviderLoginManager("codex")
    await manager.start(str(script))
    await manager.cancel()
    assert manager.state == "idle"
    assert manager.process.returncode is not None


def test_provider_login_endpoints_reject_an_unsupported_provider(tmp_path, client):
    assert client.post("/api/connect/providers/grok/install").status_code == 400
    assert client.post("/api/connect/providers/grok/uninstall").status_code == 400
    assert client.post("/api/connect/providers/grok/login").status_code == 400
    assert client.get("/api/connect/providers/grok/login").status_code == 400


def test_provider_install_endpoint_calls_ensure_installed(tmp_path, client, monkeypatch):
    import ccc_mcp.interfaces.web as web_module

    calls = []
    monkeypatch.setattr(web_module, "ensure_installed", lambda provider: calls.append(provider) or "/usr/local/bin/codex")
    resp = client.post("/api/connect/providers/codex/install")
    assert resp.status_code == 200
    assert resp.json() == {"provider": "codex", "path": "/usr/local/bin/codex"}
    assert calls == ["codex"]


def test_provider_uninstall_endpoint_calls_uninstall_provider(tmp_path, client, monkeypatch):
    import ccc_mcp.interfaces.web as web_module

    monkeypatch.setattr(
        web_module,
        "uninstall_provider",
        lambda provider: {"provider": provider, "uninstalled": True, "still_present": False, "hint": None},
    )
    resp = client.post("/api/connect/providers/claude/uninstall")
    assert resp.status_code == 200
    assert resp.json()["uninstalled"] is True


def test_provider_login_start_requires_the_cli_to_be_installed_first(tmp_path, client, monkeypatch):
    import ccc_mcp.interfaces.web as web_module

    monkeypatch.setattr(
        web_module, "native_executable", lambda provider: (_ for _ in ()).throw(BridgeError("missing"))
    )
    resp = client.post("/api/connect/providers/codex/login")
    assert resp.status_code == 400
    assert "install" in resp.json()["error"].lower()


def test_provider_login_start_delegates_to_the_managers_start(tmp_path, client, monkeypatch):
    # A real TestClient call (without entering it as a `with` context manager) spins
    # up its own event loop per request — nothing keeps a background asyncio task
    # (the login subprocess reader) alive between separate calls the way the real,
    # single-loop `ccc-mcp ui` server does. ProviderLoginManager's own subprocess
    # handling is covered directly in the async tests above; here we only check
    # that the endpoint resolves the installed path and calls manager.start with it.
    import ccc_mcp.interfaces.web as web_module

    monkeypatch.setattr(web_module, "native_executable", lambda provider: "/usr/local/bin/codex")
    manager = client.app.state.provider_login_managers["codex"]
    calls = []

    async def fake_start(path):
        calls.append(path)
        manager.state = "running"

    monkeypatch.setattr(manager, "start", fake_start)
    resp = client.post("/api/connect/providers/codex/login")
    assert resp.status_code == 200
    assert resp.json()["state"] == "running"
    assert calls == ["/usr/local/bin/codex"]


def test_provider_login_status_reports_the_managers_state(tmp_path, client):
    manager = client.app.state.provider_login_managers["claude"]
    manager.state = "failed"
    manager.error = "claude login exited with code 1"
    manager.log.append("open https://example.test/auth")
    resp = client.get("/api/connect/providers/claude/login")
    assert resp.status_code == 200
    assert resp.json() == {
        "provider": "claude",
        "state": "failed",
        "error": "claude login exited with code 1",
        "log": ["open https://example.test/auth"],
    }


def test_provider_login_input_delegates_to_the_managers_send_input(tmp_path, client, monkeypatch):
    manager = client.app.state.provider_login_managers["codex"]
    received = []

    async def fake_send_input(text):
        received.append(text)

    monkeypatch.setattr(manager, "send_input", fake_send_input)
    resp = client.post("/api/connect/providers/codex/login/input", json={"text": "ABC-123"})
    assert resp.status_code == 200
    assert received == ["ABC-123"]


def test_provider_login_cancel_delegates_to_the_managers_cancel(tmp_path, client, monkeypatch):
    manager = client.app.state.provider_login_managers["codex"]
    cancelled = []

    async def fake_cancel():
        cancelled.append(True)
        manager.state = "idle"

    monkeypatch.setattr(manager, "cancel", fake_cancel)
    resp = client.post("/api/connect/providers/codex/login/cancel")
    assert resp.status_code == 200
    assert resp.json()["state"] == "idle"
    assert cancelled == [True]


def test_connect_start_passes_remember_through_to_credential_storage(tmp_path, client, monkeypatch):
    import ccc_mcp.interfaces.web as web_module
    from ccc_mcp.adapters.tunnel_client import load_tunnel_key

    async def fake_start(self, client_path, profile, profile_dir, env, tunnel_id):
        self.state = "connected"
        self.tunnel_id = tunnel_id

    monkeypatch.setattr(
        web_module, "prepare_tunnel_connection", lambda home, tid, key: _fake_prepared(tmp_path)
    )
    monkeypatch.setattr(web_module.ConnectionManager, "start", fake_start)

    resp = client.post(
        "/api/connect/start",
        json={"tunnel_id": TUNNEL, "api_key": "sk-remember-me", "remember": True},
    )
    assert resp.status_code == 200, resp.text
    assert load_tunnel_key(tmp_path / "home", TUNNEL) == "sk-remember-me"


def test_connect_start_reuses_a_remembered_key_without_resending_it(tmp_path, client, monkeypatch):
    import ccc_mcp.interfaces.web as web_module
    from ccc_mcp.adapters.tunnel_client import save_tunnel_key

    save_tunnel_key(tmp_path / "home", TUNNEL, "sk-already-saved")
    assert client.get("/api/connect/status").json()["saved_connections"] == [
        {"id": TUNNEL, "name": TUNNEL, "tunnel_id": TUNNEL}
    ]
    seen_keys = []

    def fake_prepare(home, tid, key):
        seen_keys.append(key)
        return _fake_prepared(tmp_path)

    async def fake_start(self, client_path, profile, profile_dir, env, tunnel_id):
        self.state = "connected"
        self.tunnel_id = tunnel_id

    monkeypatch.setattr(web_module, "prepare_tunnel_connection", fake_prepare)
    monkeypatch.setattr(web_module.ConnectionManager, "start", fake_start)

    resp = client.post("/api/connect/start", json={"tunnel_id": TUNNEL})
    assert resp.status_code == 200, resp.text
    assert seen_keys == ["sk-already-saved"]


def test_connect_forget_removes_a_saved_key(tmp_path, client):
    from ccc_mcp.adapters.tunnel_client import save_tunnel_key

    save_tunnel_key(tmp_path / "home", TUNNEL, "sk-to-forget")
    resp = client.post("/api/connect/forget", json={"tunnel_id": TUNNEL})
    assert resp.status_code == 200
    assert resp.json()["forgotten"] is True
    status = client.get("/api/connect/status").json()
    assert TUNNEL not in status["remembered_tunnels"]


def test_named_connections_allow_multiple_keys_for_same_tunnel_without_exposing_them(
    tmp_path, client
):
    first = client.post(
        "/api/connect/save", json={"name": "Work", "tunnel_id": TUNNEL, "api_key": "sk-work"}
    )
    second = client.post(
        "/api/connect/save",
        json={"name": "Personal", "tunnel_id": TUNNEL, "api_key": "sk-personal"},
    )
    assert first.status_code == second.status_code == 200
    first_id, second_id = first.json()["id"], second.json()["id"]
    assert first_id != second_id
    status = client.get("/api/connect/status").json()
    assert len(status["saved_connections"]) == 2
    assert "sk-work" not in str(status)
    assert "sk-personal" not in str(status)
    updated = client.post(
        "/api/connect/save",
        json={"profile_id": first_id, "name": "Work 2", "api_key": "sk-rotated"},
    )
    assert updated.status_code == 200
    from ccc_mcp.adapters.tunnel_client import get_connection_profile

    assert get_connection_profile(tmp_path / "home", first_id)["api_key"] == "sk-rotated"
    assert get_connection_profile(tmp_path / "home", second_id)["api_key"] == "sk-personal"
    forgotten = client.post("/api/connect/forget", json={"profile_id": first_id})
    assert forgotten.json()["forgotten"] is True
    assert len(client.get("/api/connect/status").json()["saved_connections"]) == 1


def test_named_connection_can_start_with_its_saved_key(tmp_path, client, monkeypatch):
    import ccc_mcp.interfaces.web as web_module

    saved = client.post(
        "/api/connect/save", json={"name": "Work", "tunnel_id": TUNNEL, "api_key": "sk-work"}
    ).json()
    seen = []

    def fake_prepare(home, tunnel_id, api_key):
        seen.append((tunnel_id, api_key))
        return _fake_prepared(tmp_path)

    async def fake_start(self, client_path, profile, profile_dir, env, tunnel_id):
        self.state = "connected"
        self.tunnel_id = tunnel_id

    monkeypatch.setattr(web_module, "prepare_tunnel_connection", fake_prepare)
    monkeypatch.setattr(web_module.ConnectionManager, "start", fake_start)
    response = client.post("/api/connect/start", json={"profile_id": saved["id"]})
    assert response.status_code == 200
    assert seen == [(TUNNEL, "sk-work")]
    again = client.post("/api/connect/start", json={"profile_id": saved["id"]})
    assert again.status_code == 400
    assert seen == [(TUNNEL, "sk-work")]


def test_gate_decision_needs_a_pending_gate(tmp_path, client):
    repo = mkrepo(tmp_path, "gates")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "gates"}).status_code == 200
    client.app.state.bridge.create_task("gates", "Something")
    response = client.post(
        "/api/projects/gates/tasks/TASK-0001/gate-decision", json={"decision": "proceed"}
    )
    assert response.status_code == 400
    assert "No gate decision is pending" in response.text


def test_continuation_prompt_is_available_from_the_task_page_and_token_gated(tmp_path, client):
    repo = mkrepo(tmp_path, "continuation-ui")
    assert client.post(
        "/api/projects/add", json={"path": str(repo), "id": "continuation-ui"}
    ).status_code == 200
    bridge = client.app.state.bridge
    task_id = bridge.create_task("continuation-ui", "新增 greet 函式")["id"]
    base = f"/api/projects/continuation-ui/tasks/{task_id}/continuation"

    for target, label in [("claude", "Claude Code"), ("codex", "Codex CLI"), ("chatgpt", "ChatGPT")]:
        body = client.get(base, params={"target": target}).json()
        assert body["target"] == target
        assert f"# Continuation Prompt — for {label}" in body["text"]
        assert "requirement: 新增 greet 函式" in body["text"]

    plain = client.get(base).json()
    assert plain["target"] is None
    assert plain["text"].startswith("# Continuity Handoff")
    assert "Continuation Prompt" not in plain["text"]

    rejected = client.get(base, params={"target": "gpt-unknown"})
    assert rejected.status_code == 400
    assert "Unsupported continuation target" in rejected.json()["error"]

    assert TestClient(client.app).get(base).status_code == 401


# --- Tasks page: the same data ChatGPT reads -----------------------------------------------------


def test_work_endpoints_start_list_rename_and_poll_by_revision(tmp_path, client):
    repo = mkrepo(tmp_path, "work")
    client.post("/api/projects/add", json={"path": str(repo), "id": "w1"})

    empty = client.get("/api/projects/w1/work").json()
    assert empty["groups"] == [] and empty["singles"] == []

    started = client.post("/api/projects/w1/work/goals", json={
        "requirement": "Build a small export tool for finance, with checks",
        "request_key": "console-key-0001"}).json()
    assert started["status"] == "created"
    again = client.post("/api/projects/w1/work/goals", json={
        "requirement": "Build a small export tool for finance, with checks",
        "request_key": "console-key-0001"}).json()
    assert again["status"] == "exists" and again["id"] == started["id"]

    listing = client.get("/api/projects/w1/work").json()
    assert [g["id"] for g in listing["groups"]] == [started["id"]]
    revision = listing["revision"]
    # Asking with the revision already held sends back nothing to repaint.
    assert client.get(f"/api/projects/w1/work?rev={revision}").json() == {
        "revision": revision, "unchanged": True}

    renamed = client.post(f"/api/projects/w1/goals/{started['id']}/rename",
                          json={"title": "Finance export"}).json()
    assert renamed["title"] == "Finance export"
    after = client.get(f"/api/projects/w1/work?rev={revision}").json()
    assert after["revision"] != revision and after["groups"][0]["title"] == "Finance export"
    # The name a person gave never replaces what was asked for.
    assert client.get(f"/api/projects/w1/goals/{started['id']}").json()["requirement"].startswith(
        "Build a small export tool")


def test_work_endpoints_are_token_gated_and_refuse_unknown_fields(tmp_path, client):
    repo = mkrepo(tmp_path, "gate")
    client.post("/api/projects/add", json={"path": str(repo), "id": "w2"})
    anonymous = TestClient(client.app)
    assert anonymous.get("/api/projects/w2/work").status_code == 401
    assert anonymous.post("/api/projects/w2/work/goals", json={"requirement": "x y z"}).status_code == 401
    refused = client.post("/api/projects/w2/work/goals", json={"requirement": "do it", "approve": True})
    assert refused.status_code == 400 and "Unknown fields" in refused.json()["error"]


def test_the_console_cannot_start_a_goal_that_nobody_approved(tmp_path, client):
    repo = mkrepo(tmp_path, "unapproved")
    client.post("/api/projects/add", json={"path": str(repo), "id": "w3"})
    goal = client.post("/api/projects/w3/work/goals", json={"requirement": "Ship the thing"}).json()
    response = client.post(f"/api/projects/w3/goals/{goal['id']}/run", json={})
    assert response.status_code == 400
    assert client.get("/api/projects/w3/work").json()["groups"][0]["state"] == "DRAFT"


# --- What was removed stays removed -----------------------------------------------------------


@pytest.mark.parametrize("path", [
    "/api/dashboard", "/api/dashboard/reliability", "/api/dashboard/account-usage",
    "/api/docs/en/README", "/api/onboarding/status", "/api/project-groups", "/api/projects/x/roles",
    "/api/projects/x/workflows", "/api/projects/x/context", "/api/projects/x/tasks/T/evaluations",
])
def test_removed_console_endpoints_are_gone_not_hidden(client, path):
    assert client.get(path).status_code == 404


async def test_removed_mcp_tools_are_not_offered_and_the_goal_tools_are(tmp_path):
    from ccc_mcp.interfaces.server import create_server

    names = {tool.name for tool in await create_server(tmp_path / "h").list_tools()}
    assert not names & {
        "evaluate_task", "reevaluate_execution", "get_task_evaluations", "get_agent_reliability"}
    assert {"start_goal", "plan_goal", "control_goal", "get_goal", "get_work_overview",
            "request_goal_approval", "list_installed_mcp_tools", "call_installed_mcp_tool"} <= names


def test_removed_cli_commands_are_gone(tmp_path):
    from typer.testing import CliRunner

    from ccc_mcp.interfaces.cli import app

    runner = CliRunner()
    shown = runner.invoke(app, ["--home", str(tmp_path / "h"), "--help"]).output
    for gone in ("reputation", "compare-tokens", "validate-scoring"):
        assert gone not in shown
    for argv in (["reputation"], ["compare-tokens"], ["validate-scoring"], ["goal", "phase-start"]):
        result = runner.invoke(app, ["--home", str(tmp_path / "h"), *argv])
        assert result.exit_code != 0, argv


# --- Advanced: roles and workflow, folded into the project page -----------------------------------


def test_the_project_page_can_still_set_roles_workflow_and_review_gate(tmp_path, client):
    repo = mkrepo(tmp_path, "adv")
    client.post("/api/projects/add", json={"path": str(repo), "id": "adv1"})
    settings = client.get("/api/projects/adv1/settings").json()
    assert {"standard", "full"} <= {f["id"] for f in settings["workflow_choices"]}

    assert client.post("/api/projects/adv1/config/role", json={
        "role": "REVIEW", "provider": "claude", "effort": "high", "model": "", "quota_fallback": "chatgpt",
    }).status_code == 200
    role = client.get("/api/projects/adv1/settings").json()["editable"]["roles"]["REVIEW"]
    assert (role["provider"], role["effort"], role["quota_fallback"]) == ("claude", "high", "chatgpt")

    assert client.post("/api/projects/adv1/config/workflow", json={"workflow": "full"}).status_code == 200
    assert client.get("/api/projects/adv1/settings").json()["editable"]["workflow"] == "full"
    gate = client.post("/api/projects/adv1/config/review-gate",
                       json={"ar_strictness": "strict", "max_rounds": 3, "escalation": "ask_user"})
    assert gate.status_code == 200
    assert client.get("/api/projects/adv1/settings").json()["editable"]["review_gate"]["max_rounds"] == 3


def test_the_role_and_workflow_routes_refuse_bad_input_and_anonymous_callers(tmp_path, client):
    repo = mkrepo(tmp_path, "adv2")
    client.post("/api/projects/add", json={"path": str(repo), "id": "adv2"})
    for path, body in (("role", {"role": "NOPE", "provider": "codex"}),
                       ("role", {"role": "SA", "provider": "codex", "approve": True}),
                       ("workflow", {"workflow": "does-not-exist"}),
                       ("review-gate", {"max_rounds": -1})):
        assert client.post(f"/api/projects/adv2/config/{path}", json=body).status_code == 400, (path, body)
        assert TestClient(client.app).post(f"/api/projects/adv2/config/{path}", json=body).status_code == 401


# --- Skills and local MCP servers (restored) ----------------------------------------------


def test_copilot_skills_and_prompt_files_are_found_and_copied_to_the_other_tools(tmp_path, client, monkeypatch):
    from ccc_mcp.adapters import skills as skill_registry

    home = tmp_path / "person"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    copilot = home / ".copilot" / "skills" / "review"
    copilot.mkdir(parents=True)
    (copilot / "SKILL.md").write_text("---\nname: review\ndescription: Review code\n---\nRead every change.\n",
                                      encoding="utf-8")
    prompts = tmp_path / "vscode-prompts"
    prompts.mkdir()
    (prompts / "release-notes.prompt.md").write_text(
        "---\nagent: agent\nmodel: GPT-5\ndescription: 'Write release notes: short'\n---\n"
        "Write notes for version ${input:version:1.2.3} from ${selection}.\n", encoding="utf-8")
    monkeypatch.setattr(skill_registry, "_copilot_prompt_roots", lambda: [prompts])

    found = {item["id"]: item for item in client.get("/api/skills/discover").json()}
    assert (found["review"]["provider"], found["review"]["in_tools"]) == ("GitHub Copilot", ["copilot"])
    prompt = found["release-notes"]
    assert (prompt["format"], prompt["description"], prompt["text_only"]) == ("copilot-prompt", "Write release notes: short", True)

    copied = client.post("/api/skills/copy", json={"id": "review", "path": found["review"]["path"], "tool": "claude-code"})
    assert copied.json()["copied"] is True
    assert (home / ".claude" / "skills" / "review" / "SKILL.md").read_bytes() == (copilot / "SKILL.md").read_bytes()
    assert client.post("/api/skills/copy", json={"id": "review", "path": found["review"]["path"],
                                                "tool": "claude-code"}).json()["copied"] is False

    assert client.post("/api/skills/copy", json={"id": "release-notes", "path": prompt["path"], "tool": "codex"}).status_code == 200
    text = (home / ".agents" / "skills" / "release-notes" / "SKILL.md").read_text(encoding="utf-8")
    meta, body = skill_registry._parse_skill_md(text)
    assert (meta["name"], meta["description"]) == ("release-notes", "Write release notes: short")
    assert "model" not in meta and "ask the person for: version" in body and "${selection}" in body
    assert client.get("/api/skills/discover").json()[-1]["in_tools"] == ["codex"]

    (home / ".agents" / "skills" / "release-notes" / "SKILL.md").write_text("---\nname: release-notes\n---\nOther.\n")
    refused = client.post("/api/skills/copy", json={"id": "release-notes", "path": prompt["path"], "tool": "codex"})
    assert refused.status_code == 400 and "already has a different skill" in refused.json()["error"]
    shared = client.post("/api/skills/share", json={"id": "release-notes", "path": prompt["path"], "shared": True})
    assert shared.status_code == 200, shared.text
    assert any(skill["id"] == "release-notes" for skill in client.get("/api/skills").json())


def test_global_skill_install_and_remove_affects_every_project(tmp_path, client, monkeypatch):
    from ccc_mcp.adapters import skills as skill_registry

    provider_root = tmp_path / "provider-skills"
    source = provider_root / "shared-guidance"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text(
        "---\nname: shared-guidance\ndescription: Shared guidance\n---\nFollow this guidance.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(skill_registry, "_provider_skill_roots", lambda: [("Codex", provider_root)])
    for project_id in ("first", "second"):
        repo = mkrepo(tmp_path, project_id)
        assert (
            client.post("/api/projects/add", json={"path": str(repo), "id": project_id}).status_code
            == 200
        )

    discovered = client.get("/api/skills/discover").json()
    selected = next(item for item in discovered if item["id"] == "shared-guidance")
    assert selected["already_installed"] is False
    installed = client.post(
        "/api/skills/install-discovered",
        json={"id": selected["id"], "path": selected["path"]},
    )
    assert installed.status_code == 200, installed.text
    assert [skill["id"] for skill in client.get("/api/skills").json()] == ["shared-guidance"]
    for project_id in ("first", "second"):
        # The console has no context page any more; what an agent is handed is what counts.
        context = client.app.state.bridge.get_context(project_id, "PM")
        assert any(
            skill["id"] == "shared-guidance" for skill in context["content"]["available_skills"]
        )

    path = "/api/skills/shared-guidance/remove"
    assert client.post(path, json={"confirm": "wrong"}).status_code == 400
    assert client.get("/api/skills").json()
    removed = client.post(path, json={"confirm": "REMOVE SKILL shared-guidance"})
    assert removed.status_code == 200, removed.text
    assert client.get("/api/skills").json() == []
    assert (source / "SKILL.md").is_file()


def test_mcp_ui_probes_selected_tools_and_installs_only_the_selected_subset(
    tmp_path, client, monkeypatch
):
    from ccc_mcp.adapters import mcp_servers

    repo = mkrepo(tmp_path, "mcp-repo")
    client.post("/api/projects/add", json={"path": str(repo), "id": "mcp-demo"})
    discovered = {
        "name": "example-mcp",
        "client": "VS Code",
        "source_file": "local-mcp.json",
        "transport": "stdio",
        "command": sys.executable,
        "args": [],
        "has_env": False,
    }
    monkeypatch.setattr(mcp_servers, "discover", lambda root=None: [discovered])
    monkeypatch.setattr(
        mcp_servers,
        "probe_tools",
        lambda command, args: [
            {"name": "read", "description": "Read data", "read_only": True},
            {"name": "delete", "description": "Delete data", "read_only": False},
        ],
    )
    selected = {key: discovered[key] for key in ("name", "client", "source_file")}
    preview = client.post("/api/projects/mcp-demo/mcp/probe", json=selected)
    assert preview.status_code == 200, preview.text
    assert [tool["name"] for tool in preview.json()["tools"]] == ["read", "delete"]

    empty = client.post("/api/projects/mcp-demo/mcp/install", json={**selected, "tools": []})
    assert empty.status_code == 400
    unknown = client.post(
        "/api/projects/mcp-demo/mcp/install", json={**selected, "tools": ["unknown"]}
    )
    assert unknown.status_code == 400

    installed = client.post(
        "/api/projects/mcp-demo/mcp/install", json={**selected, "tools": ["read"]}
    )
    assert installed.status_code == 200, installed.text
    listed = client.get("/api/projects/mcp-demo/mcp").json()["installed"]["example-mcp"]
    assert listed["allowed_tools"] == ["read"]
    assert listed["scope"] == "project"

    monkeypatch.setattr(
        mcp_servers,
        "describe_tools",
        lambda scope, command, args: [
            {"name": "read", "description": "Read data", "input_schema": {"type": "object"}},
            {"name": "delete", "description": "Delete data", "input_schema": {"type": "object"}},
        ],
    )
    monkeypatch.setattr(
        mcp_servers,
        "call_tool",
        lambda scope, command, args, tool, arguments: {
            "is_error": False,
            "text": f"{tool}:{arguments['value']}",
            "truncated": False,
        },
    )
    tools = client.get("/api/projects/mcp-demo/mcp/example-mcp/tools")
    assert tools.status_code == 200
    assert [tool["name"] for tool in tools.json()] == ["read"]
    called = client.post(
        "/api/projects/mcp-demo/mcp/example-mcp/tools/read/call",
        json={"arguments": {"value": "hello"}},
    )
    assert called.status_code == 200
    assert called.json()["text"] == "read:hello"
    assert (
        client.post(
            "/api/projects/mcp-demo/mcp/example-mcp/tools/delete/call",
            json={"arguments": {"value": "bad"}},
        ).status_code
        == 400
    )
    assert client.get("/api/mcp/calls").json()[-1]["tool"] == "read"

    removed = client.post("/api/projects/mcp-demo/mcp/example-mcp/remove")
    assert removed.status_code == 200
    assert client.get("/api/projects/mcp-demo/mcp").json()["installed"] == {}


def test_mcp_ui_lists_venv_executable_and_installs_after_tool_selection(
    tmp_path, client, monkeypatch
):
    from ccc_mcp.adapters import mcp_servers

    repo = mkrepo(tmp_path, "mcp-venv-repo")
    executable = "codebase-memory-mcp.exe" if os.name == "nt" else "codebase-memory-mcp"
    binary = repo / ".venv" / ("Scripts" if os.name == "nt" else "bin") / executable
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    client.post("/api/projects/add", json={"path": str(repo), "id": "mcp-venv"})
    monkeypatch.setattr(mcp_servers, "client_config_files", lambda root=None: [])

    probes = []

    def probe(command, args):
        probes.append(command)
        return [{"name": "search", "description": "Search", "read_only": True}]

    monkeypatch.setattr(
        mcp_servers,
        "probe_tools",
        probe,
    )

    listed = client.get("/api/projects/mcp-venv/mcp")
    assert listed.status_code == 200
    candidate = next(
        item
        for item in listed.json()["discovered"]
        if item["name"] == "codebase-memory-mcp" and item["command"] == str(binary)
    )
    assert listed.json()["installed"] == {}
    assert probes == []
    selected = {key: candidate[key] for key in ("name", "client", "source_file")}
    preview = client.post("/api/projects/mcp-venv/mcp/probe", json=selected)
    assert preview.status_code == 200, preview.text
    assert preview.json()["tools"][0]["name"] == "search"
    assert probes == [str(binary)]
    installed = client.post(
        "/api/projects/mcp-venv/mcp/install", json={**selected, "tools": ["search"]}
    )
    assert installed.status_code == 200, installed.text
    assert client.get("/api/projects/mcp-venv/mcp").json()["installed"]["codebase-memory-mcp"][
        "allowed_tools"
    ] == ["search"]


def test_resume_dispatch_endpoint_is_token_gated_and_has_nothing_to_resume_normally(tmp_path, client, human):
    repo = mkrepo(tmp_path, "dispatch")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "dispatch"}).status_code == 200
    bridge = client.app.state.bridge
    bridge.authorize_project_local("dispatch")
    task_id = bridge.start_project_request("dispatch", "Plan a trip")["workstream"]["id"]
    url = f"/api/projects/dispatch/tasks/{task_id}/resume-dispatch"

    assert TestClient(client.app).post(url, json={}).status_code == 401
    answer = client.post(url, json={})
    assert answer.status_code == 200
    assert answer.json()["resumed"] is False


def test_a_database_with_an_extra_legacy_approvals_column_still_records_approvals(
        tmp_path, client, human, monkeypatch):
    # Older versions added approvals.roster_hash; the column was later replaced by approval_rosters but
    # stays in existing databases. Positional INSERTs failed there and left the next step unstarted.
    repo = mkrepo(tmp_path, "legacy")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "legacy"}).status_code == 200
    bridge = client.app.state.bridge
    bridge.authorize_project_local("legacy")
    # Pin the old analyst-led workflow. New projects route travel requests to the life team.
    bridge.configure_workflow_selection("legacy", "fixed")
    monkeypatch.setattr(bridge, "spawn_worker", lambda execution_id: None)
    task_id = bridge.start_project_request("legacy", "Plan a trip")["workstream"]["id"]
    assert bridge.task("legacy", task_id)["state"] == "ANALYZING"
    with bridge.store.transaction() as conn:
        conn.execute("UPDATE agent_executions SET status='SUCCEEDED' WHERE task_id=?", (task_id,))
        conn.execute("ALTER TABLE approvals ADD COLUMN roster_hash TEXT")
    version = bridge.latest("legacy")["version"]
    plan = bridge.propose_plan("legacy", task_id, "PLAN-A", "Do the work.", version)
    assert plan["status"] == "APPROVED"
    assert bridge.store.one("SELECT COUNT(*) AS n FROM approvals WHERE task_id=?", (task_id,))["n"] == 1


def test_runtime_discovery_endpoint_is_token_gated_and_lists_this_computers_python(client):
    assert TestClient(client.app).get("/api/runtimes/discover?language=python").status_code == 401
    answer = client.get("/api/runtimes/discover?language=python")
    assert answer.status_code == 200
    found = answer.json()["runtimes"]
    assert found and {"executable", "version", "short_version", "label"} <= set(found[0])
    assert client.get("/api/runtimes/discover?language=cobol").status_code == 400


def test_host_tests_can_be_started_from_the_console_without_a_terminal(tmp_path, client, human, monkeypatch):
    repo = mkrepo(tmp_path, "runtests")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "runtests"}).status_code == 200
    bridge = client.app.state.bridge
    monkeypatch.setattr(bridge, "spawn_worker", lambda execution_id: None)
    bridge.authorize_project_local("runtests")
    task_id = bridge.start_project_request("runtests", "Plan a trip")["workstream"]["id"]
    bridge.store.execute(
        "UPDATE agent_executions SET status='SUCCEEDED' WHERE project_id='runtests' AND task_id=?", (task_id,))
    url = f"/api/projects/runtests/tasks/{task_id}/run-tests"

    assert TestClient(client.app).post(url, json={}).status_code == 401

    calls = []

    def fake_execute(bridge_, project_id, task_id_, command, identity, *rest, **kwargs):
        calls.append((project_id, task_id_, identity))
        return {"executed_by_host": True, "passed": True, "command": ["python", "-m", "pytest"]}

    monkeypatch.setattr("ccc_mcp.adapters.test_runner.execute_test_command", fake_execute)
    answer = client.post(url, json={})
    assert answer.status_code == 200 and answer.json()["started"] is True
    bridge._host_test_thread.join(timeout=20)
    assert [(c[0], c[1]) for c in calls] == [("runtests", task_id)]

    bridge.store.execute(
        "UPDATE agent_executions SET status='RUNNING' WHERE project_id='runtests' AND task_id=?", (task_id,))
    busy = client.post(url, json={})
    assert busy.status_code >= 400 and "active agent" in busy.text


def test_starting_host_tests_is_refused_for_a_project_that_is_not_authorized(tmp_path, client, human, monkeypatch):
    repo = mkrepo(tmp_path, "noauth")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "noauth"}).status_code == 200
    bridge = client.app.state.bridge
    monkeypatch.setattr(bridge, "spawn_worker", lambda execution_id: None)
    bridge.authorize_project_local("noauth")
    task_id = bridge.start_project_request("noauth", "Plan a trip")["workstream"]["id"]
    bridge.store.execute(
        "UPDATE agent_executions SET status='SUCCEEDED' WHERE project_id='noauth' AND task_id=?", (task_id,))
    bridge.revoke_project_local("noauth")
    refused = client.post(f"/api/projects/noauth/tasks/{task_id}/run-tests", json={})
    assert refused.status_code >= 400 and "not authorized" in refused.text


def test_the_task_status_says_when_host_tests_are_running_and_which_stage(tmp_path, client, human, monkeypatch):
    repo = mkrepo(tmp_path, "stage")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "stage"}).status_code == 200
    bridge = client.app.state.bridge
    monkeypatch.setattr(bridge, "spawn_worker", lambda execution_id: None)
    bridge.authorize_project_local("stage")
    task_id = bridge.start_project_request("stage", "Plan a trip")["workstream"]["id"]
    bridge.store.execute(
        "UPDATE agent_executions SET status='SUCCEEDED' WHERE project_id='stage' AND task_id=?", (task_id,))
    assert bridge.get_task_status("stage", task_id)["brief"]["control"]["host_test_running"] is False

    bridge.store.execute(
        "INSERT INTO task_controls(project_id,task_id,host_test_running) VALUES('stage',?,1) "
        "ON CONFLICT(project_id,task_id) DO UPDATE SET host_test_running=1", (task_id,))
    bridge.store.execute(
        "INSERT INTO host_test_runs(id,project_id,task_id,owner,status,started) "
        "VALUES('HTRUN-x','stage',?,'{}','RUNNING','2026-11-24T03:00:00+00:00')", (task_id,))
    control = bridge.get_task_status("stage", task_id)["brief"]["control"]
    assert control["host_test_running"] is True
    assert control["host_test_started"] == "2026-11-24T03:00:00+00:00"
    assert control["host_test_stage"] == "starting"


def test_the_person_can_close_a_task_from_the_console_and_it_is_recorded_as_their_decision(
    tmp_path, client, human, monkeypatch
):
    repo = mkrepo(tmp_path, "closing")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "closing"}).status_code == 200
    bridge = client.app.state.bridge
    monkeypatch.setattr(bridge, "spawn_worker", lambda execution_id: None)
    bridge.authorize_project_local("closing")
    task_id = bridge.start_project_request("closing", "Plan a trip")["workstream"]["id"]
    url = f"/api/projects/closing/tasks/{task_id}/close"

    assert TestClient(client.app).post(url, json={}).status_code == 401
    # A host test that is running cannot be cut off: the person is told so in plain words, and nothing is stopped
    bridge.store.execute(
        "INSERT INTO task_controls(project_id,task_id,host_test_running) VALUES('closing',?,1) "
        "ON CONFLICT(project_id,task_id) DO UPDATE SET host_test_running=1", (task_id,))
    running = client.post(url, json={})
    assert running.status_code >= 400 and "tests are running on this computer" in running.text
    assert not bridge.task_control("closing", task_id)["stop_requested"]
    bridge.store.execute("UPDATE task_controls SET host_test_running=0 WHERE project_id='closing'")

    # A step that is still working is stopped by the close itself: nobody has to go and stop it first
    assert bridge.store.one(
        "SELECT 1 FROM agent_executions WHERE project_id='closing' AND task_id=? AND status IN ('QUEUED','RUNNING')",
        (task_id,))
    done = client.post(url, json={"note": "I ran the tests myself"})
    assert done.status_code == 200
    assert bridge.task("closing", task_id)["state"] == "COMPLETED"
    events = client.get(f"/api/projects/closing/tasks/{task_id}/timeline").json()["events"]
    closing = [e for e in events if e["event_type"] == "task_completed"][-1]
    assert closing["summary"] == "Closed by the user: I ran the tests myself"
    assert closing["actor"] == "user"                       # shown as the person's own decision
    assert not [e for e in events if e["event_type"] == "closed_by_user"]   # no duplicate "system" entry
    # Test evidence is left alone: closing never makes a task host-verified.
    brief = bridge.get_task_status("closing", task_id)["brief"]
    assert brief["tests"]["executed_by_host"] is False
    assert brief["waiting_on"] == "COMPLETED"
    assert bridge.task_handoff("closing", task_id)["waiting_on"] == "COMPLETED"
    assert client.post(url, json={}).status_code >= 400


def test_the_start_up_warm_up_reads_every_projects_tasks_and_never_stops_the_console():
    """The first click after the console starts should not pay for cold caches; a failed read changes nothing."""
    from ccc_mcp.interfaces.web import _warm_pages

    class Bridge:
        home = "/nowhere"

        def __init__(self, fail=False):
            self.fail, self.seen = fail, []

        def list_projects(self):
            if self.fail:
                raise RuntimeError("database is busy")
            return [{"id": "a"}, {"id": "b"}]

        def project_activity(self):
            self.seen.append("activity")

        def work_overview(self, project_id):
            self.seen.append(project_id)

    ok = Bridge()
    _warm_pages(ok)
    assert ok.seen == ["activity", "a", "b"]
    _warm_pages(Bridge(fail=True))      # does not raise


def test_folder_picker_remembers_the_parent_only_after_success_across_sessions(tmp_path, client):
    root = tmp_path / "work area"
    root.mkdir()
    selected = root / "existing"
    selected.mkdir()
    assert client.post("/api/projects/add", json={"path": str(selected)}).status_code == 200
    url = "/api/browse?recent=1"
    assert client.get(url).json()["path"] == str(root)
    other = tmp_path / "another"
    target = other / "new-project"
    created = client.post("/api/projects/create", json={"id": "new-project", "path": str(target)})
    assert created.status_code == 200 and (target / ".git").exists()
    assert client.post("/api/projects/create", json={"id": "duplicate", "path": str(root)}).status_code == 400
    again = TestClient(create_app(tmp_path / "home", token=TOKEN), headers={"X-CCC-UI-Token": TOKEN})
    assert again.get(url).json()["path"] == str(other)
    other.rename(tmp_path / "moved")
    assert again.get(url).json()["remembered"] is False


def test_cli_versions_are_private_and_upgrades_are_verified_and_blocked_during_login(client, tmp_path, monkeypatch):
    from ccc_mcp.adapters import cli_updates

    endpoint = "/api/connect/providers/claude/version"
    assert TestClient(client.app).post(endpoint).status_code == 401
    assert client.post(endpoint, json={"command": "arbitrary"}).status_code == 400
    assert client.post(endpoint, json={"auto": "false"}).status_code == 400
    assert client.get(endpoint.replace("claude", "other")).status_code == 400
    path = tmp_path / ".local" / "bin" / "claude"
    path.parent.mkdir(parents=True)
    path.write_text("2.0.0")
    calls = []
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(cli_updates, "native_executable", lambda name: str(path))
    monkeypatch.setattr(cli_updates, "_release", lambda *args: ("2.1.0", "2026-01-01T00:00:00Z"))

    def run(argv, timeout=12):
        if argv == [str(path), "--version"]:
            return path.read_text() + " (Claude Code)"
        assert argv == [str(path), "update"]
        calls.append(argv)
        path.write_text("2.1.0")
        return "success"

    monkeypatch.setattr(cli_updates, "_run", run)
    found = client.get(endpoint).json()
    assert found["newer"] and not found["auto"] and found["file_time"] and found["checked_at"]
    assert client.post(endpoint, json={"auto": True}).json()["auto"]
    managers = client.app.state.provider_login_managers
    managers["claude"].state = "running"
    assert client.post(endpoint).json()["result"] == "busy"
    assert not calls
    managers["claude"].state = "idle"
    result = client.post(endpoint).json()
    assert result["result"] == "updated" and result["info"]["current"] == "2.1.0"
    assert not result["info"]["newer"] and len(calls) == 1


def test_cli_update_does_not_install_a_second_copy_under_a_different_npm_prefix(tmp_path, monkeypatch):
    from ccc_mcp.adapters import cli_updates

    path = tmp_path / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    assert cli_updates._installation("codex", path) == "npm"
    monkeypatch.setattr(cli_updates.shutil, "which", lambda name: "npm")
    monkeypatch.setattr(cli_updates, "_run", lambda argv: str(tmp_path / "elsewhere"))
    assert cli_updates._command("codex", path, "npm") is None
    monkeypatch.setattr(cli_updates, "_run", lambda argv: str(tmp_path / "node_modules"))
    assert cli_updates._command("codex", path, "npm") == ["npm", "install", "-g", "@openai/codex@latest"]


def test_cli_watch_checks_both_but_only_updates_opted_in_cli_and_defers_when_busy(monkeypatch):
    import threading

    from ccc_mcp.adapters import cli_updates

    stop = threading.Event()
    checked, attempts, delays = [], [], []

    def check(bridge, provider, refresh):
        assert refresh
        checked.append(provider)
        return {"auto": provider == "claude", "newer": True}

    def upgrade(bridge, managers, provider, automatic):
        attempts.append((provider, automatic))
        return {"result": "busy"}

    def wait(delay):
        delays.append(delay)
        stop.set()

    monkeypatch.setattr(stop, "wait", wait)
    monkeypatch.setattr(cli_updates, "status", check)
    monkeypatch.setattr(cli_updates, "update", upgrade)
    cli_updates.watch(None, {}, stop)
    assert sorted(checked) == ["claude", "codex", "gemini"]
    assert attempts == [("claude", True)]
    assert delays == [600]


def test_updates_from_different_tabs_wait_for_the_other_cli_but_reject_duplicates(client, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from ccc_mcp.adapters import cli_updates

    bridge = client.app.state.bridge
    first = threading.Event()
    waiting = threading.Event()
    release = threading.Event()
    calls = []
    lock = cli_updates.portalocker.Lock
    versions = {"codex": "1.0.0", "claude": "1.0.0"}

    def observe(path, timeout):
        if path.name == "cli-update.lock" and first.is_set():
            waiting.set()
        return lock(path, timeout=timeout)

    def run(command, timeout):
        provider = command[0]
        calls.append(provider)
        if provider == "codex":
            first.set()
            assert release.wait(10)
        versions[provider] = "1.1.0"

    monkeypatch.setattr(cli_updates.portalocker, "Lock", observe)
    monkeypatch.setattr(cli_updates, "status", lambda bridge, provider: {"current": versions[provider]})
    monkeypatch.setattr(cli_updates, "native_executable", lambda provider: provider)
    monkeypatch.setattr(cli_updates, "_installation", lambda *args: "native")
    monkeypatch.setattr(cli_updates, "_run", run)
    with ThreadPoolExecutor(max_workers=2) as pool:
        codex = pool.submit(cli_updates.update, bridge, {}, "codex")
        try:
            assert first.wait(5)
            assert cli_updates.update(bridge, {}, "codex")["result"] == "busy"
            claude = pool.submit(cli_updates.update, bridge, {}, "claude")
            assert waiting.wait(5)
            assert calls == ["codex"]
        finally:
            release.set()
        assert codex.result()["result"] == claude.result()["result"] == "updated"
        assert calls == ["codex", "claude"]


def test_console_standalone_task_is_new_and_respects_permissions(tmp_path, client, human, monkeypatch):
    from ccc_mcp.core.delivery import task_enabled

    repo = mkrepo(tmp_path, "singles")
    assert client.post("/api/projects/add", json={"path": str(repo), "id": "singles"}).status_code == 200
    app = client.app.state.bridge
    url = "/api/projects/singles/work/tasks"
    assert TestClient(client.app).post(url, json={"requirement": "Make a report"}).status_code == 401
    assert client.post(url, json={"requirement": "Make a report", "adapter": "fake"}).status_code == 400
    assert client.post(url, json={"requirement": "Make a report", "local_tools": "yes"}).status_code == 400
    app.authorize_project_local("singles")
    app.save_workflow("singles", ["RD"], name="One", select=True)
    unfinished = app.create_task("singles", "Prior draft")
    launched = []
    monkeypatch.setattr(app, "_flow_start", lambda project, task, *_: launched.append(task["id"]))
    first = client.post(url, json={"requirement": "Make a report"}).json()["id"]
    second = client.post(url, json={"requirement": "修正說明文件", "local_tools": False}).json()["id"]
    assert launched == [first, second] and len(set([first, second, unfinished["id"]])) == 3
    assert app.task("singles", unfinished["id"])["requirement"] == "Prior draft"
    assert task_enabled(app, "singles", first) and not task_enabled(app, "singles", second)
    assert app.list_goals("singles") == []


def test_chat_clients_present_only_the_mcp_resource_and_the_local_server(client, tmp_path, monkeypatch):
    for key, url in {"ISSUER": "https://identity.example/", "JWKS_URL": "https://identity.example/keys",
                     "AUDIENCE": "https://bridge.example/mcp"}.items():
        monkeypatch.setenv("CCC_MCP_OAUTH_" + key, url)
    setup = client.get("/api/connect/status").json()["chat_clients"]
    assert setup["remote"] == "https://bridge.example/mcp" and "identity" not in str(setup)
    assert setup["desktop"]["mcpServers"]["memowagon"] == {
        "command": sys.executable, "args": ["-m", "ccc_mcp", "--home", str((tmp_path / "home").resolve()), "serve"]}
    for value in ("http://bridge.example/mcp", "https://name:key@bridge.example/mcp", "https://bridge.example/mcp?key=x"):
        monkeypatch.setenv("CCC_MCP_OAUTH_AUDIENCE", value)
        assert client.get("/api/connect/status").json()["chat_clients"]["remote"] is None
    assert set(client.get("/api/agent-usage").json()) == {"claude", "codex"}
    assert TestClient(client.app).get("/api/agent-usage").status_code in (401, 403)


def test_claude_winget_update_uses_only_the_known_package(tmp_path, monkeypatch):
    from ccc_mcp.adapters import cli_updates

    binary = tmp_path / "WinGet" / "Packages" / "Anthropic.ClaudeCode_example" / "claude.exe"
    assert cli_updates._installation("claude", binary) == "winget"
    assert cli_updates._installation("claude", tmp_path / "claude.exe") == "external"
    monkeypatch.setattr(cli_updates.shutil, "which", lambda name: "winget.exe")
    assert cli_updates._command("claude", binary, "winget") == [
        "winget.exe", "upgrade", "--id", "Anthropic.ClaudeCode", "--exact", "--disable-interactivity",
    ]


def test_console_local_analyst_advances_without_chatgpt_and_keeps_project_roles(tmp_path, client, human, monkeypatch):
    from test_task_handoff import report

    from ccc_mcp.core.visual_delivery import task_direction

    hub = client.app.state.bridge
    hub.create_project("venue", str(tmp_path / "venue"), profile="chatgpt-only")
    hub.authorize_project_local("venue")
    hub.configure_workflow("venue", "classic")
    hub.configure_workflow_selection("venue", "fixed")
    hub.configure_role("venue", "SA", "claude")
    monkeypatch.setattr(hub, "_tool_installed", lambda *_: True)
    monkeypatch.setattr(hub, "spawn_worker", lambda *args: None)
    url = "/api/projects/venue/work/tasks"
    text = "做給讀者的安靜活動網頁"
    assert client.post(url, json=dict(requirement=text, local_analysis="codex")).status_code == 400
    response = client.post(url, json=dict(requirement=text, local_analysis="claude"))
    assert response.is_success, response.text
    key = response.json()["id"]
    assert task_direction(hub, "venue", key, text) == []
    first = hub.store.one("SELECT * FROM agent_executions WHERE task_id=?", (key,))
    point = "讓「讀者」感受「安靜」，只留一個活動入口。"
    hub.finish_execution(first["id"], report={**report(document=text), "summary": "設計方向：" + point})
    assert task_direction(hub, "venue", key, text) == [point]
    assert hub.auto_advance_low_risk(first["id"])["advanced"]
    step = hub.store.one("SELECT * FROM agent_executions WHERE role='SD/RD' AND task_id=?", (key,))
    assert step["agent"] == "claude" and step["status"] == "QUEUED"
    assert hub.get_project_settings("venue")["roles"]["SD/RD"]["provider"] == "chatgpt"
