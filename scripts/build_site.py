"""data/*.csv から「オマハ曰く / The Omaha Iwaku」の第一面（静的サイト）を生成する。

載せるのは、手紙から取った基準、その条件で株を買っていたらどうなったか、（今後）今日当てはまる株。
バークシャーが実際に買った銘柄は紙面に書かない（README の「このサイトの目的」、Issue #60）。
組版と言葉の決まりは docs/site.md、デザインの根拠は docs/design-references.md。

使い方: uv run python3 scripts/build_site.py [--out DIR]
標準ライブラリのみ。数値の正本は data/ の CSV で、ここでは表示のために整形するだけである。
"""
import argparse
import calendar
import csv
import datetime
import html
import json
import math
import os
import shutil
import statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SITE_SRC = os.path.join(ROOT, "site")

# 免責は法的なニュアンスを保つため日本語のまま維持する。
GUIDANCE = (
    "本紙は情報提供・教育を目的とした調査レポートであり、投資助言ではありません。"
    "個別銘柄の売買を勧めるものではありません。掲載している検証は過去のデータによるもので、将来を示すものではありません。"
)

COUNTER_ID = "omaha-iwaku-c61dd68b"  # Nostalgic Counter の ID（site/counter.js と一致させる）
JST = datetime.timezone(datetime.timedelta(hours=9))


def jst_build_date():
    """題字の日付と版表記に使うビルド日（日本時間）。"""
    return datetime.datetime.now(JST).date()


def site_foot(build_date):
    """ページ最下部の1行: 左=訪問カウンタ（JS が値を得られたときだけ表示）、右=バージョン。"""
    return (
        '<div class="site-foot">\n'
        '  <span id="visit-counter" hidden>閲覧 <span id="visit-count"></span> 回</span>\n'
        f'  <span class="build-version">最終更新 {build_date.isoformat()}</span>\n'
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


def page_head(title):
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f'<link rel="stylesheet" href="style.css">\n</head>\n<body>\n'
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


# CSV の判定値は研究側の用語なので、読者向けの言葉に置き換える（docs/site.md の用語表）
VERDICT_JA = {"通る": "合格", "通らない": "不合格"}


MARK = {"1": "○", "0": "×"}


def cohort_rows():
    """事前登録の判定に使った (i) 版の行。"""
    return [r for r in load_csv("prereg_simulation_cohorts.csv") if r["version"] == "i"]


def included(rows):
    return {r["item"]: r for r in rows if r["scope"] == "included"}


def checked_verdict(verdict_rows):
    """要約の文は現在の結果（5年は不合格、10年は勝った回数が下限ちょうどで合格）に
    合わせて書いてある。結果が変わったら文を書き直すまでビルドを止める。"""
    inc = included(verdict_rows)
    w5, w10 = inc["window5"], inc["window10"]
    # 銘柄コードの選び方を直した再計算（docs/simulation-results.md）
    alt = included(load_csv("prereg_simulation_verdict_listed_equity.csv"))
    if ((w5["state"], w10["state"]) != ("通らない", "通る")
            or 3 * int(w10["n_wins"]) != 2 * int(w10["n_valid"])
            or (alt["window5"]["state"], alt["window10"]["state"]) != ("通らない", "通る")):
        raise ValueError("検証の結果が変わった。verdict_box の要約を書き直すこと")
    return w5, w10, alt


def verdict_box(verdict_rows):
    """米国株の検証欄（Issue #54・#60）。数字と判定は CSV のまま。"""
    w5, w10, _alt = checked_verdict(verdict_rows)
    sizes = [int(r["n_portfolio"]) for r in cohort_rows() if r["window_years"] == "5"]

    def row(label, cell):
        return f'<tr><th scope="row">{label}</th>' + "".join(cell(r) for r in (w5, w10)) + "</tr>"

    def wins(r):
        n, w = int(r["n_valid"]), int(r["n_wins"])
        return (f'<td class="num">{n}回中{w}回（{w / n * 100:.0f}%） '
                f'{MARK[r["cond_win_rate"]]}</td>')

    def median(r):
        return f'<td class="num">{fmt_points(r["median_excess"])} {MARK[r["cond_median_positive"]]}</td>'

    def rank(r):
        # median_T / 2000 が分位（事前登録 §6）。上位何%かに直す
        return (f'<td class="num">上位{100 - float(r["median_T"]) / 20:.0f}% '
                f'{MARK[r["cond_quantile"]]}</td>')

    rows = (
        row("指数（S&amp;P500 配当込み）に勝った回数<span class=\"verdict-note\">合格ライン: 3分の2以上</span>", wins)
        + row("指数との差の中央値（ポイント）<span class=\"verdict-note\">中央値は、値の順に並べた真ん中の値。合格ライン: プラス</span>", median)
        + row("無作為に選んだ場合との順位<span class=\"verdict-note\">合格ライン: 上位25%以内</span>", rank)
        + row("判定<span class=\"verdict-note\">3つとも○なら合格</span>",
              lambda r: f'<td class="verdict-word">{VERDICT_JA[r["state"]]}</td>')
    )
    return f"""
<section class="verdict" aria-label="米国株の検証">
  <h2>4条件に合う米国の大企業を、毎年まとめて買っていたら<span class="verdict-sub">2011〜2021年の毎年4月末に、条件に合った{min(sizes)}〜{max(sizes)}社を同じ金額ずつ購入した場合</span></h2>
  <ul class="verdict-summary">
    <li>3つの合格ラインで判定すると、5年持つと不合格</li>
    <li>10年持つと合格。ただし勝ちが1回少なければ不合格で、安定した結果とは言えない</li>
  </ul>
  <p class="verdict-warning">日本株の検証ではありません。将来を保証しません。</p>
  <div class="table-wrap"><table>
    <thead><tr><th>判定の内訳</th><th class="num">5年持つ</th><th class="num">10年持つ</th></tr></thead>
    <tbody>{rows}</tbody>
  </table></div>
  <h3>4つの条件</h3>
  <ol>
    <li><b>ROEが高い</b>: 対象の会社の上位4分の1。ROEは、純資産（株主の持ち分）に対する1年の利益の割合</li>
    <li><b>借入が少ない</b>: 借入÷純資産が中央値以下。銀行・保険などの金融業には当てはめない</li>
    <li><b>利益が安定</b>: 直近5年（最低3年）に赤字がなく、利益のぶれが中央値以下</li>
    <li><b>PERが低め</b>: 中央値以下。PERは、株価が1株の利益の何倍か</li>
  </ol>
  <p>対象は米国の大企業（総資産20億ドル以上）。手紙は数値の線を示していないので、線引きは本紙が決めた。</p>
  <h3>買い方と比べ方</h3>
  <ol>
    <li>毎年4月末までに公表された決算で、4条件に合う会社を選ぶ</li>
    <li>翌営業日に、同じ金額ずつ買う</li>
    <li>入れ替えずに5年または10年持つ。途中で株価の記録が終わった会社は、最後の値段で現金にする</li>
    <li>同じ日に指数を買った場合と比べる。配当は含み、税と手数料は考えない</li>
  </ol>
  <p>1年分の買い始めを1回と数える。5年は2011〜2021年に買い始めた{w5['n_valid']}回、10年は2011〜2016年の{w10['n_valid']}回。</p>
</section>"""


def verdict_notes(verdict_rows):
    """検証欄の合格ラインの補足と注意（Issue #60。2列の下に全幅で置く）。"""
    _w5, w10, alt = checked_verdict(verdict_rows)
    rows = cohort_rows()
    missing = {
        window: statistics.median(
            float(r["unjudged_rate"]) for r in rows
            if r["window_years"] == window and r["status"] == "ok") * 100
        for window in ("5", "10")
    }
    a5, a10 = alt["window5"], alt["window10"]
    return f"""
<section class="verdict-notes" aria-label="米国株の検証の注意">
  <h3>この検証を読むときの注意</h3>
  <ul>
    <li>回数が少なく、持った期間も重なっている。検定はしておらず、統計的な有意性は確認していない（偶然かもしれない）</li>
    <li>株価が手に入らない会社は外した。外した割合は下の表</li>
    <li>上場廃止になった会社などが抜けるため、成績が実際より良く見えている可能性がある（生存者バイアス）。結論が変わる可能性がある</li>
  </ul>
  <ul>
    <li>合格ラインと手順は結果を見る前に決め、見てから変えていない</li>
    <li>「無作為に選んだ場合との順位」は、同じ社数を無作為に選ぶ試行1,000回の中での位置（買い始めた年ごとの順位の中央値）</li>
    <li>後で株価の取り方（銘柄コードの選び方）を直して計算し直すと、5年の勝ちは{a5['n_valid']}回中{a5['n_wins']}回、10年は{a10['n_valid']}回中{a10['n_wins']}回。判定は同じ。合格ラインの表は、最初に決めた方法の数字</li>
  </ul>
  <table>
    <thead><tr><th>PER以外の3条件に合ったのに、株価がなく外した会社の割合（買い始めた年ごとの割合の中央値）</th><th class="num">割合</th></tr></thead>
    <tbody><tr><td>2011〜2021年に買い始めた{len([r for r in rows if r['window_years'] == '5'])}回</td><td class="num">{missing['5']:.1f}%</td></tr>
    <tr><td>2011〜2016年に買い始めた{w10['n_valid']}回</td><td class="num">{missing['10']:.1f}%</td></tr></tbody>
  </table>
</section>"""


def year_table(verdict_rows):
    """投資開始年ごとの勝ち負け（Issue #59）。事前登録の判定に使った (i) 版。

    値は期間累計のリターン（%）。勝ち負けは CSV の win 列で、開始年の数と
    勝った数が検証欄の集計と合わなければビルドを止める。
    """
    rows = {(int(r["cohort_year"]), r["window_years"]): r for r in cohort_rows()}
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
    <h2 id="years-title">買い始めた年ごとの勝ち負け</h2>
    <p>4条件の会社と指数（S&amp;P500 配当込み）の、持っていた期間全体の、配当を含む増減率（%）</p>
    <table>
      <thead>
        <tr><th rowspan="2">買った年</th><th class="group" colspan="3">5年持つ</th><th class="group" colspan="3">10年持つ</th></tr>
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
    "C06": "「利益が安定」",
    "C07": "「ROEが高い」「借入が少ない」",
    "C17": "「借入が少ない」",
    "C18": "「PERが低め」",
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


def build_index(criteria, quotes, verdict_rows, today, build_date=None):
    build_date = build_date or jst_build_date()
    by = quotes_by_criterion(quotes)
    quote_blocks = quote_index(criteria, by)
    return f"""{page_head("The Omaha Iwaku — A Research Paper Built from the Letters")}
<div class="sheet">
{masthead(today)}
<main>
  <h2 class="lead-headline">The Criteria Are in the Letters, Not in the Noise</h2>
  <p class="standfirst">米国の投資家ウォーレン・バフェットが、自ら率いる会社バークシャー・ハサウェイ（本社はオマハ）の株主に書いてきた手紙を読み解く</p>
  <div class="lead-split">
{scene_figure()}
  <div class="lead-text">
    <ul>
      <li>手紙から、投資の基準を{len(criteria)}件取り出した（下の一覧。英語の原文つき）</li>
      <li>その一部を4つの数値の条件にして、その条件で米国株を買っていたらどうなったかを調べた</li>
    </ul>
  {verdict_box(verdict_rows)}
  </div>
{year_table(verdict_rows)}
{verdict_notes(verdict_rows)}
  </div>
  <div class="fold" aria-hidden="true"></div>
  <div class="section-head">
    <h2 class="section-title">The Criteria — From the Letters Themselves</h2>
    <ul class="section-sub">
      <li>株主への手紙から本紙が整理した{len(criteria)}の基準。名前を選ぶと手紙の原文（英語）が出る</li>
      <li>年は、その基準に触れた手紙の年。「1978–2023」のような表示は最初と最後の年で、毎年ではない</li>
      <li>「検証の条件」の印は、上の4条件にした基準。数値の線引きは本紙が決めた</li>
    </ul>
  </div>
  {quote_blocks}
</main>
{site_foot(build_date)}
{guidance_clear()}
</div>
{guidance_bar()}
{clearance_script()}
{index_script()}
{ink_defs()}
</body>
</html>
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description="静的サイトを生成する")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"), help="出力先ディレクトリ")
    ap.add_argument("--build-date", type=datetime.date.fromisoformat, default=None,
                    help="題字の日付と最終更新日 YYYY-MM-DD（省略時は日本時間の今日）")
    args = ap.parse_args(argv)
    # 題字の日付と最終更新日は同じ日（日本時間。--build-date で固定できる）
    today = args.build_date or jst_build_date()

    out = args.out
    os.makedirs(os.path.join(out, "assets"), exist_ok=True)
    # 以前のビルドが残した銘柄ページは配信しない
    shutil.rmtree(os.path.join(out, "stocks"), ignore_errors=True)
    for name in ("style.css", "counter.js", "clearance.js", "_redirects"):
        shutil.copyfile(os.path.join(SITE_SRC, name), os.path.join(out, name))
    for name in ASSET_NAMES:
        shutil.copyfile(
            os.path.join(SITE_SRC, "assets", name), os.path.join(out, "assets", name)
        )

    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(build_index(load_csv("criteria.csv"), load_csv("quotes.csv"),
                            load_csv("prereg_simulation_verdict.csv"), today, today))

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
    raise SystemExit(main())
