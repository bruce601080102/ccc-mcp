import zipfile
from types import SimpleNamespace

import pytest

from ccc_mcp.core import delivery
from ccc_mcp.core.phase_runner import asks_the_person


def test_numbered_question_after_explanation():
    assert asks_the_person("請你依序回覆以下問題：\n1. 是否核准 AI 連到 npm？")
    assert delivery.blocked("這個工作環境只能讀寫檔案，沒有執行指令的工具")


def test_product_tracking_includes_ignored_files_but_only_in_scope(tmp_path):
    (tmp_path / ".gitignore").write_text("dependency/\n")
    folder = tmp_path / "dependency"
    folder.mkdir()
    (folder / "stage.py").write_text("pass")
    (folder / ".env").write_text("private")
    assert list(delivery.products(tmp_path, "dependency")) == ["dependency/stage.py"]
    assert not delivery.products(tmp_path, "other")


def test_archive_evidence_requires_real_contents_and_safe_paths(tmp_path):
    plan = {"phases": [{"outputs": ["完整離線 ZIP"]}]}
    assert delivery.archive_problems(tmp_path, plan, [])
    path = tmp_path / "out.zip"
    for name in ("../escape", "/absolute", "valid"):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(name, "content")
        assert bool(delivery.archive_problems(tmp_path, plan, [path.name])) == (name != "valid")
    path.write_bytes(b"broken")
    assert delivery.archive_problems(tmp_path, plan, [path.name])


@pytest.mark.parametrize(("mode", "risk", "size"), [
    ("quick", "low", 1), ("smart", "medium", 2), ("smart", "high", 4), ("team", "low", 4)])
def test_team_choice_protects_custom_and_high_risk_work(mode, risk, size):
    phase = SimpleNamespace(risk=risk, acceptance=[1])
    flow = {"id": "standard", "steps": [{"role": r} for r in ["SA", "SD", "RD", "REVIEW"]]}
    assert len(delivery.roster(mode, phase, flow)["steps"]) == size
    flow["steps"][0]["role_ref"] = "my-analyst"
    assert delivery.roster(mode, phase, flow) == flow
