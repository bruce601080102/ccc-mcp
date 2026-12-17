import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from ccc_mcp.core.project_storage import clean, inventory
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.web import create_app
from ccc_mcp.service import CCCMCP


def request_for(view, mode, *ids):
    return dict(ids=list(ids), revision=view["revision"], mode=mode, confirm=mode + " demo")


def closed_task(bridge, text):
    task = bridge.create_task("demo", text)["id"]
    bridge.cancel_task("demo", task)
    return task


def test_clear_and_restore_files_and_protect_edited_copies(bridge):
    task = closed_task(bridge, "remember this")
    root = Path(bridge.project("demo")["root"])
    original = inventory(bridge, "demo")
    group = original["groups"][0]
    assert group["id"] == task and group["size"] > 0 and group["records"] > 0
    assert sum(f["size"] for f in group["files"]) == group["size"]
    paths = [root / item["path"] for item in group["files"]]
    content = [p.read_bytes() for p in paths]
    note = paths[0].parent / "my-note.txt"
    note.write_bytes(b"keep")
    clean(bridge, "demo", request_for(original, "copies", task))
    bridge.sync_documents("demo")
    assert not any(p.exists() for p in paths)
    assert bridge.validate_context("demo")["valid"]
    view = inventory(bridge, "demo")
    assert view["size"] == original["size"] + 4 - group["size"]
    assert view["records"] == original["records"]
    clean(bridge, "demo", request_for(view, "restore"))
    assert [p.read_bytes() for p in paths] == content and note.read_bytes() == b"keep"
    paths[-1].write_bytes(b"edited")
    with pytest.raises(BridgeError, match="edited"):
        clean(bridge, "demo", request_for(inventory(bridge, "demo"), "permanent", task))
    assert all(p.exists() for p in paths) and paths[-1].read_bytes() == b"edited"
    assert bridge.task("demo", task)


def test_permanent_history_selection_survives_migration_and_never_reuses_ids(bridge, tmp_path):
    first = closed_task(bridge, "first story")
    second = closed_task(bridge, "forget this story")
    goal = bridge.create_goal("demo", "retired goal")["id"]
    bridge.cancel_goal("demo", goal)
    view = inventory(bridge, "demo")
    clean(bridge, "demo", request_for(view, "permanent", second, goal))
    with pytest.raises(BridgeError, match="History changed"):
        clean(bridge, "demo", request_for(view, "permanent", first))
    bundle = bridge.export_project_bundle("demo")
    tables = json.loads(bundle)["payload"]["tables"]
    assert [row["id"] for row in tables["tasks"]] == [first]
    assert "forget this story" not in bundle and "retired goal" not in bundle
    assert not any(second in r["path"] for r in tables["artifacts"])
    assert bridge.store.one("SELECT sql FROM sqlite_master WHERE name='goal_events_no_delete'")
    assert bridge.store.one("SELECT sql FROM sqlite_master WHERE name='context_no_update'")
    other = CCCMCP(tmp_path / "other")
    target = tmp_path / "target"
    target.mkdir()
    other.import_project_bundle(bundle, target)
    assert other.create_task("demo", "another story")["id"] == "TASK-0003"
    assert other.create_goal("demo", "new goal")["id"] == "GOAL-0002"


def test_cleanup_route_requires_confirmation_and_protects_open_work(bridge):
    task = bridge.create_task("demo", "still open")["id"]
    client = TestClient(create_app(bridge.home, token="test-token"), headers={"X-CCC-UI-Token": "test-token"})
    url = "/api/projects/demo/storage"
    assert TestClient(client.app).get(url).status_code == 401
    view = client.get(url).json()
    assert view["groups"][0]["protected"]
    body = request_for(view, "permanent", task)
    assert client.post(url, json=body).status_code == 400
    bridge.cancel_task("demo", task)
    body = request_for(client.get(url).json(), "permanent", task)
    assert client.post(url, json={**body, "confirm": ""}).status_code == 400
    assert client.post(url, json=body).json()["count"] == 1
    assert not client.get(url).json()["groups"]
