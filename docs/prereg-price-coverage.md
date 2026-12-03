# 価格の取得基盤と未判定率・途中終了率の実測（フェーズ1）

事前登録（[simulation-preregistration.md](simulation-preregistration.md)）§4.3・§7・§8 の、**A 段を通過した銘柄のうち形成日に株価が取れた割合（未判定率）と、評価日前に系列が終わる割合（途中終了率）**を、成績を計算する前に実測する。生存者バイアスの大きさを先に知るのが目的。**リターン・成績は計算も閲覧もしない。B 段（PER）も通さない**。結果として何が出ても、閾値・設計は変えない（事前登録 §0・§9）。数値の正本は CSV で、本文には書かない。

計算は [scripts/prereg_price_coverage.py](../scripts/prereg_price_coverage.py)、出力は [data/prereg_price_coverage.csv](../data/prereg_price_coverage.csv)（コホート別）と [data/prereg_price_coverage_reuse.csv](../data/prereg_price_coverage_reuse.csv)（既知のティッカー再利用例の検知）。A 段の定義・データは [prereg-a-stage-data.md](prereg-a-stage-data.md) のとおり（A 段通過数が [data/prereg_a_stage_counts.csv](../data/prereg_a_stage_counts.csv) と一致することを再取得したキャッシュで確認済み）。

## データ源と取得日

| 項目 | 取得元 | 取得日（データの終端） |
| --- | --- | --- |
| CIK→ティッカー | SEC `company_tickers_exchange.json`（事前登録 §2.2 は `company_tickers` と書くが、取引所つきの同じ対応表。1 CIK に複数ティッカーがありうる） | 2026-12-02 |
| 社名・旧社名 | SEC submissions API（`name`・`formerNames`）と、上の表の社名 | 2026-12-02 |
| EPS | SEC companyconcept API（`EarningsPerShareDiluted`、`USD/shares`） | 2026-12-02 |
| 日足 | Yahoo の非公式チャート API（調整後終値・終値・`events=div,splits`・メタ情報の `instrumentType`/`longName`） | 2026-12-02（**§5 のデータの終端**） |

- 取得量: 価格を取った銘柄は A 段通過かつティッカー対応ありの CIK の和集合（11 コホート合算の別銘柄数）に既知の再利用例を足した数（約 260 ティッカー。生データ約 56MB）。SEC は逐次・約 0.15 秒間隔（10 req/s 以内）、Yahoo は逐次・約 0.4 秒間隔。所要は各取得とも数分。失敗（通信・429）はなし。Yahoo の「該当なし」も 0 件だった（現在のティッカー表にある銘柄だけを引いたため）。
- 生データは `.cache/`（git 管理外）。**Yahoo のデータはコミットしない**。リポに入れるのは集計結果だけ（事前登録 §14）。CIK ごとの内訳（`.cache/pricecov/detail.csv`）も `.cache/` のみ。
- **取得の注意**: `range=max` を指定すると Yahoo は月足を返す。**日足は `period1=0` と `interval=1d` を明示して取る**（#8 の着手前調査から実装で変えた点。範囲は全期間で同じ）。

## 手順（再現）

```
uv run python3 scripts/prereg_a_stage.py fetch                 # A 段のキャッシュ（.cache/prereg/）
uv run python3 scripts/prereg_price_coverage.py fetch-tickers
uv run python3 scripts/prereg_price_coverage.py fetch-submissions
uv run python3 scripts/prereg_price_coverage.py fetch-eps
uv run python3 scripts/prereg_price_coverage.py fetch-prices
uv run python3 scripts/prereg_price_coverage.py compute        # ネットワーク無し。CSV を再生成
```

`compute` はキャッシュだけで再計算できる（パスは `--cache`・`--prereg-cache`・`--prices`・`--out`・`--reuse-out` で変えられる）。データの終端は `.cache/pricecov/meta.json` の `prices_fetched`。

## 定義（この実測で置いたもの。事前登録の設計・閾値は不変）

- **対象**: コホート年ごとの A 段通過 CIK。うち現在のティッカー表にある CIK を「ティッカー対応あり」とし、無いものは「ティッカー対応なし」（上場廃止・社名変更・ティッカー表に載らない）。**ティッカー対応なしは価格を取りに行かず、未判定群に入る**。
- **複数クラス（§2.2）**: クラス別の発行済株式数は、次元つきの値で A 段のキャッシュ（次元なしだけ）にないので時価総額が取れない。§2.2 のもう一つの代替（`WeightedAverageNumberOfDilutedSharesOutstanding` × 形成日の調整前終値）は、この実測では試していない。§2.2 の「取れなければ辞書順で最初」を使った（該当 CIK の数は CSV の `n_a_multi_ticker`）。フェーズ2 で時価総額で選ぶかは別途判断。
- **§8 の 3 条件**: (1) `instrumentType` が EQUITY、(2) 系列の最初の足の日付 ≤ 形成日、(3) 社名の一致率 ≥ 0.6。一致率は事前登録に式がないので次のように置いた: SEC 側の各名前（現社名・旧社名・ティッカー表の社名）ごとに、大文字化し `. ' ,` を削除し他の記号を空白にして語に分け、§8 の一般語を除いた語のうち Yahoo の社名（`longName`、無ければ `shortName`）の語に含まれる割合を取り、**名前ごとの最大**を一致率とする（一般語を除くと語が残らない名前は全語で数える）。
- **形成日に価格が取れた**（＝§8 の 3 条件を通り、形成日以前の最後の足が 10 日以内にあり終値がある）。それ以外の A 段通過が**未判定群**（事前登録 §4.3）。未判定率 = 未判定群 / A 段通過数。理由の内訳は、(a) ティッカー対応なし、(b) Yahoo で取れない、(c) §8 で落ちた（最初に落ちた条件の内訳 `n_first_fail_*`、3 条件それぞれ独立に落ちた件数 `n_fail_*`）、(d) 形成日付近の足がない（`n_no_bar_near_formation`）。
- **途中終了**: 評価日（形成日の 5 年後・10 年後。暦で数える）より **10 日より前（11 日以上前）**に最後の足がある（ちょうど 10 日前は「終わっていない」）。評価日がデータの終端より後なら `horizon_not_reached`（CSV では `h5_reached`/`h10_reached` が 0 で率は空欄）。**事前登録の途中終了率の分母は「B 段通過銘柄」だが B 段をまだ通さないので、この段階では「形成日に価格が取れた A 段通過銘柄」を分母にした代理値**で出す（フェーズ2 で B 段通過を分母にして再計算する）。分母（価格が取れた銘柄）が 0 件の年は、到達していても途中終了率は空欄にする。
- **EPS が正で価格が取れる件数**（`n_priced_eps_positive`）: 価格が取れた銘柄のうち、参照決算期（±16 日）の通期・10-K 系・filed ≤ 形成日の最新の `EarningsPerShareDiluted`（`USD/shares`）が正のもの。形成日の終値は Yahoo の `close` で、**分割補正済みの値**。事前登録 §4.2 の「当時の水準に戻した調整前終値」への復元は B 段（フェーズ2）で行う。PER の通過判定はしない。
- **母集団のうちティッカー対応がある CIK 数**（`n_population_with_ticker`）だけを数える（(b) の抽出元の価格取得はフェーズ2）。

## 既知のティッカー再利用例での検知の実測（§8）

[data/prereg_price_coverage_reuse.csv](../data/prereg_price_coverage_reuse.csv)。#8 の着手前調査の例（USG・SHLD・EMC・WB・DYN・BBT、旧 GM の CIK）と、現存の対照（AAPL・MSFT・JNJ・WM）を、**着手前調査の窓の 2006-04-30（コホート外）**と **2011-04-30（最初のコホート）**の 2 つの形成日で検査した。SEC 側の CIK は旧会社のもの、ティッカーは旧会社が使っていたものを Yahoo に渡す。

- 結果は CSV の `detected`（3 条件のどれかで落ちた）と `expected_detected` を参照。**現存 4 件の誤検出は 0 件**。再利用 6 例は両方の形成日で検知できた。
- **旧 GM の CIK（Motors Liquidation、旧社名 General Motors Corp）は 2006 年では検知できるが、2011 年では検知できない**（系列は 2010-11 に始まり、旧社名が現社名と同じ語になるので 3 条件を通る）。社名照合は旧社名を含めるため、新旧で名前が同じ会社の再利用は 2011 年以降の形成日では検知できない。**事前登録 §8 の設計の限界**で、設計は変えない。ただし今回の実測では CIK→ティッカーを現在の対応表から引くので、旧 CIK がティッカーを持つことは通常ない（旧 CIK は「ティッカー対応なし」に入る）。
- 試験した件数は少ない（§8 の注記のとおり）。

## 読むときの注意

- **現在のティッカー表から引くので、価格が取れた銘柄は現存の系列**（途中終了率が 0 に近いのは、このため。上場廃止銘柄は「ティッカー対応なし」として未判定群に入る）。生存者バイアスの主因はティッカー対応なし（CSV の `n_a_no_ticker`）。
- **§8 (3) の社名照合は、現存の正しい銘柄も落とす**（同じ CIK を現在のティッカーで引いており、再利用ではないのに社名の綴りが違う: 「V F」と「VF」、社名変更後の旧社名のみ一致など）。`n_fail_name_mismatch` に出る件数のほとんどは誤検出と考えられるが、**事前登録 §8 は「すべて満たす」を要求し、設計は変えない**ので、未判定に数える。誤検出の大きさをフェーズ2 以降に知らせるため、CIK ごとの一致率は `.cache/pricecov/detail.csv` にある。
- 同じ銘柄が複数のコホートに現れる（A 段通過の CIK は年をまたいで重なる）ので、コホート間の合計は別銘柄数ではない。
- Yahoo は非公式 API で、将来同じ値が返る保証がない。再計算は `.cache/` のキャッシュに対して行う。

## 限界

- 現存の系列のみ（上場廃止銘柄の価格は取れない。#8 の着手前調査で無料の代替は見つからなかった）。感度分析（§7）で幅を示す。
- 時価総額による複数クラスの選択は行っていない（辞書順の規則）。
- 形成日の終値は分割補正済みで、調整前終値への復元と B 段はフェーズ2。
- 途中終了率の分母は代理値（上記）。

## テスト

`tests/test_prereg_price_coverage.py`（ネットワーク無し）。実装の堅牢化として、EPS の日付が None・数値でも飛ばす、終値配列が日付より短い系列は「形成日の終値なし」とする、A 通過かつティッカーありが 0 件でも内訳 CSV をヘッダだけで書く、の 3 点を入れた。閾値・定義・出力 CSV は不変（再計算でバイト一致を確認）。

## フェーズ2 への申し送り

- EPS は、同じ提出日の事実が複数あるとき、入力の並びで後のものを採る（`filed >= best`）。フェーズ2 で EPS を使うときは、並びに依存しない決め方に直してから使う。
