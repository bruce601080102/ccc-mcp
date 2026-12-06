"""An AI step whose process died: tried once more when nothing was changed, otherwise handed to the person.

The row of such a step says it is running for ever, and the console used to show it as working."""

import json
import os
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import portalocker
import psutil
import pytest
from phase_support import drive, make_ready_goal, scripted_test

from ccc_mcp.core import tasks
from ccc_mcp.core.goal_verify import tree_digest
from ccc_mcp.worker import run_execution


@pytest.fixture
def env(bridge, human, monkeypatch):
    bridge.planning_adapter_default = bridge.phase_adapter_default = "fake"
    bridge.spawn_phase_worker = lambda run_id: None
    bridge.spawned = []
    monkeypatch.setattr(bridge, "spawn_worker", bridge.spawned.append)
    return bridge


def waiting_step(env, tmp_path, role="SA"):
    """A phase run advanced until its next step of `role` is queued."""
    goal = make_ready_goal(env, scripted_test(tmp_path, ["pass"]))
    run = env.start_phase_run("demo", goal["id"], "P1")
    for _ in range(20):
        row = env.store.one("SELECT * FROM agent_executions WHERE status='QUEUED' ORDER BY created DESC LIMIT 1")
        if row and row["role"] == role:
            return run, row["id"]
        if row:
            run_execution(env, row["id"])
        env.step_phase_run(run["id"])
    raise AssertionError(f"no queued {role} step")


def die(env, execution_id, *, seconds_ago=120, **options):
    """As a worker leaves it when its process disappears: running, nobody holding its lock."""
    row = env.store.one("SELECT options FROM agent_executions WHERE id=?", (execution_id,))
    kept = json.loads(row["options"])
    kept["worker_spawned_at"] = (datetime.now(UTC) - timedelta(seconds=seconds_ago)).isoformat()
    kept.update(options)
    env.store.execute("UPDATE agent_executions SET status='RUNNING',options=? WHERE id=?",
                      (json.dumps(kept), execution_id))
    env.spawned.clear()


def status(env, execution_id):
    return env.store.one("SELECT status,error FROM agent_executions WHERE id=?", (execution_id,))


def test_a_step_that_died_without_changing_anything_is_started_again(env, tmp_path):
    _, execution = waiting_step(env, tmp_path)
    die(env, execution)

    assert env.retry_dead_workers() == [{"execution_id": execution, "acted": "retried"}]

    assert status(env, execution)["status"] == "QUEUED" and env.spawned == [execution]
    task = env.store.one("SELECT task_id FROM agent_executions WHERE id=?", (execution,))["task_id"]
    said = [r["reason"] for r in env.store.all("SELECT reason FROM task_events WHERE task_id=?", (task,))]
    assert any("started again" in reason for reason in said), said
    run_execution(env, execution)
    assert status(env, execution)["status"] == "SUCCEEDED"


def test_a_step_that_dies_twice_waits_for_the_person(env, tmp_path):
    run, execution = waiting_step(env, tmp_path)
    die(env, execution)
    env.retry_dead_workers()
    die(env, execution)

    assert env.retry_dead_workers() == [{"execution_id": execution, "acted": "stopped"}]

    ended = status(env, execution)
    assert ended["status"] == "FAILED" and "a second time" in ended["error"], dict(ended)
    task = env.store.one("SELECT task_id FROM agent_executions WHERE id=?", (execution,))["task_id"]
    assert env.task("demo", task)["state"] == "BLOCKED" and not env.spawned
    done = drive(env, run["id"])
    assert done["status"] == "NEEDS_HUMAN", done


def test_a_developer_that_died_after_changing_files_is_not_run_again(env, tmp_path):
    _, execution = waiting_step(env, tmp_path, "RD")
    root = Path(env.project("demo")["root"])
    env.store.execute("UPDATE agent_executions SET worktree=? WHERE id=?", (str(root), execution))
    die(env, execution, tree_before=tree_digest(root)["digest"])
    (root / "half_written.py").write_text("x = 1\n")

    assert env.retry_dead_workers()[0]["acted"] == "stopped"
    assert not env.spawned


def test_a_developer_that_died_before_writing_anything_is_started_again(env, tmp_path):
    _, execution = waiting_step(env, tmp_path, "RD")
    root = Path(env.project("demo")["root"])
    env.store.execute("UPDATE agent_executions SET worktree=? WHERE id=?", (str(root), execution))
    die(env, execution, tree_before=tree_digest(root)["digest"])

    assert env.retry_dead_workers()[0]["acted"] == "retried"


def test_a_developer_whose_files_cannot_be_compared_is_left_to_the_person(env, tmp_path):
    _, execution = waiting_step(env, tmp_path, "RD")
    env.store.execute("UPDATE agent_executions SET worktree=? WHERE id=?",
                      (env.project("demo")["root"], execution))
    die(env, execution)                       # no record of what the files were

    assert env.retry_dead_workers()[0]["acted"] == "stopped"


def test_a_live_or_just_started_step_is_left_alone(env, tmp_path):
    _, execution = waiting_step(env, tmp_path)
    die(env, execution, seconds_ago=1)
    assert env.retry_dead_workers() == []

    die(env, execution)
    (env.home / "locks").mkdir(exist_ok=True)
    with portalocker.Lock(env.home / "locks" / f"{execution}.lock", timeout=0):
        assert env.retry_dead_workers() == []
    assert status(env, execution)["status"] == "RUNNING"


def test_a_paused_or_chatgpt_step_is_left_alone(env, tmp_path):
    _, execution = waiting_step(env, tmp_path)
    die(env, execution)
    env.store.execute("UPDATE agent_executions SET adapter='interactive' WHERE id=?", (execution,))
    assert env.retry_dead_workers() == []

    env.store.execute("UPDATE agent_executions SET adapter='fake' WHERE id=?", (execution,))
    task = env.store.one("SELECT task_id FROM agent_executions WHERE id=?", (execution,))["task_id"]
    env.pause_task("demo", task)
    assert env.retry_dead_workers() == []


def test_an_old_leftover_does_not_start_an_ai_call_out_of_nowhere(env, tmp_path):
    _, execution = waiting_step(env, tmp_path)
    die(env, execution, seconds_ago=3 * 24 * 3600)

    assert env.retry_dead_workers() == [] and not env.spawned


def test_a_worker_process_leaves_a_log_of_why_it_failed(env, monkeypatch):
    seen = {}

    def popen(argv, **kwargs):
        seen["stderr"] = kwargs["stderr"]
        os.write(kwargs["stderr"], b"Traceback: it broke\n")

    monkeypatch.undo()                        # the fixture's stand-in for spawn_worker
    monkeypatch.setattr(subprocess, "Popen", popen)
    env.store.execute = lambda *args: None
    env.spawn_worker("EXEC-0123456789abcdef")

    assert (env.home / "logs" / "EXEC-0123456789abcdef.log").read_text() == "Traceback: it broke\n"
    assert isinstance(seen["stderr"], int)


def test_a_real_worker_that_is_killed_is_started_again_and_finishes(env, tmp_path, monkeypatch):
    _, execution = waiting_step(env, tmp_path)
    row = env.store.one("SELECT options FROM agent_executions WHERE id=?", (execution,))
    env.store.execute("UPDATE agent_executions SET options=? WHERE id=?",
                      (json.dumps({**json.loads(row["options"]), "delay": 3}), execution))
    monkeypatch.setattr(env, "spawn_worker", type(env).spawn_worker.__get__(env))     # real processes
    monkeypatch.setattr(tasks, "DEAD_WORKER_SECONDS", 0)

    def workers():
        return [p for p in psutil.process_iter(["cmdline"])
                if p.info["cmdline"] and execution in p.info["cmdline"] and str(env.home) in p.info["cmdline"]]

    def wait_until(predicate):
        deadline = time.monotonic() + 60
        while not predicate():
            assert time.monotonic() < deadline, status(env, execution)["status"]
            time.sleep(0.05)

    env.spawn_worker(execution)
    wait_until(lambda: status(env, execution)["status"] == "RUNNING")
    assert env.retry_dead_workers() == [], "alive: left alone"
    for process in workers():
        process.kill()
    wait_until(lambda: not [p for p in workers() if p.is_running() and p.status() != psutil.STATUS_ZOMBIE])

    # The console's watchdog looks again every few seconds, so a dead worker is found on one of its next looks: on a slow
    # machine its lock may take a moment to be let go of. One look is not how it works in use.
    acted, deadline = [], time.monotonic() + 30
    while not acted and time.monotonic() < deadline:
        acted = env.retry_dead_workers()
        time.sleep(0.2)
    leftovers = [(p.pid, p.status(), p.info["cmdline"][-3:]) for p in workers()]
    assert acted == [{"execution_id": execution, "acted": "retried"}], (
        status(env, execution)["status"], leftovers, (env.home / "logs" / f"{execution}.log").read_text())

    wait_until(lambda: status(env, execution)["status"] == "SUCCEEDED")
    log = (env.home / "logs" / f"{execution}.log").read_text()
    assert log.count("worker started") == 2 and "calling" in log, log


def test_a_developer_that_died_without_reporting_does_not_use_up_a_try(env, tmp_path):
    run, execution = waiting_step(env, tmp_path, "RD")
    row = env._phase_run(run["id"])
    assert env.phase_budget(row)["attempts"]["used"] == 1

    env.store.execute("UPDATE agent_executions SET status='FAILED',error=? WHERE id=?",
                      ("Interrupted worker: the step stopped without a result", execution))

    assert env.phase_budget(row)["attempts"]["used"] == 0
