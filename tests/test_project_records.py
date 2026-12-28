"""MemoWagon 1.0.1 must never split an existing project's evidence across names."""
import json
import shutil
from pathlib import Path

import pytest

from ccc_mcp.adapters.agents.copilot import workspace_path
from ccc_mcp.adapters.git import first_commit, git
from ccc_mcp.core.goal_repair import protected_reason
from ccc_mcp.core.goal_verify import changed_paths, tree_digest
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.infra.security import canonical, digest
from ccc_mcp.service import CCCMCP


@pytest.mark.parametrize("directory", [".memowagon", ".ccc-mcp", ".agentbridge"])
def test_record_paths_survive_backup_reopen_and_history_reset(bridge, tmp_path, directory):
    root = Path(bridge.project("demo")["root"])
    recorded = root / directory
    if directory != ".memowagon":
        (root / ".memowagon").rename(recorded)
    task = bridge.create_task("demo", "Keep this evidence intact")
    ref = f"{directory}/tasks/{task['id']}/REQUIREMENT.md"
    content = (root / ref).read_bytes()
    assert f"{directory}/tasks" in (recorded / "CONTEXT.md").read_text(encoding="utf8")
    backup = json.loads(bridge.export_project_bundle("demo"))
    if directory != ".memowagon":
        # Releases through 1.0.0 didn't specify the directory separately.
        del backup["payload"]["record_directory"]
        backup["sha256"] = digest(canonical(backup["payload"]).encode())
    target = tmp_path / "restored"
    target.mkdir()
    restored = CCCMCP(tmp_path / "other-home")
    restored.import_project_bundle(json.dumps(backup), target)
    assert (target / ref).read_bytes() == content
    shutil.rmtree(target / directory)
    restored.sync_documents("demo")
    assert (target / ref).read_bytes() == content
    restored.clear_project_history_web("demo", "CLEAR HISTORY demo")
    assert (target / directory / "CONTEXT.md").is_file()
    assert not (target / ref).exists()
    assert [path.name for path in target.iterdir() if path.name.startswith(".")] == [directory]


def test_dual_record_folders_never_overwrite_one_another(bridge):
    root = Path(bridge.project("demo")["root"])
    extra = root / ".ccc-mcp"
    extra.mkdir()
    with pytest.raises(BridgeError, match="Multiple project record folders"):
        bridge.sync_documents("demo")
    assert not list(extra.iterdir())


@pytest.mark.parametrize("custom_ignore", [True, False])
def test_managed_folders_stay_out_of_git_and_repair(tmp_path, custom_ignore):
    if custom_ignore:
        (tmp_path / ".gitignore").write_text("build/\n")
    for name in (".memowagon", ".ccc-mcp", ".agentbridge"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "private.md").write_text("sensitive")
        assert protected_reason(name.upper() + "/private.md")
        with pytest.raises(BridgeError):
            workspace_path(tmp_path, name + "/private.md")
    first_commit(tmp_path)
    assert git(tmp_path, "ls-files").stdout.splitlines() == [b".gitignore"]
    before = tree_digest(tmp_path)
    (tmp_path / ".memowagon/private.md").write_text("new data")
    assert changed_paths(tmp_path) == []
    assert tree_digest(tmp_path) == before
