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


def test_unfamiliar_task_has_role_specific_delivery_intent(bridge, human):
    task = bridge.create_task("demo", "為星圖儀製作觀測表", ["每筆標明時區"])["id"]
    approve(bridge)
    for role, expected in [("SA", "observable acceptance"), ("RD", "supplied acceptance criteria"),
                           ("REVIEW", "remaining risk")]:
        handoff = bridge.build_handoff("demo", role, task)["content"]
        assert expected in handoff["delivery_intent"]
        assert "visual_formats" not in handoff and "每筆標明時區" in handoff["task"]["acceptance"]


def test_skill_triggers_are_scoped_and_opt_out_preserves_quality_checks(bridge, human):
    root = bridge.home / "skills"
    guide(root, "custom", "---\ntriggers: 星圖儀, planetarium\n---\n星圖規則")
    guide(root, "other", "---\ntriggers: dairy\n---\n牛奶")
    task = bridge.create_task("demo", "製作星圖儀使用指引")["id"]
    approve(bridge)
    content = bridge.build_handoff("demo", "RD", task)["content"]
    assert [s["id"] for s in content["available_skills"]] == ["custom"]
    from ccc_mcp.adapters.skills import automatic_guides_allowed, matching_guides

    assert matching_guides(bridge.home, "dairyman", legacy=True) == []
    assert not automatic_guides_allowed("不要使用 Skill，幫我做一份簡報")
    assert not automatic_guides_allowed("Build this without skills")


def test_renderer_discovery_cached_by_path_and_never_executed(monkeypatch):
    from ccc_mcp.core import delivery_runtime as runtime

    attempts = []
    monkeypatch.setattr(runtime.time, "monotonic", lambda: 6789)
    monkeypatch.setattr(runtime.shutil, "which", lambda name, path: attempts.append(name))
    runtime._locate.cache_clear()
    runtime.runtime_hint(["slides"], external=True)
    assert "soffice" not in attempts
    runtime.runtime_hint(["slides"])
    runtime.runtime_hint(["slides"])
    assert attempts.count("soffice") == 1
    monkeypatch.setenv("PATH", str(runtime.Path.cwd() / "different"))
    runtime.runtime_hint(["slides"])
    assert attempts.count("soffice") == 2
    runtime._locate.cache_clear()


def test_series_reconciliation_also_applies_to_delegated_previews():
    from ccc_mcp.core.visual_delivery import brief

    for external in (True, False):
        assert "enumerated data" in brief(["slides"], external=external)
        assert "slide geometry" in brief(["slides"], external=external)
        assert "enumerated data" not in brief(["ui"], external=external)


def test_pptx_source_check_distinguishes_background_and_foreground(tmp_path):
    from zipfile import ZipFile

    from ccc_mcp.core.delivery_runtime import runtime_hint
    from ccc_mcp.core.slide_geometry import suspect_boxes

    deck = tmp_path / "editable.pptx"
    position = '<xfrm><off x="0" y="0"/><ext cx="25400" cy="25400"/></xfrm>'
    label = f'<sp><spPr>{position}</spPr><t>標題</t></sp>'
    panel = f'<sp><spPr>{position}<solidFill/></spPr></sp>'
    with ZipFile(deck, "w") as z:
        z.writestr("ppt/presentation.xml", '<presentation><sldSz cx="30000" cy="30000"/></presentation>')
        for i, body in enumerate((panel+label, label+panel, label+label), 1):
            z.writestr(f"ppt/slides/slide{i}.xml", f"<sld><cSld><spTree>{body}</spTree></cSld></sld>")
    assert list(suspect_boxes(deck)) == [
        {"page": "ppt/slides/slide2.xml", "possible_overlay": "標題"},
        {"page": "ppt/slides/slide3.xml", "pair": ["標題", "標題"], "overlap_pt": [2, 2]},
    ]
    assert "slide_geometry.py" in runtime_hint(["slides"], external=True)
    assert "slide_geometry.py" not in runtime_hint(["word"])


def test_login_shell_hint_checks_local_module_files_without_importing(tmp_path, monkeypatch):
    from ccc_mcp.core import delivery_runtime as runtime

    env = tmp_path / "local tools"
    binary = env / "bin" / "python3"
    binary.parent.mkdir(parents=True)
    binary.write_text("do not launch", encoding="utf-8")
    monkeypatch.setattr(runtime.shutil, "which", lambda name, path: str(binary) if name == "python3" else None)
    site = env / "lib" / "python3.13" / "site-packages"
    for module in ("docx", "openpyxl"):
        (site / module).mkdir(parents=True)
        (site / module / "__init__.py").write_text("raise AssertionError()", encoding="utf-8")
    monkeypatch.setenv("PATH", str(binary.parent))
    assert str(binary) in runtime.runtime_hint(["word", "sheet"], provider="codex")
    assert str(binary) not in runtime.runtime_hint(["slides"], provider="codex")
    assert str(binary) not in runtime.runtime_hint(["word"], provider="claude")
    assert str(binary) not in runtime.runtime_hint(["ui"], provider="codex")


def test_office_hints_require_one_complete_interpreter(tmp_path, monkeypatch):
    from ccc_mcp.core import delivery_runtime as runtime

    def install(root, module):
        binary = root / "bin" / "python3"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text("never execute me", encoding="utf-8")
        binary.chmod(0o755)
        package = root / "lib" / "python3.12" / "site-packages" / module
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("raise AssertionError()", encoding="utf-8")
        return binary

    first = install(tmp_path / "first", "docx")
    other = install(tmp_path / "other", "openpyxl")
    path = runtime.os.pathsep.join(str(binary.parent) for binary in (first, other))
    monkeypatch.setattr(runtime.shutil, "which", lambda name, path: str(runtime.Path(path) / name)
                        if name == "python3" else None)
    modules = ("docx", "openpyxl")
    assert not runtime._python_hint(path, modules, 0, tmp_path)
    install(tmp_path / "other", "docx")
    assert str(other) in runtime._python_hint(path, modules, 1, tmp_path)
    bundle = tmp_path / ".cache" / "codex-runtimes" / "codex-primary-runtime" / "dependencies" / "python"
    created = install(bundle, "pptx")
    binary = created.rename(bundle / ("python.exe" if runtime.os.name == "nt" else "bin/python"))
    assert str(binary) in runtime._python_hint(path, ("pptx",), 2, tmp_path)


def test_visual_direction_keeps_verification_independent_of_medium():
    from ccc_mcp.core.visual_delivery import brief

    game = brief(["ui"], "Design a browser game")
    assert "playfield" in game and "VISUAL_UI:" in game
    dashboard = brief(["ui"], "Build a scheduling dashboard")
    assert "playfield" not in dashboard
    assert "values and units" in dashboard and "reflow adjacent controls" in dashboard
    assert "values and units" in brief(["ui"], "Build a ticket form", external=True)
    office = brief(["word", "sheet"])
    assert "Reopen saved files" in office and "VISUAL_DOCUMENT:" in office
    delegated = brief(["sheet"], external=True)
    assert "Reopen saved files" in delegated and "VISUAL_DOCUMENT:" not in delegated
