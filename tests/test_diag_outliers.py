"""scripts/diag_outliers.py（Issue #17）のテスト。架空データを手計算する。numpy が要る。"""
from datetime import date, timedelta
from fractions import Fraction

import pytest

import diag_outliers as dg
import prereg_simulation as sim

Y = 2014


def res(ret5, ret10, per, priced=True):
    return {"priced": priced, "reason": "", "per": Fraction(per), "eps_pos": True,
            "ret": {5: (ret5, False), 10: (ret10, False)}, "sub_missing": False, "eps_missing": False}


CTX = {"F_eff": date(2014, 4, 30), "a_ret": {5: 0.1, 10: 0.2}, "reached": {5: True, 10: True},
       "E": {5: date(2019, 4, 30), 10: date(2024, 4, 30)}}


def world():
    results = {Y: {1: res(0.1, 0.1, 5), 2: res(0.3, 0.3, 6), 3: res(0.5, 0.5, 20), 4: res(15.0, 15.0, 30)}}
    pop = {c: date(2013, 12, 31) for c in (1, 2, 3, 4)}
    sets = {Y: {"pop": pop, "a_pass": {1, 2}}}
    return results, sets, {}, {Y: CTX}


def test_find_extremes_threshold():
    results, sets, _tm, ctxs = world()
    assert dg.find_extremes(results, sets, ctxs, [Y]) == {4: [(Y, 5, 15.0), (Y, 10, 15.0)]}
    assert dg.find_extremes(results, sets, ctxs, [Y], threshold=0.4) == {
        3: [(Y, 5, 0.5), (Y, 10, 0.5)], 4: [(Y, 5, 15.0), (Y, 10, 15.0)]}
    ctxs2 = {Y: dict(CTX, reached={5: True, 10: False})}
    assert dg.find_extremes(results, sets, ctxs2, [Y]) == {4: [(Y, 5, 15.0)]}      # 評価日に届かない窓は数えない


def test_recompute_without_matches_hand_calculation():
    results, sets, tm, ctxs = world()
    # 全体: PER 中央値 (6+20)/2 = 13、B = {1,2}（PER<=13）、ポートフォリオ = (0.1+0.3)/2 = 0.2、(c) = (0.1+0.3+0.5+15)/4 = 3.975
    rows, _ = dg.recompute(results, sets, tm, ctxs, [Y])
    r = next(x for x in rows if x["version"] == "i" and x["window_years"] == 5)
    assert r["status"] == "ok" and r["n_pool"] == 4 and r["n_b_pass"] == 2
    assert float(r["port_return"]) == pytest.approx(0.2) and float(r["c_return"]) == pytest.approx(3.975)
    assert float(r["diff_vs_c"]) == pytest.approx(0.2 - 3.975)
    # CIK 4 を除く: プール {1,2,3}、PER 中央値 6、B = {1,2}、(c) = 0.3
    rows2, _ = dg.recompute(results, sets, tm, ctxs, [Y], frozenset({4}))
    r2 = next(x for x in rows2 if x["version"] == "i" and x["window_years"] == 5)
    assert r2["n_pool"] == 3 and r2["n_population"] == 3 and float(r2["c_return"]) == pytest.approx(0.3)
    assert float(r2["diff_vs_c"]) == pytest.approx(-0.1)
    m = dg.median_summary(rows2)
    assert m[5]["n_valid"] == 1 and m[5]["median_diff_vs_c"] == pytest.approx(-0.1)
    assert 0 <= m[10]["median_quantile"] <= 1
    # 入力は壊さない
    assert 4 in results[Y] and 4 in sets[Y]["pop"]


def test_median_summary_median_over_years():
    rows = [{"version": "i", "window_years": 5, "status": "ok", "quantile": q, "diff_vs_c": d, "excess": 0.0}
            for q, d in ((Fraction(1, 10), -1.0), (Fraction(3, 10), -3.0), (Fraction(9, 10), -2.0))]
    rows.append({"version": "ii", "window_years": 5, "status": "ok", "quantile": 0.99, "diff_vs_c": 9, "excess": 0})
    rows.append({"version": "i", "window_years": 5, "status": "b_pass_zero", "quantile": "", "diff_vs_c": "", "excess": ""})
    m = dg.median_summary(rows)
    assert m[5]["n_valid"] == 3 and m[5]["median_quantile"] == pytest.approx(0.3) and m[5]["median_diff_vs_c"] == -2.0
    assert m[10]["n_valid"] == 0 and m[10]["median_quantile"] is None


def test_draw_membership_reproduces_draws():
    results, sets, _tm, _ctxs = world()
    n = 200
    mem = {c: dg.draw_membership(results, sets, [Y], c, n)[Y] for c in (1, 2, 3, 4)}
    pool = [1, 2, 3, 4]
    draws = sim.draw_indices(Y, 4, 2, n)       # B = 2
    for c in pool:
        assert mem[c]["count"] == sum(1 for d in draws if pool.index(c) in d)
        assert mem[c]["n_draws"] == n and mem[c]["in_pool"]
    assert sum(m["count"] for m in mem.values()) == 2 * n       # 1 回の抽出は 2 件
    assert [mem[c]["b_pass"] for c in pool] == [True, True, False, False]
    out = dg.draw_membership(results, sets, [Y], 99, n)[Y]
    assert out == {"in_pool": False, "b_pass": False, "count": None, "n_draws": n}


def test_close_adj_ratio_and_max_daily_change():
    d0 = date(2020, 1, 1)
    s = {"dates": [d0 + timedelta(days=i) for i in range(4)], "close": [10.0, 20.0, None, 40.0], "adj": [10.0, 10.0, 5.0, 40.0]}
    assert dg.close_adj_ratio(s) == (2.0, 1.0)         # 比は 1, 2, (欠損), 1
    ch, d = dg.max_daily_change(s)
    assert ch == pytest.approx(7.0) and d == d0 + timedelta(days=3)    # 5 → 40 が +700%
    assert dg.close_adj_ratio({"close": [None], "adj": [None]}) == (None, None)


def test_buy_sell_matches_window_return():
    d0 = date(2014, 1, 1)
    dates = [d0 + timedelta(days=i) for i in range(0, 4000) if (d0 + timedelta(days=i)).weekday() < 5]
    adj = [100.0 + 0.01 * i for i in range(len(dates))]
    s = {"dates": dates, "close": list(adj), "adj": list(adj)}
    buy, sell = dg.buy_sell(s, CTX, 5)
    i = dates.index(date(2014, 4, 30))
    assert buy == adj[i + 1]                                    # 形成日の翌取引日
    r, _ended = sim.stock_window_return(s, i + 1, CTX["E"][5])
    assert sell / buy - 1 == pytest.approx(r)


def test_analyze_end_to_end_and_default_empty_exclude():
    results, sets, _tm, ctxs = world()
    tm = {c: {"name": "N%d" % c, "tickers": ["T%d" % c]} for c in (1, 2, 3, 4)}
    d0 = date(2014, 1, 1)
    dates = [d0 + timedelta(days=i) for i in range(0, 4000) if (d0 + timedelta(days=i)).weekday() < 5]
    series = {"dates": dates, "close": [2.0 * (100.0 + 0.01 * i) for i in range(len(dates))],
              "adj": [100.0 + 0.01 * i for i in range(len(dates))]}
    out = dg.analyze(results, sets, tm, ctxs, [Y], lambda c: series, n_draws=50)
    assert [e["cik"] for e in out["extremes"]] == [4] and out["extremes"][0]["ticker"] == "T4"
    assert out["extremes"][0]["close_adj_ratio_max"] == pytest.approx(2.0)
    assert "without" not in out and out["excl"] == []          # 既定は除外なし
    out2 = dg.analyze(results, sets, tm, ctxs, [Y], lambda c: series, frozenset({4}), n_draws=50)
    assert out2["without"][5]["median_diff_vs_c"] == pytest.approx(-0.1)
    assert out2["membership"][4][Y]["n_draws"] == 50 and out2["ratios"][4][0] == pytest.approx(2.0)
    assert any("(a)" in l for l in dg.report_lines(out2))


def test_csv_refuses_data_dir(tmp_path):
    import os
    d = os.path.join(dg.ps.ROOT, "data")
    link = tmp_path / "lnk"
    os.symlink(d, link)
    for path in (os.path.join(d, "x.csv"), str(link / "x.csv"), os.path.join(d.upper(), "x.csv") if os.path.exists(d.upper()) else os.path.join(d, "..", "DATA", "x.csv")):
        with pytest.raises(SystemExit) as ei:
            dg.main(["--csv", path, "--cache", str(tmp_path), "--prices", str(tmp_path)])
        assert "data/" in str(ei.value)               # meta 欠落の停止ではなく、ガードで止まる


def test_analyze_series_rule_selects_ticker():
    results, sets, _tm, ctxs = world()
    tm = {c: {"name": "N", "tickers": ["A%d" % c, "Z%d" % c], "exchanges": {"A%d" % c: "OTC", "Z%d" % c: "NYSE"}}
          for c in (1, 2, 3, 4)}
    d0 = date(2014, 1, 1)
    dates = [d0 + timedelta(days=i) for i in range(0, 4000) if (d0 + timedelta(days=i)).weekday() < 5]
    series = {"dates": dates, "close": [100.0] * len(dates), "adj": [100.0] * len(dates)}
    o = dg.analyze(results, sets, tm, ctxs, [Y], lambda c: series, n_draws=10)
    e = dg.analyze(results, sets, tm, ctxs, [Y], lambda c: series, n_draws=10, rule="listed_equity",
                    is_equity=lambda t: True)
    assert o["extremes"][0]["ticker"] == "A4" and e["extremes"][0]["ticker"] == "Z4"
    e2 = dg.analyze(results, sets, tm, ctxs, [Y], lambda c: series, n_draws=10, rule="listed_equity", is_equity=lambda t: False)
    assert e2["extremes"][0]["ticker"] == "A4"          # EQUITY と確認できない → orig に落ちる


def test_main_accepts_series_rule(tmp_path):
    import os
    with pytest.raises(SystemExit):        # 引数は受け付け、キャッシュが無いので meta で止まる（argparse の拒否ではない）
        dg.main(["--series-rule", "listed_equity", "--cache", str(tmp_path), "--prices", str(tmp_path)])
    with pytest.raises(SystemExit) as ei:
        dg.main(["--series-rule", "bogus"])
    assert ei.value.code == 2


def test_draw_membership_b_matches_simulate_cohort():
    """draw_membership の B 判定は simulate_cohort の n_b_pass と一致する（価格なし・PER なしの CIK を含む変形でも）。"""
    results, sets, tm, ctxs = world()
    variants = []
    variants.append((results, sets))
    r2 = {Y: dict(results[Y])}
    r2[Y][5] = res(0.2, 0.2, 1, priced=False)
    s2 = {Y: {"pop": {**sets[Y]["pop"], 5: date(2013, 12, 31)}, "a_pass": {1, 2, 5}}}
    variants.append((r2, s2))
    r3 = {Y: dict(results[Y])}
    r3[Y][2] = dict(res(0.3, 0.3, 6), per=None)
    variants.append((r3, sets))
    for rs, st in variants:
        rows = sim.simulate_cohort(Y, st[Y]["pop"], st[Y]["a_pass"], rs[Y], {1: {}, 2: {}, 3: {}, 4: {}, 5: {}}, CTX, n_draws=20)
        n_b = rows[0]["n_b_pass"]
        mem = {c: dg.draw_membership(rs, st, [Y], c, 20)[Y] for c in st[Y]["pop"]}
        assert sum(1 for m in mem.values() if m["b_pass"]) == n_b
        if n_b:
            assert sum(m["count"] or 0 for m in mem.values()) == n_b * 20
