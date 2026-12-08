# 年ごとの選定銘柄の再現（米国）

Issue #66 のためのデータの定義。作るのは `scripts/build_picks_us.py`、出力は `data/picks_us*.csv`。件数の正本は CSV。

> 情報提供・教育目的の分析であり、投資助言ではありません。

## 位置づけ

- **後からの再現**である。当時の提出書類に条件を後から当てはめたもので、その時点にこのサイトが掲載していた記録ではない。紙面でもそう書き、実際の掲載開始日以降の記録と区別する。
- **事前登録の検証（[simulation-preregistration.md](simulation-preregistration.md)）とは別の追加データ**。判定・結論は変えない。
- 凍結コードは変更せず、関数を呼ぶ。

## 対象日と PER の判定方法

| 対象 | `per_basis` | PER の価格 | EPS の分割の補正 | 事前登録の対象 |
| --- | --- | --- | --- | --- |
| 2011〜2021 年の 4 月末 | `prereg_yahoo` | 検証と同じ（Yahoo） | 検証と同じ | 内 |
| 2022〜2026 年の 4 月末 | `ftd` | SEC Fails-to-Deliver（FTD）。4 月末以前 15 日以内 | 10-K の提出後〜価格日の、裏付けのある分割 | 外 |
| 直近（`kind=latest`、`as_of`） | `ftd` | FTD。`as_of` 以前 60 日以内。価格の日付は行ごと | 同上 | 外 |

2022 年以降は方法が違うので、2011〜2021 年と同じ物差しとして比べない。違いは価格の出所のほか次のとおり。

- ティッカーは SEC の現行対応表と、10-K の提出ファイル名の接頭辞（改称・上場廃止の会社の手がかり）。社名が FTD の銘柄説明と合う行だけを使う。
- EPS は FSDS の次元なしの希薄化後 EPS。無い会社（クラス別にしか出さない会社など）は PER を出せない。
- 分割の前後どちらの基準か分からない場合と、裏付けの無い大きな段差をまたぐ場合は判定しない（`n_a_split_unknown`）。
- 直近時点の財務は FSDS の 2026Q3 まで。それより後に 10-K を出した会社（過去の総資産が 10 億ドル以上）は companyfacts の値を足し、期末を月末に丸める。

## 2011〜2021 年の一致の確認

`data/picks_us_check.csv` が `prereg_simulation_cohorts.csv`（主結果）との突き合わせ。**2012 年だけ社数が 34 でなく 33**で、他の年は社数が一致し、成績の差は 0.001 ポイント未満。2012 年の差は Hormel Foods の 1 社。事前登録時の PER は当時の中央値と同じ値（16.70）だったが、価格を取り直すと比較対象の会社が減って中央値が 16.69 に下がり、外れた。同じ差は [simulation-results.md](simulation-results.md) の再取得版にもある。**合わせていない**（`picks_us.csv` は 33 社）。

ティッカーと社名は取得時点の SEC の対応表の値で、当時のものではない。対応表に無い会社は 2011〜2021 年では選ばれないので、古い年ほど生存者側に偏る。欠損の内訳は `picks_us_coverage.csv`。

**ティッカーの表示**: `ticker` は 2011〜2021 年は検証の規則（複数あれば辞書順の最初。会社の主な株でないことがある）、2022 年以降は FTD の表記（ハイフン無し。例 `BFB`）。紙面で現在の記号を出すなら `ftd_symbol` を使う。

## 公開する価格（FTD）

`data/` に書く株価は FTD の値だけ。Yahoo の価格・銘柄ごとのリターンはコミットしない（再配布の可否が未確認）。2011〜2021 年の行の `per_ftd`・`ftd_price` は**参考値**で、選定には使っていない（そのため中央値を少し上回る行がある。空欄もある）。

- 出所の表記: U.S. Securities and Exchange Commission, Fails-to-Deliver Data を加工。SEC はこのサイトに関与・推奨していない。
- FTD の PRICE は**受渡日の前日の終値**で、受渡不履行がある日だけ行がある。SEC は他の情報源の終値との一致を保証していない。日付は受渡日の前の平日（休場日は考慮しない）。
- 価格の元は NSCC で、SEC の再利用の許可が第三者の権利まで及ぶかは明記が無い。CUSIP は出力しない。
- **配当を含まない**（会社も SPY も）。指数の代わりは SPY で、`spy_close` は会社の価格と**同じ日**の値。
- 四半期の点は、四半期末以前 15 日以内の価格。無い四半期は行が無い（欠けは「上場が終わった」ことを意味しない）。取得したのは各四半期末の前後の半月分と 2025 年 8 月以降の全期間なので、その間の値動きは見ていない。
- 価格が途切れた会社は消さない。`picks_us_tracking.csv` の `last_price_date`・`last_close` と `price_stopped=1`（最新の FTD の価格日から 60 日超、値が無い）。受渡不履行が無いだけのこともあり、上場の終了を意味するとは限らない。

### 分割の補正と「保留」

- 隣り合う価格が 1.35 倍超・0.74 倍未満で動いた所を段差とする。14 日以内に元へ戻るものは雑音として捨てる。
- **XBRL で裏付けられる比だけ**を補正する: 分割比のタグ、表紙の発行済株式数の変化（間隔 200 日以内）、同じ年度の EPS が後の 10-K で割り直されていること。段差から SPY の値動きを除いた比が、その分割比に近いことも求める。
- 裏付けが無く、2 倍以上・半分以下（SPY の値動きを除いても）の段差は**保留**。`segment` が変わるので、**番号の違う価格どうしを比べない**。分離・併合のほか、本当の暴落・暴騰も保留になりうる。
- **限界**: 2 倍未満で裏付けの無い分割や分離は補正も保留もされず、値下がりに見える。5:4 などの小さい分割は拾えない。裏付けの条件は目で見つけた誤りをもとに決めたもので、全件の正しさは確認していない。紙面に出す前に、大きく動いた会社は確かめる。

## 紙面での扱い（Issue #73）

[site.md](site.md) の v24。紙面は後からの再現であることを年ごとの一覧に1回書く。`ticker` は出さず `ftd_symbol` を出す。`per_basis=prereg_yahoo` の行の `per_median` は Yahoo の株価から出た値なので出さない。`picks_us*.csv` を作り直したら、`data/site_dates.json` の日付も直す。

## 出力

| ファイル | 内容 |
| --- | --- |
| `picks_us.csv` | B 段を通過した会社と判定に使った値。`financial_debt_rule_skipped`=1 は金融業で、借入の基準を適用していない |
| `picks_us_history.csv` | 判定の窓（直近 5 期）の純利益・純資産・有利子負債・ROE・借入／純資産。対象日までに提出された値 |
| `picks_us_per.csv` | 一度でも選ばれた会社の、各対象日の PER（FTD）とその年の中央値。`per_median_basis=prereg_yahoo` の行は、価格の出所が違う値どうし |
| `picks_us_prices.csv` | 一度でも選ばれた会社の四半期・選定月・直近の価格と、同じ日の SPY |
| `picks_us_tracking.csv` | 会社ごとの価格の範囲、途切れ、補正した分割、保留の日付 |
| `picks_us_coverage.csv` | 対象日ごとの母集団・欠損の内訳 |
| `picks_us_check.csv` | 事前登録の結果との突き合わせ |
| `picks_us.meta.json` | 基準日・取得日・FTD の最新の価格日 |

## 実行

取得物は `.cache/sec/`（`--cache-root`）に置き、取得済みは取り直さない。前提として `raw/ftd/*.zip`、`raw/meta/tickers.json`、`fsdsf/`（FSDS の抽出。`sub`・`num`・`ext`）がある。**この 3 つを取得するスクリプトはリポに入っていない**（Issue #61 の実測で取得したもの）。定期実行にする時に取得を足す。

```
uv run --with numpy python3 scripts/build_picks_us.py prepare
uv run --with numpy python3 scripts/build_picks_us.py fetch-recent
uv run --with numpy python3 scripts/build_picks_us.py fetch-verify
uv run --with numpy python3 scripts/build_picks_us.py compute
uv run --with numpy python3 scripts/build_picks_us.py fetch-splits   # のあと compute をもう一度
```

SEC には毎秒 1 回以下で要求し、403 が返ったら中止する。User-Agent は各 PC の `~/.config/omaha-iwaku/sec-user-agent` から読み、sec.gov 以外には送らない。
