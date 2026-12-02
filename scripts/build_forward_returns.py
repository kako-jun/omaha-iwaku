"""data/holdings.csv の各銘柄について、買付後 1・3・5・10 年の成績と勝ち負けを data/forward_returns.csv に出す。

定義の正本は docs/forward-returns-definition.md（成績を計算する前に固定した）。
使い方: uv run python3 scripts/build_forward_returns.py [holdings.csv] [出力 csv]
外部取得は curl（Yahoo の日足チャート API）で、応答は .cache/ に保存する。.cache があればネットワーク無しで再計算できる。
計算は純粋関数に分け、副作用（取得・読み書き）は fetch と main に寄せている。
"""
import csv
import hashlib
import json
import math
import os
import statistics
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, ".cache")
UA = "omaha-iwaku-research (open research project)"
DEFAULT_IN = os.path.join(ROOT, "data", "holdings.csv")
DEFAULT_OUT = os.path.join(ROOT, "data", "forward_returns.csv")

BENCH = "^SP500TR"
HORIZONS = [1, 3, 5, 10]
JUDGED = [5, 10]  # 勝ち負けを判定する期間（1・3 年は参考のみ）
# 取得期間は固定（実行日を URL に入れず、.cache のキーを再現可能にする）
FETCH_START = date(1998, 12, 1)
AS_OF = date(2026, 12, 1)  # データの終端。これより後に満期が来る期間は欠損
GAP_DAYS = 10  # 窓開始・売却日の何日以内に取引日が無いと「系列が足りない」とみなすか
METHOD = "adjclose_avg_window_buy_hold"

OUT_FIELDS = (
    ["ticker", "window_start", "window_end", "entry_price", "bench_entry"]
    + [f for n in HORIZONS for f in
       ("ret_%dy" % n, "bench_%dy" % n, "excess_%dy" % n, "exit_date_%dy" % n, "missing_reason_%dy" % n)]
    + ["win_%dy" % n for n in JUDGED]
    + ["first_trade_date", "last_trade_date", "price_source_url", "bench_source_url", "method", "as_of", "note"]
)


# ---------- 純粋関数 ----------

def ts(d):
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


def chart_url(symbol):
    from urllib.parse import quote
    return ("https://query1.finance.yahoo.com/v8/finance/chart/%s?period1=%d&period2=%d&interval=1d"
            "&events=div%%7Csplit" % (quote(symbol, safe=""), ts(FETCH_START), ts(AS_OF + timedelta(days=1))))


def parse_series(text):
    """Yahoo の応答 JSON から [(date, adjclose)] を日付順で返す。取れなければ空。
    adjclose が無ければ close を使わず空にする（調整の有無を混ぜない）。"""
    try:
        r = json.loads(text)["chart"]["result"][0]
        stamps = r["timestamp"]
        adj = r["indicators"]["adjclose"][0]["adjclose"]
    except (TypeError, KeyError, IndexError, ValueError):
        return []
    out = []
    for t, c in zip(stamps, adj):
        if c is None or not math.isfinite(c) or c <= 0:
            continue
        out.append((datetime.fromtimestamp(t, tz=timezone.utc).date(), c))
    out.sort()
    return out


def add_years(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 2/29
        return d.replace(year=d.year + n, day=28)


def window_mean(series, start, end):
    vals = [c for d, c in series if start <= d <= end]
    return statistics.mean(vals) if vals else None


def last_on_or_before(series, target):
    """target 以前で最後の (date, value)。無ければ None。"""
    best = None
    for d, c in series:
        if d <= target:
            best = (d, c)
        else:
            break
    return best


def horizon_result(series, bench, start, end, n):
    """期間 n 年の結果。返り値は dict(ret, bench, excess, exit_date, reason)。reason が空でなければ値は None。"""
    empty = {"ret": None, "bench": None, "excess": None, "exit_date": None}
    target = add_years(end, n)
    if target > AS_OF:
        return dict(empty, reason="horizon_not_reached")
    if not series or series[0][0] > start + timedelta(days=GAP_DAYS):
        return dict(empty, reason="no_series_at_window")
    entry = window_mean(series, start, end)
    if entry is None:
        return dict(empty, reason="no_series_at_window")
    ex = last_on_or_before(series, target)
    if ex is None or (target - ex[0]).days > GAP_DAYS:
        return dict(empty, reason="series_ended_early")
    if not bench or bench[0][0] > start + timedelta(days=GAP_DAYS):
        return dict(empty, reason="no_benchmark")
    b_entry = window_mean(bench, start, end)
    b_ex = last_on_or_before(bench, ex[0])
    if b_entry is None or b_ex is None or (ex[0] - b_ex[0]).days > GAP_DAYS:
        return dict(empty, reason="no_benchmark")
    r = ex[1] / entry - 1.0
    b = b_ex[1] / b_entry - 1.0
    return {"ret": r, "bench": b, "excess": r - b, "exit_date": ex[0], "reason": ""}


def classify(excess):
    """超過成績から win / loss / tie。None は空文字。"""
    if excess is None:
        return ""
    if excess > 0:
        return "win"
    if excess < 0:
        return "loss"
    return "tie"


def build_row(ticker, start, end, series, bench, price_url, bench_url):
    entry = window_mean(series, start, end) if series else None
    b_entry = window_mean(bench, start, end) if bench else None
    row = {"ticker": ticker, "window_start": start.isoformat(), "window_end": end.isoformat(),
           "entry_price": fmt(entry), "bench_entry": fmt(b_entry),
           "first_trade_date": series[0][0].isoformat() if series else "",
           "last_trade_date": series[-1][0].isoformat() if series else "",
           "price_source_url": price_url, "bench_source_url": bench_url,
           "method": METHOD, "as_of": AS_OF.isoformat(), "note": ""}
    for n in HORIZONS:
        h = horizon_result(series, bench, start, end, n)
        row["ret_%dy" % n] = fmt(h["ret"])
        row["bench_%dy" % n] = fmt(h["bench"])
        row["excess_%dy" % n] = fmt(h["excess"])
        row["exit_date_%dy" % n] = h["exit_date"].isoformat() if h["exit_date"] else ""
        row["missing_reason_%dy" % n] = h["reason"]
        if n in JUDGED:
            row["win_%dy" % n] = classify(h["excess"])
    return row


def fmt(v):
    return "" if v is None else ("%.6f" % v)


# ---------- 副作用 ----------

def fetch(url):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest())
    if os.path.exists(p):
        return open(p, encoding="utf-8").read()
    time.sleep(0.2)
    r = subprocess.run(["curl", "-s", "-m", "60", "-A", UA, url], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("fetch failed: " + url)
    open(p, "w", encoding="utf-8").write(r.stdout)
    return r.stdout


def load_series(symbol):
    url = chart_url(symbol)
    try:
        return parse_series(fetch(url)), url
    except RuntimeError:
        return [], url


def main(argv):
    src = argv[1] if len(argv) > 1 else DEFAULT_IN
    dst = argv[2] if len(argv) > 2 else DEFAULT_OUT
    with open(src, newline="", encoding="utf-8") as f:
        holdings = list(csv.DictReader(f))
    bench, bench_url = load_series(BENCH)
    rows = []
    for h in holdings:
        series, url = load_series(h["ticker"])
        rows.append(build_row(h["ticker"], date.fromisoformat(h["window_start"]),
                              date.fromisoformat(h["window_end"]), series, bench, url, bench_url))
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUT_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print("rows=%d benchmark_points=%d -> %s" % (len(rows), len(bench), dst))
    for n in HORIZONS:
        ok = sum(1 for r in rows if r["ret_%dy" % n] != "")
        reasons = {}
        for r in rows:
            if r["missing_reason_%dy" % n]:
                reasons[r["missing_reason_%dy" % n]] = reasons.get(r["missing_reason_%dy" % n], 0) + 1
        extra = ""
        if n in JUDGED:
            c = {}
            for r in rows:
                c[r["win_%dy" % n]] = c.get(r["win_%dy" % n], 0) + 1
            extra = " win/loss/tie=%d/%d/%d" % (c.get("win", 0), c.get("loss", 0), c.get("tie", 0))
        print("%2dy: computed=%d missing=%s%s" % (n, ok, reasons, extra))


if __name__ == "__main__":
    main(sys.argv)
