"""5 年・10 年の勝ち群と負け群で、実験 1 の指標の分布を比べる。

使い方: uv run python3 scripts/compare_winners_losers.py [holdings.csv] [forward_returns.csv]
標準ライブラリのみ。定義・統計の方法は docs/forward-returns-definition.md（§6）を参照。
計算は純粋関数に分け、副作用（読み込み・表示）は main に寄せている。
"""
import csv
import itertools
import math
import os
import random
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_HOLDINGS = os.path.join(ROOT, "data", "holdings.csv")
DEFAULT_FWD = os.path.join(ROOT, "data", "forward_returns.csv")
METRICS = ["per", "pbr", "roe", "debt_to_equity", "ni_cv", "loss_years"]
HORIZONS = [5, 10]
MIN_GROUP = 3  # 1 群がこれ未満の指標は検定しない
EXACT_LIMIT = 2_000_000  # 全列挙する組み合わせ数の上限。超えたら乱数 10 万回（種固定）
MC_ROUNDS = 100_000


def to_float(s):
    if s is None:
        return None
    s = str(s).strip()
    if s == "":
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def quartiles(vals):
    """(Q1, 中央値, Q3)。statistics.quantiles の inclusive（線形補間）。1 件なら同じ値。"""
    if not vals:
        return None
    if len(vals) == 1:
        return (vals[0],) * 3
    q = statistics.quantiles(vals, n=4, method="inclusive")
    return q[0], q[1], q[2]


def midranks(vals):
    """平均順位（同順位は平均）。"""
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    ranks = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = r
        i = j + 1
    return ranks


def u_statistic(a, b):
    """a 群の Mann-Whitney U（a が b より大きい対の数。同値は 0.5）。"""
    ranks = midranks(list(a) + list(b))
    return sum(ranks[:len(a)]) - len(a) * (len(a) + 1) / 2.0


def rank_biserial(a, b):
    """順位双列相関 = (a>b の対 − a<b の対) / 全対。−1〜1。正なら a 群（勝ち）の方が大きい。"""
    u = u_statistic(a, b)
    return 2.0 * u / (len(a) * len(b)) - 1.0


def permutation_p(a, b, seed=0):
    """U の両側並べ替え検定の p 値と手法名。全列挙できれば exact、無理なら乱数（種固定）。"""
    pooled = list(a) + list(b)
    n, k = len(pooled), len(a)
    ranks = midranks(pooled)
    base = k * (k + 1) / 2.0
    mean_u = k * (n - k) / 2.0
    obs = abs(sum(ranks[:k]) - base - mean_u)
    eps = 1e-9
    if math.comb(n, k) <= EXACT_LIMIT:
        hit = tot = 0
        for idx in itertools.combinations(range(n), k):
            tot += 1
            if abs(sum(ranks[i] for i in idx) - base - mean_u) >= obs - eps:
                hit += 1
        return hit / tot, "exact"
    rng = random.Random(seed)
    hit = 0
    for _ in range(MC_ROUNDS):
        idx = rng.sample(range(n), k)
        if abs(sum(ranks[i] for i in idx) - base - mean_u) >= obs - eps:
            hit += 1
    return (hit + 1) / (MC_ROUNDS + 1), "monte-carlo"


def split_groups(holdings, fwd, n):
    """期間 n 年の (勝ち行, 負け行) の指標辞書リスト。tie と欠損は除く。"""
    by_ticker = {r["ticker"]: r for r in holdings}
    wins, losses = [], []
    for f in fwd:
        w = f.get("win_%dy" % n, "")
        h = by_ticker.get(f["ticker"])
        if h is None:
            continue
        if w == "win":
            wins.append(h)
        elif w == "loss":
            losses.append(h)
    return wins, losses


def compare_metric(wins, losses, metric):
    a = [v for v in (to_float(r.get(metric)) for r in wins) if v is not None]
    b = [v for v in (to_float(r.get(metric)) for r in losses) if v is not None]
    res = {"metric": metric, "n_win": len(a), "n_loss": len(b),
           "win_q": quartiles(a), "loss_q": quartiles(b), "p": None, "method": "", "effect": None}
    if len(a) >= MIN_GROUP and len(b) >= MIN_GROUP:
        res["effect"] = rank_biserial(a, b)
        res["p"], res["method"] = permutation_p(a, b)
    return res


def f3(v):
    return "-" if v is None else "%.3f" % v


def format_report(n, wins, losses):
    lines = ["== %d years: win=%d loss=%d ==" % (n, len(wins), len(losses)),
             "metric           n(w/l)  win Q1/med/Q3             loss Q1/med/Q3            effect    p(two-sided)"]
    for m in METRICS:
        r = compare_metric(wins, losses, m)
        wq = "/".join(f3(x) for x in r["win_q"]) if r["win_q"] else "-"
        lq = "/".join(f3(x) for x in r["loss_q"]) if r["loss_q"] else "-"
        p = "-" if r["p"] is None else "%.3f (%s)" % (r["p"], r["method"])
        lines.append("%-16s %2d/%-2d   %-25s %-25s %-9s %s" % (
            m, r["n_win"], r["n_loss"], wq, lq, f3(r["effect"]), p))
    return "\n".join(lines)


def load_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main(argv):
    holdings = load_rows(argv[1] if len(argv) > 1 else DEFAULT_HOLDINGS)
    fwd = load_rows(argv[2] if len(argv) > 2 else DEFAULT_FWD)
    for n in HORIZONS:
        wins, losses = split_groups(holdings, fwd, n)
        print(format_report(n, wins, losses))
        print("  win:  " + " ".join(sorted(r["ticker"] for r in wins)))
        print("  loss: " + " ".join(sorted(r["ticker"] for r in losses)))
        print()
    print("effect = rank-biserial (+: winners larger). 6 metrics compared per horizon; "
          "Bonferroni threshold 0.05/6 = %.4f. Small n: not a proof of presence or absence of a difference." % (0.05 / 6))


if __name__ == "__main__":
    main(sys.argv)
