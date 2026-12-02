# 実験 3: ROE の高さはバフェット固有か（ベースライン比較）

Issue #4。実験1（`docs/experiment-1.md`）で取得時 ROE が高めに寄る緩い傾向が出たが、「大型の優良企業なら誰でも高い」可能性があり、ベースラインとの比較が無かった。ここでは、各銘柄の取得時 ROE が**同じ決算年度の市場全体の ROE の分布のどこに位置するか**を見る。長期投資（買って持つ）だけが前提で、買付後の成績は扱わない（実験2）。

> 情報提供・教育目的の分析であり、投資助言ではありません。個別銘柄の売買を勧めるものではありません。

定義・検定の手法は結果を計算する前に `docs/baseline-definition.md` に固定してコミットした（コミット順で事前登録を示す）。以下の件数・分位などの数字は、下に貼った出力が正本で、本文には直書きしない。

## 手順

1. 対象銘柄: `data/holdings.csv` のうち買付の窓が 2010 年以降で、実験1の ROE が空欄でない銘柄。それ以前は SEC XBRL の提出者の網羅性が足りない。
2. 比較対象の分布: SEC XBRL の frames API（`https://data.sec.gov/api/xbrl/frames/us-gaap/{タグ}/USD/{期間}.json`）で、参照年の全提出者の純利益（`NetIncomeLoss`、無ければ `ProfitLoss`）、同じ期末日の純資産（`StockholdersEquity`、無ければ非支配持分を含む版）、総資産（`Assets`）を取得し、**純資産が正**の企業の ROE（= 純利益 / 期末純資産。実験1と同じ）を分布 (i)「全体」とする。(ii)「大企業」は (i) のうち総資産 20 億ドル以上。非 12 月決算の企業のため、純資産・総資産は四半期の瞬間値フレームから、`cik` と期末日が一致するものを突き合わせた。
3. 各銘柄の ROE を ±100% にウィンザー化し、同年の分布での中間順位の分位を求める。
4. 集計: 分位の中央値、上位 25% に入る割合、上位 50% に入る割合。検定: 主検定は「各銘柄と同じ年の分布から 1 社ずつ無作為に引いたときの分位の中央値」を 10 万回（乱数種固定）シミュレートし、実測以上になる割合（片側）。補助に、上位 25% に入った銘柄数の二項検定（帰無 25%）。
5. 再現: `uv run python3 scripts/build_baseline.py`（要ネットワーク。frames は `.cache/baseline/` に保存・git 管理外。あればネットワーク無しで再計算）→ `uv run python3 scripts/compare_baseline.py`。

## 結果

### 分布の構築（`build_baseline.py` の出力）

```
CY2010: net_income=7421 no_equity_match=513 nonpositive_equity=1578 all=5330 large=1343 (no_assets=251)
CY2011: net_income=8198 no_equity_match=540 nonpositive_equity=1933 all=5725 large=1394 (no_assets=143)
CY2013: net_income=7749 no_equity_match=524 nonpositive_equity=1866 all=5359 large=1528 (no_assets=103)
CY2015: net_income=7109 no_equity_match=426 nonpositive_equity=1600 all=5083 large=1596 (no_assets=92)
CY2018: net_income=6445 no_equity_match=314 nonpositive_equity=1324 all=4807 large=1616 (no_assets=85)
CY2019: net_income=6507 no_equity_match=311 nonpositive_equity=1400 all=4796 large=1671 (no_assets=141)
CY2021: net_income=7183 no_equity_match=268 nonpositive_equity=1532 all=5383 large=1862 (no_assets=102)
CY2022: net_income=7060 no_equity_match=246 nonpositive_equity=1535 all=5279 large=1855 (no_assets=101)
CY2023: net_income=6626 no_equity_match=253 nonpositive_equity=1321 all=5052 large=1870 (no_assets=76)
rows=27 with_percentile_all=17 with_percentile_large=17 -> data/baseline_roe_percentiles.csv
missing reasons: exp1_roe_empty=5, out_of_range_pre2010=5
```

`n_all` は分布 (i) の件数、`n_large` は (ii) の件数。純資産が 0 以下の提出者（数千社のうち 2 割強）は ROE が定義できず分布に入らない。

### 銘柄ごとの分位と集計（`compare_baseline.py` の出力）

```
rows=27; with percentile=17; skipped: VRSN(exp1_roe_empty), VZ(exp1_roe_empty), SIRI(exp1_roe_empty), HPQ(exp1_roe_empty), DPZ(exp1_roe_empty), JNJ(out_of_range_pre2010), COP(out_of_range_pre2010), CMCSA(out_of_range_pre2010), USG(out_of_range_pre2010), BNI(out_of_range_pre2010)

per-holding percentiles (all / large):
  MA    CY2010 ROE=+0.355  all=0.941 (n=5330)  large=0.957 (n=1343)
  V     CY2010 ROE=+0.119  all=0.716 (n=5330)  large=0.628 (n=1343)
  IBM   CY2010 ROE=+0.644  all=0.977 (n=5330)  large=0.987 (n=1343)
  DVA   CY2011 ROE=+0.223  all=0.882 (n=5725)  large=0.862 (n=1394)
  CHTR  CY2013 ROE=-1.119  all=0.047 (n=5359)  large=0.005 (n=1528)
  AAPL  CY2015 ROE=+0.447  all=0.962 (n=5083)  large=0.953 (n=1596)
  DAL   CY2015 ROE=+0.417  all=0.958 (n=5083)  large=0.949 (n=1596)
  AMZN  CY2018 ROE=+0.231  all=0.875 (n=4807)  large=0.833 (n=1616)
  KR    CY2018 ROE=+0.394  all=0.942 (n=4807)  large=0.934 (n=1616)
  OXY   CY2018 ROE=+0.194  all=0.846 (n=4807)  large=0.787 (n=1616)
  CVX   CY2019 ROE=+0.020  all=0.458 (n=4796)  large=0.202 (n=1671)
  TMUS  CY2019 ROE=+0.120  all=0.745 (n=4796)  large=0.616 (n=1671)
  ALLY  CY2021 ROE=+0.179  all=0.801 (n=5383)  large=0.701 (n=1862)
  LEN   CY2022 ROE=+0.192  all=0.815 (n=5279)  large=0.722 (n=1855)
  NVR   CY2022 ROE=+0.492  all=0.949 (n=5279)  large=0.934 (n=1855)
  POOL  CY2023 ROE=+0.411  all=0.948 (n=5052)  large=0.937 (n=1870)
  CB    CY2022 ROE=+0.104  all=0.670 (n=5279)  large=0.467 (n=1855)

all: n=17 median_percentile=0.875 top25%=12/17 (70.6%) top50%=88.2% p_permutation(median)=0.0001 p_binomial(top25%)=0.0001
large(assets>=2B USD): n=17 median_percentile=0.833 top25%=10/17 (58.8%) top50%=82.4% p_permutation(median)=0.0007 p_binomial(top25%)=0.0031

n_sims=100000 seed=20261202. Small n: p-values are reference values, not a proof of presence or absence of a difference.
```

### 実験1の ROE との整合

対象 17 銘柄について、frames で再計算した純利益・純資産・ROE と `data/holdings.csv` の値を比べた（`data/baseline_roe_percentiles.csv` の `roe_diff` 列）。許容は ROE の絶対差 0.0001 以下。**15 銘柄は一致、2 銘柄が不一致**で、どちらも原因を確認した。

- **CB**: 純利益が、実験1（2023-02 提出の 10-K の値 5,313,000,000）と frames（5,246,000,000）で異なる。2024-02 以降の 10-K が同じ 2022 年の純利益を 5,246,000,000 に訂正して載せているため（companyfacts で確認）。frames は最新の提出値を返すので、訂正後の値が入る。
- **POOL**: 純資産が、実験1（1,312,787,000）と frames（1,273,465,000）で異なる。companyfacts では、2023-12-31 の純資産は 10-K・10-Q の大半で 1,312,787,000 だが、2026-04 提出の 10-Q だけが同じ日付に 1,273,465,000 を載せており、frames がそれを拾った。なぜ値が違うのかは確認していない。

この 2 件の分位への影響は小さい（ROE の差は 0.01 程度）。実験1と frames の差は、定義 §2.4 のとおり「訂正・再分類の取り込み」で説明できる範囲に収まった。

## 結論

- 2010 年以降に買われ、ROE が定義できた銘柄の取得時 ROE は、同じ年の全提出者の分布の**上位に偏って**いた。分位の中央値は 0.5 を大きく上回り、半数を超える銘柄が上位 25% に入っている。実験1の「ROE が高めに寄る」傾向は、市場全体との比較でも残った。
- 総資産 20 億ドル以上の大企業だけの分布と比べると、分位は全体より下がるが、中央値は 0.5 を上回ったままである。したがって、**「大型の企業なら誰でも ROE が高い」だけでは説明しきれない**。バフェット銘柄の ROE は、大企業の中でも上位に偏って見える。ただし大企業 (ii) の取り方（総資産のみ）は粗く、業種・レバレッジ・収益性の違いは補正していない。
- 無作為抽出検定・二項検定の p 値は小さく出たが、**有意と言い切らない**。標本が小さく、同時期の銘柄は独立でなく、対象の選び方（下の限界）が結果に効くため。ここでの p 値は参考値であり、「バフェット固有の傾向が証明された」とは言えない。
- 分位が一様に高いわけではない。上位に偏る一方で、下位に位置した銘柄（赤字だった CHTR、分位が半分以下の CVX など）もあり、ROE 一つで基準を作れるほど絞れているとは言えない。「ROE が高い銘柄が多い」ことと「ROE が高い銘柄だけを買う」ことは別である。
- 実験2では数値指標で勝ち負けを分けられるとは言えなかった。ROE が高めであることは、買付後の成績が良いことを意味しない。

## 限界

- **標本が小さい**。対象は実験1の 27 行のうち 2010 年以降かつ ROE が定義できる銘柄だけで、検出力が低い。差があっても無くても、結論は強く言えない。
- **ROE が空欄の銘柄は対象外**。純資産が 0 以下または取れなかった銘柄（VRSN・VZ・SIRI・HPQ・DPZ）が落ちた。これらは自社株買いなどで純資産が薄い企業で、ROE の高低を測れないまま除かれている。残った標本が全体を代表するかは分からない。比較側の分布も、純資産が 0 以下の提出者は入っていない。さらに比較側では、純利益はあるが期末日の純資産が突き合わせできない提出者（`no_equity_match`）も落ちている。参照年ごとに純利益提出者の 3.5〜6.9%（例: CY2010 は 7,421 社のうち 513 社で約 7%）で、対象銘柄側も同じ基準（実験1の ROE が空欄＝純資産が取れない・0 以下は対象外）で絞られているため、分布と対象は同じ「純資産が正で取れる企業」という選択を受けている。この選択が分位にどう効くかは測っていない。
- **同時期の銘柄は独立でない**。同じ年に買われた銘柄は景気や金利を共有する。参照年は 9 年にまたがるが、銘柄間の相関は検定で扱えていない。同じ年の銘柄は同じ分布を共有する（CY2010 は MA・V・IBM、CY2015 は AAPL と DAL、CY2018 は AMZN・KR・OXY、CY2019 は CVX と TMUS、CY2022 は LEN・NVR・CB）。17 銘柄は 9 つの参照年にまとまるため、実効的な標本数は 17 より小さく、p 値は見かけ上小さく出る。
- **2010 年以降だけ**。1990〜2000 年代の買付（JNJ・COP・CMCSA・USG・BNI の 5 行）は SEC XBRL の網羅性が足りず対象外。近年の買い方に偏る。
- **13F の初出は実際の買付ではない**。買い始めはもっと前の可能性がある（`docs/metrics-definition.md` §1）。
- **ROE は純資産が小さいと大きくなる**。自社株買いやレバレッジで ROE が高く出る企業がある。ウィンザー化（±100%）で極端値の影響は抑えたが、収益性の質は測っていない。
- **「全体」は上場企業に限らない**。frames には取引所・ティッカーの情報が無く、非上場の提出者・特別目的会社・ファンドなども混じる。大企業 (ii) は総資産のみの絞り込みで、「大型優良」の厳密な定義ではない。閾値（20 億ドル）は結果を見る前に固定した値で、動かしていない。
- **frames は最新の提出値**。実験1の「当時の 10-K の値」とは、訂正・再分類で食い違いうる（上の整合を参照）。分布と各銘柄を同じ物差し（frames の値）にそろえて比べている。
- 非 12 月決算の企業の暦年の割り当ては、決算期間の中点を含む暦年とした（frames の規約）。
- ROE は取得時点の単一年の値で、継続して高かったかは見ていない。

## 取得できなかったもの

- 対象銘柄のうち frames で純利益・純資産が取れなかった銘柄は無かった（出力の `missing reasons` は実験1の ROE が空欄・2010 年より前の理由のみ）。
- 2009 年以前の分布（網羅性不足のため範囲外）。
- 上場企業だけの分布（frames に取引所の情報が無い。別の出所が要る）。

## 次にやること

- 業種・レバレッジを揃えた比較や、ROE の継続性（複数年）の比較は別の実験にする。
