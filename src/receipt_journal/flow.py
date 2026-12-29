"""確認・承認・書き出しの流れ。状態は持たず、毎回ファイルと記録から計算しなおす。"""
import csv
import io
import json
import os
from dataclasses import dataclass
from pathlib import Path

from . import check, review, runlog
from .check import ASK, FIX, sha
from .config import Books, load as load_books
from .errors import StopError
from .review import DROP, HAND, HOLD, TAKE, VERDICTS, Decision


@dataclass
class State:
    root: Path
    period: str
    books: Books
    receipts: list
    table: list  # 確認の表の行(いまの計算)
    skipped: int
    decisions: dict
    before: dict
    changed: tuple
    missing: int  # いまの内容が、確認の表に載っていない行の数
    entries: list

    @property
    def log(self):
        return self.root / "work" / "log.jsonl"

    @property
    def out(self):
        return self.root / "out" / self.period

    def of(self, row) -> Decision:
        return self.decisions.get(row.id, Decision())

    def verdict(self, r) -> str:
        return next(self.of(row).verdict for row in self.table if row.receipt is r)

    def those(self, *verdicts) -> list:
        return [r for r in self.receipts if self.verdict(r) in verdicts]


def look(root: Path, period: str) -> State:
    books = load_books(root / "books.toml")
    entries = runlog.read_log(root / "work" / "log.jsonl")
    done, past = set(), set()
    for e in entries:
        if e.event == "exported":
            done |= set(e.data["done"])
            past |= set(e.data["likes"])
    rs, skipped = check.load(root, period, books, done, past)
    table = review.rows(rs, books)
    w = review.read(root / "out" / period / "review.xlsx", table)
    missing = sum(row.id not in w.decisions and row.receipt.name not in w.changed for row in table)
    return State(root, period, books, rs, table, skipped, w.decisions, w.before, w.changed, missing, entries)


def left(s: State) -> list[tuple[str, str]]:
    """承認の前に残っていること。(領収書, 何をするか)"""
    out = []
    for r in s.receipts:
        ds = [s.of(row) for row in s.table if row.receipt is r]
        what = _left(s, r, ds)
        if what:
            out.append((r.name, what))
    return out


def _left(s: State, r, ds) -> str:
    verdicts = {d.verdict for d in ds}
    if "" in verdicts:
        return "領収書と見比べて、決定を書いてください"
    if verdicts - set(VERDICTS):
        return f"決定は、{'・'.join(VERDICTS)} のどれかにしてください"
    if len(verdicts) > 1:
        return "同じ領収書の行は、決定をそろえてください"
    if verdicts != {TAKE}:
        return ""
    if r.has(FIX):
        return "直すところがあるので、採用できません。控えを直すか、保留・手入力・除外にしてください"
    for d in ds:
        if d.account and d.account not in s.books.accounts:
            return "科目(決定)が、設定の科目にありません"
        if d.credit and d.credit not in s.books.payments.values():
            return "支払(決定)が、設定にありません"
        if not (d.account or r.account):
            return "科目(決定)を選んでください"
        if not (d.credit or r.credit):
            return "支払(決定)を選んでください"
        if r.has(ASK) and not d.memo:
            return "要確認を採用するときは、確認メモを書いてください"
    return ""


def bundle(s: State) -> str:
    """承認が付く版。行の番号に、画像・控え・候補・見ることが入っているので、どれが変わっても変わる。"""
    body = [s.period, sha(s.books.raw), [[row.receipt.name, row.id, *vars(s.of(row)).values()] for row in s.table]]
    return sha(json.dumps(body, ensure_ascii=False).encode())


def journal(s: State) -> list[dict]:
    out = []
    for row in s.table:
        d, r = s.of(row), row.receipt
        if d.verdict != TAKE:
            continue
        x = r.reading
        out.append({
            # 表に無い税率を人が採用したときは、税区分をこちらで名づけず、空のまま出す
            "date": x.date.isoformat(), "debit": d.account or r.account, "tax_class": row.shown[7], "amount": row.line.gross,
            "tax": row.line.tax, "credit": d.credit or r.credit, "issuer": x.issuer, "items": x.items,
            "registration_no": x.registration_no, "receipt": r.name, "memo": d.memo,
        })
    return out


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
        return "'" + v
    return str(v)


def to_csv(s: State, js: list[dict]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([h for h, _ in s.books.columns])
    for j in js:
        row = [_cell(j[f]) for _, f in s.books.columns]
        try:
            "".join(row).encode(s.books.encoding)
        except UnicodeEncodeError:
            raise StopError(f"{j['receipt']} に、{s.books.encoding} で書けない文字があります。設定の encoding を変えるか、控えの文字を見てください。") from None
        w.writerow(row)
    return buf.getvalue().encode(s.books.encoding)


def do_check(root: Path, period: str) -> State:
    s = look(root, period)
    review.write(s.out / "review.xlsx", s.table, s.books, s.decisions, s.before)
    return s


def ready(s: State):
    if not s.receipts:
        raise StopError(f"出すものがありません。{s.period} の領収書は、すべて処理が済んでいます(書き出し・手入力・除外 {s.skipped} 枚)。")
    if s.changed:
        raise StopError(f"確認の表の、緑でない欄が書きかえられています: {'・'.join(s.changed[:10])}。金額や日付を直すなら、表ではなく控えを直します。check をやりなおすと、元の値に戻ります。")
    if s.missing:
        raise StopError(f"確認の表が、いまの内容と違います({s.missing} 行)。領収書・控え・設定のどれかが変わりました。check をやりなおして、表を見てください。")
    rest = left(s)
    if rest:
        head = "\n".join(f"- {n}: {t}" for n, t in rest[:10])
        raise StopError(f"まだ決まっていない領収書が {len(rest)} 枚あります。\n{head}" + ("\n- ほか" if len(rest) > 10 else ""))


def do_approve(root: Path, period: str, by: str, at: str, expect: str) -> runlog.Entry:
    """expect は、人が画面で見た版。見てから打つまでの間に変わっていたら、承認しない。"""
    s = look(root, period)
    ready(s)
    b = bundle(s)
    if b != expect:
        raise StopError("画面に出したあとで、領収書・控え・決定・設定のどれかが変わりました。もう一度 approve をやりなおしてください。")
    return runlog.append(s.log, at=at, job=period, event="approved", bundle=b,
                         data={"by": by, **{k: len(s.those(v)) for k, v in (("take", TAKE), ("hold", HOLD), ("hand", HAND), ("drop", DROP))}})


def do_export(root: Path, period: str, at: str) -> tuple[Path, int, int, int]:
    s = look(root, period)
    ready(s)
    b = bundle(s)
    mine = [e for e in s.entries if e.job == period]
    if not mine or mine[-1].event != "approved" or mine[-1].bundle != b:
        raise StopError("いまの内容は、まだ承認されていません。承認のあとで何かを直したときも、承認は取り直しです。人が端末で approve を打ってください。")
    js, taken = journal(s), s.those(TAKE)
    if not js:
        raise StopError("採用した領収書がありません。書き出すものがありません。")
    total = sum(j["amount"] for j in js)
    if total != sum(r.reading.total for r in taken):
        raise StopError("書き出す金額の合計が、領収書の合計と合いません。書き出しを止めました。")
    data = to_csv(s, js)
    number = sum(e.event == "exported" for e in mine) + 1
    path = s.out / f"journal_{number:02}.csv"
    if path.exists() and path.read_bytes() != data:
        # 記録が古い控えに戻された、など。もう取り込んだ CSV かもしれないので、上書きしない
        raise StopError(f"記録に無い {path.name} が、もうあります。会計ソフトに取り込んでいないかを確かめて、別の場所に移してから、やりなおしてください。")

    def put(entries):
        if len(entries) != len(s.entries):
            raise StopError("書き出しの途中で、記録が増えました。もう一度やりなおしてください。")
        # 記録より先に置く。ここで止まっても、記録が無いので、次の実行が同じ中身で作りなおす
        _place(path, data)
        # 除外や手入力の理由は表にしか無い。次の check で消えるので、その時の表を残す
        _place(s.out / f"review_{number:02}.xlsx", (s.out / "review.xlsx").read_bytes())

    over = s.those(TAKE, HAND, DROP)  # 保留は残す
    runlog.append(s.log, at=at, job=period, event="exported", bundle=b, guard=put, data={
        "number": number, "done": sorted({h for r in over for h in (r.image, r.control) if h}),
        "likes": sorted({r.like() for r in s.those(TAKE, HAND) if r.like()}), "csv_sha256": sha(data),
    })
    return path, len(js), len(taken), total


def _place(path: Path, data: bytes):
    tmp = path.with_name("." + path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
