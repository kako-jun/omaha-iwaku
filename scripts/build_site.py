"""data/*.csv から「オマハ曰く / The Omaha Iwaku」の静的サイト（新聞紙面モックアップ v2）を生成する。

使い方: uv run python3 scripts/build_site.py [--out DIR]
標準ライブラリのみ。data/criteria.csv・data/quotes.csv・data/holdings.csv・
data/forward_returns.csv と data/prereg_simulation_verdict.csv を読み、
site/style.css と site/assets/ の画像をコピーして、完全に静的なサイトを
dist/（既定）へ書き出す。

v2 の要点（kako の修正指示 2026-12-04、および銘柄の見せ方の追加仕様）:
- 紙色はサーモン系のピンクオレンジ #FF9E7D（黒 #111111 とのコントラスト比 9.39:1）。
- 紙テクスチャは 768px の継ぎ目なしタイル（端の段差を消す加工済み）で、繰り返しが目立たない。
- 人物の風刺画は廃止。手紙に読める出来事・比喩の場面イラスト3点
  （堀のある城／閉鎖した繊維工場／靴の在庫室）を、読み込みごとに最小限の JS でランダム表示する。
- 題字は横長・低背のネームプレート "THE OMAHA IWAKU"（実在紙の名称・題字は使わない）。
- 文面は英語優先。日本語は免責など法的に微妙な文言と、データ由来の和名の併記に限る。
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
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SITE_SRC = os.path.join(ROOT, "site")
DETAIL_TICKER = "IBM"  # サンプルの銘柄詳細ページにする買付銘柄

# 免責は法的なニュアンスを保つため日本語のまま維持する（英語優先の例外）。
GUIDANCE = (
    "本紙は情報提供・教育目的の研究モックアップであり、投資助言ではありません。"
    "個別銘柄の売買を勧めるものではありません。掲載する指標は過去の買付時点の歴史的データです。"
)

ASSET_NAMES = ("paper.webp", "scene-moat.webp", "scene-mill.webp", "scene-shoes.webp")

# 手紙に読める出来事・比喩の場面イラスト（人物は描かない）。根拠は data/quotes.csv と
# data/mistakes.csv / docs/mistakes.md。表示は読み込みごとのランダム（最小限の JS）。
SCENES = [
    {
        "src": "assets/scene-moat.webp",
        "alt": "A castle on a hill ringed by a wide moat, black ink hatching",
        "title": "The Castle and the Moat",
        "note": (
            "The letters' own image for a durable competitive advantage: an economic "
            "castle protected by an unbreachable moat (Letters 1993 and 1995; criterion C02)."
        ),
    },
    {
        "src": "assets/scene-mill.webp",
        "alt": "Rows of silent looms inside a textile mill, black ink hatching",
        "title": "The Mill That Closed in 1985",
        "note": (
            "Berkshire began as a textile business. After eighteen years of struggle the "
            "operation was closed in 1985 — the first mistake in the letters' own ledger "
            "(Letters 1989 and 2014; record M01)."
        ),
    },
    {
        "src": "assets/scene-shoes.webp",
        "alt": "Shelves of finished shoes in a shoe stockroom, black ink hatching",
        "title": "The Shoe Stockroom",
        "note": (
            "Dexter Shoe, bought in 1993 with Berkshire shares, lost its competitive "
            "advantage within a few years — called the worst deal in the letters "
            "(Letters 2000 and 2007; record M09)."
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
    v = to_float(v)
    return "—" if v is None else f"{v:,.{digits}f}"


def fmt_pct(v):
    v = to_float(v)
    return "—" if v is None else f"{v * 100:.1f}%"


def fmt_signed_pct(v):
    v = to_float(v)
    return "—" if v is None else f"{v * 100:+.1f}%"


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
        f'<a href="{esc(q["source_url"])}">Source (original letter)</a></footer>'
        "</blockquote>"
    )


def guidance_bar():
    return f'<div class="guidance-bar" role="note">{esc(GUIDANCE)}</div>'


def page_head(title, prefix=""):
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f'<link rel="stylesheet" href="{prefix}style.css">\n</head>\n<body>\n'
    )


def masthead(today):
    date_en = (
        f"{calendar.day_name[today.weekday()]}, {today.day} "
        f"{calendar.month_name[today.month]} {today.year}"
    )
    return f"""
<header>
  <div class="top-strip">
    <span>Shareholder Letters Research</span>
    <span>Mockup Edition</span>
    <span>Omaha — Letters Desk</span>
  </div>
  <div class="masthead">
    <h1>The Omaha Iwaku</h1>
    <div class="masthead-sub">オマハ曰く</div>
  </div>
  <div class="date-strip">
    <span>{esc(date_en)}</span>
    <span class="slogan">The Evidence Is in the Letters</span>
    <span>A Hands-On Mockup</span>
  </div>
</header>"""


# ---------------------------------------------------------------- index

def criteria_table(criteria, by):
    kind_en = {"qualitative": "Qualitative", "quantitative": "Quantitative"}
    rows = []
    for c in criteria:
        rows.append(
            "<tr>"
            f"<td>{esc(c['id'])}</td>"
            f"<td>{esc(c['name_en'])}<span class=\"sub\">{esc(c['name_ja'])}</span></td>"
            f"<td>{esc(kind_en.get(c['kind'], c['kind']))}</td>"
            f"<td>{esc(c['metric_link'].replace(';', ', ') or '—')}</td>"
            f"<td>{esc(basis_years(by, c['id']))}</td>"
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table>'
        "<caption>Table 1 — The Criteria Ledger (source of record: data/criteria.csv)</caption>"
        "<thead><tr><th>ID</th><th>Criterion</th><th>Type</th><th>Linked Metrics</th><th>Letter Years</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def passing_stocks(holdings, forward_rows):
    """「通る」判定で絞る: 10年窓は事前登録の判定で「通る」となった窓であり、
    その窓でベンチマークを上回った（win_10y = "win"）銘柄だけを一覧に出す。"""
    fwd = {r["ticker"]: r for r in forward_rows}
    return [(h, fwd[h["ticker"]]) for h in holdings if fwd.get(h["ticker"], {}).get("win_10y") == "win"]


def stock_dialog(h, f, by):
    metrics = [
        ("Acquisition window", f"{h['window_start']} – {h['window_end']}"),
        ("Entry price (recorded)", fmt_num(f["entry_price"])),
        ("PER at acquisition", fmt_num(h["per"], 1)),
        ("PBR at acquisition", fmt_num(h["pbr"], 1)),
        ("ROE at acquisition", fmt_pct(h["roe"])),
        ("Debt / equity", fmt_num(h["debt_to_equity"])),
        ("Earnings variability (ni_cv)", fmt_num(h["ni_cv"])),
        ("Loss years", fmt_int(h["loss_years"])),
        ("10-year return", fmt_signed_pct(f["ret_10y"])),
        ("10-year benchmark return", fmt_signed_pct(f["bench_10y"])),
        ("10-year excess return", fmt_signed_pct(f["excess_10y"])),
        ("10-year record closes", esc(f["exit_date_10y"])),
    ]
    metric_rows = "".join(
        f"<tr><td>{esc(k)}</td><td>{v}</td></tr>" for k, v in metrics
    )
    quotes = []
    for cid in ("C04", "C05"):
        picked = by.get(cid, [])[:1]
        quotes.extend(quote_html(q) for q in picked)
    return f"""
<dialog class="stock-dialog" id="stock-{esc(h['ticker'].lower())}" aria-labelledby="dlg-{esc(h['ticker'].lower())}">
  <button class="dialog-close" data-close type="button">Close</button>
  <p class="kicker">Why This Stock — The Record</p>
  <h3 id="dlg-{esc(h['ticker'].lower())}">{esc(h['ticker'])} — {esc(h['name'])}</h3>
  <p>The judgement on record: in the ten-year window — the window the pre-registered
  verdict marks as passing — this holding finished ahead of its benchmark
  (win_10y = &ldquo;win&rdquo; in data/forward_returns.csv). The figures below are the
  acquisition-time record from data/holdings.csv and the ten-year outcome record.
  They are history, presented as the grounds for the listing, and nothing more.</p>
  <div class="table-wrap"><table>
    <caption>Record — {esc(h['ticker'])} (sources of record: data/holdings.csv, data/forward_returns.csv)</caption>
    <tbody>{metric_rows}</tbody>
  </table></div>
  <p class="byline">The Letters Behind the Criteria</p>
  {''.join(quotes)}
</dialog>"""


def passing_table(passing, total_count):
    rows = []
    for h, f in passing:
        rows.append(
            "<tr>"
            f'<td><button class="stock-open" type="button" data-dialog="stock-{esc(h["ticker"].lower())}">{esc(h["ticker"])}</button></td>'
            f"<td>{esc(h['name'])}</td>"
            f"<td>{esc(h['window_start'])} – {esc(h['window_end'])}</td>"
            f'<td class="num">{fmt_num(f["entry_price"])}</td>'
            f'<td class="num">{fmt_signed_pct(f["excess_10y"])}</td>'
            "</tr>"
        )
    caption = (
        "<caption>Table 2 — Stocks That Passed the Ten-Year Judgement "
        f"({len(passing)} of {total_count} holdings; source of record: "
        "data/forward_returns.csv)</caption>"
    )
    return (
        '<div class="table-wrap"><table>'
        + caption
        + "<thead><tr><th>Ticker</th><th>Company</th><th>Acquisition Window</th>"
        '<th class="num">Entry Price</th><th class="num">10-Year Excess</th></tr></thead>'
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
<section class="verdict" aria-label="Simulation verdict">
  <h2>The Simulation Verdict — Overall: {overall} (Mixed)</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>Window</th><th>Valid Cohorts</th><th>Wins</th><th class="num">Median Excess</th><th>Verdict</th></tr></thead>
    <tbody>{row("window5", "5 years")}{row("window10", "10 years")}</tbody>
  </table></div>
  <p>The overall label is {overall} (mixed): the five-year window does not pass
  (「通らない」) and the ten-year window passes (「通る」), and this paper prints both,
  never the favourable side alone. No significance is claimed: the cohorts overlap
  and are not independent, and no p-values are reported. The median unjudged rate is
  26.5%, so survivorship bias could move the conclusion. The design and thresholds
  were fixed by pre-registration before the results were seen, and were not changed
  afterwards. Source of record: data/prereg_simulation_verdict.csv; reading guide:
  docs/simulation-results.md.</p>
</section>"""


def scene_figure():
    s = SCENES[0]
    return f"""
  <figure class="scene">
    <img id="scene-img" src="{esc(s['src'])}" alt="{esc(s['alt'])}">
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
}})();
</script>"""


def build_index(criteria, quotes, holdings, forward_rows, verdict_rows, today):
    by = quotes_by_criterion(quotes)
    quote_blocks = []
    for c in criteria:
        picked = by.get(c["id"], [])[:2]
        if not picked:
            continue
        quote_blocks.append(
            f'<p class="byline">{esc(c["id"])} — {esc(c["name_en"])}</p>'
            + "".join(quote_html(q) for q in picked)
        )
    passing = passing_stocks(holdings, forward_rows)
    dialogs = "".join(stock_dialog(h, f, by) for h, f in passing)
    detail = DETAIL_TICKER.lower()
    return f"""{page_head("The Omaha Iwaku — A Research Paper Built from the Letters")}
<div class="sheet">
{masthead(today)}
<main>
  <p class="kicker">The Lead — A Research Paper in One Sheet</p>
  <h2 class="lead-headline">The Criteria Are in the Letters, Not in the Noise</h2>
  <p class="standfirst">A mockup research paper that builds a ledger of the Buffett criteria from the words of the Berkshire Hathaway shareholder letters alone • sets them beside the acquisition-time figures of past holdings • and prints the full verdict of the back-test simulation, unfavourable side included</p>
{scene_figure()}
  <p class="byline">By The Letters Desk — Omaha / Repository</p>
  <div class="cols">
    <p>The Omaha Iwaku is a research project, presented here as a newspaper mockup, that builds the &ldquo;Buffett criteria&rdquo; out of two records only: what the letters actually said, and the figures recorded when Berkshire bought. Nothing is admitted as a criterion unless the letters state it.</p>
    <p>The ledger now holds 14 criteria. Only some can be approximated by numbers at all, and for many the letters fix no threshold — they do not say, for example, what ROE is high enough. Each criterion carries the letter passages behind it, quoted in the original English with year and source, and each quotation is mechanically verified to appear verbatim in the letter text.</p>
    <p>The stocks table on this page is deliberately short. It lists only the holdings that passed the ten-year judgement on record; every other holding in the data is left off the list, and the grounds for each listed name can be read on the spot, in the pop-up record opened from its ticker. The figures are acquisition-time history, not a present-day assessment of any company.</p>
    <p>When the criteria were applied to past stocks in simulation, the verdict split by window. This paper prints that result whole, in the verdict box below, and does not cut out the favourable side. It claims neither that the criteria beat the market nor that there is no tendency.</p>
    <p>This page is a hands-on mockup; the specification will be settled later. A sample stock file is kept for <a href="stocks/{detail}.html">IBM</a>. Two of the radar chart's six axes there are provisional choices, marked as such on that page and in docs/site.md.</p>
  </div>

  {verdict_box(verdict_rows)}

  <div class="section-head">
    <h2 class="section-title">Stocks That Passed</h2>
    <p class="section-sub">A short, formal list. Only holdings recorded as win_10y = &ldquo;win&rdquo; in data/forward_returns.csv — ahead of benchmark over the ten-year window, the window the verdict marks as passing — are listed. Prices are the entry prices recorded in the data; this static mockup carries no live or previous-day closing prices. Select a ticker to read its record, here on this page.</p>
  </div>
  {passing_table(passing, len(holdings))}
{dialogs}
  <div class="section-head">
    <h2 class="section-title">The Criteria Ledger</h2>
    <p class="section-sub">The criteria drawn from the letters. Qualitative criteria cannot be approximated by numbers directly. &ldquo;Letter Years&rdquo; are the years of the quotations in data/quotes.csv.</p>
  </div>
  {criteria_table(criteria, by)}

  <div class="section-head">
    <h2 class="section-title">From the Letters Themselves</h2>
    <p class="section-sub">The original letter passages behind each criterion, in English as written. Quotations are chosen independently for each criterion and are not reused across criteria. The full set is in data/quotes.csv.</p>
  </div>
  <div class="quotes">{''.join(quote_blocks)}</div>

  <footer class="colophon">
    <p>Published by the Omaha Iwaku research desk (mockup). Sources of record: the repository's data/*.csv files; the criteria are explained in docs/criteria.md and the simulation in docs/simulation-results.md. Design evidence: docs/design-references.md; how this site is built: docs/site.md.</p>
    <p>{esc(GUIDANCE)}</p>
  </footer>
</main>
</div>
{guidance_bar()}
{index_script()}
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
        ("Debt / Equity", clip(None if de is None else 1.0 - de / 3.0), fmt_num(h["debt_to_equity"]), False),
        ("Earnings Stability", clip(None if cv is None else 1.0 - cv / 1.5), fmt_num(h["ni_cv"]), False),
        ("PER", clip(None if per is None else 1.0 - per / 50.0), fmt_num(h["per"], 1), False),
        ("PBR (provisional)", clip(None if pbr is None else 1.0 - pbr / 10.0), fmt_num(h["pbr"], 1), True),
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
        labels.append(
            f'<text class="radar-label" x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}">{esc(name)}</text>'
            f'<text class="radar-value" x="{lx:.1f}" y="{ly + 15:.1f}" text-anchor="{anchor}">{esc(raw)}</text>'
        )
        if score is not None:
            labels.append(f'<circle class="radar-dot" cx="{px:.1f}" cy="{py:.1f}" r="3.5"/>')
    return (
        '<svg viewBox="0 0 520 440" width="520" height="440" role="img" '
        'aria-label="Six-axis radar chart" style="max-width:100%;height:auto">'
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
    names = {c["id"]: c["name_en"] for c in criteria}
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
        ("Acquisition window", f"{holding['window_start']} – {holding['window_end']}"),
        ("Reference fiscal year-end", holding["fy_end"]),
        ("Average purchase price", fmt_num(holding["price_avg"])),
        ("EPS (diluted)", fmt_num(holding["eps_diluted"])),
        ("Book value per share", fmt_num(holding["bvps"])),
        ("PER", fmt_num(holding["per"], 1)),
        ("PBR", fmt_num(holding["pbr"], 1)),
        ("ROE", fmt_pct(holding["roe"])),
        ("Debt / equity", fmt_num(holding["debt_to_equity"])),
        ("Earnings variability (ni_cv)", fmt_num(holding["ni_cv"])),
        ("Loss years", fmt_int(holding["loss_years"])),
        ("Years of net income observed", fmt_int(holding["ni_years"]) + " yrs"),
        ("Data confidence", holding["confidence"]),
        ("Method", holding["method"]),
    ]
    metric_table = "".join(
        f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>" for k, v in metric_rows
    )
    return f"""{page_head(f"{holding['ticker']} — The Omaha Iwaku", prefix="../")}
<div class="sheet">
{masthead(today)}
<main>
  <p style="margin-top:12px"><a class="back-link" href="../index.html">&larr; Back to the Front Page</a></p>
  <p class="kicker">Stock File — A Sample Page</p>
  <h2 class="detail-headline">{esc(holding['ticker'])} — {esc(holding['name'])}</h2>
  <p class="standfirst">A stock file of the figures recorded when Berkshire bought, set out at acquisition time. This is a record of a past purchase; it is not a present-day assessment and it carries no view on buying or selling.</p>

  <div class="section-head">
    <h2 class="section-title">The Six-Axis Radar (Mockup)</h2>
    <p class="section-sub">Four axes that numbers can measure (ROE, debt/equity, earnings stability, PER) plus two provisional axes (PBR, as the book-value side of price, and years of earnings observed, as the length of the track record). The score ceilings are also provisional: the letters state no thresholds. The figures inside the axes are the raw recorded values.</p>
  </div>
  <div class="radar-wrap">{radar_svg(holding)}</div>
  <p class="note">Why these two provisional axes: docs/site.md records the reasoning. PBR appears beside PER in criterion C04's linked metrics, so price is read from both the earnings side and the book side. Years observed approximates what C06 asks for — earning power shown as a past record, not a forecast — by the length of that record.</p>

  <div class="section-head">
    <h2 class="section-title">Figures at Acquisition</h2>
    <p class="section-sub">Source of record: the {esc(holding['ticker'])} row of data/holdings.csv. Missing values are shown as &ldquo;—&rdquo; and are never filled in by guesswork.</p>
  </div>
  <div class="table-wrap"><table>
    <caption>Table — Acquisition-Time Metrics</caption>
    <tbody>{metric_table}</tbody>
  </table></div>
  <p class="note">Sources: the purchase filing at the <a href="{esc(holding['purchase_source_url'])}">SEC filing</a>, the financials at their <a href="{esc(holding['financials_source_url'])}">financial data source</a>, and prices at the price source recorded in data/holdings.csv. Note: {esc(holding['note'] or '—')}</p>

  <div class="section-head">
    <h2 class="section-title">Net Income History</h2>
    <p class="section-sub">In billions of dollars, exactly as recorded in the ni_history field of data/holdings.csv.</p>
  </div>
  <div class="table-wrap"><table>
    <thead><tr><th>Fiscal Period</th><th class="num">Net Income</th></tr></thead>
    <tbody>{''.join(history_rows)}</tbody>
  </table></div>

  <div class="section-head">
    <h2 class="section-title">The Related Criteria, in the Letters' Words</h2>
    <p class="section-sub">Up to two letter passages each for the criteria linked to this stock's figures (C04, C05, C06, C08).</p>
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
    forward_rows = load_csv("forward_returns.csv")
    verdict = load_csv("prereg_simulation_verdict.csv")
    today = datetime.date.today()

    out = args.out
    os.makedirs(os.path.join(out, "assets"), exist_ok=True)
    os.makedirs(os.path.join(out, "stocks"), exist_ok=True)
    shutil.copyfile(os.path.join(SITE_SRC, "style.css"), os.path.join(out, "style.css"))
    for name in ASSET_NAMES:
        shutil.copyfile(
            os.path.join(SITE_SRC, "assets", name), os.path.join(out, "assets", name)
        )

    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(build_index(criteria, quotes, holdings, forward_rows, verdict, today))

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
