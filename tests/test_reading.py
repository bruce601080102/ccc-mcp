"""Building a page reuses one database connection: opening one costs far more than a read."""

import sqlite3

import pytest
from phase_support import drive_goal, make_ready_goal, scripted_test


@pytest.fixture
def env(bridge, human, monkeypatch):
    bridge.planning_adapter_default = bridge.phase_adapter_default = bridge.goal_adapter_default = "fake"
    bridge.spawn_phase_worker = lambda run_id: None
    bridge.spawn_goal_worker = lambda run_id: None
    return bridge


def opened(monkeypatch, call):
    real, count = sqlite3.connect, []

    def connect(*args, **kwargs):
        count.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    call()
    monkeypatch.setattr(sqlite3, "connect", real)
    return len(count)


def test_the_tasks_page_does_not_open_a_connection_for_every_read(env, tmp_path, monkeypatch):
    goal = make_ready_goal(env, scripted_test(tmp_path, ["pass"]), phases=3)
    run = env.start_goal_run("demo", goal["id"], adapter="fake")
    drive_goal(env, run["id"])

    stage = env.store.one("SELECT id,task_id FROM goal_phase_runs LIMIT 1")
    for call in (lambda: env.work_overview("demo"), lambda: env.get_goal("demo", goal["id"]),
                 lambda: env.get_goal_run("demo", run["id"]), lambda: env.get_phase_run("demo", stage["id"]),
                 lambda: env.get_task_status("demo", stage["task_id"])):
        assert opened(monkeypatch, call) <= 6


def test_a_shared_read_still_sees_what_was_written_meanwhile(env):
    with env.store.reading():
        before = env.store.one("SELECT COUNT(*) AS n FROM operator_settings")["n"]
        env.store.execute("INSERT INTO operator_settings VALUES('reading-test','1')")
        assert env.store.one("SELECT COUNT(*) AS n FROM operator_settings")["n"] == before + 1
        with env.store.reading():                      # one inside another shares the same one
            assert env.store.one("SELECT 1 AS n")["n"] == 1
        assert env.store.one("SELECT 1 AS n")["n"] == 1
    assert getattr(env.store._transaction_state, "reader", None) is None
