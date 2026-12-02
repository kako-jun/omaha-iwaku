"""scripts/build_forward_returns.py の純粋関数のテスト。観点表（正常系 / 境界 / 異常系）。

parse_series
  正常: 日付順の (date, adjclose) を返す、順不同の timestamp は日付順に直す
  境界: adjclose が None / 0 / 負 / nan の点は捨てる（調整の有無を混ぜない）
  異常: adjclose キー欠落・result が null・壊れた JSON・空文字 -> 空リスト（例外にしない）
add_years
  正常: 通常日付に n 年足す
  境界: 2/29 + 1 年（平年）は 2/28、2/29 + 4 年（閏年）は 2/29
last_on_or_before
  正常: target 以前の最後の点
  境界: target ちょうどの日は含む、target 直後の日は含まない
  異常: 全て target より後 / 空系列 -> None
window_mean
  正常: 窓内（両端含む）の平均
  境界: 窓外の点は含まない、窓内に点が無ければ None
horizon_result
  正常: ret = 売値/買値 - 1（買値は窓の平均）、excess = 銘柄 - 比較対象（比較対象も同じ窓平均・同じ売却日）
  境界: 売却日ちょうど AS_OF は計算できる / 翌日は horizon_not_reached
        売却側の取引日が目標日から GAP_DAYS ちょうど前は可 / +1 日で series_ended_early
        系列の先頭が窓開始 + GAP_DAYS ちょうどは可 / +1 日で no_series_at_window
        窓内に点が無い -> no_series_at_window、空系列 -> no_series_at_window
        比較対象が足りない -> no_benchmark（先頭が遅い / 売却日前に途切れる）
        閏日の窓終了（2/29）の売却日は add_years 経由
  異常: 欠損時は ret/bench/excess/exit_date が全て None で reason が非空
        parse_series を通さず買値 0 の系列を直接渡すと ZeroDivisionError（防御は parse_series の ≤0 除外のみ）
classify
  正常: 正 -> win、負 -> loss
  境界: 0.0 -> tie（-0.0 も）、ごく小さい正 -> win
  異常: None -> 空文字
build_row / fmt
  正常: 勝ち負けは 5・10 年だけ（win_1y / win_3y 列は作らない）、1・3 年は参考列として値だけ出る
        3 年が負けでも 5 年が勝ちなら win_5y は win（期間ごとに独立）
  境界: 欠損は空文字、fmt は小数 6 桁、系列が空でも行は出る（理由が入る）
  異常: 空系列 -> first_trade_date も空
OUT_FIELDS
  正常: build_row の列と一致
再計算の同一性
  .cache に必要な取得済み応答が全部ある環境でだけ、ネットワーク無しで main を再実行し data/forward_returns.csv と一致する（無ければ skip）
スモーク: 本物の data/forward_returns.csv が読めて必須列があり、勝ち負けが win/loss/tie/空のみ、
  5・10 年の勝ち負けが excess の符号と矛盾しない（件数・中央値は固定しない）
"""
import csv
import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest

import build_forward_returns as B

ROOT = B.ROOT


def payload(points, key="adjclose"):
    stamps = [int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) for d, _ in points]
    ind = {key: [{"adjclose": [c for _, c in points]}]} if key == "adjclose" else {}
    return json.dumps({"chart": {"result": [{"timestamp": stamps, "indicators": ind}]}})


# ---------- parse_series ----------

def test_parse_series_sorts_by_date():
    pts = [(date(2000, 1, 5), 3.0), (date(2000, 1, 3), 1.0), (date(2000, 1, 4), 2.0)]
    assert B.parse_series(payload(pts)) == sorted(pts)


def test_parse_series_drops_bad_values():
    pts = [(date(2000, 1, 3), None), (date(2000, 1, 4), 0), (date(2000, 1, 5), -1.0),
           (date(2000, 1, 6), float("nan")), (date(2000, 1, 7), 5.0)]
    assert B.parse_series(payload(pts)) == [(date(2000, 1, 7), 5.0)]


@pytest.mark.parametrize("text", [
    "", "not json", "{}", '{"chart": {"result": null}}',
    json.dumps({"chart": {"result": [{"timestamp": [1], "indicators": {}}]}}),  # adjclose 欠落（close があっても使わない）
    json.dumps({"chart": {"result": [{"timestamp": [1], "indicators": {"quote": [{"close": [1.0]}]}}]}}),
])
def test_parse_series_bad_input_gives_empty(text):
    assert B.parse_series(text) == []


# ---------- add_years ----------

def test_add_years_normal():
    assert B.add_years(date(2000, 3, 31), 5) == date(2005, 3, 31)


def test_add_years_leap_day():
    assert B.add_years(date(2000, 2, 29), 1) == date(2001, 2, 28)
    assert B.add_years(date(2000, 2, 29), 4) == date(2004, 2, 29)


# ---------- last_on_or_before / window_mean ----------

S = [(date(2000, 1, 1), 1.0), (date(2000, 1, 5), 2.0), (date(2000, 1, 9), 3.0)]


def test_last_on_or_before_boundaries():
    assert B.last_on_or_before(S, date(2000, 1, 5)) == (date(2000, 1, 5), 2.0)  # ちょうど
    assert B.last_on_or_before(S, date(2000, 1, 8)) == (date(2000, 1, 5), 2.0)
    assert B.last_on_or_before(S, date(2000, 1, 4)) == (date(2000, 1, 1), 1.0)  # 直後は含まない
    assert B.last_on_or_before(S, date(1999, 12, 31)) is None
    assert B.last_on_or_before([], date(2000, 1, 5)) is None


def test_window_mean():
    assert B.window_mean(S, date(2000, 1, 1), date(2000, 1, 5)) == pytest.approx(1.5)  # 両端含む
    assert B.window_mean(S, date(2000, 1, 2), date(2000, 1, 4)) is None
    assert B.window_mean(S, date(2000, 1, 6), date(2000, 1, 20)) == 3.0


# ---------- horizon_result ----------

START, END = date(2000, 1, 1), date(2000, 3, 31)


def mk(entry_pts, exit_day=None, exit_val=None, first=None):
    """窓内に entry_pts（値のリスト）を置き、売却日に exit_val を置く系列。first があれば先頭に追加。"""
    pts = [(START + timedelta(days=i), v) for i, v in enumerate(entry_pts)]
    if first is not None:
        pts = [first] + pts
    if exit_day is not None:
        pts.append((exit_day, exit_val))
    return sorted(pts)


def test_horizon_result_return_and_excess():
    tgt = B.add_years(END, 5)  # 2005-03-31
    series = mk([90.0, 110.0], tgt, 150.0)       # 買値 = 平均 100
    bench = mk([1000.0, 1000.0], tgt, 1200.0)    # +20%
    h = B.horizon_result(series, bench, START, END, 5)
    assert h["reason"] == ""
    assert h["ret"] == pytest.approx(0.5)
    assert h["bench"] == pytest.approx(0.2)
    assert h["excess"] == pytest.approx(0.3)     # 銘柄 - 比較対象
    assert h["exit_date"] == tgt


def test_horizon_result_negative_return():
    tgt = B.add_years(END, 1)
    h = B.horizon_result(mk([100.0], tgt, 60.0), mk([100.0], tgt, 110.0), START, END, 1)
    assert h["ret"] == pytest.approx(-0.4)
    assert h["excess"] == pytest.approx(-0.5)


def test_horizon_not_reached_boundary():
    # 売却目標日ちょうど AS_OF は可、翌日は不可
    end_ok = date(B.AS_OF.year - 1, B.AS_OF.month, B.AS_OF.day)
    series = [(date(2015, 12, 1), 100.0), (end_ok, 110.0), (B.AS_OF, 120.0)]
    bench = [(date(2015, 12, 1), 100.0), (B.AS_OF, 100.0)]
    ok = B.horizon_result(series, bench, date(2015, 12, 1), end_ok, 1)
    assert ok["reason"] == ""
    late = B.horizon_result(series, bench, date(2015, 12, 1), end_ok + timedelta(days=1), 1)
    assert late["reason"] == "horizon_not_reached"
    for k in ("ret", "bench", "excess", "exit_date"):
        assert late[k] is None


def test_series_ended_early_gap_boundary():
    tgt = B.add_years(END, 3)
    at_gap = mk([100.0], tgt - timedelta(days=B.GAP_DAYS), 120.0)
    over = mk([100.0], tgt - timedelta(days=B.GAP_DAYS + 1), 120.0)
    bench_at = mk([100.0], at_gap[-1][0], 100.0)
    bench_over = mk([100.0], over[-1][0], 100.0)
    assert B.horizon_result(at_gap, bench_at, START, END, 3)["reason"] == ""
    assert B.horizon_result(over, bench_over, START, END, 3)["reason"] == "series_ended_early"


def test_no_series_at_window_start_boundary():
    tgt = B.add_years(END, 3)
    bench = mk([100.0], tgt, 100.0)
    ok_first = START + timedelta(days=B.GAP_DAYS)
    late_first = START + timedelta(days=B.GAP_DAYS + 1)
    s_ok = [(ok_first, 100.0), (tgt, 120.0)]
    s_late = [(late_first, 100.0), (tgt, 120.0)]
    assert B.horizon_result(s_ok, bench, START, END, 3)["reason"] == ""
    assert B.horizon_result(s_late, bench, START, END, 3)["reason"] == "no_series_at_window"


def test_no_series_when_empty_or_no_points_in_window():
    tgt = B.add_years(END, 1)
    bench = mk([100.0], tgt, 100.0)
    assert B.horizon_result([], bench, START, END, 1)["reason"] == "no_series_at_window"
    # 先頭は窓開始に近いが窓内（〜3/31）に点が無い
    series = [(START, 100.0)]
    narrow_end = START - timedelta(days=1)  # 窓が点より前
    assert B.horizon_result(series, bench, START, narrow_end, 1)["reason"] in (
        "no_series_at_window", "horizon_not_reached")


def test_no_series_when_no_point_inside_window():
    start, end = date(2000, 1, 1), date(2000, 1, 3)
    tgt = B.add_years(end, 1)
    series = [(date(1999, 12, 30), 100.0), (date(2000, 1, 4), 100.0), (tgt, 110.0)]  # 窓 1/1〜1/3 に点なし
    bench = [(date(1999, 12, 30), 100.0), (date(2000, 1, 2), 100.0), (tgt, 100.0)]
    assert B.horizon_result(series, bench, start, end, 1)["reason"] == "no_series_at_window"


def test_no_benchmark_cases():
    tgt = B.add_years(END, 1)
    series = mk([100.0], tgt, 110.0)
    assert B.horizon_result(series, [], START, END, 1)["reason"] == "no_benchmark"
    late = [(START + timedelta(days=B.GAP_DAYS + 1), 100.0), (tgt, 100.0)]
    assert B.horizon_result(series, late, START, END, 1)["reason"] == "no_benchmark"
    # 比較対象が売却日の GAP_DAYS より前で途切れる
    ended = [(START, 100.0), (tgt - timedelta(days=B.GAP_DAYS + 1), 100.0)]
    assert B.horizon_result(series, ended, START, END, 1)["reason"] == "no_benchmark"
    # 比較対象の窓内に点が無い
    nowin = [(START - timedelta(days=1), 100.0), (END + timedelta(days=1), 100.0), (tgt, 100.0)]
    assert B.horizon_result(series, nowin, START, END, 1)["reason"] == "no_benchmark"


def test_leap_day_window_end():
    start, end = date(2004, 1, 1), date(2004, 2, 29)
    tgt = date(2005, 2, 28)  # add_years(2/29, 1)
    series = [(start, 100.0), (tgt, 130.0)]
    bench = [(start, 100.0), (tgt, 110.0)]
    h = B.horizon_result(series, bench, start, end, 1)
    assert h["exit_date"] == tgt and h["ret"] == pytest.approx(0.3)


def test_zero_entry_price_is_only_guarded_by_parse_series():
    # parse_series は ≤0 を捨てるのでここへは来ない。直接渡せば ZeroDivisionError（現仕様の確認）
    tgt = B.add_years(END, 1)
    with pytest.raises(ZeroDivisionError):
        B.horizon_result(mk([0.0], tgt, 10.0), mk([100.0], tgt, 100.0), START, END, 1)
    parsed = B.parse_series(payload([(START, 0.0), (tgt, 10.0)]))
    assert parsed == [(tgt, 10.0)]


# ---------- classify ----------

def test_classify():
    assert B.classify(0.01) == "win"
    assert B.classify(1e-12) == "win"
    assert B.classify(-0.01) == "loss"
    assert B.classify(0.0) == "tie"
    assert B.classify(-0.0) == "tie"
    assert B.classify(None) == ""


# ---------- build_row / fmt ----------

def test_fmt():
    assert B.fmt(None) == ""
    assert B.fmt(0.5) == "0.500000"
    assert B.fmt(0.0) == "0.000000"  # 0 は欠損ではない
    assert B.fmt(-1 / 3) == "-0.333333"


def test_build_row_judged_only_5_and_10():
    end = date(2000, 3, 31)
    t = {n: B.add_years(end, n) for n in B.HORIZONS}
    series = [(START, 100.0), (t[1], 300.0), (t[3], 50.0), (t[5], 400.0), (t[10], 90.0)]
    bench = [(START, 100.0), (t[1], 100.0), (t[3], 100.0), (t[5], 100.0), (t[10], 100.0)]
    row = B.build_row("XYZ", START, end, series, bench, "u1", "u2")
    assert set(row) == set(B.OUT_FIELDS)
    assert "win_1y" not in row and "win_3y" not in row
    assert float(row["ret_1y"]) == pytest.approx(2.0)      # 参考列として値は出る
    assert float(row["excess_3y"]) == pytest.approx(-0.5 - 0.0)
    assert row["win_5y"] == "win"                          # 3 年が負けでも 5 年は独立
    assert row["win_10y"] == "loss"
    assert float(row["entry_price"]) == pytest.approx(100.0)
    assert row["first_trade_date"] == START.isoformat()
    assert row["last_trade_date"] == t[10].isoformat()
    assert row["method"] == B.METHOD and row["as_of"] == B.AS_OF.isoformat()


def test_build_row_tie_is_tie():
    end = date(2000, 3, 31)
    t5, t10 = B.add_years(end, 5), B.add_years(end, 10)
    s = [(START, 100.0), (t5, 150.0), (t10, 150.0)]
    row = B.build_row("T", START, end, s, s, "u", "b")
    assert row["win_5y"] == "tie" and row["win_10y"] == "tie"
    assert float(row["excess_5y"]) == 0.0


def test_build_row_empty_series_reasons():
    row = B.build_row("NONE", START, END, [], [(START, 1.0)], "u", "b")
    assert row["entry_price"] == "" and row["first_trade_date"] == "" and row["last_trade_date"] == ""
    assert row["missing_reason_1y"] == "no_series_at_window"
    assert row["win_5y"] == "" and row["win_10y"] == ""
    assert row["ret_1y"] == "" and row["exit_date_1y"] == ""


def test_build_row_reason_classification_mix():
    # 系列は 2005 年で途切れる -> 1・3・5 年は計算でき、10 年は series_ended_early
    end = date(2000, 3, 31)
    series = [(START, 100.0), (B.add_years(end, 5), 120.0)]
    bench = [(START, 100.0), (B.add_years(end, 5), 100.0), (date(2012, 1, 1), 100.0)]
    row = B.build_row("E", START, end, series, bench, "u", "b")
    assert row["missing_reason_5y"] == ""
    assert row["missing_reason_10y"] == "series_ended_early"
    # 比較対象を 5 年売却日の前で切ると no_benchmark
    row2 = B.build_row("E", START, end, series, [(START, 100.0)], "u", "b")
    assert row2["missing_reason_5y"] == "no_benchmark"


def test_build_row_horizon_not_reached():
    end = date(2020, 3, 31)  # 10 年後は AS_OF 超え
    s = [(date(2020, 1, 1), 100.0), (date(2026, 12, 1), 150.0)]
    row = B.build_row("L", date(2020, 1, 1), end, s, s, "u", "b")
    assert row["missing_reason_10y"] == "horizon_not_reached"
    assert row["win_10y"] == ""


# ---------- chart_url ----------

def test_chart_url_is_deterministic_and_quotes_symbol():
    assert B.chart_url("^SP500TR") == B.chart_url("^SP500TR")
    assert "%5ESP500TR" in B.chart_url("^SP500TR")
    assert "period1=%d" % B.ts(B.FETCH_START) in B.chart_url("MA")


# ---------- 再計算の同一性（.cache があるときだけ） ----------

def test_recompute_matches_committed_csv_from_cache(tmp_path, monkeypatch):
    src = B.DEFAULT_IN
    dst_committed = B.DEFAULT_OUT
    if not (os.path.exists(src) and os.path.exists(dst_committed)):
        pytest.skip("data/holdings.csv または data/forward_returns.csv が無い")
    with open(src, newline="", encoding="utf-8") as f:
        tickers = [r["ticker"] for r in csv.DictReader(f)]
    import hashlib
    missing = [s for s in [B.BENCH] + tickers
               if not os.path.exists(os.path.join(B.CACHE, hashlib.sha1(B.chart_url(s).encode()).hexdigest()))]
    if missing:
        pytest.skip(".cache に取得済み応答が無い（%d 銘柄分不足）。ネットワークは使わないので再計算の同一性は確認しない" % len(missing))

    def no_network(*a, **k):
        raise AssertionError("ネットワーク（curl）を呼んではいけない")
    monkeypatch.setattr(B.subprocess, "run", no_network)
    out = tmp_path / "out.csv"
    B.main(["x", src, str(out)])
    assert out.read_text(encoding="utf-8") == open(dst_committed, encoding="utf-8").read()


# ---------- スモーク（本物の CSV） ----------

def test_smoke_real_forward_returns():
    path = B.DEFAULT_OUT
    if not os.path.exists(path):
        pytest.skip("data/forward_returns.csv が無い")
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        rows = list(rd)
        header = rd.fieldnames
    assert header == B.OUT_FIELDS
    assert rows
    for r in rows:
        for n in B.JUDGED:
            w = r["win_%dy" % n]
            assert w in ("win", "loss", "tie", "")
            ex = r["excess_%dy" % n]
            if ex == "":
                assert w == "" and r["missing_reason_%dy" % n] != ""
            else:
                v = float(ex)
                assert w == ("win" if v > 0 else "loss" if v < 0 else "tie")
        for n in B.HORIZONS:
            assert (r["ret_%dy" % n] == "") == (r["missing_reason_%dy" % n] != "")
