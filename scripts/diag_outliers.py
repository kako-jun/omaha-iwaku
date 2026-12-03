"""フェーズ2の外れ値診断（Issue #17）。事前登録の結果を見たあとの探索的な診断で、主結果の CSV は書き換えない。

(a) 全窓で成績が +1000% 超の銘柄（CIK・ティッカー・社名・買値・売値・最大日次変化率）
(b) 指定した CIK 群を (b)・(c) のプール（母集団・A 段通過とも）から除いたときの、5・10 年の分位の中央値と、(c) との差の中央値
(c) 指定 CIK が (b) の 1,000 回の抽出に含まれる回数（コホート × 窓ではなくコホートごと。抽出は 5・10 年共通）
(d) 調整前終値 / 調整後終値 の比の最大・最小

除外する CIK は --exclude で渡す（既定は空。結果に合わせた既定は持たない）。
使い方: uv run --with numpy python3 scripts/diag_outliers.py [--exclude CIK ...] [--threshold 10] [--csv PATH]
計算は scripts/prereg_simulation.py の関数をそのまま使う。キャッシュだけを読む（ネットワーク無し）。
"""
import argparse
import csv
import os
import statistics
import sys
from datetime import date

import prereg_a_stage as pas
import prereg_price_coverage as pc
import prereg_simulation as ps

THRESHOLD = 10.0   # 成績 +1000% = 10.0（成績 = 売値 / 買値 − 1）


def pool_of(year, sets, results):
    """§6 のプール: 母集団のうち価格が取れたもの（CIK 昇順）。"""
    return sorted(c for c in sets[year]["pop"] if c in results[year] and results[year][c]["priced"])


def find_extremes(results, sets, ctxs, years, threshold=THRESHOLD):
    """(a): 成績が threshold を超える窓を持つ CIK → [(年, 窓, 成績)]（年・窓の昇順）。"""
    ext = {}
    for y in years:
        for h in ps.HORIZONS:
            if not ctxs[y]["reached"][h]:
                continue
            for c in pool_of(y, sets, results):
                r = results[y][c]["ret"].get(h)
                if r is not None and r[0] > threshold:
                    ext.setdefault(c, []).append((y, h, r[0]))
    return ext


def buy_sell(series, ctx, h):
    """1 窓の (買値, 売値)（調整後終値）。prereg_simulation.evaluate_stock / stock_window_return と同じ手順。"""
    dates = series["dates"]
    i = pc.last_bar_index(dates, ctx["F_eff"])
    bidx = i + 1 if i + 1 < len(dates) else i
    E = ctx["E"][h]
    ended = dates[-1] < E - ps.timedelta(days=pc.END_GRACE_DAYS)
    si = len(dates) - 1 if ended else pc.last_bar_index(dates, E)
    return ps.adj_forward(series, bidx), ps.adj_back(series, si)


def max_daily_change(series):
    """調整後終値の日次変化率で絶対値が最大のもの (変化率, 日付)。取れなければ (0.0, None)。"""
    a, d = series["adj"], series["dates"]
    best = (0.0, None)
    for i in range(1, len(a)):
        if a[i] and a[i - 1]:
            ch = a[i] / a[i - 1] - 1
            if abs(ch) > abs(best[0]):
                best = (ch, d[i])
    return best


def close_adj_ratio(series):
    """(d): 調整前終値 / 調整後終値 の (最大, 最小)。両方取れる足が無ければ (None, None)。"""
    r = [c / a for c, a in zip(series["close"], series["adj"]) if c is not None and a]
    return (max(r), min(r)) if r else (None, None)


def recompute(results, sets, tm, ctxs, years, excl=frozenset()):
    """(b): excl を母集団・A 段通過・プールから除いて全コホートを再計算する。(行, 判定表)。"""
    rows = []
    for y in years:
        res = {c: r for c, r in results[y].items() if c not in excl}
        pop = {c: v for c, v in sets[y]["pop"].items() if c not in excl}
        ap = {c for c in sets[y]["a_pass"] if c not in excl}
        rows += ps.simulate_cohort(y, pop, ap, res, tm, ctxs[y])
    return rows, ps.build_verdict(rows)


def median_summary(rows):
    """(i) 版・status=ok の行から、窓ごとの {n_valid, median_quantile, median_diff_vs_c, median_excess}。"""
    out = {}
    for h in ps.HORIZONS:
        rs = [r for r in rows if r["version"] == "i" and r["window_years"] == h and r["status"] == "ok"]
        if not rs:
            out[h] = {"n_valid": 0, "median_quantile": None, "median_diff_vs_c": None, "median_excess": None}
            continue
        out[h] = {"n_valid": len(rs),
                  "median_quantile": statistics.median(float(r["quantile"]) for r in rs),
                  "median_diff_vs_c": statistics.median(float(r["diff_vs_c"]) for r in rs),
                  "median_excess": statistics.median(float(r["excess"]) for r in rs)}
    return out


def draw_membership(results, sets, years, cik, n_draws=ps.N_DRAWS):
    """(c): コホートごとの (プールに居るか, B 段通過か, 抽出に含まれる回数, 抽出回数)。
    抽出は simulate_cohort と同じ（draw_indices(年, プール数, B)。B=0 なら抽出なし）。"""
    out = {}
    for y in years:
        pool = pool_of(y, sets, results)
        per = [results[y][c]["per"] for c in pool if results[y][c]["per"] is not None]
        pm = ps.median_fraction(per)
        a_priced = sorted(c for c in sets[y]["a_pass"] if c in results[y] and results[y][c]["priced"])
        B = [c for c in a_priced if results[y][c]["per"] is not None and pm is not None and results[y][c]["per"] <= pm]
        in_pool = cik in pool
        count = None
        if in_pool and B:
            j = pool.index(cik)
            count = sum(1 for d in ps.draw_indices(y, len(pool), len(B), n_draws) if j in d)
        out[y] = {"in_pool": in_pool, "b_pass": cik in B, "count": count, "n_draws": n_draws if B else 0}
    return out


def analyze(results, sets, tm, ctxs, years, load_series, excl=frozenset(), threshold=THRESHOLD, n_draws=ps.N_DRAWS,
            rule="orig", is_equity=None):
    """全項目をまとめて返す（副作用なし）。load_series(cik) → 系列 dict | None。"""
    ext = find_extremes(results, sets, ctxs, years, threshold)
    listing = []
    for c in sorted(ext, key=lambda c: -max(r for _y, _h, r in ext[c])):
        s = load_series(c)
        y, h, r = max(ext[c], key=lambda x: x[2])
        buy, sell = buy_sell(s, ctxs[y], h) if s else (None, None)
        ch, ch_d = max_daily_change(s) if s else (0.0, None)
        rmax, rmin = close_adj_ratio(s) if s else (None, None)
        listing.append({"cik": c, "ticker": pc.choose_by_rule(tm[c], rule, is_equity), "name": tm[c]["name"],
                        "year": y, "window": h, "ret": r, "n_windows": len(ext[c]), "buy": buy, "sell": sell,
                        "max_daily_change": ch, "max_daily_change_date": ch_d,
                        "close_adj_ratio_max": rmax, "close_adj_ratio_min": rmin})
    base_rows, _ = recompute(results, sets, tm, ctxs, years)
    res = {"extremes": listing, "base": median_summary(base_rows), "excl": sorted(excl)}
    if excl:
        rows, _ = recompute(results, sets, tm, ctxs, years, frozenset(excl))
        res["without"] = median_summary(rows)
        res["membership"] = {c: draw_membership(results, sets, years, c, n_draws) for c in sorted(excl)}
        ratios = {}
        for c in sorted(excl):
            s = load_series(c)
            ratios[c] = close_adj_ratio(s) if s else (None, None)
        res["ratios"] = ratios
    return res


def report_lines(res):
    L = ["(a) 成績 +1000%% 超の銘柄: %d 件" % len(res["extremes"])]
    for e in res["extremes"]:
        L.append("  CIK %s %s %s | 最大 %d 年 %d 年窓 %+.1f%% (買 %s 売 %s) 窓数 %d | 最大日次変化 %+.3f (%s) | 前/後比 %s〜%s"
                 % (e["cik"], e["ticker"], e["name"], e["year"], e["window"], e["ret"] * 100, e["buy"], e["sell"],
                    e["n_windows"], e["max_daily_change"], e["max_daily_change_date"],
                    e["close_adj_ratio_min"], e["close_adj_ratio_max"]))
    for label, key in (("全体", "base"), ("除外後 %s" % res["excl"], "without")):
        if key in res:
            for h in ps.HORIZONS:
                m = res[key][h]
                L.append("(b) %s %d 年: n=%d 分位の中央値=%s (c) との差の中央値=%s" % (
                    label, h, m["n_valid"], m["median_quantile"], m["median_diff_vs_c"]))
    for c, by in res.get("membership", {}).items():
        L.append("(c) CIK %s の抽出回数: %s" % (c, {y: (v["count"], v["n_draws"]) for y, v in by.items() if v["in_pool"]}))
    for c, (mx, mn) in res.get("ratios", {}).items():
        L.append("(d) CIK %s 調整前/調整後の比 最大 %s 最小 %s" % (c, mx, mn))
    return L


def write_csv_long(path, res):
    """標準出力と同じ内容を section,key,year,window,field,value の縦持ちで書く。"""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["section", "key", "year", "window", "field", "value"])
        for e in res["extremes"]:
            for k in ("ticker", "name", "year", "window", "ret", "n_windows", "buy", "sell", "max_daily_change",
                      "max_daily_change_date", "close_adj_ratio_max", "close_adj_ratio_min"):
                w.writerow(["a", e["cik"], e["year"], e["window"], k, ps.fmt(e[k])])
        for sec, key in (("b_base", "base"), ("b_without", "without")):
            for h, m in res.get(key, {}).items():
                for k, v in m.items():
                    w.writerow([sec, "", "", h, k, ps.fmt(v) if v is not None else ""])
        for c, by in res.get("membership", {}).items():
            for y, v in by.items():
                w.writerow(["c", c, y, "", "count", "" if v["count"] is None else v["count"]])
        for c, (mx, mn) in res.get("ratios", {}).items():
            w.writerow(["d", c, "", "", "close_adj_ratio_max", ps.fmt(mx) if mx is not None else ""])
            w.writerow(["d", c, "", "", "close_adj_ratio_min", ps.fmt(mn) if mn is not None else ""])


def load_inputs(a):
    meta = pc.load_json(os.path.join(a.cache, "meta.json")) or {}
    if "sim_data_end" not in meta:
        raise SystemExit("sim_data_end が meta.json に無い")
    data_end = date.fromisoformat(meta["sim_data_end"])
    idx, why = pc.load_series(a.prices, ps.INDEX_TICKER)
    if idx is None:
        raise SystemExit("%s の系列が無い: %s" % (ps.INDEX_TICKER, why))
    tm = pc.load_ticker_map(a.cache, with_exchange=(a.series_rule != "orig"))
    sets = pc.load_cohort_sets(a.prereg_cache)
    years = list(pas.COHORT_YEARS)
    ctxs = {y: ps.trading_calendar_context(idx, y, data_end) for y in years}
    ls = ps.load_stock_factory(tm, a.cache, a.prices, a.series_rule)
    need = sorted({c for y in years for c in sets[y]["pop"] if c in tm})
    results = {y: {} for y in years}
    for c in need:
        s, sp, nm, f, fl = ls(c)
        for y in years:
            if c in sets[y]["pop"]:
                results[y][c] = ps.evaluate_stock(s, sp, nm, f, sets[y]["pop"][c], ctxs[y], fl)
    return results, sets, tm, ctxs, years, (lambda c: ls(c)[0])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=pc.DEFAULT_CACHE)
    ap.add_argument("--prereg-cache", default=pc.DEFAULT_PREREG_CACHE)
    ap.add_argument("--prices", default=pc.DEFAULT_PRICES)
    ap.add_argument("--series-rule", choices=ps.SERIES_RULES, default="orig", help="系列選びの規則（prereg_simulation.py と同じ。既定 orig）")
    ap.add_argument("--exclude", type=int, nargs="*", default=[], help="(b)(c)(d) で見る CIK（既定は空）")
    ap.add_argument("--threshold", type=float, default=THRESHOLD, help="(a) の成績の下限。+1000%% = 10")
    ap.add_argument("--csv", default=None, help="縦持ちの CSV（任意。本番の data/ の CSV には書かない）")
    a = ap.parse_args(argv)
    if a.csv and (os.path.realpath(a.csv).lower() + os.sep).startswith(os.path.realpath(os.path.join(ps.ROOT, "data")).lower() + os.sep):
        raise SystemExit("--csv は data/ に書かない（本番の CSV を守る）")
    results, sets, tm, ctxs, years, load_series = load_inputs(a)
    res = analyze(results, sets, tm, ctxs, years, load_series, frozenset(a.exclude), a.threshold, rule=a.series_rule,
                  is_equity=ps.equity_checker(a.prices))
    print("\n".join(report_lines(res)))
    if a.csv:
        write_csv_long(a.csv, res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
