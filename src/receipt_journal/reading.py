"""AI が写した控え(JSON)を受け取る。形が違うものは、推測で直さず返す。"""
import json
from dataclasses import dataclass
from datetime import date

TOP = {"issuer", "registration_no", "date", "total", "payment", "items", "lines", "suggestion", "unread"}
LINE = {"rate", "amount", "amount_kind", "tax"}
KINDS = ("税込", "税抜")
# 空欄には「印字が無い」と「読めなかった」がある。後ろのほうを書く欄(unread)に使える名前
NAMES = {"issuer": "店の名前", "registration_no": "登録番号", "date": "日付", "total": "合計", "payment": "支払方法", "items": "内容",
         "rate": "税率", "amount": "対象額", "amount_kind": "税込か税抜か", "tax": "税額"}


@dataclass(frozen=True)
class Line:
    rate: int | None
    amount: int | None
    kind: str | None
    tax: int | None

    @property
    def gross(self) -> int | None:
        """税込の額。税抜なのに税額の印字が無いときは、計算で埋めずに None。"""
        if self.amount is None or self.kind is None:
            return None
        if self.kind == "税込":
            return self.amount
        return None if self.tax is None else self.amount + self.tax

    def tax_range(self) -> tuple[int, int] | None:
        """端数の扱いは店ごとに違うので、切り捨てから切り上げまでを正しいとみなす。"""
        if self.amount is None or self.rate is None or self.kind is None:
            return None
        den = 100 + self.rate if self.kind == "税込" else 100
        num = self.amount * self.rate
        return num // den, -(-num // den)


@dataclass(frozen=True)
class Reading:
    issuer: str | None
    registration_no: str | None
    date: date | None
    total: int | None
    payment: str | None
    items: str | None
    lines: tuple
    account: str | None
    reason: str | None
    unread: tuple = ()


def _no_twins(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("同じ項目が2回あります")
    return dict(pairs)


def parse(raw: bytes) -> Reading:
    """読めなければ ValueError。文に、控えの中の値を入れない(画面に出るため)。"""
    try:
        d = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_no_twins)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("JSON として読めません") from None
    _keys(d, TOP, "控え")
    if not isinstance(d["lines"], list):
        raise ValueError("lines が並びではありません")
    lines = []
    for n, x in enumerate(d["lines"], 1):
        _keys(x, LINE, f"lines の{n}行目")
        kind = _str(x["amount_kind"], "amount_kind")
        if kind not in (*KINDS, None):
            raise ValueError("amount_kind は 税込 か 税抜 にします")
        lines.append(Line(_int(x["rate"], "rate"), _int(x["amount"], "amount"), kind, _int(x["tax"], "tax")))
    unread = d["unread"]
    if not isinstance(unread, list) or any(not isinstance(u, str) or u not in NAMES for u in unread):
        raise ValueError("unread には、読めなかった項目の名前だけを並べます")
    for u in unread:
        if all(x[u] is not None for x in ([d] if u in d else d["lines"])):
            raise ValueError("unread に書いた項目に、値が入っています")
    s = d["suggestion"]
    if s is not None:
        _keys(s, {"account", "reason"}, "suggestion")
    day = _str(d["date"], "date")
    if day is not None:
        try:
            if len(day) != 10:
                raise ValueError
            day = date.fromisoformat(day)
        except ValueError:
            raise ValueError("date は 2026-12-03 の形にします") from None
    return Reading(
        _str(d["issuer"], "issuer"), _str(d["registration_no"], "registration_no"), day, _int(d["total"], "total"),
        _str(d["payment"], "payment"), _str(d["items"], "items"), tuple(lines),
        _str(s["account"], "account") if s else None, _str(s["reason"], "reason") if s else None, tuple(unread),
    )


def _keys(d, want, where):
    if not isinstance(d, dict):
        raise ValueError(f"{where} の形が違います")
    if set(d) != want:
        diff = sorted(want - set(d))
        raise ValueError(f"{where} の項目が違います({'足りない: ' + '・'.join(diff) if diff else '決めていない項目があります'})")


def _int(v, name):
    # bool は int の一種。true が 1 円にならないように、型そのもので見る
    if v is not None and type(v) is not int:
        raise ValueError(f"{name} は、整数か null にします")
    return v


def _str(v, name):
    if v is not None and not isinstance(v, str):
        raise ValueError(f"{name} は、文字か null にします")
    # 制御文字は Excel に書けず、壊れた文字は記録に書けない。どちらも読み取りの失敗なので返す
    if v and any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in v):
        raise ValueError(f"{name} に、使えない文字があります(改行も入れません)")
    return v.strip() or None if v else None
