"""A step that did not run because an AI tool's sign-in expired is said to be exactly that, on the task and on the goal."""

import phase_support
import pytest
from phase_support import (
    PHASES,
    drive_goal,
    install_fake_cli,
    make_ready_goal,
    make_slug_project,
)

from ccc_mcp.infra.telemetry import sign_in_tool, unusable_model

SIGNED_OUT = "Failed to authenticate: OAuth session expired and could not be refreshed"


@pytest.mark.parametrize("message, agent, expected", [
    ("BridgeError: Claude exited 1: " + SIGNED_OUT, None, "claude"),
    ("BridgeError: Claude exited 1: Not logged in · Please run /login", "claude", "claude"),
    ("Agent exited 1: 401 Unauthorized: your access token could not be refreshed", "codex", "codex"),
    ("Codex exited 1: Your refresh token was already used. Please log in again.", None, "codex"),
    # the record's own tool wins over a name that merely appears in the text
    ("Agent exited 1: " + SIGNED_OUT + " (Claude)", "codex", "codex"),
    # an error that says nothing about signing in is not one
    ("BridgeError: Possible secret detected; remove credentials before saving", "claude", None),
    ("BridgeError: Claude exited 1: You've hit your usage limit", "claude", None),
    ("BridgeError: Claude exited 3: simulated provider crash", "claude", None),
    ("", "claude", None),
    (None, None, None),
    # signed out, but nothing says which tool: no guess
    ("Agent exited 1: " + SIGNED_OUT, None, None),
])
def test_only_a_sign_in_failure_is_recognised_and_it_names_the_tool(message, agent, expected):
    assert sign_in_tool(message, agent) == expected


@pytest.fixture
def stopped_on_sign_in(bridge, human, tmp_path, monkeypatch):
    """A real-adapter goal whose developer's CLI says the sign-in is gone."""
    bridge.phase_adapter_default = bridge.goal_adapter_default = "real"
    bridge.spawn_phase_worker = lambda run_id: None
    bridge.spawn_goal_worker = lambda run_id: None
    make_slug_project(bridge, tmp_path)

    def start(message):
        monkeypatch.setattr(phase_support, "FAKE_PHASE_CLI",
                            phase_support.FAKE_PHASE_CLI.replace("simulated provider crash", message))
        install_fake_cli(tmp_path, monkeypatch, phases=PHASES, fail={"RD": [1]})
        goal = make_ready_goal(bridge, [phase_support.sys.executable, "-m", "pytest", "-q"], phases=2)
        run = bridge.start_goal_run("demo", goal["id"])
        return drive_goal(bridge, run["id"])

    return start


def test_a_goal_stopped_by_a_signed_out_tool_says_which_tool_and_is_not_explained_by_that_tool(
        stopped_on_sign_in, bridge):
    done = stopped_on_sign_in(SIGNED_OUT)

    assert done["status"] == "WAITING_USER" and done["reason"] == "PHASE_NEEDS_PERSON", (done["status"], done["reason"])
    assert done["detail"]["sign_in"] == "claude" and done["detail"]["sign_in_role"] == "RD"
    # asking the signed-out tool to put the stop into plain words would only fail the same way
    assert bridge.plain_source("demo", done) is None

    task = bridge.get_task_status("demo", "GOAL-0001-P1")
    failed = [e for e in task["executions"] if e["status"] == "FAILED"]
    assert failed and failed[-1]["sign_in"] == "claude"
    assert all("sign_in" not in e for e in task["executions"] if e["status"] != "FAILED")


def test_a_failure_that_is_not_about_signing_in_is_left_alone(stopped_on_sign_in, bridge):
    done = stopped_on_sign_in("simulated provider crash")

    assert done["status"] == "WAITING_USER"
    assert "sign_in" not in done["detail"]
    failed = [e for e in bridge.get_task_status("demo", "GOAL-0001-P1")["executions"] if e["status"] == "FAILED"]
    assert failed and failed[-1]["sign_in"] is None


NO_MODEL = "The 'gpt-9-sol' model is not supported when using Codex with a ChatGPT account."


def test_only_a_refused_model_is_recognised_and_it_names_tool_and_model():
    error = 'AgentProcessError: Agent exited 1: {"type":"error","status":400,"error":{"message":"' + NO_MODEL + '"}}'
    assert unusable_model(error, "codex") == {"tool": "codex", "model": "gpt-9-sol"}
    assert unusable_model(error, "chatgpt") is None
    assert unusable_model("Agent exited 1: You've hit your usage limit", "codex") is None
    assert unusable_model(None, "codex") is None


def test_a_goal_stopped_on_a_refused_model_says_which_model(stopped_on_sign_in, bridge):
    done = stopped_on_sign_in(NO_MODEL.replace("'", "\\'"))

    assert done["status"] == "WAITING_USER", (done["status"], done["reason"])
    assert done["detail"]["bad_model"] == {"tool": "claude", "model": "gpt-9-sol"}
    assert bridge.plain_source("demo", done) is None      # the tool that cannot run is not asked to explain
    failed = [e for e in bridge.get_task_status("demo", "GOAL-0001-P1")["executions"] if e["status"] == "FAILED"]
    assert failed[-1]["bad_model"]["model"] == "gpt-9-sol"
