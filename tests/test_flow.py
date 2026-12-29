"""決定・承認・書き出し(C06・C08〜C12)。"""
import csv
import io
import json

import pytest
from conftest import TRUTH
from openpyxl import load_workbook

from receipt_journal import cli, flow, review
from receipt_journal.errors import StopError
from receipt_journal.review import Decision


def rows(path, enc="utf-8-sig"):
    return list(csv.DictReader(io.StringIO(path.read_bytes().decode(enc), newline="")))


def test_every_receipt_needs_a_decision(desk):
    desk.full("2026-12")
    assert {n[:-4] for n, _ in flow.left(desk.look())} == set(TRUTH["2026-12"])


def test_whole_way(desk):
    desk.full("2026-12")
    desk.decide(r11=Decision("除外", memo="r10 と同じ買い物"))
    desk.approve()
    path, n, m, total = desk.export()
    got = rows(path)
    want = sum(v["reading"]["total"] for k, v in TRUTH["2026-12"].items() if k != "r11")
    assert m == 19 and len(got) == n and total == want == sum(int(r["金額(税込)"]) for r in got)
    assert "r11.jpg" not in {r["領収書"] for r in got}


def test_second_export_refused_and_new_receipts_go_separately(desk):
    desk.put("2026-12", "r01"); desk.decide(); desk.approve(); first = desk.export()[0].read_bytes()
    with pytest.raises(StopError, match="処理が済んで"):
        desk.export()
    desk.put("2026-12", "r03"); desk.decide(); desk.approve()
    path, _, m, total = desk.export()
    assert path.name == "journal_02.csv" and (m, total) == (1, 2400)
    assert (path.parent / "journal_01.csv").read_bytes() == first


def test_excluded_does_not_come_back(desk):
    desk.put("2026-12", "r01"); desk.put("2026-12", "r03")
    desk.decide(r03=Decision("除外")); desk.approve(); desk.export()
    assert desk.look().receipts == []


def test_duplicate_of_past_month(desk):
    desk.put("2026-12", "r01"); desk.decide(); desk.approve(); desk.export()
    box = desk.root / "inbox/2027-01"; box.mkdir(parents=True); (box / "x.jpg").write_bytes(b"another photo")
    rd = desk.root / "readings/2027-01"; rd.mkdir(parents=True)
    (rd / "x.jpg.json").write_bytes((desk.root / "readings/2026-12/r01.jpg.json").read_bytes())
    assert desk.codes("2027-01")["x"] == ["DUP_PAST", "PERIOD"]


@pytest.mark.parametrize("change", ["image", "control", "decision", "books", "new"])
def test_change_after_approval_blocks_export(desk, change):
    desk.put("2026-12", "r01"); desk.decide(); desk.approve()
    if change == "image":
        (desk.root / "inbox/2026-12/r01.jpg").write_bytes(b"other")
    elif change == "control":
        desk.put("2026-12", "r01", items="別の品名")
    elif change == "decision":
        desk.decide(r01=Decision("採用", "会議費", memo="変えた"))
    elif change == "books":
        with open(desk.root / "books.toml", "a", encoding="utf-8") as f:
            f.write("\n# 直した\n")
    else:
        desk.put("2026-12", "r03")
    with pytest.raises(StopError):
        desk.export()


def test_table_edited_between_seeing_and_approving(desk):
    desk.put("2026-12", "r16"); desk.decide()
    seen = flow.bundle(desk.look())
    desk.decide(r16=Decision("採用", "会議費", memo="すりかえ"))
    with pytest.raises(StopError, match="変わりました"):
        flow.do_approve(desk.root, "2026-12", "x", "t", seen)


def test_change_between_seeing_and_approving(desk):
    desk.put("2026-12", "r01"); flow.do_check(desk.root, "2026-12")
    seen = flow.bundle(desk.look())
    desk.put("2026-12", "r01", items="すりかえ")
    with pytest.raises(StopError):
        flow.do_approve(desk.root, "2026-12", "x", "t", seen)


@pytest.mark.parametrize("d, word", [(Decision(), "見比べて"), (Decision("採用"), "メモ"), (Decision("OK", memo="x"), "のどれか"),
                                     (Decision("採用", "知らない科目", memo="x"), "科目")])
def test_what_is_left(desk, d, word):
    desk.put("2026-12", "r16"); desk.decide(r16=d)
    assert word in flow.left(desk.look())[0][1]


def test_fix_can_only_be_excluded(desk):
    desk.put("2026-12", "r01", total=1); desk.decide()
    assert "直すところ" in flow.left(desk.look())[0][1]
    desk.decide(r01=Decision("除外"))
    assert not flow.left(desk.look())


def test_rows_of_one_receipt_must_agree(desk):
    desk.put("2026-12", "r02"); s = flow.do_check(desk.root, "2026-12")
    a, b = s.table
    review.write(s.out / "review.xlsx", s.table, s.books, {a.id: Decision("採用"), b.id: Decision("除外")}, {})
    assert "そろえて" in flow.left(desk.look())[0][1]


def test_recheck_keeps_decisions_but_not_for_changed_receipt(desk):
    desk.put("2026-12", "r02"); desk.put("2026-12", "r04"); desk.decide(r04=Decision("除外", memo="私物"))
    desk.put("2026-12", "r04", items="読みなおした")
    for _ in range(2):  # 2回目の check でも、決め直しと前の決定が消えない
        s = flow.do_check(desk.root, "2026-12")
        assert [n for n, _ in flow.left(s)] == ["r04.jpg"]
        assert "除外 / 私物" in [c.value for c in load_workbook(s.out / "review.xlsx")["確認"]["Q"]]


def test_stale_review_blocks_approval(desk):
    desk.put("2026-12", "r01"); desk.decide()
    desk.put("2026-12", "r01", items="読みなおした")
    with pytest.raises(StopError, match="いまの内容と違います"):
        desk.approve()


def test_cannot_approve_what_is_not_in_the_table(desk):
    desk.put("2026-12", "r01")
    with pytest.raises(StopError, match="いまの内容と違います"):
        desk.approve()
    desk.decide(); desk.put("2026-12", "r03")
    with pytest.raises(StopError, match="いまの内容と違います"):
        desk.approve()


def test_formula_is_text_everywhere(desk):
    desk.put("2026-12", "r20", items="@cmd"); desk.decide()
    ws = load_workbook(desk.root / "out/2026-12/review.xlsx")["確認"]
    assert ws["C2"].value == "=SUM商店" and ws["C2"].data_type == "s"
    desk.approve(); r = rows(desk.export()[0])[0]
    assert (r["取引先"], r["摘要"]) == ("'=SUM商店", "'@cmd")


def test_cp932(desk):
    b = desk.root / "books.toml"
    b.write_text(b.read_text(encoding="utf-8").replace('"utf-8-sig"', '"cp932"'), encoding="utf-8")
    desk.put("2026-12", "r01"); desk.decide(); desk.approve()
    assert rows(desk.export()[0], "cp932")[0]["取引先"] == "サンプル文具 中央店"
    desk.put("2026-12", "r03", issuer="サンプルタクシー😀"); desk.decide(); desk.approve()
    with pytest.raises(StopError, match="r03.jpg"):
        desk.export()


def test_log_and_screen_hide_contents(desk, capsys):
    desk.full("2026-12")
    assert cli.main(["check", "2026-12", "--dir", str(desk.root)]) == 1
    desk.decide(); desk.approve()
    assert cli.main(["export", "2026-12", "--dir", str(desk.root)]) == 0
    text = "".join(capsys.readouterr()) + (desk.root / "work/log.jsonl").read_text(encoding="utf-8")
    for v in TRUTH["2026-12"].values():
        assert v["reading"]["issuer"] not in text and f"{v['reading']['total']:,}" not in text


def test_approve_needs_terminal(desk, capsys):
    desk.put("2026-12", "r01")
    assert cli.main(["approve", "2026-12", "--by", "x", "--dir", str(desk.root)]) == 2
    assert "端末" in capsys.readouterr().err and not (desk.root / "work").exists()


def test_broken_log_stops_everything(desk):
    desk.put("2026-12", "r01"); desk.decide(); desk.approve()
    log = desk.root / "work/log.jsonl"
    rec = json.loads(log.read_text(encoding="utf-8")); desk.export()
    lines = log.read_text(encoding="utf-8").splitlines(); rec["data"]["by"] = "別の人"
    log.write_text("\n".join([json.dumps(rec, ensure_ascii=False), *lines[1:]]) + "\n", encoding="utf-8")
    with pytest.raises(StopError, match="記録が合いません"):
        desk.look()


def test_crash_before_log_can_be_redone(desk, monkeypatch):
    desk.put("2026-12", "r01"); desk.decide(); desk.approve()
    real = flow.os.replace

    def crash(a, b):
        real(a, b); raise OSError("止まった")
    monkeypatch.setattr(flow.os, "replace", crash)
    with pytest.raises(OSError):
        desk.export()
    left = (desk.root / "out/2026-12/journal_01.csv").read_bytes()
    monkeypatch.undo()
    assert desk.export()[0].read_bytes() == left


@pytest.mark.parametrize("old, new", [('rate = 1\n', 'rate = "1"\n'), ('account = "荷造運賃"', 'account = "無い科目"'), ('to = 2027-03-31', 'to = 2028-03-31'),
                                      ('"amount"]', '"kingaku"]'), ('issuer = "サンプル運輸"', 'issuer = " "')])
def test_bad_config(desk, old, new):
    b = desk.root / "books.toml"; t = b.read_text(encoding="utf-8"); assert old in t
    b.write_text(t.replace(old, new), encoding="utf-8"); desk.put("2026-12", "r01")
    with pytest.raises(StopError, match="books.toml"):
        desk.look()


# ---- 査読で見つかった穴(2026-12-28)。番号は docs/review-notes.md と同じ ----

def edit(desk, fn, period="2026-12"):
    p = desk.root / "out" / period / "review.xlsx"
    wb = load_workbook(p); fn(wb["確認"]); wb.save(p)


def books(desk, old, new):
    b = desk.root / "books.toml"; t = b.read_text(encoding="utf-8"); assert old in t
    b.write_text(t.replace(old, new), encoding="utf-8")


def test_1_excluded_does_not_turn_into_adopted(desk):
    desk.put("2026-12", "r01"); desk.decide(r01=Decision("除外", memo="私物"))
    desk.put("2026-12", "r01", items="直した")
    flow.do_check(desk.root, "2026-12"); flow.do_check(desk.root, "2026-12")
    with pytest.raises(StopError, match="決まっていない"):
        desk.approve()


@pytest.mark.parametrize("old, new", [('[payments]', '[[rules]]\nissuer = "喫茶"\naccount = "接待交際費"\n[payments]'), ('"現金" = "現金"', '"現金" = "役員借入金"')])
def test_2_config_change_needs_new_decision(desk, old, new):
    desk.put("2026-12", "r04"); desk.decide()
    books(desk, old, new)
    with pytest.raises(StopError, match="いまの内容と違います"):
        desk.approve()


def test_3_duplicate_found_after_approval_stops_export(desk):
    desk.put("2026-12", "r01", payment=None); desk.decide(); desk.approve()
    for d in ("inbox", "readings"):
        (desk.root / d / "2027-01").mkdir()
    (desk.root / "inbox/2027-01/x.jpg").write_bytes(b"another photo")
    (desk.root / "readings/2027-01/x.jpg.json").write_bytes((desk.root / "readings/2026-12/r01.jpg.json").read_bytes())
    desk.decide("2027-01"); desk.approve("2027-01"); desk.export("2027-01")
    with pytest.raises(StopError, match="いまの内容と違います"):
        desk.export()


@pytest.mark.parametrize("cell, value", [("F2", 9999), ("B2", "2026-12-31"), ("I2", "会議費"), ("A2", "r99.jpg")])
def test_4a_edited_amount_is_not_silently_ignored(desk, cell, value):
    desk.put("2026-12", "r01"); desk.decide()
    edit(desk, lambda ws: ws.__setitem__(cell, value))
    with pytest.raises(StopError, match="緑でない欄"):
        desk.approve()


def test_4b_partial_sort_does_not_move_decisions(desk):
    desk.put("2026-12", "r01"); desk.put("2026-12", "r03"); desk.decide(r01=Decision("除外"))

    def swap(ws):
        for c in range(1, len(review.HEAD)):
            a, b = ws.cell(2, c), ws.cell(3, c); a.value, b.value = b.value, a.value
    edit(desk, swap)
    with pytest.raises(StopError, match="緑でない欄"):
        desk.approve()
    assert len(flow.left(flow.do_check(desk.root, "2026-12"))) == 2


def test_4c_whole_row_sort_is_fine(desk):
    desk.put("2026-12", "r01"); desk.put("2026-12", "r03"); desk.decide(r01=Decision("除外"))

    def swap(ws):
        for c in range(1, len(review.HEAD) + 1):
            a, b = ws.cell(2, c), ws.cell(3, c); a.value, b.value = b.value, a.value
    edit(desk, swap)
    desk.approve(); assert desk.export()[3] == 2400


def test_5_same_image_and_same_control(desk):
    desk.put("2026-12", "r01"); raw = (desk.root / "readings/2026-12/r01.jpg.json").read_bytes()
    img = (desk.root / "inbox/2026-12/r01.jpg").read_bytes()
    (desk.root / "inbox/2026-12/copy.jpg").write_bytes(img); (desk.root / "readings/2026-12/copy.jpg.json").write_bytes(raw)
    flow.do_check(desk.root, "2026-12"); flow.do_check(desk.root, "2026-12")
    desk.decide(copy=Decision("除外", memo="同じ写真")); desk.approve()
    assert desk.export()[3] == 3850


def test_6_duplicate_with_differently_written_shop(desk):
    desk.put("2026-12", "r01"); desk.put("2026-12", "r03", image=b"photo", issuer="株式会社サンプル文具 中央店", date="2026-12-01", total=3850,
                                         lines=[{"rate": 10, "amount": 3850, "amount_kind": "税込", "tax": 350}])
    assert desk.codes() == {"r01": ["DUP_LIKE"], "r03": ["DUP_LIKE"]}


def test_7_held_receipt_comes_back_and_reasons_are_kept(desk):
    desk.put("2026-12", "r01"); desk.put("2026-12", "r03"); desk.put("2026-12", "r04")
    desk.decide(r03=Decision("保留"), r04=Decision("除外", memo="私物")); desk.approve(); path = desk.export()[0]
    assert [r.name for r in flow.do_check(desk.root, "2026-12").receipts] == ["r03.jpg"]
    kept = load_workbook(path.parent / "review_01.xlsx")["確認"]
    assert "私物" in [c.value for c in kept["P"]]


def test_8_receipt_that_does_not_add_up_can_be_entered_by_hand(desk):
    desk.put("2026-12", "r01"); desk.put("2026-12", "r03", total=9999); desk.decide(r03=Decision("手入力", memo="値引きあり")); desk.approve()
    assert desk.export()[3] == 3850 and desk.look().receipts == []


def test_9_nothing_is_skipped_silently(desk):
    desk.put("2026-12", "r01"); (desk.root / "inbox/2026-12/田中").mkdir()
    with pytest.raises(StopError, match="田中"):
        desk.look()


def test_9_mac_style_names_match(desk):
    import unicodedata
    desk.put("2026-12", "r01"); box, rd = desk.root / "inbox/2026-12", desk.root / "readings/2026-12"
    name = "レシートガ.jpg"
    (box / "r01.jpg").rename(box / unicodedata.normalize("NFD", name)); (rd / "r01.jpg.json").rename(rd / (name + ".json"))
    assert list(desk.codes().values()) == [[]]


def test_10_lost_log_does_not_overwrite_a_different_csv(desk):
    desk.put("2026-12", "r01"); desk.decide(); desk.approve(); path = desk.export()[0]; first = path.read_bytes()
    log = desk.root / "work/log.jsonl"
    log.write_bytes(b"\n".join(log.read_bytes().splitlines()[:-1]) + b"\n")
    desk.decide(r01=Decision("採用", "会議費", memo="x")); desk.approve()
    with pytest.raises(StopError, match="記録に無い"):
        desk.export()
    assert path.read_bytes() == first


def test_image_tidied_away_after_export(desk):
    desk.put("2026-12", "r01"); desk.put("2026-12", "r03"); desk.decide(r03=Decision("保留")); desk.approve(); desk.export()
    (desk.root / "inbox/2026-12/r01.jpg").unlink()
    assert list(desk.codes()) == ["r03"]


def test_approve_at_terminal(desk, monkeypatch, capsys):
    desk.put("2026-12", "r01"); desk.decide()
    for f in (cli.sys.stdin, cli.sys.stdout):
        monkeypatch.setattr(f, "isatty", lambda: True, raising=False)
    args = ["approve", "2026-12", "--by", "経理 花子", "--dir", str(desk.root)]
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert cli.main(args) == 2 and not (desk.root / "work").exists()
    monkeypatch.setattr("builtins.input", lambda _: "2026-12")
    assert cli.main(args) == 0 and desk.export()[3] == 3850
