"""Offline. Separate historical turn totals from constructed per-message sequences."""
import csv
import json
import statistics
import time
from pathlib import Path

from ccc_mcp.adapters.usage import ClaudeUsage


def historical():
    source = Path(__file__).resolve().parents[1] / "long-context" / "diagnostic-rooms.csv"
    with source.open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    # These are complete turn totals, not message-level data. Never feed them as calls.
    total = cached = 0
    for row in rows:
        read, hit, out = [int(row[key]) for key in ("input", "cache", "output")]
        meter = ClaudeUsage()
        meter.feed({"type": "result", "usage": {"input_tokens": read - hit,
                    "cache_read_input_tokens": hit, "output_tokens": out}})
        usage = meter.result(0)["turn"]
        assert usage == {"input": read, "cached": hit, "output": out}
        assert not hasattr(meter, "trace") or meter.trace.report() is None
        assert read + out == int(row["tokens"]) and 0 <= hit <= read
        total += read + out
        cached += hit
    print("historical turns", len(rows), "total", total, "cache", cached)


def fixture():
    lines = []
    readings = [91, 89, 12, 83]
    for i, percent in enumerate(readings):
        line = json.dumps({"type": "assistant", "message": {"id": f"m{i}", "model": "a", "usage": {
            "input_tokens": 9900 - percent * 100, "cache_creation_input_tokens": 100,
            "cache_read_input_tokens": percent * 100}}})
        lines.extend([line, line])  # two blocks for one response
    lines.append(json.dumps({"type": "result", "usage": {"input_tokens": 12100,
                 "cache_creation_input_tokens": 400, "cache_read_input_tokens": 27500, "output_tokens": 500}}))
    return lines


def process(lines):
    meter = ClaudeUsage()
    for line in lines:
        meter.feed(line)
    used = meter.result(0)
    if hasattr(meter, "trace"):
        used["cache_trace"] = meter.trace.report()
    return used


def main():
    historical()
    lines = fixture()
    result = process(lines)
    print("sample", result)
    assert result["turn"] == {"input": 40000, "cached": 27500, "output": 500}
    if "cache_trace" in result:
        rows = result["cache_trace"]["calls"]
        assert [row["pct"] for row in rows] == [91, 89, 12, 83]
        assert [row.get("event") for row in rows] == [None, None, "drop", "recovery"]
    # 250 independent turns of 4 calls each. Include JSON parsing, not storage or rendering.
    samples = []
    for _ in range(21):
        start = time.perf_counter_ns()
        for _ in range(250):
            process(lines)
        samples.append((time.perf_counter_ns() - start) / 1e6)
    print("ms per 1000 calls", round(statistics.median(samples), 4))


if __name__ == "__main__":
    main()
