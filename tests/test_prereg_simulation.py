"""scripts/prereg_simulation.py（事前登録フェーズ2: 価格シミュレーション。§5〜§11）のテスト。
ネットワークには出ない。架空の小さなデータで手計算する。numpy が要る（uv run --with numpy --with pytest）。

観点
  k_count: 数値例 U=20,B=3,A=10 → 6、0.5 の切り上げ境界、U=0
  欠損: A 段通過 0 / A=0（p が 0/0）/ B 段通過 0 / horizon_not_reached
  PER 中央値（偶数個）と B 段、未判定群・k、途中終了の 3 規則、(ii)(iii) の n+k 件
  調整前終値（分割 1 回・2 回・分割当日）と EPS の基準補正
  買値＝形成日の翌取引日、評価日が休日なら直前の取引日、4/30 が休日なら形成日は直前の取引日
  (b): 再現性・CIK 昇順・5/10 年と版で共通の抽出、T=2L+E、同値（厳密な等号）
  判定: 勝ち数の境界 3w>=2m、tie、偶数個の中央値、T の中央値、有効数の境界、全体ラベルの 9 組、版間混在
  compute のバイト一致
"""
import itertools
import json
import os
import subprocess
import sys
from datetime import date, timedelta
from fractions import Fraction

import numpy as np
import pytest

import prereg_simulation as sim

D0 = date(2010, 1, 1)
DATA_END = date(2026, 12, 2)


def weekdays(a, b):
    d = a
    while d <= b:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def lin(g, d):
    """調整後終値の架空の経路: 100 + g × (2010-01-01 からの経過日)。"""
    return 100.0 + g * (d - D0).days


def mk_series(g, end=date(2027, 1, 1), overrides=None, name="ACME CORP", itype="EQUITY", start=date(2010, 1, 4)):
    dates = list(weekdays(start, end))
    adj = [lin(g, d) for d in dates]
    for d, v in (overrides or {}).items():
        adj[dates.index(d)] = v
    return {"meta": {"longName": name, "instrumentType": itype}, "dates": dates, "close": list(adj), "adj": list(adj)}


def eps_facts(eps, end="2011-12-31", start="2011-01-01", filed="2012-02-20"):
    return [{"form": "10-K", "start": start, "end": end, "filed": filed, "val": eps}]


# ---------- k ----------

def test_k_numeric_example_from_prereg():
    assert sim.k_count(20, 3, 10) == 6          # (2·20·3 + 10) // 20 = 130 // 20 = 6


@pytest.mark.parametrize("U,B,A,k", [
    (1, 1, 2, 1),    # U·p = 0.5 → 切り上げて 1（Python の round の偶数丸めなら 0）
    (3, 1, 2, 2),    # 1.5 → 2
    (5, 1, 2, 3),    # 2.5 → 3（偶数丸めなら 2）
    (1, 1, 3, 0),    # 0.333 → 0
    (2, 1, 3, 1),    # 0.667 → 1
    (0, 2, 3, 0),    # 未判定群が無い
    (7, 0, 5, 0),    # B=0（欠損側で扱うが式は 0）
])
def test_k_rounding_half_up(U, B, A, k):
    assert sim.k_count(U, B, A) == k


# ---------- 分割・調整前終値・EPS ----------

def test_parse_splits():
    body = {"chart": {"result": [{"events": {"splits": {
        "1": {"date": 1330603200, "numerator": 2, "denominator": 1},        # 2012-03-01 12:00 UTC
        "2": {"date": 1230811200, "numerator": 3, "denominator": 2}}}}]}}   # 2009-01-01 12:00 UTC
    assert sim.parse_splits(body) == [(date(2009, 1, 1), Fraction(3, 2)), (date(2012, 3, 1), Fraction(2))]
    assert sim.parse_splits(None) == []
    assert sim.parse_splits({"chart": {"result": [{}]}}) == []


def test_unadjusted_close_one_and_two_splits_and_split_day():
    s1 = [(date(2012, 3, 1), Fraction(2))]
    assert sim.unadjusted_close(50.0, date(2012, 2, 28), s1) == 100          # 分割前の日は 2 倍に戻す
    assert sim.unadjusted_close(50.0, date(2012, 3, 1), s1) == 50            # 分割当日は分割後の水準
    assert sim.unadjusted_close(50.0, date(2012, 3, 2), s1) == 50
    s2 = s1 + [(date(2013, 1, 1), Fraction(3))]
    assert sim.unadjusted_close(10.0, date(2012, 2, 28), s2) == 60           # 2 × 3
    assert sim.unadjusted_close(10.0, date(2012, 6, 1), s2) == 30            # 後の分割だけ


def test_eps_on_price_basis():
    s = [(date(2012, 3, 1), Fraction(2)), (date(2012, 6, 1), Fraction(3))]
    # 決算期末 2011-12-31 〜 形成日 2012-04-30 の間の分割は 2012-03-01 の 1 回だけ（6/1 は形成日より後）
    assert sim.eps_on_price_basis(4.0, s, date(2011, 12, 31), date(2012, 4, 30)) == 2
    assert sim.eps_on_price_basis(4.0, s, date(2011, 12, 31), date(2012, 6, 1)) == Fraction(2, 3)
    assert sim.eps_on_price_basis(4.0, [], date(2011, 12, 31), date(2012, 4, 30)) == 4


def test_evaluate_stock_per_with_split_between_fy_end_and_formation():
    idx = mk_series(1.0)
    ctx = sim.trading_calendar_context(idx, 2012, DATA_END)
    s = mk_series(0.0)                                   # adj = 100 一定
    s["close"] = [50.0] * len(s["dates"])                # 分割補正済みの終値 50（Yahoo 流）
    r = sim.evaluate_stock(s, [(date(2012, 3, 1), Fraction(2))], ["Acme Corp"], eps_facts(4.0), date(2011, 12, 31), ctx)
    # 形成日（4/30）は分割後なので終値は 50 のまま。EPS 4 は分割（2:1）の基準で 2 → PER 25
    assert r["priced"] and r["per"] == 25


# ---------- 市場側の日付 ----------

def test_calendar_formation_holiday_buy_next_day_and_sell_previous_trading_day():
    idx = mk_series(1.0)
    c = sim.trading_calendar_context(idx, 2011, DATA_END)       # 2011-04-30 は土曜
    assert c["F_eff"] == date(2011, 4, 29)                      # 直前の取引日
    assert idx["dates"][c["buy_idx"]] == date(2011, 5, 2)       # 翌取引日（月曜）
    assert c["E"][5] == date(2016, 4, 29)
    c = sim.trading_calendar_context(idx, 2012, DATA_END)       # 2012-04-30 は月曜
    assert c["F_eff"] == date(2012, 4, 30)
    assert idx["dates"][c["buy_idx"]] == date(2012, 5, 1)
    # 評価日 2017-04-30（日曜）→ 直前の取引日 2017-04-28、2022-04-30（土曜）→ 2022-04-29
    assert c["a_ret"][5] == lin(1, date(2017, 4, 28)) / lin(1, date(2012, 5, 1)) - 1
    assert c["a_ret"][10] == lin(1, date(2022, 4, 29)) / lin(1, date(2012, 5, 1)) - 1


def test_calendar_horizon_not_reached():
    idx = mk_series(1.0)
    c = sim.trading_calendar_context(idx, 2021, DATA_END)       # 5 年後 2026-04-30 は到達、10 年後 2031 は未到達
    assert c["reached"] == {5: True, 10: False}
    assert c["a_ret"][5] is not None and c["a_ret"][10] is None
    # 評価日 == data_end は到達、翌日は未到達
    c = sim.trading_calendar_context(idx, 2021, date(2026, 4, 30))
    assert c["reached"][5]
    c = sim.trading_calendar_context(idx, 2021, date(2026, 4, 29))
    assert not c["reached"][5]


def test_stock_buys_next_trading_day_not_formation_day():
    idx = mk_series(1.0)
    ctx = sim.trading_calendar_context(idx, 2012, DATA_END)
    s = mk_series(1.0, overrides={date(2012, 4, 30): 100.0, date(2012, 5, 1): 200.0, date(2017, 4, 28): 400.0})
    r = sim.evaluate_stock(s, [], ["Acme Corp"], [], date(2011, 12, 31), ctx)
    assert r["ret"][5] == (1.0, False)                          # 400 / 200 − 1。形成日の 100 で買えば 3.0 になる


# ---------- 途中終了の 3 規則 ----------

def scenario(ended_cik=None, pers=None):
    """2012 コホート。pop 1〜6、1〜5 にティッカー（6 は無し）、A 段通過 {1,2,5,6}。PER は 1:10 2:20 3:30 4:40、5 は EPS 負。"""
    pers = pers or {1: 10, 2: 20, 3: 30, 4: 40}
    g = {1: 2.0, 2: 0.5, 3: 1.5, 4: 1.0, 5: 1.0}
    ref = date(2011, 12, 31)
    sets = {2012: {"pop": {c: ref for c in range(1, 7)}, "a_pass": {1, 2, 5, 6}}}
    tmap = {c: {"name": "Acme Corp", "tickers": ["T%d" % c]} for c in range(1, 6)}
    closeF = {c: lin(g[c], date(2012, 4, 30)) for c in g}
    facts = {c: eps_facts(closeF[c] / pers[c]) for c in pers}
    facts[5] = eps_facts(-1.0)

    def load(cik):
        end = date(2015, 1, 2) if cik == ended_cik else date(2027, 1, 1)
        return mk_series(g[cik], end=end), [], ["Acme Corp"], facts[cik]
    return sets, tmap, load, g


def run_scenario(**kw):
    sets, tmap, load, g = scenario(**kw)
    idx = mk_series(1.0)
    rows, verdict = sim.compute_all(sets, tmap, idx, DATA_END, load, years=[2012])
    return rows, verdict, g


def row_of(rows, h, v):
    return next(r for r in rows if r["window_years"] == h and r["version"] == v)


def test_cohort_counts_per_median_k_and_returns():
    rows, _, g = run_scenario()
    r = row_of(rows, 5, "i")
    assert r["status"] == "ok"
    assert (r["n_population"], r["n_pool"], r["n_a_pass"], r["n_a_priced"], r["n_unjudged"]) == (6, 5, 4, 3, 1)
    assert r["n_a_no_ticker"] == 1 and r["n_a_series_fail"] == 0 and r["n_a_check_fail"] == 0
    assert abs(float(r["per_median"]) - 25) < 1e-9              # 偶数個（10,20,30,40）の中央 2 つの平均
    assert r["n_b_pass"] == 2                                   # PER ≤ 25 は 1 と 2。5 は EPS 負、6 は価格なし
    assert r["k"] == 1                                          # (2·1·2 + 3) // 6
    buy, sell = date(2012, 5, 1), date(2017, 4, 28)
    ret = {c: lin(g[c], sell) / lin(g[c], buy) - 1 for c in g}
    a = lin(1, sell) / lin(1, buy) - 1
    assert r["port_return"] == pytest.approx((ret[1] + ret[2]) / 2)
    assert r["a_return"] == pytest.approx(a)
    assert float(r["excess"]) == pytest.approx((ret[1] + ret[2]) / 2 - a)
    assert r["n_ended_early"] == 0 and r["n_portfolio"] == 2
    # (ii)(iii) は n+k = 3 件。k 件は −100% / (a) の成績
    r2, r3 = row_of(rows, 5, "ii"), row_of(rows, 5, "iii")
    assert r2["n_portfolio"] == r3["n_portfolio"] == 3
    assert r2["port_return"] == pytest.approx((ret[1] + ret[2] - 1) / 3)
    assert r3["port_return"] == pytest.approx((ret[1] + ret[2] + a) / 3)
    assert r2["diff_vs_i"] == pytest.approx(r2["port_return"] - r["port_return"])
    # (c) は (i) 版のみ。価格が取れた 5 銘柄の等金額
    assert r["c_return"] == pytest.approx(sum(ret.values()) / 5)
    assert r2.get("c_return", "") == "" and r3.get("c_return", "") == ""
    assert r["diff_vs_c"] == pytest.approx(r["port_return"] - r["c_return"])


def test_ended_early_three_rules():
    rows, _, g = run_scenario(ended_cik=2)
    sell = date(2017, 4, 28)
    buy = date(2012, 5, 1)
    last = date(2015, 1, 2)
    r1 = lin(g[1], sell) / lin(g[1], buy) - 1
    r2_cash = lin(g[2], last) / lin(g[2], buy) - 1             # 最終の調整後終値で現金化
    a = lin(1, sell) / lin(1, buy) - 1
    ri, rii, riii = (row_of(rows, 5, v) for v in ("i", "ii", "iii"))
    assert ri["n_ended_early"] == 1 and float(ri["ended_early_rate"]) == Fraction(1, 2)   # 分母は B 段通過 2 件
    assert ri["port_return"] == pytest.approx((r1 + r2_cash) / 2)
    assert rii["port_return"] == pytest.approx((r1 - 1 - 1) / 3)      # 途中終了と k=1 の 2 件が −100%
    assert riii["port_return"] == pytest.approx((r1 + a + a) / 3)     # どちらも (a) の成績


# ---------- 欠損 ----------

def test_missing_statuses():
    # A 段通過 0
    sets, tmap, load, _ = scenario()
    sets[2012]["a_pass"] = set()
    rows, _ = sim.compute_all(sets, tmap, mk_series(1.0), DATA_END, load, years=[2012])
    assert {r["status"] for r in rows} == {"a_pass_zero"} and len(rows) == 6
    # A 段通過はあるが価格が取れた銘柄が 0（p が 0/0）: k=0
    sets, tmap, load, _ = scenario()
    sets[2012]["a_pass"] = {6}
    rows, _ = sim.compute_all(sets, tmap, mk_series(1.0), DATA_END, load, years=[2012])
    assert {r["status"] for r in rows} == {"p_undefined"} and rows[0]["k"] == 0 and rows[0]["n_unjudged"] == 1
    # B 段通過 0（A 段通過は価格あり・EPS 負のみ）
    sets, tmap, load, _ = scenario()
    sets[2012]["a_pass"] = {5}
    rows, _ = sim.compute_all(sets, tmap, mk_series(1.0), DATA_END, load, years=[2012])
    assert {r["status"] for r in rows} == {"b_pass_zero"}
    # horizon_not_reached（2021 コホートの 10 年）。5 年は計算される
    sets, tmap, load, _ = scenario()
    sets[2021] = {"pop": dict(sets[2012]["pop"]), "a_pass": set(sets[2012]["a_pass"])}
    rows, _ = sim.compute_all(sets, tmap, mk_series(1.0), DATA_END, load, years=[2021])
    assert row_of(rows, 10, "i")["status"] == "horizon_not_reached" and row_of(rows, 10, "i").get("port_return", "") == ""
    assert row_of(rows, 5, "i")["status"] in ("ok", "b_pass_zero")


# ---------- (b) ----------

def test_draws_reproducible_shared_and_year_specific():
    a = sim.draw_indices(2012, 5, 2)
    assert a == sim.draw_indices(2012, 5, 2)
    assert a != sim.draw_indices(2013, 5, 2)
    rng = np.random.default_rng([20261202, 2012])
    assert a[0] == [int(x) for x in rng.choice(5, size=2, replace=False)]      # 種の流儀どおり
    assert len(a) == 1000 and all(len(set(d)) == 2 for d in a)                  # 非復元


def test_draws_computed_once_per_cohort_and_pool_in_cik_order(monkeypatch):
    calls = []
    real = sim.draw_indices

    def spy(year, m, n, n_draws=1000):
        calls.append((year, m, n))
        return real(year, m, n, n_draws)
    monkeypatch.setattr(sim, "draw_indices", spy)
    rows, _, _ = run_scenario()
    assert calls == [(2012, 5, 2)]                              # 5 年・10 年・3 版で共通の 1 回
    # 母集団の並び（辞書の挿入順）を変えても同じ結果（CIK 昇順に整列している）
    sets, tmap, load, _ = scenario()
    sets[2012]["pop"] = dict(reversed(list(sets[2012]["pop"].items())))
    rows2, _ = sim.compute_all(sets, tmap, mk_series(1.0), DATA_END, load, years=[2012])
    assert [sim.fmt(x) for r in rows for x in r.values()] == [sim.fmt(x) for r in rows2 for x in r.values()]


def test_quantile_counts_T_and_exact_equality():
    L, E, T = sim.quantile_counts([1.0, 2.0, 3.0, 3.0, 4.0], 3.0)
    assert (L, E, T) == (2, 2, 6)                               # T = 2L + E
    # 丸めない値の厳密な等号: 0.30000000000000004 と 0.3 は同値でない
    assert sim.quantile_counts([0.30000000000000004], 0.3) == (0, 0, 0)


def test_mean_exact_is_order_independent():
    vals = [0.1, 0.2, 0.3, 1e-9, -0.05]
    for p in itertools.permutations(vals):
        assert sim.mean_exact(list(p)) == sim.mean_exact(vals)


def test_quantile_when_draw_equals_pool_is_all_ties():
    # 母集団 2 銘柄・PER 同値で両方 B 段通過 → どの抽出も全体。ポートフォリオと同値で E=1000, L=0, T=1000
    sets, tmap, load, g = scenario(pers={1: 10, 2: 10, 3: 10, 4: 10})
    sets[2012]["pop"] = {1: date(2011, 12, 31), 2: date(2011, 12, 31)}
    sets[2012]["a_pass"] = {1, 2}
    rows, _ = sim.compute_all(sets, tmap, mk_series(1.0), DATA_END, load, years=[2012])
    r = row_of(rows, 5, "i")
    assert (r["n_b_pass"], r["n_pool"]) == (2, 2)
    assert (r["L"], r["E"], r["T"]) == (0, 1000, 1000)
    assert r["k"] == 0 and row_of(rows, 5, "ii")["T"] == 1000   # U=0 なので k=0、(ii) は (i) と同じ


def test_quantile_bounds():
    rows, _, _ = run_scenario()
    r = row_of(rows, 5, "i")
    assert 0 <= r["T"] <= 2000 and r["quantile"] == Fraction(r["T"], 2000)


# ---------- 判定（§10） ----------

def ent(*pairs):
    return [(Fraction(x), t) for x, t in pairs]


def test_window_win_threshold_exactly_two_thirds():
    pos = [(1, 2000)] * 4 + [(-1, 2000)] * 2                    # 4/6 ちょうど 2/3: 3·4 = 12 ≥ 12
    v = sim.window_verdict(ent(*pos), 5)
    assert v["cond2"] and v["state"] == "通る"
    neg = [(1, 2000)] * 3 + [(-1, 2000)] * 3                    # 3/6 = 1/2 < 2/3
    v = sim.window_verdict(ent(*neg), 5)
    assert not v["cond2"] and v["state"] == "通らない"


def test_tie_is_not_a_win_but_counts_in_denominator():
    v = sim.window_verdict(ent((1, 2000), (1, 2000), (1, 2000), (0, 2000), (0, 2000), (0, 2000)), 5)
    assert v["n_wins"] == 3 and v["cond1"] and not v["cond2"]  # 中央値は (0+1)>0 で正だが、3·3=9 < 12
    assert v["state"] == "通らない"
    v = sim.window_verdict(ent((1, 2000), (1, 2000), (1, 2000), (1, 2000), (0, 2000), (0, 2000)), 5)
    assert v["n_wins"] == 4 and v["state"] == "通る"             # 0 は勝ちに数えないが 4/6 で足りる


def test_median_even_uses_sum_of_two_middle_and_odd_uses_middle():
    # 偶数個: 中央 2 つ（−1 と 1）の和が 0 → 正でない
    v = sim.window_verdict(ent((-2, 2000), (-1, 2000), (-1, 2000), (1, 2000), (2, 2000), (3, 2000)), 5)
    assert v["cond1"] is False
    v = sim.window_verdict(ent((-2, 2000), (-1, 2000), (-1, 2000), (2, 2000), (2, 2000), (3, 2000)), 5)
    assert v["cond1"] is True                                   # 中央 2 つ −1 + 2 = 1 > 0
    # 奇数個（10 年・3 件）: 中央の値
    v = sim.window_verdict(ent((-1, 2000), (Fraction(1, 1000), 2000), (5, 2000)), 10)
    assert v["cond1"] is True
    v = sim.window_verdict(ent((-1, 2000), (0, 2000), (5, 2000)), 10)
    assert v["cond1"] is False                                  # 中央値ちょうど 0 は正でない
    assert v["median_excess"] == 0


def test_quantile_median_threshold_even_and_odd():
    mk = lambda ts: [(Fraction(1), t) for t in ts]
    assert sim.window_verdict(mk([0, 0, 1500, 1500, 2000, 2000]), 5)["cond3"] is True      # 中央 2 つの和 3000
    assert sim.window_verdict(mk([0, 0, 1500, 1499, 2000, 2000]), 5)["cond3"] is False      # 並べ替えて 1499+1500 = 2999
    assert sim.window_verdict(mk([0, 0, 0, 1500, 2000, 2000, 2000]), 5)["cond3"] is True    # 奇数個: 中央 1500
    assert sim.window_verdict(mk([0, 0, 0, 1499, 2000, 2000, 2000]), 5)["cond3"] is False
    assert sim.window_verdict(ent(*[(1, 2000)] * 6), 5)["median_T"] == 2000


def test_valid_count_boundaries_5y_and_10y():
    good = lambda n: ent(*[(1, 2000)] * n)
    assert sim.window_verdict(good(5), 5)["state"] == "判定不能"
    assert sim.window_verdict(good(6), 5)["state"] == "通る"
    assert sim.window_verdict(good(2), 10)["state"] == "判定不能"
    assert sim.window_verdict(good(3), 10)["state"] == "通る"
    assert sim.window_verdict([], 5)["state"] == "判定不能"
    # 有効数が足りれば、負けなら「通らない」
    assert sim.window_verdict(ent(*[(-1, 0)] * 6), 5)["state"] == "通らない"


@pytest.mark.parametrize("s5,s10,label", [
    ("通る", "通る", "基準で上回った"),
    ("通らない", "通らない", "傾向なし"),
    ("通らない", "判定不能", "傾向なし"),
    ("判定不能", "通らない", "傾向なし"),
    ("通る", "通らない", "混在"),
    ("通らない", "通る", "混在"),
    ("通る", "判定不能", "判定不能"),
    ("判定不能", "通る", "判定不能"),
    ("判定不能", "判定不能", "判定不能"),
])
def test_overall_label_all_nine(s5, s10, label):
    assert sim.overall_label(s5, s10) == label


def vrow(year, h, excess, T, ge5=1, status="ok", version="i"):
    return {"cohort_year": year, "window_years": h, "version": version, "status": status, "excess": Fraction(excess),
            "T": T, "a_pass_ge5": ge5}


def test_between_version_mixed_and_same_labels():
    rows = []
    for y in range(2011, 2017):
        small = y in (2011, 2012)                               # A 段通過 1〜4 のコホート
        rows.append(vrow(y, 5, -1 if small else 1, 0 if small else 2000, ge5=0 if small else 1))
    for y in range(2011, 2014):
        small = y == 2011
        rows.append(vrow(y, 10, -1 if small else 1, 0 if small else 2000, ge5=0 if small else 1))
    out = {(r["scope"], r["item"]): r for r in sim.build_verdict(rows)}
    assert out[("included", "window5")]["state"] == "通る" and out[("included", "window10")]["state"] == "通る"
    assert out[("included", "overall")]["label"] == "基準で上回った"
    assert out[("excluded", "window5")]["state"] == "判定不能" and out[("excluded", "window5")]["n_valid"] == 4
    assert out[("excluded", "overall")]["label"] == "判定不能"
    assert out[("final", "overall")]["label"] == "版間混在"
    assert out[("final", "overall")]["detail"] == "included=基準で上回った;excluded=判定不能"
    # 小さいコホートが無ければ 2 つの版は同一で、最終ラベルは同じ
    rows = [vrow(y, 5, 1, 2000) for y in range(2011, 2017)] + [vrow(y, 10, 1, 2000) for y in range(2011, 2014)]
    out = {(r["scope"], r["item"]): r for r in sim.build_verdict(rows)}
    assert out[("final", "overall")]["label"] == "基準で上回った"


def test_verdict_excludes_missing_cohorts_and_non_i_versions():
    rows = [vrow(y, 5, 1, 2000) for y in range(2011, 2017)]
    rows.append(vrow(2017, 5, -1, 0, status="horizon_not_reached"))
    rows.append(vrow(2018, 5, -1, 0, version="ii"))
    out = {(r["scope"], r["item"]): r for r in sim.build_verdict(rows)}
    assert out[("included", "window5")]["n_valid"] == 6        # 欠損と (ii) は有効数に入らない
    assert out[("included", "window10")]["state"] == "判定不能"


# ---------- compute のバイト一致・出力 ----------

def test_compute_is_byte_identical(tmp_path):
    outs = []
    for i in range(2):
        rows, verdict, _ = run_scenario(ended_cik=2)
        a, b = tmp_path / ("c%d.csv" % i), tmp_path / ("v%d.csv" % i)
        sim.write_csv(str(a), sim.OUT_FIELDS, rows)
        sim.write_csv(str(b), sim.VERDICT_FIELDS, verdict)
        outs.append((a.read_bytes(), b.read_bytes()))
    assert outs[0] == outs[1] and len(outs[0][0]) > 0
    head = outs[0][0].decode().splitlines()[0].split(",")
    assert head == sim.OUT_FIELDS
    assert len(outs[0][0].decode().splitlines()) == 1 + 6       # 1 コホート × 2 窓 × 3 版


def test_universe_ciks_is_population_with_ticker():
    sets = {2011: {"pop": {1: 0, 2: 0, 3: 0}, "a_pass": {1}}, 2012: {"pop": {2: 0, 4: 0}, "a_pass": set()}}
    tmap = {2: {}, 3: {}, 4: {}, 9: {}}
    assert sim.universe_ciks(sets, tmap) == [2, 3, 4]


# ---------- 追加（レビュー反映）: 経路の穴埋め ----------

def ctx2012():
    return sim.trading_calendar_context(mk_series(1.0), 2012, DATA_END)


def test_check_fail_paths_and_no_buy_price():
    ctx = ctx2012()
    etf = mk_series(1.0, itype="ETF")
    assert sim.evaluate_stock(etf, [], ["Acme Corp"], [], date(2011, 12, 31), ctx)["reason"] == "check_fail:not_equity"
    other = mk_series(1.0, name="ZZZ QQQ")
    assert sim.evaluate_stock(other, [], ["Acme Corp"], [], date(2011, 12, 31), ctx)["reason"] == "check_fail:name_mismatch"
    late = mk_series(1.0, start=date(2013, 1, 7))
    assert sim.evaluate_stock(late, [], ["Acme Corp"], [], date(2011, 12, 31), ctx)["reason"] == "check_fail:start_after_formation"
    none_adj = mk_series(1.0)
    none_adj["adj"] = [None] * len(none_adj["dates"])
    r = sim.evaluate_stock(none_adj, [], ["Acme Corp"], [], date(2011, 12, 31), ctx)
    assert (r["priced"], r["reason"]) == (False, "check_fail:no_buy_price")
    assert sim.evaluate_stock(None, [], [], [], date(2011, 12, 31), ctx, {"series_why": "not_fetched"})["reason"] == "not_fetched"
    assert sim.evaluate_stock(None, [], [], [], date(2011, 12, 31), ctx)["reason"] == "series_fail"


def test_unpriced_breakdown_columns():
    sets, tmap, load, _ = scenario()
    sets[2012]["pop"][7] = date(2011, 12, 31)
    sets[2012]["pop"][8] = date(2011, 12, 31)
    sets[2012]["a_pass"] |= {7, 8}
    tmap[7] = {"name": "Acme Corp", "tickers": ["T7"]}
    tmap[8] = {"name": "Acme Corp", "tickers": ["T8"]}

    def load2(cik):
        if cik == 7:                                            # 価格ファイル無し
            return None, [], ["Acme Corp"], [], {"series_why": "not_fetched", "sub_missing": True, "eps_missing": True}
        if cik == 8:                                            # ETF → §8 不通過
            return mk_series(1.0, itype="ETF"), [], ["Acme Corp"], [], {}
        return load(cik)
    rows, _ = sim.compute_all(sets, tmap, mk_series(1.0), DATA_END, load2, years=[2012], fetch_missing=3)
    r = row_of(rows, 5, "i")
    assert (r["n_a_no_ticker"], r["n_a_not_fetched"], r["n_a_series_fail"], r["n_a_check_fail"]) == (1, 1, 0, 1)
    assert r["n_tickered_no_submissions"] == 1 and r["n_tickered_no_eps"] == 1 and r["n_fetch_missing"] == 3


def test_no_bar_after_formation_is_zero_percent_cash():
    ctx = ctx2012()
    s = mk_series(1.0, end=date(2012, 4, 30))                   # 形成日が最終の足
    r = sim.evaluate_stock(s, [], ["Acme Corp"], [], date(2011, 12, 31), ctx)
    assert r["priced"] and r["ret"][5] == (0.0, True) and r["ret"][10] == (0.0, True)


def test_sell_price_zero_or_negative_is_minus_100_and_none_is_skipped():
    ctx = ctx2012()
    s = mk_series(1.0, overrides={date(2017, 4, 28): 0.0})
    assert sim.evaluate_stock(s, [], ["Acme Corp"], [], date(2011, 12, 31), ctx)["ret"][5] == (-1.0, False)
    s = mk_series(1.0, overrides={date(2017, 4, 28): -5.0})
    assert sim.evaluate_stock(s, [], ["Acme Corp"], [], date(2011, 12, 31), ctx)["ret"][5] == (-1.0, False)
    s = mk_series(1.0)
    k = s["dates"].index(date(2017, 4, 28))
    s["adj"][k] = None                                          # None は前の足を探す
    r = sim.evaluate_stock(s, [], ["Acme Corp"], [], date(2011, 12, 31), ctx)
    assert r["ret"][5][0] == pytest.approx(lin(1, s["dates"][k - 1]) / lin(1, date(2012, 5, 1)) - 1)
    # 買値が 0 以下の足は使わない（以降で最初に正の値の足）
    s = mk_series(1.0, overrides={date(2012, 5, 1): 0.0})
    r = sim.evaluate_stock(s, [], ["Acme Corp"], [], date(2011, 12, 31), ctx)
    assert r["ret"][5][0] == pytest.approx(lin(1, date(2017, 4, 28)) / lin(1, date(2012, 5, 2)) - 1)


def test_eps_filed_after_formation_is_excluded():
    ctx = ctx2012()
    late = eps_facts(2.0, filed="2012-05-01")                   # 形成日（4/30）の翌日提出
    r = sim.evaluate_stock(mk_series(1.0), [], ["Acme Corp"], late, date(2011, 12, 31), ctx)
    assert r["priced"] and r["per"] is None and not r["eps_pos"]
    same = eps_facts(2.0, filed="2012-04-30")                   # 同日は使用可（§3）
    assert sim.evaluate_stock(mk_series(1.0), [], ["Acme Corp"], same, date(2011, 12, 31), ctx)["eps_pos"]


def test_no_market_data_status_and_diag():
    sets, tmap, load, _ = scenario()
    idx = mk_series(1.0)
    idx["adj"] = [None] * len(idx["dates"])                     # 指数の成績が取れない
    diag = []
    rows, _ = sim.compute_all(sets, tmap, idx, DATA_END, load, years=[2012], diag=diag)
    assert {r["status"] for r in rows} == {"no_market_data"}
    assert (2012, 5, "INDEX", []) in diag
    # 銘柄側で成績が取れないときは、原因の CIK が diag に入り、n_no_return に件数
    ctx = ctx2012()
    res = {c: {"priced": True, "per": Fraction(10), "eps_pos": True, "ret": {5: (0.1, False), 10: (0.1, False)},
               "sub_missing": False, "eps_missing": False, "reason": ""} for c in (1, 2)}
    res[2]["ret"][5] = None
    diag = []
    rows = sim.simulate_cohort(2012, {1: 0, 2: 0}, {1, 2}, res, {1: {}, 2: {}}, ctx, diag=diag)
    r5 = [r for r in rows if r["window_years"] == 5]
    assert {r["status"] for r in r5} == {"no_market_data"} and r5[0]["n_no_return"] == 1
    assert (2012, 5, "", [2]) in diag


def test_write_diag_always_writes_and_overwrites_stale(tmp_path):
    path = tmp_path / "d.csv"
    path.write_text("stale\n")
    sim.write_diag(str(path), [(2012, 5, "", [2, 7])])
    assert path.read_text().splitlines() == ["cohort_year,window_years,index_missing,ciks_without_return", "2012,5,,2 7"]
    sim.write_diag(str(path), [])                               # 診断が空: 見出しのみ（古い行は残らない）
    assert path.read_text().splitlines() == ["cohort_year,window_years,index_missing,ciks_without_return"]


def test_horizon_requires_index_last_bar_near_evaluation_date():
    idx = mk_series(1.0, end=date(2026, 4, 1))                  # 2021 コホートの 5 年評価日 2026-04-30 の猶予より前で終わる
    c = sim.trading_calendar_context(idx, 2021, DATA_END)
    assert c["reached"][5] is False
    idx = mk_series(1.0, end=date(2026, 4, 30))
    assert sim.trading_calendar_context(idx, 2021, DATA_END)["reached"][5] is True


def test_three_agree_column():
    rows, _, _ = run_scenario()                                 # k=1 → 一致しない
    assert row_of(rows, 5, "i")["three_agree"] == 0
    sets, tmap, load, g = scenario(pers={1: 10, 2: 10, 3: 10, 4: 10})
    sets[2012]["pop"] = {1: date(2011, 12, 31), 2: date(2011, 12, 31)}
    sets[2012]["a_pass"] = {1, 2}                               # U=0 → k=0、途中終了なし
    rows, _ = sim.compute_all(sets, tmap, mk_series(1.0), DATA_END, load, years=[2012])
    assert row_of(rows, 5, "i")["three_agree"] == 1
    sets[2012]["a_pass"] = {1, 2}
    def load_end(cik):
        return (mk_series(g[2], end=date(2015, 1, 2)),) + load(cik)[1:] if cik == 2 else load(cik)
    rows, _ = sim.compute_all(sets, tmap, mk_series(1.0), DATA_END, load_end, years=[2012])
    assert row_of(rows, 5, "i")["three_agree"] == 0             # k=0 でも途中終了があれば不一致


def test_quantile_all_versions_with_ended_stock_handcomputed(monkeypatch):
    """手で書いた抽出列と手計算の平均で T を検算（draw_indices・mean_exact に依存しない）。
    mean_exact は math.fsum（丸め 1 回）なので、同じ値の集合は厳密に等しい浮動小数になり、L/E の完全一致比較が成り立つ
    （(ii)(iii) の等値判定はこの性質に依存する。Fraction ではない）。"""
    draws = [[0, 1], [2, 3], [0, 4], [1, 3]]                    # プール添字（CIK 昇順の 1〜5）
    monkeypatch.setattr(sim, "draw_indices", lambda y, m, n, nd=1000: draws)
    ctx = ctx2012()
    a = ctx["a_ret"][5]
    # 手置きの成績: 銘柄 1〜5 = 0.5, 0.2(途中終了・現金化), 0.1, -0.3, 0.0。(a) は指数の実成績
    res = {c: {"priced": True, "per": p, "eps_pos": True, "ret": {5: r, 10: r}, "sub_missing": False,
               "eps_missing": False, "reason": ""}
           for c, p, r in [(1, Fraction(10), (0.5, False)), (2, Fraction(20), (0.2, True)), (3, Fraction(30), (0.1, False)),
                           (4, Fraction(40), (-0.3, False)), (5, Fraction(50), (0.0, False))]}
    rows = sim.simulate_cohort(2012, {c: 0 for c in res}, {1, 2, 5, 6}, res, {c: {} for c in range(1, 6)}, ctx, n_draws=4)
    # 中央値 PER=30、B 段通過 = {1, 2, (5 は 50>30 で不通過)}。U=1（cik6 はティッカー無し）、A=3、B=2 → k=1
    r = [x for x in rows if x["window_years"] == 5]
    assert {x["version"]: x["n_portfolio"] for x in r} == {"i": 2, "ii": 3, "iii": 3}
    # (i): ポートフォリオ (0.5+0.2)/2 = 0.35。抽出の平均: [0,1]→0.35, [2,3]→-0.1, [0,4]→0.25, [1,3]→-0.05 → L=3, E=1
    ri = next(x for x in r if x["version"] == "i")
    assert ri["port_return"] == pytest.approx(0.35) and (ri["L"], ri["E"], ri["T"]) == (3, 1, 7)
    # (ii): ポートフォリオ (0.5-1-1)/3 = -0.5。抽出（途中終了の 2 は -1、k 件の -1 を足す）:
    #   [0,1]→(0.5-1-1)/3=-0.5, [2,3]→(0.1-0.3-1)/3=-0.4, [0,4]→(0.5+0-1)/3=-0.1667, [1,3]→(-1-0.3-1)/3=-0.7667
    #   等値 1 件（-0.5 と一致するのは [0,1] だけ。同じ式の同じ値）、より小さい 1 件 → L=1, E=1
    rii = next(x for x in r if x["version"] == "ii")
    assert rii["port_return"] == pytest.approx(-0.5) and (rii["L"], rii["E"], rii["T"]) == (1, 1, 3)
    # (iii): ポートフォリオ (0.5 + a + a)/3。途中終了の 2 と k 件は (a)
    riii = next(x for x in r if x["version"] == "iii")
    port = (0.5 + 2 * a) / 3
    exp = [(0.5 + a + a) / 3, (0.1 - 0.3 + a) / 3, (0.5 + 0.0 + a) / 3, (a - 0.3 + a) / 3]
    L = sum(m < port for m in exp)
    E = sum(m == port for m in exp)
    assert riii["port_return"] == pytest.approx(port) and (riii["L"], riii["E"]) == (L, E)
    assert E == 1 and riii["T"] == 2 * L + E


# ---------- compute のプロセス間バイト一致・取得失敗での停止 ----------

def _yahoo_body(g, name="ACME CORP"):
    base = date(2009, 1, 1)
    days = [d for d in weekdays(base, date(2026, 12, 2))]
    ts = [int(__import__("datetime").datetime(d.year, d.month, d.day, 12, tzinfo=__import__("datetime").timezone.utc).timestamp())
          for d in days]
    adj = [1000.0 + g * (d - base).days for d in days]
    return {"chart": {"result": [{"meta": {"longName": name, "instrumentType": "EQUITY", "gmtoffset": 0},
                                  "timestamp": ts, "indicators": {"quote": [{"close": adj}],
                                                                  "adjclose": [{"adjclose": adj}]}}]}}, days


def _write_small_cache(root):
    import gzip
    pre, cov, prices = root / "prereg", root / "pricecov", root / "prices"
    for d in (pre, cov, prices, cov / "eps"):
        d.mkdir(parents=True)
    firms = {1: (300, 100), 2: (100, 500), 3: (50, 800), 4: (20, 900)}       # (純利益の基準, 負債)
    subs, nums = [], []
    for cik, (ni, debt) in firms.items():
        adsh = "0000000000-11-00000%d" % cik
        subs.append("\t".join((adsh, str(cik), "3000", "US", "DE", "10-K", "20101231", "20110301")))
        for yr, mult in ((2010, 1.0), (2009, 0.9), (2008, 0.8)):
            nums.append("\t".join((adsh, "NetIncomeLoss", "%d1231" % yr, "4", str(ni * mult * (1 + 0.1 * cik) * 1e6))))
        for tag, v in (("StockholdersEquity", 1000e6), ("Assets", 3000e6), ("LongTermDebt", debt * 1e6)):
            nums.append("\t".join((adsh, tag, "20101231", "0", str(v))))
    (pre / "sub_2011q1.tsv").write_text("\n".join(subs) + "\n")
    (pre / "num_2011q1.tsv").write_text("\n".join(nums) + "\n")
    rows = [[c, "Acme Corp", "T%d" % c, "NYSE"] for c in firms]
    (cov / "tickers.json").write_text(json.dumps({"data": rows}))
    growth = {1: 1.0, 2: 0.5, 3: 2.0, 4: 1.5}
    for cik in firms:
        body, days = _yahoo_body(growth[cik])
        with gzip.open(prices / ("T%d.json.gz" % cik), "wt") as f:
            json.dump({"_http": 200, "body": body}, f)
        base = date(2009, 1, 1)
        close = 1000.0 + growth[cik] * (date(2011, 4, 29) - base).days
        per = {1: 5, 2: 10, 3: 20, 4: 40}[cik]
        facts = [{"form": "10-K", "start": "2010-01-01", "end": "2010-12-31", "filed": "2011-03-01", "val": close / per}]
        (cov / "eps" / ("CIK%010d.json" % cik)).write_text(json.dumps({"units": {"USD/shares": facts}}))
    body, _ = _yahoo_body(1.0, name="S&P 500 TR")
    with gzip.open(prices / "_SP500TR.json.gz", "wt") as f:
        json.dump({"_http": 200, "body": body}, f)
    (cov / "meta.json").write_text(json.dumps({"sim_data_end": "2026-12-02",
                                               "sim_fetch_missing": {"submissions": 0, "eps": 0, "prices": 0}}))
    return pre, cov, prices


def _run_compute(root, pre, cov, prices, tag, *extra):
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "prereg_simulation.py")
    out, ver = root / ("c_%s.csv" % tag), root / ("v_%s.csv" % tag)
    env = dict(os.environ, PYTHONHASHSEED=str(abs(hash(tag)) % 1000 + 1))
    p = subprocess.run([sys.executable, script, "compute", "--cache", str(cov), "--prereg-cache", str(pre),
                        "--prices", str(prices), "--out", str(out), "--verdict-out", str(ver), *extra],
                       capture_output=True, text=True, env=env)
    return p, out, ver


def test_compute_byte_identical_across_processes(tmp_path):
    pre, cov, prices = _write_small_cache(tmp_path)
    p1, o1, v1 = _run_compute(tmp_path, pre, cov, prices, "a")
    p2, o2, v2 = _run_compute(tmp_path, pre, cov, prices, "b")
    assert p1.returncode == 0 and p2.returncode == 0, p1.stderr + p2.stderr
    assert (cov / "sim_no_market_data.csv").read_text().splitlines()[0].startswith("cohort_year")   # 毎回書かれる
    assert o1.read_bytes() == o2.read_bytes() and v1.read_bytes() == v2.read_bytes()
    assert (tmp_path / "c_a.csv.meta.json").read_bytes() == (tmp_path / "c_b.csv.meta.json").read_bytes()
    text = o1.read_text()
    assert "2011,5,i,ok" in text.replace(" ", "")           # 小キャッシュでも 2011 コホートが計算されている
    assert json.loads((tmp_path / "c_a.csv.meta.json").read_text())["numpy"] == np.__version__


def test_compute_stops_on_missing_fetches_unless_allowed(tmp_path):
    pre, cov, prices = _write_small_cache(tmp_path)
    meta = json.loads((cov / "meta.json").read_text())
    meta["sim_fetch_missing"] = {"submissions": 2, "eps": 0, "prices": 1}
    (cov / "meta.json").write_text(json.dumps(meta))
    p, out, _ = _run_compute(tmp_path, pre, cov, prices, "x")
    assert p.returncode != 0 and not out.exists()
    p, out, _ = _run_compute(tmp_path, pre, cov, prices, "y", "--allow-missing")
    assert p.returncode == 0
    lines = out.read_text().splitlines()
    col = lines[0].split(",").index("n_fetch_missing")
    assert {ln.split(",")[col] for ln in lines[1:]} == {"3"}
    assert json.loads((tmp_path / "c_y.csv.meta.json").read_text())["fetch_missing"] == 3
    # 記録そのものが無い（fetch-universe が最後まで走っていない）ときも停止
    del meta["sim_fetch_missing"]
    (cov / "meta.json").write_text(json.dumps(meta))
    p, _, _ = _run_compute(tmp_path, pre, cov, prices, "z")
    assert p.returncode != 0
