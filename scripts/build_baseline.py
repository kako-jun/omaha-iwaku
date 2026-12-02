"""実験3: data/holdings.csv の各銘柄の ROE が、同じ参照年の市場全体の ROE の分布の何パーセンタイルかを
data/baseline_roe_percentiles.csv に出す。

定義の正本は docs/baseline-definition.md（結果を計算する前に固定した）。
使い方: uv run python3 scripts/build_baseline.py [holdings.csv] [出力 csv]
外部取得は curl（SEC XBRL frames API）で、応答は .cache/baseline/ に保存する（git 管理外）。
.cache があればネットワーク無しで再計算できる。SEC への取得は User-Agent 必須・10 リクエスト/秒以内。
計算は純粋関数に分け、副作用（取得・読み書き）は fetch と main に寄せている。
"""
import bisect
import csv
import json
import os
import re
import subprocess
import sys
import time
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, ".cache", "baseline")
UA = "omaha-iwaku research"
DEFAULT_IN = os.path.join(ROOT, "data", "holdings.csv")
DEFAULT_OUT = os.path.join(ROOT, "data", "baseline_roe_percentiles.csv")

FRAMES_BASE = "https://data.sec.gov/api/xbrl/frames/us-gaap/%s/USD/%s.json"
MIN_WINDOW_START = date(2010, 1, 1)   # これより前の買付は対象外（定義 §1）
SIZE_THRESHOLD = 2_000_000_000        # 総資産（USD）。結果を見る前に固定（定義 §2.3）
WINSOR = 1.0                          # ROE を ±100% にウィンザー化（定義 §3）
ROE_TOL = 0.0001                      # 実験1の ROE との整合の許容（定義 §5）
NI_TAGS = ["NetIncomeLoss", "ProfitLoss"]
EQ_TAGS = ["StockholdersEquity",
           "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]
ASSET_TAG = "Assets"

OUT_FIELDS = ["ticker", "name", "cik", "fy_end", "ref_year", "period_end", "net_income", "equity",
              "total_assets", "roe_frames", "roe_exp1", "roe_diff", "pct_all", "pct_large",
              "n_all", "n_large", "n_net_income", "missing_reason", "missing_reason_large", "source_url"]


# ---------- 純粋関数 ----------

def ref_year(fy_end):
    """決算期間の中点を含む暦年（frames の暦年の割り当てと同じ規約）。期間は期末の約 1 年前〜期末と置く。"""
    return (fy_end - timedelta(days=182)).year


def duration_frame(year):
    return "CY%d" % year


def instant_frames(year):
    """参照年の期末日が入りうる瞬間値フレーム（前年 Q4 〜 翌年 Q1）。"""
    return ["CY%dQ4I" % (year - 1)] + ["CY%dQ%dI" % (year, q) for q in (1, 2, 3, 4)] + ["CY%dQ1I" % (year + 1)]


def frame_url(tag, period):
    return FRAMES_BASE % (tag, period)


def parse_frame(text):
    """frames の応答 JSON から {cik: {"val", "end", "name"}} を返す。形式が違えば空。"""
    try:
        data = json.loads(text)["data"]
    except (ValueError, KeyError, TypeError):
        return {}
    if not isinstance(data, list):
        return {}
    out = {}
    for e in data:
        try:
            out[int(e["cik"])] = {"val": float(e["val"]), "end": e["end"], "name": e.get("entityName", "")}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def instant_map(frames):
    """瞬間値フレームの列 → {(cik, end): val}。同じキーが複数フレームにあれば先のものを残す。"""
    out = {}
    for fr in frames:
        for cik, e in fr.items():
            out.setdefault((cik, e["end"]), e["val"])
    return out


def build_universe(ni_frames, eq_maps, assets_map):
    """1 参照年の全提出者を {cik: record} にする。
    ni_frames: NI_TAGS 順の parse_frame 結果。eq_maps: EQ_TAGS 順の instant_map 結果。assets_map: instant_map 結果。
    record: name, end, ni, equity, assets, status（ok / no_equity_match / nonpositive_equity）。"""
    ni = {}
    for fr in ni_frames:
        for cik, e in fr.items():
            ni.setdefault(cik, e)
    out = {}
    for cik, e in ni.items():
        eq = None
        for m in eq_maps:
            if (cik, e["end"]) in m:
                eq = m[(cik, e["end"])]
                break
        rec = {"name": e["name"], "end": e["end"], "ni": e["val"], "equity": eq,
               "assets": assets_map.get((cik, e["end"]))}
        if eq is None:
            rec["status"] = "no_equity_match"
        elif eq <= 0:
            rec["status"] = "nonpositive_equity"
        else:
            rec["status"] = "ok"
        out[cik] = rec
    return out


def winsorize(x, lim=WINSOR):
    return max(-lim, min(lim, x))


def roe_of(rec):
    """ウィンザー化前の ROE。純資産が正のときだけ。"""
    if rec.get("status") != "ok":
        return None
    return rec["ni"] / rec["equity"]


def distributions(universe, size_threshold=SIZE_THRESHOLD):
    """分布 (i) 全体と (ii) 大企業（総資産 >= 閾値）の、ウィンザー化した ROE の昇順リストを返す。
    ほかに分布外の内訳（件数）を返す。"""
    all_v, large_v = [], []
    n_ni = len(universe)
    n_no_eq = n_nonpos = n_no_assets = 0
    for rec in universe.values():
        r = roe_of(rec)
        if rec["status"] == "no_equity_match":
            n_no_eq += 1
        elif rec["status"] == "nonpositive_equity":
            n_nonpos += 1
        if r is None:
            continue
        w = winsorize(r)
        all_v.append(w)
        if rec["assets"] is None:
            n_no_assets += 1
        elif rec["assets"] >= size_threshold:
            large_v.append(w)
    all_v.sort()
    large_v.sort()
    stats = {"n_net_income": n_ni, "n_no_equity_match": n_no_eq, "n_nonpositive_equity": n_nonpos,
             "n_all": len(all_v), "n_large": len(large_v), "n_no_assets": n_no_assets}
    return all_v, large_v, stats


def midrank_percentile(value, sorted_vals, self_included=True):
    """中間順位の分位（0〜1）。(自分より小さい数 + 0.5 × 同値の数(自分を除く)) / 件数。
    value は分布と同じ（ウィンザー化済みの）尺度。self_included=True なら自分が分布に 1 件入っているとみなす。"""
    n = len(sorted_vals)
    if n == 0:
        return None
    lo = bisect.bisect_left(sorted_vals, value)
    hi = bisect.bisect_right(sorted_vals, value)
    ties = hi - lo - (1 if self_included else 0)
    if ties < 0:
        ties = 0
    return (lo + 0.5 * ties) / n


def cik_of(url):
    m = re.search(r"CIK0*(\d+)", url or "")
    return int(m.group(1)) if m else None


def eligible(h):
    """対象銘柄か。(対象か, 理由)。"""
    try:
        ws = date.fromisoformat(h["window_start"])
    except (KeyError, ValueError):
        return False, "bad_window_start"
    if ws < MIN_WINDOW_START:
        return False, "out_of_range_pre2010"
    if (h.get("roe") or "").strip() == "":
        return False, "exp1_roe_empty"
    if cik_of(h.get("financials_source_url")) is None:
        return False, "no_cik"
    if not (h.get("fy_end") or "").strip():
        return False, "no_fy_end"
    try:
        date.fromisoformat(h["fy_end"])
    except ValueError:
        return False, "bad_fy_end"
    return True, ""


def fmt(v, nd=6):
    if v is None:
        return ""
    if isinstance(v, float):
        s = ("%." + str(nd) + "f") % v
        return s[1:] if s.startswith("-") and float(s) == 0 else s  # 丸めて 0 なら -0.0000 を 0.0000 に
    return str(v)


def build_row(h, universe, all_v, large_v, stats, size_threshold=SIZE_THRESHOLD):
    """1 銘柄の出力行。universe は参照年の build_universe の結果（対象外なら None）。"""
    ok, reason = eligible(h)
    fy = h.get("fy_end", "")
    row = {k: "" for k in OUT_FIELDS}
    row.update({"ticker": h["ticker"], "name": h.get("name", ""), "fy_end": fy,
                "roe_exp1": h.get("roe", ""), "missing_reason": reason})
    cik = cik_of(h.get("financials_source_url"))
    if cik is not None:
        row["cik"] = cik
    if not ok:
        return row
    y = ref_year(date.fromisoformat(fy))
    row["ref_year"] = y
    row["source_url"] = frame_url(NI_TAGS[0], duration_frame(y))
    row.update({"n_all": stats["n_all"], "n_large": stats["n_large"], "n_net_income": stats["n_net_income"]})
    rec = universe.get(cik)
    if rec is None:
        row["missing_reason"] = "not_in_frames_net_income"
        return row
    row.update({"period_end": rec["end"], "net_income": fmt(rec["ni"], 0),
                "equity": fmt(rec["equity"], 0), "total_assets": fmt(rec["assets"], 0)})
    if rec["status"] != "ok":
        row["missing_reason"] = rec["status"]
        return row
    r = roe_of(rec)
    row["roe_frames"] = fmt(r, 4)
    row["roe_diff"] = fmt(r - float(h["roe"]), 4)
    w = winsorize(r)
    row["pct_all"] = fmt(midrank_percentile(w, all_v, True), 4)
    if rec["assets"] is None:
        row["missing_reason_large"] = "no_assets"
    elif rec["assets"] < size_threshold:
        row["missing_reason_large"] = "below_size_threshold"
    else:
        row["pct_large"] = fmt(midrank_percentile(w, large_v, True), 4)
    return row


# ---------- 副作用 ----------

def fetch(tag, period):
    """frames の応答（JSON 文字列）。.cache にあればそれを返す。取れなければ RuntimeError。"""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, "%s_%s.json" % (tag, period))
    if os.path.exists(p):
        return open(p, encoding="utf-8").read()
    time.sleep(0.2)  # 10 リクエスト/秒の上限より十分遅い
    r = subprocess.run(["curl", "-s", "-m", "120", "-A", UA, frame_url(tag, period)],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.startswith("{"):
        raise RuntimeError("fetch failed: %s %s" % (tag, period))
    open(p, "w", encoding="utf-8").write(r.stdout)
    return r.stdout


def load_frame(tag, period):
    try:
        return parse_frame(fetch(tag, period))
    except RuntimeError:
        return {}


def load_universe(year):
    """参照年の全提出者を取得（または .cache から読み）して build_universe にかける。"""
    ni_frames = [load_frame(t, duration_frame(year)) for t in NI_TAGS]
    eq_maps = [instant_map([load_frame(t, p) for p in instant_frames(year)]) for t in EQ_TAGS]
    assets_map = instant_map([load_frame(ASSET_TAG, p) for p in instant_frames(year)])
    return build_universe(ni_frames, eq_maps, assets_map)


def load_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main(argv):
    src = argv[1] if len(argv) > 1 else DEFAULT_IN
    dst = argv[2] if len(argv) > 2 else DEFAULT_OUT
    holdings = load_rows(src)
    years = sorted({ref_year(date.fromisoformat(h["fy_end"])) for h in holdings if eligible(h)[0]})
    dist = {}
    for y in years:
        universe = load_universe(y)
        all_v, large_v, stats = distributions(universe)
        dist[y] = (universe, all_v, large_v, stats)
        print("CY%d: net_income=%d no_equity_match=%d nonpositive_equity=%d all=%d large=%d (no_assets=%d)" % (
            y, stats["n_net_income"], stats["n_no_equity_match"], stats["n_nonpositive_equity"],
            stats["n_all"], stats["n_large"], stats["n_no_assets"]))
    rows = []
    for h in holdings:
        ok, _ = eligible(h)
        if ok:
            universe, all_v, large_v, stats = dist[ref_year(date.fromisoformat(h["fy_end"]))]
            rows.append(build_row(h, universe, all_v, large_v, stats))
        else:
            rows.append(build_row(h, None, [], [], {}))
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUT_FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    n_pct = sum(1 for r in rows if r["pct_all"] != "")
    print("rows=%d with_percentile_all=%d with_percentile_large=%d -> %s" % (
        len(rows), n_pct, sum(1 for r in rows if r["pct_large"] != ""), os.path.relpath(dst, ROOT)))
    reasons = {}
    for r in rows:
        for k in ("missing_reason", "missing_reason_large"):
            if r[k]:
                reasons[r[k]] = reasons.get(r[k], 0) + 1
    print("missing reasons: " + ", ".join("%s=%d" % kv for kv in sorted(reasons.items())))


if __name__ == "__main__":
    main(sys.argv)
