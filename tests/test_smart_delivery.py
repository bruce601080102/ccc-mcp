import json
from types import SimpleNamespace
from zipfile import ZipFile

from ccc_mcp.core.delivery import roster
from ccc_mcp.core.flows import change_signals, flow_definition
from ccc_mcp.core.smart_delivery import history, pick
from ccc_mcp.core.visual_delivery import kinds, visual_check
from ccc_mcp.infra.tool_evidence import observe


def test_route_by_actual_change_and_keep_security_gates():
    assert change_signals("更新 Token 用量，修改登入按鈕的文字") == (False, False)
    assert change_signals("更新 Token 用量，修改密碼權限")[0]
    flow = flow_definition("standard")
    phase = SimpleNamespace(title="UIUX 優化", scope="", risk="low", acceptance=["test"])
    assert [s["role"] for s in roster("smart", phase, flow)["steps"]] == ["RD", "REVIEW"]
    phase.scope = "永久刪除資料"
    assert roster("smart", phase, flow)["steps"] == flow["steps"]
    phase.title, phase.scope = "fix typo", ""
    full = flow_definition("full")
    assert roster("smart", phase, full)["steps"] == full["steps"]
    assert roster("smart", phase, dict(flow, id="custom")) == dict(flow, id="custom")
    assert kinds("create a PDF parser") == []
    assert kinds("製作簡報") == ["slides"]


def test_adapt_only_with_supported_levels_reliable_history_and_no_manual_choice():
    runtime = dict(provider="codex", model=None, effort=None)
    models = {"main": ["low", "high"], "alpha-mini": ["low"]}
    profile = {"choices": {"codex": {"models": models}}}
    assert pick(runtime, "RD", "low", profile)[0]["model"] == "alpha-mini"
    assert pick(runtime, "SEC", "low", profile)[0]["model"] == "main"
    assert pick(runtime, "RD", "medium", profile) == (runtime, "configured")
    sample = dict(provider="codex", role="RD", model="main", effort="low", risk="low", tokens=50, passed=2, launches=2)
    profile["history"] = [sample]
    assert pick(runtime, "RD", "low", profile)[1] == "catalog"
    sample.update(passed=4, launches=5)
    assert pick(runtime, "RD", "low", profile)[1] == "history"
    manual = dict(runtime, model="fixed")
    assert pick(manual, "RD", "low", profile) == (manual, "configured")
    profile["choices"]["codex"]["defaults"] = {"effort": "medium"}
    assert pick(runtime, "RD", "low", profile) == (runtime, "configured")


def test_cost_counts_failed_attempts_but_does_not_inflate_the_success_sample():
    row = dict(agent="codex", role="RD", risk="low", phase_status="PASSED", run="one", status="SUCCEEDED",
               audit=json.dumps(dict(requested=dict(model="main", effort="low"), counts=[{"total": 30}])))
    bridge = SimpleNamespace(store=SimpleNamespace(all=lambda *_: [row, dict(row, status="FAILED"), row]))
    sample, = history(bridge, "demo")
    assert (sample["tokens"], sample["launches"], sample["passed"]) == (90, 3, 1)


def test_only_completed_image_reads_are_evidence_and_no_image_is_stored():
    evidence, pending = {"servers": [], "calls": []}, {}
    for failed in (True, False):
        observe(evidence, dict(type="assistant", message={"content": [
            dict(type="tool_use", name="Read", id="one")]}), pending)
        observe(evidence, dict(type="user", message={"content": [
            dict(type="tool_result", tool_use_id="one", is_error=failed,
                 content=[dict(type="image", source={"data": "private"})])]}), pending)
    observe(evidence, dict(type="item.completed", item=dict(type="image_view", path="private")), pending)
    assert evidence["visual_views"] == 2 and "private" not in str(evidence)


def test_slides_need_the_correct_number_of_rendered_previews(tmp_path, monkeypatch):
    from ccc_mcp.core import delivery

    monkeypatch.setattr(delivery, "records", lambda *_: ["deck.pptx"])
    with ZipFile(tmp_path / "deck.pptx", "w") as deck:
        for i in (1, 2):
            deck.writestr(f"ppt/slides/slide{i}.xml", "test")
    row = dict(phase_id="P1", id="one", role="RD", views=2, added=None, changed=None,
               summary="VISUAL_SLIDES: 1 Read the labels and fixed the overlap")
    bridge = SimpleNamespace(store=SimpleNamespace(all=lambda *_: [row], one=lambda *_: None))
    run = dict(project_id="demo", goal_id="g", id="r")
    plan = dict(phases=[dict(id="P1", title="Make slides")])
    assert not visual_check(bridge, run, plan, tmp_path)[0]["evidence"]
    row["summary"] = row["summary"].replace("1", "2")
    assert visual_check(bridge, run, plan, tmp_path)[0]["evidence"]


def test_package_verification_and_identity_verification_are_different():
    assert change_signals("驗證 wheel 與離線安裝，驗證雜湊、容量，列出未驗證項。") == (False, False)
    assert change_signals("驗證 wheel，變更登入驗證")[0]


def test_measured_time_and_effort_only_break_ties_after_quality():
    runtime = dict(provider="codex", model=None, effort=None)
    slow = dict(provider="codex", role="RD", model="main", effort="medium", risk="medium",
                tokens=50, seconds=40, passed=5, launches=5)
    fast = dict(slow, model="second", effort="high", seconds=5, tokens=60)
    profile = {"choices": {"codex": {"models": {"main": ["medium"], "second": ["high"]}}},
               "history": [slow, fast]}
    assert pick(runtime, "RD", "medium", profile)[0]["effort"] == "high"
    fast["passed"] = 4
    assert pick(runtime, "RD", "medium", profile)[0]["model"] == "main"


def test_unmetered_failure_is_not_free_or_invisible_to_routing():
    row = dict(agent="codex", role="RD", risk="low", phase_status="PASSED", status="SUCCEEDED",
               audit=json.dumps(dict(requested=dict(model="main", effort="low"), counts=[{"total": 30}])))
    rows = [dict(row, run=str(n)) for n in range(3)]
    rows.append(dict(row, run="failed", status="FAILED", audit=json.dumps(
        dict(requested=dict(model="main", effort="low"), counts=[None]))))
    bridge = SimpleNamespace(store=SimpleNamespace(all=lambda *_: rows))
    sample, = history(bridge, "demo")
    assert (sample["passed"], sample["launches"], sample["tokens"]) == (3, 4, None)
    runtime = dict(provider="codex")
    profile = dict(history=[sample], choices={"codex": {"models": {"main": ["low"]}}})
    assert pick(runtime, "RD", "low", profile) == (runtime, "configured")


def test_reopening_the_same_preview_cannot_certify_two_pages():
    from ccc_mcp.infra.telemetry import usage_from_output

    evidence = {"servers": [], "calls": []}
    event = json.dumps(dict(type="item.completed", item=dict(type="image_view", path="private")))
    usage_from_output("codex", event + "\n" + event, evidence)
    assert evidence["visual_views"] == 1
    pending = {}
    for key in ("one", "two"):
        observe(evidence, dict(type="assistant", message={"content": [
            dict(type="tool_use", name="Read", id=key)]}), pending)
        observe(evidence, dict(type="user", message={"content": [
            dict(type="tool_result", tool_use_id=key, content=[dict(type="image", source={"data": "private"})])]}), pending)
    assert evidence["visual_views"] == 2 and "private" not in str(evidence)
