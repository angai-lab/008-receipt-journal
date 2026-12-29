"""設定(books.toml)。税率・科目・支払方法は会社と時期で変わるので、プログラムに書かずここから読む。"""
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .errors import StopError

FIELDS = {"date", "debit", "tax_class", "amount", "tax", "credit", "issuer", "items", "registration_no", "receipt", "memo"}


@dataclass(frozen=True)
class Rate:
    rate: int
    start: date
    end: date
    tax_class: str
    check: str


@dataclass(frozen=True)
class Rule:
    issuer: str
    items: str
    account: str


@dataclass(frozen=True)
class Books:
    accounts: tuple
    rates: tuple
    rules: tuple
    payments: dict
    encoding: str
    columns: tuple
    raw: bytes


def load(path: Path) -> Books:
    try:
        raw = path.read_bytes()
        d = tomllib.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        raise StopError(f"設定がありません: {path}。見本の books.toml を写して作ってください。") from None
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise StopError(f"設定を読めません: {path.name}({e})。") from None
    try:
        accounts = tuple(_text(a) for a in d["accounts"])
        rates = tuple(
            Rate(_int(r["rate"]), _date(r["from"]), _date(r.get("to", date.max)), _text(r["tax_class"]), str(r.get("check", "")))
            for r in d["tax_rates"]
        )
        rules = tuple(Rule(str(r.get("issuer", "")).strip(), str(r.get("items", "")).strip(), _text(r["account"])) for r in d.get("rules", []))
        payments = {str(k): _text(v) for k, v in d["payments"].items()}
        encoding = d["export"]["encoding"]
        columns = tuple((_text(h), _text(f)) for h, f in d["export"]["columns"])
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise StopError(f"設定 {path.name} の項目が足りないか、形が違います: {e}。見本の books.toml と見比べてください。") from None
    for r in rules:
        if r.account not in accounts:
            raise StopError(f"設定 {path.name}: 決まりの科目「{r.account}」が、accounts にありません。")
        if not (r.issuer or r.items):
            raise StopError(f"設定 {path.name}: 決まり({r.account})に、issuer か items を書いてください。空だと全部に当たります。")
    if encoding not in ("utf-8-sig", "utf-8", "cp932"):
        raise StopError(f"設定 {path.name}: encoding は utf-8-sig・utf-8・cp932 のどれかにしてください。")
    unknown = [f for _, f in columns if f not in FIELDS]
    if unknown or "amount" not in {f for _, f in columns}:
        raise StopError(f"設定 {path.name}: columns の中身が違います({'・'.join(unknown) or 'amount が無い'})。使えるのは {'・'.join(sorted(FIELDS))}。")
    for i, a in enumerate(rates):
        if a.start > a.end:
            raise StopError(f"設定 {path.name}: 税率 {a.rate}% の from が to より後です。")
        for b in rates[i + 1:]:
            if a.rate == b.rate and a.start <= b.end and b.start <= a.end:
                raise StopError(f"設定 {path.name}: 税率 {a.rate}% の期間が重なっています。")
    return Books(accounts, rates, rules, payments, encoding, columns, raw)


def _text(v) -> str:
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"文字が要る所に {v!r}")
    return v


def _int(v) -> int:
    if type(v) is not int:
        raise ValueError(f"整数が要る所に {v!r}")
    return v


def _date(v) -> date:
    if type(v) is not date:
        raise ValueError(f"日付が要る所に {v!r}")
    return v
