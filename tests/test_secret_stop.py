"""A step stopped by the secret check says which lines (hidden), and a person, only a person, can say they are false
positives: exactly those lines pass from then on in that project."""

import asyncio
import json
import subprocess
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from ccc_mcp.adapters.storage import artifact
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.infra.security import CredentialDetected, credential_findings, reject_credentials
from ccc_mcp.interfaces.web import create_app

FAKE = "UPSTREAM_API_KEY = " + '"' + "abcd1234efgh5678ijkl" + '"'          # built here so this file is not flagged
HEADER = "-----BEGIN RSA " + "PRIVATE KEY-----"
PATTERN_LINE = '    r"' + HEADER + '",'


def diff(*added):
    return "diff --git a/app/config.py b/app/config.py\n--- a/app/config.py\n+++ b/app/config.py\n@@ -1 +1 @@\n" + "".join(
        f"+{line}\n" for line in added)


def test_the_matched_text_is_hidden_and_a_real_looking_private_key_cannot_be_let_through():
    (literal, pattern) = sorted(credential_findings(diff(FAKE, PATTERN_LINE)), key=lambda f: f["rule"])
    assert literal["file"] == "app/config.py" and "abcd1234" not in json.dumps(literal) and literal["allowable"]
    assert pattern["rule"] == "private key" and pattern["allowable"]                     # a pattern in code
    (bare,) = credential_findings(diff(HEADER))
    assert bare["allowable"] is False
    (with_body,) = credential_findings(diff('key = "' + HEADER, "MIIEowIBAAKCAQEA" + "x" * 48))
    assert with_body["allowable"] is False


def test_allowing_a_line_allows_exactly_that_text_and_nothing_like_it():
    allowed = {item["fingerprint"] for item in credential_findings(diff(FAKE))}
    reject_credentials(diff(FAKE), allowed)
    reject_credentials("diff\n-" + FAKE + "\n", allowed)                                # the removed side reads the same
    with pytest.raises(CredentialDetected):
        reject_credentials(diff(FAKE.replace("abcd", "zzzz")), allowed)


def test_only_the_person_lets_a_stopped_step_through_and_only_what_was_recorded(bridge, human):
    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    task = bridge.start_project_request("demo", "Add the export button", adapter="fake")["workstream"]["id"]
    execution = bridge.store.one("SELECT id FROM agent_executions WHERE task_id=?", (task,))["id"]
    bridge.store.execute("UPDATE agent_executions SET status='FAILED', error=? WHERE id=?",
                         ("CredentialDetected: Possible secret detected; remove credentials before saving", execution))
    with pytest.raises(BridgeError, match="no recorded matches"):
        bridge.allow_credential_findings("demo", task, execution)

    bridge.keep_credential_findings(execution, credential_findings(diff(FAKE, HEADER)))
    shown = bridge.get_task_status("demo", task)["executions"][-1]["credential_findings"]
    assert len(shown) == 2 and "abcd1234" not in json.dumps(shown)
    with pytest.raises(CredentialDetected), bridge.store.transaction() as conn:
        artifact(conn, "demo", "x/CHANGES.diff", diff(FAKE), ai_output=True)

    client = TestClient(create_app(bridge.home, token="t"))
    url = f"/api/projects/demo/tasks/{task}/credentials/allow"
    assert client.post(url, json={"execution_id": execution}).status_code == 401
    done = client.post(url, json={"execution_id": execution}, headers={"X-CCC-UI-Token": "t"}).json()
    assert done == {"allowed": 1, "refused": 1}
    with bridge.store.transaction() as conn:
        artifact(conn, "demo", "x/CHANGES.diff", diff(FAKE), ai_output=True)
    with pytest.raises(CredentialDetected), bridge.store.transaction() as conn:
        artifact(conn, "demo", "x/OTHER.diff", diff(HEADER), ai_output=True)


def test_the_lines_of_an_earlier_stop_can_be_looked_up_from_its_changes_without_running_anything(bridge, human):
    bridge.authorize_project_local("demo")
    bridge.configure_workflow("demo", "standard")
    task = bridge.start_project_request("demo", "Add the export button", adapter="fake")["workstream"]["id"]
    execution = bridge.store.one("SELECT id FROM agent_executions WHERE task_id=?", (task,))["id"]
    root = Path(bridge.project("demo")["root"])
    bridge.store.execute("UPDATE agent_executions SET status='FAILED', error=?, worktree=NULL WHERE id=?",
                         ("BridgeError: Possible secret detected; remove credentials before saving", execution))
    tracked = subprocess.run(["git", "-C", str(root), "ls-files"], check=True, capture_output=True, text=True).stdout.split()[0]
    (root / tracked).write_text(FAKE + "\n", encoding="utf-8")

    assert bridge.find_credential_matches("demo", task, execution) == {"found": 1}
    (found,) = bridge.get_task_status("demo", task)["executions"][-1]["credential_findings"]
    assert found["file"] == tracked and found["allowable"] and "abcd1234" not in found["preview"]


def test_no_mcp_tool_can_let_anything_through(bridge):
    from ccc_mcp.interfaces.server import create_server

    names = [tool.name for tool in asyncio.run(create_server(bridge.home).list_tools())]
    assert not any("credential" in name or "allow" in name for name in names), names


def test_a_step_stopped_by_the_secret_check_is_given_back_to_its_ai_once_and_nobody_is_asked(bridge, human, monkeypatch):
    """The person is not made to read lines and explain: the AI is told which lines and rewrites them."""
    from conftest import approve, dispatch

    from ccc_mcp.adapters.agents import FakeAgentAdapter
    from ccc_mcp.worker import run_execution

    bridge.create_task("demo", "look around")
    approve(bridge)
    asked = []
    real = FakeAgentAdapter.run

    def leaks_the_first_time(self, package, instruction, cwd, timeout, cancelled):
        asked.append(instruction)
        report = real(self, package, instruction, cwd, timeout, cancelled)
        if len(asked) == 1:
            report = {**report, "summary": "Set the key: api_key = sk-abcdefghijklmnopqrstuvwxyz123456"}
        return report

    monkeypatch.setattr(FakeAgentAdapter, "run", leaks_the_first_time)
    spawned = []
    monkeypatch.setattr(bridge, "spawn_worker", lambda execution_id: spawned.append(execution_id))
    execution = dispatch(bridge, "SA")["execution_id"]
    spawned.clear()

    run_execution(bridge, execution)

    row = bridge.store.one("SELECT status,instruction,options FROM agent_executions WHERE id=?", (execution,))
    assert row["status"] == "QUEUED" and spawned == [execution], "given back, not failed"
    assert "Optimize and fix it now" in row["instruction"] and "sk-abcdefghij" not in row["instruction"]
    assert '"secret_autofix":1' in row["options"].replace(" ", "")

    run_execution(bridge, execution)                          # the worker that was started again
    assert bridge.store.one("SELECT status FROM agent_executions WHERE id=?", (execution,))["status"] == "SUCCEEDED"
    assert len(asked) == 2 and "Optimize and fix it now" in asked[1] and "Optimize and fix it now" not in asked[0]


def test_when_the_ai_leaks_again_after_being_told_the_usual_stop_applies(bridge, human, monkeypatch):
    from conftest import approve, dispatch

    from ccc_mcp.adapters.agents import FakeAgentAdapter
    from ccc_mcp.worker import run_execution

    bridge.create_task("demo", "look around")
    approve(bridge)
    real = FakeAgentAdapter.run

    def always_leaks(self, package, instruction, cwd, timeout, cancelled):
        report = real(self, package, instruction, cwd, timeout, cancelled)
        return {**report, "summary": "api_key = sk-abcdefghijklmnopqrstuvwxyz123456"}

    monkeypatch.setattr(FakeAgentAdapter, "run", always_leaks)
    spawned = []
    monkeypatch.setattr(bridge, "spawn_worker", lambda execution_id: spawned.append(execution_id))
    execution = dispatch(bridge, "SA")["execution_id"]
    spawned.clear()

    run_execution(bridge, execution)
    run_execution(bridge, execution)

    row = bridge.store.one("SELECT status,error FROM agent_executions WHERE id=?", (execution,))
    assert row["status"] == "FAILED" and "Possible secret" in row["error"] and spawned == [execution], "tried once only"
