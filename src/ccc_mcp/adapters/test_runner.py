import configparser
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import uuid
from pathlib import Path

from ..infra.errors import AgentCancelled, AgentProcessError, AgentTimeout, BridgeError
from ..infra.security import canonical, redact, safe_path
from ..infra.telemetry import LIVE_OUTPUT
from .agents.base import run_process
from .git import revision
from .runtime import (
    require_runtime,
    resolve_runtime_command,
    runtime_environment,
    validate_runtime,
)

DEFAULT_TEST_COMMAND = [sys.executable, "-m", "pytest", "-q"]


def _implementation_workspace(bridge, project_id, task_id):
    row = bridge.store.one(
        "SELECT * FROM agent_executions WHERE project_id=? AND task_id=? "
        "AND worktree IS NOT NULL ORDER BY created DESC LIMIT 1",
        (project_id, task_id),
    )
    if not row:
        raise BridgeError("No implementation worktree")
    return bridge.verified_workspace(row)


_PYTHON_MANIFESTS = {"requirements.txt", "pyproject.toml"}


def _test_extra(cwd):
    """The project's own extra that brings its tests, or None. "test" as before; "tests" or "dev" only when it
    lists pytest. Only what the project declares is used; package versions are never guessed."""
    pyproject = Path(cwd) / "pyproject.toml"
    if pyproject.is_file():
        try:
            extras = tomllib.loads(pyproject.read_text(encoding="utf-8")).get(
                "project", {}
            ).get("optional-dependencies", {})
            if "test" in extras:
                return "test"
            for name in ("tests", "dev"):
                if any(re.match(r"(?i)pytest(?![\w-])", str(item).strip()) for item in extras.get(name, [])):
                    return name
        except (OSError, UnicodeError, tomllib.TOMLDecodeError, AttributeError, TypeError):
            pass
    setup_cfg = Path(cwd) / "setup.cfg"
    if setup_cfg.is_file():
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(setup_cfg, encoding="utf-8")
            if parser.has_option("options.extras_require", "test"):
                return "test"
        except (OSError, UnicodeError, configparser.Error):
            pass
    return None


def detect_changed_python_tests(cwd):
    """Find modified test files for the default Python test command.

    Only explicit test-file changes narrow the command. A project with no changed
    tests keeps the full-suite default, so source-only edits are never treated as
    verified by a guessed neighboring test.
    """
    root = Path(cwd).resolve()
    paths = set()
    changed_test_config = False
    for args in (
        ["git", "diff", "--name-only", "--diff-filter=ACMRT", "-z", "HEAD", "--"],
        ["git", "ls-files", "--others", "--exclude-standard", "-z", "--"],
    ):
        try:
            result = subprocess.run(
                args, cwd=root, capture_output=True, stdin=subprocess.DEVNULL,
                timeout=10, shell=False, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        if result.returncode:
            return []
        for raw in result.stdout.split(b"\0"):
            if not raw:
                continue
            name = os.fsdecode(raw)
            path = Path(name)
            if path.as_posix() in {"setup.cfg", "pytest.ini", "tox.ini"}:
                changed_test_config = True
            if not (path.name.startswith("test_") or path.name.endswith("_test.py")):
                continue
            if path.suffix != ".py" or len(name) > 4096:
                continue
            resolved = (root / path).resolve()
            if resolved.is_relative_to(root) and resolved.is_file():
                paths.add(path.as_posix())
    # A changed pytest configuration may deliberately define testpaths/addopts.
    # Let pytest read that configuration instead of overriding it with file args.
    if changed_test_config:
        return None
    return sorted(paths) if len(paths) <= 32 else []


def automatic_test_command(cwd):
    paths = detect_changed_python_tests(cwd)
    if paths is None:
        return list(DEFAULT_TEST_COMMAND), {
            "mode": "project_pytest_config", "paths": [], "full_suite": False,
        }
    if paths:
        return [*DEFAULT_TEST_COMMAND, *paths], {
            "mode": "changed_test_files", "paths": paths, "full_suite": False,
        }
    return list(DEFAULT_TEST_COMMAND), {
        "mode": "full_suite", "paths": [], "full_suite": True,
    }


def venv_python_path(venv_dir):
    return venv_dir / ("Scripts" if os.name == "nt" else "bin") / (
        "python.exe" if os.name == "nt" else "python"
    )


def project_venv_dir(home, project_id, runtime=None):
    root = safe_path(Path(home) / "venvs", project_id)
    if runtime:
        digest = hashlib.sha256(canonical(validate_runtime(runtime)).encode()).hexdigest()[:12]
        return safe_path(root.parent, root.name + "-" + digest)
    return root


def ensure_project_venv(home, project_id, timeout=None, runtime=None):
    """Lazily create (and on later calls, reuse) a ccc-mcp-managed virtual environment
    for this project's host test execution — separate from any venv the operator
    already has for their own local dev workflow, so `project authorize` never has to
    guess its name or location. Returns the venv's python executable path.

    This is also a safety improvement over installing straight into ccc-mcp's own
    interpreter: Agent-authored dependencies land in an isolated, per-project
    environment instead of polluting (or being polluted by) the service process.
    """
    selected = require_runtime(runtime) if runtime else None
    venv_dir = project_venv_dir(home, project_id, runtime)
    python = venv_python_path(venv_dir)
    if python.is_file():
        if selected:
            require_runtime({"language": "python", "version": selected["actual_version"],
                             "executable": str(python)})
        return python
    venv_dir.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [selected["executable"] if selected else sys.executable, "-m", "venv", str(venv_dir)],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=timeout,
        shell=False,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if result.returncode or not python.is_file():
        raise BridgeError(
            "Could not create project virtual environment: "
            + redact(result.stderr.decode("utf-8", "replace"))[:500]
        )
    return python


def detect_dependency_setup(cwd, python_executable=None):
    """Return (manifest_name, argv) for the first recognized dependency manifest found
    in `cwd`, or None if none match. A pure function (no subprocess) so the detection
    rule itself is trivially unit-testable and independently overridable in tests.
    requirements.txt is checked before pyproject.toml since a project with both almost
    always treats the former as authoritative for what actually gets installed;
    package-lock.json before package.json so a locked install (`npm ci`) is preferred
    over a resolving one (`npm install`) when both exist."""
    python_executable = python_executable or sys.executable
    if (Path(cwd) / "requirements.txt").is_file():
        return "requirements.txt", [python_executable, "-m", "pip", "install", "-q", "-r", "requirements.txt"]
    if (Path(cwd) / "pyproject.toml").is_file():
        extra = _test_extra(cwd)
        target = f".[{extra}]" if extra else "."
        return "pyproject.toml", [python_executable, "-m", "pip", "install", "-q", "-e", target]
    if (Path(cwd) / "package-lock.json").is_file():
        return "package-lock.json", ["npm", "ci"]
    if (Path(cwd) / "package.json").is_file():
        return "package.json", ["npm", "install"]
    return None


def install_dependencies(cwd, home=None, project_id=None, timeout=None, runtime=None):
    """Best-effort, auto-detected dependency install before running the configured test
    command — the Agent writes/edits requirements.txt, pyproject.toml or package.json as
    part of implementing a feature; nothing previously installed those for the host test
    run, which surfaced as a bare ImportError instead of a real test result. Covered by
    the same `project authorize` consent as test_command itself (see docs/en/7-reliability-and-security.md);
    this is still host code execution driven by Agent-authored manifest files, which is a
    real trust boundary, not a free security win.

    When `home`/`project_id` are given and a Python manifest is present, dependencies are
    installed into (and the later test_command run against, via `venv_scripts_dir`) a
    dedicated per-project venv rather than ccc-mcp's own interpreter — see
    ensure_project_venv. Node manifests have no equivalent step: `npm install`/`npm ci`
    already install into the project's own `node_modules`.
    """
    if runtime and runtime["language"] == "python" and runtime.get("install_packages") is False:
        # The person chose to test in an environment they prepared themselves (a conda environment,
        # say): use what it already has instead of building a new one and installing into it.
        require_runtime(runtime)
        return {
            "detected": False, "manifest": None, "command": None, "installed": None,
            "venv_scripts_dir": None,
            "reason": "Using the selected environment as it is; the project's packages are not installed",
        }
    python_executable = None
    venv_scripts_dir = None
    is_python_project = (Path(cwd) / "requirements.txt").is_file() or (
        Path(cwd) / "pyproject.toml"
    ).is_file()
    selected = require_runtime(runtime) if runtime else None
    wants_python = runtime and runtime["language"] == "python"
    if home is not None and project_id is not None and (wants_python or (is_python_project and not runtime)):
        try:
            venv_python = (
                ensure_project_venv(home, project_id, runtime=runtime)
                if runtime else ensure_project_venv(home, project_id)
            )
        except BridgeError as exc:
            manifest = "requirements.txt" if (Path(cwd) / "requirements.txt").is_file() else "pyproject.toml"
            return {
                "detected": True,
                "manifest": manifest,
                "command": None,
                "installed": False,
                "venv_scripts_dir": None,
                "reason": str(exc),
            }
        python_executable = str(venv_python)
        venv_scripts_dir = str(venv_python.parent)
    detected = detect_dependency_setup(cwd, python_executable)
    if runtime and detected:
        # A multi-language repository's first manifest may belong to another runtime.
        if runtime["language"] in {"javascript", "typescript"}:
            if (Path(cwd) / "package-lock.json").is_file():
                detected = ("package-lock.json", ["npm", "ci"])
            elif (Path(cwd) / "package.json").is_file():
                detected = ("package.json", ["npm", "install"])
            else:
                detected = None
        elif not wants_python or detected[0] not in _PYTHON_MANIFESTS:
            detected = None
    if not detected:
        return {
            "detected": False,
            "manifest": None,
            "command": None,
            "installed": None,
            "venv_scripts_dir": venv_scripts_dir,
            "reason": "No recognized dependency manifest "
            "(requirements.txt/pyproject.toml/package.json) found",
        }
    manifest, command = detected
    env = runtime_environment(selected) if selected else None
    if selected and not wants_python:
        command = resolve_runtime_command(command, selected, env)
    elif venv_scripts_dir:
        env = _venv_environment(venv_scripts_dir)
    base = {
        "detected": True,
        "manifest": manifest,
        "command": command,
        "venv_scripts_dir": venv_scripts_dir if manifest in _PYTHON_MANIFESTS else None,
    }
    try:
        stdout, stderr = run_process(command, cwd, "", timeout, lambda: False, env=env)
        return base | {"installed": True, "stdout": redact(stdout), "stderr": stderr}
    except AgentProcessError as exc:
        return base | {
            "installed": False,
            "returncode": exc.returncode,
            "stdout": redact(exc.stdout),
            "stderr": exc.stderr,
            "reason": f"Dependency install exited {exc.returncode}",
        }
    except (BridgeError, OSError) as exc:
        return base | {
            "installed": False,
            "reason": f"Could not run dependency install command: {redact(str(exc))}",
        }


def record_test_evidence(bridge, project_id, task_id, result):
    """Persist `result` as the task's current TEST-RESULT.md, including a "not executed"
    determination — so get_task_status always reflects the latest reason, not a stale
    evidence file left over from an earlier, unrelated execution."""
    with bridge.store.transaction() as conn:
        bridge.save_artifact(
            conn,
            project_id,
            task_id,
            "TEST-RESULT.md",
            "TEST-" + uuid.uuid4().hex[:16],
            "# Observed test result\n\n" + canonical(result) + "\n",
        )
    bridge.sync_documents(project_id)
    return result


# pytest's own exit code for "ran fine, found zero tests" — distinct from 1 (tests
# failed), 2 (interrupted) and 4 (usage error). Only meaningful when the command being
# run actually is pytest; checked via _looks_like_pytest before relying on it.
_PYTEST_NO_TESTS_COLLECTED = 5


def _looks_like_pytest(command):
    return any(Path(part).stem.lower() == "pytest" for part in command)


def test_time_limit(bridge, project_id):
    """No implicit wall clock budget. A test command may set its own deadline."""
    return None


_GO_FAILED = re.compile(r"^--- FAIL: (\w+)", re.MULTILINE)
_PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR) (\S+::\S+)", re.MULTILINE)
TARGETED_MAX = 30


def failed_test_names(result):
    """The tests the last run of this task named as failed, or [] when it cannot be told (it passed, timed out,
    printed no names, or named too many to be worth running alone)."""
    if not result or result.get("passed") is not False or result.get("timed_out") or not result.get("executed_by_host"):
        return []
    text = f"{result.get('stdout') or ''}\n{result.get('stderr') or ''}"
    names = list(dict.fromkeys(_GO_FAILED.findall(text) or _PYTEST_FAILED.findall(text)))
    return names if len(names) <= TARGETED_MAX else []


def narrowed_command(command, names, cwd):
    """The test command limited to `names`, for go test and pytest; None when it cannot be done safely."""
    if not names:
        return None
    command = list(command)
    at = next((i for i, part in enumerate(command) if Path(part).stem.lower() == "go"), None)
    if at is not None and at + 1 < len(command) and command[at + 1] == "test":
        if any(part == "-run" or part.startswith("-run=") for part in command) or not all(
                re.fullmatch(r"\w+", name) for name in names):
            return None
        return [*command[:at + 2], "-run", f"^({'|'.join(names)})$", *command[at + 2:]]
    if _looks_like_pytest(command) and all("::" in name for name in names):
        start = next(i for i, part in enumerate(command) if Path(part).stem.lower() == "pytest") + 1
        # tests the command names itself would be run as well as these, and nothing would be saved
        for part in command[start:]:
            if not part.startswith("-") and ("/" in part or "::" in part or part.endswith(".py")
                                            or (Path(cwd) / part).exists()):
                return None
        return [*command, *names]
    return None


def _venv_environment(venv_scripts_dir):
    """Env mapping that puts a venv's Scripts/bin dir first on PATH — the same
    mechanism a normal venv "activate" uses. This alone is enough on POSIX, where the
    exec family searches PATH from the environment actually given to the child. It is
    NOT enough on its own on Windows (see _resolve_against_venv): kept anyway so any
    *nested* process the command itself spawns (pytest launching a subprocess, etc.)
    still inherits a correctly venv-prefixed PATH."""
    env = dict(os.environ)
    env["PATH"] = venv_scripts_dir + os.pathsep + env.get("PATH", "")
    env["VIRTUAL_ENV"] = str(Path(venv_scripts_dir).parent)
    env.pop("PYTHONHOME", None)
    return env


def _prepare_pytest(python, cwd, env):
    """Check the managed interpreter after project extras, never install into the host."""
    probe = [python, "-I", "-c", "import importlib.util, sys; "
             "sys.exit(42) if importlib.util.find_spec('pytest') is None else None; import pytest"]
    try:
        run_process(probe, cwd, "", 30, lambda: False, env=env)
        return "available"
    except AgentProcessError as exc:
        if exc.returncode != 42:
            raise
    run_process([python, "-I", "-m", "pip", "install", "--no-input", "pytest"],
                cwd, "", None, lambda: False, env=env)
    run_process(probe, cwd, "", 30, lambda: False, env=env)
    return "installed"


def missing_pytest(result):
    command = result.get("command") or []
    return (command[1:3] == ["-m", "pytest"] and not result.get("passed")
            and (result.get("stderr") or "").strip().endswith(": No module named pytest"))


def _resolve_against_venv(command, venv_scripts_dir):
    """Rewrite command[0] to the venv's own executable when it names a common
    interpreter/console-script found there.

    On Windows, CreateProcess resolves an unqualified executable name (e.g. "python")
    using the *calling* process's PATH, not the environment block handed to the child —
    so prepending the venv to env["PATH"] alone does not reliably redirect a bare
    "python"/"pytest" to the venv (confirmed by test_dependency_install.py; this isn't
    a hypothetical). Rewriting argv[0] to an absolute path sidesteps that search
    entirely, on every platform.
    """
    if not command:
        return command
    stem = Path(command[0]).stem.lower()
    if re.fullmatch(r"python(?:\d+(?:\.\d+)?)?", stem):
        stem = "python"
    candidate = Path(venv_scripts_dir) / (stem + (".exe" if os.name == "nt" else ""))
    if candidate.is_file():
        return [str(candidate), *command[1:]]
    return command


_GO_OK = re.compile(r"^ok\s+(\S+)", re.MULTILINE)
_GO_PACKAGE_FAILED = re.compile(r"^FAIL\s+(\S+)\s", re.MULTILINE)
_PYTEST_MARKS = re.compile(r"^(?:\S+\.py\s+)?[.FEsxX]*[FE][.FEsxX]*\s*\[\s*\d{1,3}%\]\s*$", re.MULTILINE)
_GO_BOOLEAN_FLAGS = {"-v", "-race", "-short", "-cover", "-failfast", "-json"}


def _stopped_result(exc, limit):
    """What a test stopped at its time limit tells: a failure it already printed is a failure, named when it can be;
    otherwise it is a time-out, with the Go packages that had already passed, so a rerun can skip them."""
    text = f"{getattr(exc, 'stdout', '') or ''}\n{getattr(exc, 'stderr', '') or ''}"
    note = f"The tests were stopped after {limit // 60} minutes"
    if _GO_FAILED.search(text) or _GO_PACKAGE_FAILED.search(text) or _PYTEST_FAILED.search(text) \
            or _PYTEST_MARKS.search(text):
        return {"passed": False, "returncode": None, "stdout": getattr(exc, "stdout", "") or "",
                "stderr": getattr(exc, "stderr", "") or "", "failed_before_time_limit": True,
                "error": note + ", after a test had already failed"}
    return {"passed": False, "timed_out": True, "time_limit_seconds": limit, "error": note,
            "finished_packages": list(dict.fromkeys(_GO_OK.findall(text)))[:2000],
            "stdout": (getattr(exc, "stdout", "") or "")[-20000:]}


def _go_text(stdout):
    """Restore readable diagnostics for failure matching and timeout recovery."""
    parts = []
    for line in stdout.splitlines(keepends=True):
        try:
            event = json.loads(line)
        except ValueError:
            parts.append(line)
            continue
        if isinstance(event, dict) and "Action" in event:
            if isinstance(event.get("Output"), str):
                parts.append(event["Output"])
        else:
            parts.append(line)
    return "".join(parts)


def _go_live_command(argv, cwd, limit, env, *, stream=True):
    # Preserve explicit command flags, including flags persisted with go env -w.
    if (not argv or Path(argv[0]).stem.lower() != "go" or argv[1:2] != ["test"]
            or any(a.split("=")[0] in ("-args", "--", "-c", "-i") for a in argv[2:])):
        return argv
    try:
        flags = subprocess.run([argv[0], "env", "GOFLAGS"], cwd=cwd, env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return argv
    if flags.returncode:
        return argv
    explicit = {a.lstrip("-").split("=")[0] for a in [
        *argv[2:], *flags.stdout.decode(errors="replace").split()] if a.startswith("-")}
    extra = []
    if stream and not explicit:
        extra.append("-json")
    if not explicit.intersection({"timeout", "test.timeout"}):
        extra.append(f"-timeout={limit}s" if limit else "-timeout=0")
    return [*argv[:2], *extra, *argv[2:]] if extra else argv


def go_timeout(command, stdout, stderr):
    """A Go watchdog panic also prints a FAIL package row. Do not hide independent failures."""
    if not command or Path(command[0]).stem.lower() != "go" or command[1:2] != ["test"]:
        return None
    text = f"{stdout or ''}\n{stderr or ''}"
    matches = re.findall(r"^panic: test timed out after ((?:[0-9.]+(?:h|ms|m|s|µs|ns))+)$", text, re.M)
    if (not matches or len(matches) != len(_GO_PACKAGE_FAILED.findall(text))
            or re.search(r"^(?:\s*--- FAIL:|panic: (?!test timed out after)|fatal error:|FAIL\s+.*\[build failed\])",
                         text, re.M)):
        return None
    return matches[0]


def _observed_test(argv, cwd, limit, env):
    live = LIVE_OUTPUT.get()
    streaming = hasattr(live, "reset") and bool(argv)
    if streaming:
        from ..core.liveness import _test_tool

        live.reset()
        live.runner = _test_tool(Path(argv[0]).stem.lower(), argv[1:]) or ""
        if live.runner == "go test" and argv[2:] == ["./..."]:
            live.runner += " ./..."
        live.save()
    actual = _go_live_command(argv, cwd, limit, env, stream=streaming)
    if streaming and actual != argv:
        live.observed_argv = actual
    if "-json" not in actual or "-json" in argv:
        return run_process(actual, cwd, "", limit, lambda: False, env=env)
    try:
        out, err = run_process(actual, cwd, "", limit, lambda: False, env=env)
    except (AgentTimeout, AgentProcessError) as exc:
        exc.stdout = _go_text(getattr(exc, "stdout", "") or "")
        raise
    return _go_text(out), err


def _go_test_parts(command):
    """(index of `test`, flags, package patterns) of a plain `go test` command, or None when its arguments cannot be
    told apart safely (a flag that takes a separate value)."""
    at = next((i for i, part in enumerate(command) if Path(part).stem.lower() == "go"), None)
    if at is None or at + 1 >= len(command) or command[at + 1] != "test":
        return None
    flags, patterns = [], []
    for part in command[at + 2:]:
        if part.startswith("-"):
            if "=" not in part and part not in _GO_BOOLEAN_FLAGS:
                return None
            flags.append(part)
        else:
            patterns.append(part)
    return at, flags, patterns or ["."]


def unfinished_command(command, prior, cwd, env):
    """After a run stopped at its time limit, the same `go test` limited to the packages that had not passed yet,
    and how many had. None when that cannot be done: not go test, other files now, or nothing known."""
    parts = _go_test_parts(command)
    finished = set((prior or {}).get("finished_packages") or [])
    if not parts or not finished or prior.get("git_revision") != revision(cwd):
        return None
    at, flags, patterns = parts
    try:
        listed = subprocess.run([*command[:at + 1], "list", *patterns], cwd=cwd, env=env, capture_output=True,
                                text=True, timeout=120, check=False, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    packages = [line.strip() for line in listed.stdout.splitlines() if line.strip()]
    left = [name for name in packages if name not in finished]
    if listed.returncode or not packages or not left or len(left) == len(packages):
        return None
    return [*command[:at + 2], *flags, *left], len(packages) - len(left)


class _AlreadyDecided(Exception):
    """The failed tests, run on their own, already failed: the whole suite is not run."""


def _suite_snapshot(command, cwd, env, limit):
    """Recognized test runners only. Arbitrary scripts may perform required side effects."""
    from ..core.goal_verify import tree_digest

    tool = Path(command[0]).stem.lower()
    if not (tool in {"pytest", "jest", "vitest", "phpunit", "rspec"}
            or (re.fullmatch(r"python(?:\d+(?:\.\d+)?)?", tool) and command[1:3] in (["-m", "pytest"], ["-m", "unittest"]))
            or (tool in {"go", "cargo", "dotnet", "npm", "pnpm", "yarn", "mvn"}
                and command[1:] == (["test", "./..."] if tool == "go" else ["test"]))):
        return None
    environment = dict(os.environ if env is None else env)
    exe = shutil.which(command[0], path=environment.get("PATH"))
    if not exe:
        return None
    try:
        binary = (Path(cwd) / exe).resolve()
        stat = binary.stat()
        actual = _go_live_command(command, cwd, limit, env)
        digest = tree_digest(cwd)["digest"]
        if not digest:
            return None
        key = [digest, str(Path(cwd).resolve()), str(binary), stat.st_size, stat.st_mtime_ns, environment, actual]
        return digest, actual, hashlib.sha256(canonical(key).encode("utf-8", "surrogatepass")).hexdigest()
    except (OSError, BridgeError):
        return None


def _reuse_suite(candidate, snapshot, command, identity, directory, runtime, dependencies):
    if not candidate or not snapshot:
        return None
    task, digest, test = candidate
    tree, actual, context = snapshot
    if (tree != digest or test.get("command") != command or test.get("identity") != identity
            or test.get("working_directory") != directory or test.get("runtime") != runtime
            or test.get("dependencies") != dependencies or test.get("executed_argv", command) != actual):
        return None
    if "suite_context" in test and test["suite_context"] != context:
        return None
    return {**test, "reused_from": task}


def execute_test_command(bridge, project_id, task_id, command, identity, cwd=None, selection=None, *,
                         phase_suite=False, candidate=None):
    """Run `command` (an argv, never a shell string) in the task's implementation
    workspace and persist it as TEST-RESULT.md evidence. Shared by the human-confirmed
    `ccc-mcp task test` path and the automatic project-authorize-consented path that
    runs before REVIEW (core.tasks.TaskHub.run_configured_test_command). With no
    configured command, it selects changed Python test files when present and runs
    the full pytest suite otherwise.

    A dependency manifest (requirements.txt/pyproject.toml/package.json) is installed
    first, best-effort, if one is present (see install_dependencies). A failed install is
    a real host-observed test failure — not "not executed" — so it still blocks
    completion via the same test-evidence-authority path as a failing test_command. A
    detected Python manifest also runs `command` itself with the per-project venv's
    Scripts/bin directory on PATH, so the configured command does not need to hardcode
    that venv's absolute interpreter path.
    """
    cwd = cwd or _implementation_workspace(bridge, project_id, task_id)
    if command is None:
        command, selection = automatic_test_command(cwd)
    from ..core.task_checks import scoped_root

    settings = bridge.work_settings(project_id, task_id=task_id)
    module = scoped_root(cwd, command)
    setup_root = module or cwd
    runtime = settings.get("runtime")
    if module:
        selection = {"mode": "module", "path": str(module.relative_to(Path(cwd).resolve()))}
        if runtime and runtime["language"] != "python":
            runtime = None
    selected = None
    if runtime:
        if runtime["language"] != "python" and not settings.get("test_command"):
            return record_test_evidence(bridge, project_id, task_id, {
                "passed": False, "executed_by_host": False, "runtime": runtime, "runtime_blocked": True,
                "reason": "Configure a test command for the selected language before running tests",
            })
        try:
            selected = require_runtime(runtime)
        except BridgeError as exc:
            return record_test_evidence(bridge, project_id, task_id, {
                "passed": False, "executed_by_host": False, "runtime": runtime,
                "runtime_blocked": True, "reason": str(exc),
            })
    try:
        environment_id = bridge.task_environment_id(project_id, task_id)
        dependencies = (
            install_dependencies(setup_root, home=bridge.home, project_id=environment_id, runtime=runtime)
            if runtime else install_dependencies(setup_root, home=bridge.home, project_id=environment_id)
        )
    except (BridgeError, OSError, subprocess.TimeoutExpired) as exc:
        return record_test_evidence(bridge, project_id, task_id, {
            "passed": False, "executed_by_host": False, "runtime": runtime,
            "runtime_blocked": bool(runtime),
            "reason": redact(str(exc)),
        })
    snapshot = None
    first = None                        # the failed tests run on their own first, when they were
    if dependencies["detected"] and dependencies["installed"] is False:
        result = {"passed": False, "reason": dependencies["reason"]}
    else:
        scripts_dir = dependencies.get("venv_scripts_dir")
        env = _venv_environment(scripts_dir) if scripts_dir else runtime_environment(selected) if selected else None
        if scripts_dir:
            command = _resolve_against_venv(command, scripts_dir)
            python = str(venv_python_path(Path(scripts_dir).parent))
            if command[0] == "pytest" or Path(command[0]) == Path(scripts_dir) / (
                "pytest.exe" if os.name == "nt" else "pytest"
            ):
                command = [python, "-m", "pytest", *command[1:]]
            if command[:3] == [python, "-m", "pytest"]:
                try:
                    dependencies["pytest"] = _prepare_pytest(python, setup_root, env)
                except (BridgeError, OSError, subprocess.TimeoutExpired) as exc:
                    return record_test_evidence(bridge, project_id, task_id, {
                        "passed": False, "executed_by_host": False, "runtime_blocked": True,
                        "reason": "Could not prepare pytest in the project environment. Tests did not start.",
                        "stderr": redact(str(exc))[:1500], "dependencies": dependencies | {"pytest": "blocked"},
                        "command": command, "runtime": selected, "selection": selection,
                    })
        elif selected:
            command = resolve_runtime_command(command, selected, env)
        limit = test_time_limit(bridge, project_id)
        if not selection and (phase_suite or candidate):
            snapshot = _suite_snapshot(command, cwd, env, limit)
            if candidate and snapshot:
                reused = _reuse_suite(candidate, snapshot, command, identity,
                                      bridge.repository_path(project_id, "task", task_id), selected, dependencies)
                if reused:
                    return record_test_evidence(bridge, project_id, task_id, reused)
        # After a failure, the tests that failed are run on their own first: still failing, that is the answer at
        # once, without waiting for the whole suite. Passing, the whole suite still runs, since a fix can break
        # something else, and only a whole passing run lets the work go on.
        names = [] if selection else failed_test_names(bridge._latest_test_result(project_id, task_id))
        narrowed = narrowed_command(command, names, cwd)
        if narrowed:
            try:
                _observed_test(narrowed, cwd, limit, env)
                first = {"tests": names, "passed": True}
            except AgentProcessError as exc:
                first = {"tests": names, "passed": False}
                result = {"passed": False, "returncode": exc.returncode, "stdout": exc.stdout, "stderr": exc.stderr}
                command = narrowed
            except AgentTimeout as exc:
                first = {"tests": names, "passed": False}
                result = _stopped_result(exc, limit)
                command = narrowed
            except AgentCancelled:
                result = {"passed": False, "interrupted": True, "error": "Host test stopped by request"}
                first = {"tests": names, "passed": False}
                command = narrowed
            except (BridgeError, OSError):
                first = None            # could not be run on their own: the whole suite decides
        # The last run was stopped at its time limit with no failure: carry on with the packages it had not done,
        # instead of starting the whole suite again. Together the two runs cover it, on the same files.
        prior = None if selection or first else bridge._latest_test_result(project_id, task_id)
        resumed = unfinished_command(command, prior, cwd, env) if prior and prior.get("timed_out") else None
        try:
            if first and not first["passed"]:
                raise _AlreadyDecided
            stdout, stderr = _observed_test(resumed[0] if resumed else command, cwd, limit, env)
            result = {"passed": True, "stdout": redact(stdout), "stderr": stderr}
            if resumed:
                result["resumed"] = {"already_passed": resumed[1], "run_now": resumed[0]}
        except _AlreadyDecided:
            pass
        except AgentCancelled:
            result = {"passed": False, "interrupted": True, "error": "Host test stopped by request"}
        except AgentTimeout as exc:
            # Stopped at the time limit. A failure it had already printed is a failure; otherwise nothing is known
            # to fail, so this is not a failing test.
            result = _stopped_result(exc, limit)
            if resumed and result.get("timed_out"):
                result["finished_packages"] = [*prior.get("finished_packages", []), *result["finished_packages"]]
            if resumed:
                command = resumed[0]
        except AgentProcessError as exc:
            if resumed:
                command = resumed[0]     # what failed is the part that was run now
            if exc.returncode == _PYTEST_NO_TESTS_COLLECTED and _looks_like_pytest(command):
                # A brand-new project with no tests yet is not a test *failure* — pytest
                # itself distinguishes this (exit 5) from an actual failure (exit 1).
                # Defaulting to pytest automatically (no explicit test_command) must not
                # punish a project for not having written tests yet.
                result = {
                    "passed": True,
                    "no_tests_collected": True,
                    "stdout": redact(exc.stdout),
                    "stderr": exc.stderr,
                }
            else:
                result = {
                    "passed": False,
                    "returncode": exc.returncode,
                    "stdout": exc.stdout,
                    "stderr": exc.stderr,
                }
        except (BridgeError, OSError) as exc:
            result = {"passed": False, "error": redact(str(exc))}
    if any("[... test output omitted ...]" in (result.get(k) or "") for k in ("stdout", "stderr")):
        result["truncated"] = True
    if result.get("returncode") and (duration := go_timeout(command, result.get("stdout"), result.get("stderr"))):
        result.update(timed_out=True, runner_timeout=duration,
                      error=f"Go stopped the test package after {duration}. Verification is incomplete.")
    result |= {
        "executed_by_host": True,
        "identity": identity,
        "git_revision": revision(cwd),
        "working_directory": bridge.repository_path(project_id, "task", task_id),
        # The actual argv executed (post venv-resolution, if any), not just the
        # operator-configured nominal command — evidence should describe reality.
        "command": command,
        "dependencies": dependencies,
        "runtime": selected,
        **({"selection": selection} if selection else {}),
        **({"failed_tests_first": first} if first else {}),
    }
    live = LIVE_OUTPUT.get()
    if getattr(live, "observed_argv", None):
        result.update(executed_argv=live.observed_argv, cached_packages=live.cached)
    if (phase_suite and snapshot and result.get("passed") and not result.get("no_tests_collected")
            and snapshot == _suite_snapshot(command, cwd, env, limit)):
        result["suite_context"] = snapshot[2]
    if missing_pytest(result):
        result.update(runtime_blocked=True, executed_by_host=False, reason="pytest is missing. Tests did not start.")
    return record_test_evidence(bridge, project_id, task_id, result)


def run_tests_local(bridge, project_id, task_id):
    # Imported here, not at module level: tests monkeypatch confirm_local by string path
    # (ccc_mcp.core.approval.confirm_local), which only reaches callers that re-resolve
    # the name at call time. A module-level `from` import freezes this module's own
    # `confirm_local` binding at whatever moment this module first gets imported — which,
    # depending on test collection order, can happen before any monkeypatch is active.
    # Every other local-approval call site in this codebase (core/tasks.py) already
    # follows this same local-import pattern for the identical reason.
    from ..core.approval import confirm_local
    from ..core.host_test_run import outcome_of

    bridge.approved_plan(project_id, task_id)
    cwd = _implementation_workspace(bridge, project_id, task_id)
    command = bridge.work_settings(project_id, task_id=task_id).get("test_command")
    selection = None
    if command is None:
        command, selection = automatic_test_command(cwd)
    identity = confirm_local(
        f"在 {cwd} 執行 {' '.join(command)}\n測試會執行儲存庫程式碼，請先審閱測試內容。",
        task_id,
    )
    # The same exclusion as the automatic run: one host test per task, whichever entry point
    # started it. Unlike the automatic run this never refused a paused task, and still does not.
    with bridge.host_test_session(project_id, task_id, enforce_runnable=False) as outcome:
        # Serialize with agent activity for this task using the project lock.
        with bridge.lock(project_id):
            live = bridge.store.one(
                "SELECT 1 FROM agent_executions WHERE project_id=? AND task_id=? "
                "AND status IN ('QUEUED','RUNNING')",
                (project_id, task_id),
            )
            if live:
                raise BridgeError("Wait for the active agent before running tests")
            result = execute_test_command(
                bridge, project_id, task_id, command, identity, cwd, selection
            )
        outcome[0] = outcome_of(result)
        return result
