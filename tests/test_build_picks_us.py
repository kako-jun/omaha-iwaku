"""scripts/build_picks_us.py（Issue #66: 選定銘柄の再現）のテスト。ネットワークには出ない。架空の小さなデータで手計算する。

観点
  month_end_round: FSDS と同じ月末丸め（15 日以前は前月末、年またぎ）
  companyfacts_records: 提出日の範囲、10-K 系だけ、通期の期間、時点の値
  b_stage: PER の中央値（価格が取れた母集団全体）以下の A 段通過だけ
  history_rows: 形成日より後の提出を使わない、5 期の窓
  check_rows: 社数・成績の一致と不一致をそのまま出す
  出力列: 株価・銘柄別リターン・EPS の列が無い
  sec_download: 403 は 1 回で中止
"""
import types
from datetime import date
from fractions import Fraction

import pytest

import build_picks_us as bp


@pytest.mark.parametrize("d, want", [
    (date(2025, 9, 27), date(2025, 9, 30)),
    (date(2025, 10, 4), date(2025, 9, 30)),
    (date(2026, 1, 3), date(2025, 12, 31)),
    (date(2024, 2, 29), date(2024, 2, 29)),
])
def test_month_end_round(d, want):
    assert bp.month_end_round(d) == want


def test_companyfacts_records_filters():
    def f(val, filed, end, start=None, form="10-K"):
        r = {"val": val, "filed": filed, "end": end, "form": form, "accn": "x"}
        if start:
            r["start"] = start
        return r
    facts = {"facts": {"us-gaap": {
        "NetIncomeLoss": {"units": {"USD": [
            f(10, "2026-11-01", "2026-09-26", "2025-09-28"),
            f(3, "2026-11-01", "2026-09-26", "2026-06-28"),               # 四半期
            f(9, "2025-11-01", "2025-09-27", "2024-09-29"),               # FSDS の範囲内
            f(8, "2026-12-20", "2026-09-26", "2025-09-28"),               # as_of より後
            f(7, "2026-11-01", "2026-09-26", "2025-09-28", form="10-Q"),
        ]}},
        "Assets": {"units": {"USD": [f(100, "2026-11-01", "2026-09-26")]}},
    }}}
    got = bp.companyfacts_records(facts, date(2026, 9, 30), date(2026, 12, 8))
    assert [(r[2], r[3], r[4], r[5]) for r in got] == [
        ("Assets", 20260930, "0", 100.0), ("NetIncomeLoss", 20260930, "4", 10.0)]


def test_b_stage_uses_pool_median():
    r = lambda per, priced=True: {"priced": priced, "per": None if per is None else Fraction(per)}
    results = {1: r(10), 2: r(20), 3: r(30), 4: r(None), 5: r(5, priced=False)}
    per_med, b = bp.b_stage({c: None for c in results}, {1, 2, 3, 4, 5}, results)
    assert per_med == 20
    assert b == [1, 2]


def test_history_rows_point_in_time():
    recs = []
    for y in range(2019, 2027):
        filed, end = (y + 1) * 10000 + 215, y * 10000 + 1231
        recs += [(filed, "a", "NetIncomeLoss", end, "4", 10.0), (filed, "a", "StockholdersEquity", end, "0", 100.0)]
    rows = bp.history_rows(sorted(recs), date(2025, 4, 30))
    assert [r["fy_end"][:4] for r in rows] == ["2020", "2021", "2022", "2023", "2024"]
    assert rows[-1]["roe"] == pytest.approx(0.1)
    assert rows[-1]["debt_to_equity"] == ""


def test_check_rows_reports_mismatch():
    mine = [{"cohort_year": 2011, "window_years": 5, "version": "i", "n_portfolio": 24, "port_return": 0.5,
             "n_population": 805, "n_a_pass": 56, "n_pool": 453, "per_median": 18.9}]
    prereg = [{"cohort_year": "2011", "window_years": "5", "version": "i", "status": "ok", "n_portfolio": "25",
               "port_return": "0.5001", "n_population": "805", "n_a_pass": "56", "n_pool": "453",
               "per_median": "18.9"}]
    (row,) = bp.check_rows(mine, prereg)
    assert row["n_match"] == 0
    assert row["return_match"] == 1
    assert row["return_diff"] == pytest.approx(-0.0001)


def test_committed_columns_have_no_price_or_stock_return():
    cols = set(bp.PICK_FIELDS) | set(bp.HISTORY_FIELDS) | set(bp.PER_FIELDS) | set(bp.COVERAGE_FIELDS)
    for banned in ("close", "price", "adj", "eps", "return", "ret"):
        assert banned not in cols


def test_sec_download_stops_on_403(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout="403")
    monkeypatch.setattr(bp.subprocess, "run", fake_run)
    monkeypatch.setattr(bp.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit):
        bp.sec_download("https://example.invalid/x", str(tmp_path / "x"))
    assert len(calls) == 1
