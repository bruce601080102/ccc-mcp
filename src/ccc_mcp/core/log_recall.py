"""Extract search clues from diagnostic output without rewriting the user's message."""
import re

from ..infra.security import credential_findings
from .effective_rules import fact_prefix

_FAILURE = re.compile(
    r"\b(?:error|exception|fatal|panic|critical|failed|failure|traceback|caused by|[\w.]{1,100}(?:Error|Exception))\b"
    r"|錯誤|例外|異常|失敗", re.I)
_FRAME = re.compile(
    r'^\s*(?:File "[^"]+", line \d+|at (?:async )?[\w.$<>]+\s*\(|at (?:async )?\S+:\d+|'
    r'\S+\.\w{1,10}:\d+[:\s])', re.I)
_RECORD = re.compile(
    r'^\s*(?:\[?(?:info|debug|warn(?:ing)?|trace|error|fatal|critical)\b|\[?\d{4}-\d\d-\d\d[T ]\d\d:'
    r'|[\w.]*(?:Error|Exception):|Traceback \(|Caused by:|\{.{0,256}"(?:level|severity|error)"\s*:)', re.I)
_SYMBOL = re.compile(r"(?<![\w.-])[a-z_][\w.-]{1,100}(?![\w.-])", re.ASCII | re.I)


def _edges(records):
    lines = list(records)
    return list(dict.fromkeys(lines[-2:][::-1] + lines[:2]))


def diagnostic_query(request):
    """Keep identifiers near both ends of a traceback, even in the middle of a huge log."""
    if len(request) < 512:
        return request
    failures, frames, prose = {}, {}, []
    records = 0
    for line in request.splitlines():
        if _FRAME.match(line):
            frames[line.strip()[:340]] = None
            continue
        record = _RECORD.match(line)
        if record:
            records += 1
        if cause := _FAILURE.search(line):
            start = max(0, cause.start() - 100)
            failures[line[start:start + 340].strip()] = None
        elif line.strip() and not record:
            prose.append(line.strip())
    if not frames and not (records and failures):
        return request  # Ordinary prose or code that mentions an error.

    evidence = _edges(failures) + _edges(frames)
    # Give file names and error codes priority over common message words. Keep
    # the combined query within the ranker's 2048 character comparison window.
    names = dict.fromkeys(word for line in evidence for word in _SYMBOL.findall(line)
                          if "." in word or "_" in word)
    question = " ".join(dict.fromkeys(line[:160] for line in prose[:1] + prose[-1:]))
    return "\n".join((" ".join(names)[:500], question, *(line[:144] for line in evidence)))


def history_lines(prompt):
    """Apply the same exclusions when indexing and reading a historical paste."""
    pasted = diagnostic_query(prompt) != prompt
    for line in reversed(prompt.splitlines()):
        if not pasted and len(line) <= 512:
            prefix = fact_prefix(line)
            if prefix != line and credential_findings(line):
                continue
            line = prefix
        if not line.strip() or line.strip().endswith(("?", "？")):
            continue
        if pasted and (_FRAME.match(line) or _RECORD.match(line) or re.search(r"[?？]", line)):
            continue
        yield line
