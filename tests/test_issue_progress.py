import json

from ccc_mcp.core.issue_progress import IssueProgress, decorate


def test_only_assistant_updates_for_assigned_cards_affect_the_display():
    cards = [{"id": key, "text": key, "state": "open"} for key in ("alpha", "beta", "other")]
    saved = []
    p = IssueProgress(cards, "alpha then beta", saved.append)
    assert p.instruction.startswith("#1 alpha then #2 beta")
    p(0, b'{"type":"assistant","message":{"content":[{"type":"text","text":"CCC STA')
    p(0, b'RT 1"}]}}\n')
    assert saved[-1] == {"alpha": "active", "beta": "pending"}
    p(0, b'{"type":"item.completed","item":{"type":"command_execution","text":"CCC DONE 1"}}\n')
    p(1, b'CCC DONE 1\n')
    p.message("CCC DONE 3")
    assert len(saved) == 1
    p(0, b'{"type":"item.completed","item":{"type":"agent_message","text":"CCC DONE 1"}}\n')
    p.message("CCC START 2")
    row = {"status": "RUNNING", "options": json.dumps({"issue_progress": saved[-1]})}
    decorate(cards, row)
    assert [c.get("progress") for c in cards] == ["done", "active", None]
    decorate(cards, dict(row, status="SUCCEEDED"))
    assert cards[1]["progress"] == "unconfirmed"
    assert all(c["state"] == "open" for c in cards)


def test_existing_developer_has_no_guessed_current_item():
    cards = [{"id": "a", "text": "fix path", "state": "open"}]
    decorate(cards, {"status": "RUNNING", "instruction": "fix path", "options": "{}"})
    assert cards[0]["progress"] == "pending"
    assert IssueProgress(cards, "unrelated", None).instruction == "unrelated"


def test_interrupted_security_batch_carries_done_across_two_restarts():
    from ccc_mcp.core.goal_security import security_cards
    from ccc_mcp.core.issue_resume import resume_batch

    cards = security_cards([dict(id=k, title="Finding " + k, severity="low", file=k, fix="Change " + k)
                            for k in ("a", "b", "c")])
    original = "\n".join(c["text"] + c["detail"] for c in cards)
    package = {"content": {"requirement": original, "history": [original]}, "policy": "keep"}
    saved = {"sec-a": "done", "sec-b": "pending", "sec-c": "active"}
    for attempt in range(2):
        prior = {"instruction": original, "options": json.dumps({"issue_progress": saved})}
        prompt, done, active = resume_batch(cards, prior, "Resume" if attempt else original, package)
        p = IssueProgress(cards, prompt, lambda states: None, done, active)
        assert "Finding a" not in p.instruction and "Change a" not in json.dumps(package)
        assert package["policy"] == "keep"
        if not attempt:
            assert "#1 " + cards[2]["text"] in p.instruction and "Finding b" in p.instruction
            p.message("CCC DONE 1")
            p.message("CCC START 2")
            saved = p.states
        else:
            assert "Finding c" not in p.instruction and "Finding b" in p.instruction
            assert p.numbered == ["sec-b"]
            assert p.states == {"sec-a": "done", "sec-c": "done", "sec-b": "active"}


def test_checkpoint_is_scoped_to_workspace_and_step(tmp_path):
    from ccc_mcp.core.issue_resume import prior_step

    row = dict(project_id="p", task_id="t", created="now", role="RD", worktree=None, options='{"flow_step":1}')
    last = dict(row, id="prior", status="FAILED", worktree=str(tmp_path))

    class Store:
        def one(self, query, args):
            assert args == ("p", "t", "now")
            return last

    assert prior_step(Store(), row, tmp_path) == last
    assert prior_step(Store(), dict(row, options='{"fallback_from":"prior"}'), tmp_path) == last
    assert prior_step(Store(), row, tmp_path / "elsewhere") is None
    assert prior_step(Store(), dict(row, options='{"flow_step":2}'), tmp_path) is None
    last.update(status="SUCCEEDED", result="{}")
    assert prior_step(Store(), row, tmp_path) is None


def test_timeout_flushes_last_complete_marker(tmp_path):
    import sys

    import pytest

    from ccc_mcp.adapters.agents.base import run_process
    from ccc_mcp.infra.errors import AgentTimeout
    from ccc_mcp.infra.telemetry import LIVE_OUTPUT

    saved = []
    progress = IssueProgress([dict(id="a", state="open", text="first")], "first", saved.append)
    token = LIVE_OUTPUT.set(progress)
    event = json.dumps(dict(type="item.completed", item=dict(type="agent_message", text="CCC DONE 1")))
    try:
        with pytest.raises(AgentTimeout):
            run_process([sys.executable, "-c", f"import time; time.sleep(.1); print({event!r},flush=True); time.sleep(8)"],
                        tmp_path, "", 1.5, lambda: False)
    finally:
        LIVE_OUTPUT.reset(token)
    assert saved == [{"a": "done"}]


def test_repeated_sent_list_has_independent_progress_beside_security():
    cards = [dict(id=str(n), phase_id="SEC-2", text=f"Fix item {n}", state="sent") for n in range(1, 13)]
    note = "".join(f"{c['id']}. [SEC-2] {c['text']}\n   -> Decide\n" for c in cards)
    prompt = note + "Prior feedback:\n" + note
    row = dict(status="RUNNING", instruction=prompt, options=json.dumps({"issue_progress": {"sec-x": "active"}}))
    decorate(cards, row)
    assert [c["progress"] for c in cards] == ["pending"] * 12
    p = IssueProgress(cards, prompt, lambda states: None)
    assert len(p.numbered) == 12 and p.instruction.count("#1 Fix item 1\n") == 2
    p.message("CCC DONE 1\nCCC START 2")
    decorate(cards, dict(row, options=json.dumps({"issue_progress": p.states})))
    assert [c["progress"] for c in cards] == ["done", "active"] + ["pending"] * 10
