import hashlib
import json
import subprocess
from types import SimpleNamespace

from ccc_mcp.core.failure_diagnosis import diagnose
from ccc_mcp.core.phase_runner import PhaseHub


def commit(repo):
    # Keep byte-for-byte checks consistent with the commit, including Git for
    # Windows when it refreshes a just-written index during diff-index.
    for args in (["init", "-q"], ["config", "core.autocrlf", "false"], ["add", "."], ["commit", "-qm", "fixture"]):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=t@example.org",
                        "-c", "core.autocrlf=false", "-c", "gc.auto=0", *args], check=True)


def fixture(root):
    (root / ".gitignore").write_text("nested/\narchives/\n")
    (root / "go.mod").write_text("module sample\n")
    commit(root)
    repo = root / "nested"
    file = repo / "spec/assets/a.yml"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"one\n\ntwo\n")
    sha = hashlib.sha256(file.read_bytes()).hexdigest()
    (repo / "pins.txt").write_text(f'assets/a.yml: {sha}\n')
    commit(repo)
    file.write_bytes(b"one\n    \ntwo\n")
    commit(repo)
    return file, sha


def test_frozen_file_in_ignored_nested_repo_needs_full_exact_pin_and_clean_bytes(tmp_path):
    file, sha = fixture(tmp_path)
    text = "凍結模板或參考被改動：assets/a.yml"
    match, = diagnose(tmp_path, text)["matches"]
    assert match["sha256"] == sha and match["repo"] == "nested"
    assert file.read_bytes() == b"one\n    \ntwo\n"
    file.write_bytes(b"editor\n\ntwo\n")
    assert not diagnose(tmp_path, text)
    commit(tmp_path / "nested")
    assert not diagnose(tmp_path, text)


def test_ignored_test_packages_are_evidence_not_exceptions(tmp_path):
    fixture(tmp_path)
    (tmp_path / "archives" / "old").mkdir(parents=True)
    (tmp_path / "src").mkdir()
    assert diagnose(tmp_path, "FAIL sample/archives/old 2s\nFAIL sample/src 2s\nFAIL other/src") == {
        "ignored_packages": ["archives/old"]}
    assert not (tmp_path / "archives/go.mod").exists()


def test_version_question_returns_to_builder_once_and_never_increases_budget(tmp_path):
    file, sha = fixture(tmp_path)
    report = {"needs_revision": True, "next_action": "1. Which checksum for assets/a.yml?"}
    latest = dict(role="RD", adapter="real", status="SUCCEEDED", options='{"flow_step":1}', id="e",
                  result=json.dumps(dict(report=report, delivery={"files": []})))
    events, calls = [], []
    from contextlib import nullcontext
    store = SimpleNamespace(one=lambda sql, params: latest if "agent_executions" in sql else ({"detail": json.dumps(events[-1][-1])} if events else None),
                            transaction=nullcontext)
    stops = []
    service = SimpleNamespace(store=store, _stop_for_person=lambda *args: stops.append(args), execution_workspace=lambda row: tmp_path,
                              phase_budget=lambda run: {"attempts": {"left": 0}},
                              _event=lambda *args: events.append(args),
                              restart_from_step=lambda *args, **kw: calls.append(args))
    run = dict(project_id="demo", task_id="task", goal_id="goal", id="phase")
    assert not PhaseHub._diagnose_version_question(service, run)
    assert not events and not calls
    service.phase_budget = lambda run: {"attempts": {"left": 1}}
    assert PhaseHub._diagnose_version_question(service, run)["acted"] == "local_diagnosis"
    assert PhaseHub._diagnose_version_question(service, run)["status"] == "NEEDS_HUMAN"
    assert stops[0][1] == "TASK_NEEDS_DECISION"
    assert len(calls) == 1 and sha in calls[0][-1] and file.exists()


def test_conflicting_pins_and_changed_manifest_do_not_authorize_recovery(tmp_path):
    file, sha = fixture(tmp_path)
    repo = tmp_path / "nested"
    (repo / "pins.txt").write_text("new value pending")
    assert not diagnose(tmp_path, "checksum mismatch assets/a.yml")
    (repo / "pins.txt").write_text(f"assets/a.yml: {sha}\nassets/a.yml: {hashlib.sha256(file.read_bytes()).hexdigest()}")
    commit(repo)
    assert not diagnose(tmp_path, "checksum mismatch assets/a.yml")
