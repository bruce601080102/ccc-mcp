"""Skills a person can find and install from the console: a search of the public skills.sh directory, and a
short list kept here.

Each is installed where Claude Code and Codex look for global skills, the same places
`npx skills add <repo> --skill <name> -a <tool> -g -y` uses. With Node 22.20 or later that command is what runs.
Older Node cannot run it, so ccc-mcp fetches the skill folder from GitHub with git and copies it itself.
A skill that needs Python packages gets its own environment under ccc-mcp's home; nothing else on the computer
is changed. Only the console installs (never an AI tool): from a listed entry, or from a GitHub repository and
skill name the person picked. Nothing else of a request ever becomes part of a command."""

import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.net import tls_context

CATALOG = {
    "ppt-master": {
        "name": "PPT Master",
        "repo": "hugohe3/ppt-master",
        "skill": "ppt-master",
        "folder": "skills/ppt-master",          # where the skill lives inside the repository
        "summary": "Makes editable PowerPoint decks from a document or a topic.",
        "license": "MIT (one of its Python packages, PyMuPDF, is AGPL-3.0)",
        "python": ((3, 10), (3, 14)),
        "requirements": "requirements.txt",     # inside the skill folder
    },
}
# tool id (as `npx skills -a` names it) -> (what people call it, where its global skills live under the user folder)
TOOLS = {
    "claude-code": ("Claude Code", Path(".claude") / "skills"),
    "codex": ("Codex", Path(".agents") / "skills"),
    "gemini": ("Gemini CLI", Path(".gemini") / "skills"),
}
NPX_NODE = (22, 20)
_MARK = "<!-- ccc-mcp: python environment -->"
INSTALL_TIMEOUT = 900
SEARCH_URL = "https://skills.sh/api/search"          # what `npx skills find` asks
SEARCH_LIMIT = 10
MAX_SKILL_BYTES = 300 * 1024 * 1024
_REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9_.-]{1,100}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
_PAGE = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+){1,3}")


def _valid_repo(repo):
    return isinstance(repo, str) and bool(_REPO.fullmatch(repo)) and not repo.split("/")[1].startswith(".")


def entry(skill_id, repo=None):
    """What to install: a listed skill, or the skill of that name in the GitHub repository the person picked."""
    if not isinstance(skill_id, str) or not _NAME.fullmatch(skill_id):
        raise BridgeError("That is not a skill name")
    listed = CATALOG.get(skill_id)
    if listed and repo in (None, listed["repo"]):
        return listed
    if repo is None:
        raise BridgeError("That is not one of the built-in skills")
    if not _valid_repo(repo):
        raise BridgeError("The source must be a GitHub repository written as owner/name")
    # `folder` is found in the repository; its Python packages are installed only when the person asks.
    return {"name": skill_id, "repo": repo, "skill": skill_id, "folder": None, "summary": "", "license": "",
            "python": ((3, 9), (3, 14)), "requirements": "requirements.txt", "optional": True}


def target(tool, skill_id):
    if not _NAME.fullmatch(skill_id):
        raise BridgeError("That is not a skill name")
    return Path.home() / TOOLS[tool][1] / skill_id


def _records(home):
    try:
        saved = json.loads((Path(home) / "skill-installs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _save_records(home, records):
    path = Path(home) / "skill-installs.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records), encoding="utf-8")


def _installed(skill_id):
    return {tool: (target(tool, skill_id) / "SKILL.md").is_file() for tool in TOOLS}


def _why(exc, raw, answered_by):
    """What went wrong with the search, in words that say what to check: the name of an error type says nothing."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"it answered with error {exc.code}"
    if isinstance(exc, urllib.error.URLError) or isinstance(exc, OSError):
        return "no connection could be made"
    page = bytes(raw or b"").lstrip()[:1] == b"<"
    elsewhere = f" from {answered_by}" if answered_by and answered_by != urllib.parse.urlparse(SEARCH_URL).hostname else ""
    if page or elsewhere:
        return f"it answered with a web page{elsewhere}, not search results"
    return "it answered with something that is not search results"


def search(query, fetch=None):
    """Ask the public skills.sh directory. Only the words typed are sent. Results whose source is not a GitHub
    repository or whose name cannot be a folder are left out, since they could not be installed here."""
    words = " ".join(str(query or "").split())[:100]
    if len(words) < 2:
        raise BridgeError("Type at least two characters to search")
    url = f"{SEARCH_URL}?{urllib.parse.urlencode({'q': words})}"
    raw, answered_by = b"", urllib.parse.urlparse(url).hostname
    try:
        if fetch is None:
            request = urllib.request.Request(url, headers={"User-Agent": "MemoWagon"})
            with urllib.request.urlopen(request, timeout=15, context=tls_context()) as response:
                raw = response.read(2_000_000)
                answered_by = urllib.parse.urlparse(response.geturl()).hostname      # a sign-in page elsewhere
        else:
            raw = fetch(url)
        listed = json.loads(raw)["skills"]
        assert isinstance(listed, list)
    except Exception as exc:
        raise BridgeError(f"The skills directory (skills.sh) could not be searched: {_why(exc, raw, answered_by)}") from None
    found, seen = [], set()
    for item in listed:
        if not isinstance(item, dict):
            continue
        repo, name = item.get("source"), item.get("skillId") or item.get("name")
        if not _valid_repo(repo) or not isinstance(name, str) or not _NAME.fullmatch(name) or (repo, name) in seen:
            continue
        seen.add((repo, name))
        page = item.get("id")
        installs = item.get("installs")
        found.append({"name": name, "repo": repo, "installs": installs if isinstance(installs, int) else 0,
                      "page": f"https://skills.sh/{page}" if isinstance(page, str) and _PAGE.fullmatch(page) else "",
                      "installed": _installed(name)})
        if len(found) >= SEARCH_LIMIT:
            break
    return {"query": words, "results": found}


def env_dir(home, skill_id):
    return Path(home) / "skill-env" / skill_id


def env_python(home, skill_id):
    return env_dir(home, skill_id) / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")


def _output(argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL,
                              check=False).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def node_version():
    node = shutil.which("node")
    found = re.match(r"v?(\d+)\.(\d+)", _output([node, "--version"])) if node else None
    return (int(found[1]), int(found[2])) if found else None


def install_method():
    """"npx" when this computer can run the skills installer, else "download"."""
    version = node_version()
    return "npx" if version and version >= NPX_NODE and shutil.which("npx") else "download"


def find_python(bounds):
    """A Python the skill supports, to build its own environment with: ccc-mcp's own if it fits, else one on PATH."""
    low, high = bounds
    if low <= sys.version_info[:2] <= high:
        return sys.executable
    for minor in range(high[1], low[1] - 1, -1):
        found = shutil.which(f"python{low[0]}.{minor}")
        if found:
            return found
    return None


def short(path):
    """A path as a person writes it: the user folder as ~."""
    text, user = str(path), str(Path.home())
    return "~" + text[len(user):] if text.startswith(user + os.sep) else text


def plan(home, skill_id, tools, method=None, repo=None):
    """What an install would do, in the words of the commands, for the person to read before saying yes."""
    item, method = entry(skill_id, repo), method or install_method()
    steps = []
    for tool in tools:
        if method == "npx":
            steps.append(f"npx -y skills add {item['repo']} --skill {item['skill']} -a {tool} -g -y")
        else:
            inside = f" ({item['folder']})" if item["folder"] else ""
            steps.append(f"github.com/{item['repo']}{inside} → {short(target(tool, skill_id))}")
    if item.get("requirements"):
        steps.append(f"pip install -r {item['requirements']} → {short(env_dir(home, skill_id))}")
    return steps


def status(home):
    method, version = install_method(), node_version()
    found = []
    installed_here = _records(home)     # what was installed from the page; the rest was already on the computer
    # the listed skills, then those installed from a search
    others = {skill_id: entry(skill_id, record.get("repo")) for skill_id, record in _records(home).items()
              if skill_id not in CATALOG and isinstance(record, dict) and _NAME.fullmatch(skill_id)
              and _valid_repo(record.get("repo")) and any(_installed(skill_id).values())}
    for skill_id, item in {**CATALOG, **others}.items():
        installed = _installed(skill_id)
        found.append({
            "id": skill_id, "listed": skill_id in CATALOG, "from_market": skill_id in installed_here and any(installed.values()), "name": item["name"], "repo": item["repo"], "summary": item["summary"],
            "license": item["license"], "method": method, "installed": installed,
            "paths": {tool: str(target(tool, skill_id)) for tool in TOOLS},
            "python": str(env_python(home, skill_id)) if env_python(home, skill_id).is_file() else None,
            "needs_python": bool(item.get("requirements")) and not item.get("optional"),
            "plan": {tool: plan(home, skill_id, [tool], method, item["repo"])[0] for tool in TOOLS},
            "env_dir": short(env_dir(home, skill_id)),
        })
    return {"skills": found, "node": ".".join(map(str, version)) if version else None,
            "needed_node": ".".join(map(str, NPX_NODE)), "method": method,
            "tools": {tool: name for tool, (name, _) in TOOLS.items()}}


def _run(argv, log, cwd=None, env=None):
    log(f"$ {' '.join(str(part) for part in argv)}")
    process = subprocess.Popen([str(part) for part in argv], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    timer = threading.Timer(INSTALL_TIMEOUT, process.kill)
    timer.start()
    try:
        for line in process.stdout:
            log(line.rstrip()[:400])
        code = process.wait()
    finally:
        timer.cancel()
    if code:
        raise BridgeError(f"{Path(str(argv[0])).name} failed (exit {code}); the lines above say why")


def _quiet_env():
    # The installer's usage reporting is off, and git never stops to ask for a password.
    return {**os.environ, "DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1", "GIT_TERMINAL_PROMPT": "0"}


def _set_aside(home, folder):
    """Move an existing copy out of the way instead of deleting it."""
    backup = Path(home) / "skill-backups" / f"{folder.name}-{folder.parent.parent.name.lstrip('.')}-{int(time.time() * 1000)}"
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(folder), str(backup))
    return backup


def _find_folder(git, repo, skill):
    """Where in the repository the skill of that name is: a folder called so, or one whose SKILL.md says so."""
    listed = _output([git, "-C", str(repo), "ls-tree", "-r", "--name-only", "HEAD"]).splitlines()
    marks = [path for path in listed if path == "SKILL.md" or path.endswith("/SKILL.md")]
    named = [path for path in marks if Path(path).parent.name.lower() == skill.lower()]
    if not named:
        for path in marks[:200]:
            said = re.search(r"^name:\s*[\"']?([^\"'\r\n]+)", _output([git, "-C", str(repo), "show", f"HEAD:{path}"])[:4000], re.M)
            if said and said[1].strip().lower() == skill.lower():
                named = [path]
                break
    if not named:
        raise BridgeError(f"The repository has no skill called {skill}")
    return Path(min(named, key=len)).parent.as_posix()


def _fetch(item, work, log, source_url=None):
    """The skill folder of the repository, fetched without the rest of it."""
    repo = work / "repo"
    url = source_url or f"https://github.com/{item['repo']}.git"
    git = shutil.which("git")
    if not git:
        raise BridgeError("git is needed to fetch the skill and was not found")
    _run([git, "clone", "--depth", "1", "--filter=blob:none", "--sparse", url, repo], log, env=_quiet_env())
    inside = item["folder"] or _find_folder(git, repo, item["skill"])
    if inside == ".":
        _run([git, "-C", repo, "sparse-checkout", "disable"], log, env=_quiet_env())
    else:
        _run([git, "-C", repo, "sparse-checkout", "set", inside], log, env=_quiet_env())
    folder = repo if inside == "." else repo / inside
    if not (folder / "SKILL.md").is_file():
        raise BridgeError(f"The repository has no {inside}/SKILL.md")
    # A link could point anywhere on this computer and would be copied as that file's content.
    inside_files = [path for path in folder.rglob("*") if ".git" not in path.relative_to(folder).parts]
    if folder.is_symlink() or any(path.is_symlink() for path in inside_files):
        raise BridgeError("The skill contains symbolic links, so it was not installed")
    if sum(path.stat().st_size for path in inside_files if path.is_file()) > MAX_SKILL_BYTES:
        raise BridgeError("The skill is larger than 300 MB, so it was not installed")
    return folder


def _install_packages(home, skill_id, folder, log, item=None):
    item = item or entry(skill_id)
    requirements = folder / item["requirements"]
    if not requirements.is_file():
        raise BridgeError(f"{item['requirements']} was not found in the installed skill")
    python = find_python(item["python"])
    if not python:
        low, high = item["python"]
        raise BridgeError(f"Python {low[0]}.{low[1]} to {high[0]}.{high[1]} is needed and was not found")
    if not env_python(home, skill_id).is_file():
        _run([python, "-m", "venv", env_dir(home, skill_id)], log)
    _run([env_python(home, skill_id), "-m", "pip", "install", "--disable-pip-version-check", "-r", requirements], log)


def _note_python(folder, python):
    """Say in the installed SKILL.md which Python has the packages, so any AI that reads it uses that one."""
    path = folder / "SKILL.md"
    text = path.read_text(encoding="utf-8").split(_MARK)[0].rstrip("\n")
    path.write_text(f"{text}\n\n{_MARK}\n## Python environment (added by MemoWagon)\n\nThe Python packages this skill "
                    f"needs are installed in their own environment. Run this skill's Python scripts with "
                    f"`{python}` instead of `python3`.\n", encoding="utf-8")


def install(home, skill_id, tools, replace=False, log=print, source_url=None, repo=None, packages=None):
    """Install one skill for the chosen tools. Returns where it went and whether its packages are ready.
    `packages`: install its Python requirements; left out, yes for a listed skill and no for a searched one."""
    item = entry(skill_id, repo)
    tools = list(dict.fromkeys(tools or []))
    if not tools or any(tool not in TOOLS for tool in tools):
        raise BridgeError("Choose Claude Code, Codex or both")
    existing = [tool for tool in tools if target(tool, skill_id).exists()]
    if existing and not replace:
        raise BridgeError(f"Already installed for {', '.join(TOOLS[t][0] for t in existing)}. Choose reinstall to replace it.")
    method = install_method()
    log(f"method: {method}")
    if method == "npx":
        for tool in tools:
            _run([shutil.which("npx"), "-y", "skills", "add", item["repo"], "--skill", item["skill"], "-a", tool, "-g", "-y"],
                 log, env=_quiet_env())
            if not (target(tool, skill_id) / "SKILL.md").is_file():
                raise BridgeError(f"The installer finished but {target(tool, skill_id)} has no SKILL.md")
    else:
        with tempfile.TemporaryDirectory(prefix="ccc-skill-") as work:
            source = _fetch(item, Path(work), log, source_url)
            for tool in tools:
                folder = target(tool, skill_id)
                folder.parent.mkdir(parents=True, exist_ok=True)
                staged = folder.parent / f".{folder.name}.ccc-new"
                shutil.rmtree(staged, ignore_errors=True)
                shutil.copytree(source, staged, ignore=shutil.ignore_patterns(".git"))
                if folder.exists() or folder.is_symlink():
                    log(f"old copy kept in {_set_aside(home, folder)}")
                os.replace(staged, folder)
                log(f"copied to {folder}")
    result = {"id": skill_id, "method": method, "paths": [str(target(tool, skill_id)) for tool in tools],
              "packages": None, "packages_error": None}
    wanted = packages if packages is not None else not item.get("optional")
    has_requirements = bool(item.get("requirements")) and (target(tools[0], skill_id) / item["requirements"]).is_file()
    if item.get("optional") and has_requirements and not wanted:
        result["packages_skipped"] = True
        log(f"{item['requirements']} was found; its Python packages were not installed (not asked for)")
    if wanted and (has_requirements or not item.get("optional")):
        try:
            _install_packages(home, skill_id, target(tools[0], skill_id), log, item)
        except (BridgeError, OSError) as exc:
            # The skill is in place; only its packages are missing, and that is said as such.
            result.update(packages=False, packages_error=str(exc))
            log(f"packages not installed: {exc}")
        else:
            result["packages"] = True
            # The installer may link one tool's folder to another's: write each real copy once.
            for folder in {target(tool, skill_id).resolve() for tool in TOOLS
                           if (target(tool, skill_id) / "SKILL.md").is_file()}:
                _note_python(folder, env_python(home, skill_id))
    saved = _records(home)
    saved[skill_id] = {"repo": item["repo"], "method": method, "tools": tools, "installed_at": int(time.time())}
    _save_records(home, saved)
    return result


def remove(home, skill_id, tools):
    """Take a skill installed here (or a listed one) out of the chosen tools. The folders are kept in ccc-mcp's
    backups, not deleted. A skill MemoWagon did not install is left alone."""
    if skill_id not in CATALOG and skill_id not in _records(home):
        raise BridgeError("MemoWagon did not install that skill")
    tools = [tool for tool in (tools or []) if tool in TOOLS]
    if not tools:
        raise BridgeError("Choose Claude Code, Codex or both")
    moved = []
    for tool in tools:
        folder = target(tool, skill_id)
        if folder.is_symlink():
            folder.unlink()
            moved.append(str(folder))
        elif folder.exists():
            moved.append(str(_set_aside(home, folder)))
    if not any((target(tool, skill_id)).exists() for tool in TOOLS):
        shutil.rmtree(env_dir(home, skill_id), ignore_errors=True)
    return {"id": skill_id, "removed": bool(moved), "kept_in": moved}


class InstallJob:
    """One install at a time, in a thread, so the page can show what is happening."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = "idle"             # idle | running | done | failed
        self.skill = None
        self.error = None
        self.result = None
        self.log = collections.deque(maxlen=200)

    def view(self):
        return {"state": self.state, "skill": self.skill, "error": self.error, "result": self.result,
                "log": list(self.log)}

    def start(self, home, skill_id, tools, replace=False, repo=None, packages=None):
        entry(skill_id, repo)
        return self.run(skill_id, lambda log: install(home, skill_id, tools, replace, log, repo=repo, packages=packages))

    def run(self, label, task):
        """`task(log)` in a thread; only one such job at a time."""
        with self.lock:
            if self.state == "running":
                raise BridgeError("Another skill is being installed. Wait for it to finish.")
            self.state, self.skill, self.error, self.result = "running", label, None, None
            self.log.clear()

        def work():
            try:
                self.result = task(self.log.append)
                self.state = "done"
            except Exception as exc:                   # shown on the page, never lost in a thread
                self.error = str(exc)
                self.log.append(str(exc))
                self.state = "failed"

        self.thread = threading.Thread(target=work, daemon=True, name="ccc-skill-install")
        self.thread.start()
        return self.view()
