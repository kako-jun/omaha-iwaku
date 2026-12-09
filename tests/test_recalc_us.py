"""直した計算（Issue #69）の純粋関数。ネットワーク・キャッシュ無し。"""
from datetime import date

import pytest

import recalc_us as r

F = date(2012, 4, 30)
E = date(2017, 4, 28)
INDEX = {"dates": [date(2012, 5, 1), date(2014, 1, 2), E], "adj": [100.0, 125.0, 150.0]}
RAW = {date(2012, 5, 1): 10.0, date(2013, 12, 31): 20.0}


def run(event=None, mode="reason", variant="", acq=None, raw=RAW, rates=(), splits=()):
    return r.ftd_return(raw, list(splits), list(rates), F, E, event, mode, variant, INDEX, acq)


def test_bankrupt_is_zero_only_by_reason():
    ev = {"category": "bankrupt", "date": date(2014, 1, 2)}
    assert run(ev)["ret"] == pytest.approx(-1.0)
    assert run(ev, mode="last")["ret"] == pytest.approx(1.0)


def test_acquisition_uses_consideration_or_last_price():
    ev = {"category": "acquired", "date": date(2014, 1, 2)}
    assert run(ev, acq=25.0)["ret"] == pytest.approx(1.5)
    unverified = run(ev)
    assert unverified["ret"] == pytest.approx(1.0) and not unverified["verified"]


def test_proceeds_to_index_variant():
    ev = {"category": "acquired", "date": date(2014, 1, 2)}
    assert run(ev, variant="to_index")["ret"] == pytest.approx(2.0 * 150 / 125 - 1)


def test_event_after_horizon_is_ignored():
    raw = {date(2012, 5, 1): 10.0, date(2017, 4, 27): 30.0}
    out = run({"category": "bankrupt", "date": date(2019, 1, 1)}, raw=raw)
    assert out["ret"] == pytest.approx(2.0) and out["exit"] == ""


def test_gap_without_event_is_unknown_and_can_be_zeroed():
    out = run()
    assert out["gap"] and out["exit"] == "unknown" and out["ret"] == pytest.approx(1.0)
    assert run(variant="unknown_zero")["ret"] == pytest.approx(-1.0)


def test_no_price_near_formation():
    assert run(raw={date(2013, 1, 2): 10.0}) is None


def test_split_is_adjusted():
    raw = {date(2012, 5, 1): 10.0, date(2017, 4, 27): 15.0}
    splits = [(date(2014, 1, 1), date(2014, 1, 2), 2.0)]
    assert run(raw=raw, splits=splits)["ret"] == pytest.approx(2.0)


def test_dividend_rates_prefers_annual_and_first_filing():
    facts = [{"start": "2012-01-01", "end": "2012-12-31", "val": 1.0, "filed": "2013-02-01"},
             {"start": "2012-01-01", "end": "2012-12-31", "val": 0.5, "filed": "2015-02-01"},
             {"start": "2012-01-01", "end": "2012-03-31", "val": 0.2, "filed": "2012-05-01"},
             {"start": "2014-01-01", "end": "2014-03-31", "val": 0.3, "filed": "2014-05-01"}]
    assert r.dividend_rates(facts) == [(date(2012, 12, 31), 1.0), (date(2014, 3, 31), 1.2)]


def test_reinvest_factor():
    dates = [date(2012, 6, 29), date(2012, 9, 28)]
    prices = {d: 10.0 for d in dates}
    f = r.reinvest_factor([(date(2012, 12, 31), 0.4)], prices, dates, date(2012, 5, 1), date(2012, 9, 30))
    assert f == pytest.approx(1.01 ** 2)


def test_partial_debt_is_not_used():
    snaps = {1: {"debt": 5.0, "debt_tag": "SeniorNotes(partial)", "end": date(2020, 12, 31)},
             2: {"debt": 5.0, "debt_tag": "LongTermDebt", "end": date(2020, 12, 31)},
             3: {"debt": 5.0, "debt_tag": "NotesPayable(partial)", "end": date(2020, 12, 31)}}
    checked = {(3, "2020-12-31"): (9.0, date(2021, 2, 1))}
    out = r.total_debt_snaps(snaps, checked, date(2021, 4, 30))
    assert [out[c]["debt"] for c in (1, 2, 3)] == [None, 5.0, 9.0]


def test_load_events_rejects_unknown_category(tmp_path):
    p = tmp_path / "e.csv"
    p.write_text("cik,category,event_date,yahoo_ticker,ftd_symbols,cash_per_share,stock_ratio,stock_symbol\n"
                 "1,gone,,,,,,\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        r.load_events(str(p))


def test_calendar_context_matches_frozen_for_april():
    import prereg_simulation as psim
    from datetime import timedelta
    days = [date(2010, 12, 1) + timedelta(days=i) for i in range(0, 6200, 1)]
    index = {"dates": days, "adj": [100.0 + i * 0.01 for i in range(len(days))]}
    a = r.calendar_context(index, r.fdate(2012), date(2027, 1, 1))
    b = psim.trading_calendar_context(index, 2012, date(2027, 1, 1))
    assert (a["F_eff"], a["E"], a["reached"], a["a_ret"]) == (b["F_eff"], b["E"], b["reached"], b["a_ret"])


def test_quarter_starts():
    got = r.quarter_starts(date(2011, 4, 30), date(2012, 1, 31))
    assert got == [date(2011, 4, 30), date(2011, 7, 31), date(2011, 10, 31), date(2012, 1, 31)]


def test_series_cutoff():
    rows = [(date(2015, 2, 1), "10-K", "", "", ""), (date(2016, 11, 1), "10-Q", "", "", ""),
            (date(2016, 12, 6), "8-K", "2.01,3.01,5.01,9.01", "", "")]
    assert r.series_cutoff(rows) == date(2016, 12, 16)
    assert r.series_cutoff(rows[:2]) == date(2017, 3, 31)
    assert r.series_cutoff([]) is None


def test_spin_is_not_counted_twice():
    splits = [(date(2015, 2, 12), date(2015, 2, 16), 2.0), (date(2016, 1, 4), date(2016, 1, 5), 2.0)]
    assert r.drop_spin_splits(splits, [date(2015, 2, 9)]) == splits[1:]


def test_paid_fills_periods_without_declared():
    a, b = date(2012, 12, 31), date(2013, 12, 31)
    assert r.merge_rates([(a, 1.0)], [(a, 0.9), (b, 1.2)]) == [(a, 1.0), (b, 1.2)]
