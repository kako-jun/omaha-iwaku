# omaha-iwaku

## このサイトの目的

kako-jun の言葉（2026-12-09。「居間」は「今の」）:

> またバークシャーの話になってるぞ。それは関係ないだろ。バークシャーの基準で居間のアメリカ株とか日本株を買ったら？という話と、それをふまえて今日はこの株がその基準に当てはまるという話だけを書くサイトだぞ。バフェット買った具体的な銘柄なんて書くものじゃないだろ

**バークシャー／バフェットが実際に買った銘柄は、紙面に書かない。** `data/holdings.csv` などの買付の記録は、基準づくりと過去の実験の材料であり、掲載する内容ではない。

バフェットが株主への手紙に書いた基準を整理し、サイト「オマハ曰く」にするリポジトリ。サイトは公開していて、米国株の過去の検証と、米国・日本で条件に当てはまる会社を載せている。実験で傾向が出なければ、**傾向なしも正当な結論**として扱う。

> 情報提供・教育目的の分析であり、投資助言ではありません。個別銘柄の売買を勧めるものではありません。

## 構成

| パス | 内容 |
| --- | --- |
| [docs/experiment-1.md](docs/experiment-1.md) | 実験 1 の手順・結果・結論・限界（正本） |
| [docs/metrics-definition.md](docs/metrics-definition.md) | 指標の定義と「取得時点」の置き方（正本） |
| [docs/experiment-2.md](docs/experiment-2.md) | 実験 2（買付後の勝ち負けと取得時指標）の手順・結果・結論・限界（Issue #6） |
| [docs/forward-returns-definition.md](docs/forward-returns-definition.md) | 成績・勝ち負け・欠損・統計手法の定義（成績の計算前に固定） |
| [data/holdings.csv](data/holdings.csv) | 買付銘柄ごとの取得時指標・出典・信頼度（`scripts/build_holdings.py` の生成物） |
| [data/candidates.csv](data/candidates.csv) | 対象銘柄と買付四半期・出典（入力） |
| [data/manual_inputs.csv](data/manual_inputs.csv) | 10-K から転記した値（入力） |
| [scripts/build_holdings.py](scripts/build_holdings.py) | 入力から `holdings.csv` を生成（SEC XBRL / Yahoo の日足を取得） |
| [scripts/summarize.py](scripts/summarize.py) | `holdings.csv` から指標の分布を表示 |
| [data/forward_returns.csv](data/forward_returns.csv) | 買付後 1・3・5・10 年の成績と勝ち負け（`build_forward_returns.py` の生成物） |
| [scripts/build_forward_returns.py](scripts/build_forward_returns.py) | 調整後終値から成績・勝ち負けを生成（Yahoo の日足を取得） |
| [scripts/compare_winners_losers.py](scripts/compare_winners_losers.py) | 勝ち群と負け群の指標を比較（順位和検定・効果の大きさ） |
| [docs/experiment-3.md](docs/experiment-3.md) | 実験 3（ROE の高さはバフェット固有か。同年の市場全体の分布との比較）の手順・結果・結論・限界（Issue #4） |
| [docs/baseline-definition.md](docs/baseline-definition.md) | ベースライン比較の定義（比較対象・サイズ補正・分位・検定。結果の計算前に固定） |
| [data/baseline_roe_percentiles.csv](data/baseline_roe_percentiles.csv) | 各銘柄の ROE の同年分布での分位（`build_baseline.py` の生成物） |
| [scripts/build_baseline.py](scripts/build_baseline.py) | SEC XBRL frames から同年の ROE 分布を作り分位を出す（要ネットワーク、`.cache/baseline/` に保存） |
| [scripts/compare_baseline.py](scripts/compare_baseline.py) | 分位の集計と無作為抽出検定・二項検定 |
| [docs/criteria.md](docs/criteria.md) | 手紙から抽出した基準の一覧・根拠の年・引用の検証規則（Issue #3） |
| [data/criteria.csv](data/criteria.csv) | 基準の台帳（質的/数値・実験1の指標との対応） |
| [data/quotes.csv](data/quotes.csv) | 各基準の根拠となる手紙の原文引用（英語・年・出典 URL） |
| [data/dropped_quotes.csv](data/dropped_quotes.csv) | 基準の根拠にしなかった言葉と理由（Issue #44） |
| [data/criteria_proposals.csv](data/criteria_proposals.csv) | 全手紙の通読で出た基準の候補と、入った基準（Issue #44） |
| [scripts/fetch_letters.py](scripts/fetch_letters.py) | 手紙を公式の一覧から取得しテキスト化（`.cache/` に置く・リポには入れない） |
| [scripts/verify_quotes.py](scripts/verify_quotes.py) | 引用が手紙の本文にそのまま含まれることを検査 |
| [docs/mistakes.md](docs/mistakes.md) | 手紙から抽出した失敗（事例と原因）・基準との対応（Issue #7） |
| [docs/simulation-preregistration.md](docs/simulation-preregistration.md) | 過去の銘柄での基準シミュレーションの事前登録（結果を見る前に固定・変更しない。Issue #8） |
| [docs/prereg-a-stage-data.md](docs/prereg-a-stage-data.md) | A 段通過数の実測（事前登録 §9）のデータ源の選定理由・companyfacts との差・ROE の一致確認（Issue #8） |
| [scripts/prereg_a_stage.py](scripts/prereg_a_stage.py) | 形成日ごとの母集団と A 段通過数を、価格を使わず数える（FSDS・full-index を `.cache/prereg/` に絞って保存） |
| [data/prereg_a_stage_counts.csv](data/prereg_a_stage_counts.csv) | コホートごとの母集団件数・A 段通過数など（`prereg_a_stage.py` の生成物） |
| [docs/prereg-price-coverage.md](docs/prereg-price-coverage.md) | 価格の取得基盤と、A 段通過銘柄の未判定率・途中終了率の実測（事前登録 §4.3・§8。成績は計算しない。Issue #8 フェーズ1） |
| [scripts/prereg_price_coverage.py](scripts/prereg_price_coverage.py) | ティッカー対応・Yahoo の日足・§8 の検査から未判定率・途中終了率を数える（取得は `.cache/` に保存） |
| [data/prereg_price_coverage.csv](data/prereg_price_coverage.csv) | コホートごとのティッカー対応・価格取得・§8 の検査・未判定率・途中終了率（`prereg_price_coverage.py` の生成物） |
| [data/prereg_price_coverage_reuse.csv](data/prereg_price_coverage_reuse.csv) | 既知のティッカー再利用例での §8 の検知の実測 |
| [docs/prereg-simulation.md](docs/prereg-simulation.md) | 価格シミュレーション（事前登録 §5〜§10）の実装メモ・出力列・文書にない選び・再現手順（Issue #8 フェーズ2） |
| [docs/simulation-results.md](docs/simulation-results.md) | 価格シミュレーションの結果・複数クラスの系列選びを直した改訂版（事前登録の判定表どおり。5 年「通らない」・10 年「通る」・全体「混在」。有意性は主張しない） |
| [docs/picks-us.md](docs/picks-us.md) | 年ごとの選定銘柄と直近の該当銘柄を後から再現するデータの定義（`scripts/build_picks_us.py`。事前登録の検証とは別。出力は `data/picks_us*.csv`、公開する価格は SEC の FTD。Issue #66） |
| [docs/recalc-method.md](docs/recalc-method.md) | 株価が無かった会社も入れる「直した計算」の手法（成績を計算する前に固定。事前登録の後の追加分析。Issue #69） |
| [docs/recalc-results.md](docs/recalc-results.md) | 直した計算の結果（`scripts/recalc_us.py`。事前登録の値と並べて段階ごとに表示。紙面の検証欄と 2011〜2021 年の一覧はこの値） |
| [scripts/prereg_simulation.py](scripts/prereg_simulation.py) | `fetch-universe`（母集団の価格・EPS・社名を `.cache/` に取得）と `compute`（コホート別の成績・(a)(b)(c)・感度分析・判定を計算。ネットワーク無し） |
| [scripts/diag_outliers.py](scripts/diag_outliers.py) | フェーズ2の外れ値診断（成績 +1000% 超の銘柄・指定 CIK を除いた再計算・抽出回数・調整前後の比。Issue #17。主結果の CSV は書き換えない） |
| [docs/prereg-simulation.md](docs/prereg-simulation.md#探索的改訂版issue-16・17事前登録後に見つかった不具合への対応) | 探索的・改訂版: `--series-rule listed_equity`（出力は `data/prereg_simulation_*_listed_equity.csv`）と `inventory-multiclass`（Issue #16） |
| [docs/japan-screen.md](docs/japan-screen.md) | 日本株への当てはめの定義（4 条件・正規化レコードの形式・事前登録との違い・EDINET の利用条件と未確認点。Issue #47） |
| [scripts/edinet_fetch.py](scripts/edinet_fetch.py) | EDINET API から有価証券報告書の CSV を取り、正規化レコードを作る（要 APIキー。取得物は `.cache/edinet/`） |
| [scripts/japan_screen.py](scripts/japan_screen.py) | 正規化レコードに 4 条件を当て、通過した会社の全件と除外・欠損の件数を出す（`.cache/japan/`） |
| [scripts/rog_edinet_nightly.ps1](scripts/rog_edinet_nightly.ps1) / [scripts/rog_register_task.ps1](scripts/rog_register_task.ps1) | EDINET の取得から判定までを Windows（kako-rog）で夜間に回すスクリプトと登録（手順は [docs/japan-screen.md](docs/japan-screen.md)） |
| [scripts/build_picks_japan.py](scripts/build_picks_japan.py) | 日本の該当銘柄のうち紙面に載せる分を `data/picks_japan*` に書き出す |
| [data/site_dates.json](data/site_dates.json) | 紙面の最終チェック日と最終更新日 |
| [data/mistakes.csv](data/mistakes.csv) | 失敗の台帳（事例/原因・初出の年・対応する基準） |
| [data/mistake_quotes.csv](data/mistake_quotes.csv) | 各失敗の根拠となる手紙の原文引用（英語・年・出典 URL） |
| [scripts/verify_mistakes.py](scripts/verify_mistakes.py) | 失敗の引用の検証と台帳の整合の検査 |
| [docs/design-references.md](docs/design-references.md) | 英国タブロイド紙面と FT のピンク紙のデザイン調査（実物の観察記録。Issue #12） |
| [docs/site.md](docs/site.md) | 新聞紙面モックアップのビルド・プレビュー・デプロイ方法とデザイン根拠の要約（Issue #12） |
| [scripts/build_site.py](scripts/build_site.py) | `data/` から第一面と会社ごとの詳細ページを `dist/` へ生成（標準ライブラリのみ。銘柄の組版は [scripts/site_picks.py](scripts/site_picks.py)。JS は場面イラストのランダム表示、市場のタブと詳細の表示、訪問カウンタ、下部の余白だけ） |
| [art/paper/](art/paper/) | 紙テクスチャの素材（生成した無地の新聞用紙8枚の明度と粒の切り出し。`dist/` には含めない） |
| [scripts/generate_paper_texture.py](scripts/generate_paper_texture.py) | `art/paper/` から `site/assets/paper*.webp` を生成（要 numpy・Pillow） |
| [scripts/generate_ink_texture.py](scripts/generate_ink_texture.py) | インクの素材 `site/assets/ink-*.webp` と `style.css` 内のマスクを生成（seed 固定、要 numpy・Pillow） |
| [site/](site/) | サイトの素材（`style.css`・`counter.js`・`clearance.js`・`markets.js`・`_redirects` と `assets/` の紙テクスチャ・場面イラスト6点。生成物は `dist/` で gitignore 済み） |

## 使い方

```
uv run python3 scripts/build_holdings.py   # データを再生成（要ネットワーク）
uv run python3 scripts/summarize.py        # 分布を表示
uv run python3 scripts/build_forward_returns.py  # 買付後の成績（要ネットワーク）
uv run python3 scripts/compare_winners_losers.py # 勝ち群・負け群の比較
uv run python3 scripts/build_baseline.py   # 同年の ROE 分布と分位（要ネットワーク）
uv run python3 scripts/compare_baseline.py # 分位の集計と検定
uv run python3 scripts/fetch_letters.py    # 手紙を .cache/letters/ に取得（要ネットワーク・curl・pdftotext）
uv run python3 scripts/verify_quotes.py    # 引用の検証（全件通れば終了コード 0）
uv run python3 scripts/verify_mistakes.py  # 失敗の台帳の引用・整合の検証（全件通れば終了コード 0）
uv run python3 scripts/build_site.py       # 静的サイトを dist/ へ生成（詳細は docs/site.md）
uv run python3 scripts/edinet_fetch.py fetch    # EDINET から有報の CSV を取得（要ネットワーク・APIキー。詳細は docs/japan-screen.md）
uv run python3 scripts/edinet_fetch.py extract  # 正規化レコードを作る
uv run python3 scripts/japan_screen.py --records .cache/edinet/records-YYYY-MM-DD.jsonl --as-of YYYY-MM-DD  # 日本株の判定
```

`build_forward_returns.py` は `.cache` に日足が無いと Yahoo から取得するため、Yahoo 側の調整値の変化で `data/forward_returns.csv` の値が数 ppm 程度ずれることがある。

## テストの実行方法

```
uv run --with pytest --with pillow --with numpy python3 -m pytest   # tests/（観点表は各テストの冒頭 docstring）。ネットワーク不使用。素の `uv run pytest` は PIL が無く test_ink が落ちるので、この形で実行する
```
