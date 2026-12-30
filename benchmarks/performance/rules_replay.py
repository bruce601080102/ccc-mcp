"""Offline ablation with the same recorded user messages and baseline assistant replies."""
import csv
import statistics
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from rules_haiku import PROJECT_RULE, TOPICS

from ccc_mcp.core import recall
from ccc_mcp.core.chat_index import index_turn
from ccc_mcp.service import CCCMCP

EXPECTED = {
    "freight": (["24 件", "3 件", "週六也出貨"], ["18 件"]),
    "refund": (["28 元", "最低 0 元"], ["12 元"]),
    "rollout": (["27 分鐘", "4 分鐘"], ["12 分鐘"]),
    "poster": (["青綠色", "手寫體"], ["橘色", "深藍色"]),
}


def compare(hub, query):
    rows = []
    for _ in range(31):
        start = time.perf_counter_ns()
        refs = recall.recall(hub, "demo", query, omit_chat="3")
        rows.append((time.perf_counter_ns() - start) / 1e6)
    return round(statistics.median(rows[1:]), 4), " | ".join(r["excerpt"] for r in refs)


def run(folder, topic, records):
    hub = CCCMCP(folder / "home")
    repo = folder / "repo"
    repo.mkdir()
    hub.register_project(repo, "demo", "local")
    cold_ms, empty = compare(hub, records[0]["prompt"])
    assert not empty
    if topic == "poster":
        hub.save_project_memory("demo", hub.latest("demo")["version"], {"rules": [{"text": PROJECT_RULE}]})
    with hub.store.transaction() as conn:
        for i, row in enumerate(records[:-1]):
            conn.execute("INSERT INTO chat_turns(id,chat_id,project_id,prompt,files,status,created,next_mode) "
                         "VALUES(?,?,'demo',?,'[]','DONE',?,'chat')",
                         (str(i), row["room"], row["prompt"], f"{i:05d}"))
            hub._chat_event(conn, "demo", row["room"], str(i), "text", row["answer"])
            index_turn(conn, "demo", str(i))
    variants = {"base": nullcontext()}
    if hasattr(recall, "ActiveRules"):
        original = recall._records

        def no_project(*args, **kwargs):
            return (r for r in original(*args, **kwargs) if r[0] != "project rule")

        # Disable one component at a time in this offline process only.
        variants = {
            "full": nullcontext(),
            "no-project": patch.object(recall, "_records", no_project),
            "no-revisions": patch.object(recall.ActiveRules, "prioritize",
                                         lambda self, ranked, tokenize: sorted(
                                             ranked, key=lambda r: r[4] not in ("decision", "project rule"))),
        }
    for mode, context in variants.items():
        with context:
            cost, text = compare(hub, records[-1]["prompt"])
            wanted, excluded = EXPECTED[topic]
            passed = all(s in text for s in wanted) and not any(s in text for s in excluded)
            print(topic, mode, int(passed), cold_ms, cost, text, sep="\t")


if __name__ == "__main__":
    with Path(__file__).with_name("rules-haiku.csv").open(encoding="utf-8") as f:
        data = [row for row in csv.DictReader(f) if row["version"] == "base"]
    for name in TOPICS:
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp), name, [r for r in data if r["topic"] == name])
