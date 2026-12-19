"""Exercise the actual handoff and discovery paths without relying on a person's home."""
import json
from pathlib import Path

import pytest
from conftest import approve
from phase_support import drive, make_ready_goal, plan_dict, scripted_test

from ccc_mcp.adapters import skills
from ccc_mcp.core.visual_delivery import formats, phase_formats, preferences
from ccc_mcp.infra.tool_evidence import inventory


def guide(root, name, body="guide"):
    path = root / name / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


@pytest.mark.parametrize("request_text, expected", [
    ("做簡報，內含圖表", ["slides"]),
    ("幫我美化 UI/UX 及投影片", ["ui", "slides"]),
    ("設計一張網站橫幅", ["banner"]),
    ("把這份 PDF 轉成簡報", ["slides"]),
    ("Create a poster", ["graphic"]),
    ("製作 Excel 試算表與 PDF", ["sheet", "pdf"]),
    ("排版 Word 文件", ["word"]),
    ("create an Excel parser", []),
    ("設計 API 介面，不要改 UI", []),
    ("從 PDF 擷取資料，製作簡報", ["slides"]),
    ("Build a queue worker", []),
])
def test_match_requested_deliverables(request_text, expected):
    assert formats(request_text) == expected


def test_choose_only_matching_native_guide_and_fall_back_to_readable_copy(bridge, human, tmp_path, monkeypatch):
    codex, claude = tmp_path / "codex", tmp_path / "claude"
    monkeypatch.setattr(skills, "_provider_skill_roots", lambda: [("Codex", codex), ("Claude Code", claude)])
    guide(codex, "ppt-master", "codex deck")
    guide(claude, "ppt-master", "claude deck")
    local = bridge.home / "skills"
    path = guide(local, "ppt-master", "local deck")
    guide(local, "ui-ux-pro-max", "do not read")
    guide(local, "demo", "do not read")
    original = Path.read_text
    reads = []

    def track(file, *args, **kwargs):
        if file.name == "SKILL.md":
            reads.append(file.parent.name)
        return original(file, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", track)
    task = bridge.create_task("demo", "製作一份銷售簡報")["id"]
    approve(bridge)

    def handoff(provider, **kwargs):
        return bridge.build_handoff("demo", "RD", task, skill_provider=provider, **kwargs)["content"]

    first = handoff("codex", compact_skills=True)
    assert [s["content"] for s in first["available_skills"]] == ["local deck"]
    assert first["suggested_visual_skills"] == ["ppt-master"]
    assert reads == ["ppt-master"]
    path.write_bytes(b"\xff")
    assert handoff("codex")["available_skills"][0]["content"] == "codex deck"
    assert handoff("claude")["available_skills"][0]["content"] == "claude deck"
    assert handoff("chatgpt")["available_skills"] == []
    assert bridge.get_context("demo", "RD", task)["content"]["available_skills"] == []
    assert bridge.build_handoff("demo", "REVIEW", task)["content"]["available_skills"] == []


def test_builtin_criteria_remain_when_no_skills_or_body_too_large(bridge, human):
    task = bridge.create_task("demo", "設計首頁並製作簡報")["id"]
    approve(bridge)
    package = bridge.build_handoff("demo", "RD", task)
    content = package["content"]
    assert content["visual_formats"] == ["ui", "slides"]
    assert content["available_skills"] == []
    for detail in ("VISUAL_UI:", "VISUAL_SLIDES:", "every slide", "brand", "natural copy"):
        assert detail in content["visual_brief"]
    local = bridge.home / "skills"
    for name in ("impeccable", "ppt-master", "slides", "ui-ux-pro-max", "manual"):
        guide(local, name, "text " * 4000)
    loaded = bridge.build_handoff("demo", "RD", task)
    assert inventory(loaded)["included"] == ["ui-ux-pro-max", "ppt-master"]
    assert inventory(bridge.build_handoff("demo", "RD", task, required_skill="manual"))["included"] == ["manual"]
    small = bridge.build_handoff("demo", "RD", task, package["estimated_tokens"] + 500)
    assert not small["budget_exceeded"] and not inventory(small)["included"]
    assert "suggested_visual_skills" not in small["content"]
    assert small["content"]["visual_brief"] == content["visual_brief"]


def test_non_visual_work_never_sends_deck_guide(bridge, human):
    guide(bridge.home / "skills", "ppt-master")
    assert not bridge.bootstrap_project("demo")["available_skills"]
    task = bridge.create_task("demo", "Create a PDF parser")["id"]
    approve(bridge)
    assert not bridge.build_handoff("demo", "RD", task)["content"]["available_skills"]
    assert phase_formats({"title": "Build the API", "outputs": ["api.py"]}, "製作簡報") == []
    assert phase_formats({"title": "Export", "outputs": ["out/deck.pptx"]}) == ["slides"]


def test_bound_phase_ignores_visual_goal_background(bridge, human, tmp_path):
    bridge.planning_adapter_default = bridge.phase_adapter_default = "fake"
    bridge.spawn_phase_worker = lambda run_id: None
    command = scripted_test(tmp_path, ["pass"])
    plan = plan_dict(command)
    plan["phases"][0]["outputs"] = ["dashboard.html"]
    goal = make_ready_goal(bridge, command, title="製作簡報", plan=plan)
    guide(bridge.home / "skills", "ppt-master")
    guide(bridge.home / "skills", "impeccable")
    run = bridge.start_phase_run("demo", goal["id"], "P1")
    drive(bridge, run["id"])
    dispatched = bridge.store.one("SELECT package FROM agent_executions WHERE task_id=? AND role IN ('RD','SD/RD')",
                                  (run["task_id"],))
    package = json.loads(dispatched["package"])
    assert inventory(package)["included"] == ["impeccable"]
    assert package["content"]["visual_formats"] == ["ui"]


def test_one_guide_can_cover_multiple_formats(tmp_path):
    guide(tmp_path / "skills", "documents")
    picked = skills.selected_guides(tmp_path, preferences(["pdf", "word"]))
    assert [g["id"] for g in picked] == ["documents"]
