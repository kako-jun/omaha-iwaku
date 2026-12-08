# 年ごとの選定銘柄の再現（米国）

Issue #66 のためのデータの定義。作るのは `scripts/build_picks_us.py`。

**データはまだ生成していない**（`data/picks_us*.csv` は無い）。事前登録のキャッシュ（`.cache/prereg`・`pricecov`・`prices`）が手元に残っておらず、2026-12-09 の取り直しは SEC が最初の要求に 403 を返したため中止した。`compute` と取得処理は実データで一度も動かしていない。

> 情報提供・教育目的の分析であり、投資助言ではありません。

## 位置づけ

- **後からの再現**である。当時の提出書類に条件を後から当てはめたもので、その時点にこのサイトが掲載していた記録ではない。
- **事前登録の検証（[simulation-preregistration.md](simulation-preregistration.md)）とは別の追加データ**。判定・結論は変えない。2022 年以降と直近時点は、事前登録の対象外。
- 凍結コードは変更せず、関数を呼ぶ。系列選びは主結果と同じ辞書順（`orig`）。
- ティッカーと社名は取得時点の SEC の対応表の値で、当時のものではない。対応表に無い会社（上場廃止など）は選ばれないので、古い年ほど生存者側に偏る。

## 対象日

- `april`: 2011〜2026 年の 4 月末（提出は 4/30 まで、価格は 4/30 以前の最後の取引日）。
- `latest`: `--as-of`（既定 2026-12-08）。財務は FSDS の 2026Q3 まで。それより後に 10-K を出した会社（過去の総資産が 10 億ドル以上）は companyfacts の値を足し、期末を FSDS と同じ月末に丸める。FSDS に一度も現れていない会社は入らない。

## 出力

| ファイル | 内容 |
| --- | --- |
| `data/picks_us.csv` | B 段を通過した会社と判定に使った値（ROE と分位、借入／純資産と中央値、利益の変動係数と中央値、赤字年数、PER と中央値）。`financial_debt_rule_skipped`=1 は金融業で、借入の基準を適用していない |
| `data/picks_us_history.csv` | 判定の窓（直近 5 期）の純利益・純資産・有利子負債・ROE・借入／純資産。対象日までに提出された値 |
| `data/picks_us_per.csv` | 一度でも選ばれた会社の、各対象日の PER と中央値（比率のみ） |
| `data/picks_us_coverage.csv` | 対象日ごとの母集団・欠損の内訳 |
| `data/picks_us_check.csv` | 2011〜2021 年の社数とポートフォリオの成績を、`prereg_simulation_cohorts.csv` と突き合わせた結果 |

株価・EPS・銘柄ごとのリターンはコミットしない（Yahoo 由来の値の再配布は未確認。EPS は PER と掛けると株価になる）。銘柄ごとのリターンは内部確認用にキャッシュ側へ出す。

## 一致の確認

社数（`n_portfolio`）の完全一致と、成績の差 0.05 ポイント以内を見る。価格とティッカー表は取り直しになるので、ずれうる（[simulation-results.md](simulation-results.md) の「再取得の注意」）。ずれたら合わせずに、`picks_us_check.csv` の母集団・A 段・価格プール・PER 中央値のどこから違うかを調べる。

## 実行

```
uv run --with numpy python3 scripts/build_picks_us.py fetch-fin
uv run --with numpy python3 scripts/build_picks_us.py fetch-recent
uv run --with numpy python3 scripts/build_picks_us.py fetch-market
uv run --with numpy python3 scripts/build_picks_us.py compute
```

取得は `.cache/picks66/` に置き（`--cache-root`）、取得済みは上書きしない。User-Agent は `omaha-iwaku research`。403 が返ったら再試行せず中止する。
