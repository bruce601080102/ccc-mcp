"""Set the project's runtime from what a goal asks for.

A goal's request, its plan, and the specification files it points at often say which programming
language the work is written in ("develop it in Go"). Without this the person has to notice that
the project's runtime still says something else, look the interpreter up and type it in. Here the
language is read from those words, an installed copy is looked for in the usual places (the same
read-only scan the console's picker uses) and the project is set up for it.

It only acts on a clear answer. When the words name two languages about equally, or no copy is
installed, nothing is changed and the reason is returned so the page can say it."""

import json
import re
from pathlib import Path

from ..adapters.runtime import RUNTIMES, discover_runtimes, version_matches
from ..infra.config import PROJECT_RECORDS
from ..infra.errors import BridgeError

# One name per language as people write it. Go is matched only as "Go" or "golang": the word
# "go" is ordinary English.
_NAMES = {
    "go": r"(?:(?-i:Go)|golang)",
    "python": r"python",
    "javascript": r"(?:javascript|node\.?js)",
    "typescript": r"typescript",
    "java": r"java(?!\s*script)",
    "csharp": r"(?:c#|csharp|\.net)",
    "rust": r"rust",
    "php": r"php",
    "ruby": r"ruby",
}

# Where the wording around the name is already a strong sign (below: the first and third cue), a
# lower-case "go" counts too.
_LOOSE_GO = r"(?:go|golang)"

# Wording that says "the work is written in this language" and not just "this language is mentioned".
_CUES = (
    r"(?:用|使用|以|採用|須使用|必須使用|需使用|改用|基於|透過)\s*{L}\s*(?:語言)?\s*(?:來|去)?\s*"
    r"(?:開發|實作|實現|實做|撰寫|編寫|寫|建置|建構)",
    r"{L}\s*(?:語言|專案|開發|實作)",
    r"(?:開發|實作|撰寫|程式|實作的)?語言\s*(?:為|是|使用|採用|:|：)?\s*{L}",
    r"(?:written|implemented|developed|built|coded|written)\s+(?:in|with|using)\s+{L}",
    r"\b(?:in|using)\s+{L}\b",
    r"language\s*(?:is|:|=)?\s*{L}",
)

# What `test` means in each language, and the file that shows there is something to test.
_TESTS = {
    "go": (["go", "test", "./..."], ("go.mod",)),
    "python": (["python", "-m", "pytest"], ("pyproject.toml", "pytest.ini", "setup.cfg", "setup.py", "tests")),
    "javascript": (["npm", "test"], ("package.json",)),
    "typescript": (["npm", "test"], ("package.json",)),
    "rust": (["cargo", "test"], ("Cargo.toml",)),
    "csharp": (["dotnet", "test"], ("*.sln", "*.csproj")),
}

_DENIED = {".git", *PROJECT_RECORDS, ".ssh", ".codex", ".claude", ".gemini", ".venv", "node_modules"}
_FILE_LIMIT = 5
_FILE_BYTES = 200_000
_DOC = re.compile(r"[\w./\-]+\.(?:md|markdown|txt)", re.IGNORECASE)


def detect_language(texts):
    """(language, version hint, evidence) or (None, None, reason) from the given texts.

    Returns the language only when one language has clearly more cues than any other."""
    joined = "\n".join(text for text in texts if text)
    scores = {}
    for language, name in _NAMES.items():
        hits = []
        for number, cue in enumerate(_CUES):
            word = _LOOSE_GO if language == "go" and number in (0, 2) else name
            pattern = re.compile(cue.replace("{L}", word), re.IGNORECASE)
            hits += [match.group(0).strip() for match in pattern.finditer(joined)]
        if hits:
            scores[language] = hits
    if not scores:
        return None, None, "no programming language is named"
    ranked = sorted(scores.items(), key=lambda item: -len(item[1]))
    top, others = ranked[0], ranked[1:]
    if others and len(top[1]) <= len(others[0][1]):
        names = ", ".join(language for language, _ in ranked[:3])
        return None, None, f"several languages are named about equally ({names})"
    language = top[0]
    version = re.search(_NAMES[language] + r"\s*v?(\d+(?:\.\d+){0,2})\b", joined, re.IGNORECASE)
    return language, version.group(1) if version else None, top[1][0][:120]


def _referenced_documents(root, text):
    """Contents of the text files the request or plan names, inside the project only."""
    found = []
    for name in dict.fromkeys(_DOC.findall(text or "")):
        if len(found) >= _FILE_LIMIT:
            break
        try:
            path = (root / name).resolve()
            path.relative_to(root.resolve())
            if any(part.lower() in _DENIED for part in path.relative_to(root.resolve()).parts):
                continue
            if path.is_file() and path.stat().st_size <= _FILE_BYTES:
                found.append(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
    return found


# The program a test command starts, and the language whose tools that is. A project whose test command is
# `go test` is a Go project whatever a goal's wording says about other languages (a goal about "FastAPI skills"
# in a Go repository is still tested with Go).
_COMMAND_LANGUAGE = {"go": "go", "cargo": "rust", "dotnet": "csharp", "npm": "javascript", "npx": "javascript",
                     "yarn": "javascript", "pnpm": "javascript", "node": "javascript", "python": "python",
                     "python3": "python", "pytest": "python"}


def language_of_command(command):
    if not command or not isinstance(command, list):
        return None
    return _COMMAND_LANGUAGE.get(Path(str(command[0])).name.lower().removesuffix(".exe"))


def _numbers(version):
    return tuple(int(part) for part in re.findall(r"\d+", version or "")[:3])


def go_minimum_version(root):
    """The Go version go.mod asks for ("go 1.20"), or None."""
    try:
        match = re.search(r"(?m)^\s*go\s+(\d+\.\d+(?:\.\d+)?)\s*$", (root / "go.mod").read_text(encoding="utf-8"))
    except OSError:
        return None
    return match.group(1) if match else None


def best_runtime(root, language, version=None):
    """(installed runtime or None, plain reason): the newest installed copy that the project can be built with. A Go
    project says the oldest Go it accepts in go.mod; an older one on the PATH fails on its very files."""
    installed = discover_runtimes(language)
    if version:
        installed = [item for item in installed if version_matches(item["version"], version)] or installed
    name = RUNTIMES[language][0]
    if not installed:
        return None, f"no installed copy of {name} was found"
    needed = go_minimum_version(root) if language == "go" else None
    if needed:
        fitting = [item for item in installed if _numbers(item["version"]) >= _numbers(needed)]
        if not fitting:
            return None, f"go.mod asks for Go {needed} or newer, but only Go {installed[0]['version']} was found on this computer"
        installed = fitting
    return installed[0], ""


def _js_has_test_script(root):
    """package.json says what `npm test` runs. npm's own placeholder ("no test specified") is not a test."""
    try:
        scripts = json.loads((root / "package.json").read_text(encoding="utf-8")).get("scripts") or {}
    except (OSError, ValueError, AttributeError):
        return False
    text = scripts.get("test") if isinstance(scripts, dict) else None
    return isinstance(text, str) and bool(text.strip()) and "no test specified" not in text


def _node_test_directory(root):
    """A bare tests/ directory can contain Node's own tests, without an npm script."""
    tests = root / "tests"
    if not tests.is_dir() or tests.is_symlink():
        return False
    from .output_checks import has_python_tests

    for path in tests.iterdir():
        if (not path.name.endswith((".test.js", ".test.cjs", ".test.mjs"))
                or path.is_symlink() or not path.is_file()):
            continue
        try:
            with path.open("rb") as source:
                header = source.read(8192)
        except OSError:
            continue
        if re.search(rb"""(?:from\s+|require\s*\(\s*|import\s*)['"]node:test['"]""", header):
            return not has_python_tests(root)
    return False


def test_command_from_files(root):
    """(language, command) the project's own files point to, or None. Prefer manifests,
    using a Node test import to disambiguate a bare tests/ directory."""
    for language in ("go", "rust", "csharp", "javascript", "python"):
        command, manifests = _TESTS[language]
        if not _has_manifest(root, manifests):
            continue
        if language == "javascript" and not _js_has_test_script(root):
            continue
        if (language == "python" and not _has_manifest(root, set(manifests) - {"tests"})
                and _node_test_directory(root)):
            return "javascript", ["node", "--test"]
        return language, list(command)
    return None


def _has_manifest(root, names):
    for name in names:
        if "*" in name:
            if any(root.glob(name)):
                return True
        elif (root / name).exists():
            return True
    return False


class RuntimeAutoHub:
    def auto_configure_test_command(self, project_id, requirement, plan=None, goal_id=None):
        """Fill in the project's test command when it has none, so nobody has to know it.

        The answer comes from the project's own files first (go.mod, Cargo.toml, package.json with a test
        script, pyproject.toml / tests/ ...), then from the runtime the project is set to, then from the
        language the goal asks for. It is a fixed table (not a model's guess) and the person can still
        change it. Returns `status` configured, unchanged or undecided, with a plain `reason`; it never
        raises, because a project that could not be filled in automatically is still configurable by hand."""
        try:
            return self._auto_test_command(project_id, requirement, plan, goal_id)
        except (BridgeError, OSError) as exc:
            return {"status": "failed", "reason": str(exc)}

    def pick_test_command(self, project_id, requirement, plan=None, goal_id=None):
        """(language, command, why) the project would be tested with, or None. Only reads."""
        settings = self.work_settings(project_id, goal_id=goal_id)
        root = self.goal_root(project_id, goal_id)
        from .output_checks import script_check

        if command := script_check(root, requirement or ""):
            return "python", command, "explicit local verification script"
        found = test_command_from_files(root)
        if found:
            return found[0], found[1], "found by the project's own files"
        language = (settings.get("runtime") or {}).get("language")
        why = "the project's language setting"
        if language not in _TESTS:
            plan_text = json.dumps(plan, ensure_ascii=False) if plan else ""
            own = f"{requirement or ''}\n{plan_text}"
            language, _version, _evidence = detect_language([own, *_referenced_documents(root, own)])
            why = "the language the goal asks for"
        if language not in _TESTS:
            return None
        return language, list(_TESTS[language][0]), why

    def _auto_test_command(self, project_id, requirement, plan, goal_id=None):
        settings = self.work_settings(project_id, goal_id=goal_id)
        if settings.get("test_command"):
            return {"status": "unchanged", "command": settings["test_command"], "reason": "already set"}
        picked = self.pick_test_command(project_id, requirement, plan, goal_id)
        if picked is None:
            return {"status": "undecided", "reason": "no programming language could be told from the project"}
        language, command, why = picked
        self.configure_test_command(project_id, command, goal_id=goal_id)
        return {"status": "configured", "language": language, "command": command, "reason": why}

    def auto_configure_runtime(self, project_id, requirement, plan=None, goal_id=None):
        """Detect the language a goal asks for and set the project's runtime to an installed copy.

        Returns a small record: `status` is one of configured, unchanged, undecided, not_found or
        failed, with a plain-language `reason`. It never raises, because a project that could not be
        configured automatically is still configurable by hand."""
        try:
            return self._auto_configure_runtime(project_id, requirement, plan, goal_id)
        except (BridgeError, OSError) as exc:
            return {"status": "failed", "reason": str(exc)}

    def _auto_configure_runtime(self, project_id, requirement, plan, goal_id=None):
        root = self.goal_root(project_id, goal_id)
        plan_text = json.dumps(plan, ensure_ascii=False) if plan else ""
        own = f"{requirement or ''}\n{plan_text}"
        language, version, why = detect_language([own, *_referenced_documents(root, own)])
        settings = self.work_settings(project_id, goal_id=goal_id)
        # What the project itself says beats the goal's wording: its test command, then the files it has.
        own_language = language_of_command(settings.get("test_command"))
        if own_language:
            reason = "the project's test command"
        else:
            own_language = (test_command_from_files(root) or (None,))[0]
            reason = "the project's own files"
        # Only to correct the goal's wording, never to invent a runtime: a project with none set is tested with what is on
        # the PATH (a Python project, say, with its own packages installed), and that stays so unless the words said otherwise.
        # A runtime already set to another language than the test command's is a mismatch whatever the words say.
        current_language = (settings.get("runtime") or {}).get("language")
        mismatch = bool(current_language) and own_language in RUNTIMES and own_language != current_language
        if own_language in RUNTIMES and own_language != language and (language is not None or mismatch):
            language, version, why = own_language, None, reason
        if language is None:
            return {"status": "undecided", "reason": why}
        current = settings.get("runtime") or {}
        if current.get("language") == language:
            return {"status": "unchanged", "language": language, "reason": "already set for this language"}
        pick, missing = best_runtime(root, language, version)
        name = RUNTIMES[language][0]
        if pick is None:
            return {"status": "not_found", "language": language,
                    "reason": missing if "go.mod" in missing else f"{name} is asked for ({why}) but {missing}"}
        self.configure_runtime(project_id, {
            "language": language, "version": pick["short_version"], "executable": pick["executable"]}, goal_id=goal_id)
        result = {"status": "configured", "language": language, "executable": pick["executable"],
                  "version": pick["version"], "evidence": why, "test_command": None,
                  "reason": f"{name} {pick['version']} was found at {pick['executable']}"}
        command, manifests = _TESTS.get(language, (None, ()))
        old = _TESTS.get(current.get("language"), (None, ()))[0]
        replaceable = not settings.get("test_command") or settings.get("test_command") == old
        if command and replaceable and _has_manifest(root, manifests):
            self.configure_test_command(project_id, command, goal_id=goal_id)
            result["test_command"] = command
        elif command and replaceable:
            result["test_command_note"] = f"No test command was set: the project has no {manifests[0]} yet"
        return result
