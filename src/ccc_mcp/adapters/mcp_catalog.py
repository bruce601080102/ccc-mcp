"""Search the official MCP registry and turn a result into a local command ccc-mcp can verify and install.

Only what ccc-mcp can actually run is offered: a stdio server published to npm (run with npx) or PyPI (run with uvx,
or from an environment of its own under the ccc-mcp home). The server is looked up again here by its registry name, so
the command never comes from the browser. Anyone can publish to the registry: nothing here vouches for a server."""

import json
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from ..infra.errors import BridgeError
from ..infra.net import tls_context
from ..infra.security import redact

URL = "https://registry.modelcontextprotocol.io/v0/servers"
PAGE, PAGES = 100, 2          # the registry matches names only and does not rank: look at enough of them to sort
STARS_URL = "https://api.github.com/search/repositories"
STARS_BATCH, STARS_REQUESTS = 40, 3          # GitHub allows ten of these a minute without signing in
_STAR_CACHE = {}              # "owner/repo" (lower case) -> (stars, when asked)
_GITHUB = re.compile(r"https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:[/#?].*)?")
_IDENTIFIER = {"npm": re.compile(r"(@[a-z0-9][a-z0-9_.-]*/)?[a-z0-9][a-z0-9_.-]*"),
               "pypi": re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")}
_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,60}")
_ARGUMENT = re.compile(r"-{0,2}[A-Za-z0-9][A-Za-z0-9_-]{0,60}")
INSTALL_TIMEOUT = 600


def _get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "mcp-client"})
    with urllib.request.urlopen(request, timeout=30, context=tls_context()) as response:
        return json.loads(response.read(8_000_000))


def _fetch(query):
    found, cursor = [], None
    try:
        for _ in range(PAGES):
            asked = {"search": query, "limit": PAGE, "version": "latest", **({"cursor": cursor} if cursor else {})}
            answer = _get(f"{URL}?{urllib.parse.urlencode(asked)}")
            found += answer.get("servers") or []
            cursor = (answer.get("metadata") or {}).get("nextCursor")
            if not cursor:
                break
    except (OSError, ValueError) as exc:
        raise BridgeError(f"The MCP registry could not be searched: {redact(str(exc))[:200]}") from None
    return {"servers": found}


def _fetch_stars(repos):
    """{"owner/repo": stars} from GitHub, several per request. What cannot be asked is simply left out."""
    now = time.time()
    known = {repo: _STAR_CACHE[repo][0] for repo in repos if repo in _STAR_CACHE and now - _STAR_CACHE[repo][1] < 3600}
    missing = [repo for repo in dict.fromkeys(repos) if repo not in known]
    for start in range(0, min(len(missing), STARS_BATCH * STARS_REQUESTS), STARS_BATCH):
        words = " ".join(["fork:true", *[f"repo:{repo}" for repo in missing[start:start + STARS_BATCH]]])
        try:
            answer = _get(f"{STARS_URL}?{urllib.parse.urlencode({'q': words, 'per_page': 100})}")
        except (OSError, ValueError):
            break                                   # over the limit or offline: show what there is
        for item in answer.get("items") or []:
            name, stars = str(item.get("full_name") or "").lower(), item.get("stargazers_count")
            if isinstance(stars, int):
                known[name] = stars
                _STAR_CACHE[name] = (stars, now)
    return known


def _repo_of(url):
    match = _GITHUB.fullmatch(url or "")
    return f"{match[1]}/{match[2]}".lower() if match else ""


def _own_repo(registry_name, repo):
    """Whether the publisher's registry name belongs to the repository's owner. The registry proves who owns the
    name (io.github.<user>, or a domain), not the repository an entry points at, so only then are its stars its own."""
    space = registry_name.split("/")[0].lower().split(".")
    owner = repo.split("/")[0].replace("-", "")
    if space[:2] == ["io", "github"]:
        return len(space) == 3 and space[2].replace("-", "") == owner
    return len(space) > 1 and space[1].replace("-", "") == owner


def _short_name(registry_name):
    """The name ccc-mcp knows the server by: letters, digits, underscore or hyphen."""
    parts = registry_name.split("/")
    name = parts[-1]
    if name.lower() in ("mcp", "server", "mcp-server") and len(parts) > 1:
        name = f"{parts[0].split('.')[-1]}-{name}"
    return re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-_")[:60] or "server"


def _describe(server):
    """One result: what it is, and either how to run it or why ccc-mcp cannot."""
    name = str(server.get("name") or "")
    repo = str((server.get("repository") or {}).get("url") or "")
    found = {"registry_name": name, "name": _short_name(name),
             "description": str(server.get("description") or "")[:300],
             "repo": repo if repo.startswith("https://") else "", "ok": False, "why": "", "arguments": []}
    packages = [p for p in server.get("packages") or []
                if (p.get("transport") or {}).get("type") == "stdio" and p.get("registryType") in _IDENTIFIER]
    if not packages:
        found["why"] = "It is not a program that can be run on this computer from npm or PyPI."
        return found
    package = packages[0]
    kind, identifier = package["registryType"], str(package.get("identifier") or "")
    version = str(package.get("version") or server.get("version") or "")
    if not _IDENTIFIER[kind].fullmatch(identifier) or not _VERSION.fullmatch(version):
        found["why"] = "Its package name or version is not one that can be run safely."
        return found
    found.update(kind=kind, identifier=identifier, version=version)
    if any(item.get("isRequired") and not item.get("default") for item in package.get("environmentVariables") or []):
        found["why"] = "It needs a key or setting in environment variables, which ccc-mcp does not pass on yet."
        return found
    fixed = []
    for item in package.get("packageArguments") or []:
        flag = str(item.get("name") or "") if item.get("type") == "named" else ""
        if flag and not _ARGUMENT.fullmatch(flag):
            found["why"] = "It asks for an option ccc-mcp cannot write safely."
            return found
        if flag and not flag.startswith("-"):
            flag = f"--{flag}"
        value = item.get("value")
        if value and "{" not in str(value):
            fixed.append([flag, str(value)])
        elif item.get("isRequired") and not item.get("default"):
            found["arguments"].append({
                "flag": flag, "label": flag or str(item.get("valueHint") or item.get("description") or "value")[:60],
                "description": str(item.get("description") or "")[:200]})
    found.update(ok=True, fixed=fixed)
    return found


def _results(query, fetch):
    query = str(query or "").strip()
    if not 2 <= len(query) <= 100:
        raise BridgeError("Type at least two characters to search.")
    answer = (fetch or _fetch)(query)
    return [_describe(item.get("server", item)) for item in answer.get("servers") or [] if isinstance(item, dict)]


def search(query, fetch=None, stars=None):
    """Matching servers, what can be installed first and the most starred first among them. Stars that cannot be
    shown to be the publisher's own are listed with them but do not move a server up."""
    items = _results(query, fetch)
    repos = [_repo_of(item["repo"]) for item in items]
    counts = (stars or _fetch_stars)([repo for repo in repos if repo])
    for item, repo in zip(items, repos):
        item["stars"] = counts.get(repo)
        item["own_repo"] = bool(repo) and _own_repo(item["registry_name"], repo)
    return sorted(items, key=lambda i: (not i["ok"], -(i["stars"] or 0) if i["own_repo"] else 1, -(i["stars"] or 0)))


def find(registry_name, fetch=None):
    """The one server of that registry name, looked up again."""
    registry_name = str(registry_name or "")
    for item in _results(registry_name[-100:], fetch):
        if item["registry_name"] == registry_name:
            if not item["ok"]:
                raise BridgeError(item["why"])
            return item
    raise BridgeError("The selected MCP server is no longer available; search again")


def _own_environment(home, item):
    """A PyPI server without uvx: install it into an environment of its own and return its program."""
    folder = Path(home) / "mcp-env" / f"{item['name']}-{item['version']}"
    python = folder / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    steps = [] if python.is_file() else [[sys.executable, "-m", "venv", str(folder)]]
    steps.append([str(python), "-m", "pip", "install", "--disable-pip-version-check",
                  f"{item['identifier']}=={item['version']}"])
    for argv in steps:
        done = subprocess.run(argv, check=False, capture_output=True, text=True, timeout=INSTALL_TIMEOUT)
        if done.returncode:
            raise BridgeError(f"It could not be installed: {redact(done.stderr or done.stdout)[-600:]}")
    asked = ("import importlib.metadata as m,json,sys;"
             "print(json.dumps([e.name for e in m.distribution(sys.argv[1]).entry_points if e.group=='console_scripts']))")
    done = subprocess.run([str(python), "-c", asked, item["identifier"]], check=False, capture_output=True, text=True,
                          timeout=60)
    names = json.loads(done.stdout or "[]") if not done.returncode else []
    if not names:
        raise BridgeError("The package has no program to start")
    chosen = next((n for n in names if n == item["identifier"]), names[0])
    return str(python.parent / chosen)


def command_for(home, item, values=None):
    """(command, args) that start the server, installing its package first when that is needed."""
    values = list(values or [])
    if len(values) != len(item["arguments"]) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise BridgeError("Fill in every setting this server asks for")
    extra = []
    for flag, value in [*item["fixed"], *[[a["flag"], v.strip()] for a, v in zip(item["arguments"], values)]]:
        extra += [flag, value] if flag else [value]
    if item["kind"] == "npm":
        npx = shutil.which("npx")
        if not npx:
            raise BridgeError("Node.js (npx) is needed to run this server and was not found")
        return npx, ["-y", f"{item['identifier']}@{item['version']}", *extra]
    uvx = shutil.which("uvx")
    if uvx:
        return uvx, [f"{item['identifier']}=={item['version']}", *extra]
    return _own_environment(home, item), extra
