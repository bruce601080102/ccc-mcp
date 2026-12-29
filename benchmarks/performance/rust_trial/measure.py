"""Run one variant per fresh process. Source trees are selected by PYTHONPATH."""
import argparse
import hashlib
import json
import resource
import struct
import time
from pathlib import Path

from corpus import QUESTIONS, SIZES, pairs

from ccc_mcp.core import memory_match, recall
from ccc_mcp.service import CCCMCP


def check(results):
    expected = (
        {"packing", "shipping"}, {"ops"}, {"photos"}, {"billing", "travel"},
        {"fares"}, {"dev"}, set(), set(), set(), {"legal"}, {"map"}, {"food"}, {"audit"},
    )
    assert len(results) == len(expected)
    for question, result, want in zip(QUESTIONS, results, expected):
        assert {r["source"] for r in result} == want, (question, result)
    for index, fragment in [(0, "預留 2 件"), (0, "週六也出貨"), (1, "TTL=32"), (2, "二樓櫃台"),
                            (3, "首欄零值"), (5, "invoice_export.py"), (10, "墨綠色"), (12, "民國年")]:
        assert fragment in str(results[index]), results[index]
    assert all(s not in str(results) for s in ("TTL=17", "粉紅色", "銀色", "password", "金色"))


def run(args):
    n = args.size
    folder = args.root / f"{args.version}-{n}"
    assert (folder / "bridge.sqlite3").is_file()
    hub = CCCMCP(folder)
    samples = list(pairs(n))
    timings = {}
    if args.version != "base":
        from trial import enable
        enable(hub, native=args.version == "rust")

    def measure(name, fn):
        start, cpu = time.perf_counter(), time.process_time()
        out = fn()
        timings[name] = round((time.perf_counter() - start) * 1000, 5)
        timings[name + "_cpu"] = round((time.process_time() - cpu) * 1000, 5)
        return out

    values = measure("phrase", lambda batch=samples: [memory_match.phrase_similarity(a, b) for a, b in batch])
    scores = struct.pack(f"<{n}d", *values)
    del samples, values
    with hub.store.reading() as conn:
        if args.version != "base":
            from trial import prepare
            measure("setup", lambda: prepare(conn))
        else:
            timings.update(setup=0, setup_cpu=0)

        def lookup():
            output = []
            for i, q in enumerate(QUESTIONS):
                start = time.perf_counter()
                output.append(recall.recall(hub, "trial", q, omit_chat="fresh"))
                timings[f"q{i+1}"] = round((time.perf_counter() - start) * 1000, 5)
            return output

        results = measure("recall", lookup)
    check(results)
    raw = json.dumps(results, sort_keys=True, ensure_ascii=False).encode()
    hashes = [hashlib.sha256(x).hexdigest() for x in (scores, raw)]
    print(*hashes, flush=True)
    timings.update(scores=hashes[0], answers=hashes[1], maxrss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    if args.log:
        with args.log.open("a") as f:
            print(json.dumps(timings), file=f)
    if args.evidence:
        args.evidence.with_suffix(".bin").write_bytes(scores)
        args.evidence.with_suffix(".json").write_bytes(raw)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("version", choices=("base", "python", "rust"))
    p.add_argument("size", type=int, choices=SIZES)
    p.add_argument("--log", type=Path)
    p.add_argument("--evidence", type=Path)
    run(p.parse_args())
