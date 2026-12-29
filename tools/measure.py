"""AI が読んだ控えを、正解と項目ごとに比べる。使い方: python tools/measure.py <控えのフォルダ(期間ごとのフォルダの親)>

品名(items)と科目の案は、正しい書き方が1つに決まらないので、項目の正答には数えない。科目は、見本の想定と同じかを別に数える。
"""
import json
import sys
from pathlib import Path

BOX = Path(__file__).resolve().parent.parent / "sample-data"
FIELDS = ["issuer", "registration_no", "date", "total", "payment", "rate", "amount", "amount_kind", "tax"]


def squash(v):
    return "".join(v.split()) if isinstance(v, str) else v


def flat(d):
    out = {k: squash(d[k]) for k in FIELDS[:5]}
    # 税率ごとの行は、書いた順を問わない
    for i, x in enumerate(sorted(d["lines"], key=lambda x: str(x["rate"]))):
        for k in FIELDS[5:]:
            out[f"{k}#{i}"] = squash(x[k])
    return out


def main(base: Path):
    truth = json.loads((BOX / "truth.json").read_text(encoding="utf-8"))
    truth["rough"] = json.loads((BOX / "truth-rough.json").read_text(encoding="utf-8"))
    for group, answers in truth.items():
        if not (base / group).is_dir():
            continue
        tally = {k: [0, 0, 0] for k in FIELDS}  # 正しい・空欄・まちがい
        perfect, agree, asked, notes = 0, 0, 0, []
        for rid, t in answers.items():
            got = json.loads((base / group / f"{rid}.jpg.json").read_text(encoding="utf-8"))
            want, have = flat(t["reading"]), flat(got)
            bad = False
            for k in want.keys() | have.keys():
                w, h = want.get(k), have.get(k)
                col = 0 if w == h else 1 if h is None else 2
                tally[k.split("#")[0]][col] += 1
                if col:
                    bad = True
                    notes.append(f"{rid} {k}: 正解 {w} / 控え {h}")
            perfect += not bad
            if t.get("source") == "AIの案":
                asked += 1
                agree += (got["suggestion"] or {}).get("account") == t["account"]
        n = [sum(v[i] for v in tally.values()) for i in range(3)]
        print(f"[{group}] {len(answers)}枚 全項目が正しい {perfect}枚 / 項目 正 {n[0]} 空欄 {n[1]} 誤 {n[2]}" + (f" / 科目の案が想定と同じ {agree}/{asked}" if asked else ""))
        for x in notes:
            print("   ", x)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
