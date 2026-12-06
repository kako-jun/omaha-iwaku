# 手紙から抽出した基準（Issue #3）

> 情報提供・教育目的の分析であり、投資助言ではありません。個別銘柄の売買を勧めるものではありません。

バークシャー・ハサウェイの株主への手紙から、**バフェット自身の言葉に根拠がある**基準だけを台帳にした。手紙に書かれていない基準は足していない。引用は英語原文のまま持つ（日本語訳は別 Issue）。

## 正本

| 何 | 場所 |
| --- | --- |
| 基準の台帳（id・名称・定義・質的/数値・実験1の指標との対応） | [data/criteria.csv](../data/criteria.csv) |
| 引用の台帳（基準 id・年・出典 URL・原文引用） | [data/quotes.csv](../data/quotes.csv) |
| 手紙の取得とテキスト化 | [scripts/fetch_letters.py](../scripts/fetch_letters.py) |
| 引用の検証 | [scripts/verify_quotes.py](../scripts/verify_quotes.py) |

件数・進捗の数字はここに書かない。`uv run python3 scripts/verify_quotes.py` の出力（手紙・基準・引用の件数、全件の合否）と台帳が正本。

## 基準の一覧と根拠の年

「数値で近似できるか」は `kind`、実験1（[experiment-1.md](experiment-1.md)）の指標との対応は `metric_link` に持つ。`qualitative` は手紙の言葉だけで説明でき、数値では直接近似できないもの。`quantitative` でも、**閾値は手紙にない**ものが多い（対応する指標があっても「どこから良いか」は手紙から決まらない）。

| id | 基準 | kind | 実験1の指標 | 根拠となる手紙の年 |
| --- | --- | --- | --- | --- |
| C01 | 理解できる事業<br>Business within one's circle of competence | qualitative | — | 1978, 1990, 1996, 1999, 2007, 2013 |
| C02 | 変化の少ない予測しやすい事業<br>Predictable, slow-changing business | qualitative | — | 1987, 1996, 1999, 2007 |
| C03 | 経済的な堀（持続的な競争優位）<br>Durable competitive advantage (moat) | qualitative | — | 1993, 1995, 2005, 2007, 2013 |
| C04 | 価格決定力<br>Pricing power | qualitative | — | 1981, 1988, 1990, 1991, 2014 |
| C05 | 一貫した収益力<br>Consistent earning power | quantitative | ni_cv, loss_years | 1982, 1986, 1989, 2014 |
| C06 | 借入に頼らない高い株主資本利益率<br>High return on equity with little debt | quantitative | roe, debt_to_equity | 1979, 1982, 1987, 2014 |
| C07 | 少ない追加投資で成長できること<br>Low capital requirements | quantitative | — | 1981, 1983, 1987, 2014, 2019 |
| C08 | オーナー利益と内在価値<br>Owner earnings and intrinsic value | quantitative | — | 1983, 1986, 1989 |
| C09 | 有能で誠実な経営者<br>Able and trustworthy management | qualitative | — | 1978, 1985, 1994, 2002, 2003, 2007, 2019 |
| C10 | 留保利益の使い道（1ドルの留保は1ドル以上の価値に）<br>Retained earnings must create market value | qualitative | — | 1982, 1983, 1984, 2012 |
| C11 | 借入への慎重な姿勢<br>Conservative use of debt | quantitative | debt_to_equity | 1983, 1987, 2002, 2005, 2010, 2017 |
| C12 | 妥当な価格と安全域<br>Sensible price / margin of safety | qualitative | per, pbr | 1987, 1989, 1992, 1997, 2008 |
| C13 | 長期保有<br>Long-term holding | qualitative | — | 1987, 1988, 2010 |
| C14 | 予想と相場の雑音を無視する<br>Ignore forecasts and market noise | qualitative | — | 1980, 1987, 1992, 1994, 2012 |

年は `data/quotes.csv` から転記した。台帳を更新したらここも合わせる（正本は台帳）。

読み方の注意:

- **引用は基準ごとに独立して選び、同じ引用を複数の基準に流用しない**（同じ年・同じ文面が2つの基準に載っていないことはテストで検査している）。買収基準の定型文（1982〜1991年・2014年に繰り返される箇条書き）は、項目ごとに別の基準へ割り当てている（`(2) demonstrated consistent earning power` は C05、`(3) businesses earning good returns on equity while employing little or no debt` は C06）。同じ項目が長期にわたり不変であること自体が根拠の一つ
- C01 と C09 が同じ1978年の一文に触れる箇所は、C01 は4条件を挙げた文全体、C09 はその第3条件の断片だけを引いている（断片は最小長を満たす）
- C14（予想と相場の雑音を無視する）・C13（長期保有）は、銘柄の性質ではなく**投資姿勢**に関する言葉。現在の銘柄への当てはめには使いにくいので、当てはめ（別 Issue）で扱いを決める。
- 2015 年以降の手紙も取得済みだが、採用した引用は一部（2017年・2019年の手紙）にとどまる。走査を基準ごとのキーワード検索で行ったため、後年の手紙の追加は今後の拡張

## 番号の振り直し（Issue #38）

基準の番号はもともと抽出順だったが、主題の近いもの同士が離れていたため、2026-12-06 に主題順へ振り直した（kako の決定）。基準の内容（名称・定義・引用）自体は変えていない。**この表に出てくる旧番号は、振り直し前の履歴として正当な表記**であり、それ以前のコミット・文書で使われていた番号は旧番号である。

| 新番号 | 旧番号 | 基準 |
| --- | --- | --- |
| C01 | C01 | 理解できる事業 |
| C02 | C13 | 変化の少ない予測しやすい事業 |
| C03 | C02 | 経済的な堀（持続的な競争優位） |
| C04 | C10 | 価格決定力 |
| C05 | C06 | 一貫した収益力 |
| C06 | C05 | 借入に頼らない高い株主資本利益率 |
| C07 | C11 | 少ない追加投資で成長できること |
| C08 | C07 | オーナー利益と内在価値 |
| C09 | C03 | 有能で誠実な経営者 |
| C10 | C12 | 留保利益の使い道（1ドルの留保は1ドル以上の価値に） |
| C11 | C08 | 借入への慎重な姿勢 |
| C12 | C04 | 妥当な価格と安全域 |
| C13 | C09 | 長期保有 |
| C14 | C14 | 予想と相場の雑音を無視する |

並びの考え方: 事業の性質（C01〜C04）→ 事業の実績と経済性（C05〜C08）→ 人と資本配分（C09・C10）→ 財務の安全（C11）→ 価格（C12）→ 投資姿勢（C13・C14）。

## 引用の検証

手紙の本文は `scripts/fetch_letters.py` が公式の一覧 <https://www.berkshirehathaway.com/letters/letters.html> から取得し、`.cache/letters/` に置く。**`.cache/` は gitignore しており、リポには入れない**（全文の再配布を避ける）。

- 取得元: 1977〜2003 年は各年の HTML（1998〜2003 年は案内ページ経由で、HTML 版があればそれ、なければ PDF）、2004 年以降は PDF（`pdftotext` でテキスト化）。実際に取得した URL は `.cache/letters/sources.json` に残り、`quotes.csv` の `source_url` はそれに従う。案内ページ経由の年（例: 1999 年は実体が `1999htm.html`）も、`quotes.csv` には解決後の実体 URL が直接入っているので、案内ページをたどり直さなくても再現できる
- **PDF のテキスト化は `pdftotext -layout` が必須**。`-layout` が無いと、2014 年の買収基準の番号 `(2)` `(3)` が本文から分離し、C05・C06 の2件が本文と一致しなくなる（`fetch_letters.py` のコメントにも理由を書いてある）
- 取得できない年は `.cache/letters/failures.json` に理由を残す（推測で埋めない）

`scripts/verify_quotes.py` は、`quotes.csv` の各引用が、同じ年の手紙の本文に**そのまま含まれる**ことを検査する。通らない引用は台帳に入れない（言い換え・記憶からの引用は禁止）。

**正規化**（本文・引用の両方に同じ処理をかけてから部分一致を取る）:

| 処理 | 内容 |
| --- | --- |
| Unicode 正規化 | NFKC |
| 引用符 | `‘ ’` → `'`、`“ ”` → `"` |
| ハイフン・ダッシュ | `‐ ‑ ‒ – — ― −` → `-`。soft hyphen は除去。`-` の連続は1つにし、`-` の前後の空白は除去（行末ハイフネーションと ` - ` の揺れの吸収） |
| 空白 | 改行を含む連続空白を半角スペース1つにし、前後を除去 |
| 大文字小文字 | 区別する |

**省略記号**: 引用中の `...`（または `…`）は省略を表す。省略で区切った各断片を正規化し、本文中にその順で（前の断片より後ろに）出現することを検査する。先頭・末尾の省略は許す。空の断片（`...` だけ、省略の連続）は不可。

**最小長**: 省略で区切った各断片は、英数字（`str.isalnum` が真の文字）を `MIN_ALNUM` 文字以上含むこと（定数は `scripts/verify_quotes.py`、現在は 20）。省略を含まない引用は引用全体が1つの断片として同じ基準に従う。短い断片は本文のどこかに偶然ヒットし、`We ... it` や `We never ....` のように無関係な文を縫い合わせた引用が通ってしまうため。満たさない行は `fragment_too_short`（省略を含む引用）または `quote_too_short`（省略なし）で落ちる。

**出典 URL の整合**: `source_url` に年が取れる形式（`/letters/{4桁の年}…`）なら、その年が `year` 列と一致すること（`url_year_mismatch`）。`.cache/letters/sources.json` があれば、`source_url` がその年に実際に取得した URL と一致すること（`url_not_in_sources`）。`sources.json` が無い環境では後者を skip し、その旨を出力する。

**台帳の整合**: `quotes.csv` の `criterion_id` が `criteria.csv` に存在すること、`source_url` が空でないこと、各基準に最低3件・異なる3年以上の引用があること（`--min-quotes` で変更可）も検査する。

違反があると該当行を列挙して終了コード 1。

```
uv run python3 scripts/fetch_letters.py     # 手紙の取得（要ネットワーク・curl・pdftotext）
uv run python3 scripts/verify_quotes.py     # 引用の検証
```

## 限界

- 検証が防ぐのは、短い断片による縫い合わせ（`We ... it` のようなもの）まで。**20 字以上の長い断片を `...` でつないだ無関係な文の縫い合わせ**と、**断片の語境界（語の途中で切れた断片）**は検出しない。この2点は引用を台帳に入れるときの目視で確認する
- 引用の年は 1978〜2014 年に偏る（2015 年以降の採用は 2017 年・2019 年の一部のみ）。後年の手紙で言い方が変わった基準は拾えていない可能性がある
- 引用は私たちが選んだ箇所であり、バフェットの考えの全体ではない。基準の名称・定義は引用に忠実なつもりだが、解釈を含む（`definition_ja`）
- 手紙の言葉は時代で変わる。1980年代と2010年代の同じ基準が同じ強さで言われているとは限らない
- 数値の閾値（ROE が何%以上など）は手紙から決められない。数値化は別の作業
