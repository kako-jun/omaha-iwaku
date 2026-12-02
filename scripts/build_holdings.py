"""data/candidates.csv と data/manual_inputs.csv から data/holdings.csv を作る。

- method=xbrl の行: SEC の companyfacts API から財務を、Yahoo の日足チャートから株価を取得する。
- method=manual の行: data/manual_inputs.csv に人が転記した 10-K の値を使う（株価は同じ Yahoo）。
- 値が取れない場合は推測せず空欄にし、note に理由を残す。
指標の定義は docs/metrics-definition.md が正本。

実行: uv run python3 scripts/build_holdings.py
外部通信は curl を subprocess で呼ぶ（施設内プロキシでも通るため）。応答は .cache/ に保存する。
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
# 株式分割の履歴を取る期間（固定。1990-01-01〜2026-12-01）。この日より後の分割は取り込まない
SPLIT_HISTORY_START = date(1990, 1, 1)
SPLIT_HISTORY_END = date(2026, 12, 1)
# 参照決算が窓開始より何か月以上古いと note に注記するか
STALE_FY_MONTHS = 7

OUT_FIELDS = [
    "ticker", "name", "window_start", "window_end", "purchase_form", "purchase_source_url",
    "fy_end", "price_avg", "eps_diluted", "bvps", "net_income", "equity",
    "debt", "ni_history", "ni_years",
    "per", "pbr", "roe", "debt_to_equity", "ni_cv", "loss_years",
    "financials_source_url", "price_source_url", "method", "confidence", "note",
]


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


def ts(d):
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


def unadjust_factor(splits, t):
    """時刻 t より後に起きた分割の比率の積。Yahoo の分割補正済み終値に掛けて、t 当時の水準に戻す。
    splits は [(epoch秒, 比率 numerator/denominator)]。2:1 分割なら比率 2。"""
    f = 1.0
    for st, ratio in splits:
        if st > t:
            f *= ratio
    return f


def window_closes(stamps, closes, splits, start, end):
    """窓 [start, end] 内の日足終値を、分割補正を外した当時の水準にして返す。"""
    lo, hi = ts(start), ts(end) + 86400
    return [c * unadjust_factor(splits, t) for t, c in zip(stamps, closes)
            if c is not None and lo <= t < hi]


def split_ratio_between(splits, fy_end, window_end):
    """FY 末（含まない）から窓末（含む）までに起きた分割の比率の積。分割が無ければ 1.0。"""
    ratio = 1.0
    for st, r in splits:
        d = datetime.fromtimestamp(st, tz=timezone.utc).date()
        if fy_end < d <= window_end:
            ratio *= r
    return ratio


def adjust_for_split(eps, shares, ratio):
    """分割（比率 ratio）後の基準に EPS と株数を直す。EPS は割り、株数は掛ける。None はそのまま。"""
    return (eps / ratio if eps is not None else None,
            shares * ratio if shares is not None else None)


def price_window(ticker, start, end):
    """窓内の日足終値（分割のみ補正を外した当時の水準）の平均・最小・最大。"""
    p1, p2 = ts(start) - 86400, ts(end) + 86400
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%s?period1=%d&period2=%d"
           "&interval=1d&events=split" % (ticker, p1, p2))
    # 分割履歴は固定の終端日まで取る（実行時刻を URL に入れず、.cache のキーを再現可能にする）
    url_split = ("https://query1.finance.yahoo.com/v8/finance/chart/%s?period1=%d&period2=%d"
                 "&interval=3mo&events=split" % (ticker, ts(SPLIT_HISTORY_START), ts(SPLIT_HISTORY_END)))
    try:
        d = json.loads(fetch(url))["chart"]["result"][0]
        sp = json.loads(fetch(url_split))["chart"]["result"][0].get("events", {}).get("splits", {})
    except (TypeError, KeyError, IndexError, RuntimeError, ValueError):
        return None, None, None, url, []
    splits = sorted((v["date"], v["numerator"] / v["denominator"]) for v in sp.values())
    vals = window_closes(d["timestamp"], d["indicators"]["quote"][0]["close"], splits, start, end)
    if not vals:
        return None, None, None, url, splits
    return statistics.mean(vals), min(vals), max(vals), url, splits


def annual_facts(facts, concept, unit="USD"):
    """duration が約1年の事実を {end: 最初に報告された値} で返す（as originally reported）。"""
    node = facts.get("us-gaap", {}).get(concept)
    if not node or unit not in node["units"]:
        return {}
    best = {}
    for f in node["units"][unit]:
        if "start" not in f or not f.get("form", "").startswith("10-K"):
            continue
        s, e = date.fromisoformat(f["start"]), date.fromisoformat(f["end"])
        if not 340 <= (e - s).days <= 380:
            continue
        if e not in best or f["filed"] < best[e][1]:
            best[e] = (f["val"], f["filed"])
    return {k: v[0] for k, v in best.items()}


def instant_facts(facts, concept):
    node = facts.get("us-gaap", {}).get(concept)
    if not node or "USD" not in node["units"]:
        return {}
    best = {}
    for f in node["units"]["USD"]:
        if "start" in f or not f.get("form", "").startswith("10-K"):
            continue
        e = date.fromisoformat(f["end"])
        if e not in best or f["filed"] < best[e][1]:
            best[e] = (f["val"], f["filed"])
    return {k: v[0] for k, v in best.items()}


def equity_value(facts, at):
    """StockholdersEquity。複数の 10-K で値が食い違う場合は、非支配持分を含む総資本に最も近い値を採る。"""
    node = facts.get("us-gaap", {}).get("StockholdersEquity")
    if not node or "USD" not in node["units"]:
        return None
    vals = sorted((f["filed"], f["val"]) for f in node["units"]["USD"]
                  if "start" not in f and f["end"] == at.isoformat() and f.get("form", "").startswith("10-K"))
    if not vals:
        return None
    incl = instant_facts(facts, "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest").get(at)
    if incl is not None and len({v for _, v in vals}) > 1:
        return min((v for _, v in vals), key=lambda v: abs(v - incl))
    return vals[0][1]


def first(facts, concepts, getter, at):
    for c in concepts:
        d = getter(facts, c)
        if at in d:
            return d[at], c
    return None, None


def pick_fy_ends(fy_ends, start):
    """窓開始日以前に終わった通期決算の期末日を昇順で返す（開始日ちょうどに終わる決算を含む）。"""
    return sorted(e for e in fy_ends if e <= start)


def stale_fy_note(fy_end, window_start):
    """参照決算が窓開始より STALE_FY_MONTHS か月を超えて古いとき注記文を返す。それ以外は None。
    fy_end / window_start は ISO 日付文字列。月数は日数 / 30.4 の四捨五入。"""
    try:
        gap = (date.fromisoformat(window_start) - date.fromisoformat(fy_end)).days
    except (TypeError, ValueError):
        return None
    months = round(gap / 30.4)
    if gap / 30.4 > STALE_FY_MONTHS:
        return "reference FY ended about %d months before window start" % months
    return None


def xbrl_row(cik, start):
    url = "https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json" % int(cik)
    facts = json.loads(fetch(url))["facts"]
    ni_c = ["NetIncomeLoss", "ProfitLoss"]
    ni_all = {}
    for c in ni_c:
        for e, v in annual_facts(facts, c).items():
            ni_all.setdefault(e, (v, c))
    ends = pick_fy_ends(ni_all, start)
    if not ends:
        return None, url
    fy = ends[-1]
    hist = [(e, ni_all[e][0]) for e in ends if (fy - e).days <= 365 * 4 + 40]
    out = {"fy_end": fy.isoformat(), "financials_source_url": url}
    out["net_income"] = ni_all[fy][0]
    out["ni_history"] = ";".join("%s:%s" % (e.isoformat(), v) for e, v in hist)
    out["ni_years"] = len(hist)
    out["eps_diluted"] = first(facts, ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"],
                               lambda f, c: annual_facts(f, c, "USD/shares"), fy)[0]
    out["equity"] = equity_value(facts, fy)
    sh = first(facts, ["WeightedAverageNumberOfDilutedSharesOutstanding"],
               lambda f, c: annual_facts(f, c, "shares"), fy)[0]
    out["shares_diluted"] = sh
    # 負債: 優先順に探す。総額タグがなければ 長期(非流動)+流動 を合算
    debt, how = first(facts, ["DebtLongtermAndShorttermCombinedAmount", "LongTermDebt"], instant_facts, fy)
    if debt is None:
        lt, _ = first(facts, ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"], instant_facts, fy)
        cur, _ = first(facts, ["LongTermDebtCurrent", "DebtCurrent"], instant_facts, fy)
        if lt is not None:
            debt, how = lt + (cur or 0), "LongTermDebtNoncurrent+current"
    out["debt"] = debt
    if debt is None:
        d2, how = first(facts, ["SeniorNotes", "NotesPayable", "ConvertibleNotesPayable"], instant_facts, fy)
        if d2 is not None:
            debt = d2
            how = how + " (partial: only this tag found)"
    out["debt"] = debt
    out["debt_tag"] = how
    return out, url


def derive(r):
    """生の入力から指標を計算する。欠損や分母が非正なら None。"""
    price, eps, eq, ni, debt = (r.get(k) for k in ("price_avg", "eps_diluted", "equity", "net_income", "debt"))
    sh = r.get("shares_diluted")
    r["per"] = price / eps if price and eps and eps > 0 else None
    r["bvps"] = eq / sh if eq is not None and sh else None
    r["pbr"] = price / r["bvps"] if price and r["bvps"] and r["bvps"] > 0 else None
    r["roe"] = ni / eq if ni is not None and eq and eq > 0 else None
    r["debt_to_equity"] = debt / eq if debt is not None and eq and eq > 0 and not r.get("financial") else None
    hist = [float(x.split(":")[1]) for x in r["ni_history"].split(";")] if r.get("ni_history") else []
    r["loss_years"] = sum(1 for v in hist if v < 0) if hist else None
    if len(hist) >= 3:
        m = statistics.mean(hist)
        r["ni_cv"] = statistics.pstdev(hist) / abs(m) if m != 0 else None
    else:
        r["ni_cv"] = None
    return r


def confidence(r, notes):
    """high: 財務が SEC の構造化データ/10-K で取れ、主要3指標(PER/PBR/ROE)の入力が揃い、買付四半期が当初の 13F-HR で確認できる。
    medium: 入力タグの欠損（EPS/純資産/株数/負債）、13F の訂正版(-A)での初出、株価が日足平均でない、など1つでも当てはまる。
    low: 株価が取れない、または財務が転記できていない。"""
    joined = " ".join(notes)
    if r.get("price_avg") is None or r.get("net_income") is None:
        return "low"
    if (r.get("eps_diluted") is None or r.get("equity") is None or not r.get("shares_diluted")
            or (r.get("debt") is None and not r.get("financial"))
            or r["purchase_form"].endswith("-A") or "midpoint" in joined or "implied" in joined):
        return "medium"
    return "high"


def quarter_bounds(qend):
    e = date.fromisoformat(qend)
    s = date(e.year, e.month - 2, 1)
    return s, e


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        if not math.isfinite(v):
            return ""  # inf/NaN は欠損として空欄（round が例外になるのを防ぐ）
        if abs(v) >= 1e6:
            return "%d" % round(v)  # 大きい値は有効桁で丸めず整数で出す（xbrl 行の int 出力と揃える）
        return "%.4g" % v if abs(v) < 1e-3 else "%.4f" % v
    return str(v)


def main():
    cands = list(csv.DictReader(open(os.path.join(ROOT, "data", "candidates.csv"), encoding="utf-8")))
    manual = {}
    mp = os.path.join(ROOT, "data", "manual_inputs.csv")
    if os.path.exists(mp):
        for m in csv.DictReader(open(mp, encoding="utf-8")):
            manual[m["ticker"]] = m
    rows = []
    for c in cands:
        start, end = quarter_bounds(c["window_end"])
        r = {"ticker": c["ticker"], "name": c["name"], "window_start": start.isoformat(),
             "window_end": end.isoformat(), "purchase_form": c["purchase_form"], "purchase_source_url": c["purchase_source_url"],
             "method": c["method"], "financial": c["is_financial"] == "1"}
        notes = [c["note"]] if c["note"] else []
        pa, pmin, pmax, purl, splits = price_window(c["ticker"], start, end)
        m = manual.get(c["ticker"], {})
        if pa is None and m.get("price_avg"):
            pa, purl = float(m["price_avg"]), m.get("price_source_url", "")
        r["price_avg"], r["price_source_url"] = pa, purl
        if pa is None:
            notes.append("price unavailable")
        if c["method"] == "xbrl":
            x, _ = xbrl_row(c["cik"], start)
            if x is None:
                notes.append("no annual XBRL facts before window")
            else:
                r.update(x)
                if r.get("eps_diluted") is None:
                    notes.append("EPS tag missing (not in us-gaap annual facts)")
                if r.get("equity") is None:
                    notes.append("StockholdersEquity tag missing (custom tag or not reported)")
                if not r.get("shares_diluted"):
                    notes.append("diluted share count tag missing")
                if r.get("debt") is None:
                    notes.append("debt tag missing")
                elif x.get("debt_tag"):
                    notes.append("debt=" + x["debt_tag"])
                if r["ni_years"] < 5:
                    notes.append("NI history %d yrs only" % r["ni_years"])
        else:
            m = manual.get(c["ticker"])
            if m:
                for k in ("fy_end", "eps_diluted", "shares_diluted", "net_income", "equity", "debt",
                          "ni_history", "financials_source_url"):
                    v = m.get(k, "")
                    if k in ("fy_end", "ni_history", "financials_source_url"):
                        r[k] = v
                    else:
                        r[k] = float(v) if v != "" else None
                r["ni_years"] = len(r["ni_history"].split(";")) if r["ni_history"] else 0
                if m.get("note"):
                    notes.append(m["note"])
            else:
                notes.append("manual inputs missing")
        # FY末から窓末までに株式分割があれば、EPS と株数を窓の株価と同じ基準に直す
        if r.get("fy_end") and splits and len(r["fy_end"]) == 10:
            ratio = split_ratio_between(splits, date.fromisoformat(r["fy_end"]), end)
            if ratio != 1.0:
                r["eps_diluted"], r["shares_diluted"] = adjust_for_split(
                    r.get("eps_diluted"), r.get("shares_diluted"), ratio)
                notes.append("EPS/share count adjusted for %gx split between FY end and window" % ratio)
        if r.get("fy_end"):
            sn = stale_fy_note(r["fy_end"], start.isoformat())
            if sn:
                notes.append(sn)
        if r.get("financial"):
            notes.append("financial firm: debt_to_equity not computed")
        derive(r)
        r["confidence"] = confidence(r, notes)
        r["note"] = " | ".join(n for n in notes if n)
        rows.append(r)
    outp = os.path.join(ROOT, "data", "holdings.csv")
    with open(outp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUT_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: fmt(r.get(k)) for k in OUT_FIELDS})
    print("wrote %d rows to %s" % (len(rows), outp))


if __name__ == "__main__":
    sys.exit(main())
