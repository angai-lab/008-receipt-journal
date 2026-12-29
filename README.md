# receipt-journal — 領収書から仕訳の候補まで

> 案外。 / ANGAI. — 複雑な仕事を、シンプルに。
> SOLUTION #008 / 記事: https://note.com/angai_lab/n/ne651f85ca548

領収書の画像を AI(Claude Code)が読み、プログラムが数字を確かめ、**人が決めて承認した分だけ**を、会計ソフトに取り込むための CSV にする、ローカルのツールです。会社・店・金額は、すべて架空です。

| すること | だれが |
|---|---|
| 領収書を見えたとおりに写す。対応表に無い店の、科目の案を出す | AI |
| 税率ごとの合計、税額、日付と税率、二重を確かめる。対応表で科目を決める。CSV にする | プログラム |
| 領収書と見比べて、採用・保留・手入力・除外を決める。承認する。会計ソフトに取り込む | 人 |

## 先に知っておくこと
- **領収書の中身が、AI のサービスへ送られます。** 会社として、それでよいかを先に確かめてください。ツールの本体は通信しません。
- **税の判断はしません。** 控除できるか、インボイスとして有効か、登録番号が実在するかは確かめません。経理か税理士が決めます。
- 電子帳簿保存法に沿った保存の仕組みではありません。
- 会計ソフトへの取り込みは、どのソフトでも試していません。見出しは `books.toml` で合わせます。
- 見本の読み取りでは数字の誤りはありませんでしたが、本物の領収書での正答率ではありません([docs/test-report.md](docs/test-report.md))。
- macOS で確かめました。Windows と Linux、本物の Excel での操作は確かめていません。

## 入れる
Python 3.11 以上が要ります。
```sh
git clone https://github.com/angai-lab/008-receipt-journal.git
cd 008-receipt-journal
python3 --version
python3 -m venv .venv
.venv/bin/pip install -e .
```

## 見本で試す
見本には、AI が写した控えが入っています。そのまま確かめられます。
```sh
.venv/bin/receipt-journal check 2026-12 --dir sample-data
```
```text
領収書 20 枚を確かめました。
  直す 0 枚 / 要確認 6 枚 / そのほか 14 枚
  科目: 決まり 10 / AIの案 7 / 候補なし 3
  - r09.jpg: PAYMENT
  - r10.jpg: DUP_LIKE
  - r11.jpg: PAYMENT DUP_LIKE
  - r12.jpg: RULES_CONFLICT
  - r16.jpg: TAX
  - r17.jpg: PERIOD
確認の表: sample-data/out/2026-12/review.xlsx
決定が要るもの: 20 枚
```
記号の意味は、表の「見ること」の欄に日本語で出ます。人の決定が残っているあいだは、終了コードが 1 になります(エラーではありません。止まったときは 2)。

`review.xlsx` を開き、`sample-data/inbox/2026-12/` の領収書と見比べて、緑の欄を書きます。「そのほか」も含めて、全部の行に要ります。

- **決定**: 採用(CSV に出す)・保留(次にまた出る)・手入力(会計ソフトに人が入れる)・除外(経費にしない)
- **科目(決定)・支払(決定)**: 候補が空のとき、または候補と違うものにするとき
- **確認メモ**: 要確認を採用するときに、理由を一言

終わったら Excel を閉じて、端末で承認します。
```sh
.venv/bin/receipt-journal approve 2026-12 --by 自分の名前 --dir sample-data
```
```sh
.venv/bin/receipt-journal export 2026-12 --dir sample-data
```
2027年4月の見本(`2027-04`)には、消費税1%のレシートが入っています。

## 自分の領収書で使う
Claude Code をこのフォルダで開き、`skill/receipt-journal/SKILL.md` を読ませてください。設定づくり、読み取り、確認までを手伝います。決定と承認は、人がします。
領収書を入れるフォルダは、このリポジトリの外に作り、`--dir` で指してください。

## 記号の意味・仕様
[docs/spec.md](docs/spec.md) の §3 と §5 です。査読で見つけて直した穴は [docs/review-notes.md](docs/review-notes.md) にあります。

## テスト
```sh
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q
```

## ライセンス
MIT
