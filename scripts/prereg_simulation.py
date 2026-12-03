"""事前登録（docs/simulation-preregistration.md）フェーズ2: 価格シミュレーション（Issue #8）。

§5〜§11 を計算する。定義の正本は docs/simulation-preregistration.md（凍結。本スクリプトは設計・閾値を変えない）、
実装メモ・出力列・文書にない選びは docs/prereg-simulation.md。

使い方（A 段・価格取得基盤のキャッシュが先に要る: prereg_a_stage.py fetch / prereg_price_coverage.py fetch-tickers）:
  uv run --with numpy python3 scripts/prereg_simulation.py fetch-universe [--dry-run]   # 要ネットワーク（再開可能）
  uv run --with numpy python3 scripts/prereg_simulation.py compute                       # ネットワーク無し・決定的
計算（純粋関数）と副作用（取得・読み書き）は分け、副作用は fetch_* / load_* / main に寄せる。
"""
import argparse
import contextlib
import csv
import math
import os
import sys
from datetime import date, timedelta
from fractions import Fraction

import prereg_a_stage as pas
import prereg_price_coverage as pc

ROOT = pas.ROOT
DEFAULT_OUT = os.path.join(ROOT, "data", "prereg_simulation_cohorts.csv")
DEFAULT_VERDICT = os.path.join(ROOT, "data", "prereg_simulation_verdict.csv")
DEFAULT_INVENTORY = os.path.join(ROOT, ".cache", "multiclass_inventory.csv")
SERIES_RULES = ("orig", "listed_equity")   # 複数クラス銘柄の系列選び（Issue #16）
INVENTORY_FIELDS = ["cik", "name", "n_tickers", "ticker", "exchange", "is_listed", "chosen_orig", "chosen_listed_equity",
                    "instrument_type", "first_date", "n_days", "first_close", "last_close"]
INDEX_TICKER = "^SP500TR"          # §6 (a)
HORIZONS = (5, 10)                 # §5
N_DRAWS = 1000                     # §6 (b)
SEED_BASE = 20261202               # §6 乱数 default_rng([20261202, 年])
N_DENOM = 2 * N_DRAWS              # §10 T の分母（分位 = T / 2000）
MIN_VALID = {5: 6, 10: 3}          # §10 判定不能: 有効コホート数が 5 年で 6 未満、10 年で 3 未満
MIN_A_PASS_EXCL = 5                # §9.2 含めない版: A 段通過 >= 5
WIN_NUM, WIN_DEN = 2, 3            # §10 勝率 >= 2/3 ⇔ 3w >= 2m
QUANT_T_MIN = 1500                 # §10 T の中央値 >= 1500（分位 0.75）
VERSIONS = ("i", "ii", "iii")      # §7

OUT_FIELDS = [
    "cohort_year", "window_years", "version", "status", "formation_date",
    "n_population", "n_pool", "n_a_pass", "n_a_priced", "n_unjudged", "unjudged_rate",
    "n_a_no_ticker", "n_a_not_fetched", "n_a_series_fail", "n_a_check_fail", "n_tickered_no_submissions",
    "n_tickered_no_eps", "n_fetch_missing", "per_median",
    "n_b_pass", "k", "n_ended_early", "ended_early_rate", "n_portfolio", "three_agree", "n_no_return", "a_pass_ge5",
    "port_return", "a_return", "excess", "win", "T", "L", "E", "quantile",
    "c_return", "diff_vs_c", "diff_vs_i",
]
VERDICT_FIELDS = ["scope", "item", "state", "n_valid", "n_wins", "median_excess", "cond_median_positive",
                  "cond_win_rate", "cond_quantile", "median_T", "label", "detail"]


# ---------- 純粋関数: 分割・調整前終値・EPS（metrics-definition §2、§4.2） ----------

def parse_splits(body, gmtoffset=0):
    """Yahoo chart の応答（dict）から分割履歴 [(date, 比率 Fraction)]（日付昇順）。2:1 分割なら比率 2。
    events.splits の各要素は {date(epoch 秒), numerator, denominator}。取れなければ []。"""
    from datetime import datetime, timezone
    try:
        ev = ((body or {}).get("chart") or {}).get("result")[0].get("events") or {}
    except (TypeError, IndexError, AttributeError):
        return []
    out = []
    for v in (ev.get("splits") or {}).values():
        try:
            d = datetime.fromtimestamp(v["date"] + (gmtoffset or 0), tz=timezone.utc).date()
            num, den = v["numerator"], v["denominator"]
            if not num or not den:
                continue
            out.append((d, Fraction(num) / Fraction(den)))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(out)


def split_product(splits, lo_exclusive, hi_inclusive=None):
    """分割の日付 d が lo_exclusive < d（かつ d <= hi_inclusive）のものの比率の積。分割が無ければ 1。"""
    f = Fraction(1)
    for d, r in splits:
        if d > lo_exclusive and (hi_inclusive is None or d <= hi_inclusive):
            f *= r
    return f


def unadjusted_close(close, bar_date, splits):
    """Yahoo の（分割補正済みの）終値を、その日の当時の水準に戻す: bar_date より後の分割の比率の積を掛ける
    （metrics-definition §2・§3。分割当日の終値は分割後の水準なので、当日の分割は掛けない）。"""
    return Fraction(close) * split_product(splits, bar_date)


def eps_on_price_basis(eps, splits, ref_end, F):
    """参照決算期末 ref_end（含まない）から形成日 F（含む）までに分割があれば EPS を比率で割って、
    形成日の終値と同じ基準にする（metrics-definition §2。実験 1 の split_ratio_between / adjust_for_split と同じ）。"""
    return Fraction(eps) / split_product(splits, ref_end, F)


# ---------- 純粋関数: 系列の読み取り（買値・売値・途中終了。§5・§7） ----------

def adj_back(series, idx):
    """idx 以前で調整後終値が取れる最後の足の値（なければ None）。
    None だけを「取れない」として前の足を探す。値が 0 以下でも返す（売値用。呼び出し側で 0 に切り上げる）。"""
    adj = series["adj"]
    for j in range(min(idx, len(adj) - 1), -1, -1):
        if adj[j] is not None:
            return adj[j]
    return None


def adj_forward(series, idx):
    """idx 以降で調整後終値が取れる最初の足の値（なければ None）。"""
    adj = series["adj"]
    for j in range(max(idx, 0), len(adj)):
        if adj[j] is not None and adj[j] > 0:
            return adj[j]
    return None


def trading_calendar_context(index_series, year, data_end):
    """1 コホートの市場側の日付と (a) の成績。形成日 F_eff = 4/30 以前で最後の ^SP500TR の取引日（§3: 休日なら直前の取引日）、
    買い日 = その翌取引日（§3・§5）。評価日 E_h = F_eff の h 年後（暦・経過日。add_months）、売り日 = E_h 以前で最後の取引日。
    E_h が data_end より後なら reached=False（horizon_not_reached。§5）。
    戻り値 dict: F_eff / F_fin（A 段の 4/30）/ buy_idx / E{h} / reached{h} / a_ret{h}（float|None）。"""
    F_fin = pas.formation_date(year)
    dates = index_series["dates"]
    i = pc.last_bar_index(dates, F_fin)
    ctx = {"year": year, "F_fin": F_fin, "F_eff": dates[i] if i >= 0 else F_fin, "E": {}, "reached": {}, "a_ret": {},
           "buy_idx": None}
    bi = i + 1 if i >= 0 and i + 1 < len(dates) else None
    ctx["buy_idx"] = bi
    buy = adj_forward(index_series, bi) if bi is not None else None
    for h in HORIZONS:
        E = pas.add_months(ctx["F_eff"], 12 * h)
        ctx["E"][h] = E
        # 評価日がデータの終端以前、かつ ^SP500TR の最終の足が評価日の猶予（END_GRACE_DAYS）より前でないこと
        ctx["reached"][h] = E <= data_end and dates[-1] >= E - timedelta(days=pc.END_GRACE_DAYS)
        ret = None
        if ctx["reached"][h] and buy is not None:
            si = pc.last_bar_index(dates, E)
            sell = adj_back(index_series, si)
            if sell is not None and si >= bi:
                ret = max(sell, 0.0) / buy - 1.0
        ctx["a_ret"][h] = ret
    return ctx


def stock_window_return(series, buy_idx, E):
    """1 銘柄の 1 窓の (成績, 評価日前に途中終了したか)。成績 = 売値 / 買値 − 1（調整後終値。§5）。
    評価日 E より END_GRACE_DAYS を超えて前に最終の足があれば途中終了（phase 1 と同じ判定）。
    途中終了の成績は **最終の調整後終値で現金化した成績**（(i) の値。§7）。取れなければ (None, ended)。"""
    dates = series["dates"]
    ended = dates[-1] < E - timedelta(days=pc.END_GRACE_DAYS)
    si = len(dates) - 1 if ended else pc.last_bar_index(dates, E)
    buy = adj_forward(series, buy_idx)
    sell = adj_back(series, si)
    if buy is None or sell is None:
        return None, ended
    return max(sell, 0.0) / buy - 1.0, ended          # 売値が 0 以下なら 0（成績 −100%。選び S4）


def evaluate_stock(series, splits, sec_names, eps_facts, ref_end, ctx, flags=None):
    """1 銘柄 × 1 コホートの評価。series: pc.parse_series の戻り値（None 可）、splits: parse_splits の戻り値。
    戻り値 dict: priced（§8 の 3 条件と形成日の足を通ったか）/ reason / per（Fraction|None）/ eps_pos / ret{h: (成績, 途中終了)|None}。
    §8 の検査は pc.check_series をそのまま使う（形成日は F_eff）。"""
    flags = flags or {}
    out = {"priced": False, "reason": "", "per": None, "eps_pos": False, "ret": {},
           "sub_missing": bool(flags.get("sub_missing")), "eps_missing": bool(flags.get("eps_missing"))}
    if series is None:
        out["reason"] = "not_fetched" if flags.get("series_why") == "not_fetched" else "series_fail"
        return out
    F = ctx["F_eff"]
    chk = pc.check_series(series, sec_names, F)
    reason = pc.classify(chk)
    if reason:
        out["reason"] = "check_fail:" + reason
        return out
    i = pc.last_bar_index(series["dates"], F)
    bidx = i + 1 if i + 1 < len(series["dates"]) else i       # 形成日の翌取引日。足が無ければ最終の足（0% になる）
    if adj_forward(series, bidx) is None:
        out["reason"] = "check_fail:no_buy_price"
        return out
    out["priced"] = True
    eps = pc.pick_eps(eps_facts, ref_end, ctx["F_fin"])       # filed <= 形成日（A 段と同じ 4/30。§3）
    if eps is not None and eps > 0:
        out["eps_pos"] = True
        close = unadjusted_close(chk["form_close"], series["dates"][i], splits)
        # EPS の分割補正の上限は終値の足の日（nit: 終値を戻した日と揃える）
        out["per"] = close / eps_on_price_basis(eps, splits, ref_end, series["dates"][i])
    for h in HORIZONS:
        if ctx["reached"][h]:
            r, ended = stock_window_return(series, bidx, ctx["E"][h])
            out["ret"][h] = None if r is None else (r, ended)
    return out


# ---------- 純粋関数: コホートの集計（§4.3・§6・§7） ----------

def k_count(U, B, A):
    """§7 k = floor((2·U·B + A) / (2·A))（p = B/A の四捨五入、0.5 は切り上げ）。A=0 は欠損（呼び出し側で扱う）。"""
    return (2 * U * B + A) // (2 * A)


def median_fraction(vals):
    """整数・有理数の中央値。偶数個なら中央 2 つの平均。
    Fraction のまま返す。float にするのは出力の fmt だけ（報告用）で、判定には Fraction を使う。"""
    s = sorted(vals)
    n = len(s)
    if n == 0:
        return None
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def draw_indices(year, pool_size, n, n_draws=N_DRAWS):
    """§6 (b): 非復元 n 件を n_draws 回。numpy.random.default_rng([20261202, 年])。
    5・10 年・(i)(ii)(iii) で同じ抽出を共有する（呼び出し側がコホートで 1 回だけ作る）。"""
    import numpy as np
    rng = np.random.default_rng([SEED_BASE, year])
    return [[int(x) for x in rng.choice(pool_size, size=n, replace=False)] for _ in range(n_draws)]


def mean_exact(vals):
    """順序に依らない平均（math.fsum で丸め誤差を 1 回に。等しい集合は厳密に等しい値になる。§10 の E のため）。"""
    return math.fsum(vals) / len(vals)


def version_value(entry, version, a_ret):
    """1 銘柄の版ごとの成績。entry = (成績, 途中終了)。(i) 最終終値で現金化 / (ii) −100% / (iii) (a) の成績。"""
    r, ended = entry
    if not ended:
        return r
    return {"i": r, "ii": -1.0, "iii": a_ret}[version]


def filler(version, a_ret):
    """未判定群由来の k 件の成績。(ii) は −100%、(iii) は (a) の成績。(i) は k 件を足さない。"""
    return {"ii": -1.0, "iii": a_ret}[version]


def portfolio_return(entries, version, a_ret, k):
    vals = [version_value(e, version, a_ret) for e in entries]
    if version != "i":
        vals += [filler(version, a_ret)] * k
    return mean_exact(vals)


def quantile_counts(draw_means, value):
    """§6: L = value より小さい数、E = 同値（丸めない値の厳密な等号）。T = 2L + E。"""
    L = sum(1 for m in draw_means if m < value)
    E = sum(1 for m in draw_means if m == value)
    return L, E, 2 * L + E


def classify_unpriced(cik, ticker_map, results):
    """A 段通過 cik が価格を取れなかった理由（§7 の内訳）: no_ticker / series_fail / check_fail。"""
    if cik not in ticker_map:
        return "no_ticker"
    r = results.get(cik)
    if r is not None and r["reason"] == "not_fetched":
        return "not_fetched"
    if r is None or r["reason"] == "series_fail":
        return "series_fail"
    return "check_fail"


def simulate_cohort(year, pop, a_pass, results, ticker_map, ctx, n_draws=N_DRAWS, diag=None):
    """1 コホートの 3 版 × 2 窓の行（list of dict）。
    pop: {cik: 参照決算期末} / a_pass: set(cik) / results: {cik: evaluate_stock の戻り値}（ティッカー対応のある母集団 CIK）。
    §9.1 の欠損（A 段通過 0・p が 0/0・B 段通過 0・horizon_not_reached）は status に理由を入れ、数値は空にする。"""
    F_eff = ctx["F_eff"]
    pool = sorted(c for c in pop if c in results and results[c]["priced"])        # §6: CIK 昇順
    per_pool = [results[c]["per"] for c in pool if results[c]["per"] is not None]  # §2.5: 価格が取れて EPS が正
    per_med = median_fraction(per_pool)
    a_priced = sorted(c for c in a_pass if c in results and results[c]["priced"])
    a_priced_set = set(a_priced)
    unpriced = [classify_unpriced(c, ticker_map, results) for c in sorted(a_pass) if c not in a_priced_set]
    b_pass = [c for c in a_priced
              if results[c]["per"] is not None and per_med is not None and results[c]["per"] <= per_med]   # §4.2
    A, U, B = len(a_priced), len(a_pass) - len(a_priced), len(b_pass)
    base = {"cohort_year": year, "formation_date": F_eff.isoformat(), "n_population": len(pop), "n_pool": len(pool),
            "n_a_pass": len(a_pass), "n_a_priced": A, "n_unjudged": U,
            "unjudged_rate": (Fraction(U, len(a_pass)) if a_pass else ""),
            "n_a_no_ticker": unpriced.count("no_ticker"), "n_a_not_fetched": unpriced.count("not_fetched"),
            "n_a_series_fail": unpriced.count("series_fail"), "n_a_check_fail": unpriced.count("check_fail"),
            "n_tickered_no_submissions": sum(1 for c in pop if c in results and results[c]["sub_missing"]),
            "n_tickered_no_eps": sum(1 for c in pop if c in results and results[c]["eps_missing"]),
            "per_median": "" if per_med is None else per_med, "n_b_pass": B,
            "a_pass_ge5": int(len(a_pass) >= MIN_A_PASS_EXCL)}
    if not a_pass:
        struct = "a_pass_zero"
    elif A == 0:
        struct = "p_undefined"          # p = B/A が 0/0。k=0 とし欠損（§4.3・§9.1）
    elif B == 0:
        struct = "b_pass_zero"          # 空のポートフォリオ（§9.1）
    else:
        struct = ""
    k = k_count(U, B, A) if A > 0 else 0
    base["k"] = k
    rows = []
    draws = None
    for h in HORIZONS:
        a_ret = ctx["a_ret"][h]
        if struct:
            status = struct
        elif not ctx["reached"][h]:
            status = "horizon_not_reached"
        elif a_ret is None or any(results[c]["ret"].get(h) is None for c in pool):
            status = "no_market_data"       # 事前登録にない欠損理由（選び 10）。原因の銘柄は diag に出す
        else:
            status = ""
        if status:
            bad = [c for c in pool if results[c]["ret"].get(h) is None] if status == "no_market_data" else []
            if diag is not None and status == "no_market_data":
                diag.append((year, h, "INDEX" if a_ret is None else "", bad))
            for v in VERSIONS:
                rows.append(dict(base, window_years=h, version=v, status=status,
                                 n_no_return=len(bad) if status == "no_market_data" else ""))
            continue
        if draws is None:
            draws = draw_indices(year, len(pool), B, n_draws)
        entries = {c: results[c]["ret"][h] for c in pool}
        b_entries = [entries[c] for c in b_pass]
        n_end = sum(1 for e in b_entries if e[1])
        pool_list = [entries[c] for c in pool]
        c_ret = mean_exact([e[0] for e in pool_list])                      # (c): (i) 版のみ。途中終了は最終終値で現金化
        port = {v: portfolio_return(b_entries, v, a_ret, k) for v in VERSIONS}
        for v in VERSIONS:
            vals = [version_value(e, v, a_ret) for e in pool_list]
            extra = [] if v == "i" else [filler(v, a_ret)] * k
            means = [mean_exact([vals[j] for j in d] + extra) for d in draws]
            L, E, T = quantile_counts(means, port[v])
            row = dict(base, window_years=h, version=v, status="ok", n_ended_early=n_end,
                       ended_early_rate=Fraction(n_end, B), n_portfolio=B + (0 if v == "i" else k),
                       three_agree=int(k == 0 and n_end == 0), n_no_return=0,   # §7: 3 本が一致する条件
                       port_return=port[v], a_return=a_ret, excess=Fraction(port[v]) - Fraction(a_ret),
                       win=int(Fraction(port[v]) - Fraction(a_ret) > 0), T=T, L=L, E=E,
                       quantile=Fraction(T, 2 * n_draws), diff_vs_i=port[v] - port["i"])
            if v == "i":
                row["c_return"] = c_ret
                row["diff_vs_c"] = port["i"] - c_ret
            rows.append(row)
    return rows


# ---------- 純粋関数: 判定（§9.2・§10。整数・有理数で比較） ----------

def window_verdict(entries, h):
    """entries: [(超過成績 Fraction, T int)]（その窓で有効なコホートの (i) の値）。
    戻り値 dict: state（通る / 通らない / 判定不能）と各条件。§10。"""
    m = len(entries)
    res = {"n_valid": m, "n_wins": sum(1 for x, _ in entries if x > 0), "cond1": None, "cond2": None, "cond3": None,
           "median_excess": None, "median_T": None}
    if m:
        res["median_excess"] = median_fraction([x for x, _ in entries])
        res["median_T"] = median_fraction([t for _, t in entries])
    if m < MIN_VALID[h]:
        res["state"] = "判定不能"
        return res
    xs = sorted(x for x, _ in entries)
    ts = sorted(t for _, t in entries)
    # 1. 中央値が正（偶数個は中央 2 つの和が正。割り算を使わない）
    res["cond1"] = xs[m // 2] > 0 if m % 2 else xs[m // 2 - 1] + xs[m // 2] > 0
    # 2. 3w >= 2m（勝ち = 超過 > 0。ちょうど 0 は勝ちに数えず分母に含む）
    res["cond2"] = WIN_DEN * res["n_wins"] >= WIN_NUM * m
    # 3. T の中央値 >= 1500（偶数個は中央 2 つの和 >= 3000）
    res["cond3"] = ts[m // 2] >= QUANT_T_MIN if m % 2 else ts[m // 2 - 1] + ts[m // 2] >= 2 * QUANT_T_MIN
    res["state"] = "通る" if (res["cond1"] and res["cond2"] and res["cond3"]) else "通らない"
    return res


def overall_label(s5, s10):
    """§10 の全体ラベル表（5 年・10 年の窓の組）。"""
    pair = {s5, s10}
    if pair == {"通る"}:
        return "基準で上回った"
    if "通る" in pair and "通らない" in pair:
        return "混在"
    if "通る" in pair:                     # 通る + 判定不能
        return "判定不能"
    if pair == {"判定不能"}:
        return "判定不能"
    return "傾向なし"                       # 両方通らない / 通らない + 判定不能


def final_label(label_incl, label_excl):
    """§9.2: 含める版と含めない版で全体ラベルが異なれば「版間混在」。"""
    return label_incl if label_incl == label_excl else "版間混在"


def build_verdict(rows):
    """cohort 行（simulate_cohort の戻り値を全コホート分つないだもの）から判定表（list of dict）。判定は (i) のみ。"""
    out = []
    labels = {}
    for scope in ("included", "excluded"):
        states = {}
        for h in HORIZONS:
            ents = [(Fraction(r["excess"]), r["T"]) for r in rows
                    if r["version"] == "i" and r["window_years"] == h and r["status"] == "ok"
                    and (scope == "included" or r["a_pass_ge5"])]
            v = window_verdict(ents, h)
            states[h] = v["state"]
            out.append({"scope": scope, "item": "window%d" % h, "state": v["state"], "n_valid": v["n_valid"],
                        "n_wins": v["n_wins"], "median_excess": "" if v["median_excess"] is None else v["median_excess"],
                        "cond_median_positive": _b(v["cond1"]), "cond_win_rate": _b(v["cond2"]),
                        "cond_quantile": _b(v["cond3"]), "median_T": "" if v["median_T"] is None else v["median_T"],
                        "label": "", "detail": ""})
        labels[scope] = overall_label(states[5], states[10])
        out.append({"scope": scope, "item": "overall", "state": "", "n_valid": "", "n_wins": "", "median_excess": "",
                    "cond_median_positive": "", "cond_win_rate": "", "cond_quantile": "", "median_T": "",
                    "label": labels[scope], "detail": ""})
    out.append({"scope": "final", "item": "overall", "state": "", "n_valid": "", "n_wins": "", "median_excess": "",
                "cond_median_positive": "", "cond_win_rate": "", "cond_quantile": "", "median_T": "",
                "label": final_label(labels["included"], labels["excluded"]),
                "detail": "included=%s;excluded=%s" % (labels["included"], labels["excluded"])})
    return out


def _b(x):
    return "" if x is None else int(x)


# ---------- 出力 ----------

def fmt(v):
    if isinstance(v, Fraction):
        v = float(v)
    if isinstance(v, float):
        return "%.8f" % v
    return v


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: fmt(r.get(k, "")) for k in fields})


# ---------- compute の本体（ローダ注入で、キャッシュ無しでもテストできる） ----------

def compute_all(sets, ticker_map, index_series, data_end, load_stock, years=None, diag=None, fetch_missing=0):
    """全コホートの行と判定表。load_stock(cik) → (series|None, splits, sec_names, eps_facts)（副作用はここに集約）。
    銘柄の系列は 1 銘柄 1 回だけ読む（全コホートの評価を済ませてから捨てる。メモリ節約）。"""
    years = list(years or pas.COHORT_YEARS)
    ctxs = {y: trading_calendar_context(index_series, y, data_end) for y in years}
    need = sorted({c for y in years for c in sets[y]["pop"] if c in ticker_map})
    results = {y: {} for y in years}
    for cik in need:
        loaded = load_stock(cik)
        series, splits, names, facts = loaded[:4]
        flags = loaded[4] if len(loaded) > 4 else {}
        for y in years:
            if cik in sets[y]["pop"]:
                results[y][cik] = evaluate_stock(series, splits, names, facts, sets[y]["pop"][cik], ctxs[y], flags)
    rows = []
    for y in years:
        rows.extend(simulate_cohort(y, sets[y]["pop"], sets[y]["a_pass"], results[y], ticker_map, ctxs[y], diag=diag))
    for r in rows:
        r["n_fetch_missing"] = fetch_missing        # S3: 取得失敗の件数（--allow-missing のときだけ 0 以外になりうる）
    return rows, build_verdict(rows)


# ---------- 副作用（取得・読み書き） ----------

def universe_ciks(sets, ticker_map):
    """価格を取る CIK: 11 コホートの母集団（§2.1）の和集合のうち、ティッカー対応があるもの。"""
    u = set()
    for s in sets.values():
        u |= set(s["pop"])
    return sorted(c for c in u if c in ticker_map)


def price_path(prices_dir, ticker):
    return os.path.join(prices_dir, pc.safe_name(ticker) + ".json.gz")


@contextlib.contextmanager
def meta_lock(cache):
    """meta.json の更新を排他にする（fcntl.flock。読み直して最小の更新だけ書く用）。ロックファイルは cache 直下の meta.json.lock。"""
    import fcntl
    os.makedirs(cache, exist_ok=True)
    with open(os.path.join(cache, "meta.json.lock"), "w") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)


def update_meta(cache, fn):
    """ロックを取り、meta.json を読み直して fn(meta) で最小の更新をし、書く。別プロセスの更新を上書きで失わない。"""
    with meta_lock(cache):
        meta = pc.load_json(os.path.join(cache, "meta.json")) or {}
        fn(meta)
        pc.save_json(os.path.join(cache, "meta.json"), meta)
        return meta


def rule_suffix(rule):
    """出力・メタのキー名に付ける接尾辞。orig は空（既定の名前は不変）。"""
    return "" if rule == "orig" else "_" + rule


def cached_instrument_type(prices_dir, ticker):
    """価格キャッシュの Yahoo meta.instrumentType。キャッシュが無い・読めないときは None。"""
    d = pc.load_json(price_path(prices_dir, ticker))
    try:
        return ((d or {}).get("body") or {})["chart"]["result"][0]["meta"].get("instrumentType")
    except (KeyError, IndexError, TypeError, AttributeError):
        return None


def equity_checker(prices_dir):
    """ティッカー → 価格キャッシュの instrumentType が EQUITY か（キャッシュ無しは False）。結果は覚える。"""
    memo = {}

    def is_equity(ticker):
        if ticker not in memo:
            memo[ticker] = cached_instrument_type(prices_dir, ticker) == "EQUITY"
        return memo[ticker]
    return is_equity


def load_stock_factory(ticker_map, cache, prices_dir, rule="orig"):
    is_equity = equity_checker(prices_dir)

    def load_stock(cik):
        t = ticker_map[cik]
        ticker = pc.choose_by_rule(t, rule, is_equity)
        d = pc.load_json(price_path(prices_dir, ticker))
        body = None if d is None else d.get("body")
        series, _why = pc.parse_series(body) if d is not None else (None, "not_fetched")
        splits = parse_splits(body, (series or {}).get("meta", {}).get("gmtoffset") or 0) if series else []
        sub = pc.load_json(os.path.join(cache, "submissions", "CIK%010d.json" % cik))
        e = pc.load_json(os.path.join(cache, "eps", "CIK%010d.json" % cik))
        # SEC のファイルが無い（未取得）または 404 の銘柄は件数に数える（S3）
        flags = {"series_why": _why, "sub_missing": sub is None or "_http" in sub,
                 "eps_missing": e is None or "_http" in e}
        facts = ((e or {}).get("units") or {}).get("USD/shares") or []
        return series, splits, pc.sec_name_list(sub, t["name"]), facts, flags
    return load_stock


def inventory_rows(sets, ticker_map, load_series, is_equity):
    """母集団（11 コホートの和集合）で 1 CIK に複数ティッカーがある CIK の、ティッカーごとの一覧（計算なし・成績は使わない）。
    load_series(ticker) → 系列 dict|None。無ければ系列の列は空欄。
    is_equity(ticker): compute と同じ equity_checker（価格キャッシュの chart.result[0].meta.instrumentType だけを見る）。
    chosen_listed_equity は compute の選び（pc.choose_by_rule）と同じ関数・同じ判定で作る。"""
    pop = set()
    for s in sets.values():
        pop |= set(s["pop"])
    rows = []

    for cik in sorted(c for c in pop if c in ticker_map and len(ticker_map[c]["tickers"]) > 1):
        t = ticker_map[cik]
        o, e = pc.choose_by_rule(t, "orig"), pc.choose_by_rule(t, "listed_equity", is_equity)
        for tk in sorted(t["tickers"]):
            ex = (t.get("exchanges") or {}).get(tk)
            s = load_series(tk)
            ok = bool(s and s.get("dates"))
            closes = [x for x in (s["close"] if ok else []) if x is not None]
            rows.append({"cik": cik, "name": t["name"], "n_tickers": len(t["tickers"]), "ticker": tk,
                         "exchange": "" if ex is None else ex, "is_listed": int(pc.is_listed(ex)),
                         "chosen_orig": int(tk == o), "chosen_listed_equity": int(tk == e),
                         "instrument_type": (s["meta"].get("instrumentType") or "") if ok else "",
                         "first_date": s["dates"][0].isoformat() if ok else "",
                         "n_days": len(s["dates"]) if ok else "",
                         "first_close": closes[0] if closes else "", "last_close": closes[-1] if closes else ""})
    return rows


def exchange_summary(ticker_map):
    """ticker_map（with_exchange=True）に実際にある exchange 値の [(値, ティッカー数, 上場とみなすか)]（値の昇順。空欄は ""）。
    LISTED_EXCHANGES に無い値・LISTED_EXCHANGES にあるが実データに無い値の確認用。"""
    cnt = {}
    for t in ticker_map.values():
        for tk in t["tickers"]:
            ex = (t.get("exchanges") or {}).get(tk)
            key = "" if ex is None else ex
            cnt[key] = cnt.get(key, 0) + 1
    return [(k, cnt[k], pc.is_listed(k)) for k in sorted(cnt)]


def run_inventory(a):
    ticker_map = pc.load_ticker_map(a.cache, with_exchange=True)
    sets = pc.load_cohort_sets(a.prereg_cache)

    def load_series(tk):
        d = pc.load_json(price_path(a.prices, tk))
        if d is None:
            return None
        s, _why = pc.parse_series(d.get("body"))
        return s
    rows = inventory_rows(sets, ticker_map, load_series, equity_checker(a.prices))
    os.makedirs(os.path.dirname(os.path.abspath(a.inventory_out)), exist_ok=True)
    write_csv(a.inventory_out, INVENTORY_FIELDS, rows)
    # 先頭: exchange 値の一覧と is_listed の可否（未知の exchange 値の確認用。LISTED_EXCHANGES の更新判断に使う）
    summ = exchange_summary(ticker_map)
    seen = {v.strip().upper() for v, _n, _l in summ}
    print("# exchange values in tickers.json (value, n_tickers, is_listed):")
    for v, n, listed in summ:
        print("#   %r %d %s" % (v, n, "listed" if listed else "not-listed"))
    print("# LISTED_EXCHANGES not seen in data:", [x for x in pc.LISTED_EXCHANGES if x not in seen])
    w = csv.DictWriter(sys.stdout, fieldnames=INVENTORY_FIELDS, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: fmt(r.get(k, "")) for k in INVENTORY_FIELDS})
    print("wrote", a.inventory_out, len(rows), "rows", file=sys.stderr)
    return 0


def fetch_ticker_set(ticker_map, ciks, rule):
    """価格を取るティッカー。orig は現行の選び。listed_equity は、現行の選び（fallback 用。取得済みならスキップ）に加え、
    複数ティッカーの CIK の取引所上場ティッカー全部（候補。EQUITY かどうかは取った価格で決まる）。"""
    out = {pc.choose_by_rule(ticker_map[c], "orig") for c in ciks}
    if rule == "listed_equity":
        for c in ciks:
            if len(ticker_map[c]["tickers"]) > 1:
                out |= set(pc.candidate_tickers(ticker_map[c]))
    elif rule != "orig":
        raise ValueError("unknown series rule: %r" % (rule,))
    return out


def run_fetch_universe(a):
    ticker_path = os.path.join(a.cache, "tickers.json")
    if not os.path.exists(ticker_path):
        pc.fetch_tickers(a.cache)        # 取得日は meta.json に記録される（§2.2）
    rule = a.series_rule
    sfx = rule_suffix(rule)
    ticker_map = pc.load_ticker_map(a.cache, with_exchange=True)
    sets = pc.load_cohort_sets(a.prereg_cache)
    ciks = universe_ciks(sets, ticker_map)
    tickers = sorted(fetch_ticker_set(ticker_map, ciks, rule) | {INDEX_TICKER})
    todo = {"submissions": sum(1 for c in ciks if not os.path.exists(os.path.join(a.cache, "submissions", "CIK%010d.json" % c))),
            "eps": sum(1 for c in ciks if not os.path.exists(os.path.join(a.cache, "eps", "CIK%010d.json" % c))),
            "prices": sum(1 for t in tickers if not os.path.exists(price_path(a.prices, t)))}
    print("universe CIKs", len(ciks), "tickers", len(tickers), "未取得", todo, flush=True)
    if a.dry_run:
        return 0
    update_meta(a.cache, lambda m: m.setdefault("sim_data_end", date.today().isoformat()))   # データの終端 = 取得開始日（§5）。再開しても動かさない
    pc.fetch_prices([INDEX_TICKER], a.prices)
    pc.fetch_sec_per_cik(ciks, pc.SUBMISSIONS_URL, "submissions", a.cache)
    pc.fetch_sec_per_cik(ciks, pc.EPS_URL, "eps", a.cache)
    pc.fetch_prices([t for t in tickers if t != INDEX_TICKER], a.prices)
    missing = {"submissions": [c for c in ciks if not os.path.exists(os.path.join(a.cache, "submissions", "CIK%010d.json" % c))],
               "eps": [c for c in ciks if not os.path.exists(os.path.join(a.cache, "eps", "CIK%010d.json" % c))],
               "prices": [t for t in tickers if not os.path.exists(price_path(a.prices, t))]}
    counts = {k: len(v) for k, v in missing.items()}
    meta = update_meta(a.cache, lambda m: m.__setitem__("sim_fetch_missing" + sfx, counts))   # 失敗の記録（再実行で再開できる）
    pc.save_json(os.path.join(a.cache, "sim_fetch_missing%s.json" % sfx), missing)
    print("missing", meta["sim_fetch_missing" + sfx], flush=True)
    return 0


def write_diag(path, diag):
    """no_market_data の原因（CIK 一覧）を .cache 側の詳細に出す。診断が空でも見出しだけ書く（古い診断が残らない）。"""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["cohort_year", "window_years", "index_missing", "ciks_without_return"])
        for y, h, idx, bad in diag:
            w.writerow([y, h, idx, " ".join(str(c) for c in bad)])


def fetch_missing_total(meta, rule="orig"):
    """meta の sim_fetch_missing（種類別の件数。orig 以外は接尾辞つき）の合計。未記録（fetch-universe が最後まで走っていない）は None。"""
    m = meta.get("sim_fetch_missing" + rule_suffix(rule))
    return None if m is None else sum(m.values())


def write_meta(path, data_end, missing, rule="orig"):
    """再現情報（nit 6）: numpy のバージョン・データの終端・取得失敗の件数。入力が同じなら同じ内容（時刻は書かない）。"""
    import json
    import numpy as np
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"numpy": np.__version__, "seed_base": SEED_BASE, "n_draws": N_DRAWS,
                   "sim_data_end": data_end.isoformat(), "fetch_missing": missing,
                   **({} if rule == "orig" else {"series_rule": rule})}, f, sort_keys=True)
        f.write("\n")


def run_compute(a):
    meta = pc.load_json(os.path.join(a.cache, "meta.json")) or {}
    if "sim_data_end" not in meta:
        raise SystemExit("sim_data_end が meta.json に無い。fetch-universe を先に実行する")
    data_end = date.fromisoformat(meta["sim_data_end"])
    index_series, why = pc.load_series(a.prices, INDEX_TICKER)
    if index_series is None:
        raise SystemExit("%s の系列が無い: %s" % (INDEX_TICKER, why))
    rule = a.series_rule
    sfx = rule_suffix(rule)
    # 出力先: 未指定なら既定（orig は主結果の名前、それ以外は接尾辞つき）。改訂版は主結果に書かない
    out = a.out or (DEFAULT_OUT if rule == "orig" else DEFAULT_OUT[:-4] + sfx + ".csv")
    verdict_out = a.verdict_out or (DEFAULT_VERDICT if rule == "orig" else DEFAULT_VERDICT[:-4] + sfx + ".csv")
    main_paths = {os.path.realpath(DEFAULT_OUT).lower(), os.path.realpath(DEFAULT_VERDICT).lower(),
                  os.path.realpath(DEFAULT_OUT + ".meta.json").lower()}
    if rule != "orig":
        if os.path.realpath(out).lower() in main_paths or os.path.realpath(verdict_out).lower() in main_paths:
            raise SystemExit("--series-rule %s の出力は主結果（prereg_simulation_cohorts.csv / _verdict.csv）に書かない" % rule)
    else:
        # 主結果の系列規則（orig）の出力を、改訂版の名前（*_listed_equity.csv）に書かない（取り違え防止。拒否する）
        for pth in (out, verdict_out):
            if os.path.basename(pth).lower().endswith("_listed_equity.csv"):
                raise SystemExit("--series-rule orig の出力を *_listed_equity.csv に書かない: %s" % pth)
    missing = fetch_missing_total(meta, rule)
    if missing != 0 and not a.allow_missing:
        raise SystemExit("取得失敗が残っている（sim_fetch_missing%s=%s）。fetch-universe を再実行するか、--allow-missing で続行（出力に件数が残る）"
                         % (sfx, meta.get("sim_fetch_missing" + sfx, "未記録")))
    ticker_map = pc.load_ticker_map(a.cache, with_exchange=(rule != "orig"))
    sets = pc.load_cohort_sets(a.prereg_cache)
    diag = []
    rows, verdict = compute_all(sets, ticker_map, index_series, data_end,
                                load_stock_factory(ticker_map, a.cache, a.prices, rule), diag=diag,
                                fetch_missing="" if missing is None else missing)
    write_csv(out, OUT_FIELDS, rows)
    write_csv(verdict_out, VERDICT_FIELDS, verdict)
    write_meta(out + ".meta.json", data_end, missing, rule)
    write_diag(os.path.join(a.cache, "sim_no_market_data%s.csv" % sfx), diag)    # 毎回書く（古い診断を残さない）
    print("wrote", out, verdict_out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch-universe", "compute", "inventory-multiclass"])
    ap.add_argument("--cache", default=pc.DEFAULT_CACHE)
    ap.add_argument("--prereg-cache", default=pc.DEFAULT_PREREG_CACHE)
    ap.add_argument("--prices", default=pc.DEFAULT_PRICES)
    ap.add_argument("--out", default=None, help="既定: data/prereg_simulation_cohorts.csv（--series-rule listed_equity は _listed_equity 付き）")
    ap.add_argument("--verdict-out", default=None, help="既定: data/prereg_simulation_verdict.csv（同上）")
    ap.add_argument("--series-rule", choices=SERIES_RULES, default="orig",
                    help="複数クラス銘柄の系列選び。orig=辞書順（主結果）/ listed_equity=取引所上場かつ EQUITY を優先（探索的・改訂版。Issue #16）")
    ap.add_argument("--inventory-out", default=DEFAULT_INVENTORY, help="inventory-multiclass の CSV（既定は .cache/ 配下）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--allow-missing", action="store_true", help="取得失敗が残っていても compute を続行（件数は出力に残る）")
    a = ap.parse_args(argv)
    if a.cmd == "inventory-multiclass":
        return run_inventory(a)
    return run_fetch_universe(a) if a.cmd == "fetch-universe" else run_compute(a)


if __name__ == "__main__":
    sys.exit(main())
