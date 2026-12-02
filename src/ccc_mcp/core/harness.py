"""A person's own harness in one file: what they have installed and how their team is set up, to carry elsewhere.

In it: ccc-mcp's skills, skills installed from the directory (by name and source, downloaded again on import),
hand-installed Claude Code / Codex skills the person ticked, global MCP servers (command name only) and one
project's team set-up as a template (workflows, roles, which AI plays each, gates). Never in it: projects, their
folders or history, sign-ins, API keys, tunnel connections, `.env` and key files.

An import changes only what the person ticks, keeps whatever it replaces in ccc-mcp's backups, and trusts nothing
extra: imported custom roles wait to be confirmed, as they do from a project backup."""

import hashlib
import json
import os
import shutil
import stat
import tempfile
import zipfile
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

from .. import __version__
from ..adapters import skill_catalog
from ..adapters.skills import IDENTIFIER, _parse_skill_md, list_skills
from ..adapters.storage import now
from ..infra.errors import BridgeError
from ..infra.security import canonical, reject_credentials, safe_path
from .flows import (
    validated_custom_workflows,
    validated_review_gate,
    validated_selection,
    validated_steps,
    validated_workflow,
)

FORMAT, VERSION = "ccc-mcp-harness", 1
MAX_FILE = 100 * 1024 * 1024
MAX_TOTAL = 500 * 1024 * 1024
MAX_ENTRIES = 30_000
# never packed: these hold secrets, or are rebuilt on the other machine
SECRET_FILES = (".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "credentials*.json")
SKIPPED_DIRS = {"__pycache__", ".git", "node_modules", ".venv", "venv"}
SKIPPED_FILES = (".DS_Store", "*.pyc")
TEAM_KEYS = ("workflow", "workflow_selection", "workflows", "roles", "review_gate", "meeting_mode", "language",
             "context_token_budget")
_AREAS = ("ccc", "claude-code", "codex")


def _hand_installed_roots():
    user = Path.home()
    return [("claude-code", user / ".claude" / "skills"), ("codex", user / ".agents" / "skills"),
            ("codex", user / ".codex" / "skills")]


def _destination(home, area, name):
    if area == "ccc":
        return Path(home) / "skills" / name
    return Path.home() / skill_catalog.TOOLS[area][1] / name


def _skill_files(folder):
    """(relative path, file) of what may be packed. Links are never followed."""
    for base, folders, files in os.walk(folder, followlinks=False):
        folders[:] = sorted(name for name in folders
                            if name not in SKIPPED_DIRS and not os.path.islink(os.path.join(base, name)))
        for name in sorted(files):
            path = Path(base) / name
            if not path.is_symlink() and path.is_file() and not any(fnmatch(name, mask) for mask in SKIPPED_FILES):
                yield path.relative_to(folder).as_posix(), path


def _looks_secret(relative, data):
    name = PurePosixPath(relative).name
    if name != ".env.example" and any(fnmatch(name, mask) for mask in SECRET_FILES):
        return True
    if len(data) > 2_000_000 or b"\0" in data[:4096]:
        return False
    try:
        reject_credentials(data.decode("utf-8", errors="replace"))
    except BridgeError:
        return True
    return False


def _without_machine_note(relative, data):
    """The note naming this computer's Python environment means nothing on another one."""
    if relative != "SKILL.md" or skill_catalog._MARK.encode() not in data:
        return data
    return data.split(skill_catalog._MARK.encode())[0].rstrip() + b"\n"


class HarnessHub:
    # ---- what there is --------------------------------------------------------------------------------

    def harness_contents(self):
        records = skill_catalog._records(self.home)
        installed = []
        for skill_id, record in sorted(records.items()):
            # records written before the source was kept belong to a listed skill
            repo = record.get("repo") or skill_catalog.CATALOG.get(skill_id, {}).get("repo") if isinstance(record, dict) else None
            if not repo:
                continue
            tools = [tool for tool in skill_catalog.TOOLS if (skill_catalog.target(tool, skill_id) / "SKILL.md").is_file()]
            if tools:
                installed.append({"id": skill_id, "repo": repo, "tools": tools,
                                  "packages": skill_catalog.env_python(self.home, skill_id).is_file()})
        from_directory = {item["id"] for item in installed}
        others, seen = [], set()
        for tool, root in _hand_installed_roots():
            if not root.is_dir():
                continue
            for folder in sorted(root.iterdir()):
                name = folder.name
                key = f"{tool}/{name}"
                if (key in seen or name in from_directory or not IDENTIFIER.fullmatch(name)
                        or not (folder / "SKILL.md").is_file()):
                    continue
                seen.add(key)
                meta, _ = _parse_skill_md((folder / "SKILL.md").read_text(encoding="utf-8", errors="replace"))
                others.append({"key": key, "tool": tool, "name": name,
                               "description": str(meta.get("description", ""))[:200]})
        projects = []
        for project in self.list_projects():
            settings = self.get_project_settings(project["id"])
            projects.append({"id": project["id"], "workflows": len(settings["workflows"]),
                             "roles": len(self.list_custom_roles(project["id"]))})
        return {
            "ccc_skills": [{"id": item["id"], "description": item["description"][:200]} for item in list_skills(self.home)],
            "installed": installed, "global_skills": others,
            "mcp": [{"name": name, "command": Path(str(spec.get("command", ""))).name}
                    for name, spec in sorted(self.global_mcp_servers().items())],
            "projects": projects,
        }

    def _team_template(self, project_id):
        settings = self.get_project_settings(project_id)
        roles = [{"ref": role["id"], "base_role": role["base_role"], "definition": role["definition"]}
                 for role in self.list_custom_roles(project_id) if role["status"] == "active"]
        return {**{key: settings.get(key) for key in TEAM_KEYS}, "custom_roles": roles}

    # ---- export ---------------------------------------------------------------------------------------

    def export_harness(self, selection, destination):
        """Write the chosen things to the zip at `destination`. Returns what went in and what was left out."""
        selection = selection if isinstance(selection, dict) else {}
        have = self.harness_contents()

        def chosen(key, field, items):
            wanted = selection.get(key)
            if not isinstance(wanted, list):
                return []
            return [item for item in items if item[field] in wanted]

        packed = [("ccc", item["id"], _destination(self.home, "ccc", item["id"]))
                  for item in chosen("ccc_skills", "id", have["ccc_skills"])]
        for item in chosen("global_skills", "key", have["global_skills"]):
            folder = next(root / item["name"] for tool, root in _hand_installed_roots()
                          if tool == item["tool"] and (root / item["name"] / "SKILL.md").is_file())
            packed.append((item["tool"], item["name"], folder))
        installed = chosen("installed", "id", have["installed"])
        servers = self.global_mcp_servers()
        mcp = [{"name": item["name"], "command": item["command"], "args": list(servers[item["name"]].get("args") or []),
                "tools": list(servers[item["name"]].get("allowed_tools") or [])}
               for item in chosen("mcp", "name", have["mcp"])]
        team = None
        if selection.get("team"):
            team = self._team_template(str(selection["team"]))
        if not (packed or installed or mcp or team):
            raise BridgeError("Choose at least one thing to export")
        files, left_out, total = {}, [], 0
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for area, name, folder in packed:
                for relative, path in _skill_files(folder.resolve()):
                    inside = f"skills/{area}/{name}/{relative}"
                    if path.stat().st_size > MAX_FILE:
                        left_out.append({"file": inside, "why": "too large"})
                        continue
                    data = path.read_bytes()
                    if _looks_secret(relative, data):
                        left_out.append({"file": inside, "why": "may hold a key or password"})
                        continue
                    data = _without_machine_note(relative, data)
                    total += len(data)
                    if total > MAX_TOTAL or len(files) >= MAX_ENTRIES:
                        raise BridgeError("The chosen skills are too large for one file (500 MB). Choose fewer.")
                    bundle.writestr(inside, data)
                    files[inside] = hashlib.sha256(data).hexdigest()
            manifest = {"format": FORMAT, "version": VERSION, "created": now(), "ccc_mcp": __version__,
                        "skills": [{"area": area, "name": name} for area, name, _ in packed],
                        "installed": installed, "mcp": mcp, "team": team, "files": files, "left_out": left_out}
            reject_credentials(canonical({key: manifest[key] for key in ("installed", "mcp", "team")}))
            bundle.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        return {"skills": len(packed), "installed": len(installed), "mcp": len(mcp), "team": bool(team),
                "left_out": left_out}

    # ---- import ---------------------------------------------------------------------------------------

    def _read_harness(self, source):
        """The manifest of a harness file, after checking that the file is what it says it is."""
        try:
            bundle = zipfile.ZipFile(source)
            manifest = json.loads(bundle.read("manifest.json"))
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            raise BridgeError("This is not a ccc-mcp harness file") from None
        with bundle:
            if manifest.get("format") != FORMAT or manifest.get("version") != VERSION:
                raise BridgeError("This harness file is from a version ccc-mcp cannot read")
            files = manifest.get("files")
            entries = [item for item in bundle.infolist() if item.filename != "manifest.json"]
            if not isinstance(files, dict) or {item.filename for item in entries} != set(files) or len(entries) > MAX_ENTRIES:
                raise BridgeError("The harness file's contents do not match its list")
            if sum(item.file_size for item in entries) > MAX_TOTAL:
                raise BridgeError("The harness file is too large")
            skills = {(item.get("area"), item.get("name")) for item in manifest.get("skills", [])}
            for area, name in skills:
                if area not in _AREAS or not isinstance(name, str) or not IDENTIFIER.fullmatch(name):
                    raise BridgeError("The harness file names a skill that is not allowed")
            for item in entries:
                parts = PurePosixPath(item.filename).parts
                if (len(parts) < 4 or parts[0] != "skills" or (parts[1], parts[2]) not in skills
                        or ".." in parts or "\\" in item.filename or stat.S_ISLNK(item.external_attr >> 16)
                        or item.file_size > MAX_FILE):
                    raise BridgeError("The harness file holds a path that is not allowed")
                if hashlib.sha256(bundle.read(item)).hexdigest() != files[item.filename]:
                    raise BridgeError("The harness file is damaged or was changed")
        for item in manifest.get("installed", []):
            skill_catalog.entry(item.get("id"), item.get("repo"))
        return manifest

    def inspect_harness(self, source):
        manifest = self._read_harness(source)
        servers = self.global_mcp_servers()
        team = manifest.get("team")
        return {
            "created": manifest.get("created"), "ccc_mcp": manifest.get("ccc_mcp"),
            "skills": [{"key": f"{item['area']}/{item['name']}", "area": item["area"], "name": item["name"],
                        "exists": _destination(self.home, item["area"], item["name"]).exists()}
                       for item in manifest.get("skills", [])],
            "installed": [{**item, "exists": any((skill_catalog.target(tool, item["id"])).exists()
                                                for tool in item.get("tools", []) if tool in skill_catalog.TOOLS)}
                          for item in manifest.get("installed", [])],
            "mcp": [{"name": item["name"], "command": item["command"], "args": item.get("args", []),
                     "exists": item["name"] in servers, "found": bool(shutil.which(item["command"]))}
                    for item in manifest.get("mcp", [])],
            "team": None if not team else {"workflows": len(team.get("workflows") or {}),
                                           "roles": len(team.get("custom_roles") or [])},
        }

    def import_harness(self, source, selection, log=print):
        """Bring in the ticked things. One that fails is reported and the rest still happen."""
        manifest = self._read_harness(source)
        selection = selection if isinstance(selection, dict) else {}
        wanted_skills, wanted_installed, wanted_mcp = (set(selection.get(key) or []) for key in
                                                       ("skills", "installed", "mcp"))
        done, failed = [], []
        with zipfile.ZipFile(source) as bundle, tempfile.TemporaryDirectory(prefix="ccc-harness-") as staging:
            for item in manifest.get("skills", []):
                area, name = item["area"], item["name"]
                if f"{area}/{name}" not in wanted_skills:
                    continue
                try:
                    prefix = f"skills/{area}/{name}/"
                    folder = Path(staging) / area / name
                    folder.mkdir(parents=True, exist_ok=True)
                    for path in manifest["files"]:
                        if path.startswith(prefix):
                            target = safe_path(folder, path[len(prefix):])
                            target.parent.mkdir(parents=True, exist_ok=True)
                            target.write_bytes(bundle.read(path))
                    if not (folder / "SKILL.md").is_file():
                        raise BridgeError("it has no SKILL.md")
                    destination = _destination(self.home, area, name)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if destination.exists() or destination.is_symlink():
                        log(f"old copy kept in {skill_catalog._set_aside(self.home, destination)}")
                    shutil.copytree(folder, destination)
                    done.append(f"skill {area}/{name}")
                    log(f"skill {area}/{name}: done")
                except (BridgeError, OSError) as exc:
                    failed.append({"item": f"skill {area}/{name}", "why": str(exc)})
                    log(f"skill {area}/{name}: {exc}")
        for item in manifest.get("installed", []):
            if item["id"] not in wanted_installed:
                continue
            try:
                log(f"downloading {item['id']} from {item['repo']}")
                result = skill_catalog.install(self.home, item["id"], item["tools"], replace=True, log=log,
                                               repo=item["repo"], packages=bool(item.get("packages")))
                if result.get("packages") is False:
                    failed.append({"item": f"packages of {item['id']}", "why": result["packages_error"]})
                done.append(f"skill {item['id']}")
            except (BridgeError, OSError) as exc:
                failed.append({"item": f"skill {item['id']}", "why": str(exc)})
                log(f"{item['id']}: {exc}")
        for item in manifest.get("mcp", []):
            if item["name"] not in wanted_mcp:
                continue
            try:
                if not shutil.which(item["command"]):
                    raise BridgeError(f"'{item['command']}' is not installed on this computer")
                self.install_mcp_server(None, item["name"], item["command"], item.get("args") or [],
                                        item.get("tools") or None)
                done.append(f"MCP {item['name']}")
                log(f"MCP {item['name']}: done")
            except (BridgeError, OSError) as exc:
                failed.append({"item": f"MCP {item['name']}", "why": str(exc)})
                log(f"MCP {item['name']}: {exc}")
        if selection.get("team") and manifest.get("team"):
            path = Path(self.home) / "harness-team.json"
            path.write_text(json.dumps(manifest["team"], ensure_ascii=False), encoding="utf-8")
            done.append("team template")
            log("team template saved: apply it to a project from this page")
        return {"done": done, "failed": failed}

    # ---- the team template ----------------------------------------------------------------------------

    def team_template(self):
        try:
            team = json.loads((Path(self.home) / "harness-team.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return {"workflows": len(team.get("workflows") or {}), "roles": len(team.get("custom_roles") or [])}

    def apply_team_template(self, project_id):
        """Give one project the imported team: its roles (waiting to be confirmed), workflows and settings.
        Tasks already started keep what they started with. Nothing about folders or tests is touched."""
        self.project(project_id)
        try:
            team = json.loads((Path(self.home) / "harness-team.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise BridgeError("No imported team template: import a harness file first") from None
        renamed, added = {}, []
        with self.lock(project_id):
            existing = {role["id"]: role for role in self.list_custom_roles(project_id)}
            for role in team.get("custom_roles") or []:
                definition = self._validated_definition(role["base_role"], role["definition"])
                same = existing.get(role["ref"])
                if same and same["base_role"] == role["base_role"] and canonical(same["definition"]) == canonical(definition):
                    renamed[role["ref"]] = role["ref"]
                    continue
                with self.store.transaction() as conn:
                    taken = {row["id"] for row in conn.execute("SELECT id FROM custom_roles WHERE project_id=?", (project_id,))}
                    ref = self._new_role_ref(definition["name"], taken)
                    stamp = now()
                    conn.execute(
                        "INSERT INTO custom_roles(project_id,id,base_role,status,current_version,origin,"
                        "cloned_from,created,updated) VALUES(?,?,?,?,?,?,?,?,?)",
                        (project_id, ref, role["base_role"], "imported_pending", 1, "imported", None, stamp, stamp))
                    sha = self._insert_version(conn, project_id, ref, role["base_role"], 1, definition, "harness-import")
                    self._append_role_event(conn, project_id, ref, "imported", 1, "harness-import", {"sha256": sha})
                renamed[role["ref"]] = ref
                added.append(ref)
            settings = self.get_project_settings(project_id)
            bases = self.custom_role_bases(project_id, statuses=("active", "imported_pending"))
            workflows = dict(settings["workflows"])
            for workflow_id, flow in (team.get("workflows") or {}).items():
                steps = [{**step, "role_ref": renamed.get(step["role_ref"], step["role_ref"])}
                         if step.get("role_ref") else dict(step) for step in flow.get("steps", [])]
                workflows[workflow_id] = {**flow, "steps": validated_steps(steps, bases)}
            settings["workflows"] = validated_custom_workflows(workflows, bases)
            if team.get("workflow"):
                settings["workflow"] = validated_workflow(team["workflow"], workflows)
            if team.get("workflow_selection"):
                settings["workflow_selection"] = validated_selection(team["workflow_selection"])
            if team.get("review_gate"):
                settings["review_gate"] = validated_review_gate(team["review_gate"])
            for role, config in (team.get("roles") or {}).items():
                if role in settings["roles"]:
                    settings["roles"][role] = self._validated_role(role, **{
                        key: config.get(key) for key in ("provider", "model", "effort", "quota_fallback")})
            if isinstance(team.get("meeting_mode"), dict):
                settings["meeting_mode"] = self._validated_meeting_mode(team["meeting_mode"])
            if team.get("language"):
                settings["language"] = team["language"]
            settings["context_token_budget"] = self._validated_context_token_budget(team.get("context_token_budget"))
            self._save_settings(project_id, settings)
        return {"project_id": project_id, "roles_to_confirm": added,
                "workflows": sorted((team.get("workflows") or {}).keys())}
