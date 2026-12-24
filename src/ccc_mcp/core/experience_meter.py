"""Keep native usage receipts across cancellation, without logging prompts or file contents."""
import json
import re
import time

from ..infra.errors import BridgeError
from ..infra.security import redact
from ..infra.telemetry import canonical_usage, token_counts, usage_from_output
from .experience_store import folder

REPAIR_SECONDS = 120
RECHECK_RESERVE = 90


def rejected(session, field, item=None):
    """Private diagnostics, separate from reports, API responses and project files."""
    raw = getattr(session, "_reply", "")
    if not raw:
        return

    def scrub(value):
        value = redact(value)
        value = re.sub(r'(?i)\b(?:https?://)[^\s"<>?]+\?[^\s"<>]*', "[REDACTED URL]", value)
        value = re.sub(r"(?i)[\w.+-]+@[\w.-]+\.[a-z]+|(?<!\d)\+?\d[\d -]{7,}\d(?!\d)|"
                       r"(?:/Users/|/home/|[a-z]:[\\/]Users[\\/])[^\s/\\]+", "[REDACTED]", value)
        value = re.sub(r'(?i)("(?:authorization|cookie|password|token|secret|api[_-]?key|密碼)"\s*:\s*")[^"]*',
                       r'\1[REDACTED]', value)
        return value[:65536]

    try:
        path = folder(session.hub.home, session.project, session.run) / "answers.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.is_symlink() or path.exists() and path.stat().st_size >= 2_000_000:
            return
        event = dict(field=field, stage=session.report.get("stage"), at=time.time(),
                     rejected=scrub(json.dumps(item, ensure_ascii=False)), raw=scrub(raw))
        with path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(event, ensure_ascii=False) + "\n")
    except (OSError, BridgeError, ValueError):
        pass


def trace(hub, project, run, event, invocation, seconds):
    try:
        directory = folder(hub.home, project, run)
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        path = directory / "repair.jsonl"
        if path.is_symlink():
            return
        data = dict(at=time.time(), event=event, seconds=seconds, limit=invocation.get("limit"),
                    provider=invocation.get("provider"), requested=invocation.get("requested"),
                    usage=token_counts(invocation.get("usage")), output_bytes=invocation.get("output_bytes", 0))
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(data) + "\n")
    except OSError:
        pass  # A diagnostic write must never prevent rollback.


class Progress:
    def __init__(self, session, invocation, cid, start):
        self.session, self.invocation, self.cid, self.start = session, invocation, cid, start
        self.tail = b""
        self.log("started")

    def log(self, event):
        trace(self.session.hub, self.session.project, self.session.run, event,
              self.invocation, round(time.monotonic() - self.start, 2))

    def __call__(self, index, data):
        info = self.invocation
        info["output_bytes"] = info.get("output_bytes", 0) + len(data)
        if index == 0:
            lines = (self.tail + data).split(b"\n")
            self.tail = lines.pop()
            for line in lines:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                if info["provider"] == "claude" and event.get("type") == "assistant":
                    event = event.get("message") or {}
                elif event.get("type") not in {"result", "turn.completed"}:
                    continue
                usage = usage_from_output(info["provider"], json.dumps(event))
                usage["canonical"] = canonical_usage(info["provider"], usage.get("tokens", {}), 1)
                if token_counts(usage):
                    info["usage"] = usage
        self.session.hub.store.execute("UPDATE experience_calls SET invocation=?,seconds=? WHERE id=?",
                                       (json.dumps(info), round(time.monotonic() - self.start, 2), self.cid))
        self.log("stderr" if index else "stdout")


def reconcile(hub, row, report, reason=None):
    for stage in (("check", "repair") if reason else ("repair",)):
        cost = report.get(stage)
        if not cost:
            continue
        calls = hub.store.all("SELECT * FROM experience_calls WHERE run_id=? AND stage=?", (row["id"], stage))
        if not calls:
            continue
        seconds = tokens = 0
        unknown = False
        for call in calls:
            info = json.loads(call["invocation"])
            duration = call["seconds"]
            if "started" in info and not info.get("finished"):
                duration = max(duration, round(time.time() - info["started"], 2))
                if reason is None:
                    cost.update(seconds=duration, unknown=True)
                    if counts := token_counts(info.get("usage")):
                        cost["tokens"] = counts["total"]
                    break
                info.update(finished=True, interrupted=reason)
                hub.store.execute("UPDATE experience_calls SET invocation=?,seconds=? WHERE id=?",
                                  (json.dumps(info), duration, call["id"]))
                if stage == "repair":
                    trace(hub, row["project_id"], row["id"], reason, info, duration)
            counts = token_counts(info.get("usage"))
            unknown |= not counts or bool(info.get("interrupted"))
            seconds += duration
            if counts:
                tokens += counts["total"]
        else:
            cost.update(tokens=tokens, seconds=round(seconds, 2), unknown=unknown)
