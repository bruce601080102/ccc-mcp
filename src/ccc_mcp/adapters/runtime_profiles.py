"""Operator-owned profiles, never copied into project snapshots."""
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import closing, contextmanager, nullcontext
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlsplit

from pydantic import BaseModel, ConfigDict, Field

from ..infra.errors import BridgeError

SDK = "1.0.35"
POLICIES = ("read", "write", "terminal", "network", "browser", "desktop", "install", "git", "mcp")


EDITOR_EFFORTS = ("low", "medium", "high", "xhigh")
LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def checked_headers(headers):
    if not isinstance(headers, dict) or len(headers) > 64:
        raise BridgeError("Check the request headers")
    for key, value in headers.items():
        if (not re.fullmatch(r"[A-Za-z0-9_-]+", key) or key.lower() in
                {"host", "transfer-encoding", "connection", "content-length", "proxy-authorization"}
                or not isinstance(value, str) or not re.fullmatch(r"[ -~]{0,8192}", value)):
            raise BridgeError("Check the request headers")
    return headers


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    provider: Literal["github", "vscode", "compatible", "openai", "anthropic", "azure"]
    url: str = ""
    model: str = Field(min_length=1, max_length=200)
    auth: Literal["none", "api_key", "bearer_token", "github"] = "none"
    context: int = Field(default=0, ge=0)
    max_input: int = Field(default=0, ge=0)
    efforts: list[str] = Field(default_factory=list)
    effort: str = ""
    has_headers: bool = False
    output: int = Field(default=0, ge=0)
    network: str = ""
    timeout: int = Field(default=180, ge=5, le=7200)
    enabled: bool = True


class Network(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    mode: Literal["system", "direct", "proxy"] = "system"
    proxy: str = ""
    http: str = ""
    https: str = ""
    username: str = ""
    bypass: str = ""
    allowed: str = ""
    blocked: str = ""
    ca: str = ""
    timeout: int = Field(default=15, ge=1, le=120)


def endpoint(value, proxy=False):
    try:
        url = urlsplit(value)
        if (url.scheme in ("http", "https") and url.hostname and not url.username and not url.password
                and not url.query and not url.fragment and not any(c in value for c in "\\ \r\n\t@")
                and (not proxy or url.path in ("", "/")) and url.port != 0):
            return url.hostname.lower()
    except ValueError:
        pass
    raise BridgeError("Use an HTTP(S) URL without credentials or query parameters")


def check_host(profile, url):
    host = endpoint(url)
    allowed, blocked = (set(s.lower().replace(",", " ").split()) for s in (profile.allowed, profile.blocked))
    if host in blocked or (allowed and host not in allowed):
        raise BridgeError("Endpoint blocked by network profile")


def bypassed(profile, address):
    host = urlsplit(address).hostname or ""
    for pattern in profile.bypass.lower().replace(",", " ").split():
        if pattern.startswith("*") and host.endswith(pattern[1:]):
            return True
        if host == pattern.strip("[]") or (pattern.startswith(".") and host.endswith(pattern)):
            return True
    return False


def child_env(profile, password=""):
    keys = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "PATHEXT"}
    if profile.mode == "system":
        keys.update({"HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE"})
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    if profile.mode == "direct":
        env["NO_PROXY"] = "*"
    if profile.mode == "proxy":
        for scheme, value in (("HTTP", profile.http), ("HTTPS", profile.https)):
            address = value or profile.proxy
            if address:
                endpoint(address, True)
                if profile.username:
                    credentials = quote(profile.username, safe="") + ":" + quote(password, safe="")
                    address = address.replace("://", f"://{credentials}@", 1)
                env[scheme + "_PROXY"] = address
        env["NO_PROXY"] = ",".join(profile.bypass.replace(",", " ").split())
    if profile.mode == "system" and profile.bypass:
        env["NO_PROXY"] = ",".join(profile.bypass.replace(",", " ").split())
    if profile.ca:
        if not Path(profile.ca).is_absolute() or not Path(profile.ca).is_file():
            raise BridgeError("CA file not found")
        env["NODE_EXTRA_CA_CERTS"] = profile.ca
        env["SSL_CERT_FILE"] = profile.ca
    return env


def installed_directory():
    version = f"py{sys.version_info.major}{sys.version_info.minor}-{SDK}"
    current = Path.home() / ".memowagon-runtime" / version
    previous = Path.home() / ".ccc-mcp-runtime" / version
    return previous if not current.exists() and previous.is_dir() else current


def install_sdk(profile, password, wheels=None):
    source = []
    if wheels:
        path = Path(wheels)
        if not path.is_absolute() or not path.is_dir():
            raise BridgeError("Select a local folder containing the SDK wheels")
        source = ["--no-index", "--no-cache-dir", "--find-links", str(path)]
    target = installed_directory()
    if target.exists():
        raise BridgeError("Managed SDK already installed. Check your Python environment.")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = child_env(profile, password)
    if profile.ca:
        env["PIP_CERT"] = profile.ca
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    with tempfile.TemporaryDirectory(dir=target.parent) as staging:
        result = subprocess.run(
            [sys.executable, "-I", "-m", "pip", "install", "--no-input", "--disable-pip-version-check",
             *source, "--only-binary=:all:", "--target", str(Path(staging) / "libs"),
             f"github-copilot-sdk=={SDK}", "keyring>=25,<27"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=staging,
            timeout=300, env=env, check=False)
        if result.returncode:
            raise BridgeError("Installation failed. Check pip, proxy, CA or use an offline wheel directory.")
        (Path(staging) / "libs").rename(target)
    return sdk_version()


def sdk_version():
    target = installed_directory()
    if target.is_dir() and str(target) not in sys.path:
        sys.path.append(str(target))
    try:
        return version("github-copilot-sdk")
    except PackageNotFoundError:
        return None


def _editor_key(model):
    return uuid.uuid5(uuid.NAMESPACE_URL, "memowagon:vscode:" + model).hex


class Profiles:
    def __init__(self, home):
        self.home = Path(home).resolve()
        self.path = self.home / "agent-profiles.sqlite3"
        self.service = "ccc-mcp-" + hashlib.sha256(str(self.home).encode()).hexdigest()[:20]

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY,kind TEXT,data TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS prefs(k TEXT PRIMARY KEY,v TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY,details TEXT,expires REAL,answer TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS startup_hooks(project TEXT PRIMARY KEY,data TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS startup_cache(project TEXT,scope TEXT,content TEXT,"
                       "created REAL,PRIMARY KEY(project,scope))")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def secret(self, key, value=None):
        try:
            sdk_version()
            import keyring
            backend = keyring.get_keyring()
            supported = {"keyring.backends.macOS", "keyring.backends.Windows",
                         "keyring.backends.SecretService", "keyring.backends.kwallet"}
            candidates = backend.backends if type(backend).__module__ == "keyring.backends.chainer" else [backend]
            backend = next(item for item in candidates if type(item).__module__ in supported)
            if value is None:
                return backend.get_password(self.service, key) or ""
            if value:
                backend.set_password(self.service, key, value)
            elif backend.get_password(self.service, key):
                backend.delete_password(self.service, key)
        except Exception:
            raise BridgeError("OS credential vault unavailable or locked") from None

    def cache_editor(self, models):
        catalog = {m["id"]: (m["label"], m.get("efforts", [])) for m in models}
        value = json.dumps(catalog, ensure_ascii=False)
        with self.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS editor_catalog(id INTEGER PRIMARY KEY, models TEXT)")
            db.execute("INSERT INTO editor_catalog VALUES(1,?) ON CONFLICT(id) DO UPDATE SET models=excluded.models "
                       "WHERE models != excluded.models", (value,))

    def state(self, *, editor_choices=False):
        with self.db() as db:
            prefs = dict(db.execute("SELECT k,v FROM prefs"))
            rows = [dict(id=r["id"], kind=r["kind"], **json.loads(r["data"])) for r in db.execute("SELECT * FROM profiles")]
            if editor_choices and db.execute("SELECT 1 FROM sqlite_master WHERE name='editor_catalog'").fetchone():
                catalog = json.loads(db.execute("SELECT models FROM editor_catalog WHERE id=1").fetchone()[0])
                saved = {p["model"] for p in rows if p.get("provider") == "vscode"}
                for p in rows:
                    if p.get("provider") == "vscode" and p["model"] in catalog:
                        label, efforts = catalog[p["model"]]
                        p.update(efforts=efforts, name=("VS Code · " + label)[:100])
                for model, (label, efforts) in catalog.items():
                    if model in saved:
                        continue
                    key = _editor_key(model)
                    # A pinned profile can have been edited to point to another model.
                    while any(row["id"] == key for row in rows):
                        key = _editor_key(key)
                    item = Model(provider="vscode", name=("VS Code · " + label)[:100], model=model, efforts=efforts)
                    rows.append(dict(id=key, kind="model", **item.model_dump()))
            db.execute("DELETE FROM approvals WHERE expires<?", (time.time(),))
            pending = [dict(r) for r in db.execute("SELECT id,details FROM approvals WHERE answer IS NULL")]
        return dict(profiles=rows, prefs=prefs, pending=pending, sdk=sdk_version(), supported=SDK)

    def save(self, kind, key, data, secret=None, default=None, headers=None, transaction=None, new_id=None):
        if kind not in ("model", "network"):
            raise BridgeError("Invalid profile")
        try:
            obj = (Model if kind == "model" else Network).model_validate(data)
        except ValueError:
            raise BridgeError("Check the required profile fields and numeric limits") from None
        if kind == "model":
            if not obj.enabled:
                default = False
            if (obj.provider == "github") != (obj.auth == "github"):
                raise BridgeError("Select the matching authentication type")
            if obj.provider == "vscode":
                if obj.url or secret or headers or obj.auth != "none" or obj.network or set(obj.efforts) - set(EDITOR_EFFORTS):
                    raise BridgeError("Choose a model from VS Code Copilot")
            elif obj.provider != "github":
                endpoint(obj.url)
            elif obj.url or secret:
                raise BridgeError("GitHub authentication uses the account panel")
            if set(obj.efforts) - set(LEVELS) or (obj.effort and obj.effort not in obj.efforts):
                raise BridgeError("Effort not supported by this provider")
            if obj.provider == "github" and headers:
                raise BridgeError("Check the request headers")
            if headers is not None:
                checked_headers(headers)
            if obj.context and max(obj.output, obj.max_input) > obj.context:
                raise BridgeError("Output exceeds context window")
        else:
            for url in (obj.proxy, obj.http, obj.https):
                if url:
                    endpoint(url, True)
            if obj.mode == "proxy" and not (obj.proxy or obj.http or obj.https):
                raise BridgeError("Enter a proxy URL")
            child_env(obj)
        with (nullcontext(transaction) if transaction is not None else self.db()) as db:
            old = db.execute("SELECT data FROM profiles WHERE id=? AND kind=?", (key, kind)).fetchone()
            if key and not old:
                raise BridgeError("Unknown profile")
            if not key and not new_id and kind == "model" and obj.provider == "vscode":
                # Pinning a discovered choice must preserve references from existing chats.
                candidate = _editor_key(obj.model)
                if not db.execute("SELECT 1 FROM profiles WHERE id=?", (candidate,)).fetchone():
                    new_id = candidate
            key = key or new_id or uuid.uuid4().hex
            if kind == "model" and obj.network and not db.execute(
                    "SELECT 1 FROM profiles WHERE id=? AND kind='network'", (obj.network,)).fetchone():
                raise BridgeError("Unknown network profile")
            needs = obj.auth in ("api_key", "bearer_token") if kind == "model" else bool(obj.username)
            previous = json.loads(old[0]) if old else {}
            changed = any(previous.get(k) != v for k, v in obj.model_dump().items()
                          if k in ("url", "provider", "auth", "proxy", "http", "https", "username"))
            if needs and (changed or not old) and not secret:
                raise BridgeError("Re-enter credentials for a new endpoint")
            if kind == "model":
                obj.has_headers = bool(previous.get("has_headers"))
                if changed and obj.has_headers and headers is None:
                    raise BridgeError("Re-enter headers or clear them with {} for a new endpoint")
                if headers is not None and (headers or obj.has_headers):
                    self.secret(key + ":headers", json.dumps(headers) if headers else "")
                    obj.has_headers = bool(headers)
            if needs and secret:
                self.secret(key, secret)
            elif not needs and (previous.get("username") or previous.get("auth") in ("api_key", "bearer_token")):
                self.secret(key, "")
            db.execute("INSERT OR REPLACE INTO profiles VALUES(?,?,?)", (key, kind, obj.model_dump_json()))
            if default:
                db.execute("INSERT OR REPLACE INTO prefs VALUES(?,?)", ("default_" + kind, key))
            elif default is False:
                db.execute("DELETE FROM prefs WHERE k=? AND v=?", ("default_" + kind, key))
        return key

    def remove(self, key):
        with self.db() as db:
            row = db.execute("SELECT * FROM profiles WHERE id=?", (key,)).fetchone()
            if not row:
                raise BridgeError("Unknown profile")
            if db.execute("SELECT 1 FROM profiles WHERE json_extract(data,'$.network')=?", (key,)).fetchone():
                raise BridgeError("Change the dependent models first")
            data = json.loads(row["data"])
            if data.get("has_headers"):
                self.secret(key + ":headers", "")
            if data.get("username") or data.get("auth") in ("api_key", "bearer_token"):
                self.secret(key, "")
            db.execute("DELETE FROM profiles WHERE id=?", (key,))
            db.execute("DELETE FROM prefs WHERE k IN ('default_model','default_network') AND v=?", (key,))

    def default_connection(self):
        state = self.state()
        key = state["prefs"].get("default_network")
        profile = Network(name="Default")
        if key:
            data = next(r for r in state["profiles"] if r["id"] == key)
            profile = Network(**{k: v for k, v in data.items() if k not in ("id", "kind")})
        return profile, self.secret(key) if profile.username else ""

    def install(self, wheels=None):
        if wheels:
            return install_sdk(Network(name="Offline", mode="direct"), "", wheels)
        profile, password = self.default_connection()
        check_host(profile, "https://pypi.org")
        check_host(profile, "https://files.pythonhosted.org")
        return install_sdk(profile, password)

    def headers(self, key):
        raw = self.secret(key + ":headers")
        if not raw:
            raise BridgeError("Check the request headers")
        return checked_headers(json.loads(raw))

    def resolve(self, key):
        state = self.state(editor_choices=True)
        prefs = state["prefs"]
        items = {i["id"]: {k: v for k, v in i.items() if k not in ("id", "kind")} for i in state["profiles"]}
        key = key or prefs.get("default_model")
        if key == "github-account":
            items[key] = Model(name="GitHub Copilot", model="catalog", provider="github", auth="github").model_dump()
        if not items.get(key, {}).get("enabled"):
            raise BridgeError("Select an enabled model")
        model = Model(**items[key])
        net = model.network or prefs.get("default_network")
        profile = Network(**items[net]) if net else Network(name="Default")
        check_host(profile, model.url or "https://api.github.com")
        if model.provider == "vscode":
            # VS Code owns the remote connection. Keep policy for MCP and web tools.
            return model, profile, child_env(Network(name="VS Code", mode="direct")), "", prefs
        env = child_env(profile, self.secret(net) if profile.username else "")
        if profile.mode == "proxy" and bypassed(profile, model.url or "https://api.github.com"):
            env = child_env(profile.model_copy(update={"mode": "direct"}))
        if model.provider == "github" and prefs.get("account_auth") == "copilot" and prefs.get("account"):
            return model, profile, env, "", prefs  # OAuth stays in Copilot's credential store.
        secret = self.secret("github" if model.provider == "github" else key) if model.auth != "none" else ""
        if model.auth != "none" and not secret:
            raise BridgeError("Sign in or enter the API key again")
        return model, profile, env, secret, prefs

    def decide(self, key, answer):
        with self.db() as db:
            if not db.execute("UPDATE approvals SET answer=? WHERE id=? AND expires>? AND answer IS NULL",
                              ("allow" if answer is True else "deny", key, time.time())).rowcount:
                raise BridgeError("Approval expired")

