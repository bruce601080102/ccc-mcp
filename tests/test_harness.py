"""Carrying your own set-up to another computer: what goes into the file, what never does, and how it comes back."""

import json
import zipfile

import pytest
from starlette.testclient import TestClient

from ccc_mcp.adapters import skill_catalog
from ccc_mcp.adapters.skills import install_skill
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.web import create_app

KEY = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3"


def skill(folder, name, extra=None):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: About {name}.\n---\nDo it.\n", encoding="utf-8")
    for relative, text in (extra or {}).items():
        (folder / relative).parent.mkdir(parents=True, exist_ok=True)
        (folder / relative).write_text(text, encoding="utf-8")


@pytest.fixture
def old_machine(bridge, human, tmp_path, monkeypatch):
    user = tmp_path / "old-user"
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    source = tmp_path / "src-skill"
    skill(source, "house-style")
    install_skill(bridge.home, str(source))
    skill(user / ".claude" / "skills" / "my-voice", "my-voice", {
        "notes/guide.md": "write plainly", ".env": "API_KEY=abc", ".env.example": "API_KEY=",
        "deploy.pem": "-----BEGIN PRIVATE KEY-----", "scripts/call.py": f'KEY = "{KEY}"',
        "__pycache__/x.pyc": "binary"})
    skill(user / ".claude" / "skills" / "from-directory", "from-directory")
    skill_catalog._save_records(bridge.home, {"from-directory": {"repo": "someone/tools", "tools": ["claude-code"]}})
    role = bridge.create_custom_role("demo", "Copy checker", "REVIEW", description="Checks wording",
                                     prompt={"mode": "freeform", "freeform": "Check the wording."})
    bridge.save_workflow("demo", ["SA", "RD", {"role_ref": role["id"]}], name="Wording flow", select=True)
    bridge.configure_role("demo", "RD", "claude", effort="high")
    bridge.configure_review_gate("demo", max_rounds=3)
    bridge.configure_test_command("demo", ["python", "-m", "pytest"])
    return bridge, user, role["id"]


def everything(bridge):
    have = bridge.harness_contents()
    return {"ccc_skills": [i["id"] for i in have["ccc_skills"]], "installed": [i["id"] for i in have["installed"]],
            "global_skills": [i["key"] for i in have["global_skills"]], "mcp": [i["name"] for i in have["mcp"]],
            "team": "demo"}


def test_it_lists_what_there_is_with_directory_skills_apart_from_hand_installed_ones(old_machine):
    bridge, _, _ = old_machine
    have = bridge.harness_contents()
    assert [i["id"] for i in have["ccc_skills"]] == ["house-style"]
    assert [(i["id"], i["repo"]) for i in have["installed"]] == [("from-directory", "someone/tools")]
    assert [i["key"] for i in have["global_skills"]] == ["claude-code/my-voice"]
    assert have["projects"][0]["id"] == "demo" and have["projects"][0]["roles"] == 1


def test_the_file_never_carries_keys_projects_or_paths(old_machine, tmp_path):
    bridge, _, _ = old_machine
    out = tmp_path / "pack.zip"
    got = bridge.export_harness(everything(bridge), out)

    with zipfile.ZipFile(out) as bundle:
        names = sorted(bundle.namelist())
        manifest_text = bundle.read("manifest.json").decode()
        whole = b"".join(bundle.read(name) for name in names)
    assert "skills/claude-code/my-voice/notes/guide.md" in names and "skills/claude-code/my-voice/.env.example" in names
    assert not any(name.endswith(("/.env", ".pem", "call.py", ".pyc")) for name in names), names
    assert {item["file"].rsplit("/", 1)[-1] for item in got["left_out"]} == {".env", "deploy.pem", "call.py"}
    assert KEY.encode() not in whole
    assert not any("from-directory/" in name for name in names), "a directory skill travels by name, not by copy"
    manifest = json.loads(manifest_text)
    assert manifest["installed"][0]["repo"] == "someone/tools"
    assert str(bridge.project("demo")["root"]) not in manifest_text and "pytest" not in json.dumps(manifest["team"])
    assert set(manifest["team"]) >= {"workflows", "roles", "custom_roles", "review_gate"}


def test_only_what_is_ticked_goes_in_and_nothing_ticked_is_refused(old_machine, tmp_path):
    bridge, _, _ = old_machine
    bridge.export_harness({"ccc_skills": ["house-style"], "global_skills": ["claude-code/not-there"]}, tmp_path / "a.zip")
    with zipfile.ZipFile(tmp_path / "a.zip") as bundle:
        assert {n.split("/")[2] for n in bundle.namelist() if n.startswith("skills/")} == {"house-style"}
    with pytest.raises(BridgeError, match="at least one"):
        bridge.export_harness({}, tmp_path / "b.zip")


def test_a_new_computer_gets_the_ticked_things_and_the_team_as_a_template(old_machine, tmp_path, monkeypatch):
    bridge, _, role_id = old_machine
    pack = tmp_path / "pack.zip"
    bridge.export_harness(everything(bridge), pack)

    # another computer: an empty user folder and a different project
    from ccc_mcp.service import CCCMCP

    user = tmp_path / "new-user"
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    skill(user / ".claude" / "skills" / "my-voice", "my-voice", {"mine.txt": "already here"})
    fresh = CCCMCP(tmp_path / "new-home")
    project = tmp_path / "other-project"
    project.mkdir()
    fresh.register_project(project, "other", "x")
    downloaded = []
    monkeypatch.setattr(skill_catalog, "install", lambda home, skill_id, tools, replace=False, log=print, repo=None,
                        packages=None: (downloaded.append((skill_id, repo, tools, packages)), {"packages": None})[-1])

    seen = fresh.inspect_harness(pack)
    assert {s["key"]: s["exists"] for s in seen["skills"]} == {"ccc/house-style": False, "claude-code/my-voice": True}
    assert seen["team"] == {"workflows": 1, "roles": 1}
    assert not (fresh.home / "skills").exists(), "looking changes nothing"

    got = fresh.import_harness(pack, {"skills": [s["key"] for s in seen["skills"]], "installed": ["from-directory"],
                                      "team": True}, log=lambda _: None)

    assert got["failed"] == []
    assert (fresh.home / "skills" / "house-style" / "SKILL.md").is_file()
    assert (user / ".claude" / "skills" / "my-voice" / "notes" / "guide.md").is_file()
    kept = list((fresh.home / "skill-backups").iterdir())
    assert len(kept) == 1 and (kept[0] / "mine.txt").is_file(), "what was there is kept"
    assert downloaded == [("from-directory", "someone/tools", ["claude-code"], False)]
    assert fresh.team_template() == {"workflows": 1, "roles": 1}

    applied = fresh.apply_team_template("other")

    assert len(applied["roles_to_confirm"]) == 1
    new_role = fresh.get_custom_role("other", applied["roles_to_confirm"][0])
    assert new_role["status"] == "imported_pending" and new_role["origin"] == "imported", "trusted only after confirming"
    settings = fresh.get_project_settings("other")
    assert settings["roles"]["RD"] == {"provider": "claude", "model": None, "effort": "high", "quota_fallback": None}
    assert settings["review_gate"]["max_rounds"] == 3
    flow = settings["workflows"][settings["workflow"]]
    assert flow["name"] == "Wording flow" and flow["steps"][-1]["role_ref"] == new_role["id"]
    assert settings["test_command"] in (None, []), "nothing about the old project's folder or tests"
    again = fresh.apply_team_template("other")
    assert again["roles_to_confirm"] == [], "applying twice does not duplicate roles"


def test_a_file_that_was_tampered_with_or_points_elsewhere_is_refused(old_machine, tmp_path):
    bridge, _, _ = old_machine
    pack = tmp_path / "pack.zip"
    bridge.export_harness({"ccc_skills": ["house-style"]}, pack)
    with zipfile.ZipFile(pack) as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
        data = {name: bundle.read(name) for name in bundle.namelist() if name != "manifest.json"}

    def rebuilt(change_manifest=lambda m: None, change_data=lambda d: None):
        m, d = json.loads(json.dumps(manifest)), dict(data)
        change_manifest(m)
        change_data(d)
        path = tmp_path / "bad.zip"
        with zipfile.ZipFile(path, "w") as bundle:
            for name, content in d.items():
                bundle.writestr(name, content)
            bundle.writestr("manifest.json", json.dumps(m))
        return path

    import hashlib

    def escape(m):
        m["files"]["skills/ccc/house-style/../../../evil"] = hashlib.sha256(b"x").hexdigest()

    for path in (
        rebuilt(change_data=lambda d: d.update({"skills/ccc/house-style/SKILL.md": b"changed"})),
        rebuilt(change_data=lambda d: d.update({"extra.txt": b"x"})),
        rebuilt(escape, lambda d: d.update({"skills/ccc/house-style/../../../evil": b"x"})),
        rebuilt(lambda m: m.update(skills=[{"area": "ccc", "name": "../up"}])),
        rebuilt(lambda m: m.update(installed=[{"id": "x", "repo": "not a repo", "tools": ["codex"]}])),
        rebuilt(lambda m: m.update(format="something-else")),
    ):
        with pytest.raises(BridgeError):
            bridge.inspect_harness(path)
    (tmp_path / "junk.zip").write_text("not a zip")
    with pytest.raises(BridgeError, match="not a MemoWagon harness"):
        bridge.inspect_harness(tmp_path / "junk.zip")


def test_the_console_exports_and_imports_only_with_its_token(old_machine, tmp_path):
    bridge, _, _ = old_machine
    client = TestClient(create_app(bridge.home, token="t"))
    head = {"X-CCC-UI-Token": "t"}
    assert client.get("/api/harness").status_code == 401
    assert client.post("/api/harness/export", json={"selection": {}}).status_code == 401
    got = client.post("/api/harness/export", json={"selection": {"ccc_skills": ["house-style"]}}, headers=head)
    assert got.status_code == 200 and got.headers["content-type"] == "application/zip"
    assert client.post("/api/harness/inspect", content=got.content).status_code == 401
    seen = client.post("/api/harness/inspect", content=got.content, headers=head)
    assert seen.status_code == 200 and seen.json()["skills"][0]["key"] == "ccc/house-style"
    assert client.post("/api/harness/inspect", content=b"junk", headers=head).status_code == 400


def test_no_mcp_tool_can_export_or_import(bridge):
    import asyncio

    from ccc_mcp.interfaces.server import create_server

    names = [tool.name for tool in asyncio.run(create_server(bridge.home).list_tools())]
    assert not any("harness" in name for name in names), names


def test_a_listed_skill_installed_before_its_source_was_recorded_still_travels_by_name(old_machine):
    bridge, user, _ = old_machine
    skill(user / ".claude" / "skills" / "ppt-master", "ppt-master", {"templates/big.txt": "x"})
    skill_catalog._save_records(bridge.home, {"ppt-master": {"method": "download", "tools": ["claude-code"]}})
    have = bridge.harness_contents()
    assert [(i["id"], i["repo"]) for i in have["installed"]] == [("ppt-master", "hugohe3/ppt-master")]
    assert "claude-code/ppt-master" not in [i["key"] for i in have["global_skills"]]
