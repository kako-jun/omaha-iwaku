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

## 使い方

```
uv run python3 scripts/build_holdings.py   # データを再生成（要ネットワーク）
uv run python3 scripts/summarize.py        # 分布を表示
```

## テストの実行方法

```
uv run --with pytest python3 -m pytest   # tests/（観点表は各テストの冒頭 docstring）。ネットワーク不使用
```
