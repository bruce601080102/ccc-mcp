"""What a running project test has printed so far: its last lines, how many tests passed and failed, and how far it
is when the test tool says so. The console shows it so a person can see the tests are moving.

Read from the test's own output as it comes (pytest, go test, cargo test, jest/vitest). A tool this does not know
still shows its last lines. Lines go through the same secret redaction as everything else ccc-mcp keeps, and the file
is removed when the test ends: the full output is kept with the test result, as before."""

import codecs
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from ..infra.security import redact

TAIL = 40
WRITE_EVERY = 1.0
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_PERCENT = re.compile(r"\[\s*(\d{1,3})%\]\s*$")
_PYTEST_ROW = re.compile(r"^(?:\S+\.py\s+)?([.FEsxX]+)\s*\[\s*\d{1,3}%\]\s*$")
_PYTEST_VERBOSE = re.compile(r"\s(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b.*\[\s*\d{1,3}%\]\s*$")
_GO_PACKAGE_OK = re.compile(r"^ok\s+\S+")
_GO_PACKAGE_FAIL = re.compile(r"^FAIL\s+\S+\s")
_GO_TEST = re.compile(r"^\s*--- (PASS|FAIL|SKIP): (\S+)")
_CARGO = re.compile(r"^test \S.* \.\.\. (ok|FAILED|ignored)$")
_JS = re.compile(r"^\s*([✓✔√]|[✕✗×])\s+\S")


def live_path(home, run_id):
    return Path(home) / "host-tests" / f"{run_id}.json"


def read_live(home, run_id):
    try:
        return json.loads(live_path(home, run_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class LiveTestLog:
    """Fed by run_process with (stream, bytes); keeps a small JSON file the console reads."""

    def __init__(self, home, run_id):
        self.path = live_path(home, run_id)
        self.decoders = [codecs.getincrementaldecoder("utf-8")("replace") for _ in range(2)]
        self.partial = ["", ""]
        self.tail = []
        self.passed = self.failed = self.skipped = 0
        self.packages = {"passed": 0, "failed": 0}
        self.failed_names = []
        self.percent = None
        self.updated = None
        self.written = 0.0

    def __call__(self, stream, data):
        text = self.partial[stream] + self.decoders[stream].decode(data)
        *lines, self.partial[stream] = text.split("\n")
        for line in lines:
            self._line(_ANSI.sub("", line).rstrip("\r"))
        self.updated = datetime.now(UTC).isoformat()
        if time.monotonic() - self.written >= WRITE_EVERY:
            self.save()

    def _line(self, line):
        if not line.strip():
            return
        self.tail = [*self.tail, redact(line[:400])][-TAIL:]
        percent = _PERCENT.search(line)
        row = _PYTEST_ROW.match(line)
        verbose = _PYTEST_VERBOSE.search(line)
        if row:
            marks = row.group(1)
            self.passed += marks.count(".") + marks.count("X")
            self.failed += marks.count("F") + marks.count("E")
            self.skipped += marks.count("s") + marks.count("x")
        elif verbose:
            word = verbose.group(1)
            if word in ("PASSED", "XPASS"):
                self.passed += 1
            elif word in ("FAILED", "ERROR"):
                self.failed += 1
            else:
                self.skipped += 1
        if percent and (row or verbose):
            self.percent = min(100, int(percent.group(1)))
        test = _GO_TEST.match(line)
        if test:
            kind, name = test.groups()
            if kind == "PASS":
                self.passed += 1
            elif kind == "SKIP":
                self.skipped += 1
            else:
                self.failed += 1
                self._failed(name)
            return
        if _GO_PACKAGE_OK.match(line):
            self.packages["passed"] += 1
        elif _GO_PACKAGE_FAIL.match(line):
            self.packages["failed"] += 1
        cargo = _CARGO.match(line)
        if cargo:
            word = cargo.group(1)
            if word == "ok":
                self.passed += 1
            elif word == "FAILED":
                self.failed += 1
                self._failed(line[5:].split(" ... ")[0])
            else:
                self.skipped += 1
        js = _JS.match(line)
        if js:
            if js.group(1) in "✓✔√":
                self.passed += 1
            else:
                self.failed += 1

    def _failed(self, name):
        if name not in self.failed_names:
            self.failed_names = [*self.failed_names, name[:120]][-10:]

    def view(self):
        return {"lines": self.tail, "passed": self.passed, "failed": self.failed, "skipped": self.skipped,
                "packages": self.packages, "failed_names": self.failed_names, "percent": self.percent,
                "updated": self.updated}

    def counted(self):
        """What was counted, kept with the finished run so the next one can say how far it is. None when nothing was."""
        tests = self.passed + self.failed + self.skipped
        packages = self.packages["passed"] + self.packages["failed"]
        return {"tests": tests, "packages": packages} if tests or packages else None

    def save(self):
        self.written = time.monotonic()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            spare = self.path.with_suffix(".tmp")
            spare.write_text(json.dumps(self.view(), ensure_ascii=False), encoding="utf-8")
            os.replace(spare, self.path)
        except OSError:
            pass

    def close(self):
        try:
            self.path.unlink()
        except OSError:
            pass
