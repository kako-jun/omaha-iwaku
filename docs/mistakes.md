# 手紙から抽出した失敗（Issue #7）

> 情報提供・教育目的の分析であり、投資助言ではありません。個別銘柄の売買を勧めるものではありません。

バークシャー・ハサウェイの株主への手紙で、**バフェット本人が自分（バークシャー）の失敗として語っているもの**だけを台帳にした。[基準の台帳（#3、criteria.md）](criteria.md)が「勝ちの条件」なら、こちらは「避けること・失敗の原因」を本人の言葉で持つ。引用は英語原文のまま（日本語訳は別 Issue）。解釈は足していない。

## 正本

| 何 | 場所 |
| --- | --- |
| 失敗の台帳（事例と原因。id・名称・初出の年・要約・対応する基準） | [data/mistakes.csv](../data/mistakes.csv) |
| 引用の台帳（失敗の id・年・出典 URL・原文引用） | [data/mistake_quotes.csv](../data/mistake_quotes.csv) |
| 引用の検証と台帳の整合の検査 | [scripts/verify_mistakes.py](../scripts/verify_mistakes.py)（引用の規則は [scripts/verify_quotes.py](../scripts/verify_quotes.py) を再利用） |

件数・進捗の数字はここに書かない。`uv run python3 scripts/verify_mistakes.py` の出力（手紙・失敗・引用の件数と年の範囲、全件の合否）と台帳が正本。下の表は台帳から転記したので、台帳を更新したら合わせる。

## 取った範囲・取らなかった範囲

- **取った**: 本人が「mistake / error / blunder / wrong / dumb / unforced error」などの語、または損失額・見落とした利益を添えて、自分またはバークシャーの判断の誤りとして書いたもの。対象は長期投資・買収・事業運営の判断。
- **取らなかった**: 他人・業界一般の失敗の一般論（例: 会計・監査・規制・市場の誤りの話、金融危機での貸し手の誤り、業界全体の引受の誤りとしてだけ書かれたもの。ただし2001年のテロ損失は、本人が自社〔ゼネラル・リー〕の価格設定と集積リスクの評価の誤りとして書いているので M28 として取った）、デイトレード、将来のミスを予告するだけの一般的な文（「私はまた誤りを犯す」）、手紙に載った他人（ムンガーなど）による評価。
- 手紙の年は 1977〜2024 年の全年を走査した（引用が付く年は台帳から転記）。

## 台帳の読み方

`kind` は2種類で、**別の行**として持つ。

- **事例**: どの会社・何年・何があったか（本人の言う出来事）。
- **原因**: なぜ失敗したかについて、**本人が手紙で挙げた分析**。`cause_of` が、その原因が説明する事例の id（`;` 区切り）。原因が本人の言葉で語られていない事例は、対応する原因を持たない（空のまま）。事例と原因の対応は、本人が同じ文脈で結びつけているものだけを置いた。見送りの原因 R06 に M17（バブルで売らなかった）・M19（テレビ局を断った）を結んでいないのは、本人がそれらを omission や thumb-sucking と結んで書いていないため。M23 は2014年の手紙で、売却の遅れとムンガーの言う thumb-sucking を同じ段落で結んでいる。例: ファニーメイ株の売却（M11）について本人は「半分でも合理的な説明はできない」と書くが、これは動機を説明できないという意味で、同じ1991年の手紙は M11 を「見送り（omission）」の失敗の例として書いているため、見送りの原因 R06 に結んである。

`related_criterion_id` は、[基準の台帳](../data/criteria.csv)の id（`;` 区切り、無ければ空）。**対応は本人の言葉の逆・欠如が読み取れるものだけ**にして、`criteria.csv` は変えていない。対応が付いていない失敗は、基準側に対応する条件が無いか、本人が基準と結んでいない。

引用の検証規則（正規化・省略記号・最小長・出典 URL の整合）は [criteria.md の「引用の検証」](criteria.md#引用の検証)と同じで、`mistake_quotes.csv` にも同じ検査をかけている。台帳の整合（id が存在するか、各失敗に引用があるか、`year_first` が引用の最古の年と一致するか、`cause_of` が事例を指すか、`name_ja`・`summary_ja` が空でないか、3 つの CSV の必須列があるか）は `verify_mistakes.py` が検査する。

```
uv run python3 scripts/verify_mistakes.py   # 失敗の引用と台帳の検証（全件通れば終了コード 0）
```

## 失敗の一覧

### 事例

| id | 事例 | 初出 | 根拠となる手紙の年 | 説明する原因 | 基準 |
| --- | --- | --- | --- | --- | --- |
| M01 | バークシャーの支配権取得と繊維事業<br>Buying control of Berkshire and staying in textiles | 1989 | 1989, 1990, 2014, 2024 | R03, R06 | C02, C04, C26 |
| M02 | ウォンベック・ミルズの買収<br>Waumbec Mills acquisition | 1979 | 1979, 1980 | R03 | C04, C18 |
| M03 | ナショナル・インデムニティをバークシャーで買ったこと<br>National Indemnity bought by Berkshire rather than by the partnership | 2014 | 2014 | — | — |
| M04 | 15年債の購入<br>Fifteen-year bonds | 1979 | 1979 | — | — |
| M05 | 初期の保険事業の失敗（保証、マイアミの自動車、航空フロンティング、カリフォルニアの労災）<br>Early insurance ventures (surety, Miami auto, aviation fronting, California workers' compensation) | 1977 | 1977 | — | — |
| M06 | 1970年代に自ら率いた保険引受・再保険の誤り<br>Insurance underwriting and reinsurance run by Buffett in the 1970s | 1983 | 1983, 1984, 1985, 1990, 1995 | — | — |
| M07 | ゼネラル・リーの準備金不足<br>General Re under-reserving | 2001 | 2001, 2002, 2003 | R12 | — |
| M08 | 自社株でゼネラル・リーを買ったこと<br>Issuing Berkshire shares to buy General Re | 2016 | 2016 | R05 | C16, C18 |
| M09 | デクスター・シューの買収<br>Dexter Shoe acquisition | 2000 | 2000, 2001, 2007, 2014 | R01, R05, R08 | C02, C04, C16, C26 |
| M10 | USエアーの優先株<br>USAir preferred stock | 1990 | 1990, 1994, 1997, 2007 | R07 | C02, C04 |
| M11 | ファニーメイ株の売却<br>Fannie Mae shares sold | 1991 | 1991 | R06 | C23 |
| M12 | キャピタル・シティーズ株の売却<br>Capital Cities/ABC shares sold | 1994 | 1994, 1995 | — | C23 |
| M13 | ジレットの優先株を選んだこと<br>Gillette preferred instead of common | 1995 | 1995 | — | — |
| M14 | マクドナルド株の売却<br>Selling McDonald's | 1998 | 1998 | — | C23 |
| M15 | GEICOの広告費の増額<br>GEICO advertising increase | 2000 | 2000 | — | — |
| M16 | オークウッド・ホームズの債券<br>Oakwood Homes distressed debt | 2003 | 2003 | R09 | C01 |
| M17 | 1990年代末のバブルで保有株を売らなかったこと<br>Not selling holdings during the late-1990s bubble | 2003 | 2003 | — | — |
| M18 | 亜鉛回収事業<br>Zinc recovery project | 2004 | 2004 | R11 | C02 |
| M19 | ダラス・フォートワースのテレビ局を断ったこと<br>Declining the Dallas-Fort Worth television station | 2007 | 2007 | — | — |
| M20 | コノコフィリップス株の購入<br>ConocoPhillips purchase | 2008 | 2008 | — | C24 |
| M21 | アイルランドの2つの銀行株<br>Irish bank shares | 2008 | 2008 | — | — |
| M22 | エナジー・フューチャー・ホールディングスの債券<br>Energy Future Holdings bonds | 2011 | 2011, 2013 | — | C02 |
| M23 | テスコ株の売却の遅れ<br>Tesco shares sold too slowly | 2014 | 2014 | R06 | C10, C26 |
| M24 | プレシジョン・キャストパーツの買収<br>Precision Castparts acquisition | 2020 | 2020 | R10 | C18 |
| M25 | バークシャー・ハサウェイ・エナジーと規制上の収益率<br>Berkshire Hathaway Energy and regulatory returns | 2023 | 2023 | — | C02 |
| M26 | 退職後医療債務の大きい会社を買う約束（1982年）<br>Committing to a company with large post-retirement health obligations (1982) | 1992 | 1992 | — | — |
| M27 | リターンの低い子会社群（買収での資本配分の誤り）<br>Subsidiaries with poor returns (capital-allocation errors in acquisitions) | 2010 | 2010, 2011, 2013, 2016 | R01, R02, R03 | — |
| M28 | ゼネラル・リーがテロ損失の可能性を見落としたこと<br>General Re overlooking large-scale terrorism losses | 2001 | 2001 | — | — |
| M29 | GEICOのクレジットカード事業<br>GEICO credit card business | 2009 | 2009 | — | — |
| M30 | ネットジェッツの2005年の黒字予想<br>NetJets 2005 earnings forecast | 2005 | 2005 | — | — |
| M31 | ホッチシルド・コーンの百貨店<br>Hochschild Kohn department store | 1989 | 1989 | R03 | C04, C18 |

### 原因

| id | 原因 | 初出 | 根拠となる手紙の年 | 説明する事例 | 基準 |
| --- | --- | --- | --- | --- | --- |
| R01 | 事業の競争力や業界の将来性の見誤り<br>Misjudging competitive strength or the future economics of an industry | 1981 | 1981, 2000, 2010, 2013 | M09, M27 | C02, C04 |
| R02 | 経営者の能力・誠実さの見誤り<br>Misjudging the ability or fidelity of managers | 2015 | 2015, 2016, 2024 | M27 | C10 |
| R03 | 割安に見えるだけの事業を買うこと（シガーバット）<br>Buying a poor business because the price looks cheap ("cigar butt") | 1979 | 1979, 1989, 2012 | M01, M02, M27, M31 | C04, C18 |
| R04 | 組織の慣性（制度的な強制力）<br>Institutional imperative | 1989 | 1989 | — | C13, C14 |
| R05 | 平凡な事業を自社株で買うこと<br>Paying with Berkshire shares for businesses that merely limp along | 2007 | 2007, 2014, 2016 | M08, M09 | C16, C18 |
| R06 | 見送りと是正の遅れ（「thumb-sucking」）<br>Omission and delay in correcting mistakes ("thumb-sucking") | 1989 | 1989, 1991, 2008, 2014, 2024 | M01, M11, M23 | C01, C26 |
| R07 | 分析の甘さ（先順位の証券という安心）<br>Sloppy analysis and complacency about a senior security | 1994 | 1994, 1996 | M10 | C02, C04 |
| R08 | 続くと見た競争優位が続かなかったこと<br>Assuming a durable advantage that did not last | 2001 | 2001, 2007, 2014 | M09 | C04 |
| R09 | 業界の融資慣行を理解していなかったこと<br>Not understanding the industry's financing practices | 2003 | 2003 | M16 | C01 |
| R10 | 将来の利益に楽観的で価格を払いすぎたこと<br>Being too optimistic about future earnings and so overpaying | 2020 | 2020 | M24 | C18 |
| R11 | うまくいくために多くの条件が必要だったこと<br>Needing many things to go right at once | 2004 | 2004 | M18 | C02 |
| R12 | 準備金不足が原価の見え方と料金設定を歪めたこと<br>Under-reserving distorting cost information and pricing | 2001 | 2001 | M07 | — |


## 基準（#3）との対応

勝ちの基準のうち、本人の言葉で「その逆をやって失敗した」と読み取れるものを示す。`—` は、手紙に対応する失敗が見つからなかった基準（借入・収益力・価格決定力などは、失敗としては語られていない。これらが「失敗しにくい条件」だという意味ではない）。なお、1989年の手紙は保守的な借入方針が「失敗に見えるかもしれないが、自分の見方では失敗ではなかった」と書いており、失敗としては取っていない。

| 基準 | 関連する失敗（事例・原因） |
| --- | --- |
| C01 理解できる事業 | M16, R06, R09 |
| C02 変化の少ない予測しやすい事業 | M01, M09, M10, M18, M22, M25, R01, R07, R11 |
| C03 事業の収益構造が優れていること | — |
| C04 経済的な堀（持続的な競争優位） | M01, M02, M09, M10, M31, R01, R03, R07, R08 |
| C05 価格決定力 | — |
| C06 一貫した収益力 | — |
| C07 借入に頼らない高い株主資本利益率 | — |
| C08 追加投資が少なくて済むか、再投資の収益率が高い成長 | — |
| C09 オーナー利益と内在価値 | — |
| C10 有能で誠実な経営者 | M23, R02 |
| C11 株主と利害をともにする経営者 | — |
| C12 率直な開示と飾らない会計 | — |
| C13 横並びに流されない経営 | R04 |
| C14 合理的な資本配分（内部留保は同額以上の価値を生むこと） | R04 |
| C15 自社株買いは内在価値を下回るときだけ | — |
| C16 規模でなく1株あたりの価値を増やす | M08, M09, R05 |
| C17 借入への慎重さと手元の備え | — |
| C18 妥当な価格と安全域 | M02, M08, M24, M31, R03, R05, R10 |
| C19 株は事業の持ち分（値上がりに賭けない） | — |
| C20 恒久的な損失を避ける | — |
| C21 確信の持てる少数銘柄に集中する | — |
| C22 好機を待ち、悲観のときに大きく買う | — |
| C23 長期保有 | M11, M12, M14 |
| C24 相場予測や市場のノイズに左右されない | M20 |
| C25 自分の頭で考え、感情に流されない | — |
| C26 誤りは先延ばしせず直す | M01, M09, M23, R06 |
| C27 企業分析をしない人は低コストのインデックスファンド | — |

読み方の注意:

- Issue #44 で足した基準のうち、C13・C16・C26 は失敗の中身を読んで対応を付けた（C13 は R04、C16 は R05・M08・M09、C26 は R06・M01・M09・M23）。残り（C03・C11・C12・C15・C19・C20・C21・C22・C25・C27）には失敗との対応をまだ付けていない（`—` は「対応が無い」ではなく未検討）。番号は #44 の振り直し後のもの（[criteria.md](criteria.md) の対応表）。
- 表は台帳の `related_criterion_id` の転記で、**本人が基準とその失敗を結んだ文ではない**。失敗と基準の結びつきはこちらの整理であり、強い因果を示すものではない。
- 多くの失敗に付く C02（変化の少ない予測しやすい事業）・C04（経済的な堀）は、本人が「競争優位が消えた」「将来の経済性を見誤った」と書いた事例に対応する。基準側の定義とは矛盾しない。
- M20（コノコフィリップス株）に付けた C24 は、本人が基準と結んだものではない。本人の言葉は「エネルギー価格の急落を予想していなかった」で、C24（予想に基づいて判断しない）とは向きが違う（予想を外した話であって、予想に頼って判断した話ではない）。こちらの整理として最も近い基準を置いただけで、弱い対応である。
- R07（分析の甘さ）に付けた C02 は、本人が基準と結んだものではない。本人の言葉は「コストが高く下げにくい航空会社の問題に注意を向けなかった」で、これを C02（変化の少ない予測しやすい事業）の逆とみなしたのはこちらの整理であり、弱い対応である。
- M27 は 2010〜2016 年の手紙に毎年ほぼ同じ文面で出る、複数年にまたがる包括的な事例で、個別の事例（M09 のデクスターや M02 のウォンベックなど）と対象が重なりうる。引用は個別事例と共有していないが、M27 の範囲に個別事例が含まれる可能性があるので、事例の数を単純に数えると二重になる。
- 1件の失敗に複数の基準が付くことがある（例: 割安さに惹かれた買収は C04 と C18）。
