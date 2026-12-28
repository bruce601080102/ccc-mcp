"""Skills ChatGPT may ask this computer's own AI to run.

ChatGPT works in a web page: it cannot run a skill's scripts. A person can allow a skill, one by one, for ChatGPT to
hand to Claude Code or Codex on this computer. The run is an ordinary chat of the Chat page (same limits, visible and
stoppable there), in a project that has write access, and only one at a time. The allow list is kept in the MemoWagon
home and changed only from the console. A skill that is not on it cannot be asked for, and the skill that runs is the
one that was allowed (a project's own folder of the same name never takes its place)."""

import json
import time
from datetime import UTC, datetime
from pathlib import Path

from ..adapters.skills import discover_skills
from ..infra.errors import BridgeError, PermissionDenied
from ..infra.security import reject_secrets
from .chat import CHAT_TOOLS, MESSAGE_MAX

NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}"
RUN_TIMEOUT_WAIT = 55


def _age_seconds(stamp):
    try:
        return (datetime.now(UTC) - datetime.fromisoformat(stamp)).total_seconds()
    except ValueError:
        return 0


class SkillAccessHub:
    def _skill_access_path(self):
        return Path(self.home) / "skill-chatgpt.json"

    def skill_access(self):
        try:
            saved = json.loads(self._skill_access_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {name: item for name, item in saved.items()
                if isinstance(item, dict) and item.get("tool") in CHAT_TOOLS} if isinstance(saved, dict) else {}

    def _global_skill(self, name):
        """The usable skill of that folder name installed for Claude Code or Codex on this computer."""
        return next((item for item in discover_skills(self.home)
                     if item.get("usable") and Path(item["path"]).name == name), None)

    def set_skill_access(self, name, allowed, tool="claude"):
        """Console only: allow or stop allowing ChatGPT to have this skill run."""
        if not isinstance(name, str) or not self._global_skill(name):
            raise BridgeError("That skill is not installed for Claude Code or Codex on this computer")
        if tool not in CHAT_TOOLS:
            raise BridgeError("Choose Claude Code or Codex")
        if allowed and not self._tool_installed(tool):
            raise BridgeError(f"{tool} is not installed on this computer")
        saved = self.skill_access()
        if allowed:
            saved[name] = {"tool": tool, "allowed_at": int(time.time())}
        else:
            saved.pop(name, None)
        path = self._skill_access_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(saved), encoding="utf-8")
        return {"name": name, "allowed": bool(allowed), "tool": tool}

    # ---- what ChatGPT may do ----------------------------------------------------------------------------

    def runnable_skills(self):
        found = []
        for name, item in sorted(self.skill_access().items()):
            skill = self._global_skill(name)
            if skill and self._tool_installed(item["tool"]):
                found.append({"name": name, "description": str(skill.get("description") or "")[:400], "tool": item["tool"]})
        return found

    def run_skill(self, project_id, skill, request, wait_seconds=0):
        """Hand `request` to the allowed skill, run by the AI tool the person chose. Returns at once, or after
        up to `wait_seconds` with the answer."""
        item = self.skill_access().get(skill) if isinstance(skill, str) else None
        found = self._global_skill(skill) if item else None
        if not item or not found:
            raise PermissionDenied(f"The person has not allowed ChatGPT to run {skill!r}. They can allow it on the "
                                   "Skills & MCP page of the MemoWagon console.")
        if not isinstance(request, str) or not request.strip() or len(request) > MESSAGE_MAX - 200:
            raise BridgeError("Write what the skill should do, in plain words")
        reject_secrets(request)
        chat = self.create_chat(project_id, item["tool"])
        self.store.execute("UPDATE chats SET origin='chatgpt', title=? WHERE id=?", (f"ChatGPT · {skill}", chat["id"]))
        try:
            self.send_chat_message(project_id, chat["id"], f"/{skill} {request.strip()}",
                                   skill_path=found["path"], network=False)
        except Exception:
            self.delete_chat(project_id, chat["id"])      # nothing started, so nothing is left behind
            raise
        return self.skill_run_status(project_id, chat["id"], wait_seconds)

    def skill_run_status(self, project_id, chat_id, wait_seconds=0):
        """How a run that ChatGPT started is going. Only those chats can be read this way."""
        chat = self._chat(project_id, chat_id)
        if chat.get("origin") != "chatgpt":
            raise PermissionDenied("That chat was not started by a skill run")
        deadline = time.time() + max(0, min(int(wait_seconds or 0), RUN_TIMEOUT_WAIT))
        while True:
            self._reap_chat_turns(project_id)
            turn = self.store.one(
                "SELECT id,status,error,files FROM chat_turns WHERE chat_id=? ORDER BY created DESC LIMIT 1", (chat_id,))
            if not turn or turn["status"] != "RUNNING" or time.time() >= deadline:
                break
            time.sleep(1)
        said = [row["text"] for row in self.store.all(
            "SELECT text FROM chat_events WHERE chat_id=? AND kind='text' ORDER BY seq", (chat_id,))]
        return {"chat_id": chat_id, "status": turn["status"] if turn else "UNKNOWN", "tool": chat["tool"],
                "answer": "\n\n".join(said)[-4000:], "files_changed": json.loads((turn or {}).get("files") or "[]")[:50],
                "error": (turn or {}).get("error"),
                # how far it is, so ChatGPT can tell the person instead of guessing
                "progress": self._skill_run_progress(chat_id),
                "where": "The person can watch it on the Chat page of the MemoWagon console."}

    def _skill_run_progress(self, chat_id):
        """What a run has done so far: how long, how many steps, and the latest thing it did."""
        turn = self.store.one(
            "SELECT id,status,created,finished FROM chat_turns WHERE chat_id=? ORDER BY created DESC LIMIT 1", (chat_id,))
        if not turn:
            return None
        counts = self.store.one(
            "SELECT COUNT(*) AS steps, MAX(created) AS last_at FROM chat_events "
            "WHERE turn_id=? AND kind IN ('tool','command')", (turn["id"],))
        last = self.store.one(
            "SELECT text FROM chat_events WHERE turn_id=? AND kind IN ('tool','command') ORDER BY seq DESC LIMIT 1",
            (turn["id"],))
        return {"started": turn["created"], "finished": turn["finished"], "steps": counts["steps"],
                "last_step_at": counts["last_at"], "last_step": (last["text"].strip()[:160] if last else None)}

    def skill_runs(self, project_id):
        """Runs ChatGPT started that are working now or ended in the last two hours: the Tasks page lists them."""
        self._reap_chat_turns(project_id)
        found = []
        for chat in self.store.all(
                "SELECT id,tool,title FROM chats WHERE project_id=? AND origin='chatgpt' ORDER BY created DESC LIMIT 20",
                (project_id,)):
            turn = self.store.one(
                "SELECT status,error,files,created,finished FROM chat_turns WHERE chat_id=? ORDER BY created DESC LIMIT 1",
                (chat["id"],))
            if not turn:
                continue
            if turn["status"] != "RUNNING" and (not turn["finished"] or _age_seconds(turn["finished"]) > 7200):
                continue
            found.append({"chat_id": chat["id"], "skill": chat["title"].removeprefix("ChatGPT · "), "tool": chat["tool"],
                          "status": turn["status"], "error": turn["error"],
                          "files": len(json.loads(turn["files"] or "[]")),
                          **(self._skill_run_progress(chat["id"]) or {})})
            if len(found) == 5:
                break
        return found
