"""data/*.csv から「オマハ曰く / The Omaha Iwaku」の第一面（静的サイト）を生成する。

載せるのは、手紙から取った基準、その条件で株を買っていたらどうなったか、今当てはまる株。
バークシャーが実際に買った銘柄は紙面に書かない（README の「このサイトの目的」、Issue #60）。
組版と言葉の決まりは docs/site.md、デザインの根拠は docs/design-references.md。

使い方: uv run python3 scripts/build_site.py [--out DIR]
市場（米国・日本）の面と銘柄の組版は scripts/site_picks.py。
標準ライブラリのみ。数値の正本は data/ の CSV で、ここでは表示のために整形するだけである。
"""
import argparse
import calendar
import csv
import datetime
import hashlib
import html
import json
import math
import os
import re
import shutil
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_picks  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SITE_SRC = os.path.join(ROOT, "site")

# 免責は法的なニュアンスを保つため日本語のまま維持する。
GUIDANCE = (
    "本紙は情報提供・教育を目的とした調査レポートであり、投資助言ではありません。"
    "個別銘柄の売買を勧めるものではありません。掲載している検証は過去のデータによるもので、将来を示すものではありません。"
)

JP_MIN_ROUNDS = 6  # 日本の検証は、有効な回がこれ未満なら勝ち負けの判定をしない（米国の事前登録 §10 と同じ）

COUNTER_ID = "omaha-iwaku-c61dd68b"  # Nostalgic Counter の ID（site/counter.js と一致させる）


def site_dates(checked=None, updated=None):
    """題字の日付（最終チェック日）と末尾の最終更新日（中身が変わった日）。正本は data/site_dates.json。"""
    with open(os.path.join(DATA, "site_dates.json"), encoding="utf-8") as f:
        saved = json.load(f)
    checked = checked or datetime.date.fromisoformat(saved["checked"])
    updated = updated or datetime.date.fromisoformat(saved["updated"])
    if checked < updated:
        raise ValueError("最終チェック日が最終更新日より古い（data/site_dates.json）")
    return checked, updated


def site_foot(updated):
    """ページ最下部の1行: 左=訪問カウンタ（JS が値を得られたときだけ表示）、右=バージョン。"""
    return (
        '<div class="site-foot">\n'
        '  <span id="visit-counter" hidden>閲覧 <span id="visit-count"></span> 回</span>\n'
        f'  <span class="build-version">最終更新 {updated.isoformat()}</span>\n'
        '</div>\n'
        '<script src="counter.js"></script>'
    )


ASSET_NAMES = (
    "paper.webp", "paper-grain.webp", "paper-fold.webp",
    "scene-moat.webp", "scene-mill.webp", "scene-shoes.webp",
    "scene-rail.webp", "scene-candy.webp", "scene-market.webp",
    # インクの素材（scripts/generate_ink_texture.py、Issue #53）
    "ink-grain.webp", "ink-holes.webp", "ink-mottle.webp", "ink-tooth.webp", "ink-pin.webp",
    "ink-rule-hl0.webp", "ink-rule-hl1.webp", "ink-rule-hl2.webp",
    "ink-rule-ll0.webp", "ink-rule-ll1.webp", "ink-rule-ll2.webp",
    "ink-frame.webp", "ink-side.webp", "ink-box.webp",
    "ink-prule1-0.webp", "ink-prule1-1.webp", "ink-prule2-0.webp",
    "ink-brule1-0.webp", "ink-brule1-1.webp", "ink-brule2-0.webp",
)

# 大きな英字の縁を荒らす SVG フィルタ（style.css が id で参照する、Issue #53）。
# (id, 変位量, ノイズの周波数, seed, ぼかし, 不透明度の傾き, 切片)
INK_FILTERS = (
    ("ink-title", 0.75, 0.80, 7, 0.28, 1.35, -0.08),
    ("ink-lead", 0.75, 0.80, 23, 0.28, 1.35, -0.08),
    ("ink-section", 0.45, 0.80, 23, 0.22, 1.25, -0.06),
)


def ink_defs():
    filters = "".join(
        # 領域は広めに取る: 書体によっては字が箱より右下へはみ出し、領域の外は消える
        f'<filter id="{i}" x="-10%" y="-30%" width="120%" height="160%" color-interpolation-filters="sRGB">'
        f'<feTurbulence type="fractalNoise" baseFrequency="{freq:.2f}" numOctaves="2" seed="{seed}" result="n"/>'
        f'<feDisplacementMap in="SourceGraphic" in2="n" scale="{scale}" xChannelSelector="R" yChannelSelector="G"/>'
        f'<feGaussianBlur stdDeviation="{blur}"/>'
        f'<feComponentTransfer><feFuncA type="linear" slope="{slope}" intercept="{icept}"/></feComponentTransfer>'
        "</filter>"
        for i, scale, freq, seed, blur, slope, icept in INK_FILTERS)
    return f'<svg class="ink-defs" width="0" height="0" aria-hidden="true" focusable="false">{filters}</svg>'


# 場面イラスト（人物は描かない）。説明は手紙の基準の言葉で書き、バークシャーが買った会社の名は
# 書かない（README の「このサイトの目的」）。表示は読み込みごとのランダム（最小限の JS）。
SCENES = [
    {
        "src": "assets/scene-moat.webp",
        "alt": "広い堀に囲まれた丘の上の城を描いた、黒インクのペン画",
        "title": "The Castle and the Moat",
        "note": (
            "手紙は、他社がまねしにくく長続きする強みを、堀に守られた「経済的な城」にたとえる"
            "（手紙 1993年・1995年）。"
        ),
    },
    {
        "src": "assets/scene-mill.webp",
        "alt": "止まった織機が並ぶ繊維工場の内部を描いた、黒インクのペン画",
        "title": "The Silent Looms",
        "note": (
            "手紙は、経営の手腕より先に、事業そのものがもうかる仕組みかどうかを見るとする。"
        ),
    },
    {
        "src": "assets/scene-shoes.webp",
        "alt": "完成した靴が棚に並ぶ倉庫を描いた、黒インクのペン画",
        "title": "The Shoe Stockroom",
        "note": (
            "手紙は、他社と差のつかない事業や、土台が崩れている産業は、安くても避けるとする。"
        ),
    },
    {
        "src": "assets/scene-rail.webp",
        "alt": "平原を走る長い貨物列車を描いた、黒インクのペン画",
        "title": "The Railroad Across the Plains",
        "note": (
            "手紙は、変化が少なく、何年も先の利益の姿を見通しやすい事業を選ぶとする。"
        ),
    },
    {
        "src": "assets/scene-candy.webp",
        "alt": "菓子の陳列ケースと、その上の棚のキャンディ瓶を描いた、黒インクのペン画",
        "title": "The Candy Shelves",
        "note": (
            "手紙は、客を大きく失わずに値上げできる力を重くみる。"
        ),
    },
    {
        "src": "assets/scene-market.webp",
        "alt": "市場の店先で風に揺れる扉を描いた、黒インクのペン画",
        "title": "Mr. Market's Door",
        "note": (
            "株価は「ミスター・マーケット」の気分しだいで揺れ動く。手紙は「彼はあなたの役に立つためにいるのであって、"
            "指図するためではない」と書く（手紙 1987年）。"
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


def fmt_points(v):
    """リターンどうしの差。単位はポイント（見出し側に書く）。"""
    v = to_float(v)
    return "—" if v is None else f"{v * 100:+,.1f}"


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


def clearance_script():
    """双子の高さをバーの実高さに一致させる外部スクリプト（Issue #32）。"""
    return '<script src="clearance.js"></script>'


def page_head(title, root=""):
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f'<link rel="stylesheet" href="{root}style.css">\n</head>\n<body>\n'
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


# 紙面の検証は「直した計算」（docs/recalc-method.md、Issue #69）。買収で受け取ったお金の扱いごとの段階。
CASES = (("4_by_reason", "現金で持つ"), ("4s_proceeds_to_index", "指数を買う"))
WINDOWS = ("5", "10")


def cohort_rows():
    """検証の開始年ごとの行。キーは (段階, 開始年, 保有年数)。"""
    return {(r["stage"], int(r["cohort_year"]), r["window_years"]): r
            for r in load_csv("recalc_us_cohorts.csv") if r["stage"] in dict(CASES)}


def summary_rows():
    """検証の集計。キーは (段階, 保有年数)。主結果の (i) 版だけ。"""
    return {(r["stage"], r["window_years"]): r
            for r in load_csv("recalc_us_summary.csv") if r["version"] == "i" and r["stage"] in dict(CASES)}


FOUR_CONDITIONS = """<h3>4つの条件</h3>
    <ul>
      <li><b>よく稼ぐ</b>: 株主のお金に対する利益の割合（ROE）が上位4分の1</li>
      <li><b>借金が少ない</b>: 株主のお金に比べた借金が、少ないほうの半分（銀行や保険などには当てはめない）</li>
      <li><b>赤字がなく安定</b>: 直近5年（最低3年）に赤字がなく、利益の上下が小さいほうの半分</li>
      <li><b>割高でない</b>: 株価が利益の何倍か（PER）が、低いほうの半分</li>
    </ul>"""


def verdict_box(summary):
    """米国株の検証欄（Issue #54・#60・#70・#69）。事実だけを書き、数字は CSV のまま。

    合否・無作為との順位・計算を直した経緯は docs にだけ置く。
    """
    got = [summary[stage, w] for w in WINDOWS for stage, _ in CASES]
    # 見出し下の文は結果の言い切りなので、データが変われば書き直す
    if any(2 * int(r["n_wins"]) > int(r["n_valid"]) for r in got):
        raise ValueError("指数を上回った回が半分を超えた。検証欄の文を書き直すこと")
    first = [r for (stage, _, w), r in cohort_rows().items() if stage == CASES[0][0] and w == "5"]
    sizes = [int(r["n_b_pass"]) for r in first]
    years = sorted(int(r["cohort_year"]) for r in first)

    def row(window, stage, label):
        r = summary[stage, window]
        gap = float(r["median_excess"]) * 100
        head = (f'<th scope="rowgroup" rowspan="{len(CASES)}">{window}年持つ</th>'
                if stage == CASES[0][0] else "")
        return (f'<tr>{head}<td class="case">{label}</td><td class="num">{r["n_valid"]}回中{r["n_wins"]}回</td>'
                f'<td class="num">{abs(gap):,.1f}ポイント{"上" if gap > 0 else "下"}</td></tr>')

    body = "".join(row(w, stage, label) for w in WINDOWS for stage, label in CASES)
    return f"""
<section class="verdict" aria-label="米国株の検証">
  <h2>条件で選んだ株は、指数に勝てた？<span class="verdict-sub">米国株の過去で調べた</span></h2>
  <div class="verdict-result">
    <p class="verdict-lead">指数を上回った回は、どの場合も半分以下だった。</p>
    <table>
      <thead><tr><th scope="col">持った<br>期間</th><th scope="col" class="case">買収で受け<br>取ったお金</th><th scope="col" class="num">指数に<br>勝った回数</th><th scope="col" class="num">指数との差<span class="verdict-note">（中央値）</span></th></tr></thead>
      <tbody>{body}</tbody>
    </table>
    <p>指数とは、米国の代表的な500社をまとめて買った場合（S&amp;P500）。差は、持っていた期間全体の増減率の差。</p>
  </div>
  <div class="verdict-how">
    <h3>調べ方</h3>
    <ol>
      <li>{years[0]}〜{years[-1]}年の毎年4月末に、米国の大きな会社（総資産20億ドル以上）から、4条件に当てはまる会社を全部選ぶ（年により{min(sizes)}〜{max(sizes)}社）</li>
      <li>同じ金額ずつ買い、5年か10年持つ。倒産した会社は0円にする</li>
      <li>途中で買収された会社の代金は、現金のまま持つ場合と、指数を買う場合の2通りで計算する</li>
      <li>同じ日に指数を買った場合と、増え方を比べる（配当込み）。買い始めた年ごとに1回と数える</li>
    </ol>
    {FOUR_CONDITIONS}
  </div>
</section>"""


def year_table(summary):
    """投資開始年ごとの勝ち負け（Issue #59・#69）。1行は1つの保有年数と買った年。

    値は期間累計のリターン（%）。勝ち負けは CSV の win 列で、開始年の数と
    勝った数が検証欄の集計と合わなければビルドを止める。
    """
    rows = cohort_rows()
    years = sorted({y for _, y, _ in rows})
    done = {w: [y for y in years if rows[CASES[0][0], y, w]["status"] == "ok"] for w in WINDOWS}
    for stage, _ in CASES:
        for w in WINDOWS:
            got = [rows[stage, y, w] for y in years if rows[stage, y, w]["status"] == "ok"]
            r = summary[stage, w]
            if (len(got), sum(x["win"] == "1" for x in got)) != (int(r["n_valid"]), int(r["n_wins"])):
                raise ValueError(f"{w}年保有の開始年ごとの結果が検証欄の集計と合わない")

    def percent(v):
        return f'<td class="num">{float(v) * 100:+,.1f}</td>'

    def cells(r):
        win = r["win"] == "1"
        return percent(r["port_return"]) + f'<td class="{"won" if win else "lost"}">{"勝ち" if win else "負け"}</td>'

    case_head = "".join(f'<th class="group" colspan="2">{label}</th>' for _, label in CASES)
    sub_head = '<th class="num">4条件</th><th>勝敗</th>' * len(CASES)

    def one(w):
        body = "".join(
            f'<tr><th scope="row">{y}</th>{percent(rows[CASES[0][0], y, w]["a_return"])}'
            + "".join(cells(rows[stage, y, w]) for stage, _ in CASES) + "</tr>" for y in done[w])
        return f"""
    <table>
      <caption>{w}年持つ</caption>
      <thead>
        <tr><th rowspan="2">買った年</th><th rowspan="2" class="num">指数</th>{case_head}</tr>
        <tr>{sub_head}</tr>
      </thead>
      <tbody>{body}</tbody>
    </table>"""

    ten = done["10"]
    return f"""
  <section class="years" aria-labelledby="years-title">
    <h2 id="years-title">買い始めた年ごとの勝ち負け</h2>{one("5")}{one("10")}
    <ul>
      <li>指数（S&amp;P500）と4条件の会社の、持っていた期間全体の増減率（%、配当込み）</li>
      <li>「現金で持つ」「指数を買う」は、買収で受け取ったお金の扱い</li>
      <li>10年持つは、10年たった{ten[0]}〜{ten[-1]}年</li>
    </ul>
  </section>"""


def jp_cohorts():
    return load_csv("japan_backtest_cohorts.csv")


def jp_verdict_box(cohorts, meta):
    """日本株の検証欄（Issue #54）。米国と同じ部品。回数が少ないので勝ち負けの回数と差の中央値だけを言う。"""
    done = [r for r in cohorts if r["complete"] == "True" and int(r["evaluated"]) > 0]
    n, wins = len(done), sum(r["win"] == "True" for r in done)
    if n >= JP_MIN_ROUNDS:
        raise ValueError(f"日本の検証が{JP_MIN_ROUNDS}回に届いた。判定の文を見直すこと")
    gap = statistics.median(float(r["excess"]) for r in done) * 100
    sizes = [int(r["selected"]) for r in done]
    first, last = done[0]["cohort"], done[-1]["cohort"]
    population = [int(r["population"]) for r in done]
    return f"""
<section class="verdict" aria-label="日本株の過去検証">
  <h2>条件で選んだ株は、指数に勝てた？<span class="verdict-sub">日本株の過去で調べた</span></h2>
  <div class="verdict-result">
    <p class="verdict-lead">指数を上回った回は、{n}回中{wins}回だった。</p>
    <table>
      <thead><tr><th scope="col">持った<br>期間</th><th scope="col" class="num">指数に<br>勝った回数</th><th scope="col" class="num">指数との差<span class="verdict-note">（中央値）</span></th></tr></thead>
      <tbody><tr><th scope="row">5年持つ</th><td class="num">{n}回中{wins}回</td><td class="num">{abs(gap):,.1f}ポイント{"上" if gap > 0 else "下"}</td></tr></tbody>
    </table>
    <p>指数とは、日本の株をまとめて買った場合（配当込みの TOPIX）。差は、5年間の増減率の差。</p>
    <p>回数が{JP_MIN_ROUNDS}回に届かないので、「上回った」「傾向なし」の判定はしない。</p>
  </div>
  <div class="verdict-how">
    <h3>調べ方</h3>
    <ol>
      <li>{first}〜{last}年の毎年3月31日に、その日までに出ていた有価証券報告書だけを使い、日本の大きな会社（総資産3,000億円以上、{min(population)}〜{max(population)}社）から、4条件に当てはまる会社を全部選ぶ（年により{min(sizes)}〜{max(sizes)}社）。借金の額が報告書から取れない会社は、当てはまらない扱い</li>
      <li>同じ金額ずつ買い、5年持つ</li>
      <li>途中で買収された会社は、買収の代金と配当で計算する。3月31日より前に上場を終えていた会社は、買えないので除く</li>
      <li>同じ日に指数を買った場合と、増え方を比べる。買い始めた年ごとに1回と数える</li>
    </ol>
    {FOUR_CONDITIONS}
  </div>
</section>"""


def jp_year_table(cohorts, today):
    """日本株の、選んだ年ごとの勝ち負け。5年がたっていない年は「未評価」の行にして、毎年1行ずつ増やす。"""
    by_year = {int(r["cohort"]): r for r in cohorts}
    years = range(min(by_year), today.year + 1)

    def row(y):
        r = by_year.get(y)
        if r is None or r["complete"] != "True" or int(r["evaluated"]) == 0:
            return (f'<tr><th scope="row">{y}</th><td class="num">—</td><td class="num">—</td><td class="num">—</td>'
                    f'<td class="num">—</td><td class="unrated">未評価</td></tr>')
        win = r["win"] == "True"
        return (f'<tr><th scope="row">{y}</th><td class="num">{r["evaluated"]}</td>'
                f'<td class="num">{float(r["portfolio"]) * 100:+,.1f}</td><td class="num">{float(r["index"]) * 100:+,.1f}</td>'
                f'<td class="num">{float(r["excess"]) * 100:+,.1f}</td>'
                f'<td class="{"won" if win else "lost"}">{"勝ち" if win else "負け"}</td></tr>')

    notes = ["指数（配当込みの TOPIX）と、4条件の会社の、5年間の増減率（%）", "社数は、成績を出せた会社の数"]
    for r in cohorts:
        k = int(r["selected"]) - int(r["evaluated"])
        if k:
            notes.append(f"{r['cohort']}年は、選んだ{r['selected']}社のうち{k}社を除いた"
                         "（5年後の決算がまだ出ていない会社と、3月31日より前に上場を終えていた会社）")
    not_yet = [y for y in years if y not in by_year]
    if not_yet:
        notes.append(f"{not_yet[0]}年以降は、5年がたっていないので評価していない（{not_yet[0] + 5}年から1年に1行ずつ増える）")
    return f"""
  <section class="years years-jp" aria-labelledby="jp-years-title">
    <h2 id="jp-years-title">選んだ年ごとの勝ち負け</h2>
    <table>
      <caption>5年持つ</caption>
      <thead><tr><th class="left">選んだ年<br>3月末</th><th class="num">社数</th><th class="num">4条件<br>5年の成績</th><th class="num">指数<br>5年の成績</th><th class="num">差<br>ポイント</th><th class="res">勝敗</th></tr></thead>
      <tbody>{"".join(row(y) for y in years)}</tbody>
    </table>
    <ul>{"".join(f"<li>{n}</li>" for n in notes)}</ul>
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


def market_block(summary, picks, checked):
    """市場ごとの面。タブは1組で、JS が無ければ2面を縦に並べて全部出す（Issue #73）。"""
    return f"""
  <div class="markets" id="markets">
  <nav class="market-tabs" aria-label="市場" hidden><a href="#us"><span class="tab-en">United States</span><span class="tab-ja">米国株</span></a><a href="#japan"><span class="tab-en">Japan</span><span class="tab-ja">日本株</span></a></nav>
  <section class="market" id="us">
  <h2 class="market-name">United States — 米国株</h2>
{verdict_box(summary)}
{year_table(summary)}
{site_picks.us_section(picks)}
  </section>
  <section class="market" id="japan">
  <h2 class="market-name">Japan — 日本株</h2>
{jp_verdict_box(picks["bt_cohorts"], picks["bt_meta"])}
{jp_year_table(picks["bt_cohorts"], checked)}
{site_picks.jp_section(picks)}
  </section>
  </div>
  <dialog id="company-dialog" aria-labelledby="company-title">
    <form method="dialog"><button class="dialog-close">閉じる</button></form>
    <div class="dialog-body"></div>
  </dialog>"""


def detail_page(title, market, body):
    """会社ごとのページ。第一面からは本文（article）だけを読み込んで重ねて出す。"""
    return f"""{page_head(f"{title} — The Omaha Iwaku", "../")}
<div class="sheet">
<header><div class="top-strip"><span>The Omaha Iwaku</span><span><a href="../#{market}">第一面へ</a></span></div></header>
<main>
{body}
</main>
{guidance_clear()}
</div>
{guidance_bar()}
<script src="../clearance.js"></script>
</body>
</html>
"""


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
}})();
</script>"""


# 研究側の名前が硬いものだけ、読者向けの言い方にする（data/criteria.csv は変えない）
PLAIN_NAME_JA = {
    "C04": "他社がまねしにくい強み（経済的な堀）",
    "C05": "値上げできる力（価格決定力）",
    "C08": "少ないお金で伸びるか、つぎ込んだお金がよく稼ぐ成長",
    "C09": "会計上の利益より、持ち主が引き出せる現金で会社の値打ちを測る",
    "C14": "利益を会社に残すのは、残した額以上の価値を生むときだけ",
    "C15": "自社株買いは、会社の値打ちより安いときだけ",
    "C18": "会社の値打ちより余裕をもって安く買う",
    "C20": "取り返せない損を出さない",
}


# 4条件のどれに使ったか（事前登録 §4 の対応）
CONDITION_OF = {
    "C06": "「赤字がなく安定」",
    "C07": "「よく稼ぐ」「借金が少ない」",
    "C17": "「借金が少ない」",
    "C18": "「割高でない」",
}


def name_ja(c):
    return PLAIN_NAME_JA.get(c["id"], c["name_ja"])


def criterion_entry(c, by):
    """基準1件。閉じた状態で名前・手紙の年・検証のどの条件にしたかが読める。"""
    tag = ""
    if c["metric_link"]:
        tag = f' <span class="metric-tag">検証の条件{CONDITION_OF[c["id"]]}</span>'
    years = basis_years(by, c["id"])
    years_html = f' <span class="letter-years">{years}</span>' if years else ""
    return (
        f'<details class="quote-group" data-id="{esc(c["id"])}">'
        f'<summary>{esc(name_ja(c))}'
        f'<span class="sub">{esc(c["name_en"])}{years_html}{tag}</span>'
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


def build_index(criteria, quotes, summary, picks, checked, updated):
    by = quotes_by_criterion(quotes)
    quote_blocks = quote_index(criteria, by)
    return f"""{page_head("The Omaha Iwaku — A Research Paper Built from the Letters")}
<div class="sheet">
{masthead(checked)}
<main>
  <div class="lead-split">
  <div class="lead-text">
  <h2 class="lead-headline">The Criteria Are in the Letters, Not in the Noise</h2>
  <p class="standfirst">米国の投資家ウォーレン・バフェットが、自ら率いる会社バークシャー・ハサウェイ（本社はオマハ）の株主に書いてきた手紙を読み解く</p>
    <ul>
      <li>手紙から、投資の基準を{len(criteria)}件取り出した（下の一覧。英語の原文つき）</li>
      <li>その一部を4つの数値の条件にして、その条件で米国株と日本株を買っていたらどうなったかを調べた</li>
      <li>同じ条件に今当てはまる米国と日本の会社を載せる</li>
    </ul>
  </div>
{scene_figure()}
  </div>
{market_block(summary, picks, checked)}
  <div class="fold" aria-hidden="true"></div>
  <div class="section-head">
    <h2 class="section-title">The Criteria — From the Letters Themselves</h2>
    <ul class="section-sub">
      <li>株主への手紙から本紙が整理した{len(criteria)}の基準。名前を選ぶと手紙の原文（英語）が出る</li>
      <li>年は、その基準に触れた手紙の年。「1978–2023」は最初と最後の年</li>
      <li>「検証の条件」の印は、上の4条件にした基準</li>
    </ul>
  </div>
  {quote_blocks}
</main>
{site_foot(updated)}
{guidance_clear()}
</div>
{guidance_bar()}
{clearance_script()}
<script src="markets.js"></script>
{index_script()}
{ink_defs()}
</body>
</html>
"""


# 版を付ける参照（Issue #63・#74）。HTML 側は、引用符で囲まれた参照すべて（属性の値と、
# 挿絵を差し替えるインライン JS の SCENES の src）を拾う。
HTML_REF = re.compile(r'"(style\.css|counter\.js|clearance\.js|markets\.js|assets/[^"?]+)"')
CSS_REF = re.compile(r'url\("(assets/[^"?]+)"\)')

# 存在しないパスへの応答。Cloudflare Pages は出力直下に 404.html が無いと index.html を
# 200 で返し、それが CSS や画像の URL のままキャッシュされる（Issue #74）。
# どの階層の URL でも返るので、外部ファイルを参照せず、リンクは絶対パスにする。
NOT_FOUND_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page Not Found — The Omaha Iwaku</title>
<style>body{font-family:serif;text-align:center;margin:20vh 1rem}</style>
</head>
<body>
<h1>Page Not Found</h1>
<p>このページはありません。<a href="/">第一面へ</a></p>
</body>
</html>
"""


def versioned(ref, data):
    """内容のハッシュをファイル名に入れた名前（style.css → style.<8桁>.css）。"""
    stem, ext = os.path.splitext(ref)
    return f"{stem}.{hashlib.sha256(data).hexdigest()[:8]}{ext}"


def remove_old_static(out):
    """以前のビルドが出力した静的ファイル（版なし・版つき）を消す。他のファイルは触らない。"""
    for name in ("style.css", "counter.js", "clearance.js", "markets.js", *(f"assets/{n}" for n in ASSET_NAMES)):
        stem, ext = os.path.splitext(name)
        pattern = re.compile(re.escape(os.path.basename(stem)) + r"(\.[0-9a-f]{8})?" + re.escape(ext))
        folder = os.path.join(out, os.path.dirname(name))
        for found in os.listdir(folder):
            if pattern.fullmatch(found):
                os.remove(os.path.join(folder, found))


def write_static(out):
    """静的ファイルを出力し、{参照名: 版つきの名前} を返す。

    CSS は中の画像の参照を版つきに書き換えてから自身のハッシュを取る。
    画像だけが変わっても CSS の名前が変わる。
    """
    refs = {}
    remove_old_static(out)

    def emit(name, data):
        refs[name] = versioned(name, data)
        with open(os.path.join(out, refs[name]), "wb") as f:
            f.write(data)

    def source(name):
        with open(os.path.join(SITE_SRC, name), "rb") as f:
            return f.read()

    for name in ASSET_NAMES:
        emit(f"assets/{name}", source(f"assets/{name}"))
    for name in ("counter.js", "clearance.js", "markets.js"):
        emit(name, source(name))
    css = source("style.css").decode("utf-8")
    emit("style.css", CSS_REF.sub(lambda m: f'url("{refs[m[1]]}")', css).encode("utf-8"))
    shutil.copyfile(os.path.join(SITE_SRC, "_redirects"), os.path.join(out, "_redirects"))
    with open(os.path.join(out, "404.html"), "w", encoding="utf-8") as f:
        f.write(NOT_FOUND_PAGE)
    return refs


def version_refs(page, refs):
    return HTML_REF.sub(lambda m: f'"{refs[m[1]]}"', page)


def main(argv=None):
    ap = argparse.ArgumentParser(description="静的サイトを生成する")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"), help="出力先ディレクトリ")
    ap.add_argument("--checked-date", type=datetime.date.fromisoformat, default=None,
                    help="題字の日付（最終チェック日）YYYY-MM-DD（省略時は data/site_dates.json）")
    ap.add_argument("--updated-date", type=datetime.date.fromisoformat, default=None,
                    help="末尾の最終更新日 YYYY-MM-DD（省略時は data/site_dates.json）")
    args = ap.parse_args(argv)
    checked, updated = site_dates(args.checked_date, args.updated_date)
    picks = site_picks.load(DATA)

    out = args.out
    os.makedirs(os.path.join(out, "assets"), exist_ok=True)
    # 以前のビルドが残した銘柄ページは配信しない
    for stale in ("stocks", "company"):
        shutil.rmtree(os.path.join(out, stale), ignore_errors=True)
    refs = write_static(out)

    page = build_index(load_csv("criteria.csv"), load_csv("quotes.csv"),
                       summary_rows(), picks, checked, updated)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(version_refs(page, refs))

    os.makedirs(os.path.join(out, "company"))
    for path, market, title, body in site_picks.details(picks):
        text = detail_page(title, market, body)
        for name in ("style.css", "clearance.js"):
            text = text.replace(f'"../{name}"', f'"../{refs[name]}"')
        with open(os.path.join(out, path), "w", encoding="utf-8") as f:
            f.write(text)

    total = 0
    for dirpath, _dirs, files in os.walk(out):
        if os.path.basename(dirpath) == "company":
            sizes = [os.path.getsize(os.path.join(dirpath, n)) for n in files]
            total += sum(sizes)
            print(f"company/: {len(sizes)} files, {sum(sizes)} bytes (max {max(sizes)})")
            continue
        for name in sorted(files):
            p = os.path.join(dirpath, name)
            size = os.path.getsize(p)
            total += size
            print(f"{os.path.relpath(p, out)}: {size} bytes")
    print(f"total: {total} bytes -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
