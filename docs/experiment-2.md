# 実験 2: 買付後の成績で勝ちと負けに分けると、取得時の指標に差が出るか

Issue #6 の実験の正本。成績・勝ち負けの定義は [forward-returns-definition.md](forward-returns-definition.md)（**成績を計算する前にコミットして固定**した）。実験 1 は [experiment-1.md](experiment-1.md)、指標の定義は [metrics-definition.md](metrics-definition.md)。データは [`data/forward_returns.csv`](../data/forward_returns.csv)。情報提供・教育目的の分析であり、投資助言ではない（個別銘柄の売買を勧めない）。

## 問い

実験 1 の 27 銘柄を「13F に初出した四半期の平均価格で買って保有した」と仮定したとき、**S&P 500（配当込み）を上回った銘柄（勝ち）と下回った銘柄（負け）で、買った時の PER・PBR・ROE・負債比率・利益の安定性に差があるか**。差が出なければ「数値の基準では勝ち負けは分からない」が結論になる。長期投資のみが対象で、判定は 5 年後・10 年後だけ。

## 手順

1. `scripts/build_forward_returns.py`: 各銘柄の Yahoo 日足の調整後終値（配当・分割を反映）から、窓の平均を買値、窓の終了日の N 年後（N = 1, 3, 5, 10）を売値として成績を出す。比較対象は ^SP500TR（S&P 500 の配当込み指数）。結果は `data/forward_returns.csv`。取得応答は `.cache/`（git 管理外）に保存され、あればネットワーク無しで再計算できる。データの終端は 2026-12-01 に固定。
2. `scripts/compare_winners_losers.py`: 5 年・10 年の勝ち群と負け群で、`data/holdings.csv` の指標の中央値・四分位を並べ、順位和検定（Mann-Whitney の U、小標本は正確な並べ替え検定）と順位双列相関（効果の大きさ）を出す。

```
uv run python3 scripts/build_forward_returns.py
uv run python3 scripts/compare_winners_losers.py
```

## 結果

### 成績の算出（`build_forward_returns.py` の出力）

```
rows=27 benchmark_points=7043 -> data/forward_returns.csv
 1y: computed=25 missing={'no_series_at_window': 2}
 3y: computed=23 missing={'horizon_not_reached': 2, 'no_series_at_window': 2}
 5y: computed=18 missing={'horizon_not_reached': 7, 'no_series_at_window': 2} win/loss/tie=11/7/0
10y: computed=12 missing={'horizon_not_reached': 13, 'no_series_at_window': 2} win/loss/tie=6/6/0
```

欠損の内訳と理由:

- `horizon_not_reached`: 窓の終了日から N 年がまだ経っていない（2020 年以降に買付窓がある銘柄は 5 年後が、2016 年末以降は 10 年後が未到来）。
- `no_series_at_window`（USG、BNI）: Yahoo から窓の期間の系列が取れない。BNI（BNSF）は上場廃止（バークシャーによる完全買収）で系列が無い。USG のティッカーは現在別の会社の系列で、窓（2000 年）をカバーしないため使わなかった。どちらも成績を推測で埋めていない。
- `series_ended_early`（途中で系列が終わる銘柄）は、取得できた銘柄には該当が無かった。

### 勝ち群と負け群の比較（`compare_winners_losers.py` の出力）

```
== 5 years: win=11 loss=7 ==
metric           n(w/l)  win Q1/med/Q3             loss Q1/med/Q3            effect    p(two-sided)
per               9/7    10.809/17.318/48.436      10.297/14.502/18.593      0.333     0.299 (exact)
pbr               8/5    2.573/4.030/5.159         1.692/2.804/3.792         0.200     0.622 (exact)
roe              10/5    0.119/0.211/0.335         0.194/0.223/0.417         -0.240    0.513 (exact)
debt_to_equity    9/5    0.130/0.469/0.867         0.572/0.732/1.122         -0.378    0.298 (exact)
ni_cv            11/7    0.252/0.764/1.032         0.511/0.906/1.112         -0.065    0.860 (exact)
loss_years       11/7    0.000/1.000/1.000         0.000/0.000/0.500         0.325     0.242 (exact)
  win:  AAPL AMZN CHTR COP CVX JNJ KR MA TMUS V VRSN
  loss: CMCSA DAL DVA IBM OXY SIRI VZ

== 10 years: win=6 loss=6 ==
metric           n(w/l)  win Q1/med/Q3             loss Q1/med/Q3            effect    p(two-sided)
per               5/5    17.209/17.318/20.229      10.746/11.823/14.502      0.760     0.056 (exact)
pbr               4/4    3.946/4.787/5.159         2.614/3.298/5.177         0.125     0.886 (exact)
roe               5/5    0.119/0.275/0.355         0.190/0.223/0.417         -0.040    1.000 (exact)
debt_to_equity    4/5    0.054/0.270/0.495         0.732/1.122/2.104         -0.800    0.063 (exact)
ni_cv             6/6    0.358/0.835/1.155         0.164/0.586/0.907         0.278     0.485 (exact)
loss_years        6/6    0.250/1.000/1.000         0.000/0.000/0.750         0.250     0.535 (exact)
  win:  AAPL CMCSA JNJ MA V VRSN
  loss: CHTR COP DAL DVA IBM VZ

effect = rank-biserial (+: winners larger). 6 metrics compared per horizon; Bonferroni threshold 0.05/6 = 0.0083. Small n: not a proof of presence or absence of a difference.
```

## 読み方（結論）

- 勝ち・負けの件数は上の出力のとおり（`win/loss/tie`）。**バフェットの買付も全勝ではなく、この単純シミュレーションでは 5 年後も 10 年後も負けが勝ちに近い数ある**。
- 5 年後の判定では、6 つの指標のどれも p 値が 0.2 を超え、効果の大きさも小さい〜中程度で、**数値の違いは偶然の範囲と区別できない**。
- 10 年後では PER（勝ち群が高め）と負債比率（勝ち群が低め）で p 値が 0.06 前後と小さく、効果の大きさも大きいが、6 件ずつの標本で、6 指標 × 2 期間を比べており（ボンフェローニ補正の閾値は約 0.0083）、**有意とは言えない**。5 年後では PER・負債比率とも同じ向きだが差はずっと弱く p 値も大きい。偶然の可能性を排除できず、傾向と呼ぶには証拠が足りない。
- したがって本実験の結論は、**取得時の数値指標（PER・PBR・ROE・負債比率・利益の安定性）では、勝ちと負けを分けられるとは言えない**（差が無いと証明したのではなく、この標本では検出できない）。数値の基準だけでは勝ち負けが分からないという見方に傾くため、手紙の質的な基準（#3）と、バフェット自身が認めた失敗の記述（#7）の重みが増す。

## 限界

- **実際のバークシャーの成績ではない**。13F 初出四半期の平均価格で買って保有し続けたという単純なシミュレーションで、実際の買値・買う量・売却時期は反映しない。
- **標本が小さい**（件数は出力の `computed` と `win/loss/tie` を参照。10 年は 10 件台前半）。検出力が低く、差があっても見逃し、偶然の差を拾うこともある。
- **1999 年以降のみ**。13F の電子提出が取れる期間に限る。1970〜90 年代の代表的な買付は含まれない。
- **生存者バイアス**: 対象は実際に買われた銘柄で、買われなかった銘柄との比較ではない。「勝ち負けを分ける指標」ではなく「買われた銘柄の中での勝ち負け」を見ているにすぎない。また 13F で初出を確認できる銘柄に絞っており、BNI のような買収・上場廃止の銘柄は成績が取れず除かれた（取れなかった銘柄が勝ち負けどちらに偏るかは不明）。
- **配当込みは近似**: Yahoo の調整後終値（配当再投資）による。税・手数料・実際の受取日は反映しない。Yahoo は非公式 API で、調整後終値は取得時点で過去値が書き換わりうる。
- **窓の平均価格が買値**: 実際の買付日・価格ではない。
- **期間の重なり**: 同じ時期に買われた銘柄は同じ相場の影響を受けるため、件数ほど独立ではない。
- **多重比較**: 指標 6 つ × 期間 2 つ。補正はせず、閾値を併記するにとどめた。
- 実験 1 の指標自体の限界（古い決算の使用、手転記、欠損の偏り。`experiment-1.md` 参照）がそのまま残る。指標が欠損の銘柄は、その指標の比較から除かれるため、各指標の n は異なる。
- 1・3 年後の成績は参考であり、勝ち負けの判定には使っていない。

## 免責

情報提供・教育目的の分析であり、投資助言ではない。個別銘柄の売買を勧めるものではない。
