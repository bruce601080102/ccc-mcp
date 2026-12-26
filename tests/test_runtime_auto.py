"""The project's runtime follows the language a goal asks for; a finished specification points the way
to code; and a document team's reviewer says what it is."""

import pytest

from ccc_mcp.core import runtime_auto
from ccc_mcp.core.flows import BUILTIN_FLOWS, choose_workflow, step_instruction
from ccc_mcp.core.runtime_auto import detect_language


@pytest.mark.parametrize("text, language, version", [
    ("請用 Go 語言開發 CLI，Go 1.22", "go", "1.22"),
    ("須使用 go 來開發。另外 officecli-patch Python 套件 0.1.8 是外部相依", "go", None),
    ("Implement it in Python using FastAPI", "python", None),
    ("The service is written in Rust", "rust", None),
])
def test_the_language_a_request_asks_for_is_read_from_its_words(text, language, version):
    found, hint, _ = detect_language([text])
    assert (found, hint) == (language, version)


@pytest.mark.parametrize("text", [
    "write a spec for a go-between service",         # "go" is an ordinary word
    "請整理需求",                                       # no language at all
    "用 Python 開發，也可以用 Go 開發",                   # two languages about equally
])
def test_nothing_is_decided_when_the_words_do_not_say_one_language(text):
    language, _, reason = detect_language([text])
    assert language is None and reason


def test_a_request_to_build_from_a_specification_goes_to_a_code_team():
    catalog = {key: {**flow, "id": key} for key, flow in BUILTIN_FLOWS.items()}
    assert choose_workflow("請撰寫 DA4 系統開發規格書", catalog, "standard")[0] == "spec"
    assert choose_workflow("請依照 docs/spec.md 規格書實作", catalog, "standard")[0] == "standard"
    assert choose_workflow("Build what the specification written by GOAL-0004 describes", catalog, "standard")[0] == "standard"


def test_a_document_teams_reviewer_is_told_that_no_code_applies():
    text = step_instruction("REVIEW", "Write the spec", document=True)
    assert "writes a document, not code" in text and "never block" in text
    assert "writes a document" not in step_instruction("REVIEW", "Write the spec")
    assert "writes a document" not in step_instruction("RD", "Write the spec", document=True)


def test_the_project_runtime_is_set_from_the_language_the_specification_names(bridge, tmp_path, monkeypatch):
    root = bridge.project("demo")["root"]
    from pathlib import Path
    (Path(root) / "docs").mkdir(exist_ok=True)
    (Path(root) / "docs" / "SPEC.md").write_text("開發語言為 Go。使用 Go 1.22 開發。", encoding="utf-8")
    (Path(root) / "go.mod").write_text("module demo\n", encoding="utf-8")
    seen = []
    go = str(tmp_path / "go" / "bin" / "go")          # absolute on every system, which "/opt/go" is not on Windows
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: seen.append(language) or [
        {"executable": go, "version": "1.22.4", "short_version": "1", "source": "PATH", "label": "PATH"},
    ])
    result = bridge.auto_configure_runtime("demo", "請依照 docs/SPEC.md 實作")
    assert result["status"] == "configured" and result["language"] == "go"
    settings = bridge.get_project_settings("demo")
    assert settings["runtime"]["language"] == "go" and settings["runtime"]["executable"] == go
    assert settings["test_command"] == ["go", "test", "./..."]
    assert seen == ["go"]
    # already set for that language: left alone
    assert bridge.auto_configure_runtime("demo", "請依照 docs/SPEC.md 實作")["status"] == "unchanged"


def test_nothing_is_changed_when_no_copy_is_installed_or_the_words_are_unclear(bridge, monkeypatch):
    before = bridge.get_project_settings("demo")["runtime"]
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: [])
    missing = bridge.auto_configure_runtime("demo", "請用 Rust 語言開發")
    assert missing["status"] == "not_found" and "Rust" in missing["reason"]
    vague = bridge.auto_configure_runtime("demo", "請把它做出來")
    assert vague["status"] == "undecided"
    assert bridge.get_project_settings("demo")["runtime"] == before


def test_a_finished_step_that_changed_files_nobody_can_check_is_not_reported_as_a_failed_run():
    import json

    from ccc_mcp.core.phase_repair import PhaseRepairMixin
    from ccc_mcp.core.phase_runner import REASONS

    def row(status, check):
        return {"status": status, "result": json.dumps({"comment_check": check})}

    blocked = {"ok": False, "violations": [], "requires_human_review": [".gitignore"]}
    assert PhaseRepairMixin._unchecked_comment_files(row("SUCCEEDED", blocked)) == [".gitignore"]
    assert PhaseRepairMixin._unchecked_comment_files(row("SUCCEEDED", {"ok": True})) == []
    assert PhaseRepairMixin._unchecked_comment_files(row("FAILED", blocked)) == []
    assert PhaseRepairMixin._unchecked_comment_files(None) == []
    text, resumable = REASONS["COMMENT_REVIEW_NEEDED"]
    assert resumable and "A person has to look" in text


def _blocked_task(bridge, check):
    import json

    task = bridge.create_task("demo", "Write a small module")["id"]
    bridge.store.execute(
        "INSERT INTO agent_executions(id,project_id,task_id,agent,role,context_version,instruction,adapter,"
        "options,status,package,result,error,worktree,cancel_requested,created,finished) "
        "VALUES('EXEC-t1','demo',?,'chatgpt','RD',1,'x','interactive','{}','SUCCEEDED','{}',?,'','',0,"
        "'2026-01-01T00:00:00+00:00','2026-01-01T00:00:01+00:00')",
        (task, json.dumps({"comment_check": check})))
    bridge.store.execute("UPDATE tasks SET state='BLOCKED' WHERE project_id='demo' AND id=?", (task,))
    return task


def test_a_person_can_accept_changes_to_files_that_could_not_be_checked(bridge):
    task = _blocked_task(bridge, {"ok": False, "violations": [], "requires_human_review": [".gitignore"]})
    done = bridge.accept_unchecked_comments("demo", task, "looked, fine")
    assert done["accepted_files"] == [".gitignore"]
    assert bridge.task("demo", task)["state"] == "AWAITING_PM_REVIEW"
    reason = bridge.store.one(
        "SELECT reason FROM task_events WHERE task_id=? ORDER BY seq DESC LIMIT 1", (task,))["reason"]
    assert ".gitignore" in reason and "accepted" in reason
    with pytest.raises(Exception, match="not waiting"):          # nothing left to accept the second time
        bridge.accept_unchecked_comments("demo", task)


def test_lost_python_comments_are_never_accepted_that_way(bridge):
    task = _blocked_task(bridge, {"ok": False, "violations": ["app.py"], "requires_human_review": []})
    with pytest.raises(Exception, match="put them back"):
        bridge.accept_unchecked_comments("demo", task)
    assert bridge.task("demo", task)["state"] == "BLOCKED"


def test_the_test_command_is_filled_in_from_the_project_files_so_nobody_has_to_know_it(bridge):
    from pathlib import Path
    root = Path(bridge.project("demo")["root"])
    bridge.configure_test_command("demo", None)
    assert bridge.pick_test_command("demo", "") is None                     # nothing to go on yet: undecided, no guess
    assert bridge.auto_configure_test_command("demo", "")["status"] == "undecided"

    (root / "package.json").write_text('{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}', encoding="utf-8")
    assert bridge.pick_test_command("demo", "") is None                     # npm's empty placeholder is not a test
    (root / "package.json").write_text('{"scripts": {"test": "vitest run"}}', encoding="utf-8")
    done = bridge.auto_configure_test_command("demo", "")
    assert done["status"] == "configured" and done["command"] == ["npm", "test"]
    assert bridge.get_project_settings("demo")["test_command"] == ["npm", "test"]

    # a person's own choice is never replaced
    bridge.configure_test_command("demo", ["make", "check"])
    assert bridge.auto_configure_test_command("demo", "請用 Go 開發")["status"] == "unchanged"
    assert bridge.get_project_settings("demo")["test_command"] == ["make", "check"]


def test_a_new_empty_project_gets_its_test_command_from_the_language_the_goal_asks_for(bridge):
    bridge.configure_test_command("demo", None)
    picked = bridge.pick_test_command("demo", "請用 Python 語言開發一個筆記 API")
    assert picked[0] == "python" and picked[1] == ["python", "-m", "pytest"]
    assert bridge.auto_configure_test_command("demo", "written in Rust")["command"] == ["cargo", "test"]


def test_a_go_project_is_tested_with_a_go_that_is_new_enough_even_when_the_goal_talks_about_python(
        bridge, tmp_path, monkeypatch):
    """Seen: a Go repository whose goal said "FastAPI skills" was set to Python, so `go test` ran with the first Go on the
    PATH, version 1.16, and failed on files that need 1.18 or newer."""
    from pathlib import Path
    root = Path(bridge.project("demo")["root"])
    (root / "go.mod").write_text("module demo\n\ngo 1.20\n", encoding="utf-8")
    bridge.configure_test_command("demo", ["go", "test", "./..."])
    bridge.configure_runtime("demo", {"language": "python", "version": "3.14", "executable": __import__("sys").executable})
    older, newer = str(tmp_path / "old" / "go"), str(tmp_path / "new" / "go")   # absolute on every system
    found = [{"executable": older, "version": "1.16.1", "short_version": "1", "source": "PATH", "label": "PATH"},
             {"executable": newer, "version": "1.27.4", "short_version": "1", "source": "PATH", "label": "PATH"}]
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: found if language == "go" else [])

    done = bridge.auto_configure_runtime("demo", "調整 da4-fastapi-skills，用 Python 範本產生 FastAPI 專案")

    assert done["status"] == "configured" and done["language"] == "go" and done["evidence"] == "the project's test command"
    assert bridge.get_project_settings("demo")["runtime"]["executable"] == newer

    # only an older Go installed: say so plainly and change nothing
    bridge.configure_runtime("demo", {"language": "python", "version": "3.14", "executable": __import__("sys").executable})
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: found[:1])
    old = bridge.auto_configure_runtime("demo", "請用 Python 開發")
    assert old["status"] == "not_found" and "go.mod asks for Go 1.20 or newer" in old["reason"]
    assert bridge.get_project_settings("demo")["runtime"]["language"] == "python"


def test_bare_tests_folder_distinguishes_node_from_pytest(tmp_path):
    from ccc_mcp.core.runtime_auto import test_command_from_files as detect

    tests = tmp_path / "tests"
    tests.mkdir()
    js = tests / "dashboard.test.js"
    js.write_text("const test = require('node:test');", encoding="utf-8")
    assert detect(tmp_path) == ("javascript", ["node", "--test"])
    py = tests / "test_other.py"
    py.touch()
    assert detect(tmp_path)[0] == "python"
    py.unlink()
    (tmp_path / "pyproject.toml").touch()
    assert detect(tmp_path)[0] == "python"
    (tmp_path / "package.json").write_text('{"scripts":{"test":"node --test"}}', encoding="utf-8")
    assert detect(tmp_path) == ("javascript", ["npm", "test"])
