"""A card that was sent turns solved as soon as the program can see it is, not when the whole stage has passed;
and a reviewer that sits before the developer is told that no code exists yet."""

from types import SimpleNamespace

from ccc_mcp.core.goal_orchestrator import GoalRunHub

PHASES = [{"phase_id": "auth", "project_id": "demo", "task_id": "T-auth", "status": "RUNNING",
           "updated": "2026-12-13T13:40:00+00:00"}]


def fake(gates=(), host_passed=False):
    return SimpleNamespace(flow_gate_history=lambda project_id, task_id: list(gates),
                           _host_test_passed=lambda project_id, task_id: host_passed)


def card(role, **more):
    return {"id": "c1", "phase_id": "auth", "target": "auth", "role": role, "text": "x", **more}


def settled(service, item):
    return GoalRunHub._settled_early(service, PHASES, item)


def gate(role, verdict, created, role_ref=None):
    return {"role": role, "role_ref": role_ref, "verdict": verdict, "created": created}


def test_a_card_from_a_reviewer_is_solved_the_moment_that_reviewer_passes_the_work():
    gates = [gate("AR", "REJECT", "t1"), gate("AR", "PASS", "t2")]
    assert settled(fake(gates), card("AR")) == "t2"


def test_a_card_stays_open_while_its_reviewer_still_objects_and_another_one_passing_does_not_count():
    gates = [gate("AR", "PASS", "t1"), gate("SR", "PASS", "t2"), gate("AR", "REJECT", "t3")]
    assert settled(fake(gates), card("AR")) is None
    assert settled(fake([gate("SR", "PASS", "t2")]), card("AR")) is None


def test_a_custom_role_is_matched_by_its_own_name_not_its_base_role():
    gates = [gate("AR", "PASS", "t2", role_ref="Pen tester")]
    assert settled(fake(gates), card("Pen tester")) == "t2"
    assert settled(fake(gates), card("AR")) is None


def test_a_failing_test_card_is_solved_when_the_host_test_passes():
    assert settled(fake(host_passed=True), card("host_test")) == PHASES[0]["updated"]
    assert settled(fake(host_passed=False), card("host_test")) is None


def test_what_only_the_stage_passing_can_show_waits_for_it():
    gates = [gate("RD", "PASS", "t2")]
    for role in ("person", "test_change", "files"):
        assert settled(fake(gates, True), card(role)) is None
    assert settled(fake(gates, True), card("AR", kind="heads_up")) is None
    assert settled(fake([], True), card("RD")) is None                # a developer's own list of risks has no verdict


def test_a_card_of_a_stage_that_is_gone_is_not_settled():
    gone = [{**PHASES[0], "status": "CANCELLED"}]
    assert GoalRunHub._settled_early(fake([gate("AR", "PASS", "t")]), gone, card("AR")) is None
