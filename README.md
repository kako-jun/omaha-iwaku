# omaha-iwaku

バフェット（バークシャー・ハサウェイ）の過去の発言と買い付け銘柄の取得時の指標から「バフェット基準」を作り、現在の銘柄を当てはめるサイト「オマハ曰く」の企画リポジトリ。現在は最初の実験（Issue #1）の段階で、**傾向が出るかどうかを先に判定している。傾向なしも正当な結論**として扱う。

> 情報提供・教育目的の分析であり、投資助言ではありません。個別銘柄の売買を勧めるものではありません。

## 構成

| パス | 内容 |
| --- | --- |
| [docs/experiment-1.md](docs/experiment-1.md) | 実験 1 の手順・結果・結論・限界（正本） |
| [docs/metrics-definition.md](docs/metrics-definition.md) | 指標の定義と「取得時点」の置き方（正本） |
| [data/holdings.csv](data/holdings.csv) | 買付銘柄ごとの取得時指標・出典・信頼度（`scripts/build_holdings.py` の生成物） |
| [data/candidates.csv](data/candidates.csv) | 対象銘柄と買付四半期・出典（入力） |
| [data/manual_inputs.csv](data/manual_inputs.csv) | 10-K から転記した値（入力） |
| [scripts/build_holdings.py](scripts/build_holdings.py) | 入力から `holdings.csv` を生成（SEC XBRL / Yahoo の日足を取得） |
| [scripts/summarize.py](scripts/summarize.py) | `holdings.csv` から指標の分布を表示 |
| [docs/criteria.md](docs/criteria.md) | 手紙から抽出した基準の一覧・根拠の年・引用の検証規則（Issue #3） |
| [data/criteria.csv](data/criteria.csv) | 基準の台帳（質的/数値・実験1の指標との対応） |
| [data/quotes.csv](data/quotes.csv) | 各基準の根拠となる手紙の原文引用（英語・年・出典 URL） |
| [scripts/fetch_letters.py](scripts/fetch_letters.py) | 手紙を公式の一覧から取得しテキスト化（`.cache/` に置く・リポには入れない） |
| [scripts/verify_quotes.py](scripts/verify_quotes.py) | 引用が手紙の本文にそのまま含まれることを検査 |
| [docs/mistakes.md](docs/mistakes.md) | 手紙から抽出した失敗（事例と原因）・基準との対応（Issue #7） |
| [data/mistakes.csv](data/mistakes.csv) | 失敗の台帳（事例/原因・初出の年・対応する基準） |
| [data/mistake_quotes.csv](data/mistake_quotes.csv) | 各失敗の根拠となる手紙の原文引用（英語・年・出典 URL） |
| [scripts/verify_mistakes.py](scripts/verify_mistakes.py) | 失敗の引用の検証と台帳の整合の検査 |

## 使い方

```
uv run python3 scripts/build_holdings.py   # データを再生成（要ネットワーク）
uv run python3 scripts/summarize.py        # 分布を表示
uv run python3 scripts/fetch_letters.py    # 手紙を .cache/letters/ に取得（要ネットワーク・curl・pdftotext）
uv run python3 scripts/verify_quotes.py    # 引用の検証（全件通れば終了コード 0）
uv run python3 scripts/verify_mistakes.py  # 失敗の台帳の引用・整合の検証（全件通れば終了コード 0）
```

## テストの実行方法

```
uv run --with pytest python3 -m pytest   # tests/（観点表は各テストの冒頭 docstring）。ネットワーク不使用
```
