"""Frozen inputs shared by all runners. Only questions, not scoring keys, go to chat."""
import csv
from pathlib import Path

PATH = Path(__file__).with_name("cases.psv")
with PATH.open(encoding="utf-8", newline="") as stream:
    CASES = list(csv.DictReader(stream, delimiter="|"))
assert len(CASES) == len({r["topic"] for r in CASES}) == len({r["question"] for r in CASES}) == 100
assert all(None not in r and r["expected"] and r["history"] and r["question"] for r in CASES)
# On these turns the new room starts off topic before coming back to the earlier project.
ASIDES = [
    "桔子英文怎麼說？一句就好。", "想一句春天的短詩。", "下午茶吃什麼？只給一個建議。",
    "水結冰會膨脹嗎？簡單說。", "用一句話形容雨天。", "晚安怎麼翻成法文？",
    "幫一隻小狗取個名字。只回名字。", "端午節吃什麼？一句就好。", "藍色和黃色混合會是什麼色？",
    "寫一句生日祝福。"
]


def rooms(n):
    case = CASES[n-1]
    sequence = [room.split("~~") for room in case["history"].split("//")]
    intro = [ASIDES[(n-41)//3]] if n in range(41, 71, 3) else []
    return sequence + [intro + [case["question"]]]


def grade(case, evidence):
    missing = [v for v in case["include"].split(";") if v and v not in evidence]
    excess = [v for v in case["exclude"].split(";") if v and v in evidence]
    return ";".join(missing), ";".join(excess)
