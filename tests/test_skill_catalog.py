"""Built-in skills: installed where `npx skills add` puts them, by that command or, with an older Node, by ccc-mcp.

Nothing here touches the internet or the real user folder: the repository is a local one, `npx` is a script and
HOME is a temporary folder."""

import json
import os
import stat
import subprocess
import time

import pytest
from starlette.testclient import TestClient

from ccc_mcp.adapters import skill_catalog as catalog
from ccc_mcp.adapters.skills import _parse_skill_md, discover_skills
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.web import create_app

SKILL = "---\nname: ppt-master\ndescription: >\n  Makes decks\n  from documents.\n---\n\nRun python3 scripts/make.py.\n"


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """A user folder, a ccc-mcp home, and a local repository shaped like the real one."""
    user, home = tmp_path / "user", tmp_path / "ccc"
    user.mkdir()
    home.mkdir()
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    repo = tmp_path / "origin"
    folder = repo / "skills" / "ppt-master"
    (folder / "scripts").mkdir(parents=True)
    (folder / "SKILL.md").write_text(SKILL, encoding="utf-8")
    (folder / "scripts" / "make.py").write_text("print('deck')\n", encoding="utf-8")
    (folder / "requirements.txt").write_text("", encoding="utf-8")
    (repo / "examples").mkdir()
    (repo / "examples" / "big.bin").write_text("x" * 100, encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["config", "uploadpack.allowFilter", "true"], ["add", "."],
                 ["-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-qm", "i"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    return user, home, repo


def skill_dirs(user):
    return user / ".claude" / "skills" / "ppt-master", user / ".agents" / "skills" / "ppt-master"


def test_an_old_node_means_ccc_mcp_downloads_only_that_skill_into_both_places(machine, monkeypatch):
    user, home, repo = machine
    monkeypatch.setattr(catalog, "node_version", lambda: (20, 3))
    log = []

    got = catalog.install(home, "ppt-master", ["claude-code", "codex"], log=log.append, source_url=repo.as_uri())

    claude, codex = skill_dirs(user)
    assert got["method"] == "download" and got["paths"] == [str(claude), str(codex)]
    assert got["packages"] is True, got["packages_error"]
    for folder in (claude, codex):
        assert (folder / "scripts" / "make.py").is_file()
        assert not (folder.parent / "examples").exists()
        text = (folder / "SKILL.md").read_text(encoding="utf-8")
        assert str(catalog.env_python(home, "ppt-master")) in text and text.count("added by MemoWagon") == 1
    assert catalog.env_python(home, "ppt-master").is_file(), "its own Python environment"
    assert any("sparse-checkout" in line for line in log)
    assert catalog.status(home)["skills"][0]["installed"] == {"claude-code": True, "codex": True, "gemini": False}
    assert {item["provider"] for item in discover_skills(home) if item["name"] == "ppt-master"} == {"Claude Code", "Codex"}


def test_installing_again_asks_first_keeps_the_old_copy_and_does_not_repeat_the_note(machine, monkeypatch):
    user, home, repo = machine
    monkeypatch.setattr(catalog, "node_version", lambda: (20, 3))
    catalog.install(home, "ppt-master", ["claude-code"], log=lambda _: None, source_url=repo.as_uri())
    claude, codex = skill_dirs(user)
    assert not codex.exists(), "only what was chosen"
    (claude / "mine.txt").write_text("a file of my own", encoding="utf-8")
    with pytest.raises(BridgeError, match="Already installed"):
        catalog.install(home, "ppt-master", ["claude-code"], log=lambda _: None, source_url=repo.as_uri())

    catalog.install(home, "ppt-master", ["claude-code"], replace=True, log=lambda _: None, source_url=repo.as_uri())

    assert not (claude / "mine.txt").exists()
    kept = list((home / "skill-backups").iterdir())
    assert len(kept) == 1 and (kept[0] / "mine.txt").is_file()
    assert (claude / "SKILL.md").read_text(encoding="utf-8").count("added by MemoWagon") == 1

    removed = catalog.remove(home, "ppt-master", ["claude-code"])
    assert removed["removed"] and not claude.exists() and not catalog.env_dir(home, "ppt-master").exists()
    assert len(list((home / "skill-backups").iterdir())) == 2, "moved, not deleted"


def test_a_new_enough_node_runs_exactly_the_published_commands_with_reporting_off(machine, monkeypatch, tmp_path):
    user, home, _ = machine
    record = tmp_path / "npx.log"
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    npx = bin_folder / "npx"
    npx.write_text(
        "#!/bin/sh\n"
        f'echo "$* | telemetry=$DISABLE_TELEMETRY dnt=$DO_NOT_TRACK" >> "{record}"\n'
        'case "$*" in *"-a codex"*) d="$HOME/.agents/skills/ppt-master" ;; *) d="$HOME/.claude/skills/ppt-master" ;; esac\n'
        'mkdir -p "$d" && printf -- "---\\nname: ppt-master\\n---\\nbody\\n" > "$d/SKILL.md" && : > "$d/requirements.txt"\n')
    npx.chmod(npx.stat().st_mode | stat.S_IXUSR)
    if os.name == "nt":
        pytest.skip("the stand-in npx is a shell script")
    monkeypatch.setenv("PATH", f"{bin_folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(catalog, "node_version", lambda: (22, 20))
    monkeypatch.setattr(catalog, "_install_packages", lambda *args: None)

    got = catalog.install(home, "ppt-master", ["codex", "claude-code"], log=lambda _: None)

    assert got["method"] == "npx"
    assert record.read_text().splitlines() == [
        "-y skills add hugohe3/ppt-master --skill ppt-master -a codex -g -y | telemetry=1 dnt=1",
        "-y skills add hugohe3/ppt-master --skill ppt-master -a claude-code -g -y | telemetry=1 dnt=1"]


@pytest.mark.parametrize("version, method", [((20, 3), "download"), ((22, 19), "download"), ((22, 20), "npx"),
                                             ((24, 0), "npx"), (None, "download")])
def test_which_way_is_used_depends_on_node(monkeypatch, version, method):
    monkeypatch.setattr(catalog, "node_version", lambda: version)
    monkeypatch.setattr(catalog.shutil, "which", lambda name: "/usr/bin/" + name)
    assert catalog.install_method() == method


def test_only_listed_skills_and_tools_can_be_asked_for(machine):
    _, home, _ = machine
    for skill_id, tools in (("../../etc", ["codex"]), ("something-else", ["codex"]), ("ppt-master", []),
                            ("ppt-master", ["cursor"])):
        with pytest.raises(BridgeError):
            catalog.install(home, skill_id, tools, log=lambda _: None)


def test_a_skill_with_links_in_it_is_not_installed(machine, monkeypatch, tmp_path):
    user, home, repo = machine
    if os.name == "nt":
        pytest.skip("symbolic links need rights on Windows")
    monkeypatch.setattr(catalog, "node_version", lambda: (20, 3))
    secret = tmp_path / "secret.txt"
    secret.write_text("private", encoding="utf-8")
    (repo / "skills" / "ppt-master" / "leak").symlink_to(secret)
    for args in (["add", "."], ["-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-qm", "link"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    with pytest.raises(BridgeError, match="symbolic links"):
        catalog.install(home, "ppt-master", ["claude-code"], log=lambda _: None, source_url=repo.as_uri())
    assert not skill_dirs(user)[0].exists()


def test_packages_that_fail_are_said_to_have_failed_while_the_skill_stays(machine, monkeypatch):
    user, home, repo = machine
    monkeypatch.setattr(catalog, "node_version", lambda: (20, 3))
    monkeypatch.setattr(catalog, "find_python", lambda bounds: None)

    got = catalog.install(home, "ppt-master", ["codex"], log=lambda _: None, source_url=repo.as_uri())

    assert got["packages"] is False and "Python 3.10 to 3.14" in got["packages_error"]
    assert (skill_dirs(user)[1] / "SKILL.md").is_file()


def test_a_description_written_as_a_block_is_read_as_text():
    meta, body = _parse_skill_md(SKILL)
    assert meta["description"] == "Makes decks from documents." and meta["name"] == "ppt-master"
    assert body.startswith("Run python3")


def test_the_console_installs_with_its_token_and_reports_progress(machine, monkeypatch):
    _, home, repo = machine
    asked = []
    monkeypatch.setattr(catalog, "install", lambda h, skill, tools, replace, log, repo=None, packages=None: (
        asked.append((skill, tools, replace)), log("$ doing it"), {"id": skill, "packages": True})[-1])
    client = TestClient(create_app(home, token="t"))
    head = {"X-CCC-UI-Token": "t"}
    assert client.get("/api/skills/builtin").status_code == 401
    assert client.post("/api/skills/builtin/ppt-master/install", json={"tools": ["codex"]}).status_code == 401
    assert client.post("/api/skills/builtin/nope/install", json={"tools": ["codex"]}, headers=head).status_code == 400
    assert client.post("/api/skills/builtin/ppt-master/install", json={"tools": ["codex"]}, headers=head).status_code == 200
    deadline = time.time() + 5
    while time.time() < deadline:
        view = client.get("/api/skills/builtin", headers=head).json()
        if view["job"]["state"] != "running":
            break
        time.sleep(0.05)
    assert asked == [("ppt-master", ["codex"], False)]
    assert view["job"]["state"] == "done" and view["job"]["log"] == ["$ doing it"]
    assert view["skills"][0]["plan"]["codex"] and json.dumps(view)


def test_no_mcp_tool_can_install_a_built_in_skill(bridge):
    import asyncio

    from ccc_mcp.interfaces.server import create_server

    names = [tool.name for tool in asyncio.run(create_server(bridge.home).list_tools())]
    assert not any("skill" in name and ("install" in name or "builtin" in name) for name in names), names


# ---- search, then install what was picked ---------------------------------------------------------------

def answer(*skills):
    seen = []

    def fetch(url):
        seen.append(url)
        return json.dumps({"query": "x", "skills": list(skills)}).encode()

    return fetch, seen


def test_a_search_asks_the_directory_for_the_words_only_and_lists_what_could_be_installed(machine):
    fetch, seen = answer(
        {"id": "anthropics/skills/pptx", "source": "anthropics/skills", "skillId": "pptx", "name": "pptx", "installs": 100},
        {"id": "x/y/bad", "source": "mintlify.com", "skillId": "bad", "name": "bad", "installs": 1},
        {"id": "a/b/c", "source": "a/b", "skillId": "../escape", "name": "../escape", "installs": 1},
        {"id": "a/b/d", "source": "a/..", "skillId": "d", "name": "d", "installs": 1},
        {"id": "javascript:alert(1)", "source": "o/r", "skillId": "ok-name", "name": "ok-name", "installs": "many"},
        {"id": "anthropics/skills/pptx", "source": "anthropics/skills", "skillId": "pptx", "name": "pptx", "installs": 100},
        "nonsense")

    got = catalog.search("  slide   deck ", fetch=fetch)

    assert seen == ["https://skills.sh/api/search?q=slide+deck"]
    assert [(r["repo"], r["name"], r["installs"]) for r in got["results"]] == [
        ("anthropics/skills", "pptx", 100), ("o/r", "ok-name", 0)]
    assert got["results"][0]["page"] == "https://skills.sh/anthropics/skills/pptx" and got["results"][1]["page"] == ""
    assert got["results"][0]["installed"] == {"claude-code": False, "codex": False, "gemini": False}


def test_a_search_that_cannot_be_done_says_so(machine):
    with pytest.raises(BridgeError, match="two characters"):
        catalog.search("a", fetch=lambda url: b"")
    with pytest.raises(BridgeError, match="could not be searched"):
        catalog.search("slides", fetch=lambda url: b"<html>down</html>")


def repository(tmp_path, files):
    repo = tmp_path / "other"
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["config", "uploadpack.allowFilter", "true"], ["add", "."],
                 ["-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-qm", "i"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    return repo


@pytest.mark.parametrize("files, skill", [
    ({"skills/report-writer/SKILL.md": "---\nname: report-writer\n---\nWrite.\n", "skills/other/SKILL.md": "x"}, "report-writer"),
    ({"packages/a/b/SKILL.md": "---\nname: report-writer\n---\nWrite.\n"}, "report-writer"),
    ({"SKILL.md": "---\nname: report-writer\n---\nWrite.\n", "helper.py": "x = 1\n"}, "report-writer"),
])
def test_a_picked_skill_is_found_wherever_the_repository_keeps_it(machine, monkeypatch, tmp_path, files, skill):
    user, home, _ = machine
    monkeypatch.setattr(catalog, "node_version", lambda: (20, 3))
    repo = repository(tmp_path, files)

    got = catalog.install(home, skill, ["claude-code"], repo="someone/tools", log=lambda _: None, source_url=repo.as_uri())

    folder = user / ".claude" / "skills" / skill
    assert "Write." in (folder / "SKILL.md").read_text(encoding="utf-8") and not (folder / ".git").exists()
    assert got["packages"] is None and not catalog.env_dir(home, skill).exists()
    listed = {item["id"]: item for item in catalog.status(home)["skills"]}
    assert listed[skill]["listed"] is False and listed[skill]["repo"] == "someone/tools"
    assert catalog.remove(home, skill, ["claude-code"])["removed"] and not folder.exists()


def test_packages_of_a_picked_skill_are_installed_only_when_asked(machine, monkeypatch, tmp_path):
    user, home, _ = machine
    monkeypatch.setattr(catalog, "node_version", lambda: (20, 3))
    repo = repository(tmp_path, {"s/tool/SKILL.md": "---\nname: tool\n---\nbody\n", "s/tool/requirements.txt": ""})
    asked = []
    monkeypatch.setattr(catalog, "_install_packages", lambda *args: asked.append(args[1]))

    first = catalog.install(home, "tool", ["codex"], repo="someone/tools", log=lambda _: None, source_url=repo.as_uri())
    assert first["packages_skipped"] is True and asked == []
    catalog.install(home, "tool", ["codex"], replace=True, repo="someone/tools", packages=True, log=lambda _: None,
                    source_url=repo.as_uri())
    assert asked == ["tool"]


def test_a_picked_skill_never_overwrites_one_of_the_same_name_unasked(machine, monkeypatch, tmp_path):
    user, home, _ = machine
    monkeypatch.setattr(catalog, "node_version", lambda: (20, 3))
    mine = user / ".claude" / "skills" / "design"
    mine.mkdir(parents=True)
    (mine / "SKILL.md").write_text("my own design notes", encoding="utf-8")
    with pytest.raises(BridgeError, match="Already installed"):
        catalog.install(home, "design", ["claude-code"], repo="someone/tools", log=lambda _: None)
    assert (mine / "SKILL.md").read_text(encoding="utf-8") == "my own design notes"
    with pytest.raises(BridgeError, match="did not install"):
        catalog.remove(home, "design", ["claude-code"])
    assert mine.is_dir()


def test_nothing_but_a_repository_and_a_skill_name_is_accepted(machine):
    _, home, _ = machine
    for skill, repo in (("ok", "not a repo"), ("ok", "a/b;rm -rf"), ("ok", "https://evil/x"), ("ok", "--upload-pack=x/y"),
                        ("../x", "a/b"), ("--global", "a/b"), ("ok", "a/.."), ("ok", None)):
        with pytest.raises(BridgeError):
            catalog.entry(skill, repo)


def test_the_console_searches_only_with_its_token(machine, monkeypatch):
    _, home, _ = machine
    monkeypatch.setattr(catalog, "search", lambda q: {"query": q, "results": []})
    client = TestClient(create_app(home, token="t"))
    assert client.get("/api/skills/search?q=slides").status_code == 401
    assert client.get("/api/skills/search?q=slides", headers={"X-CCC-UI-Token": "t"}).json() == {"query": "slides", "results": []}


def test_a_search_that_gets_a_web_page_says_so_and_what_to_check():
    """A company network that answers with its own page used to read "JSONDecodeError"."""
    with pytest.raises(BridgeError, match="answered with a web page, not search results"):
        catalog.search("slide deck", fetch=lambda url: b"<html><body>Access blocked</body></html>")
    with pytest.raises(BridgeError, match="not search results"):
        catalog.search("slide deck", fetch=lambda url: b"")


def test_listing_skills_reads_only_each_guide_not_every_file_in_the_folder(machine, monkeypatch):
    """The Skills page took seconds because every file of every skill was read just to list them."""
    from pathlib import Path

    user, home, _ = machine
    folder = user / ".claude" / "skills" / "big"
    (folder / "assets").mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: big\ndescription: A big one.\n---\n\nWrite the text.\n", encoding="utf-8")
    (folder / "assets" / "data.bin").write_text("x" * 100, encoding="utf-8")
    read = []
    original = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: (read.append(self.name), original(self))[1])

    found = [item for item in discover_skills(home) if item["name"] == "big"]

    assert found and found[0]["usable"]
    assert "SKILL.md" in read and "data.bin" not in read
