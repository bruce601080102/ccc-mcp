"""Classify tool-using messages offline. No inference, dynamic tool decisions or latency estimates."""
import csv
from pathlib import Path

from ccc_mcp.core.chat_brief import stated_value


def records(name):
    with Path(__file__).with_name(name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


if __name__ == "__main__":
    # The final question's sources can be checked against observed user quotes.
    # For intervening statements do not assume any earlier evidence.
    quotes = {r["id"]: r["user_facts"].split(" / ") for r in records("evidence.csv")}
    total = 0
    tools = [r for r in records("haiku.csv") if r["tools"]]
    for turn in tools:
        matches = [{"kind": "chat statement", "excerpt": text} for text in quotes[turn["id"]]
                   if turn["final"] == "1" and text]
        candidate = stated_value(turn["prompt"], matches)
        total += candidate
        print(turn["id"], turn["room"], turn["turn"], "value" if candidate else "regular", turn["prompt"])
    print("Candidate count only:", total, "/", len(tools))
