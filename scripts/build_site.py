"""data/*.csv から「オマハ曰く」の静的サイト（新聞紙面モックアップ）を生成する。

使い方: uv run python3 scripts/build_site.py [--out DIR]
標準ライブラリのみ。data/criteria.csv・data/quotes.csv・data/holdings.csv と
data/prereg_simulation_verdict.csv を読み、site/style.css と site/assets/ の
画像をコピーして、完全に静的なサイトを dist/（既定）へ書き出す。
生成物はファイルとして直接開いても、静的ホスティングに置いても動く。

デザインの根拠は docs/design-references.md、サイトの説明は docs/site.md。
数値の正本は data/ の CSV であり、ここでは表示のために整形するだけである。
レーダーチャートの残り2軸（PBR・純利益の観測年数）はモックアップ段階の
仮の選択であり、docs/site.md に理由とともに明記してある。
"""
import argparse
import csv
import datetime
import html
import math
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SITE_SRC = os.path.join(ROOT, "site")
DETAIL_TICKER = "IBM"  # サンプルの銘柄詳細ページにする買付銘柄

GUIDANCE = (
    "本紙は情報提供・教育目的の研究モックアップであり、投資助言ではありません。"
    "個別銘柄の売買を勧めるものではありません。掲載する指標は過去の買付時点の歴史的データです。"
)
WEEKDAYS_JA = ["月曜日", "火曜日", "水曜日", "木曜日", "金曜日", "土曜日", "日曜日"]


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
    v = to_float(v)
    return "—" if v is None else f"{v:,.{digits}f}"


def fmt_pct(v):
    v = to_float(v)
    return "—" if v is None else f"{v * 100:.1f}%"


def fmt_int(v):
    v = to_float(v)
    return "—" if v is None else f"{int(v)}"


def quotes_by_criterion(quotes):
    by = {}
    for q in quotes:
        by.setdefault(q["criterion_id"], []).append(q)
    for rows in by.values():
        rows.sort(key=lambda q: int(q["year"]))
    return by


def basis_years(by, criterion_id):
    years = sorted({int(q["year"]) for q in by.get(criterion_id, [])})
    return ", ".join(str(y) for y in years)


def quote_html(q):
    return (
        "<blockquote>"
        f"<p>&ldquo;{esc(q['quote'])}&rdquo;</p>"
        f"<footer>Berkshire Hathaway Letter {esc(q['year'])} — "
        f'<a href="{esc(q["source_url"])}">原文の出典</a></footer>'
        "</blockquote>"
    )


def guidance_bar():
    return f'<div class="guidance-bar" role="note">{esc(GUIDANCE)}</div>'


def page_head(title, prefix=""):
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f'<link rel="stylesheet" href="{prefix}style.css">\n</head>\n<body>\n'
    )


def masthead(today, prefix=""):
    date_ja = f"{today.year}年{today.month}月{today.day}日（{WEEKDAYS_JA[today.weekday()]}）"
    return f"""
<header>
  <div class="top-strip">
    <span>Shareholder Letters Research</span>
    <span>Mockup Edition</span>
    <span>Omaha — Letters Desk</span>
  </div>
  <div class="masthead">
    <h1>オマハ曰く</h1>
    <div class="masthead-en">The Omaha Iwaku</div>
  </div>
  <div class="date-strip">
    <span>{esc(date_ja)}</span>
    <span class="slogan">根拠は、手紙の言葉だけ</span>
    <span>触って確かめるモックアップ版</span>
  </div>
</header>"""


# ---------------------------------------------------------------- index

def criteria_table(criteria, by):
    kind_ja = {"qualitative": "質的", "quantitative": "数値"}
    rows = []
    for c in criteria:
        rows.append(
            "<tr>"
            f"<td>{esc(c['id'])}</td>"
            f"<td>{esc(c['name_ja'])}<span class=\"en\">{esc(c['name_en'])}</span></td>"
            f"<td>{esc(kind_ja.get(c['kind'], c['kind']))}</td>"
            f"<td>{esc(c['metric_link'].replace(';', ', ') or '—')}</td>"
            f"<td>{esc(basis_years(by, c['id']))}</td>"
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table>'
        "<caption>Table 1 — Criteria Ledger / 基準の台帳（正本: data/criteria.csv）</caption>"
        "<thead><tr><th>ID</th><th>基準</th><th>種別</th><th>対応する指標</th><th>根拠の年</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def holdings_table(holdings):
    rows = []
    for h in holdings:
        ticker = esc(h["ticker"])
        if h["ticker"] == DETAIL_TICKER:
            ticker = f'<a href="stocks/ibm.html">{ticker}（詳細ページ）</a>'
        rows.append(
            "<tr>"
            f"<td>{ticker}</td><td>{esc(h['name'])}</td>"
            f"<td>{esc(h['window_start'])} – {esc(h['window_end'])}</td>"
            f'<td class="num">{fmt_num(h["per"], 1)}</td>'
            f'<td class="num">{fmt_num(h["pbr"], 1)}</td>'
            f'<td class="num">{fmt_pct(h["roe"])}</td>'
            f'<td class="num">{fmt_num(h["debt_to_equity"])}</td>'
            f'<td class="num">{fmt_num(h["ni_cv"])}</td>'
            f'<td class="num">{fmt_int(h["loss_years"])}</td>'
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table>'
        "<caption>Table 2 — Acquisition-Time Metrics / バークシャーの過去の買付と取得時の指標"
        "（正本: data/holdings.csv）</caption>"
        "<thead><tr><th>ティッカー</th><th>銘柄</th><th>買付期間</th>"
        '<th class="num">PER</th><th class="num">PBR</th><th class="num">ROE</th>'
        '<th class="num">負債/資本</th><th class="num">利益の変動係数</th>'
        '<th class="num">赤字年数</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def verdict_box(verdict_rows):
    inc = {r["item"]: r for r in verdict_rows if r["scope"] == "included"}

    def row(window, label):
        r = inc[window]
        median = to_float(r["median_excess"])
        median_s = "—" if median is None else f"{median * 100:+.1f}%"
        return (
            f"<tr><td>{label}</td>"
            f"<td>{esc(r['n_valid'])}</td>"
            f"<td>{esc(r['n_wins'])}</td>"
            f'<td class="num">{median_s}</td>'
            f'<td class="verdict-word">{esc(r["state"])}</td></tr>'
        )

    # overall 行は state でなく label 列に全体ラベル（混在）が入る
    overall = esc(inc["overall"]["label"] or inc["overall"]["state"])
    return f"""
<section class="verdict" aria-label="シミュレーションの判定">
  <h2>シミュレーション判定 — 全体は「{overall}」</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>窓</th><th>有効コホート数</th><th>勝ち</th><th class="num">超過成績の中央値</th><th>判定</th></tr></thead>
    <tbody>{row("window5", "5年")}{row("window10", "10年")}</tbody>
  </table></div>
  <p>全体ラベルは「{overall}」。5年は「通らない」、10年は「通る」であり、都合のよい側だけは掲げない。
  有意性は主張しない（コホートは重なり、独立ではない。p値は出していない）。
  未判定率の中央値は26.5%で、生存者バイアスが結論を左右しうる。設計と閾値は結果を見る前に
  事前登録で固定したもので、結果を見て変えていない。数値の正本は data/prereg_simulation_verdict.csv、
  読み方は docs/simulation-results.md にある。</p>
</section>"""


def build_index(criteria, quotes, holdings, verdict_rows, today):
    by = quotes_by_criterion(quotes)
    # 代表引用: 各基準から最大2件（年順）
    quote_blocks = []
    for c in criteria:
        picked = by.get(c["id"], [])[:2]
        if not picked:
            continue
        quote_blocks.append(
            f'<p class="byline">{esc(c["id"])} — {esc(c["name_ja"])}</p>'
            + "".join(quote_html(q) for q in picked)
        )
    detail = DETAIL_TICKER.lower()
    return f"""{page_head("オマハ曰く — 手紙から作るバフェット基準の研究紙")}
<div class="sheet">
{masthead(today)}
<main>
  <p class="kicker">The Lead — 特別企画</p>
  <h2 class="lead-headline">基準は、相場ではなく<br>手紙の中にある</h2>
  <p class="standfirst">バークシャー・ハサウェイ株主への手紙の原文だけを根拠に「バフェット基準」を台帳化し •
  過去の買付銘柄の取得時指標と並べ • 過去の銘柄で基準を当てはめるシミュレーションの判定までを、一紙に載せる研究紙のモックアップ</p>

  <figure class="cartoon">
    <img src="assets/cartoon.webp" alt="手紙を書くオマハの賢者の風刺画（黒単色の線画）">
    <figcaption>
      <div class="cartoon-title">The Sage of the Long Letter</div>
      <p class="cartoon-note">手紙は毎年、静かに積み上がる。窓の外の牛は、相場の騒ぎを知らない。本紙の風刺画は特定の人物の似顔絵ではなく、手紙を書き続ける投資家の類型を描いたものである。</p>
    </figcaption>
  </figure>

  <p class="byline">By The Letters Desk — Omaha / Repository</p>
  <div class="cols">
    <p>本紙「オマハ曰く」は、バフェット（バークシャー・ハサウェイ）の過去の発言と、買付銘柄の取得時の指標から「バフェット基準」を作る研究プロジェクトの紙面モックアップである。基準の根拠は、手紙に書かれた言葉だけに限る。手紙に書かれていない基準は足していない。</p>
    <p>基準は現在14件。うち数値で近似できるものは一部で、閾値（ROEが何%以上ならよいか、など）は手紙からは決まらないものが多い。各基準には根拠となる手紙の原文引用（英語・年・出典）を付け、引用が手紙の本文にそのまま含まれることを機械的に検証している。</p>
    <p>買付銘柄の表は、バークシャーが過去に買い付けた銘柄について、取得時点の指標（PER・PBR・ROE・負債/資本・利益の安定性など）を集めた歴史的調査データである。現在の銘柄の評価でも、売買の判断材料として提示するものでもない。</p>
    <p>基準を過去の銘柄に当てはめたシミュレーションでは、判定は窓によって割れた。本紙はその結果を、都合のよい側だけを切り取らず、下の判定ボックスに完全な形で掲げる。「基準で上回った」とも「傾向なし」とも、本紙は言わない。</p>
    <p>このページは触って確かめるためのモックアップであり、仕様の詳細は今後詰める。銘柄詳細ページの例として、<a href="stocks/{detail}.html">IBM の詳細ページ</a>を用意した。レーダーチャートの軸のうち2つは仮の選択であり、詳細ページと docs/site.md にその旨を明記してある。</p>
  </div>

  {verdict_box(verdict_rows)}

  <div class="section-head">
    <h2 class="section-title">基準の台帳</h2>
    <p class="section-sub">手紙から抽出した基準の一覧。種別が「質的」の基準は数値では直接近似できない。「根拠の年」は data/quotes.csv の引用の年。</p>
  </div>
  {criteria_table(criteria, by)}

  <div class="section-head">
    <h2 class="section-title">手紙の原文から</h2>
    <p class="section-sub">各基準の根拠となる株主への手紙の原文引用（英語のまま）。引用は基準ごとに独立して選び、流用していない。全件は data/quotes.csv にある。</p>
  </div>
  <div class="quotes">{''.join(quote_blocks)}</div>

  <div class="section-head">
    <h2 class="section-title">過去の買付と取得時の指標</h2>
    <p class="section-sub">バークシャーの過去の買付銘柄の、取得時点における指標の一覧。これは歴史的調査データであり、現在の銘柄への評価や売買の判断を示すものではない。欠けた値は「—」とし、推測で埋めていない。</p>
  </div>
  {holdings_table(holdings)}

  <footer class="colophon">
    <p>発行: オマハ曰く研究デスク（モックアップ）。データの正本はリポジトリの data/*.csv、基準の説明は docs/criteria.md、シミュレーションの結果は docs/simulation-results.md。デザインの根拠は docs/design-references.md、サイトの作り方は docs/site.md。</p>
    <p>{esc(GUIDANCE)}</p>
  </footer>
</main>
</div>
{guidance_bar()}
</body>
</html>
"""


# ---------------------------------------------------------------- detail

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
        ("負債/資本", clip(None if de is None else 1.0 - de / 3.0), fmt_num(h["debt_to_equity"]), False),
        ("利益の安定性", clip(None if cv is None else 1.0 - cv / 1.5), fmt_num(h["ni_cv"]), False),
        ("PER", clip(None if per is None else 1.0 - per / 50.0), fmt_num(h["per"], 1), False),
        ("PBR（仮）", clip(None if pbr is None else 1.0 - pbr / 10.0), fmt_num(h["pbr"], 1), True),
        ("観測年数（仮）", clip(None if years is None else years / 5.0), fmt_int(h["ni_years"]) + "年", True),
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
        labels.append(
            f'<text class="radar-label" x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}">{esc(name)}</text>'
            f'<text class="radar-value" x="{lx:.1f}" y="{ly + 15:.1f}" text-anchor="{anchor}">{esc(raw)}</text>'
        )
        if score is not None:
            labels.append(f'<circle class="radar-dot" cx="{px:.1f}" cy="{py:.1f}" r="3.5"/>')
    return (
        '<svg viewBox="0 0 520 440" width="520" height="440" role="img" '
        'aria-label="6軸レーダーチャート" style="max-width:100%;height:auto">'
        + "".join(grid)
        + f'<polygon class="radar-shape" points="{" ".join(pts)}"/>'
        + "".join(labels)
        + "</svg>"
    )


def build_detail(holding, criteria, quotes, today):
    by = quotes_by_criterion(quotes)
    related_ids = [
        c["id"] for c in criteria
        if {"roe", "debt_to_equity", "ni_cv", "loss_years", "per", "pbr"} & set(
            filter(None, c["metric_link"].split(";"))
        )
    ]
    related = []
    names = {c["id"]: c["name_ja"] for c in criteria}
    for cid in related_ids:
        picked = by.get(cid, [])[:2]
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
                f"<tr><td>{esc(y)}</td>"
                f'<td class="num">{"—" if fv is None else f"{fv / 1e9:,.2f}"}</td></tr>'
            )
    metric_rows = [
        ("買付期間", f"{holding['window_start']} – {holding['window_end']}"),
        ("参照した決算期末", holding["fy_end"]),
        ("買付価格の平均", fmt_num(holding["price_avg"])),
        ("EPS（希薄化後）", fmt_num(holding["eps_diluted"])),
        ("1株当たり純資産", fmt_num(holding["bvps"])),
        ("PER", fmt_num(holding["per"], 1)),
        ("PBR", fmt_num(holding["pbr"], 1)),
        ("ROE", fmt_pct(holding["roe"])),
        ("負債/資本", fmt_num(holding["debt_to_equity"])),
        ("利益の変動係数（ni_cv）", fmt_num(holding["ni_cv"])),
        ("赤字年数（loss_years）", fmt_int(holding["loss_years"])),
        ("純利益の観測年数", fmt_int(holding["ni_years"]) + "年"),
        ("データの信頼度", holding["confidence"]),
        ("取得方法", holding["method"]),
    ]
    metric_table = "".join(
        f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>" for k, v in metric_rows
    )
    return f"""{page_head(f"{holding['ticker']} — オマハ曰く", prefix="../")}
<div class="sheet">
{masthead(today)}
<main>
  <p style="margin-top:18px"><a class="back-link" href="../index.html">← 第一面へ戻る</a></p>
  <p class="kicker">Stock File — 銘柄ファイル（サンプル）</p>
  <h2 class="detail-headline">{esc(holding['ticker'])} — {esc(holding['name'])}</h2>
  <p class="standfirst">バークシャーが過去に買い付けた際の、取得時点の指標を並べた銘柄ファイル。これは過去の買付の記録であり、現在の評価や売買の判断を示すものではない。</p>

  <div class="section-head">
    <h2 class="section-title">六角レーダー（モックアップ）</h2>
    <p class="section-sub">数値で測れる4基準（ROE・負債/資本・利益の安定性・PER）に、仮の2軸（PBR＝価格の簿価側の近似、利益の観測年数＝収益力の履歴の長さ）を足した6軸。スコア換算の上限も仮の置き方で、手紙に閾値は書かれていない。軸の内側の数値は原データの値。</p>
  </div>
  <div class="radar-wrap">{radar_svg(holding)}</div>
  <p class="note">仮の2軸の選び方の理由は docs/site.md に記した。PBR は基準 C04（妥当な価格と安全域）の metric_link に PER と並んで挙がる価格の近似であり、PER と分けて価格軸を2本にした。利益の観測年数は基準 C06（一貫した収益力）が「過去の実績として示されていること」を求めるため、その履歴の長さを近似する。</p>

  <div class="section-head">
    <h2 class="section-title">取得時の指標</h2>
    <p class="section-sub">正本は data/holdings.csv の {esc(holding['ticker'])} 行。欠けた値は「—」とし、推測で埋めていない。</p>
  </div>
  <div class="table-wrap"><table>
    <caption>Table — Acquisition-Time Metrics / 取得時の指標</caption>
    <tbody>{metric_table}</tbody>
  </table></div>
  <p class="note">出典: 買付の届出は <a href="{esc(holding['purchase_source_url'])}">SEC の届出</a>、財務は <a href="{esc(holding['financials_source_url'])}">財務データの出典</a>、価格は価格データの出典（data/holdings.csv の price_source_url）。注記: {esc(holding['note'] or '—')}</p>

  <div class="section-head">
    <h2 class="section-title">純利益の履歴</h2>
    <p class="section-sub">単位: 十億ドル。data/holdings.csv の ni_history をそのまま並べたもの。</p>
  </div>
  <div class="table-wrap"><table>
    <thead><tr><th>決算期</th><th class="num">純利益</th></tr></thead>
    <tbody>{''.join(history_rows)}</tbody>
  </table></div>

  <div class="section-head">
    <h2 class="section-title">関係する基準の原文</h2>
    <p class="section-sub">この銘柄の指標と対応する基準（C04・C05・C06・C08）について、手紙の原文引用を各最大2件載せる。</p>
  </div>
  <div class="quotes">{''.join(related)}</div>

  <footer class="colophon">
    <p>{esc(GUIDANCE)}</p>
  </footer>
</main>
</div>
{guidance_bar()}
</body>
</html>
"""


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="静的サイトを生成する")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"), help="出力先ディレクトリ")
    ap.add_argument("--ticker", default=DETAIL_TICKER, help="詳細ページにするティッカー")
    args = ap.parse_args(argv)

    criteria = load_csv("criteria.csv")
    quotes = load_csv("quotes.csv")
    holdings = load_csv("holdings.csv")
    verdict = load_csv("prereg_simulation_verdict.csv")
    today = datetime.date.today()

    out = args.out
    os.makedirs(os.path.join(out, "assets"), exist_ok=True)
    os.makedirs(os.path.join(out, "stocks"), exist_ok=True)
    shutil.copyfile(os.path.join(SITE_SRC, "style.css"), os.path.join(out, "style.css"))
    for name in ("paper.webp", "cartoon.webp"):
        shutil.copyfile(
            os.path.join(SITE_SRC, "assets", name), os.path.join(out, "assets", name)
        )

    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(build_index(criteria, quotes, holdings, verdict, today))

    holding = next((h for h in holdings if h["ticker"] == args.ticker), None)
    if holding is None:
        print(f"ティッカー {args.ticker} が holdings.csv に無い", file=sys.stderr)
        return 1
    detail_path = os.path.join(out, "stocks", f"{args.ticker.lower()}.html")
    with open(detail_path, "w", encoding="utf-8") as f:
        f.write(build_detail(holding, criteria, quotes, today))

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
