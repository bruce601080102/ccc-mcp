"""Compare full numerical outputs, SQLite keys, ordered evidence, and edge cases."""
import argparse
import json
import random
from pathlib import Path

import memo_trial
from anchors import cases
from corpus import SIZES
from trial import similarity

from ccc_mcp.core import memory_match as mm
from ccc_mcp.core import resume_intent
from ccc_mcp.core.recall import _terms


def compare(root):
    keys = {}
    for version in ("base", "python", "rust"):
        with (root / (version + "-index.jsonl")).open() as f:
            keys[version] = {x["n"]: (x["keys"], x["sha256"]) for x in map(json.loads, f)}
    assert keys["base"] == keys["python"] == keys["rust"]
    for n in SIZES:
        for extension in ("bin", "json"):
            data = [(root / f"{v}-{n}.{extension}").read_bytes() for v in keys]
            assert data[0] == data[1] == data[2], (n, extension)
        print(n, "pairs, ordered evidence, index keys OK", keys["base"][n][0])


def probes():
    rng = random.Random(179)
    for _ in range(5000):
        a = "".join(rng.choices("aaaabbbcxyz藏書繼續🦦０", k=rng.randrange(32)))
        j = rng.randrange(len(a) + 1)
        b = a[:j] + rng.choice(["繼續", "xyz", "", "🦦"]) + a[j+rng.randrange(4):]
        assert mm.phrase_similarity(a, b) == similarity(a, b) == memo_trial.similarity(a, b), (a, b)
    for _ in range(5000):
        word = "".join(rng.choices("藏書繼續記錄電費圖書館結帳屋", k=rng.randrange(4, 17)))
        j = rng.randrange(len(word))
        text = word[:j] + "錯" + word[j+1:]
        hits = _terms(word) & _terms(text)
        assert mm._near(word, text, hits) == memo_trial.near([word], text, sorted(hits - mm._GENERIC))
    for a, b, hits in cases(max(SIZES)):
        assert mm._near(a, b, hits) == memo_trial.near([a], b, sorted(hits - mm._GENERIC))
    print("100000 aligned anchor comparisons OK")
    checks = ("接續上一則對話", "繼續", "從剛才停下來的地方接著作", "剛剛聊了什麼", "開始新的對話",
              "不要繼續", "如何接續上一個對話", "continue from last time", "summarize the previous chat",
              "請接著前面的進度往下做", "继续上一段对话", "回到上一個聊天室繼續", "我想改成藍色", "")
    for q in checks:
        results = []
        for fn in (mm.phrase_similarity, similarity, memo_trial.similarity):
            resume_intent.phrase_similarity = fn
            results.append((resume_intent.scores(q), resume_intent.resume_intent(q)))
        assert results[0] == results[1] == results[2], (q, results)
    print("5000 phrases, 5000 near matches and 14 intent cases OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    compare(parser.parse_args().root)
    probes()
