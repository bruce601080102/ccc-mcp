"""Recover an earlier attempt to a separate directory using the existing task artifacts."""
import hashlib
import json
import re
import tempfile
from pathlib import Path

from ..adapters.git import git
from ..infra.config import PROJECT_RECORDS
from ..infra.errors import BridgeError
from ..infra.security import credential_findings, safe_path
from .goal_repair import protected_reason


def recover(service, project, execution, destination):
    row = service.store.one(
        "SELECT e.result,e.task_id FROM agent_executions e JOIN goal_phase_runs p ON p.project_id=e.project_id "
        "AND p.task_id=e.task_id WHERE e.project_id=? AND e.id=?", (project, execution))
    if not row:
        raise BridgeError("Choose a developer execution from this project.")
    result = json.loads(row["result"] or "{}")
    mark = result.get("recovery")
    if not mark or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", mark.get("head", "")):
        raise BridgeError("This execution has no recoverable snapshot.")
    diff = service._artifact_text(project, result["diff_reference"])
    root = service.task_root(project, row["task_id"])
    if not diff and result.get("changed_files"):
        raise BridgeError("The saved changes are missing.")
    dest = Path(destination).absolute()
    if dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(Path(service.project(project)["root"]).resolve()):
        raise BridgeError("Choose a new directory outside the project.")
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        stage = Path(folder) / "recovered"
        stage.mkdir()
        skipped = []
        # Reconstruct only changed text files. Never run repository hooks or replace live files.
        for name in result.get("changed_files", []):
            if protected_reason(name) or Path(name).name.startswith(".env"):
                skipped.append(name)
                continue
            target = safe_path(stage, name)
            blob = git(root, "show", f"{mark['head']}:{name}", check=False)
            if blob.returncode or b"\0" in blob.stdout or credential_findings(blob.stdout.decode("utf-8", "replace")):
                skipped.append(name)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(blob.stdout)
        if diff:
            if credential_findings(diff) or skipped or "GIT binary patch" in diff or "Binary files " in diff:
                raise BridgeError("This patch includes content that cannot safely be recovered as text.")
            git(stage, "apply", "--no-index", "--whitespace=nowarn",
                *(f"--exclude={name}/*" for name in PROJECT_RECORDS), "-", payload=diff.encode())
        for name in result.get("untracked_files", []):
            text = result.get("new_file_contents", {}).get(name)
            if text is None or protected_reason(name) or Path(name).name.startswith(".env") or credential_findings(text):
                skipped.append(name)
                continue
            target = safe_path(stage, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as file:
                file.write(text.encode())
        if any(item.is_symlink() for item in stage.rglob("*")):
            raise BridgeError("Links cannot be recovered.")
        expected = {k: v for k, v in mark["hashes"].items() if k not in skipped}
        actual = {p.relative_to(stage).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in stage.rglob("*") if p.is_file()}
        if actual != expected:
            raise BridgeError("Recovered files differ from the saved hashes. Nothing was restored.")
        if dest.exists():
            raise BridgeError("The destination is already in use.")
        stage.rename(dest)
    return {"folder": str(dest), "execution": execution, "skipped": skipped, "base": mark["head"]}
