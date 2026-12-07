"""A one-off task that only wrote documents is not held to the code tests."""

import sys
from pathlib import Path

import pytest
from conftest import approve, dispatch

from ccc_mcp.adapters.test_runner import _test_extra

FAILING = [sys.executable, "-c", "raise SystemExit(1)"]


@pytest.fixture
def writing_task(bridge, human):
    """A task whose developer has been sent to work, in the project folder itself."""
    bridge.authorize_project_local("demo")
    bridge.configure_test_command("demo", FAILING)
    bridge.configure_workspace_mode("demo", "project")
    root = bridge.project("demo")["root"]
    task = bridge.create_task("demo", "Rewrite the README")["id"]
    return bridge, task, Path(root)


def sent(bridge, monkeypatch):
    monkeypatch.setattr(bridge, "spawn_worker", lambda *args: None)
    approve(bridge)
    execution = dispatch(bridge, "RD")["execution_id"]
    # what the worker does when the step ends: its workspace is recorded
    bridge.store.execute("UPDATE agent_executions SET status='SUCCEEDED', worktree=? WHERE id=?",
                         (str(bridge.project("demo")["root"]), execution))


def test_only_documents_changed_means_no_code_test_and_a_person_can_still_run_it(writing_task, monkeypatch):
    bridge, task, root = writing_task
    (root / "left_over.py").write_text("x = 1\n", encoding="utf-8")       # unfinished work that was there before
    sent(bridge, monkeypatch)
    options = bridge.store.one("SELECT options FROM agent_executions WHERE task_id=?", (task,))["options"]
    assert '"files_before"' in options
    (root / "README.md").write_text("new words\n", encoding="utf-8")
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "guide.md").write_text("more words\n", encoding="utf-8")

    result = bridge.run_configured_test_command("demo", task)

    assert result["documents_only"] is True and result["executed_by_host"] is False
    assert not bridge._host_test_failed("demo", task) and not bridge._host_tests_unverified("demo", task)
    assert bridge.run_configured_test_command("demo", task, requested=True)["executed_by_host"] is True


@pytest.mark.parametrize("also", ["app.py", "requirements.txt", "src/notes.md"])
def test_anything_else_changed_is_tested_as_before(writing_task, monkeypatch, also):
    bridge, task, root = writing_task
    sent(bridge, monkeypatch)
    (root / "README.md").write_text("new words\n", encoding="utf-8")
    (root / also).parent.mkdir(parents=True, exist_ok=True)
    (root / also).write_text("changed\n", encoding="utf-8")

    assert bridge.run_configured_test_command("demo", task)["executed_by_host"] is True


def test_a_task_that_changed_nothing_or_has_no_record_is_tested(writing_task, monkeypatch):
    bridge, task, root = writing_task
    assert bridge._only_documents_changed("demo", task) is False         # nobody was sent to write yet
    sent(bridge, monkeypatch)
    assert bridge._only_documents_changed("demo", task) is False


@pytest.mark.parametrize("extras, expected", [
    ('test = ["pytest"]', "test"),
    ('dev = ["pytest>=8,<10", "ruff"]', "dev"),
    ('tests = ["Pytest"]\ndev = ["pytest"]', "tests"),
    ('dev = ["ruff", "pytest-asyncio"]', None),      # nothing that brings pytest itself
    ('docs = ["sphinx"]', None),
])
def test_the_projects_own_extra_that_brings_pytest_is_installed(tmp_path, extras, expected):
    (tmp_path / "pyproject.toml").write_text(f"[project.optional-dependencies]\n{extras}\n", encoding="utf-8")
    assert _test_extra(tmp_path) == expected

