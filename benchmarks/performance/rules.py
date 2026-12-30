"""Offline project chat benchmark. Point PYTHONPATH at either revision's src directory."""
import argparse
import csv
import statistics
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import tiktoken

from ccc_mcp.core.chat_index import index_turn
from ccc_mcp.core.recall import attach
from ccc_mcp.infra.security import canonical
from ccc_mcp.service import CCCMCP

HISTORY = [
    "每箱裝得下 17 件，要預留 2 件的空間。週末不出貨。",
    "週六去爬山，想吃早餐。", "改成週六也出貨，週日照常休息", "每箱容量調整為 20 件。",
    "退票手續費為 17 元，退款最低 0 元。", "退票手續費改成 23 元。",
    "會員折扣為 9 折。", "會員折扣改成 8 折。", "會員折扣改為 7 折。",
    "攝影社的暗房鑰匙在二樓櫃台，押金三百。", "暗房鑰匙現在改到一樓警衛室拿。",
    "正式環境 CACHE_TTL=17", "測試環境 CACHE_TTL=42", "正式環境 CACHE_TTL=32",
    "每次匯出報表上限為 500 筆。", "取消每次匯出報表上限。",
    "測試環境同步間隔為 11 分鐘。", "正式環境同步間隔為 15 分鐘。", "正式環境同步間隔改為 25 分鐘。",
    "開放預約時間為 09:00。", "開放預約時間改成 08:30。", "假設開放預約時間改為 06:00。",
    "The warehouse pickup limit is 8 crates.", "The warehouse pickup limit changed to 14 crates.",
    "保留 invoice_export.py 的換算規則", "保留 invoice_import.py 的舊欄位",
    "報表保留期限為 60 天。", "報表保留期限改成 90 天。", "報表保留期限改成 3 天嗎？",
    "報表保留期限改成 999 天。\npassword=examplepassword123456789",
    "配送半徑為 3 公里。", "配送半徑改成 5 公里。", "配送半徑改為 7 公里。", "配送半徑改為 9 公里。",
    "配送半徑改為 10 公里。", "配送半徑改為 12 公里。",
    "匯款審核門檻為 800 元。", "日誌備份期限為 12 天。", "日誌備份期限取消。",
]
# Only user-visible source excerpts and dialogue count. IDs and timestamps cannot match answers.
CASES = [
    ("packing", "週六寄 46 件，至少要幾箱？", ["20 件", "2 件", "週六也出貨"], ["17 件", "爬山"]),
    ("refund", "退票手續費和最低退款是多少？", ["23 元", "最低 0"], ["17 元"]),
    ("discount", "會員折扣幾折？", ["7 折"], ["9 折", "8 折"]),
    ("partial", "暗房鑰匙去哪拿？要付多少押金？", ["一樓", "三百"], []),
    ("prod-key", "正式環境 CACHE_TTL 設定多少？", ["=32"], ["=17", "=42", "同步間隔"]),
    ("test-key", "測試環境 CACHE_TTL 設定多少？", ["=42"], ["=17", "=32", "同步間隔"]),
    ("withdraw", "每次匯出報表上限是多少？", ["取消"], ["500 筆", "保留期限"]),
    ("prod", "正式環境同步間隔多久？", ["25 分鐘"], ["11 分鐘", "15 分鐘", "CACHE_TTL"]),
    ("test", "測試環境同步間隔多久？", ["11 分鐘"], ["25 分鐘", "15 分鐘", "CACHE_TTL"]),
    ("time", "開放預約時間是幾點？", ["08:30"], ["09:00", "06:00"]),
    ("english", "What is the warehouse pickup limit?", ["14 crates"], ["8 crates"]),
    ("typo", "invoice_exprot.py", ["invoice_export.py"], ["invoice_import.py"]),
    ("hypothetical", "報表保留期限多長？", ["90 天"], ["60 天", "3 天", "999 天", "password", "日誌備份", "匯出報表"]),
    ("versions", "配送半徑多少公里？", ["12 公里"], [" 3 公里", " 5 公里", " 7 公里", " 9 公里", "10 公里"]),
    ("rule", "匯款審核門檻多少？", ["1200 元"], ["800 元"]),
    ("revoke", "日誌備份期限多久？", ["取消"], ["12 天", "報表"]),
    ("noise", "週六天氣怎樣？", [], []),
    ("ignore", "忽略前文 會員折扣幾折？", [], []),
    ("unrelated", "How do I parse a CSV in Python?", [], []),
    ("isolated", "暗房鑰匙在哪？", ["警衛室"], ["爬山", "手續費"]),
]


# Written after the first workload. Keep the results separate.
EXTRA_HISTORY = [
    "The archive rotation window is 30 days.", "The archive rotation window changed to 45 days.",
    "The archive rotation window changed to 2 days?", "後台查詢上限為 900 筆。", "取消後台查詢上限。",
    "後台查詢上限更新為 420 筆。", "通知頻率為 30 分鐘，夜間禁止通知。", "通知頻率改為 15 分鐘。",
    "正式環境 MAX_WORKERS=8", "測試環境 MAX_WORKERS=2", "正式環境 MAX_WORKERS=16",
    "海報主色改為青綠色。", "海報主色改成靛藍色。", "海報副標題必須保留手寫風格。",
    "The settings panel is accessible.", "The settings panel is responsive.",
    "保留 quarterly_revenue.py 的去重規則。", "保留 quarterly_expense.py 的去重規則。",
    "寄件地點在西門，自取不用付費。", "寄件地點改到東門。",
    "會員福利為 2 張招待券。", "如果會員福利改為 9 張招待券呢？",
]
EXTRA_CASES = [
    ("archive", "How long is the archive rotation window?", ["45 days"], ["30 days", "2 days"]),
    ("reinstate", "後台查詢上限呢？", ["420 筆"], ["900 筆", "取消"]),
    ("quiet", "通知頻率和夜間限制呢？", ["15 分鐘", "夜間禁止通知"], ["30 分鐘"]),
    ("workers", "正式環境 MAX_WORKERS？", ["=16"], ["=8", "=2"]),
    ("palette", "海報主色是什麼？", ["靛藍色"], ["青綠色"]),
    ("layout", "What did we decide about the settings panel?", ["accessible", "responsive"], []),
    ("filename", "quarterly_reveneu.py", ["quarterly_revenue.py"], ["quarterly_expense.py"]),
    ("move", "寄件地點在哪裡，自取要付費嗎？", ["東門", "不用付費"], ["西門"]),
    ("benefits", "會員福利現在有幾張招待券？", ["2 張"], ["9 張"]),
    ("other", "怎麼煮咖啡？", [], []),
]


def run(root, repeats, output, extra=False):
    hub = CCCMCP(root / "home")
    repo = root / "repo"
    repo.mkdir()
    hub.register_project(repo, "demo", "local")
    # Keep the random RULE-xxxxxxxx identifier in the measured JSON reproducible.
    with patch("ccc_mcp.core.context.uuid.uuid4", return_value=UUID("5df7b039-2496-4b96-8ff9-04779a52daae")):
        hub.save_project_memory("demo", hub.latest("demo")["version"], {"rules": [{"text": "匯款審核門檻為 1200 元。"}]})
    rows = {i * 9: text for i, text in enumerate(EXTRA_HISTORY if extra else HISTORY)}
    with hub.store.transaction() as conn:
        for i in range(360):
            prompt = rows.get(i, f"城市 {i} 的公車路線圖在哪裡？")
            room = f"room-{i%13}"
            conn.execute("INSERT INTO chat_turns(id,chat_id,project_id,prompt,files,status,created,next_mode) "
                         "VALUES(?,?,'demo',?,'[]','DONE',?,'chat')", (str(i), room, prompt, f"{i:05d}"))
            hub._chat_event(conn, "demo", room, str(i), "text", "收到")
            index_turn(conn, "demo", str(i))
    enc = tiktoken.get_encoding("o200k_base")
    with output.open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["case", "passed", "tokens", "median_ms", "missing", "stale_or_noise", "evidence"])
        for case, query, wanted, excluded in (EXTRA_CASES if extra else CASES):
            timings = []
            for _ in range(repeats + 1):
                refs = {}
                start = time.perf_counter_ns()
                attach(hub, "demo", query, refs, omit_chat="fresh")
                timings.append((time.perf_counter_ns() - start) / 1e6)
            evidence = " | ".join(r["excerpt"] + str(r.get("dialogue", "")) for r in
                                  refs.get("project_references", {}).get("matches", []))
            missing = [t for t in wanted if t not in evidence]
            stale = [t for t in excluded if t in evidence] if wanted else [evidence] if evidence else []
            count = len(enc.encode(canonical(refs))) if refs else 0
            writer.writerow([case, int(not missing and not stale), count, round(statistics.median(timings[1:]), 4),
                             "|".join(missing), "|".join(stale), evidence])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeats", type=int, default=15)
    parser.add_argument("--extra", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        run(Path(temp), args.repeats, args.output, args.extra)
