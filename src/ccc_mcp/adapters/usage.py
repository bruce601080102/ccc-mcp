"""What a CLI turn used and what is left of the person's plan, as the CLIs themselves report it.

Codex writes a local session file. Claude's normal turn stream often has only a status. The console
can also ask Claude Code for its structured /usage report. Neither CLI gives a plan balance in tokens.
"""

import json
import os
import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from .cache_usage import CallTrace

_THREAD = re.compile(r"[A-Za-z0-9-]{1,80}")
_TAIL = 256 * 1024          # enough to hold the last token record of a long session
_RECENT_FILES = 5


def codex_home():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _number(value):
    return value if isinstance(value, int | float) and not isinstance(value, bool) else 0


def _token_records(path, tail=None):
    """(time, info, rate limits) for each token record of a Codex session file, oldest first."""
    with open(path, "rb") as handle:
        if tail:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - tail))
        data = handle.read()
    for line in data.splitlines():
        if b'"token_count"' not in line:
            continue
        try:
            item = json.loads(line)
            payload = item["payload"]
            if payload.get("type") != "token_count":
                continue
            at = datetime.fromisoformat(str(item["timestamp"]).replace("Z", "+00:00")).timestamp()
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        info = payload.get("info") if isinstance(payload.get("info"), dict) else None
        limits = payload.get("rate_limits") if isinstance(payload.get("rate_limits"), dict) else None
        yield at, info, limits


def _codex_windows(limits, at):
    if limits.get("limit_id") not in (None, "codex"):
        return None  # Model-specific limits aren't the account's Codex quota.
    windows = []
    for key in ("primary", "secondary"):
        window = limits.get(key)
        if not isinstance(window, dict) or type(window.get("used_percent")) not in (int, float) or not 0 <= window["used_percent"] <= 100:
            continue
        minutes = _number(window.get("window_minutes"))
        resets = window.get("resets_at")
        if not resets and window.get("resets_in_seconds"):
            resets = at + _number(window["resets_in_seconds"])
        windows.append({"kind": "five_hour" if 0 < minutes <= 360 else "weekly" if minutes >= 10_000 else "other",
                        "used_percent": window["used_percent"], "resets_at": int(_number(resets)) or None})
    return {"captured_at": at, "plan": str(limits.get("plan_type") or ""), "windows": windows} if windows else None


def codex_turn(thread_id, since, trace=None):
    """What the turn that began at `since` used in this Codex session, or None when it cannot be told."""
    if not thread_id or not _THREAD.fullmatch(str(thread_id)):
        return None
    found = sorted(codex_home().glob(f"sessions/*/*/*/rollout-*-{thread_id}.jsonl"))
    if not found:
        return None
    try:
        records = [record for record in _token_records(found[-1]) if record[1]]
    except OSError:
        return None
    during = [record for record in records if record[0] >= since - 2]
    if not during:
        return None
    earlier = [record for record in records if record[0] < since - 2]
    before = (earlier[-1][1].get("total_token_usage") or {}) if earlier else {}
    if trace is not None:
        previous = None
        for timestamp, info, _ in records:
            # Rollouts can repeat the previous turn's last snapshot with a newer quota.
            totals = info.get("total_token_usage")
            if not isinstance(totals, dict):
                continue
            key = (totals.get("input_tokens"), totals.get("output_tokens"))
            if not all(type(v) is int and v >= 0 for v in key):
                continue
            if timestamp >= since and key != previous:
                usage = info.get("last_token_usage")
                usage = usage if isinstance(usage, dict) else {}
                trace.add(key, usage.get("input_tokens"), usage.get("cached_input_tokens"))
            previous = key
    at, info, _ = during[-1]
    total, last = info.get("total_token_usage") or {}, info.get("last_token_usage") or {}

    def spent(key):
        return max(0, int(_number(total.get(key)) - _number(before.get(key))))

    quota = next((value for stamp, _, limits in reversed(during)
                  if limits and (value := _codex_windows(limits, stamp))), None)
    window = int(_number(info.get("model_context_window")))
    return {
        "turn": {"input": spent("input_tokens"), "cached": spent("cached_input_tokens"),
                 "output": spent("output_tokens")},
        "context": {"used": int(_number(last.get("input_tokens")) + _number(last.get("output_tokens"))),
                    "window": window} if window else None,
        "quota": quota,
    }


def codex_quota():
    """The newest rate limits any Codex session on this computer recorded, or None. Codex used outside
    ccc-mcp counts too: the limit is the account's."""
    sessions = codex_home() / "sessions"
    # Resuming a conversation appends to its original day's file. Neither
    # that directory's date nor the last unrelated event dates a quota.
    files = []
    for path in sessions.glob("*/*/*/rollout-*.jsonl"):
        try:
            files.append((path.stat().st_mtime_ns, path))
        except OSError:
            continue
    newest = None
    for _, path in sorted(files, reverse=True)[:_RECENT_FILES]:
        try:
            for at, _, limits in _token_records(path, _TAIL):
                if limits and (not newest or at >= newest["captured_at"]):
                    newest = _codex_windows(limits, at) or newest
        except OSError:
            continue
    return newest


def _plan_windows(output, now):
    """Keep only account-wide percentages. Never infer them from translated text or model usage."""
    for line in output.splitlines():
        try:
            event = json.loads(line)
            limits = event["usage_report"]["rate_limits"]["limits"]
        except (ValueError, KeyError, TypeError):
            continue
        if event.get("type") != "assistant" or not isinstance(limits, list):
            continue
        windows = {}
        for row in limits:
            if not isinstance(row, dict):
                continue
            kind = {"session": "five_hour", "weekly_all": "weekly"}.get(str(row.get("kind")))
            percent = row.get("percent")
            if not kind or type(percent) not in (float, int) or not 0 <= percent <= 100:
                continue
            try:
                reset = datetime.fromisoformat(str(row.get("resets_at")).replace("Z", "+00:00"))
                if not reset.tzinfo or reset.timestamp() <= now:
                    continue
                windows[kind] = dict(kind=kind, used_percent=percent, resets_at=int(reset.timestamp()), captured_at=now)
            except (ValueError, OSError, OverflowError):
                continue
        return windows
    return {}


class ClaudePlan:
    """One cache per console. Only the independent footer request can start the CLI."""

    def __init__(self):
        self._lock = threading.Lock()
        self._next = 0
        self._windows = {}

    def refresh(self):
        from ..infra.errors import BridgeError
        from .agents.base import native_executable

        with self._lock:
            if time.monotonic() < self._next:
                return
            self._next = time.monotonic() + 300  # throttle failed and concurrent reads too
            try:
                cli = native_executable("claude")
                with tempfile.TemporaryDirectory() as folder:
                    def read(*args):
                        return subprocess.run([cli, *args], cwd=folder, stdin=subprocess.DEVNULL,
                                              capture_output=True, timeout=12, check=True).stdout

                    # Only use the built-in command on versions known to emit a structured report.
                    version = re.match(rb"(\d+)\.(\d+)\.(\d+) \(Claude Code\)", read("--version"))
                    if not version or tuple(map(int, version.groups())) < (2, 1, 318):
                        self._windows = {}
                        return
                    output = read("-p", "/usage", "--output-format", "stream-json", "--verbose",
                                  "--tools", "", "--no-session-persistence", "--strict-mcp-config",
                                  "--setting-sources", "", "--settings", '{"disableAllHooks":true}')
                    fresh = _plan_windows(output, time.time())
            except subprocess.TimeoutExpired:
                fresh = {}
            except (BridgeError, OSError, subprocess.SubprocessError):
                self._windows = {}
                self._next = time.monotonic() + 45
                return
            # A timeout or an incomplete status response needn't erase a
            # recent measurement. Never advance its timestamp on a retry.
            if not fresh:
                self._next = time.monotonic() + 45
                self._windows = {k: dict(w, stale=True) for k, w in self._windows.items()}
            else:
                self._windows = fresh

    def merge(self, stream):
        now = time.time()
        windows = {w["kind"]: w for w in (stream or {}).get("windows", [])}
        for kind, plan in self._windows.items():
            if plan["resets_at"] <= now or now - plan["captured_at"] >= 600:
                continue
            old = windows.get(kind, {})
            if old.get("captured_at", 0) > plan["captured_at"] and (
                old.get("used_percent") is not None or old.get("status") != "allowed"
                or old.get("resets_at") not in (None, plan["resets_at"])
            ):
                continue
            windows[kind] = plan
        if not windows:
            return stream
        return {"captured_at": max(w["captured_at"] for w in windows.values()), "plan": "", "windows": list(windows.values())}


class ClaudeUsage:
    """Collects, line by line, what one Claude Code turn says about tokens and its limit."""

    def __init__(self):
        self.trace = CallTrace()
        self.last_call = None
        self.performance = {}
        self.compacted = False
        self.total = None
        self.window = 0
        self.limits = {}

    def feed(self, line):
        try:
            data = line if isinstance(line, dict) else json.loads(line)
            kind = data.get("type")
        except (ValueError, AttributeError):
            return
        if kind == "system" and data.get("subtype") == "compact_boundary":
            self.compacted = True
            self.trace.boundary()
        if kind == "assistant" and isinstance((data.get("message") or {}).get("usage"), dict):
            message = data["message"]
            self.last_call = message["usage"]
            key = message.get("id")
            if not isinstance(key, str) or not key:
                key = object()
            model = message.get("model")
            tokens = self.last_call
            fresh, written = tokens.get("input_tokens"), tokens.get("cache_creation_input_tokens", 0)
            read = tokens.get("cache_read_input_tokens")
            total = fresh + written + read if all(type(v) is int and v >= 0 for v in (fresh, written, read)) else None
            self.trace.add(key, total, read, model if isinstance(model, str) else None)
        elif kind == "result":
            # Native elapsed time includes tool work. API duration can overlap across requests.
            self.performance = {key: data[key] for key in ("duration_ms", "duration_api_ms", "num_turns")
                                if type(data.get(key)) is int and data[key] >= 0}
            if isinstance(data.get("usage"), dict):
                self.total = data["usage"]
            models = data.get("modelUsage")
            if isinstance(models, dict) and models:
                counts = []
                for model in models.values():
                    if isinstance(model, dict):
                        self.window = max(self.window, int(_number(model.get("contextWindow"))))
                        count = model.get("thinkingTokens")
                        if type(count) is int and count >= 0:
                            counts.append(count)
                # Already included in output. Never add it to the bill a second time.
                if len(counts) == len(models) and self.total and sum(counts) <= _number(self.total.get("output_tokens")):
                    self.performance["thinking_tokens"] = sum(counts)
        elif kind == "rate_limit_event" and isinstance(data.get("rate_limit_info"), dict):
            info = data["rate_limit_info"]
            name = str(info.get("rateLimitType") or "other")
            share = info.get("utilization")
            self.limits[name] = {
                "kind": {"five_hour": "five_hour", "seven_day": "weekly"}.get(name, name),
                # Only some notices carry a share of the limit; without one there is nothing to show.
                "used_percent": round(share * 100, 1) if isinstance(share, int | float) else None,
                "resets_at": int(_number(info.get("resetsAt"))) or None,
                "status": str(info.get("status") or ""),
            }

    @staticmethod
    def _input(usage):
        return int(sum(_number(usage.get(key)) for key in
                       ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")))

    def result(self, at):
        """Like codex_turn, or None when Claude Code said nothing about it."""
        if not self.total and not self.limits:
            return None
        total, last = self.total or {}, self.last_call or {}
        return {
            "turn": {"input": self._input(total), "cached": int(_number(total.get("cache_read_input_tokens"))),
                     "output": int(_number(total.get("output_tokens")))} if self.total else None,
            "context": {"used": self._input(last) + int(_number(last.get("output_tokens"))),
                        "window": self.window} if self.last_call and self.window else None,
            "quota": {"captured_at": at, "plan": "", "windows": list(self.limits.values())} if self.limits else None,
        }


class CodexUsage:
    """Prefer native per-turn counters. Session files may be absent or lag behind the CLI."""

    def __init__(self):
        self.turn = None
        self.trace = CallTrace()

    def feed(self, line):
        try:
            data = line if isinstance(line, dict) else json.loads(line)
        except ValueError:
            return
        if not isinstance(data, dict) or data.get("type") != "turn.completed":
            return
        raw = data.get("usage")
        if not isinstance(raw, dict):
            return
        values = (raw.get("input_tokens"), raw.get("cached_input_tokens", 0), raw.get("output_tokens"))
        if any(type(n) is not int or n < 0 for n in values) or values[1] > values[0]:
            return
        if self.turn is None:
            self.turn = dict(input=0, cached=0, output=0)
        for key, value in zip(self.turn, values):
            self.turn[key] += value


class GeminiUsage:
    """stream-json result is already aggregated. Cached reads are inside prompt tokens."""

    def __init__(self):
        self.stats = {}
        self.finished = False
        self.limited = False
        self.buckets = {}

    def feed(self, event):
        if not isinstance(event, dict):
            return
        if event.get("type") == "result":
            self.finished = event.get("status") == "success"
            if isinstance(event.get("stats"), dict):
                self.stats = event["stats"]
        if event.get("type") not in ("quota", "result", "error"):
            return
        error = event.get("error") or (event.get("message") if event.get("type") == "error" else "")
        if error and any(t in str(error).lower() for t in ("quota exceeded", "resource_exhausted", "429")):
            self.limited = True
        quota = event.get("quota") or self.stats.get("quota")
        if isinstance(quota, dict) and isinstance(quota.get("buckets"), list):
            from datetime import datetime
            for bucket in quota["buckets"]:
                if not isinstance(bucket, dict):
                    continue
                fraction, name = bucket.get("remainingFraction"), bucket.get("modelId")
                if not isinstance(name, str) or type(fraction) not in (int, float) or not 0 <= fraction <= 1:
                    continue
                try:
                    reset = datetime.fromisoformat(bucket["resetTime"]).timestamp()
                except (ValueError, TypeError, KeyError, OverflowError):
                    continue
                self.buckets[name] = dict(kind=name, used_percent=(1 - fraction) * 100, resets_at=reset)

    def result(self, at):
        total = self.stats.get("total_tokens")
        good = type(total) is int and total >= 0
        if not good and not self.limited and not self.buckets:
            return None
        turn = None
        incoming = self.stats.get("input_tokens")
        if good and type(incoming) is int and 0 <= incoming <= total:
            cached = self.stats.get("cached")
            turn = dict(input=incoming, cached=cached if type(cached) is int and 0 <= cached <= incoming else 0,
                        output=total - incoming)
        return {"turn": turn, "context": None, "quota": {
            "windows": list(self.buckets.values()), "captured_at": at,
            "last_tokens": total if good else None, "limited": self.limited and not self.finished}}
