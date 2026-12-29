"""入口。check(確かめて表を作る)/ approve(人が承認する)/ export(承認した分を書き出す)。"""
import argparse
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import flow
from .check import ASK, FIX, NOTE
from .errors import StopError


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="receipt-journal", description="領収書の控えを確かめ、承認した分だけを取り込み用の CSV にします。")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, text in (("check", "控えを確かめ、確認の表を作る"), ("approve", "確認の表の内容を承認する(人が端末で打つ)"), ("export", "承認した分を CSV にする")):
        c = sub.add_parser(name, help=text)
        c.add_argument("period", help="期間。例: 2026-12")
        c.add_argument("--dir", type=Path, default=Path("."), help="作業フォルダ(books.toml のある所)")
        if name == "approve":
            c.add_argument("--by", required=True, help="承認する人の名前")
    a = p.parse_args(argv)
    try:
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", a.period):
            raise StopError("期間は 2026-12 の形で書いてください。")
        return {"check": _check, "approve": _approve, "export": _export}[a.cmd](a)
    except StopError as e:
        print(f"止めました: {e}", file=sys.stderr)
        return 2
    except PermissionError as e:
        print(f"止めました: {Path(e.filename or '').name} を開けません。Excel で開いていたら、閉じてからやりなおしてください。", file=sys.stderr)
        return 2


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _check(a) -> int:
    s = flow.do_check(a.dir, a.period)
    rs = s.receipts
    print(f"領収書 {len(rs)} 枚を確かめました。" + (f"(ほかに処理済み {s.skipped} 枚)" if s.skipped else ""))
    fix = sum(r.has(FIX) for r in rs)
    ask = sum(r.has(ASK) and not r.has(FIX) for r in rs)
    print(f"  直す {fix} 枚 / 要確認 {ask} 枚 / そのほか {len(rs) - fix - ask} 枚")
    print("  科目: " + " / ".join(f"{k} {v}" for k, v in Counter(r.source or "候補なし" for r in rs).items()))
    for r in rs:
        codes = [i.code for i in r.issues if i.level != NOTE]
        if codes:
            print(f"  - {r.name}: {' '.join(codes)}")
    if s.changed:
        print(f"  表の緑でない欄が書きかえられていたので、元に戻しました。決定も書きなおしてください: {'・'.join(s.changed)}")
    again = sum(not s.of(row).verdict and (row.receipt.name, row.n) in s.before for row in s.table)
    if again:
        print(f"  決め直しが {again} 行あります。領収書・控え・設定が変わったためです。前の決定は、表の「前の決定(参考)」にあります。")
    rest = flow.left(s)
    print(f"確認の表: {s.out / 'review.xlsx'}")
    print(f"決定が要るもの: {len(rest)} 枚" if rest else "決定は、すべてそろっています。")
    return 1 if rest else 0


def _approve(a) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise StopError("承認は、人が端末で自分で打ってください。ほかのプログラムや AI からは受け付けません。")
    if not a.by.strip():
        raise StopError("承認する人の名前を書いてください。")
    s = flow.look(a.dir, a.period)
    flow.ready(s)
    js = flow.journal(s)
    print(f"{a.period}: 採用 {len(s.those('採用'))} 枚・{len(js)} 行 / 保留 {len(s.those('保留'))} / 手入力 {len(s.those('手入力'))} / 除外 {len(s.those('除外'))}")
    print("手入力と除外は、書き出したあと、もう出てきません。迷うものは保留にします。")
    if input("確認の表を領収書と見比べましたか。承認するなら、期間をもう一度打ってください: ").strip() != a.period:
        raise StopError("承認しませんでした。")
    flow.do_approve(a.dir, a.period, a.by.strip(), _now(), flow.bundle(s))
    print("承認を記録しました。次は export です。")
    return 0


def _export(a) -> int:
    path, n, m, _ = flow.do_export(a.dir, a.period, _now())
    print(f"書き出しました: {path}(領収書 {m} 枚・{n} 行)")
    print("金額の合計が、領収書の合計と同じことを確かめました。")
    return 0
