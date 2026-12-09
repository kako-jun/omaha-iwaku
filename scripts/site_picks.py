"""紙面の銘柄の部分: 一覧の表と、会社ごとの詳細ページ（Issue #66・#73）。build_site.py が呼ぶ。

数値の正本は data/picks_us*.csv（定義は docs/picks-us.md）と data/picks_japan*（docs/japan-screen.md）。
公開してよい株価は SEC の Fails-to-Deliver（FTD）由来だけなので、per_basis=backtest の
中央値（Yahoo の株価も使って計算した値）は出さない。
"""
import csv
import datetime
import html
import json
import math
import os
import re

SPLIT_MIN_ROWS = 11  # これ以上の行数の一覧は、PC幅で左右2表に分ける
BASE_MAX_LAG_DAYS = 100  # 選定月の株価が無いとき、起点にできる最も遅い株価
MAX_GAP_YEARS = 1.6  # これより離れた点は、どの図でも線でつながない


def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def num(s):
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def fmt(v, spec=".1f", scale=1, suffix=""):
    v = num(v)
    return "—" if v is None else f"{v * scale:{spec}}{suffix}"


def pct(v):
    return fmt(v, ".1f", 100, "%")


def load(data_dir):
    def rows(name):
        with open(os.path.join(data_dir, name), newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def meta(name):
        with open(os.path.join(data_dir, name), encoding="utf-8") as f:
            return json.load(f)

    def group(items, key):
        out = {}
        for r in items:
            out.setdefault(r[key], []).append(r)
        return out

    us = rows("picks_us.csv")
    return {
        "us_latest": sorted((r for r in us if r["kind"] == "latest"), key=symbol_order),
        "us_years": {y: sorted((r for r in us if r["kind"] == "april" and r["cohort_year"] == y),
                               key=symbol_order)
                     for y in sorted({r["cohort_year"] for r in us if r["kind"] == "april"})},
        "us_history": group(rows("picks_us_history.csv"), "cik"),
        "us_per": group(rows("picks_us_per.csv"), "cik"),
        "us_prices": group(rows("picks_us_prices.csv"), "cik"),
        "us_events": {r["cik"]: r for r in rows("recalc_events.csv")},
        "us_meta": meta("picks_us.meta.json"),
        "jp": rows("picks_japan.csv"),
        "jp_history": group(rows("picks_japan_history.csv"), "sec_code"),
        "jp_meta": meta("picks_japan.meta.json"),
        "bt_cohorts": rows("japan_backtest_cohorts.csv"),
        "bt_picks": group(rows("japan_backtest_picks.csv"), "cohort"),
        "bt_exits": {r["edinet_code"]: r for r in
                     rows("japan_backtest_delisted.csv") + rows("japan_backtest_delisted_variant.csv")},
        "bt_meta": meta("japan_backtest.meta.json"),
    }


def symbol_order(r):
    return (not r["ftd_symbol"], r["ftd_symbol"], r["company_name"])


def us_path(r):
    return f"company/us-{r['cik']}-{r['cohort_year'] or 'latest'}.html"


def jp_code(r):
    """EDINET の証券コード（5桁、末尾0）を、4桁の表記にする。"""
    code = r["sec_code"]
    return code[:4] if len(code) == 5 and code.endswith("0") else code


def jp_path(r):
    return f"company/jp-{jp_code(r)}.html"


def month_ja(date):
    return f"{int(date[:4])}年{int(date[5:7])}月期"


# ---------- 一覧 ----------

NUM_COLUMNS = ("roe", "de", "per", "ret", "idx", "gap")  # 右寄せの列


def table(columns, rows, caption):
    """columns は (class, 見出し)。rows は (詳細のパス, セルの HTML の列)。"""
    def cls(c):
        return ' class="num"' if c in NUM_COLUMNS else f' class="{c}"'

    # 列幅は見出しのセルに持たせる（<col> だと、狭い幅で列を隠したときに幅がずれる）
    head = "".join(
        f'<th scope="col" class="col-{c}{" num" if c in NUM_COLUMNS else ""}">{label}</th>'
        for c, label in columns)
    body = []
    for path, cells in rows:
        # path が None の行は、詳細ページの無い行（過去の選定の結果）。リンクにしない
        tds = "".join(
            f"<td{cls(c)}>{cell}</td>" if c != "name" else
            (f'<th scope="row" class="name"><a href="{path}">{cell}</a></th>' if path else
             f'<th scope="row" class="name">{cell}</th>')
            for (c, _), cell in zip(columns, cells))
        body.append(f'<tr data-detail="{path}">{tds}</tr>' if path else f"<tr data-past>{tds}</tr>")
    return (f'<table><caption class="sr-only">{esc(caption)}</caption>'
            f'<thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>')


US_COLUMNS = (("code", "記号"), ("name", "会社名"), ("roe", "ROE"),
              ("de", "負債÷<br>自己資本"), ("per", "PER"))


def de_cell(r):
    if r["financial_debt_rule_skipped"] == "1":
        return '<span class="state">対象外</span>'
    return fmt(r["debt_to_equity"], ".2f")


def us_table(rows, caption):
    items = [(us_path(r), [esc(r["ftd_symbol"] or "—"), esc(r["company_name"]),
                           pct(r["roe"]), de_cell(r), fmt(r["per_ftd"])]) for r in rows]
    if len(items) < SPLIT_MIN_ROWS:
        return f'<div class="picks-table">{table(US_COLUMNS, items, caption)}</div>'
    half = (len(items) + 1) // 2
    return ('<div class="picks-table panes">'
            f'{table(US_COLUMNS, items[:half], caption)}'
            f'{table(US_COLUMNS, items[half:], caption + "（続き）")}</div>')


def us_section(data):
    latest, years, meta = data["us_latest"], data["us_years"], data["us_meta"]
    blocks = "".join(
        f'<details class="pick-year"><summary>{y}年4月末 <span class="count">{len(rows)}社</span></summary>'
        f'{us_table(rows, f"{y}年4月末に4条件に当てはまった会社")}</details>'
        for y, rows in years.items())
    first, last = min(years), max(years)
    return f"""
  <section class="picks" aria-labelledby="us-latest-title">
    <h3 id="us-latest-title">直近の該当銘柄 <span class="count">{len(latest)}社</span></h3>
    <ul>
      <li>{esc(meta['as_of'])} の時点で、4つの条件に当てはまった会社</li>
      <li>PER は {esc(meta['ftd_latest_price_date'])} までの直近の株価による倍率。負債÷自己資本の「対象外」は銀行や保険など</li>
      <li>行を選ぶと、指標の推移が出る</li>
    </ul>
    {us_table(latest, "直近の該当銘柄")}
  </section>
  <section class="picks" aria-labelledby="us-years-title">
    <h3 id="us-years-title">年ごとの選定銘柄 <span class="count">{first}〜{last}年</span></h3>
    <ul>
      <li>当時の提出書類に4つの条件を後から当てはめた再現。その年にこのサイトが載せた一覧ではない</li>
      <li>2011〜2021年は上の検証の対象。表の PER は SEC が公開する株価から計算した参考値</li>
      <li>2022年以降は検証の対象外</li>
      <li>行を選ぶと、指標の推移と、その後の株価が出る</li>
    </ul>
    <div class="pick-years">{blocks}</div>
  </section>
  <p class="source">財務の値は米国証券取引委員会（SEC）への提出書類から。株価は U.S. Securities and Exchange Commission, Fails-to-Deliver Data を加工（SEC はこのサイトに関与・推奨していない）</p>"""


JP_COLUMNS = (("code", "コード"), ("name", "会社名"), ("industry", "業種"), ("term", "決算期"),
              ("roe", "ROE"), ("de", "負債÷<br>自己資本"), ("per", "PER<br>決算期末の<br>株価"))


def jp_de_cell(r):
    if r["financial"] == "True":
        return '<span class="state">対象外</span>'
    return fmt(r["debt_to_equity"], ".2f")


def attribution_html(text):
    """出典の文はそのまま出し、URL だけをリンクにする。"""
    return re.sub(r"https://[A-Za-z0-9./_\-]+",
                  lambda m: f'<a href="{m[0]}">{m[0]}</a>', esc(text))


def jp_section(data):
    rows, meta = data["jp"], data["jp_meta"]
    items = [(jp_path(r), [esc(jp_code(r)), esc(r["name"]), esc(r["industry"]),
                           month_ja(r["period_end"]), pct(r["roe"]), jp_de_cell(r), fmt(r["per"])])
             for r in rows]
    size = meta["thresholds"]["size_jpy"] / 1e8
    return f"""
  <section class="picks picks-jp" aria-labelledby="jp-latest-title">
    <h3 id="jp-latest-title">直近の該当銘柄 <span class="count">{len(rows)}社</span></h3>
    <ul>
      <li>{esc(meta['as_of'])} の時点で、総資産{size:,.0f}億円以上の{meta['n_population']:,}社の有価証券報告書に当てはめた</li>
      <li>条件は4つ: ROE が上位4分の1／借金が少ないほうの半分（銀行や保険などには当てはめない）／赤字がなく利益の上下が小さいほうの半分／PER が低いほうの半分</li>
      <li>PER は決算期末の株価による倍率。行を選ぶと、利益の推移が出る</li>
    </ul>
    <div class="picks-table">{table(JP_COLUMNS, items, "日本の直近の該当銘柄")}</div>
  </section>
{jp_past_section(data)}
  <p class="source">{attribution_html(meta['attribution'])}</p>"""


# ---------- 日本の過去の選定（Issue #54） ----------

JP_PAST_COLUMNS = (("code", "コード"), ("name", "会社名"), ("ret", "5年の<br>成績"),
                   ("idx", "配当込み<br>TOPIX"), ("gap", "差<br>ポイント"))


def short_name(name):
    """表の幅のため、会社名の「株式会社」を省く。"""
    if name.startswith("株式会社") or name.endswith("株式会社"):
        name = name.replace("株式会社", "", 1)
    return name.strip(" \u3000")


def signed(v, scale=100):
    n = num(v)
    return "—" if n is None else f"{n * scale:+,.1f}"


def past_after(pick, exits):
    """成績が出ていない選定に添える「その後」の1行。理由は data/japan_backtest_delisted*.csv。"""
    name = short_name(pick["name"])
    if pick["status"] == "not_reached":
        return f"{name}: {year_month(pick['end'])}の決算が出たら評価する"
    exit_ = exits[pick["edinet_code"]]
    if pick["status"] == "cash":
        return (f"{name}: {year_month(exit_['exit_date'])}、公開買付け（1株{num(exit_['cash_price']):,.0f}円）で上場を終えた。"
                "成績は、この買付代金と配当で計算した")
    if pick["status"] == "unresolved" and exit_["reason"] == "before_base":
        return (f"{name}: 3月31日より前の{year_month(exit_['exit_date'])}に上場を終えていた。"
                "買えない会社なので、評価から除いた")
    raise ValueError(f"過去の選定の状態に対応する文が無い: {pick['name']} {pick['status']}")


def jp_past_table(picks):
    items = [(None, [esc(jp_code({"sec_code": r["sec_code"]})), esc(short_name(r["name"])),
                     signed(r["return"]), signed(r["index_return"] if r["return"] else ""), signed(r["excess"])])
             for r in sorted(picks, key=lambda r: r["sec_code"])]
    return f'<div class="picks-table">{table(JP_PAST_COLUMNS, items, "当時の条件に当てはまった会社と、5年後の成績")}</div>'


def jp_past_section(data):
    cohorts = {r["cohort"]: r for r in data["bt_cohorts"]}
    blocks = []
    for year, picks in sorted(data["bt_picks"].items()):
        if int(cohorts[year]["selected"]) != len(picks):
            raise ValueError(f"{year}年の選定の社数が集計と合わない")
        after = [past_after(r, data["bt_exits"]) for r in sorted(picks, key=lambda r: r["sec_code"])
                 if r["status"] != "end_report"]
        notes = "".join(f"<li>{esc(a)}</li>" for a in after)
        blocks.append(
            f'<details class="pick-year"><summary>{year}年3月末 <span class="count">{len(picks)}社</span></summary>'
            f'{jp_past_table(picks)}'
            + (f'<ul class="after"><li class="after-head">その後</li>{notes}</ul>' if after else "")
            + "</details>")
    years = sorted(data["bt_picks"])
    return f"""  <section class="picks picks-jp picks-past" aria-labelledby="jp-years-title">
    <h3 id="jp-years-title">年ごとの選定銘柄 <span class="count">{years[0]}〜{years[-1]}年</span></h3>
    <ul>
      <li>当時の提出書類に4つの条件を後から当てはめた再現。その年にこのサイトが載せた一覧ではない</li>
      <li>5年の成績と差は、上の検証の値。差は、配当込み TOPIX との差</li>
      <li>2022年以降は、5年がたっていないので評価していない</li>
    </ul>
    <div class="pick-years">{"".join(blocks)}</div>
  </section>"""


# ---------- グラフ ----------

def year_frac(date):
    d = datetime.date.fromisoformat(date if len(date) > 7 else date + "-28")
    return d.year + (d.timetuple().tm_yday - 1) / 365.25


def nice_ceil(v):
    if v <= 0:
        return 0
    step = 10 ** math.floor(math.log10(v))
    for m in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if v <= m * step:
            return m * step
    return v


W, H, LEFT, RIGHT, TOP, BOTTOM = 320, 170, 42, 10, 14, 20


class Plot:
    """x は年（小数）、y は 0 を含む目盛り。2色の紙面なので、系列は線の種類で分ける。"""

    def __init__(self, xs, ys, y_label):
        lo, hi = min(xs), max(xs)
        pad = max((hi - lo) * 0.04, 0.4)
        self.x0, self.x1 = lo - pad, hi + pad
        self.y0 = -nice_ceil(-min(min(ys), 0))
        self.y1 = nice_ceil(max(max(ys), 0)) or 1
        self.y_label = y_label
        self.parts = []
        for v in sorted({self.y0, 0, (self.y0 + self.y1) / 2, self.y1}):
            y = self.y(v)
            self.parts.append(f'<line class="grid" x1="{LEFT}" x2="{W - RIGHT}" y1="{y:.1f}" y2="{y:.1f}"/>'
                              f'<text class="y-tick" x="{LEFT - 4}" y="{y + 3:.1f}">{y_label(v)}</text>')
        first, last = math.ceil(self.x0), math.floor(self.x1)
        step = max(1, math.ceil((last - first + 1) / 6))
        for year in range(first, last + 1, step):
            self.parts.append(f'<text class="x-tick" x="{self.x(year):.1f}" y="{H - 5}">{year}</text>')

    def x(self, v):
        return LEFT + (v - self.x0) / (self.x1 - self.x0) * (W - LEFT - RIGHT)

    def y(self, v):
        return TOP + (self.y1 - v) / (self.y1 - self.y0) * (H - TOP - BOTTOM)

    def line(self, points, cls, titles, max_gap=None, dots=True):
        """max_gap より離れた点は線でつながない。"""
        runs, run = [], []
        for p in points:
            if run and max_gap and p[0] - run[-1][0] > max_gap:
                runs.append(run)
                run = []
            run.append(p)
        if run:
            runs.append(run)
        for r in runs:
            if len(r) > 1:
                xy = " ".join(f"{self.x(a):.1f},{self.y(b):.1f}" for a, b in r)
                self.parts.append(f'<polyline class="{cls}" points="{xy}"/>')
            elif not dots:  # 前後が欠けた点は、線の代わりに点で残す
                a, b = r[0]
                self.parts.append(f'<circle class="dot" cx="{self.x(a):.1f}" cy="{self.y(b):.1f}" r="1.5"/>')
        if dots:
            for (a, b), title in zip(points, titles):
                self.parts.append(f'<circle class="dot" cx="{self.x(a):.1f}" cy="{self.y(b):.1f}" r="3">'
                                  f"<title>{esc(title)}</title></circle>")

    def bars(self, points, titles):
        width = min(18, (W - LEFT - RIGHT) / (self.x1 - self.x0) * 0.7)
        for (a, b), title in zip(points, titles):
            top, bottom = sorted((self.y(b), self.y(0)))
            self.parts.append(f'<rect class="bar" x="{self.x(a) - width / 2:.1f}" y="{top:.1f}" '
                              f'width="{width:.1f}" height="{bottom - top:.1f}"><title>{esc(title)}</title></rect>')

    def mark(self, x, label):
        if not self.x0 <= x <= self.x1:
            return
        px = self.x(x)
        anchor = "end" if px > W - 60 else "start"
        dx = -3 if anchor == "end" else 3
        self.parts.append(f'<line class="mark" x1="{px:.1f}" x2="{px:.1f}" y1="{TOP - 4}" y2="{H - BOTTOM}"/>'
                          f'<text class="mark-label" text-anchor="{anchor}" x="{px + dx:.1f}" y="{TOP - 5}">{label}</text>')

    def svg(self, label):
        return (f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{esc(label)}">{"".join(self.parts)}</svg>')


def figure(title, svg, extra=""):
    return f"<figure><figcaption>{title}</figcaption>{extra}{svg}</figure>"


def tick(v):
    return f"{round(v, 6):,.10g}"


def fiscal_x(date):
    """決算期の系列の横位置。目盛りの年と表の決算期がそろうように、期末の年にする。"""
    return int(date[:4])


def metric_figure(title, series, mark, unit, bars=False, empty="値がデータに無い"):
    """series は (x, 値, 点の説明) の列。値が無ければ図を出さない。横軸は値のある期間と選定日。"""
    if not series:
        return figure(title, f'<p class="no-data">— {empty}</p>')
    points = [(a, b) for a, b, _ in series]
    titles = [t for _, _, t in series]
    xs = [a for a, _ in points] + ([] if mark is None else [mark])
    plot = Plot(xs, [b for _, b in points], tick)
    if bars:
        plot.bars(points, titles)
    else:
        plot.line(points, "series", titles, max_gap=MAX_GAP_YEARS)
    if mark is not None:
        plot.mark(mark, "選定")
    return figure(f"{title}（{unit}）", plot.svg(f"{title}の推移。値は下の表"))


def has_gap(xs):
    xs = sorted(xs)
    return any(b - a > MAX_GAP_YEARS for a, b in zip(xs, xs[1:]))


def simple_table(heads, rows, cls=""):
    """heads は (見出し, 数値の列か)。1列目は行見出し。"""
    head = "".join(f'<th scope="col"{" class=num" if n else ""}>{h}</th>' for h, n in heads)
    body = "".join(
        f'<tr><th scope="row">{r[0]}</th>'
        + "".join(f'<td{" class=num" if n else ""}>{c}</td>' for c, (_, n) in zip(r[1:], heads[1:]))
        + "</tr>" for r in rows)
    return f'<table{f" class={cls}" if cls else ""}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


# ---------- 米国の詳細 ----------

def history_for(rows, pick):
    """決算期ごとの値。選んだ時点の判定に使った期は、その時点で分かっていた値にする。"""
    def own(r):
        return (r["cohort_year"], r["kind"]) == (pick["cohort_year"], pick["kind"])

    chosen = {}
    for r in sorted(rows, key=lambda r: (own(r), r["as_of"])):
        chosen[r["fy_end"]] = r
    return [chosen[end] for end in sorted(chosen)]


def price_path(prices, pick):
    """選定日=100 の株価と SPY。段差（segment の変わり目）の先の株価は、起点と比べないので返さない。

    返り値は (company, spy, break_date)。company と spy は (日付, 指数) の列で、
    spy は会社の価格がある日の最後まで続く。起点の株価が無ければ None。
    """
    month = f"{pick['cohort_year']}-04"
    rows = sorted((r for r in prices if num(r["close_split_adjusted"]) and num(r["spy_close"])),
                  key=lambda r: (r["price_date"], r["point"]))
    start = datetime.date.fromisoformat(pick["as_of"])
    base = next((r for r in rows if r["point"] == month), None)
    if base is None:
        base = next((r for r in rows
                     if 0 <= (datetime.date.fromisoformat(r["price_date"]) - start).days <= BASE_MAX_LAG_DAYS), None)
    if base is None:
        return None
    company, spy, broken = [], [], None
    for r in rows:
        if r["price_date"] < base["price_date"] or (company and r["price_date"] == company[-1][0]):
            continue
        spy.append((r["price_date"], num(r["spy_close"]) / num(base["spy_close"]) * 100))
        if r["segment"] != base["segment"]:
            broken = broken or r["price_date"]
        elif broken is None:
            company.append((r["price_date"], num(r["close_split_adjusted"]) / num(base["close_split_adjusted"]) * 100))
    return company, spy, broken


def no_price(reason):
    return ('<figure class="wide"><figcaption>その後の株価</figcaption>'
            f'<p class="no-data">— {reason}</p></figure>')


def price_figures(prices, pick):
    path = price_path(prices, pick)
    if path is None:
        return no_price("選定した時期の株価がデータに無い")
    company, spy, broken = path
    if len(company) < 2:
        return no_price("選定の直後に分割や会社の分離などがあり、株価をそのまま比べられない" if broken
                        else "選定より後の株価がデータに無い")
    symbol = esc(pick["ftd_symbol"] or pick["company_name"])
    c = [(year_frac(d), v) for d, v in company]
    s = [(year_frac(d), v) for d, v in spy]
    plot = Plot([a for a, _ in s], [v for _, v in c + s] + [100], tick)
    plot.line(s, "series index", [], max_gap=MAX_GAP_YEARS, dots=False)
    plot.line(c, "series", [], max_gap=MAX_GAP_YEARS, dots=False)
    legend = (f'<p class="legend"><span class="key-company">{symbol}</span>'
              '<span class="key-index">指数（SPY）</span></p>')
    chart = figure("その後の株価（起点=100）",
                   plot.svg(f"{pick['company_name']}と指数の株価の推移。値は隣の表"), legend)
    end = company[-1][0]
    spy_end = dict(spy)[end]
    rows = [[symbol, f"{company[-1][1] - 100:+,.1f}%"], ["指数（SPY）", f"{spy_end - 100:+,.1f}%"]]
    notes = [f"起点は {company[0][0]}、終点は {end}",
             "株価のみの増減率（配当を含まない）。SPY は S&amp;P500 に連動する上場投資信託"]
    if broken:
        notes.append(f"その後は分割や会社の分離などで株価をそのまま比べられないため、{symbol} はここまで")
    result = ('<div class="price-result"><h3>起点から終点まで</h3>'
              + simple_table((("銘柄", False), ("株価の増減率", True)), rows)
              + "<ul>" + "".join(f"<li>{n}</li>" for n in notes) + "</ul></div>")
    return chart + result


CV_LABEL = "利益の<br>ばらつき<br>標準偏差÷平均"


def us_conditions(pick):
    quantile = num(pick["roe_quantile"])
    # per_basis=backtest の中央値は Yahoo の株価も使った値なので、数字を出さない
    per_line = (f"まんなかの値<br>{fmt(pick['per_median'])}倍以下" if pick["per_basis"] == "ftd"
                else "低いほうの半分")
    if pick["financial_debt_rule_skipped"] == "1":
        # 借入のタグが一部しか取れない値は実際より小さいので出さない
        value = "—" if "(partial)" in pick["debt_tag"] else fmt(pick["debt_to_equity"], ".2f", suffix="倍")
        de = ["負債÷自己資本", value, "当てはめない<br>（銀行や保険など）"]
    else:
        de = ["負債÷自己資本", fmt(pick["debt_to_equity"], ".2f", suffix="倍"),
              f"まんなかの値<br>{fmt(pick['debt_to_equity_median'], '.2f')}倍以下"]
    return [
        ["ROE", f"{pct(pick['roe'])}<br>上位{max(1, round((1 - quantile) * 100))}%", "上位25%以内"],
        de,
        ["赤字の年", f"{pick['ni_years']}年中{pick['ni_loss_years']}年", "0年"],
        [CV_LABEL, fmt(pick["ni_cv"], ".2f"), f"まんなかの値<br>{fmt(pick['ni_cv_median'], '.2f')}以下"],
        ["PER" if pick["per_basis"] == "ftd" else "PER<br>参考値", fmt(pick["per_ftd"], suffix="倍"), per_line],
    ]


CONDITION_HEADS = (("指標", False), ("この会社", True), ("基準", True))


def year_month(date):
    return f"{int(date[:4])}年{int(date[5:7])}月"


def aftermath(events, pick):
    """選んだ後に上場を終えた会社の、その後（data/recalc_events.csv）。上場が続く会社は空。"""
    event = events.get(pick["cik"])
    prefix = ""
    if event and event["category"] == "continued" and event["dividend_cik"]:
        event, prefix = events.get(event["dividend_cik"]), "後継の持株会社が"
    if not event or not event["event_date"] or event["event_date"] <= pick["as_of"]:
        return ""
    what = {"acquired": "買収・合併などで上場を終えた", "bankrupt": "経営破綻した（倒産手続き）"}.get(event["category"])
    return f"その後: {prefix}{year_month(event['event_date'])}、{what}" if what else ""


def us_detail(data, pick):
    latest = pick["kind"] == "latest"
    mark = None if latest else year_frac(pick["as_of"])
    # 決算期の軸では、選定に使った最後の期と次の期のあいだに印を置く
    fiscal_mark = None if latest else fiscal_x(pick["ref_fy_end"]) + 0.5
    history = history_for(data["us_history"].get(pick["cik"], []), pick)
    financial = pick["financial_debt_rule_skipped"] == "1"
    per = sorted((r for r in data["us_per"].get(pick["cik"], []) if num(r["per_ftd"]) is not None),
                 key=lambda r: r["ftd_price_date"])

    def series(key, scale, unit):
        # 決算期の変更で同じ年に期末が2つあるときは、図には後の期を出す（表には両方）
        by_year = {fiscal_x(r["fy_end"]): r for r in history if num(r[key]) is not None}
        return [(x, num(r[key]) * scale, f"{r['fy_end'][:7]} 期 {num(r[key]) * scale:,.2f}{unit}")
                for x, r in by_year.items()]

    figures = [
        metric_figure("ROE", series("roe", 100, "%"), fiscal_mark, "%"),
        metric_figure("負債÷自己資本" + ("・条件の対象外" if financial else ""),
                      series("debt_to_equity", 1, "倍"), fiscal_mark, "倍",
                      empty="負債の値が提出書類から取れない"),
        metric_figure("純利益", series("net_income_usd", 1e-8, "億ドル"), fiscal_mark, "億ドル", bars=True),
        metric_figure("PER", [(year_frac(r["ftd_price_date"]), num(r["per_ftd"]),
                               f"{r['ftd_price_date']} {num(r['per_ftd']):.1f}倍") for r in per],
                      mark, "倍"),
    ]
    if not latest:
        figures.append(price_figures(data["us_prices"].get(pick["cik"], []), pick))
    years = simple_table(
        (("決算期", False), ("ROE", True), ("負債÷<br>自己資本", True), ("純利益<br>億ドル", True)),
        [[r["fy_end"][:7], pct(r["roe"]), fmt(r["debt_to_equity"], ".2f"),
          fmt(r["net_income_usd"], ",.1f", 1e-8)] for r in history])
    # PER の表は左右に分ける（1列だと長く、2列にすると決算期の表と高さがそろわない）
    per_rows = [[r["ftd_price_date"], fmt(r["per_ftd"])] for r in per]
    half = (len(per_rows) + 1) // 2
    pers = "".join(simple_table((("株価の日", False), ("PER", True)), part)
                   for part in (per_rows[:half], per_rows[half:]) if part)
    gaps = []
    if has_gap([fiscal_x(r["fy_end"]) for r in history]):
        gaps.append("ROE・負債・純利益は選定の判定に使った決算期の値で、選ばれなかった時期は空く")
    if has_gap([year_frac(r["ftd_price_date"]) for r in per]):
        gaps.append("PER が空く年は、株価か1株利益の値がデータに無い")
    missing = [r for r in history if num(r["debt_to_equity"]) is None]
    if 0 < len(missing) < len(history):
        gaps.append("負債÷自己資本の「—」は、借入の総額か自己資本の値が提出書類から取れない期")
    gap_note = "".join(f'<p class="gap-note">{g}</p>' for g in gaps)
    when = (f"直近の該当銘柄（{pick['as_of']} 時点）" if latest
            else f"{pick['cohort_year']}年4月末の書類に条件を後から当てはめた再現")
    reference = ("" if pick["per_basis"] == "ftd"
                 else "。PER は SEC が公開する株価から計算した参考値")
    symbol = f"{esc(pick['ftd_symbol'])}・" if pick["ftd_symbol"] else ""
    after = aftermath(data["us_events"], pick)
    after_line = f'<p class="company-after">{after}</p>' if after else ""
    return f"""<article class="company-detail">
<h2 id="company-title">{esc(pick['company_name'])}</h2>
<p class="company-sub">{symbol}{when}</p>
{after_line}
{simple_table(CONDITION_HEADS, us_conditions(pick), "conditions")}
{gap_note}<div class="charts">{"".join(figures)}</div>
<div class="company-tables">{years}<div class="per-tables">{pers}</div></div>
<p class="source">財務の値は SEC への提出書類から。株価は U.S. Securities and Exchange Commission, Fails-to-Deliver Data を加工（SEC はこのサイトに関与・推奨していない）{reference}</p>
</article>"""


# ---------- 日本の詳細 ----------

def jp_detail(data, pick):
    meta = data["jp_meta"]
    t = meta["thresholds"]
    history = data["jp_history"].get(pick["sec_code"], [])
    series = [(fiscal_x(r["period_end_month"]), num(r["net_income_jpy"]) / 1e8,
               f"{month_ja(r['period_end_month'])} {num(r['net_income_jpy']) / 1e8:,.0f}億円") for r in history]
    de = (["負債÷自己資本", "—", "当てはめない<br>（銀行や保険など）"] if pick["financial"] == "True" else
          ["負債÷自己資本", fmt(pick["debt_to_equity"], ".2f", suffix="倍"),
           f"まんなかの値<br>{fmt(t['debt_to_equity_median'], '.2f')}倍以下"])
    conditions = [
        ["ROE", pct(pick["roe"]), "上位25%以内"],
        de,
        ["赤字の年", f"{pick['ni_periods']}年中{pick['loss_years']}年", "0年"],
        [CV_LABEL, fmt(pick["ni_cv"], ".2f"), f"まんなかの値<br>{fmt(t['ni_cv_median'], '.2f')}以下"],
        ["PER<br>決算期末の株価", fmt(pick["per"], suffix="倍"), f"まんなかの値<br>{fmt(t['per_median'])}倍以下"],
    ]
    chart = metric_figure("純利益", series, None, "億円", bars=True)
    years = simple_table((("決算期", False), ("純利益<br>億円", True)),
                         [[month_ja(r["period_end_month"]), fmt(r["net_income_jpy"], ",.0f", 1e-8)]
                          for r in history])
    return f"""<article class="company-detail single">
<h2 id="company-title">{esc(pick['name'])}</h2>
<p class="company-sub">{esc(jp_code(pick))}・{esc(pick['industry'])}・{month_ja(pick['period_end'])}の有価証券報告書</p>
{simple_table(CONDITION_HEADS, conditions, "conditions")}
<div class="charts">{chart}</div>
{years}
<p class="source">{attribution_html(meta['attribution'])}</p>
</article>"""


def details(data):
    """(出力パス, 戻り先の面, 題名, 本文) を順に返す。"""
    for rows in (data["us_latest"], *data["us_years"].values()):
        for r in rows:
            yield us_path(r), "us", r["company_name"], us_detail(data, r)
    for r in data["jp"]:
        yield jp_path(r), "japan", r["name"], jp_detail(data, r)
