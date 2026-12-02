"""data/holdings.csv の指標分布を表示する（中央値・四分位・最小最大・ばらつき）。

使い方: uv run python3 scripts/summarize.py [holdings.csv のパス]
標準ライブラリのみ。計算は関数に分け、副作用（読み込み・表示）は main に寄せている。
指標の定義と「ばらつき」の読み方は docs/metrics-definition.md を参照。
"""
import csv
import math
import os
import sys

DEFAULT_CSV = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "holdings.csv")
METRICS = ["per", "pbr", "roe", "debt_to_equity", "ni_cv", "loss_years"]
# 「基準らしさ」を見るための仮の閾値（傾向を決めつけるためではなく、割合を数えるための物差し）
THRESHOLDS = [
    ("roe", ">=", 0.15),
    ("per", "<=", 20.0),
    ("pbr", "<=", 3.0),
    ("debt_to_equity", "<=", 1.0),
    ("ni_cv", "<=", 0.5),
]


def to_float(s):
    """空欄・None・数値でない文字列は None。nan/inf も欠損として扱う。"""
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


def load_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def values(rows, key):
    return [v for v in (to_float(r.get(key)) for r in rows) if v is not None]


def percentile(sorted_vals, p):
    """線形補間の百分位（0<=p<=100）。空なら None。"""
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * p / 100.0
    lo = math.floor(k)
    hi = math.ceil(k)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def describe(vals):
    """件数・最小・Q1・中央値・Q3・最大・IQR/|中央値|（相対ばらつき）。件数0なら n=0 のみ。"""
    n = len(vals)
    if n == 0:
        return {"n": 0}
    s = sorted(vals)
    q1, med, q3 = percentile(s, 25), percentile(s, 50), percentile(s, 75)
    return {
        "n": n, "min": s[0], "q1": q1, "median": med, "q3": q3, "max": s[-1],
        "iqr_over_median": (q3 - q1) / abs(med) if med else None,
    }


def share_within(vals, op, threshold):
    """閾値を満たす割合。vals が空なら None。"""
    if op not in (">=", "<="):
        raise ValueError("unknown op: %r (use '>=' or '<=')" % (op,))
    if not vals:
        return None
    ok = sum(1 for v in vals if (v >= threshold if op == ">=" else v <= threshold))
    return ok / len(vals)


def subset(rows, predicate):
    return [r for r in rows if predicate(r)]


def era_of(row):
    y = (row.get("window_end") or "")[:4]
    if len(y) != 4 or not y.isdigit():
        return None
    return "1999-2008" if int(y) <= 2008 else "2009-"


def summarize(rows):
    """{指標: describe結果} と {閾値: 割合} を返す。"""
    stats = {m: describe(values(rows, m)) for m in METRICS}
    shares = {}
    for key, op, th in THRESHOLDS:
        vals = values(rows, key)
        shares[(key, op, th)] = (share_within(vals, op, th), len(vals))
    return stats, shares


def _f(v, w=9):
    if v is None:
        return "-".rjust(w)
    return ("%.3f" % v).rjust(w)


def format_report(title, rows):
    stats, shares = summarize(rows)
    lines = ["== %s (rows=%d) ==" % (title, len(rows))]
    lines.append("metric           n       min        q1    median        q3       max  IQR/med")
    for m in METRICS:
        d = stats[m]
        if d["n"] == 0:
            lines.append("%-14s %3d  (no data)" % (m, 0))
            continue
        lines.append("%-14s %3d %s %s %s %s %s %s" % (
            m, d["n"], _f(d["min"]), _f(d["q1"]), _f(d["median"]), _f(d["q3"]), _f(d["max"]),
            _f(d["iqr_over_median"], 8)))
    lines.append("share of rows meeting a reference threshold (denominator = rows with that metric):")
    for (key, op, th), (share, n) in shares.items():
        lines.append("  %-14s %s %-5s : %s (n=%d)" % (
            key, op, th, "-" if share is None else "%d%%" % round(share * 100), n))
    return "\n".join(lines)


def build_reports(rows):
    reports = [("all", rows)]
    reports.append(("confidence=high", subset(rows, lambda r: r.get("confidence") == "high")))
    for era in ("1999-2008", "2009-"):
        reports.append(("era " + era, subset(rows, lambda r, e=era: era_of(r) == e)))
    return reports


def main(argv):
    path = argv[1] if len(argv) > 1 else DEFAULT_CSV
    rows = load_rows(path)
    if not rows:
        print("no rows in %s" % path)
        return 1
    for title, sub in build_reports(rows):
        print(format_report(title, sub))
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
