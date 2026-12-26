"""Recovery at the local-check / independent-review boundary. No installed AI needed."""
import json

import pytest
from test_workflow_engine import pending_patch, queued, start

from ccc_mcp.core import review_handoff, task_quality
from ccc_mcp.infra.errors import PermissionDenied
from ccc_mcp.worker import run_execution


@pytest.fixture
def interrupted(bridge, human, monkeypatch):
    task = start(bridge, workflow="standard")
    for role in ("SA", "SD", "RD"):
        item = queued(bridge, task)
        assert item["role"] == role
        key = item["id"]
        run_execution(bridge, key)
        if role == "SA":
            bridge.advance_project("demo", pending_patch(bridge, key), "Plan", adapter="fake")
        if role == "SD":
            bridge.auto_advance_low_risk(key, allow_fake=True)

    flow = bridge._task_flow("demo", task)
    flow["project_chat"] = True
    flow["steps"][-1]["runtime_override"] = {"provider": "claude"}
    bridge.store.execute("UPDATE task_flows SET snapshot=? WHERE task_id=?", (json.dumps(flow), task))
    bridge.store.execute("UPDATE agent_executions SET adapter='real',result=json_set(result,"
                         "'$.report.simulated',0) WHERE id=?", (key,))
    reviews = []

    def dispatch(project, task_id, flow, index, *args, **kwargs):
        assert flow["steps"][index]["role"] == "REVIEW"
        reviews.append(kwargs["handoff_notes"])
        if len(reviews) == 1:
            raise ConnectionError("lost handoff")
        return {"execution_id": "review"}

    monkeypatch.setattr(bridge, "_flow_dispatch", dispatch)
    with pytest.raises(ConnectionError):
        bridge.advance_project("demo", pending_patch(bridge, key), adapter="real")
    assert review_handoff.waiting(bridge) == {key}
    monkeypatch.setattr(bridge, "run_configured_test_command", lambda *args: pytest.fail("duplicate check"))
    return task, key, reviews


def test_handoff_after_interruption_preserves_test_and_dispatches_once(bridge, interrupted):
    task, key, reviews = interrupted
    first = review_handoff.watch(bridge, set())
    assert first == {key} and len(reviews) == 1
    review_handoff.watch(bridge, first)
    assert len(reviews) == 2 and reviews[1] == reviews[0]
    assert not bridge._pending_dispatch_row("demo", task)
    assert not review_handoff.resume(bridge, key)
    assert not bridge.resume_pending_dispatch("demo", task)["resumed"]


@pytest.mark.parametrize("changed", ["files", "command", "evidence", "pause", "authorization"])
def test_handoff_will_not_replay_stale_checks(bridge, interrupted, changed):
    task, key, reviews = interrupted
    if changed == "files":
        row = bridge.store.one("SELECT * FROM agent_executions WHERE id=?", (key,))
        (bridge.verified_workspace(row) / "extra.txt").write_text("changed", encoding="utf-8")
    elif changed == "command":
        bridge.configure_test_command("demo", ["python", "-m", "pytest"])
    elif changed == "evidence":
        bridge.store.execute("UPDATE artifacts SET content='{}' WHERE path LIKE '%TEST-RESULT.md'")
    elif changed == "authorization":
        bridge.revoke_project_local("demo")
    else:
        bridge.store.execute("INSERT OR REPLACE INTO task_controls(project_id,task_id,paused) VALUES('demo',?,1)",
                             (task,))
        with pytest.raises(PermissionDenied):
            review_handoff.resume(bridge, key)
        return
    assert not review_handoff.resume(bridge, key)
    assert len(reviews) == 1
    assert bridge._pending_dispatch_row("demo", task)


def test_failed_recovery_does_not_loop_or_discard_manual_resume(bridge, interrupted, monkeypatch):
    task, key, reviews = interrupted
    with monkeypatch.context() as patch:
        def unavailable(*args, **kwargs):
            raise ConnectionError("reviewer unavailable")

        patch.setattr(bridge, "_flow_dispatch", unavailable)
        with pytest.raises(ConnectionError):
            review_handoff.resume(bridge, key)
    assert key not in review_handoff.waiting(bridge)
    assert not review_handoff.resume(bridge, key)
    assert bridge.resume_pending_dispatch("demo", task)["resumed"]
    assert len(reviews) == 2


def test_reworded_prior_uses_new_technique_then_stops_without_passing(bridge, human, monkeypatch):
    from ccc_mcp.adapters.storage import now

    task = start(bridge, workflow="standard")
    flow = bridge._task_flow("demo", task)
    flow["project_chat"] = True
    attempts = []
    monkeypatch.setattr(bridge, "_flow_dispatch", lambda *a, **kw: attempts.append(kw["feedback"]))
    monkeypatch.setattr(bridge, "_flow_escalate", lambda *a: {"escalated": True, "gate": a[5]})
    for attempt in range(3):
        item = {"severity": "major", "claim": f"Observation {attempt}"}
        if attempt:
            item["original_claim"] = "Observation 0"
        gate = {"role": "REVIEW", "verdict": "NEEDS_REVISION", "blocking": [item]}
        bridge.store.execute(
            "INSERT INTO flow_gate_results(id,project_id,task_id,step_index,role,source_execution_id,"
            "verdict,detail,created) VALUES(?,'demo',?,3,'REVIEW',?,'NEEDS_REVISION',?,?)",
            (str(attempt), task, str(attempt), json.dumps(gate), now()))
        result = bridge._flow_gate_failed("demo", task, flow, 3, gate, "real", "success")
    assert len(attempts) == 2
    assert "change technique" not in attempts[0] and "change technique" in attempts[1]
    assert result["escalated"] and result["gate"] == gate


def test_repairing_one_of_two_problems_or_finding_a_new_one_resets_streak():
    from types import SimpleNamespace

    def row(*claims):
        return {"verdict": "NEEDS_REVISION", "detail": json.dumps({"blocking": [
            {"original_claim": claim, "claim": "different wording"} for claim in claims]})}

    for earlier in [row("a", "b"), row("b"), {"verdict": "PASS", "detail": "{}"}]:
        store = SimpleNamespace(all=lambda *a, previous=earlier: [row("a"), previous, row("a")])
        assert task_quality.repeat_count(store, "demo", "task", 1) == 1
