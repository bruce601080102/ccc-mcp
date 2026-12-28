import json
import os

import pytest
from starlette.testclient import TestClient
from typer.testing import CliRunner

from ccc_mcp.core.project_bundle import OPTIONAL_TABLES
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.infra.security import canonical, digest
from ccc_mcp.interfaces.cli import app
from ccc_mcp.interfaces.web import create_app
from ccc_mcp.service import CCCMCP


def test_project_bundle_restores_settings_and_history_without_authorization(tmp_path):
    first = CCCMCP(tmp_path / "first-home")
    source = tmp_path / "source"
    source.mkdir()
    first.register_project(source, "demo")
    first.configure_profile("demo", "chatgpt-only")
    first.configure_workflow("demo", "life")
    first.create_task("demo", "Plan a day trip")
    first.pause_task("demo", "TASK-0001")
    first.add_task_message("demo", "TASK-0001", "Use public transit")
    bundle = first.export_project_bundle("demo")

    target = tmp_path / "target"
    target.mkdir()
    second = CCCMCP(tmp_path / "second-home")
    existing = tmp_path / "existing"
    existing.mkdir()
    second.register_project(existing, "other")
    second.create_task("other", "Keep this task")
    result = second.import_project_bundle(bundle, target)

    assert result["tasks"] == 1
    assert second.get_project_access("demo")["mode"] == "read-only"
    settings = second.get_project_settings("demo")
    assert settings["workflow"] == "life"
    assert settings["roles"]["SA"]["provider"] == "chatgpt"
    assert second.list_tasks("demo")[0]["requirement"] == "Plan a day trip"
    assert any(
        event["summary"] == "Use public transit"
        for event in second.task_timeline("demo", "TASK-0001")["events"]
    )
    assert second.list_tasks("other")[0]["requirement"] == "Keep this task"
    assert (target / ".memowagon" / "CONTEXT.md").is_file()
    assert not (target / "README.md").exists()
    assert (
        second.store.one("SELECT paused FROM task_controls WHERE project_id='demo'")["paused"] == 1
    )

    with pytest.raises(BridgeError, match="Target already has"):
        second.import_project_bundle(bundle, target)


def test_project_bundle_rejects_tampering_and_never_imports_access_grants(tmp_path):
    first = CCCMCP(tmp_path / "home-a")
    source = tmp_path / "source"
    source.mkdir()
    first.register_project(source, "demo")
    bundle = json.loads(first.export_project_bundle("demo"))
    bundle["payload"]["tables"]["project_settings"][0]["content"] = "{}"
    target = tmp_path / "target"
    target.mkdir()
    second = CCCMCP(tmp_path / "home-b")
    with pytest.raises(BridgeError, match="checksum mismatch"):
        second.import_project_bundle(json.dumps(bundle), target)
    assert second.store.one("SELECT 1 FROM projects WHERE id='demo'") is None


def test_authorized_project_import_is_read_only_and_drops_machine_permissions(tmp_path, human):
    first = CCCMCP(tmp_path / "first-home")
    source = tmp_path / "source"
    source.mkdir()
    first.register_project(source, "demo")
    first.authorize_project_local("demo")
    settings = first.get_project_settings("demo")
    settings["mcp_servers"] = {"local-tool": {"command": "tool"}}
    settings["writable_roots"] = [str(source)]
    first._save_settings("demo", settings)
    bundle = first.export_project_bundle("demo")
    exported_settings = json.loads(
        json.loads(bundle)["payload"]["tables"]["project_settings"][0]["content"]
    )
    assert "mcp_servers" not in exported_settings
    assert "writable_roots" not in exported_settings

    target = tmp_path / "target"
    target.mkdir()
    second = CCCMCP(tmp_path / "second-home")
    second.import_project_bundle(bundle, target)

    assert second.get_project_access("demo")["mode"] == "read-only"
    restored = second.get_project_settings("demo")
    assert restored["mcp_servers"] == {}   # an executable registration is never transported
    assert restored["writable_roots"] == []
    assert restored["workspace_mode"] == "worktree"


def test_project_bundle_cannot_write_source_files_via_artifact(tmp_path):
    first = CCCMCP(tmp_path / "first-home")
    source = tmp_path / "source"
    source.mkdir()
    first.register_project(source, "demo")
    envelope = json.loads(first.export_project_bundle("demo"))
    envelope["payload"]["tables"]["artifacts"].append(
        {
            "project_id": "demo",
            "path": "README.md",
            "content": "overwrite",
            "sha256": digest(b"overwrite"),
            "created": "2026-01-01",
        }
    )
    envelope["sha256"] = digest(canonical(envelope["payload"]).encode())
    target = tmp_path / "target"
    target.mkdir()
    (target / "README.md").write_text("keep", encoding="utf-8")
    second = CCCMCP(tmp_path / "second-home")
    with pytest.raises(BridgeError, match="outside its metadata"):
        second.import_project_bundle(canonical(envelope), target)
    assert (target / "README.md").read_text(encoding="utf-8") == "keep"
    assert second.store.one("SELECT 1 FROM projects WHERE id='demo'") is None


def test_legacy_score_rounds_are_exported_and_restored(tmp_path):
    first = CCCMCP(tmp_path / "first-home")
    source = tmp_path / "source"
    source.mkdir()
    first.register_project(source, "demo")
    first.create_task("demo", "Review the plan")
    with first.store.connect() as conn:
        conn.execute(OPTIONAL_TABLES["score_rounds"])
        conn.execute(
            "INSERT INTO score_rounds VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "SCORE-1",
                "demo",
                "TASK-0001",
                1,
                "EXEC-old",
                75,
                "{}",
                80,
                "reviewed",
                78,
                70,
                "PASS",
                "2026-01-01",
            ),
        )
    bundle = first.export_project_bundle("demo")
    assert len(json.loads(bundle)["payload"]["tables"]["score_rounds"]) == 1

    target = tmp_path / "target"
    target.mkdir()
    second = CCCMCP(tmp_path / "second-home")
    second.import_project_bundle(bundle, target)
    assert (
        second.store.one("SELECT total_score FROM score_rounds WHERE project_id=?", ("demo",))[
            "total_score"
        ]
        == 78
    )


def test_empty_unknown_legacy_table_does_not_block_export(tmp_path):
    bridge = CCCMCP(tmp_path / "home")
    source = tmp_path / "source"
    source.mkdir()
    bridge.register_project(source, "demo")
    bridge.store.execute("CREATE TABLE old_extension(project_id TEXT, detail TEXT)")
    assert bridge.export_project_bundle("demo")

    bridge.store.execute("INSERT INTO old_extension VALUES(?,?)", ("demo", "historical row"))
    with pytest.raises(BridgeError, match="old_extension"):
        bridge.export_project_bundle("demo")


@pytest.mark.skipif(os.name == "nt", reason="symlink creation may require Windows privileges")
def test_import_accepts_a_canonicalizable_parent_path(tmp_path):
    first = CCCMCP(tmp_path / "first-home")
    source = tmp_path / "source"
    source.mkdir()
    first.register_project(source, "demo")
    bundle = first.export_project_bundle("demo")

    parent = tmp_path / "real-parent"
    target = parent / "target"
    target.mkdir(parents=True)
    alias = tmp_path / "alias-parent"
    alias.symlink_to(parent, target_is_directory=True)
    second = CCCMCP(tmp_path / "second-home")
    result = second.import_project_bundle(bundle, alias / "target")
    assert result["root"] == str(target)


def test_project_bundle_cli_and_web_roundtrip(tmp_path):
    home = tmp_path / "home"
    source = tmp_path / "source"
    source.mkdir()
    bridge = CCCMCP(home)
    bridge.register_project(source, "demo")
    backup = tmp_path / "backup.json"
    runner = CliRunner()
    exported = runner.invoke(
        app, ["--home", str(home), "project", "export", "demo", "--out", str(backup)]
    )
    assert exported.exit_code == 0, exported.output
    assert backup.is_file()

    web = TestClient(create_app(home, token="test-token"), headers={"X-CCC-UI-Token": "test-token"})
    response = web.get("/api/projects/demo/export")
    assert response.status_code == 200
    assert response.headers["content-disposition"].endswith('memowagon-demo.json"')
    assert TestClient(web.app).get("/api/projects/demo/export").status_code == 401

    target = tmp_path / "target"
    target.mkdir()
    import_home = tmp_path / "import-home"
    imported = runner.invoke(
        app, ["--home", str(import_home), "project", "import", str(backup), "--path", str(target)]
    )
    assert imported.exit_code == 0, imported.output
    assert CCCMCP(import_home).project("demo")["root"] == str(target)

    other = tmp_path / "web-target"
    other.mkdir()
    web2 = TestClient(
        create_app(tmp_path / "web-home", token="test-token"),
        headers={"X-CCC-UI-Token": "test-token"},
    )
    assert (
        web2.post(f"/api/projects/import?path={other}", content=response.content).status_code == 200
    )
    assert (
        TestClient(web2.app)
        .post(f"/api/projects/import?path={other}", content=response.content)
        .status_code
        == 401
    )


def test_project_history_migrates_nested_goals_reviews_and_chat(tmp_path, bridge, human, monkeypatch,
                                                               _template_repository):
    import shutil
    from pathlib import Path

    from ccc_mcp.core.security_exceptions import rules

    source = Path(bridge.project("demo")["root"])
    shutil.copytree(_template_repository, source / "child")
    goal = bridge.create_goal("demo", "Keep my history", working_directory="child")["id"]
    bridge.store.execute("INSERT INTO security_exceptions VALUES(?,?,?,?,?,?,?)",
                         ("demo", "child", "id", "file", "build.sh", "local only", "2026"))
    with bridge.store.transaction() as conn:
        bridge._event(conn, "demo", goal, "goal_security_reviewed", "test", {"info": "x" * 12000})
        seq = conn.execute("SELECT max(seq) FROM goal_events").fetchone()[0]
        bridge._event(conn, "demo", goal, "goal_security_finished", "test", {"review_seq": seq})
    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda tool: True)
    chat = bridge.create_chat("demo", "codex", goal_id=goal)["id"]
    upload = tmp_path / "report.txt"
    upload.write_bytes(b"project notes")
    attachment = bridge.add_chat_attachment("demo", upload.name, upload)
    turn = bridge.send_chat_message("demo", chat, "Remember this", spawn=False,
                                    attachments=[attachment["id"]])["turns"][0]["id"]
    with pytest.raises(BridgeError, match="Pause active work"):
        bridge.export_project_bundle("demo")
    bridge._finish_chat_turn("demo", chat, turn, "DONE")
    bridge.store.execute("UPDATE chats SET session_id='local-session'")
    bundle = bridge.export_project_bundle("demo")
    assert 'local-session' not in bundle
    assert json.loads(bundle)["payload"]["version"] == 3
    assert '"zlib"' in bundle
    second = CCCMCP(tmp_path / "second-home")
    other = tmp_path / "other"
    other.mkdir()
    second.register_project(other, "other")
    second.create_goal("other", "Already here")
    target = tmp_path / "target"
    shutil.copytree(_template_repository, target / "child")
    broken = json.loads(bundle)
    broken["payload"]["tables"]["goal_events"][-1]["detail"] = '{"review_seq":-1}'
    broken["sha256"] = digest(canonical(broken["payload"]).encode())
    with pytest.raises(BridgeError, match="missing security review"):
        second.import_project_bundle(canonical(broken), target)
    assert not (second._attach_root() / chat).exists()
    result = second.import_project_bundle(bundle, target)
    assert result["goals"] == result["chats"] == 1
    assert second.goal_root("demo", goal) == (target / "child").resolve()
    assert rules(second, "demo", goal)[0]["target"] == "build.sh"
    events = second.store.all("SELECT * FROM goal_events WHERE project_id='demo' ORDER BY seq")
    assert events[-2]["seq"] != seq
    assert json.loads(events[-1]["detail"])["review_seq"] == events[-2]["seq"]
    assert json.loads(events[-2]["detail"])["info"] == "x" * 12000
    restored = second.get_chat("demo", chat)
    assert restored["session_id"] is None
    assert "Remember this" in second.chat_preamble(restored, "next-turn")
    assert next((second._attach_root() / chat).iterdir()).read_bytes() == b"project notes"


def test_invalid_history_is_refused_before_registration(tmp_path, bridge, monkeypatch):
    from ccc_mcp.core import bundle_history

    bridge.create_goal("demo", "Keep my history")
    bundle = json.loads(bridge.export_project_bundle("demo"))
    second = CCCMCP(tmp_path / "second")
    target = tmp_path / "target"
    target.mkdir()
    tables = bundle["payload"]["tables"]

    def refused(message):
        bundle["sha256"] = digest(canonical(bundle["payload"]).encode())
        with pytest.raises(BridgeError, match=message):
            second.import_project_bundle(canonical(bundle), target)
        assert not second.list_projects()

    tables["work_repositories"] = [{"project_id": "demo", "path": "../outside"}]
    refused("Unsafe relative path")
    tables.pop("work_repositories")
    monkeypatch.setattr(bundle_history, "MAX_EXPANSION", 10)
    tables["goals"][0]["title"] = {"zlib": "invalid"}
    refused("compressed project history")


def test_bundle_preserves_resume_links_but_rebuilds_search_keys(tmp_path, bridge, human, monkeypatch):
    from ccc_mcp.core.chat_resume import choices
    from ccc_mcp.core.recall import recall

    bridge.authorize_project_local("demo")
    monkeypatch.setattr(bridge, "_tool_installed", lambda tool: True)
    for prompt in ("北區巡演集合時間改成八點。先停在這裡，晚點再寫通知。", "繼續"):
        room = bridge.create_chat("demo", "claude")["id"]
        turn = bridge.send_chat_message("demo", room, prompt, spawn=False)["turns"][0]["id"]
        bridge._finish_chat_turn("demo", room, turn, "DONE")
    bundle = bridge.export_project_bundle("demo")
    assert "chat_search_keys" not in bundle
    second = CCCMCP(tmp_path / "second-home")
    broken = json.loads(bundle)
    broken["payload"]["tables"]["chat_resume_links"][0]["source_id"] = "foreign"
    broken["sha256"] = digest(canonical(broken["payload"]).encode())
    (tmp_path / "broken").mkdir()
    (tmp_path / "target").mkdir()
    with pytest.raises(BridgeError, match="broken chat"):
        second.import_project_bundle(canonical(broken), tmp_path / "broken")
    second.import_project_bundle(bundle, tmp_path / "target")
    with second.store.reading() as conn:
        assert not choices(conn, "demo", "new", "繼續")
    assert "八點" in str(recall(second, "demo", "北區巡演集合時間？"))
