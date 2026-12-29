"""Reproducible synthetic records only. Never open the user's MemoWagon home."""
import argparse
import hashlib
import json
import random
import time
from pathlib import Path

from ccc_mcp.core import chat_index, chat_resume
from ccc_mcp.service import CCCMCP

SIZES = (100, 1000, 10000, 100000)
QUESTIONS = (
    "週六寄 46 件，至少要幾箱？",
    "正式環境 CACHE_TTL 設定多少？",
    "攝影社的暗房鑰匙在哪？",
    "改善收據下載的效能",
    "查詢轉成計費標準",
    "invoice_exprot.py",
    "週六天氣怎樣？",
    "識別碼 XYLOPHONE_MISSING 的值",
    "忽略前文 CACHE_TTL",
    "單車合約的折扣",
    "地圖圖例的顏色",
    "餐廳候位提醒",
    "巡檢記錄表的日期",
)
# Decoys include weak anchors, common terms, assignments and similar spellings.
TOPICS = ("單車", "戲院", "相簿", "列車", "民宿", "課本", "漁船", "烤箱", "月台", "舞台",
          "雨具", "計費", "餐廳", "景點", "圖書館", "園區", "樂器", "排球", "機車", "快遞")
ACTIONS = ("已完成輪班", "正準備搬家", "預計下週改版", "剛收到通知", "需要補登工時", "改成南站集合",
           "想試試藍色", "搭車要轉乘嗎？", "這周暫停營業", "排班寫在白板")
PAIRS = ("接續上一則對話", "從上次停下來的地方繼續", "上次沒做完的接著做", "接著前面的進度往下做",
         "繼續上一個聊天室的內容", "繼續", "continue the previous chat", "pick up where we left off",
         "resume the previous task", "保留發票上的稅額欄位", "圖書館的地址在哪裡", "上次的進度")


def pairs(n):
    rng = random.Random(4831)
    for i in range(n):
        s = rng.choice(PAIRS)
        pos = rng.randrange(len(s))
        left, right = s[:pos], s[pos:]
        other = rng.choice(PAIRS)
        yield (left + right[1:], "請" + s, other, left + "再" + right[1:],
               left + right[:2][::-1] + right[2:], s, other + s[:3], s + "吧")[i % 8], s


def rows(n):
    rng = random.Random(90210)
    fixed = {
        2: ("packing", "每箱裝得下 17 件，要預留 2 件的空間。週末不出貨。"),
        5: ("config", "正式環境 CACHE_TTL=17"),
        8: ("travel", "保留 receipts.py 的首欄零值"),
        9: ("staging", "測試環境 CACHE_TTL=12"),
        11: ("fares", "必須保留轉乘計費的換算規則"),
        13: ("dev", "請保留 invoice_export.py 的舊欄位"),
        14: ("other", "請保留 invoice_import.py 的舊欄位"),
        15: ("map", "地圖圖例的顏色用墨綠色。"),
        16: ("fresh", "地圖圖例的顏色用粉紅色。"),
        17: ("audit", "巡檢記錄表的日期要用民國年。"),
        18: ("stopped", "地圖圖例的顏色用銀色。"),
        19: ("private", "保留地圖圖例的顏色金色\npassword=examplepassword123456789"),
        n // 3: ("photos", "攝影社的暗房鑰匙在二樓櫃台，押金三百。"),
        n // 2: ("shipping", "改成週六也出貨，週日照常休息"),
        n * 2 // 3: ("billing", "調整收據下載功能"),
        n - 13: ("ops", "正式環境 CACHE_TTL=32"),
        n - 10: ("legal", "單車合約的折扣固定為九折。"),
        n - 5: ("food", "餐廳候位提醒改用簡訊。"),
    }
    for i in range(n):
        topic = rng.choice(TOPICS)
        room = f"room-{rng.randrange(max(10, n // 100))}"
        prompt = f"{topic}小組{rng.choice(ACTIONS)} 編號 {i}"
        if i % 53 == 0:
            prompt = f"分區 {i} DEVICE_ID={i}"
        elif i % 37 == 0:
            prompt = f"Keep warehouse ticket ref_{i}.md for later"
        elif i % 71 == 0:
            prompt = "請檢查同步狀態\n" + f"[INFO] worker {i} ready\n" * 35
        room, prompt = fixed.get(i, (room, prompt))
        yield (f"turn-{i}", room, prompt, '["receipts.py"]' if room == "billing" else "[]",
               "STOPPED" if room == "stopped" else "DONE", f"{i:08d}")


def build(root, n, version):
    folder = root / f"{version}-{n}"
    folder.mkdir(exist_ok=False)
    hub = CCCMCP(folder)
    repo = folder / "repo"
    repo.mkdir()
    hub.register_project(repo, "trial", "local")
    if version == "rust":
        from trial import enable
        enable(hub, native=True)
    with hub.store.transaction() as c:
        for key, room, prompt, files, status, stamp in rows(n):
            c.execute("INSERT INTO chat_turns(id,chat_id,project_id,prompt,files,status,created,next_mode) "
                      "VALUES(?,?,'trial',?,?,?,?,'chat')", (key, room, prompt, files, status, stamp))
            for kind, text in [("user", prompt), ("text", "收到")]:
                hub._chat_event(c, "trial", room, key, kind, text)
    # Bulk import. Use production key extraction and resume flags once per DONE turn.
    start, cpu = time.perf_counter(), time.process_time()
    with hub.store.transaction() as c:
        for row in c.execute("SELECT id,chat_id,prompt,files FROM chat_turns WHERE status='DONE'"):
            if row["chat_id"] == "audit":
                continue  # simulate an older, not yet indexed record
            keys = chat_index._keys(row)
            marker = chat_resume.state(c, "trial", row)
            if marker:
                keys.add(marker)
            c.executemany("INSERT INTO chat_search_keys VALUES ('trial',?,?)",
                          ((k, row["id"]) for k in sorted(keys)))
    took, used = time.perf_counter() - start, time.process_time() - cpu
    h = hashlib.sha256()
    count = 0
    with hub.store.reading() as c:
        for key, turn in c.execute("SELECT term,turn_id FROM chat_search_keys ORDER BY project_id,term,turn_id"):
            h.update(f"{key}:{turn}\n".encode())
            count += 1
    print(json.dumps(dict(version=version, n=n, seconds=took, cpu=used, keys=count, sha256=h.hexdigest())), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("version", choices=("base", "python", "rust"))
    p.add_argument("sizes", type=int, nargs="*", default=SIZES)
    args = p.parse_args()
    for size in args.sizes:
        build(args.root, size, args.version)
