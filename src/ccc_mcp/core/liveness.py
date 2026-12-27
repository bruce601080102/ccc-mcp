"""Is the step that the record says is working really working? Answered from the computer, not from the record.

A step's row says RUNNING for as long as nobody changed it, even when its process died. This looks at what is
actually there: whether the background process that runs the step still holds its lock, and whether the AI
tool's own process (recorded when it started) is still the very process that was recorded, with how much
processor time it has used. Nothing here changes anything."""

import json
import time
from datetime import UTC, datetime

import portalocker
import psutil

from .host_test_run import process_stamp

STARTING_GRACE_SECONDS = 5      # a worker that was only just started has not taken its lock yet


def _test_tool(name, args):
    # Never return arbitrary child arguments (filters, paths and credentials).
    if name in ("go", "cargo", "npm", "pnpm", "yarn", "dotnet") and args[:1] == ["test"]:
        return name + " test"
    if name.startswith("python") and args[:2] in (["-m", "pytest"], ["-m", "unittest"]):
        return args[1]
    if name in ("pytest", "jest", "vitest"):
        return name
    if name == "node":
        for part in args[:2]:
            for tool in ("jest", "vitest"):
                if part.replace("\\", "/").split("/")[-1] in (tool, tool + ".js", tool + ".mjs"):
                    return tool
    return None


def _tool_view(child):
    """The recorded AI tool process as it is now, or None when none was recorded. A reused process id is
    never taken for it: the start time must match what was recorded."""
    if not child or not child.get("pid"):
        return None
    view = {"pid": child["pid"], "alive": False}
    try:
        process = psutil.Process(child["pid"])
        if abs(process_stamp(process) - child["create_time"]) > 0.001 or process.status() == psutil.STATUS_ZOMBIE:
            return view
        cpu, memory, count = 0.0, 0, 0
        tools = set()
        tests = []
        for item in [process, *process.children(recursive=True)]:
            try:
                times = item.cpu_times()
                cpu += times.user + times.system
                memory += item.memory_info().rss
                count += 1
                if item != process:
                    name = item.name().lower().removesuffix(".exe")
                    if name.startswith("python") or name in (
                        "go", "cargo", "npm", "pnpm", "yarn", "dotnet", "pytest", "jest", "vitest", "node"
                    ):
                        runner = _test_tool(name, item.cmdline()[1:4])
                        if runner:
                            tests.append({"runner": runner, "seconds": max(0, int(time.time() - item.create_time()))})
                    tools.add(name if name in {
                        "git", "python", "python3", "node", "npm", "pytest", "go", "cargo", "zip", "unzip",
                        "bash", "sh", "zsh", "powershell", "pwsh", "rg", "curl", "pip", "uv", "make",
                    } else "…")
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if tests:
            view["tests"] = tests[:6]
        view.update(alive=True, cpu_seconds=round(cpu, 1),
                    memory_mb=round(memory / 1e6), processes=count, tools=sorted(tools))
    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
        pass
    return view


class LivenessHub:
    def task_liveness(self, project_id, task_id):
        """What is really running for this task's newest step. `verdict`: "alive" (its AI tool runs),
        "starting", "finishing" (the tool ended, its result is being saved) or "gone" (the record says it
        works and nothing does)."""
        row = self.store.one(
            "SELECT id,role,role_ref,agent,adapter,status,options,created FROM agent_executions "
            "WHERE project_id=? AND task_id=? ORDER BY created DESC LIMIT 1", (project_id, task_id))
        if not row or row["status"] not in ("QUEUED", "RUNNING") or row["adapter"] == "interactive":
            return {"running": False}
        options = json.loads(row["options"]) if row["options"] else {}
        if options.get("interactive"):
            return {"running": False}
        spawned = datetime.fromisoformat(options.get("worker_spawned_at") or row["created"])
        since = (datetime.now(UTC) - spawned).total_seconds()
        tool = _tool_view(options.get("child")) if row["status"] == "RUNNING" else None
        if tool and tool.get("tests"):
            from .host_test_live import read_live

            progress = read_live(self.home, f"developer-{row['id']}")
            if progress:
                tool["checks"] = {k: progress.get(k) for k in ("current", "passed", "failed", "skipped")}
        with self._inprocess_worker_lock:
            worker = row["id"] in self._inprocess_worker_ids
        if not worker and since <= STARTING_GRACE_SECONDS and row["status"] == "QUEUED":
            worker = True                     # probing now could hold the lock a starting worker is about to take
        elif not worker:
            lockfile = self.home / "locks" / f"{row['id']}.lock"
            lockfile.parent.mkdir(exist_ok=True)
            try:
                with portalocker.Lock(lockfile, timeout=0):
                    pass                      # nobody holds it: no worker process is there
            except portalocker.exceptions.LockException:
                worker = True
        if not worker:
            verdict = "gone"
        elif row["agent"] == "copilot":
            verdict = "sdk"
        elif tool and tool["alive"]:
            verdict = "alive"
        elif tool:
            verdict = "finishing"
        else:
            verdict = "starting"
        return {"running": True, "execution_id": row["id"], "role": row["role_ref"] or row["role"],
                "agent": row["agent"], "status": row["status"], "elapsed_seconds": round(since),
                "timeout": options.get("timeout"), "activity": options.get("activity", []), "worker_alive": worker, "tool": tool, "verdict": verdict, "checked_at": time.time()}
