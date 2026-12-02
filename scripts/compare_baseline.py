"""実験3: バフェット銘柄の ROE 分位（data/baseline_roe_percentiles.csv）を集計し、帰無仮説
（同じ参照年の分布から無作為に選んだ銘柄と同じ）に対する検定を行う。

定義の正本は docs/baseline-definition.md（§4。結果を計算する前に固定した）。
使い方: uv run python3 scripts/compare_baseline.py [percentiles.csv]
主検定の無作為抽出には各参照年の分布が要るため、build_baseline.py と同じ .cache/baseline/ の frames を読む
（.cache に無ければ取得する）。計算は純粋関数、読み書きは main に寄せている。
"""
import csv
import math
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_baseline as bb  # noqa: E402

DEFAULT_IN = os.path.join(bb.ROOT, "data", "baseline_roe_percentiles.csv")
N_SIMS = 100_000
SEED = 20261202
TOP_Q = 0.75  # 「上位 25%」の分位の下限


# ---------- 純粋関数 ----------

def median(vals):
    return statistics.median(vals) if vals else None


def share_at_least(vals, thr):
    return sum(1 for v in vals if v >= thr) / len(vals) if vals else None


def binom_sf(k, n, p):
    """P(X >= k)、X ~ Binomial(n, p)。正確確率。"""
    if k <= 0:
        return 1.0
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1))


def percentile_array(sorted_vals):
    """昇順リストの各位置の中間順位の分位（同値は同じ値）。分布から 1 社引いたときの分位の表。"""
    n = len(sorted_vals)
    out = []
    i = 0
    while i < n:
        j = i
        while j < n and sorted_vals[j] == sorted_vals[i]:
            j += 1
        # 同値 j-i 件のうち自分を除く (j-i-1) 件を 0.5 と数える（bb.midrank_percentile と同じ）
        p = (i + 0.5 * (j - i - 1)) / n
        out.extend([p] * (j - i))
        i = j
    return out


def permutation_p(groups, observed_median, n_sims=N_SIMS, seed=SEED):
    """groups: 銘柄ごとの分位の表（その銘柄の参照年の分布の percentile_array）のリスト。
    各銘柄について自分の年の分布から 1 社を無作為に引き、分位の中央値を n_sims 回求め、
    観測した中央値以上になった割合（+1 補正の片側 p 値）を返す。"""
    rng = random.Random(seed)
    hits = 0
    for _ in range(n_sims):
        draw = [g[rng.randrange(len(g))] for g in groups]
        if statistics.median(draw) >= observed_median - 1e-12:
            hits += 1
    return (hits + 1) / (n_sims + 1)


def summarize(label, pcts, groups, n_sims=N_SIMS, seed=SEED):
    """1 つの分布（全体／大企業）についての集計と検定を辞書で返す。"""
    n = len(pcts)
    if n == 0:
        return {"label": label, "n": 0}
    med = median(pcts)
    k = sum(1 for v in pcts if v >= TOP_Q)
    return {
        "label": label, "n": n, "median": med,
        "share_top25": share_at_least(pcts, TOP_Q), "k_top25": k,
        "share_top50": share_at_least(pcts, 0.5),
        "p_perm": permutation_p(groups, med, n_sims, seed),
        "p_binom_top25": binom_sf(k, n, 0.25),
    }


def format_summary(s):
    if s["n"] == 0:
        return "%s: n=0" % s["label"]
    return ("%s: n=%d median_percentile=%.3f top25%%=%d/%d (%.1f%%) top50%%=%.1f%% "
            "p_permutation(median)=%.4f p_binomial(top25%%)=%.4f" % (
                s["label"], s["n"], s["median"], s["k_top25"], s["n"], 100 * s["share_top25"],
                100 * s["share_top50"], s["p_perm"], s["p_binom_top25"]))


# ---------- 副作用 ----------

def load_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main(argv):
    rows = load_rows(argv[1] if len(argv) > 1 else DEFAULT_IN)
    used = [r for r in rows if r["pct_all"] != ""]
    print("rows=%d; with percentile=%d; skipped: %s" % (
        len(rows), len(used), ", ".join("%s(%s)" % (r["ticker"], r["missing_reason"]) for r in rows
                                        if r["pct_all"] == "")))
    years = sorted({int(r["ref_year"]) for r in used})
    tables_all, tables_large = {}, {}
    for y in years:
        all_v, large_v, _ = bb.distributions(bb.load_universe(y))
        tables_all[y] = percentile_array(all_v)
        tables_large[y] = percentile_array(large_v)
    print("\nper-holding percentiles (all / large):")
    for r in used:
        print("  %-5s CY%s ROE=%+.3f  all=%.3f (n=%s)  large=%s (n=%s)" % (
            r["ticker"], r["ref_year"], float(r["roe_frames"]), float(r["pct_all"]), r["n_all"],
            ("%.3f" % float(r["pct_large"])) if r["pct_large"] else "-(%s)" % r["missing_reason_large"],
            r["n_large"]))
    print()
    pa = [float(r["pct_all"]) for r in used]
    ga = [tables_all[int(r["ref_year"])] for r in used]
    print(format_summary(summarize("all", pa, ga)))
    ul = [r for r in used if r["pct_large"] != ""]
    pl = [float(r["pct_large"]) for r in ul]
    gl = [tables_large[int(r["ref_year"])] for r in ul]
    print(format_summary(summarize("large(assets>=2B USD)", pl, gl)))
    print("\nn_sims=%d seed=%d. Small n: p-values are reference values, not a proof of presence or absence of a difference." % (
        N_SIMS, SEED))


if __name__ == "__main__":
    main(sys.argv)
