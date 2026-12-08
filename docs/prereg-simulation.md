# 価格シミュレーションの実装メモ（事前登録フェーズ 2、Issue #8）

[simulation-preregistration.md](simulation-preregistration.md)（凍結。本書は変更しない）の §5〜§11 を計算する `scripts/prereg_simulation.py` の入力・出力・再現手順と、**文書にない選び**の一覧。成績の数値は書かない（結果は別ファイル）。コード中のコメントに節番号を付けてある。

> 情報提供・教育目的の分析であり、投資助言ではありません。

## 再現手順

前提: A 段のキャッシュ（`prereg_a_stage.py fetch`）とティッカー表（`prereg_price_coverage.py fetch-tickers`）が `.cache/` にある。numpy が要る。

```
uv run --with numpy python3 scripts/prereg_simulation.py fetch-universe --dry-run   # 件数だけ見る
uv run --with numpy python3 scripts/prereg_simulation.py fetch-universe             # 要ネットワーク・再開可能
uv run --with numpy python3 scripts/prereg_simulation.py compute                    # ネットワーク無し・決定的
uv run --with pytest --with pillow --with numpy python3 -m pytest                              # テスト
```

探索的・改訂版（Issue #16・#17。主結果と凍結文書は変えない。末尾の「探索的・改訂版」節）:

```
uv run --with numpy python3 scripts/prereg_simulation.py inventory-multiclass        # 複数ティッカーの CIK の一覧（計算なし）
uv run --with numpy python3 scripts/prereg_simulation.py fetch-universe --series-rule listed_equity   # 要ネットワーク。足りない価格だけ取る
uv run --with numpy python3 scripts/prereg_simulation.py compute --series-rule listed_equity
uv run --with numpy python3 scripts/diag_outliers.py [--series-rule R] [--exclude CIK ...] [--csv PATH]   # 外れ値診断
```

- `fetch-universe`: 11 コホートの母集団（§2.1）のうち、ティッカー対応のある CIK の全部について、submissions・EPS（`EarningsPerShareDiluted`）・日足（`period1=0`・`interval=1d`・`events=div,splits`）を、フェーズ 1 の取得関数（`prereg_price_coverage.py`）で `.cache/pricecov/` と `.cache/prices/` に保存する。キャッシュ済みはスキップ。加えて `^SP500TR`。SEC は逐次 + 0.15 秒間隔（10 req/s 以内）、User-Agent は汎用名 `omaha-iwaku research`、Yahoo は逐次 + 0.4 秒間隔。429・通信失敗は最大 4 回、5・15・45 秒の待ちで再試行。尽きた分は `FAILED` を出力し、終了時に `meta.json` の `sim_fetch_missing`（件数）と `.cache/pricecov/sim_fetch_missing.json`（一覧）に記録する。再実行で未取得分だけ取り直す。
- **データの終端（§5）** = `meta.json` の `sim_data_end`（`fetch-universe` の初回実行日。再開しても動かさない）。`compute` はこれを読む。
- `compute`: キャッシュだけから `data/prereg_simulation_cohorts.csv` と `data/prereg_simulation_verdict.csv` を作る。乱数は固定種で、浮動小数の和は `math.fsum`（順序に依らない）。同じ入力ならバイト一致。

## 処理の流れ（§節）

1. 母集団と A 段: `prereg_a_stage` の結果をそのまま使う（`prereg_price_coverage.cohort_sets`）。§8 の検査・名前一致・形成日の足の検査・EPS の選択・社名一覧も phase 1 の関数を import して使う。
2. 形成日・買い日・評価日（§3・§5）: 市場の暦は `^SP500TR` の取引日。形成日 = 4/30 以前で最後の取引日、買い日 = その翌取引日、評価日 = 形成日の 5・10 年後（暦。`add_months`）、売り日 = 評価日以前で最後の取引日。評価日 > データの終端なら `horizon_not_reached`。
3. 銘柄の評価: §8 の 3 条件と形成日の足を通ったものが「価格が取れた」。調整前終値 = Yahoo の（分割補正済み）終値に、その日より後の分割の比率を掛けて当時の水準に戻した値。EPS は、参照決算期末（含まない）から形成日（含む）までの分割の比率で割って同じ基準にする（metrics-definition §2）。PER = 調整前終値 / EPS（EPS > 0 のみ）。
4. B 段（§2.5・§4.2）: PER の中央値は「母集団のうち、価格が取れて EPS が正の銘柄」（A 段通過に限らない。偶数個は中央 2 つの平均。有理数で計算）。B 段通過 = A 段通過 かつ価格が取れた かつ PER ≤ 中央値。
5. 成績（§5）: 買値 = 買い日の調整後終値、売値 = 売り日の調整後終値、成績 = 売値 / 買値 − 1。等金額の単純平均。(a) は `^SP500TR` を同じ買い日・売り日で。
6. 感度分析（§7）: U = 未判定群（A 段通過 − A）、A = A 段通過かつ価格が取れた数、B = B 段通過数、k = `(2·U·B + A) // (2·A)`。途中終了（最終の足が評価日の 10 日超前）は (i) 最終の調整後終値で現金化（以後 0%）、(ii) −100%、(iii) (a) の成績。(ii)(iii) は n+k 件。
7. (b)（§6）: 価格が取れた候補（CIK 昇順）から、`numpy.random.default_rng([20261202, 年])` で非復元に n 件を 1,000 回。**抽出は 1 コホートにつき 1 回作り、5・10 年と 3 版で共有**。(i) は n 件、(ii)(iii) はその n 件の各版の成績に k 件を足した n+k 件。分位 T = 2L + E（L = 値より小さい数、E = 丸めない値の厳密な等号）。(c) = 価格が取れた全銘柄の等金額（(i) のみ）。
8. 判定（§9.2・§10）: (i) のみ。超過成績は有理数で符号・中央値を比べ、`3w ≥ 2m`、T の中央値 ≥ 1500（偶数個は和 ≥ 3000）。窓ごとの 3 値と全体ラベルの表、含める版・含めない版・「版間混在」。

## 出力

`data/prereg_simulation_cohorts.csv`（コホート × 窓 × 版 の 1 行。11 × 2 × 3）。`status` は `ok` / `a_pass_zero` / `p_undefined`（A=0。p が 0/0）/ `b_pass_zero` / `horizon_not_reached` / `no_market_data`。欠損の行は計数列だけ埋め、成績列は空。

| 列 | 意味 |
| --- | --- |
| `formation_date` | 形成日（4/30 以前で最後の `^SP500TR` の取引日） |
| `n_population` / `n_pool` | 母集団（§2.1）の件数 / うち価格が取れた件数（(b) の抽出元・(c)。PER 中央値はこのうち EPS が正のものだけ） |
| `n_a_pass` / `n_a_priced` / `n_unjudged` / `unjudged_rate` | A 段通過数 / A（価格が取れた）/ 未判定群 U / U ÷ A 段通過数 |
| `n_a_no_ticker` / `n_a_not_fetched` / `n_a_series_fail` / `n_a_check_fail` | 未判定群の内訳（§7）: ティッカー対応なし / 価格ファイル未取得 / Yahoo に系列なし / §8 の検査・形成日の足で不通過 |
| `n_tickered_no_submissions` / `n_tickered_no_eps` / `n_fetch_missing` | SEC の submissions / EPS が無い（ティッカー対応のある母集団銘柄のうち）の数 / 取得失敗の件数（meta） |
| `three_agree` / `n_no_return` | 3 本が一致する条件（k=0 かつ途中終了なし）なら 1 / `no_market_data` で成績が取れなかった銘柄数（指数だけ取れないときは 0。その場合は diag の `INDEX` を見る） |
| `per_median` | §2.5 の PER の中央値 |
| `n_b_pass` / `k` | B 段通過数 B（途中終了率の分母）/ k |
| `n_ended_early` / `ended_early_rate` | B 段通過銘柄のうち評価日前に系列が終わった数 / その割合（窓別） |
| `n_portfolio` | (i) は B、(ii)(iii) は B+k |
| `a_pass_ge5` | A 段通過 ≥ 5 なら 1（含めない版の条件） |
| `port_return` / `a_return` / `excess` / `win` | ポートフォリオ・(a) の成績、超過成績、勝ち（超過 > 0）なら 1 |
| `T` / `L` / `E` / `quantile` | (b) の T = 2L+E・L・E・T/2000（その版の (b) 分布に対するもの） |
| `c_return` / `diff_vs_c` | (c) の成績と差（(i) のみ） |
| `diff_vs_i` | (ii)(iii) と (i) の成績の差 |

`data/prereg_simulation_verdict.csv`: `scope`（`included` 含める版 / `excluded` 含めない版 / `final`）× `item`（`window5` / `window10` / `overall`）。`window*` 行は `state`（通る・通らない・判定不能）、有効数 `n_valid`、勝ち数 `n_wins`、超過成績の中央値、3 条件（1/0）、T の中央値。`overall` 行は全体ラベル。`final` 行は版間混在の判定と両ラベル（`detail`）。有意性・p 値は出さない（§11）。

## 文書にない選び（結果を見る前に決めた）

1. **形成日の暦**: 形成日 = `^SP500TR` の 4/30 以前で最後の取引日。評価日はこの形成日から数える（phase 1 は 4/30 から数えた。週末の年は 1〜2 日のずれ）。A 段の財務（`filed` ≤ 形成日）と EPS の `filed` は A 段と同じ 4/30 のまま（§9 の表を変えないため）。
2. **買い日・売り日は銘柄ごとに自分の系列**: 買値 = その銘柄の、形成日より後の最初の足の調整後終値（調整後終値が無ければ以降で最初に取れる足）。売値 = 評価日以前で最後の足（調整後終値が無ければ遡る）。(a) は `^SP500TR` の同じ規則。
3. 形成日の後に足が無い（形成日が系列の最終日）銘柄は、買値 = 形成日の足とし、成績 0%（「最終の足で現金化」と同じ扱い）。**§5（買値 = 翌取引日）の例外**。
4. 調整後終値が全く取れない銘柄は、§8 を通っても「価格が取れない」（`check_fail:no_buy_price`）に入れる。
5. **途中終了の判定**: phase 1 と同じ（最終の足が評価日の 10 日超前）。**§7 の文言「評価日前に終わった」より緩い選び**。理由: データの欠け・取引停止を上場廃止と誤認しないため。影響: 評価日の 10 日以内に終わった銘柄は途中終了にならず、最終の足を売値とする。`^SP500TR` の最終の足が評価日の猶予より前なら、その窓は `horizon_not_reached`。
6. **複数クラスの銘柄選び**: ティッカーの辞書順で最初（時価総額が最大のクラスは、クラス別の株数が A 段のキャッシュに無いため取れない。phase 1 と同じ）。
7. **分割履歴**: 日足と同じ Yahoo の応答（`events.splits`）から取る（実験 1 は別 API の `interval=3mo`）。日付は `gmtoffset` を足した現地日。分割当日の終値は分割後の水準なので、その日の分割は掛けない。
8. **数値の扱い**: 調整前終値・EPS・PER・超過成績は有理数（`Fraction`）、成績の平均は `math.fsum`。出力の小数は 8 桁。
9. **欠損の優先順**: `a_pass_zero` → `p_undefined` → `b_pass_zero` → `horizon_not_reached` → `no_market_data`。構造的な欠損（前 3 つ）は両窓に付く。
10. 評価窓で、母集団の価格が取れる銘柄の成績が 1 つでも取れない、または `^SP500TR` の成績が取れないときは `no_market_data`（コホート欠損）。**事前登録にない欠損理由**。出力列 `n_no_return` に銘柄数、`.cache/pricecov/sim_no_market_data.csv` に CIK（指数は `INDEX`）を出す（compute のたび書き直す。診断が空なら見出しのみ）。指数だけ取れないときは `n_no_return` は 0。
11. **PER 中央値の分母**に `no_buy_price` で落ちた銘柄は入らない。
12. 母集団の価格を取る対象は「ティッカー対応のある母集団 CIK」全部（A 段通過に限らない。PER 中央値・(b)・(c) に要る）。
13. 実行環境: numpy は `uv run --with numpy`（リポに依存管理ファイルは無い）。
14. **取得失敗での停止**: `compute` は `.cache/pricecov/meta.json` の `sim_fetch_missing` の合計が 0 でない（または未記録）なら停止する。明示フラグ `--allow-missing` のときだけ続行し、件数を `n_fetch_missing` 列と `<out>.meta.json`（出力 CSV の隣。numpy のバージョン・乱数の種・データの終端・取得失敗の件数）に書く。`sim_fetch_missing` 自体は取得側の `.cache/pricecov/meta.json` にある。未取得の価格ファイルは `n_a_not_fetched`（Yahoo に系列なし `n_a_series_fail` とは別）、SEC の submissions / EPS が無い（未取得・404）銘柄は `n_tickered_no_submissions` / `n_tickered_no_eps`（分母は「ティッカー対応のある母集団銘柄」全部。A 段通過に限らない）に数える。
15. **売値が 0 以下**: 最終の調整後終値が 0 以下なら売値 0（成績 −100%）。None は前の足を探す。買値は正の値が要る（0 以下・None の足は飛ばして以降で最初の正の値）。**既知の限界**: 評価日の足の adjclose=0 が Yahoo の欠損不具合でも −100% になる。
16. **EPS の分割補正の範囲**: 参照決算期末（含まない）から、終値を当時の水準に戻した足の日（含む）まで。遡及修正済みの EPS を使うと二重に補正しうるが、metrics-definition §2 と同じ流儀のため変えない（既知の偏り。下の限界）。
17. **クラス別 EPS（次元つき）**: companyconcept は次元なしの値だけを返すので、クラス別 EPS しかない銘柄は EPS が取れず B 段不合格になる。
18. **3 本の一致**: `three_agree` = k=0 かつ B 段通過銘柄に途中終了なしのとき 1（§7）。

## 取得の見積もり

対象は 11 コホートの母集団の和集合のうち、現在のティッカー対応がある CIK。`fetch-universe --dry-run` が件数と未取得数を出す（実測はこの文書に書かない）。目安: 母集団は 805〜1,447 件 × 11、重複を除くと数千 CIK、現在のティッカーがあるのは半分前後。SEC 2 種で 1 件あたり約 0.2 秒、Yahoo は約 0.7 秒（間隔 0.4 秒 + 通信）。1,500 銘柄なら Yahoo 約 20 分、SEC 約 10 分。日足の gz は 1 件 100〜300 KB 程度で、全体で数百 MB。`.cache/` に置きコミットしない（§14）。

## 限界

事前登録の §13 のとおり。さらに、`sim_data_end` は取得開始日なので、フェーズ 1 などで先に取得した系列が古い場合、その銘柄の最終の足が数日古いことがある（評価日が終端の直近のときだけ途中終了の判定に影響する）。必要なら該当の `.cache/prices/*.json.gz` を消して `fetch-universe` を再実行する。

## 追加の限界

- PER は、遡及修正済みの EPS を分割補正すると過大に出うる（選び 16）。PER 中央値・B 段の通過がその分ずれうる。
- 参照決算期末（`ref_end`）は FSDS の `ddate` が月末に丸められるため、最大約 0.5 か月ずれる。分割が決算期末の近くにあるとき、EPS の補正有無に影響しうる。

## 探索的・改訂版（Issue #16・#17。事前登録後に見つかった不具合への対応）

結果を見たあと、複数クラス銘柄で優先株（例: FISI → FIISO、OTC）の系列を辞書順で選んだ不具合が見つかった。**凍結文書（`simulation-preregistration.md`）と主結果の CSV（`data/prereg_simulation_cohorts.csv`・`_verdict.csv`）は変えない**。改訂は探索的なものとして、別の出力に併記する。

- **`--series-rule {orig,listed_equity}`**（`fetch-universe`・`compute`。既定 `orig`）。`orig` は事前登録どおり（ティッカーの辞書順で最初）で、出力・meta・診断ファイルとも 1 バイトも変わらない。
- **`listed_equity` の定義**: 1 CIK の複数ティッカーのうち、(1) SEC `company_tickers_exchange.json` の取引所が `LISTED_EXCHANGES` で、かつ (2) Yahoo の価格キャッシュの `meta.instrumentType` が `EQUITY` のものを、辞書順で最初に選ぶ。**該当が 1 つも無ければ従来（`orig`。全体の辞書順）**。**価格キャッシュが無い候補は「EQUITY と確認できない」として扱い、EQUITY 候補に数えない**。単一ティッカーの CIK は常に `orig` と同じ。
- **規則の理由と決め方**: 事前登録 §8 の (1)（EQUITY）と、結果を見たあとに見つかった優先株（OTC）・ETN（例: JPM が §8 で落ちて価格なし扱いのまま、辞書順で先の NYSE 上場の ETN `AMJB` が選ばれていた）・投信の取り違えを避けるため。**規則は成績を見る前に、`inventory-multiclass` の棚卸し（複数ティッカーの CIK 200 件・653 ティッカー。取得日 2026-12-03）だけから決めた**（Issue #16 に決定を残してある）。クラス別の時価総額（§2.2 の本来の規則）はクラス別の株式数が取れないので使わない。取引所上場だけを優先する案は、NYSE 上場の ETN を直せないため採らなかった。CHRD（再編のつなぎ目）・WBHC（不明）は規則に入れない。
- **`LISTED_EXCHANGES`**: `prereg_price_coverage.py` の定数。SEC `company_tickers_exchange.json` の実値（取得日 2026-12-03。Nasdaq 4341・NYSE 3252・OTC 2544・None 153・CBOE 44・TXSE 14）で確定した `NYSE`・`NASDAQ`・`CBOE`・`TXSE` の 4 つ（比較は大文字化）。TXSE は 2025 年以降に上場が始まった取引所で、取引所上場に数える。OTC・空欄は数えない。**この決定は成績を見る前に行った**。`inventory-multiclass` は先頭に、tickers.json に実際にある exchange 値の一覧（ティッカー数・上場とみなすか）と、`LISTED_EXCHANGES` にあって実データに無い値を `#` 行で出す。`is_listed` 列は未知の exchange 値の確認用。
- **EQUITY 判定の関数と、系列が取れない候補（結果を見る前の決定）**: `compute`・`diag_outliers.py`・`inventory-multiclass` は同じ関数 `equity_checker` を使う。見るのは価格キャッシュの `chart.result[0].meta.instrumentType` だけ。**系列が空（timestamp が無い等）でも meta が EQUITY なら EQUITY 候補として扱い、飛ばさない**（その候補が選ばれて価格なし扱いになりうるが、成績で選びを変えないため、この扱いに固定した）。キャッシュが無い・読めない・meta が無いものは EQUITY と確認できないとして数えない。
- **実行順の注意**: `inventory-multiclass` の `chosen_listed_equity` は、`fetch-universe --series-rule listed_equity` で候補の価格を取り、**その後に作り直すまで `orig` と同じ**（候補のキャッシュが無く EQUITY と確認できないため）。取得後に `inventory-multiclass` を再実行する。
- **`tickers.json` の exchange**: `group_tickers` は同じティッカーに取引所の違う行があれば最初の行を採る。実データ（取得日 2026-12-03）は 10,348 行がすべて別ティッカーで、同一ティッカー・複数 exchange は 0 件（この選びが結果に影響しない）。
- **出力先**: `listed_equity` の `compute` は `data/prereg_simulation_cohorts_listed_equity.csv`・`data/prereg_simulation_verdict_listed_equity.csv`・`<out>.meta.json`（`series_rule` を含む）に出す。`--out`・`--verdict-out` で変えられる。`listed_equity` で主結果のファイル（`realpath` を小文字化して比較。symlink 経由も含む）を指すと停止し、逆に `orig` で名前が `*_listed_equity.csv` のファイルを指すのも拒否する（取り違え防止。警告ではなく拒否）。診断は `.cache/pricecov/sim_no_market_data_listed_equity.csv`。
- **取得**: `fetch-universe --series-rule listed_equity` は、現行の選び（fallback 用）に加えて、**複数ティッカーの CIK の取引所上場ティッカー全部**（候補）の価格を（キャッシュ済みはスキップして）取り、失敗の記録は `meta.json` の `sim_fetch_missing_listed_equity`・`sim_fetch_missing_listed_equity.json` に分ける（`compute` も同じキーで止まる）。主結果用の記録は動かさない。`meta.json` の更新はロック（`fcntl.flock`、`meta.json.lock`）を取って読み直し、必要なキーだけ書く。それでも **`fetch-universe` を同時に別プロセスで走らせない**（同じ価格ファイルを二重に取りに行く。meta は守られるが取得は重複する。`fetch-tickers` など `prereg_price_coverage.py` 側の meta 書き込みはロック対象外）。
- **`inventory-multiclass`**（計算なし・成績は使わない）: 11 コホートの母集団の和集合で、1 CIK に複数ティッカーがある CIK の、ティッカー・取引所・上場か・どちらの規則（`chosen_orig`・`chosen_listed_equity`）で選ばれるか・（価格キャッシュがあれば）`instrumentType`・系列の開始日・日数・終値の最初と最後を出す。キャッシュに無い列は空欄。出力先は `--inventory-out`（既定 `.cache/multiclass_inventory.csv`。リポには出さない）と標準出力。
- **`scripts/diag_outliers.py`**（#17。外れ値診断。キャッシュのみ・ネットワーク無し）: (a) 全窓で成績が +1000% 超（`--threshold`、既定 10 = +1000%）の銘柄の CIK・ティッカー・社名・買値・売値（最大の窓の調整後終値）・最大日次変化率、(b) `--exclude` の CIK 群を母集団・A 段通過・プールから除いたときの 5・10 年の分位の中央値と (c) との差の中央値（除外なしの値も併記）、(c) その CIK が (b) の 1,000 回の抽出に含まれる回数（コホートごと。抽出は 5・10 年共通）、(d) 調整前終値 / 調整後終値の比の最大・最小。`--series-rule`（既定 `orig`）で系列選びを `prereg_simulation.py` と揃えられる。除外 CIK の既定は空（結果に合わせた既定は持たない）。標準出力と、任意で `--csv`（縦持ち。`data/` 配下には書かない）。計算は `prereg_simulation.py` の関数をそのまま使う。

文書にない選び（改訂版）: 取引所の判定は `LISTED_EXCHANGES` の定数で固定（上の 4 つは実値で確定。将来 SEC に新しい取引所値が現れたら `inventory-multiclass` の先頭の一覧と `is_listed` で見つかる）。`orig` 以外の規則で価格キャッシュが足りないときの取得失敗の記録は規則ごとに分ける。`compute` は 1 回に 1 つの規則だけを計算する（orig と listed_equity の差分は、別々に実行した出力を比べる）。`diag_outliers.py` の買値・売値は、最大成績の窓について `evaluate_stock`・`stock_window_return` と同じ手順で引き直す。
