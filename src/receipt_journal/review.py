"""確認の表(review.xlsx)。人が見て、決定を書く所。§5。

決定は「表に出ている内容」に付く。金額・候補・見ることのどれかが変われば、行の番号が変わり、決め直しになる。
"""
import json
import os
from dataclasses import dataclass
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill, Protection
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .check import ASK, FIX, Receipt, rate_of, sha
from .config import Books
from .errors import StopError

SHOWN = ["領収書", "日付", "店", "内容", "税率", "金額(税込)", "うち消費税", "税区分", "科目(候補)", "出どころ", "支払(候補)", "見ること"]
INPUT = ["決定", "科目(決定)", "支払(決定)", "確認メモ"]
HEAD = [*SHOWN, *INPUT, "前の決定(参考)", "AIの理由", "番号"]
WIDTH = [12, 12, 26, 30, 7, 12, 11, 20, 14, 10, 12, 56, 9, 14, 12, 30, 24, 32, 19]
TAKE, HOLD, HAND, DROP = "採用", "保留", "手入力", "除外"
VERDICTS = (TAKE, HOLD, HAND, DROP)


@dataclass(frozen=True)
class Decision:
    verdict: str = ""
    account: str = ""
    credit: str = ""
    memo: str = ""

    def text(self) -> str:
        return " / ".join(v for v in (self.verdict, self.account, self.credit, self.memo) if v)


@dataclass(frozen=True)
class Row:
    """表の1行。領収書1枚が、税率ごとに1行になる。"""
    receipt: Receipt
    n: int
    line: object
    shown: tuple
    id: str


def rows(rs: list[Receipt], books: Books) -> list[Row]:
    out = []
    for r in rs:
        x = r.reading
        # 控えが読めないものも、1行は出す。表から消えると、抜けに気づけない
        for n, li in enumerate((x and x.lines) or (None,), 1):
            rate = rate_of(books, li.rate, x.date) if li and li.rate is not None and x.date else None
            see = [f"【{i.level}】{i.text}" for i in r.issues]
            if x and not r.account:
                see.append("【科目】候補がありません。科目(決定)を選んでください")
            shown = (r.name, x.date.isoformat() if x and x.date else "", (x and x.issuer) or "", (x and x.items) or "",
                     li.rate if li else None, li.gross if li else None, li.tax if li else None, rate.tax_class if rate else "",
                     r.account, r.source, r.credit, "\n".join(see))
            raw = json.dumps([n, r.image, r.control, *shown], ensure_ascii=False).encode()
            out.append(Row(r, n, li, shown, sha(raw)[:16]))
    return out


def write(path: Path, table: list[Row], books: Books, kept: dict, before: dict):
    wb = Workbook()
    ws = wb.active
    ws.title = "確認"
    ws.append(HEAD)
    fills = {FIX: PatternFill("solid", fgColor="F3D3CB"), ASK: PatternFill("solid", fgColor="F6EBCB")}
    entry = PatternFill("solid", fgColor="DCE2D5")
    for y, row in enumerate(table, 2):
        r, d = row.receipt, kept.get(row.id, Decision())
        old = "" if d.verdict else before.get((r.name, row.n), "")
        why = r.reading.reason if r.reading and r.source == "AIの案" else ""
        for c, v in enumerate((*row.shown, d.verdict, d.account, d.credit, d.memo, old, why or "", row.id), 1):
            cell = ws.cell(y, c)
            if v not in ("", None):
                cell.value = v
                if isinstance(v, str):
                    cell.data_type = "s"  # 「=」で始まる店名を、数式として保存させない
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if c in (6, 7):
                cell.number_format = "#,##0"
            if HEAD[c - 1] in INPUT:
                cell.fill = entry
                cell.protection = Protection(locked=False)
        level = FIX if r.has(FIX) else ASK if r.has(ASK) else None
        if level:
            ws.cell(y, len(SHOWN)).fill = fills[level]
    for c, w in enumerate(WIDTH, 1):
        ws.column_dimensions[get_column_letter(c)].width = w
        ws.cell(1, c).font = Font(bold=True)
    lists = wb.create_sheet("選択肢")
    credits = list(dict.fromkeys(books.payments.values()))
    for c, (name, opts) in enumerate((("決定", VERDICTS), ("科目(決定)", books.accounts), ("支払(決定)", credits)), 1):
        for i, v in enumerate(opts, 1):
            lists.cell(i, c, v).data_type = "s"
        col = get_column_letter(HEAD.index(name) + 1)
        at = get_column_letter(c)
        dv = DataValidation(type="list", formula1=f"選択肢!${at}$1:${at}${len(opts)}", allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{max(len(table) + 1, 2)}")
    lists.sheet_state = "hidden"
    ws.freeze_panes = "B2"
    # 金額や候補を表で直しても使わないので、書ける所を緑の欄だけにする。パスワードは付けない(守りの本体は read の照合)
    ws.protection.sheet = True
    ws.protection.formatColumns = ws.protection.formatRows = False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    wb.save(tmp)
    os.replace(tmp, path)


@dataclass(frozen=True)
class Written:
    decisions: dict  # 行の番号 → 決定
    before: dict  # (領収書, 何行目か) → 前の決定の文
    changed: tuple  # 人の欄でない所が書きかえられていた領収書


def read(path: Path, table: list[Row]) -> Written:
    """人が書いた欄を読む。ほかの欄は、いまの計算と同じかを照らす。ずれた行の決定は使わない。"""
    if not path.is_file():
        return Written({}, {}, ())
    try:
        wb = load_workbook(path, data_only=False)
        sheet = [list(v) for v in wb["確認"].iter_rows(values_only=True)]
        wb.close()
    except Exception as e:  # openpyxl は壊れ方ごとに違う例外を出す
        raise StopError(f"確認の表を読めません: {path.name}({type(e).__name__})。Excel で開けるかを確かめてください。") from None
    if not sheet or sheet[0][:len(HEAD)] != HEAD:
        raise StopError(f"確認の表の見出しが変わっています: {path.name}。別の名前に変えてから、check をやりなおしてください。")
    live = {row.id: row for row in table}
    decisions, before, changed, count = {}, {}, set(), {}
    for cells in sheet[1:]:
        cells = [c if c is not None else "" for c in cells[:len(HEAD)]]
        if not any(str(c).strip() for c in cells):
            continue
        shown, wrote, old, vid = cells[:len(SHOWN)], cells[len(SHOWN):len(SHOWN) + 4], cells[-3], str(cells[-1])
        name = str(shown[0])
        count[name] = count.get(name, 0) + 1
        d = Decision(*(str(v).strip() for v in wrote))
        if d.text() or old:
            before[name, count[name]] = d.text() or str(old)
        row = live.get(vid)
        if row is None:
            continue
        if vid in decisions or [str(v) for v in shown] != ["" if v is None else str(v) for v in row.shown]:
            changed.add(row.receipt.name)
        decisions[vid] = d
    names = {row.id: row.receipt.name for row in table}
    return Written({k: v for k, v in decisions.items() if names[k] not in changed}, before, tuple(sorted(changed)))
