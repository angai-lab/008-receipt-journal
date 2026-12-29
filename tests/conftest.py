import json
import shutil
from pathlib import Path

import pytest

from receipt_journal import flow, review

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "sample-data"
TRUTH = json.loads((SAMPLE / "truth.json").read_text(encoding="utf-8"))
ITEMS = {"r12": "名刺 100枚 3名分", "r22": "新聞 4月分 定期購読"}


def control(period, rid, **over):
    """正解から控えを作る。AI の読み取りが全部正しかったときの形。"""
    t = TRUTH[period][rid]
    d = {**t["reading"], "items": ITEMS.get(rid, "品名"), "suggestion": None, "unread": []}
    if t["source"] == "AIの案":
        d["suggestion"] = {"account": t["account"], "reason": "見本"}
    return {**d, **over}


class Desk:
    def __init__(self, root):
        self.root = root
        shutil.copy(SAMPLE / "books.toml", root / "books.toml")

    def put(self, period, rid, image=None, **over):
        box, rd = self.root / "inbox" / period, self.root / "readings" / period
        box.mkdir(parents=True, exist_ok=True); rd.mkdir(parents=True, exist_ok=True)
        (box / f"{rid}.jpg").write_bytes(image if image is not None else (SAMPLE / "inbox" / period / f"{rid}.jpg").read_bytes())
        self.write(period, rid, control(period, rid, **over))

    def write(self, period, rid, data):
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        (self.root / "readings" / period / f"{rid}.jpg.json").write_bytes(raw)

    def full(self, period):
        for rid in TRUTH[period]:
            self.put(period, rid)
        return self

    def look(self, period="2026-12"):
        return flow.look(self.root, period)

    def codes(self, period="2026-12"):
        return {r.name[:-4]: sorted(i.code for i in r.issues) for r in self.look(period).receipts}

    def decide(self, period="2026-12", **by_id):
        """by_id: r01=Decision(...)。書かない領収書は、採用・メモあり・足りない欄は埋める。"""
        s = flow.do_check(self.root, period)
        kept = {}
        for row in s.table:
            r, rid = row.receipt, row.receipt.name.split(".")[0]
            kept[row.id] = by_id.get(rid) or review.Decision("採用", "" if r.account else "消耗品費", "" if r.credit else "現金", "見た")
        review.write(s.out / "review.xlsx", s.table, s.books, kept, {})

    def approve(self, period="2026-12"):
        return flow.do_approve(self.root, period, "経理 花子", "2027-01-05T10:00:00+09:00", flow.bundle(self.look(period)))

    def export(self, period="2026-12"):
        return flow.do_export(self.root, period, "2027-01-05T10:05:00+09:00")


@pytest.fixture
def desk(tmp_path):
    return Desk(tmp_path)
