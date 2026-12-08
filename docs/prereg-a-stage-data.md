# A 段通過数の実測：データ源の選定と companyfacts との差

事前登録（[simulation-preregistration.md](simulation-preregistration.md)）§9 の表を、**価格・成績を使わずに**実測するための手段の記録。計算は `scripts/prereg_a_stage.py`、出力は [data/prereg_a_stage_counts.csv](../data/prereg_a_stage_counts.csv)。結果の数値そのものは事前登録 §9 の表に書く（ここには書かない。数値の正本は CSV）。

## 選んだ手段と理由

- **SEC Financial Statement Data Sets（FSDS）**の四半期 zip（`sub.txt` と `num.txt`）を使う。2009 年第 2 四半期〜2021 年第 2 四半期の 49 本。
- 理由:
  - **as-filed** で、提出ごと（`adsh`）に `filed`（提出日）が付く。形成日以前に提出された値だけを使う（§3）規則をそのまま実装できる。
  - `sub.txt` に SIC・`stprinc`（設立州）・提出書類種別がある。
  - 候補の companyfacts を CIK ごとに取ると、1 万を超える CIK への要求になる（1 社あたり数 MB）。FSDS は 49 本（新しい四半期は各 約 90MB）の取得で足りる。
- 取得したら 10-K 系（10-K・10-KT・10-K/A・10-KT/A）の行と、必要タグの無次元・USD・us-gaap の値だけを `.cache/prereg/` に絞って保存し、zip は消す（ピークのディスク使用は zip 1 本分）。
- 母集団の参照用に、SEC full-index の `form.gz`（四半期ごと）から 10-K 系の提出者（CIK）の数も数える（FSDS が XBRL を持つ提出者だけである点の確認用）。

## companyfacts との差（事前登録 §2.1 の物差しとの対応）

| 項目 | 事前登録・実験 1〜3（companyfacts） | この実測（FSDS） |
| --- | --- | --- |
| 値の単位 | `filed` 付きの個別値 | 提出（`adsh`）ごとの値。`sub.filed` を付ける |
| 次元（Dimension） | 次元なしの事実だけ | `segments` と `coreg`（共同登録者）が空の行だけ。companyfacts は次元つきを含まないので揃う |
| タグ | `us-gaap` | `version` が `us-gaap` で始まる行だけ（独自拡張タグを除く） |
| 通期の純利益 | 期間 340〜380 日（実験 1）／約 330〜400 日（§2.1） | `qtrs` が 4 の行（四半期数で 4。52・53 週決算を含む）。10-KT の移行期間など `qtrs`≠4 のものは通期とみなさない |
| 同じ期間の複数の値 | `filed` ≤ 形成日の最新（§3） | 同じ。タグ・期末・期間ごとに `filed` ≤ 形成日で最新の提出の値 |
| 前年欄 | 同じ 10-K に載る前期の値も数える（§2.4） | 同じ（num.txt には比較年の列も入っている） |
| SIC・設立州 | submissions の**現在値** | その提出時点の値（`sub.txt` の `sic`・`stprinc`・`countryinc`）。`filed` ≤ 形成日の提出のうち、州か国が空でない最新。**現在値ではなく当時の値**になる点が事前登録の記述（§4.4・§2.1）と異なる |
| 米国法人の判定 | `stateOfIncorporation` が米国の州または DC。取れなければ除外 | `stprinc` が米国の州または DC なら米国法人。州が空で国も空（または国が `US` で州なし）なら「取れない」として除外（`n_no_stprinc`）。州が米国の州でなく国または外国の州コードがある（KY・BM・カナダの州など）ものは非米国（`n_nonus`）。FSDS は外国法人の `stprinc` を空にするので、国（`countryinc`）を併せて見ないと「取れない」と「外国」が混ざる |
| 期末日（`ddate`） | 実際の期末日 | **FSDS の `ddate` は月末に丸められる**（52・53 週決算の期末が数日ずれる。例: Apple の 2015-09-26 は 20150930）。`reference FY age` は丸め後の期末で数えるので、最大約 0.5 か月のずれがある。15 か月の判定も丸め後の期末で行う |
| 純資産 | `StockholdersEquity`（実験 3 は包括タグも） | 同じ優先順（`StockholdersEquity`、無ければ非支配持分を含む包括タグ） |
| 有利子負債 | metrics-definition §4 の優先順 | 同じ優先順（総額タグ → 長期+流動 → 一部タグ）。一部タグ（`SeniorNotes`・`NotesPayable`・`ConvertibleNotesPayable`）のみでも取れた扱い。**この一部タグは metrics-definition §4 に載っておらず、実験 1 のコード（`scripts/build_holdings.py` の `first(facts, ["SeniorNotes", ...])`）にだけある**。この実測は実験 1 のコードに合わせた（`scripts/prereg_a_stage.py` の `DEBT_PARTIAL_TAGS`） |

- 実験 1 は「最初に提出された値」、事前登録は「形成日以前の最新」。**突合（check-roe）は実験 1 に合わせて最初の値で行う**。
- 母集団の列挙は、XBRL を持つ提出者（FSDS の `sub.txt`）に限られる。XBRL を持たない 10-K 提出者は財務が取れず、どの基準も計算できないので、母集団に入らない（full-index の件数との差が出る）。

## 実験 1〜3 の ROE との一致確認

`uv run python3 scripts/prereg_a_stage.py check-roe` が、`data/holdings.csv` の ROE（実験 1）と、FSDS の最初に提出された値から出した ROE を、許容 0.0001 で突き合わせる。実験 1 の `holdings.csv` のうち 2021 年第 2 四半期までに提出された 12 件（MA・V・IBM・DVA・CHTR・AAPL・DAL・AMZN・KR・OXY・CVX・TMUS）で、**12 件すべて一致**（差 0）、残り 5 件（ALLY・LEN・NVR・POOL・CB）は提出が取得範囲（〜2021Q2）より後なので比べられない。一致の確認で分かった差は 2 つ: 期末日の月末丸め（上表。突合は期末との差 16 日以内で同じ期末とみなす）と、純利益が `ProfitLoss` のみの会社（IBM）で `NetIncomeLoss` が無いこと（実験 1 と同じく `ProfitLoss` で補う）。

## 出力 CSV の列（`data/prereg_a_stage_counts.csv`）

- `n_fullindex_ciks_18m`: full-index で、形成日の前 18 か月に 10-K 系を提出した CIK の数（XBRL の有無を問わない参考値）。`n_fsds_10k_ciks_18m`: 同じ窓で FSDS に現れる（XBRL を持つ）CIK の数。2011 年は XBRL の段階導入（§2.4）で FSDS 側が狭い。
- `n_ref_fy`: 参照決算期（形成日の 15 か月以内の通期の純利益が取れた）がある CIK 数。`n_size_equity_all`: そのうち総資産 20 億ドル以上かつ純資産が正（設立地を問わない）。`n_no_stprinc`・`n_nonus`: そのうち設立地が取れず除外・非米国で除外した数。`n_population`: 残り＝母集団（§2.1）。
- `n_roe_pass`・`n_debt_pass`・`n_c05_pass`: 母集団内で各基準を通った数（金融業は負債比率を適用しないので `n_debt_pass` に入れず、`n_debt_applicable` は非金融の数）。`n_a_pass`: 3 基準すべて通った A 段通過数。
- `n_debt_missing_fail`: 非金融で有利子負債のタグが取れず不合格になった数。`debt_missing_share` はその `n_debt_applicable` に対する割合。
- `ref_age_months_*`: 母集団の `reference FY age`（月＝日数/30.4）の最小・25%・中央値・75%・最大（線形補間の分位）。
- `roe_median_pop`・`debt_ratio_median`・`cv_median`: 判定に使った中央値（検算用）。

## 実験 3 の `n_large` との件数差

実験 3 の「大企業」`n_large`（frames の暦年・最新訂正値・総資産 20 億ドル以上の純資産が正の企業の分布。`data/baseline_roe_percentiles.csv`）と、この実測の件数は物差しが違うので一致しない（事前登録 §2）。**純資産が正かどうかは両方で同じで、差の理由ではない**。比べる対象は、設立地を問わない `n_size_equity_all`（総資産 20 億ドル以上かつ純資産が正）。コホート年 Y の参照決算期は中央値で形成日の約 4 か月前なので、ほぼ暦年 Y−1 に当たる（`n_large` の暦年と対にした）。

| コホート（暦年） | `n_large` | `n_size_equity_all` | 差 |
| --- | --- | --- | --- |
| 2011（2010） | 1,343 | 888 | 455 |
| 2012（2011） | 1,394 | 1,265 | 129 |
| 2014（2013） | 1,528 | 1,405 | 123 |
| 2016（2015） | 1,596 | 1,468 | 128 |
| 2019（2018） | 1,616 | 1,530 | 86 |
| 2020（2019） | 1,671 | 1,562 | 109 |

差の理由（実測で個別に切り分けてはいない。説明にとどまる）:

- **XBRL の段階導入**: 2011 年コホートは FSDS に現れる提出者が少なく（`n_fsds_10k_ciks_18m` 1,320。2012 年は 6,246）、差が大きい。
- **訂正値と as-filed の違い**: frames は暦年に最も近い期間の最新訂正値。この実測は形成日（4 月末）時点で提出済みの値だけで、それ以降に提出された決算（4 月末より後の提出）は入らない。
- **frames の暦年への当てはめ**: frames は決算期が暦年に近い期間を暦年に寄せる。この実測は決算期を寄せず、形成日の 15 か月以内で最新の通期を使う。
- **外国法人**: 事前登録の母集団は米国法人のみ。`n_size_equity_all` は設立地を問わないが、`n_population` は `n_nonus`（29〜81）と `n_no_stprinc` を更に除く。

## 再現手順

1. `uv run python3 scripts/prereg_a_stage.py fetch`（SEC から取得して `.cache/prereg/` に保存。要ネットワーク。User-Agent 付き・逐次取得）
2. `uv run python3 scripts/prereg_a_stage.py compute`（ネットワーク無しで CSV を再生成）
3. `uv run --with pytest --with pillow --with numpy python3 -m pytest -q`

再計算の同一性テスト（`test_recompute_matches_committed_csv`）は `.cache/prereg` が取得済みの環境でだけ走る（無い環境では skip）。

## 金融業の突合せ（事前登録 §4.4）

事前登録 §4.4 は「実験 1 の金融業フラグ銘柄が SIC でどう分類されるかを実装時に突き合わせて報告」としている。実験 1 のフラグ（`data/candidates.csv` の `is_financial=1`）が立つのは 2 銘柄だけ。比較のため、MA・V（フラグなし。決済会社）も並べる。SIC は FSDS の `sub.txt`（提出時点の値。キャッシュ）で、SEC の submissions（現在値）と照合した。

| 銘柄 | 実験 1 のフラグ | SIC（FSDS・提出時点） | SIC（submissions・現在値） | 6000〜6499 | 備考 |
| --- | --- | --- | --- | --- | --- |
| ALLY | 1 | 6172（2012〜2018 年提出）→ 6022（2019 年提出〜） | 6022 | 入る（どの時点でも） | 銀行持株会社。設立州 DE（米国法人） |
| CB | 1 | 6331 | 6331 | 入る | 設立地はスイス（FSDS では `countryinc` = CH・州なし）なので、金融業の判定の前に非米国で母集団から外れる |
| MA | 0 | 7389 | 7389 | 入らない | 事業サービス |
| V | 0 | 7389 | 7389 | 入らない | 事業サービス |

食い違いはない（フラグ 1 の 2 銘柄は SIC でも金融業、フラグ 0 の 2 銘柄は SIC でも金融業でない）。ただし CB は SIC の判定に至る前に非米国で除かれるので、**母集団での金融業の扱いに影響するのは ALLY だけ**。ALLY の SIC は提出年で 6172 から 6022 に変わっており、SIC が提出時点の値であることの実例（どちらも金融業の範囲内なので判定は変わらない）。

## 提出の違いによる値の混在

タグごとに「filed ≤ 形成日の最新」を取るので、同じ会社・同じ期末でも、タグによって別の提出（accession）の値が採用されうる（10-K/A が一部のタグだけを訂正する場合など）。参照決算期の値（純利益・純資産・総資産・有利子負債に使ったタグ）が**異なる提出の値で構成された**母集団の会社の数をキャッシュから数えた（実測用の一時スクリプト。コミットしない）。

- 件数（母集団に対する混在）: 2012 年 4 社、2014 年 2 社、2019 年 1 社、その他のコホートは 0（合計 7 社、母集団は各 805〜1,447 社）。
- 今回の実測では、混在した提出に 10-K/A は含まれず、10-K と 10-KT（移行期間の 10-K）の別提出、または 10-K の別提出の違いだった（7 社のうち 3 社は 10-K と 10-KT の混在）。**混在した 7 社はいずれも A 段不通過**で、A 段通過数への影響は、混在があっても今回の実測では 0。
