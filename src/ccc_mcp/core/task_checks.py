"""Translate approved verification criteria to fixed runners. Never execute arbitrary plan argv."""
import json
import re
from pathlib import Path

from ..infra.errors import BridgeError
from .goal_repair import same_command


def pytest_path(command):
    if not command or command[:3] != ["python", "-m", "pytest"]:
        return None
    args = [arg for arg in command[3:] if arg != "-q"]
    if len(args) != 1 or not re.fullmatch(r"[\w][\w.-]*(?:/[\w][\w.-]*)*", args[0]):
        return None
    path = Path(args[0])
    if path.name not in ("test", "tests") and path.suffix != ".py":
        return None
    return path


def scoped_root(root, command):
    path = pytest_path(command)
    if not path or len(path.parts) < 2:
        return None
    base = Path(root).resolve()
    target = base / path
    if target.resolve() != target:
        raise BridgeError("Test path must stay inside the project without symbolic links")
    for parent in target.parents:
        if parent == base:
            break
        if any((parent / f).is_file() for f in ("pyproject.toml", "requirements.txt", "setup.py")):
            return parent
    return base / path.parts[0] if path.parts[0] not in ("test", "tests") else None


def select_check(criteria, fallback):
    commands = [item["verify"].get("command") or [] for item in criteria
                if item["verify"]["kind"] == "host_test"]
    if not commands:
        return []
    if all(same_command(command, fallback) for command in commands):
        return fallback
    if all(command == commands[0] for command in commands):
        command = commands[0]
        if pytest_path(command) or command in (["python", "-m", "pytest"], ["python", "-m", "pytest", "-q"],
                                              ["go", "test", "./..."], ["npm", "test"], ["cargo", "test"]):
            return command
    # A custom runner must already be trusted by the operator and requested by this phase.
    return fallback if any(same_command(command, fallback) for command in commands) else []


def phase_check(bridge, run):
    phase = bridge._bound_phase(run)[2]
    return select_check(phase["acceptance"], json.loads(run["test_command"] or "[]"))


def final_check(plan, fallback):
    from .flows import DOCUMENT_FLOW_IDS, skips_code_test

    # Older document plans may still carry a project-wide code test at the end.
    if plan.get("phases") and all(
        phase["workflow"] in DOCUMENT_FLOW_IDS and skips_code_test(phase) for phase in plan["phases"]
    ):
        return []
    return select_check(plan["final_acceptance"], fallback)
