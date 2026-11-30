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

_DENIED = {".git", ".ccc-mcp", ".ssh", ".codex", ".claude", ".venv", "node_modules"}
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


def _has_manifest(root, names):
    for name in names:
        if "*" in name:
            if any(root.glob(name)):
                return True
        elif (root / name).exists():
            return True
    return False


class RuntimeAutoHub:
    def auto_configure_runtime(self, project_id, requirement, plan=None):
        """Detect the language a goal asks for and set the project's runtime to an installed copy.

        Returns a small record: `status` is one of configured, unchanged, undecided, not_found or
        failed, with a plain-language `reason`. It never raises, because a project that could not be
        configured automatically is still configurable by hand."""
        try:
            return self._auto_configure_runtime(project_id, requirement, plan)
        except (BridgeError, OSError) as exc:
            return {"status": "failed", "reason": str(exc)}

    def _auto_configure_runtime(self, project_id, requirement, plan):
        root = Path(self.project(project_id)["root"])
        plan_text = json.dumps(plan, ensure_ascii=False) if plan else ""
        own = f"{requirement or ''}\n{plan_text}"
        language, version, why = detect_language([own, *_referenced_documents(root, own)])
        if language is None:
            return {"status": "undecided", "reason": why}
        settings = self.get_project_settings(project_id)
        current = settings.get("runtime") or {}
        if current.get("language") == language:
            return {"status": "unchanged", "language": language, "reason": "already set for this language"}
        installed = discover_runtimes(language)
        if version:
            installed = [item for item in installed if version_matches(item["version"], version)] or installed
        name = RUNTIMES[language][0]
        if not installed:
            return {"status": "not_found", "language": language,
                    "reason": f"{name} is asked for ({why}) but no installed copy was found"}
        pick = installed[0]
        self.configure_runtime(project_id, {
            "language": language, "version": pick["short_version"], "executable": pick["executable"]})
        result = {"status": "configured", "language": language, "executable": pick["executable"],
                  "version": pick["version"], "evidence": why, "test_command": None,
                  "reason": f"{name} {pick['version']} was found at {pick['executable']}"}
        command, manifests = _TESTS.get(language, (None, ()))
        old = _TESTS.get(current.get("language"), (None, ()))[0]
        replaceable = not settings.get("test_command") or settings.get("test_command") == old
        if command and replaceable and _has_manifest(root, manifests):
            self.configure_test_command(project_id, command)
            result["test_command"] = command
        elif command and replaceable:
            result["test_command_note"] = f"No test command was set: the project has no {manifests[0]} yet"
        return result
