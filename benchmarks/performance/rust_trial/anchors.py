"""Measure Chinese sliding windows separately. Identical input pairs in every variant."""
import argparse
import hashlib
import json
import random
import time
from pathlib import Path
from types import SimpleNamespace

from corpus import SIZES

from ccc_mcp.core import memory_match as mm
from ccc_mcp.core import resume_intent
from ccc_mcp.core.recall import _terms


def cases(n):
    rng = random.Random(3151)
    for i in range(n):
        query = "".join(rng.choices("藏書記錄費用登記轉乘卡片日期名稱卡號批次貨運", k=8))
        j = rng.randrange(8)
        snippet = (query, query[:j] + "誤" + query[j+1:], query[:2] + "無關的內容", query[::-1])[i % 4]
        yield query, snippet, _terms(query) & _terms(snippet)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    if args.version != "base":
        from trial import enable
        enable(SimpleNamespace(home=Path(args.version + "-test")), native=args.version == "rust")
    batch = list(cases(max(SIZES)))
    samples = {}
    for size in SIZES:
        work = batch[:size]
        start = time.perf_counter()
        bits = bytes(mm._near(*parts) for parts in work)
        samples[str(size)] = (time.perf_counter() - start) * 1000
        print(size, sum(bits), hashlib.sha256(bits).hexdigest(), flush=True)
    for text in ["接續上一則對話", "從上次停下來的地方繼續"]:
        start = time.perf_counter()
        results = [resume_intent.scores(text) for _ in range(100)]
        samples[text] = (time.perf_counter() - start) * 10
        assert results.count(results[0]) == 100
        print(text, results[0])
    with args.log.open("a") as out:
        print(json.dumps(samples, ensure_ascii=False), file=out)
