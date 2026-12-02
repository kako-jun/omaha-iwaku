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
| 有利子負債 | metrics-definition §4 の優先順 | 同じ優先順（総額タグ → 長期+流動 → 一部タグ）。一部タグのみ（`SeniorNotes` など）は取れた扱い（実験 1 と同じ） |

- 実験 1 は「最初に提出された値」、事前登録は「形成日以前の最新」。**突合（check-roe）は実験 1 に合わせて最初の値で行う**。
- 母集団の列挙は、XBRL を持つ提出者（FSDS の `sub.txt`）に限られる。XBRL を持たない 10-K 提出者は財務が取れず、どの基準も計算できないので、母集団に入らない（full-index の件数との差が出る）。

## 実験 1〜3 の ROE との一致確認

`uv run python3 scripts/prereg_a_stage.py check-roe` が、`data/holdings.csv` の ROE（実験 1）と、FSDS の最初に提出された値から出した ROE を、許容 0.0001 で突き合わせる。実験 1 の `holdings.csv` のうち 2021 年第 2 四半期までに提出された 12 件（MA・V・IBM・DVA・CHTR・AAPL・DAL・AMZN・KR・OXY・CVX・TMUS）で、**12 件すべて一致**（差 0）、残り 5 件（ALLY・LEN・NVR・POOL・CB）は提出が取得範囲（〜2021Q2）より後なので比べられない。一致の確認で分かった差は 2 つ: 期末日の月末丸め（上表。突合は期末との差 16 日以内で同じ期末とみなす）と、純利益が `ProfitLoss` のみの会社（IBM）で `NetIncomeLoss` が無いこと（実験 1 と同じく `ProfitLoss` で補う）。

## 出力 CSV の列（`data/prereg_a_stage_counts.csv`）

- `n_fullindex_ciks_18m`: full-index で、形成日の前 18 か月に 10-K 系を提出した CIK の数（XBRL の有無を問わない参考値）。`n_fsds_10k_ciks_18m`: 同じ窓で FSDS に現れる（XBRL を持つ）CIK の数。2011 年は XBRL の段階導入（§2.4）で FSDS 側が狭い。
- `n_ref_fy`: 参照決算期（形成日の 15 か月以内の通期の純利益が取れた）がある CIK 数。`n_size_equity_all`: そのうち総資産 20 億ドル以上かつ純資産が正（設立地を問わない）。`n_no_stprinc`・`n_nonus`: そのうち設立地が取れず除外・非米国で除外した数。`n_population`: 残り＝母集団（§2.1）。
- `n_roe_pass`・`n_debt_pass`・`n_c06_pass`: 母集団内で各基準を通った数（金融業は負債比率を適用しないので `n_debt_pass` に入れず、`n_debt_applicable` は非金融の数）。`n_a_pass`: 3 基準すべて通った A 段通過数。
- `n_debt_missing_fail`: 非金融で有利子負債のタグが取れず不合格になった数。`debt_missing_share` はその `n_debt_applicable` に対する割合。
- `ref_age_months_*`: 母集団の `reference FY age`（月＝日数/30.4）の最小・25%・中央値・75%・最大（線形補間の分位）。
- `roe_median_pop`・`debt_ratio_median`・`cv_median`: 判定に使った中央値（検算用）。

## 実験 3 の `n_large` との件数差

実験 3 の「大企業」（frames の暦年・最新訂正値・総資産 20 億ドル以上のみ。設立地・純資産の正は問わない）と、この実測の母集団（形成日ごとの as-filed、米国法人、純資産が正）は物差しが違うので、件数は一致しない（事前登録 §2）。主な差は、外国法人と純資産が負の企業を含むか、XBRL の段階導入（2011 年コホート）、訂正値と as-filed の違い。
