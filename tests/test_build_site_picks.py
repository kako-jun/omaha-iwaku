"""市場の面と会社の詳細（Issue #66・#73）。

観点:
  面      タブは1組。JS が無くても両方の面が HTML にそろい、タブは隠れている
  一覧    社数と行が data/picks_us.csv・picks_japan.csv どおり。再現の説明は1回
  詳細    すべての行に詳細ページがあり、第一面の読み込み時には取らない
  株価    FTD 由来だけ。段差（segment の変わり目）をまたがない。Yahoo 由来の中央値を出さない
  出典    日本は summary.json の attribution をそのまま
"""
import csv
import html as html_mod
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_picks_japan  # noqa: E402
import site_picks  # noqa: E402

from test_build_site_wording import banned_hits, reader_text  # noqa: E402


def read_csv(name):
    with open(ROOT / "data" / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


US = read_csv("picks_us.csv")
JP = read_csv("picks_japan.csv")


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("build_site_picks_t", ROOT / "scripts" / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    path = tmp_path_factory.mktemp("picks")
    assert mod.main(["--out", str(path)]) == 0
    return path


@pytest.fixture(scope="module")
def page(out):
    return (out / "index.html").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def data():
    return site_picks.load(str(ROOT / "data"))


def test_one_set_of_tabs_and_both_markets_readable_without_js(page):
    assert page.count('class="market-tabs"') == 1
    nav = re.search(r"<nav class=\"market-tabs\"[^>]*>.*?</nav>", page, flags=re.S)[0]
    assert " hidden>" in nav and re.findall(r'href="([^"]+)"', nav) == ["#us", "#japan"]
    for market in ("us", "japan"):
        tag = re.search(rf'<section class="market" id="{market}"[^>]*>', page)[0]
        assert "hidden" not in tag


def test_hidden_rules_beat_display_rules():
    css = (ROOT / "site" / "style.css").read_text(encoding="utf-8")
    assert ".market-tabs[hidden] { display: none; }" in css
    assert ".market[hidden] { display: none; }" in css


def test_rows_and_counts_follow_the_csv(page):
    latest = [r for r in US if r["kind"] == "latest"]
    assert f'直近の該当銘柄 <span class="count">{len(latest)}社</span>' in page
    years = sorted({r["cohort_year"] for r in US if r["kind"] == "april"})
    assert years[0] == "2011"
    assert re.findall(r'<summary>(\d{4})年4月末 <span class="count">(\d+)社</span>', page) == [
        (y, str(sum(r["kind"] == "april" and r["cohort_year"] == y for r in US))) for y in years]
    assert f'直近の該当銘柄 <span class="count">{len(JP)}社</span>' in page
    linked = re.findall(r'<tr data-detail="([^"]+)">', page)
    assert len(linked) == len(US) + len(JP) == len(set(linked))


def test_every_row_has_a_detail_page_and_the_front_does_not_embed_it(out, page):
    linked = set(re.findall(r'<tr data-detail="([^"]+)">', page))
    assert linked == {f"company/{p.name}" for p in (out / "company").iterdir()}
    assert "<svg viewBox" not in page
    detail = (out / sorted(linked)[0]).read_text(encoding="utf-8")
    assert "投資助言ではありません" in detail and 'class="company-detail' in detail
    for ref in re.findall(r'(?:href|src)="\.\./([^"#]+)"', detail):
        assert (out / ref).is_file(), ref


def test_wording_of_detail_pages(out):
    for p in (out / "company").iterdir():
        found = banned_hits(reader_text(p.read_text(encoding="utf-8")))
        assert not found, (p.name, found)


def test_reconstruction_is_stated_once(page):
    # 市場ごとに1回（米国・日本。Issue #54）
    assert page.count("後から当てはめた再現") == 2
    assert "準備中" not in page


def test_per_column_of_japan_names_the_price_date(page):
    assert "PER<br>決算期末の<br>株価" in page


def test_attribution_is_verbatim(page):
    meta = json.loads((ROOT / "data" / "picks_japan.meta.json").read_text(encoding="utf-8"))
    plain = html_mod.unescape(re.sub(r"<[^>]+>", "", page))
    assert meta["attribution"] in plain


def price_row(date, close, spy, segment="0", point=None):
    return {"point": point or date[:7], "price_date": date, "close_split_adjusted": str(close),
            "spy_close": str(spy), "segment": segment}


PICK = {"cohort_year": "2013", "as_of": "2013-04-30"}


def test_price_line_stops_at_a_segment_break():
    rows = [price_row("2013-04-29", 10, 100, point="2013-04"), price_row("2013-06-28", 12, 110),
            price_row("2013-09-30", 3, 120, "1"), price_row("2013-12-31", 4, 130, "1")]
    company, spy, broken = site_picks.price_path(rows, PICK)
    assert company == [("2013-04-29", 100.0), ("2013-06-28", 120.0)]
    assert [round(v) for _, v in spy] == [100, 110, 120, 130]
    assert broken == "2013-09-30"
    html = site_picks.price_figures(rows, {**PICK, "ftd_symbol": "AAA", "company_name": "A"})
    assert "+20.0%" in html and "+10.0%" in html  # 指数も同じ終点まで
    assert "-60.0%" not in html and "+30.0%" not in html


def test_segment_break_before_the_selection_is_not_a_break():
    rows = [price_row("2012-12-31", 50, 90), price_row("2013-04-29", 10, 100, "1", "2013-04"),
            price_row("2013-06-28", 15, 100, "1")]
    company, _spy, broken = site_picks.price_path(rows, PICK)
    assert company[-1][1] == 150.0 and broken is None


def test_price_base_is_not_taken_from_far_after_the_selection():
    assert site_picks.price_path([price_row("2014-06-30", 10, 100)], PICK) is None


def test_prereg_per_median_is_not_published(out, data):
    # 検証の年の中央値は Yahoo の株価も使った値
    pick = data["us_years"]["2011"][0]
    assert pick["per_basis"] == "backtest"
    text = (out / site_picks.us_path(pick)).read_text(encoding="utf-8")
    assert f"{float(pick['per_median']):.1f}倍以下" not in text and "低いほうの半分" in text


def test_history_uses_the_values_known_at_the_selection():
    rows = [{"kind": "april", "cohort_year": "2013", "as_of": "2013-04-30", "fy_end": "2012-12-31", "roe": "1"},
            {"kind": "april", "cohort_year": "2015", "as_of": "2015-04-30", "fy_end": "2012-12-31", "roe": "2"},
            {"kind": "april", "cohort_year": "2015", "as_of": "2015-04-30", "fy_end": "2014-12-31", "roe": "3"}]
    got = site_picks.history_for(rows, {"kind": "april", "cohort_year": "2013"})
    assert [r["roe"] for r in got] == ["1", "3"]


def test_japan_data_matches_its_own_meta():
    meta = json.loads((ROOT / "data" / "picks_japan.meta.json").read_text(encoding="utf-8"))
    assert len(JP) == meta["n_pass"]
    history = read_csv("picks_japan_history.csv")
    for r in JP:
        mine = [h for h in history if h["sec_code"] == r["sec_code"]]
        assert len(mine) == int(r["ni_periods"]), r["sec_code"]
        assert mine[-1]["period_end_month"] == r["period_end"][:7]


def test_period_months_go_back_one_year_each():
    assert build_picks_japan.period_months("2026-02-28", 3) == ["2026-02", "2025-02", "2024-02"]


def test_incomplete_screen_is_not_published(tmp_path):
    (tmp_path / "summary.json").write_text(
        json.dumps({"complete": False, "incomplete_reasons": ["x"]}), encoding="utf-8")
    with pytest.raises(ValueError):
        build_picks_japan.build(str(tmp_path), "unused", str(tmp_path))


def chart(svg_page, title):
    figure = re.search(rf"<figcaption>{title}[^<]*</figcaption>.*?</svg>", svg_page, flags=re.S)[0]
    ticks = {int(y): float(x) for x, y in re.findall(r'class="x-tick" x="([\d.]+)"[^>]*>(\d{4})<', figure)}
    return figure, ticks


@pytest.mark.parametrize("title", ["ROE", "負債÷自己資本", "純利益"])
def test_fiscal_points_sit_on_their_year_ticks(out, data, title):
    # KO の 2011年選定: 表の決算期「2010-12」の点は、目盛り 2010 の位置にある
    page = (out / "company" / "us-21344-2011.html").read_text(encoding="utf-8")
    figure, ticks = chart(page, title)
    if title == "純利益":
        marks = [(float(x) + float(w) / 2, label) for x, w, label in
                 re.findall(r'<rect class="bar" x="([\d.]+)" y="[\d.]+" width="([\d.]+)"[^>]*><title>([^<]+)<', figure)]
    else:
        marks = [(float(x), label) for x, label in
                 re.findall(r'<circle class="dot" cx="([\d.]+)"[^>]*><title>([^<]+)<', figure)]
    years = {int(label[:4]): x for x, label in marks}
    assert 2010 in years and 2010 in ticks
    for year, x in years.items():
        if year in ticks:
            assert abs(x - ticks[year]) <= 0.15, (year, x, ticks[year])
    assert f"<th scope=\"row\">2010-12</th>" in page


def test_year_detail_says_it_is_a_reconstruction(out):
    page = (out / "company" / "us-21344-2011.html").read_text(encoding="utf-8")
    assert "2011年4月末の書類に条件を後から当てはめた再現" in page
    assert "SEC が公開する株価から計算した参考値" in page and "条件の線" not in page


def test_condition_values_are_right_aligned(out):
    page = (out / "company" / "us-21344-2011.html").read_text(encoding="utf-8")
    table = re.search(r"<table class=conditions>.*?</table>", page, flags=re.S)[0]
    assert table.count("<td class=num>") == 2 * table.count('<th scope="row">')


@pytest.mark.parametrize("value, text", [(0, "0"), (0.5, "0.5"), (12.5, "12.5"), (0.0025, "0.0025"),
                                          (2500.0, "2,500"), (1500000.0, "1,500,000"), (-5.0, "-5")])
def test_tick_labels(value, text):
    assert site_picks.tick(value) == text


def test_price_line_is_not_drawn_across_a_long_gap():
    rows = [price_row("2013-04-29", 10, 100, point="2013-04"), price_row("2013-06-28", 11, 101),
            price_row("2016-06-30", 12, 102), price_row("2016-09-30", 13, 103)]
    html = site_picks.price_figures(rows, {**PICK, "ftd_symbol": "AAA", "company_name": "A"})
    assert html.count('<polyline class="series" ') == 2


@pytest.mark.parametrize("rows, reason", [
    ([], "選定した時期の株価がデータに無い"),
    ([price_row("2013-04-29", 10, 100, point="2013-04")], "選定より後の株価がデータに無い"),
    ([price_row("2013-04-29", 10, 100, point="2013-04"), price_row("2013-06-28", 2, 101, "1")],
     "選定の直後に分割や会社の分離などがあり"),
])
def test_missing_price_chart_says_why(rows, reason):
    assert reason in site_picks.price_figures(rows, {**PICK, "ftd_symbol": "AAA", "company_name": "A"})


def test_years_are_a_single_column_in_order():
    css = (ROOT / "site" / "style.css").read_text(encoding="utf-8")
    assert "grid-auto-flow" not in css and ".pick-years {" not in css


# ---------- 借入の総額を確かめた会社（データ修正 #79 の取り込み） ----------


def csv_rows(name):
    with open(ROOT / "data" / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_no_partial_debt_is_shown_for_companies_under_the_debt_rule():
    assert not [(r["cohort_year"], r["ticker"]) for r in US
                if r["financial_debt_rule_skipped"] == "0" and "(partial)" in r["debt_tag"]]
    assert not [r for r in csv_rows("picks_us_history.csv") if "(partial)" in r["debt_tag"] and r["debt_to_equity"]]


def test_history_of_checked_companies_uses_only_checked_totals():
    totals = {(r["cik"], r["fy_end"]): r for r in csv_rows("us_debt_checked.csv")}
    ciks = {cik for cik, _ in totals}
    for h in csv_rows("picks_us_history.csv"):
        if h["cik"] not in ciks:
            continue
        total = totals.get((h["cik"], h["fy_end"]))
        if total and total["filed"] <= h["as_of"]:
            assert int(h["debt_usd"]) == int(total["debt_usd"]), (h["cik"], h["fy_end"], h["as_of"])
        else:
            assert h["debt_usd"] == "", (h["cik"], h["fy_end"], h["as_of"])


def test_detail_shows_the_same_debt_ratio_as_the_conditions():
    data = site_picks.load(str(ROOT / "data"))
    for row in US:
        if row["debt_tag"] != "balance_sheet_checked":
            continue
        history = site_picks.history_for(data["us_history"][row["cik"]], row)
        at_ref = next(h for h in history if h["fy_end"] == row["ref_fy_end"])
        assert abs(float(at_ref["debt_to_equity"]) - float(row["debt_to_equity"])) < 1e-4, row["ticker"]


def test_no_listed_company_is_over_the_debt_line():
    over = [(r["cohort_year"], r["ftd_symbol"]) for r in US
            if r["financial_debt_rule_skipped"] == "0" and float(r["debt_to_equity"]) > float(r["debt_to_equity_median"]) + 5e-5]
    assert over == []


def test_verification_years_list_the_recalculated_selection():
    recalc = {(r["cohort_year"], r["cik"]) for r in csv_rows("recalc_us_picks.csv")}
    shown = {(r["cohort_year"], r["cik"]) for r in US if r["in_prereg_test"] == "1"}
    assert shown == recalc
    for r in csv_rows("recalc_us_cohorts.csv"):
        if r["stage"] == "4_by_reason" and r["window_years"] == "5":
            assert sum(y == r["cohort_year"] for y, _ in shown) == int(r["n_b_pass"])


def test_detail_says_what_happened_afterwards():
    data = site_picks.load(str(ROOT / "data"))
    events = {"1": {"category": "acquired", "event_date": "2017-12-29", "dividend_cik": ""},
              "2": {"category": "bankrupt", "event_date": "2023-03-17", "dividend_cik": ""},
              "3": {"category": "continued", "event_date": "", "dividend_cik": "1"},
              "4": {"category": "continued", "event_date": "", "dividend_cik": ""}}

    def after(cik, as_of="2013-04-30"):
        return site_picks.aftermath(events, {"cik": cik, "as_of": as_of})

    assert after("1") == "その後: 2017年12月、買収・合併などで上場を終えた"
    assert after("2") == "その後: 2023年3月、経営破綻した（倒産手続き）"
    assert after("3") == "その後: 後継の持株会社が2017年12月、買収・合併などで上場を終えた"
    assert after("4") == after("5") == after("1", "2018-04-30") == ""
    gone = [r for rows in data["us_years"].values() for r in rows
            if data["us_events"].get(r["cik"], {}).get("category") in ("acquired", "bankrupt")
            and data["us_events"][r["cik"]]["event_date"] > r["as_of"]]
    assert gone
    for r in gone:
        assert site_picks.aftermath(data["us_events"], r) in site_picks.us_detail(data, r)


def test_published_prices_stop_when_the_company_stopped_trading():
    ended = {r["cik"]: r["event_date"] for r in csv_rows("recalc_events.csv")
             if r["category"] in ("acquired", "bankrupt") and r["event_date"]}
    late = [(r["cik"], r["price_date"]) for r in csv_rows("picks_us_prices.csv")
            if r["cik"] in ended and r["price_date"] > ended[r["cik"]]]
    assert late == []


def test_financial_company_shows_its_ratio_as_outside_the_condition():
    data = site_picks.load(str(ROOT / "data"))
    row = next(r for r in data["us_latest"] if r["ticker"] == "ATLC")
    value, line = site_picks.us_conditions(row)[1][1:]
    assert value == f"{float(row['debt_to_equity']):.2f}倍" and "当てはめない" in line
    assert "負債÷自己資本・条件の対象外" in site_picks.us_detail(data, row)
    partial = next(r for r in US if r["financial_debt_rule_skipped"] == "1" and not r["debt_to_equity"])
    assert site_picks.us_conditions(partial)[1][1] == "—"
    assert "負債の値が提出書類から取れない" in site_picks.us_detail(data, partial)
