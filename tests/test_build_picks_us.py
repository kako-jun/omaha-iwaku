"""scripts/build_picks_us.py（Issue #66: 選定銘柄の再現）のテスト。ネットワークには出ない。架空の小さなデータで手計算する。

観点
  name_ok: FTD の略した社名を通し、別の会社を落とす
  month_end_round / companyfacts_records / pick_filed_eps: 月末丸め、提出日の範囲、形成日より後の提出を使わない
  分割: XBRL で裏付けた比だけ補正、裏付けの無い 2 倍以上の段差は保留、同じ比を 2 回使わない
  EPS の基準: 提出後の分割だけ割る、提出日が段差をまたぐ・保留の段差は判定不能
  b_stage / history_rows / check_rows
  手で確かめた上書き: 記号の再利用、分割、会社分離の境目、実際の値動き、事前登録の構成への復帰
  出力列: Yahoo 由来になりうる値の列が無い
  Sec: sec.gov 以外へ送らない、403 は 1 回で中止し User-Agent を出さない
  data/: 社数の一致（生成済みのとき）
"""
import csv
import os
import urllib.error
from datetime import date
from fractions import Fraction

import pytest

import build_picks_us as bp

D = date.fromisoformat


@pytest.mark.parametrize("sec, ftd, ok", [
    ("US BANCORP", "U S BANCORP DEL", True),
    ("LPL Financial Holdings Inc.", "LPL FINL HLDGS INC", True),
    ("Apple Inc.", "APPLE INC;COM NPV", True),
    ("PNC FINANCIAL SERVICES GROUP, INC.", "PNC FINL SVCS GRP,INC(THE)", True),
    ("United States Steel Corp", "SPDR GOLD TRUST", False),
    ("Apple Inc.", "", False),
    ("Bancorp, Inc.", "THE BANCORP BANK", True),          # 社名の全単語が除外語
    ("Bancorp, Inc.", "BANCORPSOUTH INC", False),
    ("Bancorp, Inc.", "US BANCORP DEL", False),
])
def test_name_ok(sec, ftd, ok):
    assert bp.name_ok(sec, ftd) is ok


@pytest.mark.parametrize("d, want", [
    ("2025-09-27", "2025-09-30"), ("2025-10-04", "2025-09-30"), ("2026-01-03", "2025-12-31"),
])
def test_month_end_round(d, want):
    assert bp.month_end_round(D(d)) == D(want)


def test_companyfacts_records_filters():
    def f(val, filed, end, start=None, form="10-K"):
        r = {"val": val, "filed": filed, "end": end, "form": form, "accn": "x"}
        if start:
            r["start"] = start
        return r
    facts = {"facts": {"us-gaap": {
        "NetIncomeLoss": {"units": {"USD": [
            f(10, "2026-11-01", "2026-09-26", "2025-09-28"),
            f(3, "2026-11-01", "2026-09-26", "2026-06-28"),
            f(9, "2025-11-01", "2025-09-27", "2024-09-29"),
            f(8, "2026-12-20", "2026-09-26", "2025-09-28"),
            f(7, "2026-11-01", "2026-09-26", "2025-09-28", form="10-Q"),
        ]}},
        "Assets": {"units": {"USD": [f(100, "2026-11-01", "2026-09-26")]}},
    }}}
    got = bp.companyfacts_records(facts, D("2026-09-30"), D("2026-12-08"))
    assert [(r[2], r[3], r[4], r[5]) for r in got] == [
        ("Assets", 20260930, "0", 100.0), ("NetIncomeLoss", 20260930, "4", 10.0)]


def test_pick_filed_eps_ignores_later_filing():
    rows = [(20241231, 20250215, 5.0), (20241231, 20260215, 2.5), (20231231, 20240215, 4.0)]
    assert bp.pick_filed_eps(rows, D("2024-12-31"), D("2025-04-30")) == (5.0, D("2025-02-15"))
    assert bp.pick_filed_eps(rows, D("2022-12-31"), D("2025-04-30")) == (None, None)


def _steps(*obs):
    return bp.price_steps([(D(d), p) for d, p in obs])


def test_split_applied_only_when_xbrl_supports():
    steps = _steps(("2024-03-28", 200.0), ("2024-06-28", 105.0))
    assert bp.classify_steps(steps, [], []) == ([], [])                       # 2 倍未満で裏付け無し: 何もしない
    splits, holds = bp.classify_steps(steps, [(D("2024-06-10"), 2.0)], [])
    assert holds == [] and [r for *_x, r in splits] == [2.0]
    assert bp.adjusted_close(200.0, D("2024-03-28"), splits) == 100.0
    assert bp.adjusted_close(105.0, D("2024-06-28"), splits) == 105.0


def test_big_unsupported_step_is_held():
    steps = _steps(("2024-03-28", 800.0), ("2024-06-28", 100.0))
    splits, holds = bp.classify_steps(steps, [], [])
    assert splits == [] and holds == [(D("2024-03-28"), D("2024-06-28"))]
    assert bp.segment_of(D("2024-03-28"), holds) == 0
    assert bp.segment_of(D("2024-06-28"), holds) == 1


def test_split_supported_by_share_count():
    steps = _steps(("2024-03-28", 10.0), ("2024-06-28", 98.0))              # 1 対 10 の併合
    splits, holds = bp.classify_steps(steps, [], [(D("2024-02-01"), 1000.0), (D("2024-08-01"), 101.0)])
    assert holds == [] and splits[0][2] == pytest.approx(0.1)


def test_same_ratio_not_used_twice():
    steps = _steps(("2024-03-28", 200.0), ("2024-06-28", 101.0), ("2024-09-30", 52.0))
    splits, holds = bp.classify_steps(steps, [(D("2024-06-10"), 2.0)], [])
    assert len(splits) == 1 and splits[0][1] == D("2024-06-28")


def test_split_supported_by_restated_eps():
    steps = _steps(("2016-01-14", 78.44), ("2016-03-15", 43.85))            # 2 倍未満でもタグ・株数が無い分割
    rows = [(20151031, 20151222, 2.54), (20151031, 20161221, 1.27)]
    splits, holds = bp.classify_steps(steps, [], [], rows)
    assert holds == [] and splits[0][2] == 2


def test_non_split_evidence_is_ignored():
    steps = _steps(("2020-01-14", 40.0), ("2020-03-17", 24.0))
    assert bp.classify_steps(steps, [(D("2019-12-31"), 1.6228)], [])[0] == []          # 交換比率
    assert bp.classify_steps(steps, [], [(D("2019-10-31"), 100.0), (D("2021-02-01"), 150.0)])[0] == []   # 間が空く
    up = _steps(("2023-09-28", 100.0), ("2023-12-14", 153.0))
    assert bp.classify_steps(up, [(D("2025-01-02"), 2.0)], []) == ([], [])            # 値上がりに将来の分割を当てない


def test_market_crash_is_not_taken_for_a_split():
    steps = _steps(("2020-01-14", 43.5), ("2020-03-19", 29.0), ("2020-10-14", 55.7), ("2020-12-22", 40.4))
    market = {D("2020-01-14"): 327.0, D("2020-03-19"): 240.0, D("2020-10-14"): 348.0, D("2020-12-22"): 367.0}
    splits, holds = bp.classify_steps(steps, [(D("2020-10-12"), 1.5)], [], (), market)
    assert holds == [] and [(d1, r) for _d0, d1, r in splits] == [(D("2020-12-22"), 1.5)]


def test_drop_excursions():
    obs = [(D("2016-10-04"), 100.0), (D("2016-10-06"), 50.0), (D("2016-10-07"), 101.0), (D("2016-10-11"), 50.0),
           (D("2016-12-30"), 48.0)]
    assert [p for _d, p in bp.drop_excursions(obs)] == [100.0, 101.0, 50.0, 48.0]


def test_series_does_not_mix_other_securities():
    days = [D("2011-03-31"), D("2012-09-28"), D("2013-03-28")]
    ftd = type("F", (), {})()
    ftd.px = {"OLD": {days[0]: 50.0, days[2]: 30.0}, "NEW": {days[1]: 21.0, days[2]: 22.0},
              "PREF": {D("2013-04-01"): 25.0}}
    ftd.desc = {s: {d: "ACME HOLDINGS" for d in v} for s, v in ftd.px.items()}
    c = bp.Companies(ftd, {1: {"name": "Acme", "tickers": ["NEW", "PREF"]}}, {}, {1: [(20110101, "OLD")]})
    assert {d: v[1] for d, v in c.series(1).items()} == {days[0]: "OLD", days[1]: "NEW", days[2]: "NEW"}


def test_eps_basis():
    split = [(D("2025-03-31"), D("2025-04-15"), 2.0)]
    assert bp.eps_basis(10.0, D("2025-02-15"), D("2025-04-30"), split, []) == 5.0
    assert bp.eps_basis(10.0, D("2025-04-20"), D("2025-04-30"), split, []) == 10.0     # 提出前の分割は反映済み
    assert bp.eps_basis(10.0, D("2025-04-10"), D("2025-04-30"), split, []) is None     # どちら側か分からない
    assert bp.eps_basis(10.0, D("2025-02-15"), D("2025-04-30"), [], [(D("2025-03-01"), D("2025-03-20"))]) is None


def test_b_stage_uses_pool_median():
    r = lambda per, priced=True: {"priced": priced, "per": None if per is None else Fraction(per)}
    results = {1: r(10), 2: r(20), 3: r(30), 4: r(None), 5: r(5, priced=False)}
    per_med, b = bp.b_stage({c: None for c in results}, {1, 2, 3, 4, 5}, results)
    assert per_med == 20 and b == [1, 2]


def test_history_rows_point_in_time():
    recs = []
    for y in range(2019, 2027):
        filed, end = (y + 1) * 10000 + 215, y * 10000 + 1231
        recs += [(filed, "a", "NetIncomeLoss", end, "4", 10.0), (filed, "a", "StockholdersEquity", end, "0", 100.0)]
    rows = bp.history_rows(sorted(recs), D("2025-04-30"))
    assert [r["fy_end"][:4] for r in rows] == ["2020", "2021", "2022", "2023", "2024"]
    assert rows[-1]["roe"] == pytest.approx(0.1) and rows[-1]["debt_to_equity"] == ""


def test_check_rows_reports_mismatch():
    mine = [{"cohort_year": 2011, "window_years": 5, "version": "i", "n_portfolio": 24, "port_return": 0.5,
             "n_population": 805, "n_a_pass": 56, "n_pool": 453, "per_median": 18.9}]
    prereg = [{"cohort_year": "2011", "window_years": "5", "version": "i", "status": "ok", "n_portfolio": "25",
               "port_return": "0.5001", "n_population": "805", "n_a_pass": "56", "n_pool": "453",
               "per_median": "18.9"}]
    (row,) = bp.check_rows(mine, prereg)
    assert (row["n_match"], row["return_match"]) == (0, 1)


def test_committed_columns_have_no_yahoo_values():
    cols = (set(bp.PICK_FIELDS) | set(bp.HISTORY_FIELDS) | set(bp.PER_FIELDS) | set(bp.PRICE_FIELDS)
            | set(bp.TRACK_FIELDS) | set(bp.COVERAGE_FIELDS))
    assert not cols & {"per", "eps", "adj", "price", "return", "ret", "yahoo_close"}


def _sec(tmp_path):
    ua = tmp_path / "ua"
    ua.write_text("secret-agent-string\n")
    return bp.Sec(str(ua))


def test_sec_refuses_other_hosts(tmp_path):
    for url in ("https://query1.finance.yahoo.com/x", "https://sec.gov.example.com/x", "http://www.sec.gov/x"):
        with pytest.raises(SystemExit):
            _sec(tmp_path).get(url)


def test_sec_403_stops_once_without_leaking_agent(tmp_path, monkeypatch):
    sec = _sec(tmp_path)
    calls = []

    def fake_open(req, timeout):
        calls.append(req)
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
    monkeypatch.setattr(sec._op, "open", fake_open)
    monkeypatch.setattr(bp.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit) as e:
        sec.get("https://www.sec.gov/x")
    assert len(calls) == 1 and "secret-agent" not in str(e.value)


def test_committed_picks_match_published_counts():
    """生成済みの data/ の社数が、検証の年は直した計算、coverage はどの年も一覧と同じであること。"""
    path = os.path.join(bp.DATA, "picks_us.csv")
    if not os.path.exists(path):
        pytest.skip("data/picks_us.csv が無い")
    with open(path, encoding="utf-8") as f:
        picks = list(csv.DictReader(f))
    with open(os.path.join(bp.DATA, "picks_us_coverage.csv"), encoding="utf-8") as f:
        cover = list(csv.DictReader(f))
    for c in cover:
        n = sum(1 for p in picks if p["kind"] == c["kind"] and p["cohort_year"] == c["cohort_year"])
        assert n == int(c["n_picks"])
    selected, cohorts = bp.load_recalc()
    assert sorted(cohorts) == bp.VERIFY_YEARS
    for y, ciks in selected.items():
        assert {int(p["cik"]) for p in picks if p["kind"] == "april" and p["cohort_year"] == str(y)} == ciks


@pytest.mark.parametrize("cik, symbol, day, excluded", [
    (1373670, "BIOF", "2012-01-03", True), (1373670, "BIOF", "2026-11-12", True), (1373670, "GRBK", "2026-11-11", False),
    (1593538, "NAVI", "2011-04-25", True), (1593538, "NAVI", "2014-06-16", False),
    (1531152, "BJ", "2011-10-13", True), (1531152, "BJ", "2018-06-29", False),
])
def test_symbol_excluded(cik, symbol, day, excluded):
    assert bp.symbol_excluded(cik, symbol, D(day)) is excluded


class FakeFtd:
    def __init__(self, rows):
        self.px, self.desc = {}, {}
        for symbol, day, price, desc in rows:
            self.px.setdefault(symbol, {})[D(day)] = price
            self.desc.setdefault(symbol, {})[D(day)] = desc


def test_old_symbol_is_not_used_after_current_symbol_ends():
    """昔の記号は改称前だけ。現行の記号の最後の日より後の行は、記号の再利用で別会社になる。"""
    ftd = FakeFtd([("OLD", "2020-01-02", 10.0, "ACME CORP"), ("NEW", "2021-01-04", 11.0, "ACME CORP"),
                   ("OLD", "2022-01-03", 0.1, "ACME BIOFUELS INC")])
    co = bp.Companies(ftd, {1: {"name": "Acme Corp", "tickers": ["NEW"]}}, {}, {1: [(20190101, "OLD")]})
    assert sorted(co.series(1)) == [D("2020-01-02"), D("2021-01-04")]


def test_override_steps_replaces_hold_with_split():
    hold = (D("2015-10-13"), D("2015-12-14"))
    splits, holds = bp.override_steps(1299709, [], [hold])
    assert [(d1, r) for _d0, d1, r in splits] == [(D("2015-11-18"), 4.0)] and holds == []
    assert bp.adjusted_close(140.0, D("2015-10-13"), splits) == 35.0


def test_override_steps_keeps_distant_automatic_split():
    auto = [(D("2025-03-21"), D("2025-03-24"), 1.5), (D("2026-07-17"), D("2026-07-20"), 1.5)]
    splits, _holds = bp.override_steps(913760, auto, [])
    assert [d1 for _d0, d1, _r in splits] == [D("2023-11-27"), D("2025-03-24"), D("2026-03-23"), D("2026-07-20")]


def test_real_move_is_not_held():
    hold = (D("2020-01-10"), D("2020-03-13"))
    assert bp.override_steps(45012, [], [hold]) == ([], [])
    assert bp.override_steps(1, [], [hold]) == ([], [hold])


def test_spinoff_cuts_segment_without_hiding_per():
    """会社分離は価格の境目にするが、保留（PER を判定しない）にはしない。"""
    breaks = bp.segment_breaks(3453, [])
    assert [bp.segment_of(D(d), breaks) for d in ("2012-06-29", "2012-07-05")] == [0, 1]
    assert bp.override_steps(3453, [], []) == ([], [])


def test_restore_rows_recomputes_only_version_i():
    rows = [{"version": v, "status": "ok", "window_years": 5, "n_portfolio": 1, "port_return": Fraction(1)}
            for v in ("i", "ii")]
    out = bp.restore_rows(rows, [{5: (Fraction(1), False)}, {5: (Fraction(3), False)}], {5: Fraction(0)})
    assert (out[0]["n_portfolio"], out[0]["port_return"]) == (2, 2)
    assert out[1] == rows[1]


def test_committed_data_matches_prereg_including_2012():
    with open(os.path.join(bp.DATA, "picks_us_check.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows and all(r["n_match"] == "1" and r["return_match"] == "1" for r in rows)
    assert [r["n_portfolio_repro"] for r in rows if r["cohort_year"] == "2012"] == ["34", "34"]


def test_checked_debt_replaces_only_matching_period_filed_in_time():
    snaps = {1: {"end": D("2025-12-31"), "debt": 1.0, "debt_tag": "NotesPayable (partial)"},
             2: {"end": D("2026-12-31"), "debt": 2.0, "debt_tag": "NotesPayable (partial)"}}
    checked = {(1, "2025-12-31"): (9.0, D("2026-02-01")), (2, "2025-12-31"): (9.0, D("2026-02-01"))}
    out = bp.apply_checked_debt(snaps, checked, D("2026-04-30"))
    assert (out[1]["debt"], out[1]["debt_tag"]) == (9.0, bp.CHECKED_TAG)
    assert out[2]["debt"] == 2.0 and snaps[1]["debt"] == 1.0
    assert bp.apply_checked_debt(snaps, checked, D("2026-01-31"))[1]["debt"] == 1.0
    rows = [{"fy_end": "2025-12-31", "equity_usd": 18, "debt_usd": 1, "debt_to_equity": 0.1},
            {"fy_end": "2024-12-31", "equity_usd": 18, "debt_usd": 1, "debt_to_equity": 0.1}]
    rows = bp.checked_history(rows, 1, checked, D("2026-04-30"))
    assert (rows[0]["debt_usd"], rows[0]["debt_to_equity"]) == (9, 0.5)
    assert (rows[1]["debt_usd"], rows[1]["debt_to_equity"]) == ("", "")


def test_latest_picks_have_no_partial_debt():
    with open(os.path.join(bp.DATA, "picks_us.csv"), encoding="utf-8") as f:
        latest = [r for r in csv.DictReader(f) if r["kind"] == "latest"]
    assert latest and not [r["company_name"] for r in latest if "partial" in r["debt_tag"]]
