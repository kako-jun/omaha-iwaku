"""data/*.csv から「オマハ曰く / The Omaha Iwaku」の静的サイト（新聞紙面 v7）を生成する。

Issue #50（紙面の重複の解消）:
- 基準の表は廃止し、基準の一覧は原文欄（quote_index）の1つだけにする。
- 同じ説明を2か所に書かない。読者が読めない記録への言及は載せない。

v11 の要点（Issue #37、組版は CSS 側にも注記）:
- PC幅では複数ペインで縦を節約する: リードは風刺画と本文を横並びにし
  （.lead-split）、行の多い表（通過銘柄）は前半／後半の2表に割って横に並べる
  （pane_tables）。割るのは PANE_SPLIT_MIN_ROWS 行以上の表だけ（Issue #50）で、
  狭い幅では2表が1つの続いた表に見えるように縦に並ぶ（Issue #42）。

v7 の要点:
- 読者向け文面の本番化: 生成HTMLから「モックアップ／mockup」の語と
  data/*.csv・docs/*.md 等のファイルパス・リポジトリ都合の説明を全廃し、
  出典は言葉で表す（テスト test_no_mock_or_repo_paths_in_reader_text で担保）。
- 市場は縦積み: データが存在する市場だけを JP→US の順に通過銘柄の節として
  並べ（available_markets）、各節に見出しとアンカー、上部に索引帯を置く。
  ダイアログ id は市場キーを含めて一意化する。
- 銘柄ダイアログは枠外（backdrop）クリックでも閉じる（ドラッグ誤閉防止つき）。
- 場面イラストは同画風で3点追加し計6点（鉄道／キャンディ店／市場の店先）。
- 上下センタリングと最下部の縦線は CSS 側（style.css の v7 注記）。

銘柄チャートの要点:
- 銘柄ごとの価格の時系列はリポジトリに無いため、チャートは価格ではなく
  data/forward_returns.csv から作る累積リターン指数である: 買付窓の末尾を
  100 とし、到達した +1年/+3年/+5年/+10年 の各時点で 100×(1+ret) を打つ。
  横軸は実日付に比例、線は観測点間の直線のみ（平滑化なし）、点は丸で示す。
- 観測点が3つ未満の銘柄にはチャートを出さない（2点はチャートではない）。
  設置場所は通過銘柄のモーダルと銘柄詳細ページ。詳細は docs/site.md。

v6 の要点:
- 数値セルは「デフォルトで等幅数字」のセリフ体スタック --num を使う（CSS 側）。
  tabular-nums だけでは、本文スタックの代替フォントが 'tnum' を持たず桁が揃わなかった。
- モーダルの内容は JS 無効時にも届く: <dialog> は HTML に常在するので、
  <noscript> 内の <style> で面内表示（display: block・静的配置）に切り替え、
  閉じるボタンだけを隠す。JS 有効時の見た目・操作は従来どおり。
- 判定ボックスの全体ラベル文の重複（「混在（混在）」）を解消した。
- 詳細ページの指標表では、CSV の英語トークン（信頼度 medium・手法 xbrl 等）を
  そのまま出さず、日本語の表示ラベルに置き換える（データ自体は変更しない）。
  対応表に無い未知のトークンも英語のまま素通しせず、固定の日本語フォールバック
  （「不明」）で出す。CSV 側の全トークンが対応表にあることはテストで担保する。

v5 の要点（kako の修正指示 2026-12-04、v4 への判定を受けて）:
- 日付と金額・数値の桁を全面で揃えた。日付はサイト全体で ISO 形式 YYYY-MM-DD の
  1形式だけを使う（題字下の日付帯・買付期間・決算日・記録終了日・純利益履歴の
  期間はすべて fmt_date / fmt_window を通す。手紙の「年」だけの引用年は日付では
  なく出典の年次なので年のまま）。数値は桁区切り（3桁ごとのカンマ）を常時付け、
  小数桁は種類ごとに固定する: 価格（通貨額）は2桁、倍率・比率（PER・PBR・
  負債/資本・変動係数）は2桁、パーセント表示（ROE・リターン類）は符号の有無を
  そろえたうえで1桁、件数・年数は0桁（整数）。数値列は右寄せにし、表では
  font-variant-numeric: tabular-nums で桁を縦に揃える（CSS 側）。
- 場面イラストは紙に刷ったように見せる: 生成画像の地色（ピーチ色の矩形）を
  輝度基準で白地＋黒インクのグレースケールに変換し直したうえで（地は純白
  255,255,255）、CSS の mix-blend-mode: multiply で下の紙テクスチャと合成する。
  白は紙テクスチャそのままに透け、インクだけが紙色に染まるため、矩形の境界や
  色調の段差は出ない。
- モバイル（390px級）の改行の細部3点を直した: 判定ボックスの「通らない」等の
  判定語は nowrap で語の途中で割らない。引用フッターの出典リンク
  "Source (original letter)" はリンク全体を1単位として割らない（nbsp＋nowrap）。
  本文・リード等の和文には line-break: strict（禁則処理の厳格モード）を適用し、
  小書き仮名（ャ等）が行頭に来ないようにする。

v4 の要点（kako の修正指示 2026-12-04、v3 への判定を受けて）:
- 紙色をもう少しピンク寄りに: v3 #FFD1B6 と v2 #FF9E7D の中間域から #FFBE9D を選んだ
  （黒 #111111 とのコントラスト比は WCAG 相対輝度で実測 11.78:1）。
  紙テクスチャは点ごとの再調色で平均色を新しい紙色に合わせた（実測平均 ≒ #FEBE9E、
  点変換なので継ぎ目の連続性は維持）。
- モバイル（390px 級）でのヘッダーの改行を全面的に直した: 題字は流動サイズで常時1行、
  日付帯はスローガンを独立行にし、各帯の要素は語の途中で割れない（nowrap）。
  リードのキッカーと大見出しは text-wrap: balance で均等に割る。
- 対象市場は固定しない（基本は日本）: 既定は日本株だが、市場・通貨・コード体系は
  データ側の記述（MARKETS）に従い、UI に特定国を焼き込まない。data/holdings_jp.csv と
  data/forward_returns_jp.csv があれば日本株を既定表示し、無い場合は既存の米国市場
  データを「他国データの一例」として読み込み、その旨を面に明記する。日本株データが
  リポジトリに無い現状では、データを捏造しない。

使い方: uv run python3 scripts/build_site.py [--out DIR]
標準ライブラリのみ。data/criteria.csv・data/quotes.csv・data/holdings.csv・
data/forward_returns.csv と data/prereg_simulation_verdict.csv を読み、
site/style.css と site/assets/ の画像をコピーして、完全に静的なサイトを
dist/（既定）へ書き出す。

v3 の要点（kako の修正指示 2026-12-04、v2 への判定を受けて）:
- 紙色は v2 #FF9E7D より明るく、v1 #FFF1E5 よりはっきりピンク寄りの中間色 #FFD1B6
  （指定範囲 #FFD9C4〜#FFC9AE のちょうど中点。黒 #111111 とのコントラスト比は実測 13.53:1）。
- 紙テクスチャは 768px の継ぎ目なしタイル（端の段差を消す加工済み）で、繰り返しが目立たない、
  と v3 では判断していた。平均色は新しい紙色に合わせて再調色してある（点ごとの変換なので
  継ぎ目の連続性は保たれる）。ただし「繰り返しが目立たない」の判断は誤りだった: 旧タイルは
  鏡像タイリングで、鏡像の対称模様そのものが 768px 周期で並んで知覚できた。Issue #35 で
  2048px の手続き生成タイル（トーラス上のフラクタルノイズ）に作り替えてあり、現行の紙に
  ついては docs/site.md の v10 節と docs/design-references.md の Issue #35 節を見よ。
- 人物の風刺画は廃止。手紙に読める出来事・比喩の場面イラスト3点
  （堀のある城／閉鎖した繊維工場／靴の在庫室）を、読み込みごとに最小限の JS でランダム表示する。
  v3 では画風を荒い手書きタッチ（ラフなスケッチ状のハッチング）に作り直し、
  表示幅はデスクトップで 520px（v2 の紙面幅いっぱいから半分以下）に縮めた。
  初期表示の二重読み込みを避けるため、<img> には src を付けず JS が選んだ1点だけを読む
  （JS 無効時は <noscript> で1点目を表示する）。
- 題字は横長・低背のネームプレート "THE OMAHA IWAKU"（実在紙の名称・題字は使わない）。
- 言語分担は v3 で逆転: 英語は題字・見出し・セクション題・表の見出しなどの「題」の部分だけ、
  本文・説明文・モーダルの本文・キャプションの説明部分は日本語に戻す。手紙の引用は従来どおり原文のまま。
- フォントは全面セリフ体（明朝系システムスタックのみ、Web フォントなし）。ゴシック体は使わない。
- クリックできる要素はボタンに見せない: 枠や塗りのあるボタン形状はやめ、
  下線と太さと行の余白で示し、フォーカスはオフセット付きアウトラインで示す。
- 銘柄の一覧は「通る」判定に絞る: data/forward_returns.csv の win_10y = "win" の銘柄だけを
  最小限の項目で載せ、クリックでその場にモーダル（<dialog> + 最小限の JS）を開き、
  判定の根拠・数値・手紙の引用を読めるようにする。従来の詳細ページ（IBM）はサンプルとして残す。

デザインの根拠は docs/design-references.md、サイトの説明は docs/site.md。
数値の正本は data/ の CSV であり、ここでは表示のために整形するだけである。
レーダーチャートの残り2軸（PBR・純利益の観測年数）はモックアップ段階の
仮の選択であり、docs/site.md に理由とともに明記してある。
"""
import argparse
import calendar
import csv
import datetime
import html
import json
import math
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SITE_SRC = os.path.join(ROOT, "site")
DETAIL_TICKER = "IBM"  # サンプルの銘柄詳細ページにする買付銘柄

# 免責は法的なニュアンスを保つため日本語のまま維持する（英語優先の例外）。
PANE_SPLIT_MIN_ROWS = 11  # これ未満の表は割らない（Issue #50）

GUIDANCE = (
    "本紙は情報提供・教育を目的とした調査レポートであり、投資助言ではありません。"
    "個別銘柄の売買を勧めるものではありません。掲載している指標は過去の買付時点のデータです。"
)

COUNTER_ID = "omaha-iwaku-c61dd68b"  # Nostalgic Counter の ID（site/counter.js と一致させる）
JST = datetime.timezone(datetime.timedelta(hours=9))


def jst_build_date():
    """題字の日付と版表記に使うビルド日（日本時間）。"""
    return datetime.datetime.now(JST).date()


def site_foot(build_date, prefix=""):
    """ページ最下部の1行: 左=訪問カウンタ（JS が値を得られたときだけ表示）、右=バージョン。"""
    return (
        '<div class="site-foot">\n'
        '  <span id="visit-counter" hidden><span id="visit-count"></span> views</span>\n'
        f'  <span class="build-version">v{build_date.isoformat()}</span>\n'
        '</div>\n'
        f'<script src="{prefix}counter.js"></script>'
    )


ASSET_NAMES = (
    "paper.webp", "paper-grain.webp", "paper-fold.webp",
    "scene-moat.webp", "scene-mill.webp", "scene-shoes.webp",
    "scene-rail.webp", "scene-candy.webp", "scene-market.webp",
)

# 市場は固定しない（基本は日本）。表のコード見出し・価格の通貨・市場名は、
# 読み込んだデータセットの記述に従う。日本株のデータファイルが data/ にあれば
# そちらが既定表示になり、無ければ既存データ（米国市場）を一例として使う。
MARKETS = {
    "JP": {
        "files": ("holdings_jp.csv", "forward_returns_jp.csv"),
        "label_en": "Japan",
        "code_label": "Code",
        "currency": "JPY",
    },
    "US": {
        "files": ("holdings.csv", "forward_returns.csv"),
        "label_en": "United States",
        "code_label": "Ticker",
        "currency": "USD",
    },
}
DEFAULT_MARKET = "JP"


def available_markets():
    """データファイルが揃っている市場を、MARKETS の定義順（JP→US）で全部返す。

    存在しない市場のデータは捏造しない。通過銘柄セクションはこの一覧の
    市場ごとに縦積みする。
    """
    found = []
    for key, market in MARKETS.items():
        if all(os.path.exists(os.path.join(DATA, f)) for f in market["files"]):
            found.append((key, market))
    return found


def pick_market():
    """詳細ページ等の既定市場: 既定（日本）を優先し、無ければ最初に見つかった市場。"""
    found = available_markets()
    for key, market in found:
        if key == DEFAULT_MARKET:
            return key, market
    if found:
        return found[0]
    return "US", MARKETS["US"]


def market_note(market_key):
    """既定でない市場の節にだけ、その旨を添える。市場名と通貨は見出しと表が示す。"""
    if market_key == DEFAULT_MARKET:
        return ""
    return "本紙は日本市場を主な対象とするが、ここに掲載しているのは米国市場のデータである。"

# 手紙に読める出来事・比喩の場面イラスト（人物は描かない）。根拠は data/quotes.csv と
# data/mistakes.csv / docs/mistakes.md。表示は読み込みごとのランダム（最小限の JS）。
SCENES = [
    {
        "src": "assets/scene-moat.webp",
        "alt": "広い堀に囲まれた丘の上の城を描いた、黒インクのペン画",
        "title": "The Castle and the Moat",
        "note": (
            "手紙は持続的な競争優位を、堀に守られた「経済的な城」にたとえる"
            "（手紙 1993年・1995年、基準 C04）。"
        ),
    },
    {
        "src": "assets/scene-mill.webp",
        "alt": "止まった織機が並ぶ繊維工場の内部を描いた、黒インクのペン画",
        "title": "The Mill That Closed in 1985",
        "note": (
            "バークシャーはもともと繊維業だった。18年の苦闘の末、その事業は1985年に閉鎖された"
            "――バフェットは手紙で、初期の失敗として振り返っている（手紙 1989年・2014年）。"
        ),
    },
    {
        "src": "assets/scene-shoes.webp",
        "alt": "完成した靴が棚に並ぶ倉庫を描いた、黒インクのペン画",
        "title": "The Shoe Stockroom",
        "note": (
            "1993年にバークシャー株を対価に買収したデクスター・シューは、数年で競争優位を失った"
            "――バフェットは手紙で「最悪の取引」と振り返っている（手紙 2000年・2007年）。"
        ),
    },
    {
        "src": "assets/scene-rail.webp",
        "alt": "平原を走る長い貨物列車を描いた、黒インクのペン画",
        "title": "The Railroad Across the Plains",
        "note": (
            "2009年に買収を決めた鉄道 BNSF は、バークシャーが買った最大の事業である。"
            "手紙では買収の発表と、その後の業績が報告されている（手紙 2009年・2010年）。"
        ),
    },
    {
        "src": "assets/scene-candy.webp",
        "alt": "菓子の陳列ケースと、その上の棚のキャンディ瓶を描いた、黒インクのペン画",
        "title": "The Candy Shelves",
        "note": (
            "1972年に買ったシーズ・キャンディは、資本をほとんど足さずに、価格決定力を"
            "生かして稼ぎ続けた――手紙で繰り返し取り上げられる会社である（手紙 1991年・2014年、基準 C05・C08）。"
        ),
    },
    {
        "src": "assets/scene-market.webp",
        "alt": "市場の店先で風に揺れる扉を描いた、黒インクのペン画",
        "title": "Mr. Market's Door",
        "note": (
            "株価は「ミスター・マーケット」の気分しだいで揺れ動く。手紙は「彼はあなたの役に立つためにいるのであって、"
            "指図するためではない」と書く（手紙 1987年、基準 C24）。"
        ),
    },
]


def load_csv(name):
    with open(os.path.join(DATA, name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def to_float(s):
    if s is None:
        return None
    s = str(s).strip()
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def fmt_num(v, digits=2):
    """数値の表示規則（v5 でサイト全体に統一）: 3桁ごとの桁区切りを常時付け、
    小数桁は呼び出し側が種類ごとに固定する（価格・倍率・比率は2桁）。"""
    v = to_float(v)
    return "—" if v is None else f"{v:,.{digits}f}"


def fmt_pct(v):
    """パーセント表示は小数1桁に固定し、桁区切りも付ける（ROE 等の符号なし）。"""
    v = to_float(v)
    return "—" if v is None else f"{v * 100:,.1f}%"


def fmt_signed_pct(v):
    """符号付きパーセントも小数1桁・桁区切りで fmt_pct と桁を揃える。"""
    v = to_float(v)
    return "—" if v is None else f"{v * 100:+,.1f}%"


def fmt_int(v):
    """件数・年数は整数（小数0桁）で、桁区切りを付ける。"""
    v = to_float(v)
    return "—" if v is None else f"{int(v):,}"


def fmt_date(s):
    """日付の表示はサイト全体で ISO 形式 YYYY-MM-DD の1形式だけ（v5）。
    CSV の ISO 日付文字列を検証してそのままの形式で返し、欠けた値は「—」。"""
    s = "" if s is None else str(s).strip()
    if not s:
        return "—"
    try:
        return datetime.date.fromisoformat(s).isoformat()
    except ValueError:
        return s


def fmt_window(start, end):
    """期間は両端とも fmt_date を通し、同じ形式・同じ区切りで並べる。"""
    return f"{fmt_date(start)} – {fmt_date(end)}"


def quotes_by_criterion(quotes):
    by = {}
    for q in quotes:
        by.setdefault(q["criterion_id"], []).append(q)
    for rows in by.values():
        rows.sort(key=lambda q: int(q["year"]))
    return by


def basis_years(by, criterion_id):
    """根拠の年。4年以上は「最初–最後」に縮める。"""
    years = sorted({int(q["year"]) for q in by.get(criterion_id, [])})
    if len(years) <= 3:
        return ", ".join(str(y) for y in years)
    return f"{years[0]}–{years[-1]}"


def shown_quotes(by, criterion_id, limit=2):
    """面に出す代表引用。quotes.csv の featured=1 だけを出す（代表が1件なら1件）。
    featured が1件も無い基準は年順で補う。"""
    rows = by.get(criterion_id, [])
    picked = ([q for q in rows if q.get("featured") == "1"] or rows)[:limit]
    return sorted(picked, key=lambda q: int(q["year"]))


CATEGORY_JA = {"selection": "銘柄選び", "stance": "経営・投資姿勢"}


def quote_html(q):
    # 出典リンクは1単位として割らない: リンク内の空白は nbsp にし、CSS でも
    # nowrap を掛ける。"(original letter)" だけが次の行に落ちることを防ぐ（v5）。
    return (
        "<blockquote>"
        f"<p>&ldquo;{esc(q['quote'])}&rdquo;</p>"
        f"<footer>Berkshire Hathaway Letter {esc(q['year'])} — "
        f'<a href="{esc(q["source_url"])}" class="source-link">'
        "Source&nbsp;(original&nbsp;letter)</a></footer>"
        "</blockquote>"
    )


def guidance_bar():
    return f'<div class="guidance-bar" role="note">{esc(GUIDANCE)}</div>'


def guidance_clear():
    """固定ガイダンスバーの余白（シート末尾・文書フロー内の不可視の双子）。

    バーの高さはビューポート幅で折り返しの行数が変わるため、px の決め打ち
    では「隠れない最小限」に一致しない。バーと同じ文を同じタイポグラフィ
    で流し込んだ双子は、JS 無効時のフォールバックとしてほぼ実高さの余白を
    確保する（双子はバーより僅かに狭く、文面の組み上がりはバーと完全には
    一致しない）。厳密な一致は clearance.js が担う: バーの offsetHeight を
    実測して双子の height に反映し、リサイズにも追随させる。固定された
    高さからはみ出す行は CSS の overflow: hidden で断ち、スクロール領域を
    伸ばして余白を再び開けないようにする（Issue #32）。
    """
    return f'<div class="guidance-clear" aria-hidden="true">{esc(GUIDANCE)}</div>'


def clearance_script(prefix=""):
    """双子の高さをバーの実高さに一致させる外部スクリプト（Issue #32）。"""
    return f'<script src="{prefix}clearance.js"></script>'


def page_head(title, prefix=""):
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f'<link rel="stylesheet" href="{prefix}style.css">\n</head>\n<body>\n'
    )


def masthead(today):
    # 日付帯もサイト共通の ISO 形式 YYYY-MM-DD で出す（v5）。曜日は括弧書きの
    # 付記であり、日付そのものの形式は他のすべての日付と同一にする。
    date_en = f"{today.isoformat()} ({calendar.day_name[today.weekday()]})"
    return f"""
<header>
  <div class="top-strip">
    <span>Shareholder Letters Research</span>
    <span>Omaha — Letters Desk</span>
  </div>
  <div class="masthead">
    <h1>The Omaha Iwaku</h1>
    <div class="masthead-sub">オマハ曰く</div>
  </div>
  <div class="date-strip">
    <span>{esc(date_en)}</span>
    <span class="slogan">The Evidence Is in the Letters</span>
  </div>
</header>"""


# ---------------------------------------------------------------- index

def _single_table(caption, thead, rows, colgroup):
    return (
        '<div class="table-wrap"><table>'
        f"<caption>{caption}</caption>"
        f"{colgroup}"
        f"{thead}"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def pane_tables(caption, thead, rows, kind):
    """行の多い表を前半・後半の2表に割り、.table-panes で包んで返す（v11）。

    PC幅では CSS が2表を横に並べて縦を節約する。狭い幅では縦積みになり、
    後半のキャプションと見出し行を CSS が高さ0に潰し、1つの続いた表に見せる
    （style.css の v11 ブロックの注記、Issue #42）。PANE_SPLIT_MIN_ROWS 未満なら
    1表のまま返す（Issue #50）。どちらの場合も kind（表の種別）のクラスと
    colgroup を付け、固定レイアウトの列幅を CSS が種別ごとに与える。"""
    n_cols = len(re.findall(r"<th[ >]", thead))  # "<thead" は数えない
    colgroup = "<colgroup>" + "<col>" * n_cols + "</colgroup>"
    if len(rows) < PANE_SPLIT_MIN_ROWS:
        return (f'<div class="panes-{kind}">'
                + _single_table(caption, thead, rows, colgroup) + "</div>")
    half = (len(rows) + 1) // 2
    return (
        f'<div class="table-panes panes-{kind}">'
        + _single_table(caption, thead, rows[:half], colgroup)
        + _single_table(f"{caption} （続き）", thead, rows[half:], colgroup)
        + "</div>"
    )


def passing_stocks(holdings, forward_rows):
    """掲載の条件: 買付から10年でベンチマークを上回った（win_10y = "win"）保有銘柄。
    10年で区切るのは米国株の検証で10年側が「通る」だったためで、
    個々の銘柄の判定ではない。"""
    fwd = {r["ticker"]: r for r in forward_rows}
    return [(h, fwd[h["ticker"]]) for h in holdings if fwd.get(h["ticker"], {}).get("win_10y") == "win"]


# ---------------------------------------------------------------- 銘柄チャート

# 累積リターン指数チャート（銘柄チャート）: リポジトリ内に銘柄ごとの価格の
# 時系列は存在しない（生の日足は .cache/ のみでコミットされていない）。
# 描けるのは data/forward_returns.csv の記録だけであり、点は次のとおり:
#   (window_end, 100) と、到達したホライズン N ∈ {1,3,5,10} ごとの
#   (exit_date_{N}y, 100 × (1 + ret_{N}y))。
# 横軸は実際の日付に比例させる（疎な観測であることを見た目でも偽らない）。
# 線は観測点同士を直線で結ぶだけ（平滑化しない）で、区間の値動きはデータに
# 無いため、キャプションで参考図であることを明記する。
# 点が3つ未満（エントリー＋到達ホライズン1つ以下）の銘柄には描かない:
# 2点では1本の傾きにしかならず、チャートと呼ぶとデータを過大に見せる。
CHART_HORIZONS = (1, 3, 5, 10)


def return_chart_points(f):
    """forward_returns の1行から [(date, 指数値, ホライズン年 or None), ...] を作る。

    エントリー価格が無い行（USG・BNI）は空リスト。日付・リターンのどちらかが
    欠けたホライズンはその点だけ落とす。first_trade_date / last_trade_date は
    取得した系列の範囲であって値では無いので、軸にも注記にも使わない。
    """
    if f is None or to_float(f.get("entry_price")) is None:
        return []
    try:
        entry_date = datetime.date.fromisoformat(str(f.get("window_end", "")).strip())
    except ValueError:
        return []
    points = [(entry_date, 100.0, None)]
    for n in CHART_HORIZONS:
        ret = to_float(f.get(f"ret_{n}y"))
        if ret is None:
            continue
        try:
            exit_date = datetime.date.fromisoformat(str(f.get(f"exit_date_{n}y", "")).strip())
        except ValueError:
            continue
        if exit_date <= entry_date:
            # エントリー（買付窓末尾）より後でない終了日は観測点として成立しない。
            # 並び替えで初点に来て期間・キャプションを壊すのを防ぐため落とす。
            continue
        points.append((exit_date, 100.0 * (1.0 + ret), n))
    points.sort(key=lambda p: p[0])
    return points


def return_chart_figure(f):
    """累積リターン指数の図（inline SVG＋キャプション）。点が3つ未満なら空文字。"""
    points = return_chart_points(f)
    if len(points) < 3:
        return ""
    # 寸法は表示実寸（CSS で幅 300px 級に抑える）に合わせて設計する:
    # viewBox を実寸近くに置くことで、11px のラベルが縮小後も実効
    # 10px 級で判読できる。左余白 40 の内訳は、左端の余白 約10 ＋
    # 最長ラベル "1,544"（11px で約 25px 幅）＋軸との間隔 5（＝40）。
    width, height = 320.0, 190.0
    left, right, top, bottom = 40.0, 8.0, 12.0, 24.0
    plot_w, plot_h = width - left - right, height - top - bottom
    t0, t1 = points[0][0].toordinal(), points[-1][0].toordinal()
    span = max(1, t1 - t0)
    values = [v for _d, v, _n in points]
    v_lo, v_hi = min(values), max(values)
    pad = (v_hi - v_lo) * 0.06 if v_hi > v_lo else 10.0
    v_lo, v_hi = v_lo - pad, v_hi + pad

    def xy(d, v):
        x = left + plot_w * (d.toordinal() - t0) / span
        y = top + plot_h * (v_hi - v) / (v_hi - v_lo)
        return f"{x:.1f}", f"{y:.1f}"

    coords = [xy(d, v) for d, v, _n in points]
    # 縦軸の数値ラベルは軸の端ではなく、実際の最大・最小の観測点の高さに置く
    y_hi = coords[values.index(max(values))][1]
    y_lo = coords[values.index(min(values))][1]
    base_y = f"{top + plot_h:.1f}"
    dots = "".join(
        f'<circle class="chart-dot" cx="{x}" cy="{y}" r="3"/>' for x, y in coords
    )
    # 表示ラベル（,.0f 整形後）が最大・最小で同じときは1つだけ出す:
    # 全点同値の場合はもちろん、浮動小数では異なっても整形後に同じ表示に
    # なる場合（例: 100.4 と 99.6 はどちらも "100"）も、同じ文言のラベルが
    # 2つ並ぶのを避ける。判定は生の値でなく整形後のラベルで行う。
    max_label = f"{max(values):,.0f}"
    min_label = f"{min(values):,.0f}"
    value_labels = [
        f'<text class="chart-value" x="{left - 5:.1f}" y="{y_hi}" text-anchor="end">{max_label}</text>'
    ]
    if min_label != max_label:
        value_labels.append(
            f'<text class="chart-value" x="{left - 5:.1f}" y="{y_lo}" text-anchor="end">{min_label}</text>'
        )
    # 期間とホライズン列挙は位置（points[0] / points[1:]）でなく、
    # ホライズン None のエントリー点を特定してそこから導く。
    entry = next(p for p in points if p[2] is None)
    horizons = "・".join(f"+{n}年" for _d, _v, n in points if n is not None)
    caption = (
        f"{entry[0].year}年から{points[-1][0].year}年。"
        "買付期間の平均株価を100として累積リターンを表した。"
        "配当を再投資したと仮定した調整後終値で計算した。"
        f"データがあるのは買付期間の末日と、{horizons}の時点だけで、"
        "点の間を直線で結んだ参考図であり、途中の値動きは反映していない。"
    )
    return f"""
  <figure class="chart-figure">
    <div class="chart-title">Cumulative Return — Indexed</div>
    <svg viewBox="0 0 {width:.0f} {height:.0f}" role="img" aria-label="累積リターンの推移の折れ線グラフ" style="max-width:100%;height:auto">
      <line class="chart-axis" x1="{left:.1f}" y1="{top:.1f}" x2="{left:.1f}" y2="{base_y}"/>
      <line class="chart-axis" x1="{left:.1f}" y1="{base_y}" x2="{width - right:.1f}" y2="{base_y}"/>
      {"".join(value_labels)}
      <polyline class="chart-line" points="{" ".join(f"{x},{y}" for x, y in coords)}"/>
      {dots}
      <text class="chart-year" x="{coords[0][0]}" y="{height - 6:.1f}" text-anchor="start">{points[0][0].year}</text>
      <text class="chart-year" x="{coords[-1][0]}" y="{height - 6:.1f}" text-anchor="end">{points[-1][0].year}</text>
    </svg>
    <figcaption><p class="chart-caption">{esc(caption)}</p></figcaption>
  </figure>"""


def stock_dialog(h, f, by, market, market_key):
    # 小数桁の規則（v5）: 価格は2桁、PER・PBR 等の倍率・比率も2桁に統一
    # （v4 は PER・PBR だけ1桁で他と揃っていなかった）。%表示は1桁、件数は整数。
    # 値の列はすべて日付か数値なので、右寄せ＋等幅数字（class="num"）で揃える。
    metrics = [
        ("Acquisition window", fmt_window(h["window_start"], h["window_end"])),
        ("Entry price", f"{fmt_num(f['entry_price'])} {market['currency']}"),
        ("PER at acquisition", fmt_num(h["per"])),
        ("PBR at acquisition", fmt_num(h["pbr"])),
        ("ROE at acquisition", fmt_pct(h["roe"])),
        ("Debt / equity", fmt_num(h["debt_to_equity"])),
        ("Earnings variability", fmt_num(h["ni_cv"])),
        ("Loss years", fmt_int(h["loss_years"])),
        ("10-year return", fmt_signed_pct(f["ret_10y"])),
        ("10-year benchmark return", fmt_signed_pct(f["bench_10y"])),
        ("10-year excess return", fmt_signed_pct(f["excess_10y"])),
        ("10-year period ends", esc(fmt_date(f["exit_date_10y"]))),
    ]
    metric_rows = "".join(
        f"<tr><td>{esc(k)}</td><td class=\"num\">{v}</td></tr>" for k, v in metrics
    )
    quotes = []
    for cid in ("C18", "C07"):
        picked = shown_quotes(by, cid, limit=1)
        quotes.extend(quote_html(q) for q in picked)
    dialog_id = f"stock-{market_key.lower()}-{h['ticker'].lower()}"
    return f"""
<dialog class="stock-dialog" id="{esc(dialog_id)}" aria-labelledby="dlg-{esc(dialog_id)}">
  <button class="dialog-close" data-close type="button">Close</button>
  <p class="kicker">Why This Stock — The Record</p>
  <h3 id="dlg-{esc(dialog_id)}">{esc(h['ticker'])} — {esc(h['name'])}</h3>
  <p>掲載理由: この保有銘柄は、買付から10年のリターンが指数（S&amp;P500 配当込み）を上回った。10年で区切るのは、米国株の検証で10年保有が基準達成（5年保有は基準未達）だったためで、この銘柄への評価ではない。以下は買付当時の指標と10年間の実績であり、将来を示すものではない。</p>
  <div class="table-wrap"><table>
    <caption>Record — {esc(h['ticker'])}</caption>
    <tbody>{metric_rows}</tbody>
  </table></div>
  {return_chart_figure(f)}
  <p class="byline">The Letters Behind the Criteria</p>
  {''.join(quotes)}
</dialog>"""


def dialogs_noscript():
    # JS 無効時のフォールバック（v6）: <dialog> の内容は HTML に常在するので、
    # 内容を複製せず、<noscript> 内の <style> で面内表示に切り替えるだけで
    # 判定根拠・数値・引用の全文に届くようにする。閉じるボタンは JS が無いと
    # 働かないので隠す。色は .stock-dialog の既存規則（テーマの2色）に従い、
    # ここでは色の値を書かない。JS 有効時はこの <style> 自体が適用されない。
    return """
<noscript>
  <p class="note">JavaScript が無効なため、各銘柄の詳細はこのページ内に表示している。</p>
  <style>
    .stock-dialog { display: block; position: static; width: auto; max-width: none; max-height: none; overflow: visible; margin: 16px 0; background: none; }
    .stock-dialog .dialog-close { display: none; }
  </style>
</noscript>"""


def passing_table(passing, total_count, market, market_key):
    rows = []
    for h, f in passing:
        # 期間は日付の間でだけ折り返す（狭い列で「2011-03-」と割れないように）
        window = " – ".join(
            f'<span class="date">{esc(fmt_date(h[k]))}</span>'
            for k in ("window_start", "window_end"))
        rows.append(
            "<tr>"
            f'<td><button class="stock-open" type="button" data-dialog="stock-{esc(market_key.lower())}-{esc(h["ticker"].lower())}">{esc(h["ticker"])}</button></td>'
            f"<td>{esc(h['name'])}</td>"
            f'<td class="num">{window}</td>'
            f'<td class="num">{fmt_num(f["entry_price"])}</td>'
            f'<td class="num">{fmt_signed_pct(f["excess_10y"])}</td>'
            "</tr>"
        )
    caption = f"{len(passing)} of {total_count} Holdings Beat the Benchmark over Ten Years"
    thead = (
        f"<thead><tr><th>{esc(market['code_label'])}</th><th>Company</th>"
        f"<th class=\"num\">Acquisition Window</th>"
        f"<th class=\"num\">Entry Price ({esc(market['currency'])})</th>"
        f"<th class=\"num\">10-Year Excess</th></tr></thead>"
    )
    return pane_tables(caption, thead, rows, kind="passing")


# CSV の判定値は研究側の用語なので、読者向けの言葉に置き換える（docs/site.md の用語表）
VERDICT_JA = {"通る": "基準達成", "通らない": "基準未達"}


def verdict_box(verdict_rows):
    """米国株の検証欄（Issue #54）。数字と判定は CSV のまま。

    要約の文は現在の結果（5年は未達、10年は勝率が下限ちょうどで達成）に
    合わせて書いてある。結果が変わったら文を書き直すまでビルドを止める。
    """
    inc = {r["item"]: r for r in verdict_rows if r["scope"] == "included"}
    w5, w10 = inc["window5"], inc["window10"]
    n10, wins10 = int(w10["n_valid"]), int(w10["n_wins"])
    # 銘柄コードの選び方を直した再計算（docs/simulation-results.md）
    alt = {r["item"]: r for r in load_csv("prereg_simulation_verdict_listed_equity.csv")
           if r["scope"] == "included"}
    if ((w5["state"], w10["state"]) != ("通らない", "通る") or 3 * wins10 != 2 * n10
            or (alt["window5"]["state"], alt["window10"]["state"]) != ("通らない", "通る")):
        raise ValueError("検証の結果が変わった。verdict_box の要約を書き直すこと")

    def row(r, label):
        rate = int(r["n_wins"]) / int(r["n_valid"])
        return (
            f"<tr><td>{label}</td>"
            f"<td class=\"num\">{fmt_int(r['n_valid'])}</td>"
            f"<td class=\"num\">{fmt_int(r['n_wins'])}"
            f'<span class="verdict-note">勝率{rate * 100:.0f}%</span></td>'
            f'<td class="num">{fmt_signed_pct(r["median_excess"])}</td>'
            f'<td class="verdict-word">{VERDICT_JA[r["state"]]}</td></tr>'
        )

    return f"""
<section class="verdict" aria-label="米国株の検証">
  <h2>過去の米国株を4つの財務条件で選んで買っていたら<span class="verdict-sub">2011〜2021年に投資を始めた場合の検証</span></h2>
  <p class="verdict-summary">結果は保有期間で分かれた。5年保有では基準未達。10年保有では基準達成だが、指数を上回ったのは{n10}つの年次ポートフォリオのうち{wins10}つと基準の下限ちょうどで、安定した結果とは言えない。</p>
  <p class="verdict-warning">日本株の検証ではありません。将来を保証しません。</p>
  <p>対象は米国の大企業（総資産20億ドル以上）。4条件は、ROEが高い、借入が少ない、赤字がなく利益が安定、PERが低め（銀行・保険などの金融業には、借入の条件を適用していない）。毎年4月末に条件を満たした企業を同じ金額ずつ買って保有し（年次ポートフォリオ）、指数（S&amp;P500 配当込み）と比べた。5年保有は2011〜2021年、10年保有は2011〜2016年に投資を始めた分だけが対象。</p>
  <div class="table-wrap"><table>
    <thead><tr><th>保有期間</th><th class="num">投資開始年の数</th><th class="num">指数を上回った開始年の数</th><th class="num">超過リターン<span class="verdict-note">指数との差の中央値、期間累計</span></th><th>判定</th></tr></thead>
    <tbody>{row(w5, "5年")}{row(w10, "10年")}</tbody>
  </table></div>
  <p>「基準達成」は、超過リターンの中央値がプラス、勝率が3分の2以上、同じ社数を無作為に選んだ場合と比べた順位が、投資開始年の中央値で上位4分の1以内、の3つをすべて満たすこと。手順と基準は検証前に定め、結果を見てから変えていない。5年と10年の両方を載せ、有利な結果だけを示すことはしない。</p>
  <p>10年保有は、指数を上回るポートフォリオが1つ減れば基準未達になる。投資開始年ごとの保有期間は重なっていて独立ではない。検定はしておらず、統計的な有意性は確認していない。財務の条件を満たした企業のうち、投資開始時点の株価が取得できず判定できなかった割合（株価データの欠損率）は、投資開始年ごとの中央値で、2011〜2021年は26.5%、10年保有の対象となる2011〜2016年は31.1%。上場廃止企業などが抜けて成績がよく見える偏り（生存者バイアス）があり、結論が変わる可能性がある。株価の取得に使う銘柄コードの選び方を直した再計算では、5年保有で指数を上回った開始年は{alt['window5']['n_valid']}のうち{alt['window5']['n_wins']}（判定は同じ）。</p>
</section>"""


def year_table(verdict_rows):
    """投資開始年ごとの勝ち負け（Issue #59）。事前登録の判定に使った (i) 版。

    値は期間累計のリターン（%）。勝ち負けは CSV の win 列で、開始年の数と
    勝った数が検証欄の集計と合わなければビルドを止める。
    """
    rows = {(int(r["cohort_year"]), r["window_years"]): r
            for r in load_csv("prereg_simulation_cohorts.csv") if r["version"] == "i"}
    years = sorted({y for y, _ in rows})
    for r in verdict_rows:
        if r["scope"] != "included" or r["item"] == "overall":
            continue
        window = r["item"].removeprefix("window")
        done = [rows[y, window] for y in years if rows[y, window]["status"] == "ok"]
        if (len(done), sum(x["win"] == "1" for x in done)) != (int(r["n_valid"]), int(r["n_wins"])):
            raise ValueError(f"{window}年保有の開始年ごとの結果が検証欄の集計と合わない")
    pending = [y for y in years if rows[y, "10"]["status"] == "horizon_not_reached"]

    def cells(r):
        win = r["win"] == "1"
        return (
            "".join(f'<td class="num">{float(r[k]) * 100:+,.1f}</td>'
                    for k in ("port_return", "a_return"))
            + f'<td class="{"won" if win else "lost"}">{"勝ち" if win else "負け"}</td>'
        )

    body = []
    for y in years:
        if y not in pending:
            ten = cells(rows[y, "10"])
        elif y == pending[0]:
            ten = f'<td class="pending" colspan="3" rowspan="{len(pending)}">10年未経過</td>'
        else:
            ten = ""
        body.append(f'<tr><th scope="row">{y}</th>{cells(rows[y, "5"])}{ten}</tr>')
    sub_head = '<th class="num">4条件</th><th class="num">指数</th><th>勝敗</th>'
    return f"""
  <section class="years" aria-labelledby="years-title">
    <h2 id="years-title">投資開始年ごとの勝ち負け</h2>
    <p>4条件の株と指数（S&amp;P500 配当込み）の、保有期間を通した累計リターン（%）</p>
    <table>
      <thead>
        <tr><th rowspan="2">開始年</th><th class="group" colspan="3">5年保有</th><th class="group" colspan="3">10年保有</th></tr>
        <tr>{sub_head}{sub_head}</tr>
      </thead>
      <tbody>{"".join(body)}</tbody>
    </table>
  </section>"""


def scene_figure():
    # D1 対策: 初期 HTML の <img> には src を付けない。JS がランダムに選んだ1点だけが
    # 読み込まれ、最初に堀の絵が読まれてから差し替わる二重読み込みが起きない。
    # JS が無効な環境では <noscript> の1点目がそのまま表示される。
    s = SCENES[0]
    return f"""
  <figure class="scene">
    <img id="scene-img" alt="{esc(s['alt'])}">
    <noscript><img src="{esc(s['src'])}" alt="{esc(s['alt'])}"></noscript>
    <figcaption>
      <div class="scene-title" id="scene-title">{esc(s['title'])}</div>
      <p class="scene-note" id="scene-note">{esc(s['note'])}</p>
    </figcaption>
  </figure>"""


def index_script():
    scenes_js = json.dumps(SCENES, ensure_ascii=False)
    return f"""
<script>
var SCENES = {scenes_js};
(function () {{
  var pick = SCENES[Math.floor(Math.random() * SCENES.length)];
  var img = document.getElementById("scene-img");
  img.src = pick.src; img.alt = pick.alt;
  document.getElementById("scene-title").textContent = pick.title;
  document.getElementById("scene-note").textContent = pick.note;
  document.querySelectorAll("[data-dialog]").forEach(function (btn) {{
    btn.addEventListener("click", function () {{
      document.getElementById(btn.getAttribute("data-dialog")).showModal();
    }});
  }});
  document.querySelectorAll("[data-close]").forEach(function (btn) {{
    btn.addEventListener("click", function () {{ btn.closest("dialog").close(); }});
  }});
  // backdrop click to close: close only when both the pointerdown start point
  // and the click point fall outside the dialog rect, so a drag that starts
  // inside and is released outside does not close it by mistake.
  document.querySelectorAll("dialog").forEach(function (dlg) {{
    var downOutside = false;
    function isOutside(e) {{
      var r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    }}
    dlg.addEventListener("pointerdown", function (e) {{ downOutside = isOutside(e); }});
    dlg.addEventListener("click", function (e) {{
      if (downOutside && isOutside(e)) {{ dlg.close(); }}
    }});
  }});
}})();
</script>"""


def market_section(market_key, market, holdings, forward_rows, by):
    """通過銘柄セクションを市場ごとに1つ描く（見出しで市場を明示し、
    ダイアログ id と data-dialog には市場キーを含めて市場間で一意にする）。"""
    passing = passing_stocks(holdings, forward_rows)
    dialogs = "".join(
        stock_dialog(h, f, by, market, market_key) for h, f in passing
    )
    note = market_note(market_key)
    note_html = f'\n    <p class="section-sub">{esc(note)}</p>' if note else ""
    return f"""
  <section class="market-section" id="market-{esc(market_key.lower())}">
  <div class="section-head">
    <h2 class="section-title">Holdings That Beat the Benchmark — {esc(market['label_en'])}</h2>
    <p class="section-sub">保有銘柄のうち、買付から10年のリターンが指数（S&amp;P500 配当込み）を上回ったものを掲載する。10年で区切るのは、上の検証で10年保有が基準達成（5年保有は基準未達）だったためで、個々の銘柄の評価ではない。株価は買付当時のもので、現在値ではない。銘柄コードを選ぶと詳細が表示される。</p>{note_html}
  </div>
  {passing_table(passing, len(holdings), market, market_key)}
  <div class="fold" aria-hidden="true"></div>
{dialogs}
  </section>"""


def market_index_band(market_datasets):
    """各市場セクションへのアンカー索引帯。市場が1つなら出さない（Issue #50）。"""
    if len(market_datasets) < 2:
        return ""
    links = " • ".join(
        f'<a href="#market-{esc(key.lower())}">Holdings That Beat the Benchmark — {esc(market["label_en"])}</a>'
        for key, market, _holdings, _forward in market_datasets
    )
    return f'  <p class="market-index">Markets in This Issue: {links}</p>'


def criterion_entry(c, by):
    """基準1件。閉じた状態で番号・名前・数値判定の有無・手紙の年が読める。

    「検証に使用」は metric_link を持つ基準（米国株の検証の条件に使うもの）。
    そのうち kind が qualitative のものは近似と明記する。印の無い基準には
    何も書かない（「—」や全行同じ語を並べない）。
    """
    tag = ""
    if c["metric_link"]:
        label = "検証に使用（代理指標）" if c["kind"] == "qualitative" else "検証に使用"
        tag = f' <span class="metric-tag">{label}</span>'
    years = basis_years(by, c["id"])
    years_html = f' <span class="letter-years">{years}</span>' if years else ""
    return (
        '<details class="quote-group">'
        f'<summary>{esc(c["id"])} — {esc(c["name_en"])}'
        f'<span class="sub">{esc(c["name_ja"])}{years_html}{tag}</span>'
        "</summary>"
        + "".join(quote_html(q) for q in shown_quotes(by, c["id"]))
        + "</details>"
    )


def quote_index(criteria, by):
    """唯一の基準一覧。基準ごとに <details> で畳み（JS 不要）、区分ごとに見出しを立てる。

    各区分は前半・後半の2列に分け、番号が縦に読めるようにする（狭い幅では
    そのまま1列に続く）。
    """
    out = []
    for category, label in CATEGORY_JA.items():
        entries = [criterion_entry(c, by) for c in criteria if c["category"] == category]
        if not entries:
            continue
        half = (len(entries) + 1) // 2
        cols = "".join(
            f'<div class="quote-col">{"".join(part)}</div>'
            for part in (entries[:half], entries[half:])
        )
        out.append(f'<h3 class="quote-category">{esc(label)}</h3>'
                   f'<div class="quote-index">{cols}</div>')
    return "".join(out)


def build_index(criteria, quotes, market_datasets, verdict_rows, today, build_date=None):
    """market_datasets は (市場キー, 市場定義, 保有行, 結果行) の一覧。
    データが存在する市場だけを JP→US の順で縦積みする。"""
    build_date = build_date or jst_build_date()
    by = quotes_by_criterion(quotes)
    quote_blocks = quote_index(criteria, by)
    sections = "".join(
        market_section(key, market, holdings, forward_rows, by)
        for key, market, holdings, forward_rows in market_datasets
    )
    detail = DETAIL_TICKER.lower()
    return f"""{page_head("The Omaha Iwaku — A Research Paper Built from the Letters")}
<div class="sheet">
{masthead(today)}
<main>
  <p class="kicker">The Lead — A Research Paper in One Sheet</p>
  <h2 class="lead-headline">The Criteria Are in the Letters, Not in the Noise</h2>
  <p class="standfirst">株主への手紙の記述だけからバフェットの投資基準を整理 • 買付当時の財務指標と照らし合わせ • 米国株の過去データで検証する</p>
  <div class="lead-split">
{scene_figure()}
  <div class="lead-text">
    <p>手紙に書かれていないことは基準にしない。引用はすべて、原文と一字一句一致することをプログラムで確認している。個別銘柄のデータは、例として <a href="stocks/{detail}.html">IBM</a> を掲載している。</p>
  {verdict_box(verdict_rows)}
  </div>
{year_table(verdict_rows)}
  </div>
{market_index_band(market_datasets)}
{sections}
{dialogs_noscript()}
  <div class="section-head">
    <h2 class="section-title">The Criteria — From the Letters Themselves</h2>
    <p class="section-sub">株主への手紙から抽出した{len(criteria)}の基準。基準名を選ぶと、手紙の原文（英語）が表示される。年は、その基準に触れた手紙の対象年度。「検証に使用」の印がある基準を、上の米国株の検証の条件にした。数値の線引きは手紙に示されておらず、本紙が設定した。</p>
  </div>
  {quote_blocks}
</main>
{site_foot(build_date)}
{guidance_clear()}
</div>
{guidance_bar()}
{clearance_script()}
{index_script()}
</body>
</html>
"""


# ---------------------------------------------------------------- detail

# 詳細ページの本文は日本語という分担（v3〜）に従い、data/holdings.csv の
# 英語トークンは表示ラベルに置き換える。CSV のデータ自体は変更しない。
# 未知のトークンは英語のまま素通しせず、固定の日本語フォールバックで出す
# （本文に生の英語トークンが漏れるのを防ぐ）。CSV に新しいトークンが増えたら
# テスト（test_detail_label_maps_cover_csv_tokens）が失敗して知らせるので、
# そのときにこの対応表へ正しい訳語を足す。
CONFIDENCE_JA = {"high": "高", "medium": "中", "low": "低"}
METHOD_JA = {"xbrl": "XBRL（電子開示データ）", "manual": "手入力"}
UNKNOWN_LABEL_JA = "不明"

# レーダーの軸: (表示名, 値の説明, 0..1 のスコア, 原データの表示)
def radar_axes(h):
    roe = to_float(h["roe"])
    de = to_float(h["debt_to_equity"])
    cv = to_float(h["ni_cv"])
    per = to_float(h["per"])
    pbr = to_float(h["pbr"])
    years = to_float(h["ni_years"])

    def clip(v):
        return None if v is None else max(0.0, min(1.0, v))

    return [
        ("ROE", clip(None if roe is None else roe / 0.50), fmt_pct(h["roe"]), False),
        ("Debt / Equity", clip(None if de is None else 1.0 - de / 3.0), fmt_num(h["debt_to_equity"]), False),
        ("Earnings Stability", clip(None if cv is None else 1.0 - cv / 1.5), fmt_num(h["ni_cv"]), False),
        ("PER", clip(None if per is None else 1.0 - per / 50.0), fmt_num(h["per"]), False),
        ("PBR (provisional)", clip(None if pbr is None else 1.0 - pbr / 10.0), fmt_num(h["pbr"]), True),
        ("Years Observed (provisional)", clip(None if years is None else years / 5.0), fmt_int(h["ni_years"]) + " yrs", True),
    ]


def radar_svg(h):
    axes = radar_axes(h)
    cx, cy = 260.0, 220.0
    r_max = 135.0
    pts, grid, labels = [], [], []
    for ring in (0.25, 0.5, 0.75, 1.0):
        ring_pts = []
        for i in range(6):
            ang = math.radians(-90 + 60 * i)
            ring_pts.append(f"{cx + r_max * ring * math.cos(ang):.1f},{cy + r_max * ring * math.sin(ang):.1f}")
        grid.append(f'<polygon class="radar-grid" points="{" ".join(ring_pts)}"/>')
    for i, (name, score, raw, _provisional) in enumerate(axes):
        ang = math.radians(-90 + 60 * i)
        x2, y2 = cx + r_max * math.cos(ang), cy + r_max * math.sin(ang)
        labels.append(f'<line class="radar-axis" x1="{cx}" y1="{cy}" x2="{x2:.1f}" y2="{y2:.1f}"/>')
        s = 0.0 if score is None else score
        px, py = cx + r_max * s * math.cos(ang), cy + r_max * s * math.sin(ang)
        pts.append(f"{px:.1f},{py:.1f}")
        lx, ly = cx + (r_max + 30) * math.cos(ang), cy + (r_max + 26) * math.sin(ang)
        anchor = "middle" if abs(math.cos(ang)) < 0.3 else ("start" if math.cos(ang) > 0 else "end")
        # 注記「(provisional)」は2行目に送る: 1行だと左側の軸名が viewBox から欠ける
        head, paren, rest = name.partition(" (")
        lines = [("radar-label", head)] + ([("radar-value", "(" + rest)] if paren else [])
        lines.append(("radar-value", raw))
        labels.extend(
            f'<text class="{cls}" x="{lx:.1f}" y="{ly + 15 * n:.1f}" text-anchor="{anchor}">{esc(text)}</text>'
            for n, (cls, text) in enumerate(lines)
        )
        if score is not None:
            labels.append(f'<circle class="radar-dot" cx="{px:.1f}" cy="{py:.1f}" r="3.5"/>')
    return (
        '<svg viewBox="0 0 520 440" width="520" height="440" role="img" '
        'aria-label="6つの指標のレーダーチャート" style="max-width:100%;height:auto">'
        + "".join(grid)
        + f'<polygon class="radar-shape" points="{" ".join(pts)}"/>'
        + "".join(labels)
        + "</svg>"
    )


def data_limits(holding):
    """銘柄の数値の限界を読者の言葉で返す（CSV の note はそのまま出さない）。"""
    text = ""
    if "finance.yahoo.com" in (holding.get("price_source_url") or ""):
        text += "株価は Yahoo の日足終値を買付期間で平均した値で、一次資料ではない。"
    if "debt=LongTermDebt" in (holding.get("note") or "").split(" | "):
        text += "負債は長期債務だけで、短期の借入金は含まない。"
    return text


def build_detail(holding, criteria, quotes, today, forward_row=None, build_date=None):
    build_date = build_date or jst_build_date()
    by = quotes_by_criterion(quotes)
    related_ids = [
        c["id"] for c in criteria
        if {"roe", "debt_to_equity", "ni_cv", "loss_years", "per", "pbr"} & set(
            filter(None, c["metric_link"].split(";"))
        )
    ]
    related = []
    names = {c["id"]: c["name_en"] for c in criteria}
    for cid in related_ids:
        picked = shown_quotes(by, cid)
        if picked:
            related.append(
                f'<p class="byline">{esc(cid)} — {esc(names[cid])}</p>'
                + "".join(quote_html(q) for q in picked)
            )
    history_rows = []
    for item in (holding["ni_history"] or "").split(";"):
        if ":" in item:
            y, v = item.rsplit(":", 1)
            fv = to_float(v)
            history_rows.append(
                f"<tr><td class=\"num\">{esc(fmt_date(y))}</td>"
                f'<td class="num">{"—" if fv is None else f"{fv / 1e9:,.2f}"}</td></tr>'
            )
    # 値の種類で寄せを分ける（v5）: 日付・数値の行は右寄せ＋等幅数字（num）、
    # 文字列の行（信頼度・手法）だけ左寄せのままにする。
    # 小数桁は第一面と同一規則: 価格・金額・倍率・比率は2桁、%は1桁、件数は整数。
    metric_rows = [
        ("Acquisition window", fmt_window(holding["window_start"], holding["window_end"]), True),
        ("Reference fiscal year-end", fmt_date(holding["fy_end"]), True),
        ("Average purchase price", fmt_num(holding["price_avg"]), True),
        ("EPS (diluted)", fmt_num(holding["eps_diluted"]), True),
        ("Book value per share", fmt_num(holding["bvps"]), True),
        ("PER", fmt_num(holding["per"]), True),
        ("PBR", fmt_num(holding["pbr"]), True),
        ("ROE", fmt_pct(holding["roe"]), True),
        ("Debt / equity", fmt_num(holding["debt_to_equity"]), True),
        ("Earnings variability", fmt_num(holding["ni_cv"]), True),
        ("Loss years", fmt_int(holding["loss_years"]), True),
        ("Years of net income observed", fmt_int(holding["ni_years"]) + " yrs", True),
        ("Data confidence", CONFIDENCE_JA.get(holding["confidence"], UNKNOWN_LABEL_JA), False),
        ("Method", METHOD_JA.get(holding["method"], UNKNOWN_LABEL_JA), False),
    ]
    metric_table = "".join(
        f"<tr><td>{esc(k)}</td><td class=\"num\">{esc(v)}</td></tr>" if is_num
        else f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>"
        for k, v, is_num in metric_rows
    )
    return f"""{page_head(f"{holding['ticker']} — The Omaha Iwaku", prefix="../")}
<div class="sheet">
{masthead(today)}
<main>
  <p style="margin-top:12px"><a class="back-link" href="../index.html">&larr; Back to the Front Page</a></p>
  <p class="kicker">Stock File — A Sample Page</p>
  <h2 class="detail-headline">{esc(holding['ticker'])} — {esc(holding['name'])}</h2>
  <p class="standfirst">バークシャーの買付時点の財務指標をまとめた個別銘柄データ。過去の記録であり、現在の評価や売買の推奨ではない。</p>

  <div class="section-head">
    <h2 class="section-title">The Six-Axis Radar</h2>
    <p class="section-sub">定量化できる4指標（ROE、負債資本倍率、利益の安定性、PER）に、暫定の2指標（PBRと、利益データのある年数）を加えた6軸。点数に換算するときの上限値も暫定で、手紙は基準値を示していない。軸に添えた数値は実際の値である。</p>
  </div>
  <div class="radar-wrap">{radar_svg(holding)}</div>
  <p class="note">暫定の2指標を加えた理由は次のとおり。PBRは、価格の妥当性（基準 C18）を利益の面（PER）だけでなく純資産の面からも見るため。利益データの年数は、基準 C06 が重視する「予測ではなく過去の実績で示された収益力」を、実績の長さで代用するため。</p>

  <div class="section-head">
    <h2 class="section-title">Figures at Acquisition</h2>
    <p class="section-sub">データがない項目は「—」と表示し、推定値は入れない。</p>
  </div>
  <div class="table-wrap"><table>
    <caption>Table — Acquisition-Time Metrics</caption>
    <tbody>{metric_table}</tbody>
  </table></div>
  <p class="note">出典: 買付の開示は <a href="{esc(holding['purchase_source_url'])}">SEC filing</a>、財務データは <a href="{esc(holding['financials_source_url'])}">financial data source</a>。{esc(data_limits(holding))}</p>
  {return_chart_figure(forward_row)}

  <div class="section-head">
    <h2 class="section-title">Net Income History</h2>
    <p class="section-sub">単位は10億ドル。</p>
  </div>
  <div class="table-wrap"><table>
    <thead><tr><th class="num">Fiscal Period</th><th class="num">Net Income</th></tr></thead>
    <tbody>{''.join(history_rows)}</tbody>
  </table></div>

  <div class="section-head">
    <h2 class="section-title">The Related Criteria, in the Letters' Words</h2>
    <p class="section-sub">この銘柄の指標に関連する基準と、手紙の該当箇所（各2件まで）。</p>
  </div>
  <div class="quotes">{''.join(related)}</div>
</main>
{site_foot(build_date, "../")}
{guidance_clear()}
</div>
{guidance_bar()}
{clearance_script("../")}
</body>
</html>
"""


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="静的サイトを生成する")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"), help="出力先ディレクトリ")
    ap.add_argument("--ticker", default=DETAIL_TICKER, help="詳細ページにするティッカー")
    ap.add_argument("--build-date", type=datetime.date.fromisoformat, default=None,
                    help="題字の日付と版表記 YYYY-MM-DD（省略時は日本時間の今日）")
    args = ap.parse_args(argv)

    criteria = load_csv("criteria.csv")
    quotes = load_csv("quotes.csv")
    # データが存在する市場を全部集め、通過銘柄セクションを市場ごとに縦積みする
    market_datasets = [
        (key, market, load_csv(market["files"][0]), load_csv(market["files"][1]))
        for key, market in available_markets()
    ]
    # 詳細ページは従来どおり1件: 既定市場のデータを優先する pick ロジックで選ぶ
    market_key, market = pick_market()
    holdings = next(
        (rows for key, _m, rows, _f in market_datasets if key == market_key),
        load_csv(market["files"][0]),
    )
    forward_rows = next(
        (rows for key, _m, _h, rows in market_datasets if key == market_key),
        load_csv(market["files"][1]),
    )
    verdict = load_csv("prereg_simulation_verdict.csv")
    # 題字の日付と版表記は同じ日（日本時間。--build-date で固定できる）
    today = args.build_date or jst_build_date()

    out = args.out
    os.makedirs(os.path.join(out, "assets"), exist_ok=True)
    os.makedirs(os.path.join(out, "stocks"), exist_ok=True)
    shutil.copyfile(os.path.join(SITE_SRC, "style.css"), os.path.join(out, "style.css"))
    shutil.copyfile(os.path.join(SITE_SRC, "counter.js"), os.path.join(out, "counter.js"))
    shutil.copyfile(os.path.join(SITE_SRC, "clearance.js"), os.path.join(out, "clearance.js"))
    for name in ASSET_NAMES:
        shutil.copyfile(
            os.path.join(SITE_SRC, "assets", name), os.path.join(out, "assets", name)
        )

    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(build_index(criteria, quotes, market_datasets, verdict, today,
                            today))

    holding = next((h for h in holdings if h["ticker"] == args.ticker), None)
    if holding is None and holdings:
        holding = holdings[0]  # サンプル銘柄が無い市場では先頭の保有銘柄を詳細ページにする
    if holding is None:
        print(f"ティッカー {args.ticker} が {market['files'][0]} に無い", file=sys.stderr)
        return 1
    detail_path = os.path.join(out, "stocks", f"{holding['ticker'].lower()}.html")
    forward_row = next((r for r in forward_rows if r["ticker"] == holding["ticker"]), None)
    with open(detail_path, "w", encoding="utf-8") as f:
        f.write(build_detail(holding, criteria, quotes, today, forward_row, today))

    total = 0
    for dirpath, _dirs, files in os.walk(out):
        for name in sorted(files):
            p = os.path.join(dirpath, name)
            size = os.path.getsize(p)
            total += size
            print(f"{os.path.relpath(p, out)}: {size} bytes")
    print(f"total: {total} bytes -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
