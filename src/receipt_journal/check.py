"""領収書と控えを確かめ、仕訳の候補を作る。§3・§4。"""
import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from . import reading as rd
from .config import Books
from .errors import StopError

FIX, ASK, NOTE = "直す", "要確認", "お知らせ"
LEVEL = {
    **dict.fromkeys(("NO_READING", "NO_RECEIPT", "BAD_READING", "BLANK", "SUM", "NEGATIVE"), FIX),
    **dict.fromkeys(("TAX", "RATE", "RATE_CHECK", "UNREAD", "REG_FORM", "PERIOD", "DUP_FILE", "DUP_LIKE", "DUP_PAST", "RULES_CONFLICT", "PAYMENT"), ASK),
    **dict.fromkeys(("REG_NONE", "TAX_NONE"), NOTE),
}
IMAGES = {".jpg", ".jpeg", ".png", ".pdf", ".webp", ".heic"}


@dataclass(frozen=True)
class Issue:
    code: str
    text: str

    @property
    def level(self):
        return LEVEL[self.code]


@dataclass
class Receipt:
    name: str
    image: str | None = None  # 画像のハッシュ
    control: str | None = None  # 控えのハッシュ
    reading: rd.Reading | None = None
    issues: list = field(default_factory=list)
    account: str = ""
    source: str = ""
    credit: str = ""

    def add(self, code, text):
        self.issues.append(Issue(code, text))

    def has(self, level):
        return any(i.level == level for i in self.issues)

    def like(self) -> str | None:
        """日付と合計が同じかを比べる鍵。記録に中身を残さないためハッシュにする。

        店の名前は入れない。レシートと手書きの領収証では、同じ店でも名前の書き方が違い、二重を見のがすため。
        """
        r = self.reading
        if not r or None in (r.date, r.total):
            return None
        return sha(f"{r.date}|{r.total}".encode())


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def key(text) -> str:
    """名前を比べるための形。全角半角と空白の違いだけを外す。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "")).casefold()


def files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    ps = sorted(p for p in folder.iterdir() if not p.name.startswith("."))
    for p in ps:
        # 黙って飛ばすと、抜けに気づけない
        if p.is_symlink() or not p.is_file():
            raise StopError(f"{folder.parent.name}/{folder.name} の中に、フォルダかリンクがあります: {p.name}。領収書は、このフォルダに直接置いてください。")
    return ps


def plain(name: str) -> str:
    """Mac は「ガ」を2文字に分けて持つことがある。見た目が同じ名前を、同じとみなすためにそろえる。"""
    return unicodedata.normalize("NFC", name)


def load(root: Path, period: str, books: Books, done: set, past: set) -> tuple[list[Receipt], int]:
    """戻り値は、これから扱う領収書と、もう書き出した枚数。"""
    inbox = files(root / "inbox" / period)
    if not inbox:
        raise StopError(f"領収書がありません: inbox/{period}。画像か PDF を置いてください。")
    readings = {plain(p.name): p for p in files(root / "readings" / period)}
    out, skipped = [], 0
    for p in inbox:
        if p.suffix.lower() not in IMAGES:
            raise StopError(f"領収書として扱えないファイルがあります: inbox/{period}/{p.name}。画像か PDF だけを置いてください。")
        r = Receipt(plain(p.name), image=sha(p.read_bytes()))
        control = readings.pop(r.name + ".json", None)
        if r.image in done:
            skipped += 1
            continue
        raw = control.read_bytes() if control else b""
        r.control = sha(raw)
        if control is None:
            r.add("NO_READING", "控えがありません。AI に読ませて、控えを作ってください")
        else:
            try:
                r.reading = rd.parse(raw)
            except ValueError as e:
                r.add("BAD_READING", f"控えの形が違います: {e}")
        out.append(r)
    for name in readings:
        r = Receipt(name.removesuffix(".json"), control=sha(readings[name].read_bytes()))
        if r.control in done:  # 書き出したあとに、画像だけを片付けた
            continue
        r.add("NO_RECEIPT", "控えはありますが、領収書がありません。控えの名前か、領収書の置き忘れを見てください")
        out.append(r)
    for r in out:
        if r.reading:
            _one(r, period, books)
    _twins(out, past)
    return out, skipped


def _one(r: Receipt, period: str, books: Books):
    x = r.reading
    blank = [n for n, v in (("店の名前", x.issuer), ("日付", x.date), ("合計", x.total)) if v is None]
    if not x.lines or any(li.rate is None or li.gross is None for li in x.lines):
        blank.append("税率ごとの金額")
    if blank:
        r.add("BLANK", f"読めていない所があります: {'・'.join(blank)}")
    if any(v is not None and v <= 0 for v in (x.total, *(li.amount for li in x.lines))) or any((li.tax or 0) < 0 for li in x.lines):
        r.add("NEGATIVE", "0以下の金額があります。返品や値引きは、ここでは扱いません")
    gross = [li.gross for li in x.lines]
    if x.total is not None and gross and None not in gross and sum(gross) != x.total:
        r.add("SUM", f"税率ごとの金額の合計 {sum(gross):,} が、印字の合計 {x.total:,} と合いません(差 {sum(gross) - x.total:,})")
    for li in x.lines:
        span = li.tax_range()
        if li.tax is None and "tax" in x.unread:
            pass
        elif li.tax is None:
            r.add("TAX_NONE", f"{li.rate}% の税額の印字がありません")
        elif span and not span[0] <= li.tax <= span[1]:
            r.add("TAX", f"{li.rate}% の税額 {li.tax:,} が、計算した {span[0]:,}〜{span[1]:,} と合いません")
        if li.rate is not None and x.date:
            hit = rate_of(books, li.rate, x.date)
            if hit is None:
                r.add("RATE", f"{x.date} に {li.rate}% の税率は、設定の表にありません")
            elif hit.check:
                r.add("RATE_CHECK", f"{li.rate}%: {hit.check}")
    if x.unread:
        r.add("UNREAD", f"印字はあるのに、読めなかった所があります: {'・'.join(rd.NAMES[u] for u in x.unread)}。領収書を見てください")
    if x.registration_no is None and "registration_no" in x.unread:
        pass  # 「印字がない」とは言わない
    elif x.registration_no is None:
        r.add("REG_NONE", "登録番号の印字がありません。税の扱いは、経理か税理士が決めます")
    elif not re.fullmatch(r"T[0-9]{13}", x.registration_no):
        r.add("REG_FORM", "登録番号が、T と13桁の数字になっていません")
    if x.date and f"{x.date:%Y-%m}" != period:
        r.add("PERIOD", f"日付が {period} の外です: {x.date}")
    r.credit = books.payments.get(x.payment or "", "")
    if not r.credit:
        r.add("PAYMENT", "支払方法が空か、設定にありません。何で払ったかを確かめてください")
    _account(r, books)


def rate_of(books, rate, day):
    return next((t for t in books.rates if t.rate == rate and t.start <= day <= t.end), None)


def _account(r: Receipt, books: Books):
    x = r.reading
    hits = {u.account for u in books.rules
            if (not u.issuer or key(u.issuer) in key(x.issuer)) and (not u.items or key(u.items) in key(x.items))}
    if len(hits) == 1:
        r.account, r.source = hits.pop(), "決まり"
    elif hits:
        r.add("RULES_CONFLICT", f"決まりが2つ以上当たりました: {'・'.join(sorted(hits))}")
    elif x.account in books.accounts:
        r.account, r.source = x.account, "AIの案"


def _twins(rs: list[Receipt], past: set):
    by_image, by_like = {}, {}
    for r in rs:
        if r.image:
            by_image.setdefault(r.image, []).append(r)
        if r.like():
            by_like.setdefault(r.like(), []).append(r)
    for r in rs:
        same = [o.name for o in by_image.get(r.image, []) if o is not r] if r.image else []
        if same:
            r.add("DUP_FILE", f"同じ画像がもう1つあります: {'・'.join(same)}")
        k = r.like()
        near = [o.name for o in by_like.get(k, []) if o is not r and o.name not in same] if k else []
        if near:
            r.add("DUP_LIKE", f"日付と合計が同じ領収書があります: {'・'.join(near)}")
        if k in past:
            r.add("DUP_PAST", "日付と合計が同じものを、前に書き出しています")
