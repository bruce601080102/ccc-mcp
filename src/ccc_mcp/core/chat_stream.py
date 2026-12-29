"""Keep one console conversation warm between nearby messages.

The console sends turn IDs, never prompts or commands, through a private pipe.
The worker still checks the database and the tool policy on every turn.
"""

import json
import os
import queue
import subprocess
import sys
import threading
from contextlib import suppress
from functools import lru_cache
from pathlib import Path

from ..adapters.agents.base import terminate_tree
from ..infra.security import atomic_write, digest

_FLAGS = dict(start_new_session=os.name != "nt",
              creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


class Worker:
    def __init__(self, process, turn):
        self.process = process
        self.turn = turn
        self.timer = None
        self.changed = threading.Event()

    def signal(self):
        self.changed.set()
        self.changed = threading.Event()


class ChatWorkers:
    """Only the console owns warm workers. EOF lets active work finish on shutdown."""

    def __init__(self, idle=90):
        self.idle = idle
        self.workers = {}
        self.standby = None
        self.lock = threading.Lock()

    def watch(self, key):
        with self.lock:
            worker = self.workers.get(key)
            return worker.changed if worker else None

    def prepare(self, home):
        """Overlap imports with composing the first message. No project or CLI yet."""
        with self.lock:
            if not self.workers:
                self._prepare(home)

    def _release(self, key, worker):
        if worker.timer:
            worker.timer.cancel()
        if self.workers.get(key) is worker:
            del self.workers[key]
        worker.signal()
        with suppress(OSError):
            worker.process.stdin.close()

    def close(self):
        with self.lock:
            if self.standby:
                self._discard(self.standby)
            for key, worker in list(self.workers.items()):
                self._release(key, worker)

    def _discard(self, worker):
        self.standby = None
        worker.timer.cancel()
        with suppress(OSError):
            worker.process.stdin.close()
        threading.Thread(target=worker.process.wait, daemon=True).start()

    def _expire_standby(self, worker):
        with self.lock:
            if self.standby is worker:
                self._discard(worker)

    def _prepare(self, home):
        if self.standby:
            return
        try:
            proc = subprocess.Popen(
                [sys.executable, "-m", "ccc_mcp.chat_worker", "--home", str(home), "--standby", "--follow"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **_FLAGS)
        except OSError:
            return  # Optional. A normal send still starts a worker on demand.
        worker = self.standby = Worker(proc, None)
        worker.timer = threading.Timer(min(45, self.idle), self._expire_standby, (worker,))
        worker.timer.daemon = True
        worker.timer.start()

    def _expire(self, key, worker, turn):
        with self.lock:
            if worker.turn == turn and self.workers.get(key) is worker:
                self._release(key, worker)

    def _listen(self, home, key, worker):
        first = True
        with worker.process.stdout as pipe:
            for line in pipe:
                with self.lock:
                    worker.signal()
                    if line.strip() == worker.turn.encode() and self.workers.get(key) is worker:
                        worker.timer = threading.Timer(self.idle, self._expire, (key, worker, worker.turn))
                        worker.timer.daemon = True
                        worker.timer.start()
                        idle = [k for k, w in self.workers.items() if w.timer]
                        for other in idle[:-2]:
                            self._release(other, self.workers[other])
                        if first:
                            first = False
                            self._prepare(home)
        worker.process.wait()
        with self.lock:
            self._release(key, worker)

    def send(self, hub, key, turn):
        with self.lock:
            worker = self.workers.pop(key, None)
            if worker:
                if worker.timer:
                    worker.timer.cancel()
                    worker.timer = None
                try:
                    worker.process.stdin.write((turn + "\n").encode())
                    worker.process.stdin.flush()
                except OSError:
                    self._release(key, worker)
                else:
                    worker.turn = turn
                    self.workers[key] = worker
                    hub._remember_chat_worker(turn, worker.process.pid)
                    return
            proc = None
            if self.standby:
                try:
                    self.standby.process.stdin.write((turn + "\n").encode())
                    self.standby.process.stdin.flush()
                except OSError:
                    self._discard(self.standby)
                else:
                    self.standby.timer.cancel()
                    proc = self.standby.process
                    self.standby = None
            if not proc:
                log = hub._chat_worker_log(turn)
                log.parent.mkdir(parents=True, exist_ok=True)
                with os.fdopen(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab") as err:
                    proc = subprocess.Popen(
                        [sys.executable, "-m", "ccc_mcp.chat_worker", "--home", str(hub.home), "--turn", turn, "--follow"],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, **_FLAGS)
            worker = self.workers[key] = Worker(proc, turn)
            threading.Thread(target=self._listen, args=(hub.home, key, worker), daemon=True).start()
            hub._remember_chat_worker(turn, proc.pid)


def options(executable):
    try:
        help_text = subprocess.run([executable, "--help"], check=False, timeout=4, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **_FLAGS)
        return help_text.stdout if help_text.returncode == 0 else b""
    except (OSError, subprocess.TimeoutExpired):
        return b""


def supported_options(hub, executable):
    """Reuse capability detection across rooms, never a chat process or its permissions."""
    try:
        path = Path(executable)
        stat = path.stat()
    except OSError:
        return options(executable)
    version = digest(os.fsencode(path.absolute()) + str((stat.st_dev, stat.st_ino, stat.st_size,
                                                       stat.st_mtime_ns, stat.st_ctime_ns)).encode())
    return _flags(hub.home, executable, version)


@lru_cache(maxsize=4)
def _flags(home, executable, version):
    # Only a positive probe is portable between workers. Never persist help text.
    cache = Path(home) / "claude-chat-flags"
    flags = b"--input-format --system-prompt-snapshot"
    with suppress(OSError):
        with cache.open("rb") as f:
            if f.read(65) == version.encode():
                return flags
    result = options(executable)
    if all(flag in result for flag in flags.split()):
        with suppress(OSError):
            atomic_write(cache, version)
    return result


class ClaudeStream:
    """One outstanding request. Only a successful result permits another send."""

    process = session = key = None
    api_ms = api_session = None

    def timing(self, meter, session, *, resumed, reused):
        # Even a new CLI can report cumulative counters after --resume.
        # Only take a delta if we observed the previous result of this session.
        stats = meter.performance
        stats["reused_process"] = reused
        current = stats.get("duration_api_ms")
        if resumed or reused:
            stats.pop("thinking_tokens", None)
            details = (meter.total or {}).get("output_tokens_details")
            count = details.get("thinking_tokens") if isinstance(details, dict) else None
            if type(count) is int and 0 <= count <= meter.total.get("output_tokens", 0):
                stats["thinking_tokens"] = count
            if (session and self.api_session == session and self.api_ms is not None
                    and current is not None and current >= self.api_ms):
                stats["duration_api_ms"] = current - self.api_ms
            else:
                stats.pop("duration_api_ms", None)
        self.api_ms, self.api_session = current, session

    def close(self):
        p, self.process = self.process, None
        self.session = None
        if p:
            with suppress(OSError):
                p.stdin.close()
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                terminate_tree(p)

    @staticmethod
    def _drain(pipe, lines):
        try:
            with pipe:
                for raw in iter(lambda: pipe.readline(1_000_000), b""):
                    lines.put(raw.decode("utf-8", "replace"))
        finally:
            lines.put(None)

    def submit(self, command, root, env, session, prompt, *, authorization=None):
        flags = command.copy()
        if session and "--resume" in flags:
            index = flags.index("--resume")
            if flags[index:index+2] == ["--resume", session]:
                del flags[index:index+2]
        # Compare effective values. A turn may explicitly supply the same
        # environment the preceding child inherited (e.g. Python bytecode policy).
        env = dict(os.environ if env is None else env)
        key = (root, flags, env, authorization)
        self.reused = bool(self.process and session and self.session == session and self.key == key
                           and self.process.poll() is None)
        if not self.reused:
            self.close()
            self.key = key
            self.lines = queue.Queue()
            self.process = subprocess.Popen(
                [*command, "--input-format", "stream-json"], cwd=root, env=env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **_FLAGS)
            threading.Thread(target=self._drain, args=(self.process.stdout, self.lines), daemon=True).start()
        self.session = None
        message = {"type": "user", "message": {"role": "user", "content": prompt}}
        self.process.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode())
        self.process.stdin.flush()
        return self.process
