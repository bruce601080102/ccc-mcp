"""Files attached to a chat message: kept outside the project, named in the prompt, shown to Codex as pictures when
they are pictures, and refused when they are programs, empty or too large."""

import json
import os
import time

import pytest
from test_chat import BASE, install_chat_cli, new_chat
from test_chat import client as client  # the fixture: pytest finds it by this name

from ccc_mcp.core import chat as chat_module

ATTACH = "/api/projects/demo/chat-attachments"


def upload(client, name, data=b"hello", status=200):
    got = client.post(f"{ATTACH}?name={name}", content=data, headers={"Content-Type": "application/octet-stream"})
    assert got.status_code == status, got.text
    return got.json()


@pytest.mark.parametrize("tool", ["codex", "claude"])
def test_an_attached_file_reaches_the_tool_by_its_path_and_stays_out_of_the_project(client, tmp_path, monkeypatch, tool):
    calls = install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    before = sorted(p.name for p in (tmp_path / "repo").iterdir())
    notes = upload(client, "notes.txt", b"the board numbers")
    picture = upload(client, "chart.png", b"\x89PNG fake")
    chat = new_chat(client, tool)

    sent = client.post(f"{BASE}/{chat}/messages", json={"text": "look at these", "attachments": [notes["id"], picture["id"]]})
    assert sent.status_code == 200, sent.text
    deadline = time.time() + 40
    while client.get(f"{BASE}/{chat}").json()["running"]:
        assert time.time() < deadline
        time.sleep(0.2)
    seen = client.get(f"{BASE}/{chat}").json()

    (call,) = calls()
    folder = tmp_path / "home" / "chat-files" / chat
    assert (folder / f"{notes['id']}-notes.txt").read_text() == "the board numbers"
    assert f"{folder}/{notes['id']}-notes.txt" in call["prompt"] and "do not run them" in call["prompt"]
    assert sorted(p.name for p in (tmp_path / "repo").iterdir()) == before, "nothing was put in the project"
    joined = " ".join(call["argv"])
    if tool == "claude":
        assert f"--add-dir {folder}" in joined
    else:
        assert f"--image={folder}/{picture['id']}-chart.png" in call["argv"] and "notes.txt" not in joined
    shown = [e for e in seen["events"] if e["kind"] == "attachment"]
    assert [json.loads(e["text"])["name"] for e in shown] == ["notes.txt", "chart.png"]
    assert not list((tmp_path / "home" / "chat-files" / "demo" / "staging").glob("*")), "what was sent left the waiting area"


def test_files_alone_are_a_message_and_the_chat_is_cleaned_up_with_its_files(client, tmp_path, monkeypatch):
    calls = install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    one = upload(client, "brief.md", b"# brief")
    chat = new_chat(client)
    sent = client.post(f"{BASE}/{chat}/messages", json={"text": "", "attachments": [one["id"]]})
    assert sent.status_code == 200, sent.text
    deadline = time.time() + 40
    while client.get(f"{BASE}/{chat}").json()["running"]:
        assert time.time() < deadline
        time.sleep(0.2)
    assert "Only files are attached" in calls()[0]["prompt"]
    folder = tmp_path / "home" / "chat-files" / chat
    assert folder.is_dir()
    assert client.post(f"{BASE}/{chat}/delete", json={}).status_code == 200
    assert not folder.exists()


def test_what_cannot_be_attached_is_said_so(client, tmp_path, monkeypatch):
    for name in ("run-me.exe", "setup.bat", "Tool.APP"):
        assert "Programs cannot be attached" in client.post(f"{ATTACH}?name={name}", content=b"x").json()["error"]
    assert client.post(f"{ATTACH}?name=empty.txt", content=b"").status_code == 400
    assert client.post(f"{ATTACH}?name=").status_code == 400
    monkeypatch.setattr(chat_module, "ATTACH_MAX_FILE", 10)
    assert "at most" in client.post(f"{ATTACH}?name=big.txt", content=b"x" * 11).json()["error"]
    monkeypatch.undo()
    # the name cannot reach outside the waiting area
    got = upload(client, "..%2F..%2Fetc%2Fpasswd.txt")
    assert got["name"] == "passwd.txt"
    staged = list((tmp_path / "home" / "chat-files" / "demo" / "staging").iterdir())
    assert [p.name for p in staged] == [f"{got['id']}-passwd.txt"]
    for bad in ("ATT-zzzz", "../x", "ATT-" + "0" * 12):
        sent = client.post(f"{BASE}/{new_chat(client)}/messages", json={"text": "hi", "attachments": [bad]})
        assert sent.status_code == 400


def test_too_many_files_and_unknown_fields_are_refused_and_a_dropped_file_is_gone(client, tmp_path, monkeypatch):
    install_chat_cli(tmp_path, monkeypatch)
    client.app.state.bridge.authorize_project_local("demo")
    ids = [upload(client, f"f{i}.txt")["id"] for i in range(chat_module.ATTACH_MAX_COUNT + 1)]
    chat = new_chat(client)
    assert "At most" in client.post(f"{BASE}/{chat}/messages", json={"text": "x", "attachments": ids}).json()["error"]
    assert client.post(f"{BASE}/{chat}/messages", json={"text": "x", "attachments": [], "path": "/etc"}).status_code == 400
    dropped = client.post(f"/api/projects/demo/chat-attachments/{ids[0]}/drop", json={})
    assert dropped.json() == {"dropped": True}
    assert "gone" in client.post(f"{BASE}/{chat}/messages", json={"text": "x", "attachments": ids[:1]}).json()["error"]


def test_waiting_files_nobody_sent_are_cleared_after_a_day(client, tmp_path):
    old = upload(client, "old.txt")
    staged = next((tmp_path / "home" / "chat-files" / "demo" / "staging").glob(f"{old['id']}-*"))
    os.utime(staged, (time.time() - 3 * 86400,) * 2)
    upload(client, "new.txt")
    assert not staged.exists()


def test_only_the_console_can_attach(client):
    bare = type(client)(client.app)
    assert bare.post(f"{ATTACH}?name=a.txt", content=b"x").status_code == 401
