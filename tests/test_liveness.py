"""Whether a step that is recorded as working really is, read from the computer and not from the record."""

import json
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta

import portalocker
import psutil
import pytest
from starlette.testclient import TestClient

from ccc_mcp.interfaces.web import create_app


@pytest.fixture
def step(bridge, human, monkeypatch):
    """A step recorded as RUNNING, spawned a minute ago, in a task on the step engine."""
    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    started = bridge.start_project_request("demo", "Add the export button", adapter="fake")
    execution = started["first_execution"]["execution_id"]
    task = started["workstream"]["id"]

    def record(**options):
        row = bridge.store.one("SELECT options FROM agent_executions WHERE id=?", (execution,))
        merged = {**json.loads(row["options"]), "worker_spawned_at":
                  (datetime.now(UTC) - timedelta(seconds=60)).isoformat(), **options}
        bridge.store.execute("UPDATE agent_executions SET status='RUNNING', options=? WHERE id=?",
                             (json.dumps(merged), execution))

    record()
    return bridge, task, execution, record


@pytest.fixture
def sleeper():
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield process
    process.kill()
    process.wait()


def worker_lock(bridge, execution):
    path = bridge.home / "locks" / f"{execution}.lock"
    path.parent.mkdir(exist_ok=True)
    return portalocker.Lock(path, timeout=0)


def recorded(process):
    from ccc_mcp.core.host_test_run import child_identity

    return child_identity(process.pid)


def test_a_step_whose_worker_and_tool_are_there_is_really_running(step, sleeper):
    bridge, task, execution, record = step
    record(child=recorded(sleeper))
    with worker_lock(bridge, execution):
        got = bridge.task_liveness("demo", task)

    assert got["running"] is True and got["verdict"] == "alive" and got["worker_alive"] is True
    assert got["tool"]["alive"] is True and got["tool"]["pid"] == sleeper.pid
    assert got["tool"]["cpu_seconds"] >= 0 and got["tool"]["memory_mb"] >= 0
    assert got["elapsed_seconds"] >= 59 and abs(got["checked_at"] - time.time()) < 5


def test_a_step_nobody_is_working_on_is_gone_even_though_the_record_says_running(step, sleeper):
    bridge, task, _, record = step
    record(child=recorded(sleeper))
    # the worker holds no lock: it died, and its tool is left behind
    assert bridge.task_liveness("demo", task)["verdict"] == "gone"


def test_a_tool_that_ended_while_the_worker_saves_its_result_is_finishing(step, sleeper):
    bridge, task, execution, record = step
    record(child=recorded(sleeper))
    sleeper.kill()
    sleeper.wait()
    with worker_lock(bridge, execution):
        got = bridge.task_liveness("demo", task)
    assert got["verdict"] == "finishing" and got["tool"]["alive"] is False


def test_a_process_id_that_now_belongs_to_something_else_is_not_the_tool(step, sleeper):
    bridge, task, execution, record = step
    record(child={"pid": sleeper.pid, "create_time": psutil.Process(sleeper.pid).create_time() - 1000})
    with worker_lock(bridge, execution):
        got = bridge.task_liveness("demo", task)
    assert got["tool"]["alive"] is False and got["verdict"] == "finishing"


def test_a_worker_with_no_tool_yet_is_starting(step):
    bridge, task, execution, _ = step
    with worker_lock(bridge, execution):
        assert bridge.task_liveness("demo", task)["verdict"] == "starting"


def test_nothing_is_reported_for_a_step_that_is_not_running_or_waits_for_a_person(step):
    bridge, task, execution, _ = step
    bridge.store.execute("UPDATE agent_executions SET status='SUCCEEDED' WHERE id=?", (execution,))
    assert bridge.task_liveness("demo", task) == {"running": False}
    bridge.store.execute("UPDATE agent_executions SET status='RUNNING', adapter='interactive' WHERE id=?", (execution,))
    assert bridge.task_liveness("demo", task) == {"running": False}
    assert bridge.task_liveness("demo", "TASK-9999") == {"running": False}


def test_the_page_can_ask_for_it_only_with_the_console_token(step, sleeper):
    bridge, task, execution, record = step
    record(child=recorded(sleeper))
    client = TestClient(create_app(bridge.home, token="t"))
    url = f"/api/projects/demo/tasks/{task}/liveness"
    assert client.get(url).status_code == 401
    with worker_lock(bridge, execution):
        assert client.get(url, headers={"X-CCC-UI-Token": "t"}).json()["verdict"] == "alive"
