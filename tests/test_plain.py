"""A stopped stage said again for someone who is not a programmer (core/plain.py)."""

import pytest
from phase_support import drive_goal, make_ready_goal, scripted_test
from starlette.testclient import TestClient

from ccc_mcp.adapters.agents.base import REPORT_MODELS
from ccc_mcp.core.plain_model import PlainNote
from ccc_mcp.interfaces.web import create_app


@pytest.fixture
def env(bridge, human, tmp_path, monkeypatch):
    bridge.planning_adapter_default = bridge.phase_adapter_default = bridge.goal_adapter_default = "fake"
    bridge.spawn_phase_worker = lambda run_id: None
    bridge.spawn_goal_worker = lambda run_id: None
    bridge.asked = []
    bridge.spawn_plain_worker = lambda project_id, run_id: bridge.asked.append((project_id, run_id))
    return bridge


def stopped(env, tmp_path):
    goal = make_ready_goal(env, scripted_test(tmp_path, ["fail"]), phases=1)
    run = env.start_goal_run("demo", goal["id"], adapter="fake", pm_scenario="needs_human")
    return drive_goal(env, run["id"])


def test_a_stop_is_asked_for_once_rewritten_and_then_shown(env, tmp_path):
    view = stopped(env, tmp_path)
    assert view["plain"]["status"] == "none"

    assert env.request_plain("demo", view["id"])["status"] == "pending"
    assert env.asked == [("demo", view["id"])]
    env.write_plain("demo", view["id"])                    # what the spawned process does

    shown = env.get_goal_run("demo", view["id"])["plain"]
    assert shown["status"] == "ok" and shown["summary"].startswith("Plain:")
    assert [item["level"] for item in shown["items"]] == ["must", "no_action"], "most important first"
    env.request_plain("demo", view["id"])
    assert len(env.asked) == 1, "the same words are not rewritten again"


def test_the_rewrite_reads_only_what_the_card_says_and_changes_nothing_about_the_run(env, tmp_path):
    view = stopped(env, tmp_path)
    source = env.plain_source("demo", view)
    assert source["report"]["why"] and source["buttons"], source
    assert source["recommended_button"] == source["buttons"][0], "the rewrite may name only the green button"

    env.write_plain("demo", view["id"])

    after = env.get_goal_run("demo", view["id"])
    assert (after["status"], after["reason"], after["detail"]) == (view["status"], view["reason"], view["detail"])
    assert REPORT_MODELS["plain_note"] is PlainNote


def test_a_rewrite_that_failed_says_so_and_is_tried_again_only_when_asked(env, tmp_path, monkeypatch):
    view = stopped(env, tmp_path)

    def broken(*args):
        raise RuntimeError("quota used up")

    monkeypatch.setattr(env, "_ask_plain", broken)
    env.write_plain("demo", view["id"])

    assert env.get_goal_run("demo", view["id"])["plain"]["status"] == "failed"
    assert env.request_plain("demo", view["id"])["status"] == "failed" and not env.asked
    assert env.request_plain("demo", view["id"], retry=True)["status"] == "pending" and env.asked


def test_the_page_asks_through_the_console(env, tmp_path, monkeypatch):
    view = stopped(env, tmp_path)
    app = create_app(env.home, token="t")
    monkeypatch.setattr(type(app.state.bridge), "spawn_plain_worker", lambda self, *args: None)
    client = TestClient(app)
    url = f"/api/projects/demo/goal-runs/{view['id']}/plain"

    assert client.post(url, json={}).status_code == 401
    answered = client.post(url, json={}, headers={"X-CCC-UI-Token": "t"})

    assert answered.status_code == 200 and answered.json()["status"] == "pending", answered.text
