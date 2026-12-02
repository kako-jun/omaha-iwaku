"""事前登録（docs/simulation-preregistration.md）§9 の表のための、A 段通過数の実測。価格・成績は一切使わない。

形成日（各年 4 月末、2011〜2021）ごとに、as-filed（filed <= 形成日）の財務で
母集団（§2.1）と A 段（§4.1: C05 ROE 分位、C05/C08 負債比率、C06 一貫した収益力）を数え、
data/prereg_a_stage_counts.csv に出す。定義の正本は docs/simulation-preregistration.md。
データ源の選定理由と companyfacts との差は docs/prereg-a-stage-data.md。

使い方:
  uv run python3 scripts/prereg_a_stage.py fetch   [--cache DIR]   # SEC から取得し .cache/prereg/ に絞って保存（要ネットワーク）
  uv run python3 scripts/prereg_a_stage.py compute [--cache DIR] [--out CSV]   # ネットワーク無しで再計算
  uv run python3 scripts/prereg_a_stage.py check-roe [--holdings CSV] [--cache DIR]   # 実験 1 の ROE との一致確認
SEC への取得は User-Agent 必須・10 リクエスト/秒以内（本スクリプトは逐次取得で十分遅い）。
計算（純粋関数）と副作用（取得・読み書き）は分け、副作用は fetch_* / load_* / main に寄せる。
"""
import argparse
import bisect
import csv
import gzip
import io
import os
import re
import statistics
import subprocess
import sys
import zipfile
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CACHE = os.path.join(ROOT, ".cache", "prereg")
DEFAULT_OUT = os.path.join(ROOT, "data", "prereg_a_stage_counts.csv")
DEFAULT_HOLDINGS = os.path.join(ROOT, "data", "holdings.csv")
UA = "omaha-iwaku research"
FSDS_URL = "https://www.sec.gov/files/dera/data/financial-statement-data-sets/%s.zip"
FULLINDEX_URL = "https://www.sec.gov/Archives/edgar/full-index/%d/QTR%d/form.gz"

COHORT_YEARS = list(range(2011, 2022))
FIRST_QUARTER = (2009, 2)   # FSDS の最初の四半期
LAST_QUARTER = (2021, 2)    # 2021 年 4 月末の形成日までの提出を含む四半期
FORMS = {"10-K", "10-KT", "10-K/A", "10-KT/A"}          # §2.1
US_STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
                "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
MAX_AGE_MONTHS = 15          # §2.1 参照決算期の古さの上限
SIZE_THRESHOLD = 2_000_000_000   # §2.1 総資産（USD）
WINSOR = 1.0                 # §4.1 ROE を ±100% にウィンザー化
ROE_QUANTILE_NUM, ROE_QUANTILE_DEN = 3, 4   # 分位 >= 0.75（整数で比べる）
HIST_DAYS = 365 * 4 + 40     # 実験 1（build_holdings.py）と同じ「直近 5 期」の窓
MIN_HIST = 3

NI_TAGS = ["NetIncomeLoss", "ProfitLoss"]
EQ_TAGS = ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]
ASSET_TAG = "Assets"
DEBT_TOTAL_TAGS = ["DebtLongtermAndShorttermCombinedAmount", "LongTermDebt"]
DEBT_LT_TAGS = ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"]
DEBT_CUR_TAGS = ["LongTermDebtCurrent", "DebtCurrent"]
DEBT_PARTIAL_TAGS = ["SeniorNotes", "NotesPayable", "ConvertibleNotesPayable"]
INSTANT_TAGS = (EQ_TAGS + [ASSET_TAG] + DEBT_TOTAL_TAGS + DEBT_LT_TAGS + DEBT_CUR_TAGS + DEBT_PARTIAL_TAGS)
KEEP_TAGS = set(NI_TAGS) | set(INSTANT_TAGS)
NUM_QTRS = {t: "4" for t in NI_TAGS}
NUM_QTRS.update({t: "0" for t in INSTANT_TAGS})

OUT_FIELDS = ["cohort_year", "formation_date", "n_fullindex_ciks_18m", "n_fsds_10k_ciks_18m", "n_ref_fy",
              "n_size_equity_all", "n_no_stprinc", "n_nonus", "n_population",
              "n_roe_pass", "n_debt_applicable", "n_debt_pass", "n_c06_computable", "n_c06_pass",
              "n_a_pass", "n_debt_missing_fail", "debt_missing_share", "n_financial",
              "ref_age_months_min", "ref_age_months_p25", "ref_age_months_median", "ref_age_months_p75",
              "ref_age_months_max", "roe_median_pop", "debt_ratio_median", "cv_median"]


# ---------- 純粋関数 ----------

def formation_date(year):
    """各年 4 月末（暦日。休日の繰り下げは価格を使う段で行うので、ここでは 4/30 固定）。"""
    return date(year, 4, 30)


def add_months(d, n):
    """月を n 足す（日は月末に丸める）。"""
    y, m = divmod(d.year * 12 + (d.month - 1) + n, 12)
    m += 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    raise ValueError(d)


def to_date(s):
    return date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def to_int(d):
    return d.year * 10000 + d.month * 100 + d.day


def int_to_date(i):
    return date(i // 10000, (i // 100) % 100, i % 100)


def quarters(first, last):
    out, (y, q) = [], first
    while (y, q) <= last:
        out.append((y, q))
        y, q = (y, q + 1) if q < 4 else (y + 1, 1)
    return out


def quantile(sorted_vals, p):
    """線形補間の分位（numpy の既定と同じ）。"""
    n = len(sorted_vals)
    if n == 0:
        return None
    h = (n - 1) * p
    lo = int(h)
    hi = min(lo + 1, n - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (h - lo)


def winsorize(x, w=WINSOR):
    return max(-w, min(w, x))


def midrank_T(sorted_vals, x):
    lo = bisect.bisect_left(sorted_vals, x)
    hi = bisect.bisect_right(sorted_vals, x)
    return 2 * lo + (hi - lo)


def roe_passes(T, n):
    """分位 T/(2n) >= 3/4 ⇔ 4T >= 3*2n。"""
    return ROE_QUANTILE_DEN * T >= ROE_QUANTILE_NUM * 2 * n


def is_financial(sic):
    try:
        return 6000 <= int(sic) <= 6499
    except (TypeError, ValueError):
        return False


def ni_cv(hist):
    """変動係数 = 母標準偏差 / |平均|。3 期未満・平均 0 は None（実験 1 と同じ）。"""
    if len(hist) < MIN_HIST:
        return None
    m = statistics.mean(hist)
    if m == 0:
        return None
    return statistics.pstdev(hist) / abs(m)


def resolve(records, F):
    """records: [(filed, adsh, tag, ddate, qtrs, value)] を filed 昇順で並べたもの。
    filed <= F（F は yyyymmdd の整数）の最新値を {(tag, ddate, qtrs): value} で返す（§3: filed <= 形成日の最新）。"""
    out = {}
    for filed, _adsh, tag, ddate, qtrs, value in records:
        if filed > F:
            break
        out[(tag, ddate, qtrs)] = value
    return out


def pick_ni(vals):
    """{(tag, ddate, qtrs): value} から、通期（qtrs=4）の純利益 {end: value}（NetIncomeLoss 優先、無ければ ProfitLoss）。"""
    ni = {}
    for tag in NI_TAGS:
        for (t, d, q), v in vals.items():
            if t == tag and q == "4" and d not in ni:
                ni[d] = v
    return ni


def pick_instant(vals, tags, end):
    """優先順に tags を探し、end 時点の値と使ったタグを返す。"""
    for tag in tags:
        v = vals.get((tag, end, "0"))
        if v is not None:
            return v, tag
    return None, None


def pick_debt(vals, end):
    """有利子負債（metrics-definition §4 の優先順。実験 1 の xbrl_row と同じ）。取れなければ (None, None)。"""
    debt, how = pick_instant(vals, DEBT_TOTAL_TAGS, end)
    if debt is None:
        lt, _ = pick_instant(vals, DEBT_LT_TAGS, end)
        cur, _ = pick_instant(vals, DEBT_CUR_TAGS, end)
        if lt is not None:
            debt, how = lt + (cur or 0), "LongTermDebtNoncurrent+current"
    if debt is None:
        d2, how2 = pick_instant(vals, DEBT_PARTIAL_TAGS, end)
        if d2 is not None:
            debt, how = d2, how2 + " (partial)"
    return debt, how


def company_snapshot(records, F, subs):
    """1 社の形成日 F 時点のスナップショット。参照決算期が無い（期末が 15 か月超古い・純利益なし）ときは None。
    subs: [(filed, stprinc, countryinc, sic)] を filed 昇順で（その CIK の 10-K 系提出）。"""
    vals = resolve(records, to_int(F))
    ni = pick_ni(vals)
    if not ni:
        return None
    end_i = max(ni)
    end = int_to_date(end_i)
    if end < add_months(F, -MAX_AGE_MONTHS):
        return None
    eq, _ = pick_instant(vals, EQ_TAGS, end_i)
    assets, _ = pick_instant(vals, [ASSET_TAG], end_i)
    debt, debt_tag = pick_debt(vals, end_i)
    hist = [ni[e] for e in sorted(ni) if e <= end_i and (end - int_to_date(e)).days <= HIST_DAYS]
    Fi = to_int(F)
    # 設立地: stprinc か countryinc のどちらかが空でない最新の提出の値。両方空の提出しか無ければ「取れない」
    inc = next(((st, co) for f, st, co, _ in reversed(subs) if f <= Fi and (st or co)), ("", ""))
    stprinc, countryinc = inc
    sic = next((c for f, _, _, c in reversed(subs) if f <= Fi and c), "")
    return {"end": end, "age_months": (F - end).days / 30.4, "ni": ni[end_i], "equity": eq, "assets": assets,
            "debt": debt, "debt_tag": debt_tag, "hist": hist, "stprinc": stprinc, "countryinc": countryinc, "sic": sic}


def unknown_inc(s):
    """設立地が「取れない」: 州が空で、国も空または US（州の無い US は州を特定できない）。外国の設立地（KY・BM など）は「取れた・非米国」。"""
    return not s["stprinc"] and s["countryinc"] in ("", "US")


def a_stage(snaps):
    """snaps: {cik: snapshot}（参照決算期あり）。母集団の判定と A 段の判定を数える。
    返り値: (行 dict（件数類）, {cik: 判定内訳})。"""
    size_all = {c: s for c, s in snaps.items()
                if s["assets"] is not None and s["assets"] >= SIZE_THRESHOLD and s["equity"] is not None and s["equity"] > 0}
    n_no_st = sum(1 for s in size_all.values() if unknown_inc(s))
    n_nonus = sum(1 for s in size_all.values() if not unknown_inc(s) and s["stprinc"] not in US_STATES)
    pop = {c: s for c, s in size_all.items() if s["stprinc"] in US_STATES}
    roe = {c: winsorize(s["ni"] / s["equity"]) for c, s in pop.items()}
    roe_sorted = sorted(roe.values())
    n = len(roe_sorted)
    fin = {c: is_financial(s["sic"]) for c, s in pop.items()}
    ratio = {c: s["debt"] / s["equity"] for c, s in pop.items() if not fin[c] and s["debt"] is not None}
    debt_med = statistics.median(ratio.values()) if ratio else None
    cv = {c: ni_cv(s["hist"]) for c, s in pop.items()}
    cv = {c: v for c, v in cv.items() if v is not None}
    cv_med = statistics.median(cv.values()) if cv else None
    res = {}
    for c, s in pop.items():
        roe_ok = roe_passes(midrank_T(roe_sorted, roe[c]), n)
        if fin[c]:
            debt_ok, debt_missing = True, False   # 金融業は負債比率の基準を適用しない（§4.1）
        elif s["debt"] is None:
            debt_ok, debt_missing = False, True   # タグ欠損はスクリーン不合格
        else:
            debt_ok, debt_missing = ratio[c] <= debt_med, False
        c06_ok = (c in cv) and sum(1 for x in s["hist"] if x < 0) == 0 and cv[c] <= cv_med
        res[c] = {"roe_ok": roe_ok, "debt_ok": debt_ok, "debt_missing": debt_missing, "c06_ok": c06_ok,
                  "fin": fin[c], "a_ok": roe_ok and debt_ok and c06_ok}
    ages = sorted(s["age_months"] for s in pop.values())
    nonfin = sum(1 for c in pop if not fin[c])
    miss = sum(1 for r in res.values() if r["debt_missing"])
    row = {"n_ref_fy": len(snaps), "n_size_equity_all": len(size_all), "n_no_stprinc": n_no_st, "n_nonus": n_nonus,
           "n_population": len(pop),
           "n_roe_pass": sum(r["roe_ok"] for r in res.values()),
           "n_debt_applicable": nonfin,
           "n_debt_pass": sum(1 for c, r in res.items() if r["debt_ok"] and not r["fin"]),
           "n_c06_computable": len(cv), "n_c06_pass": sum(r["c06_ok"] for r in res.values()),
           "n_a_pass": sum(r["a_ok"] for r in res.values()),
           "n_debt_missing_fail": miss, "debt_missing_share": (miss / nonfin) if nonfin else "",
           "n_financial": sum(1 for r in res.values() if r["fin"]),
           "ref_age_months_min": ages[0] if ages else "", "ref_age_months_p25": quantile(ages, 0.25) if ages else "",
           "ref_age_months_median": quantile(ages, 0.5) if ages else "",
           "ref_age_months_p75": quantile(ages, 0.75) if ages else "", "ref_age_months_max": ages[-1] if ages else "",
           "roe_median_pop": statistics.median(roe_sorted) if roe_sorted else "",
           "debt_ratio_median": debt_med if debt_med is not None else "",
           "cv_median": cv_med if cv_med is not None else ""}
    return row, res


def first_filed_roe(records, end, tol_days=16):
    """実験 1 と同じ「最初に提出された値」（純利益は NetIncomeLoss、無ければ ProfitLoss。純資産は StockholdersEquity、無ければ非支配持分を含む包括タグ）で、
    期末 end（date）の ROE を返す（突合用）。FSDS の ddate は月末に丸められる（52・53 週決算の期末が数日ずれる）ので、
    期末との差が tol_days 日以内の ddate を同じ期末とみなす。取れなければ None。"""
    ni = {}
    eqs = {}
    for filed, _a, tag, ddate, qtrs, value in records:
        if abs((int_to_date(ddate) - end).days) > tol_days:
            continue
        if tag in NI_TAGS and qtrs == "4":
            if tag not in ni or filed < ni[tag][1]:
                ni[tag] = (value, filed)
        if tag in EQ_TAGS and qtrs == "0" and (tag not in eqs or filed < eqs[tag][1]):
            eqs[tag] = (value, filed)
    eq = next((eqs[t][0] for t in EQ_TAGS if t in eqs), None)
    v = next((ni[t][0] for t in NI_TAGS if t in ni), None)
    if v is None or not eq or eq <= 0:
        return None
    return v / eq


# ---------- 副作用（取得・読み書き） ----------

def curl(url, dest):
    r = subprocess.run(["curl", "-sS", "--fail", "--retry", "3", "-A", UA, "-o", dest, url])
    return r.returncode == 0


def filter_fsds_zip(zpath):
    """FSDS の zip から 10-K 系の sub 行と、必要タグの num 行（無次元・USD・us-gaap）だけを返す。"""
    with zipfile.ZipFile(zpath) as z:
        with z.open("sub.txt") as f:
            rd = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8", errors="replace"), delimiter="\t", quoting=csv.QUOTE_NONE)
            subs = {r["adsh"]: (r["cik"], r["sic"], r["countryinc"], r["stprinc"], r["form"], r["period"], r["filed"])
                    for r in rd if r["form"] in FORMS}
        rows = []
        with z.open("num.txt") as f:
            rd = csv.reader(io.TextIOWrapper(f, encoding="utf-8", errors="replace"), delimiter="\t", quoting=csv.QUOTE_NONE)
            hdr = next(rd)
            ix = {h: i for i, h in enumerate(hdr)}
            seg = ix.get("segments")
            for r in rd:
                if r[ix["adsh"]] not in subs:
                    continue
                tag = r[ix["tag"]]
                if tag not in KEEP_TAGS or r[ix["uom"]] != "USD" or not r[ix["version"]].startswith("us-gaap"):
                    continue
                if r[ix["qtrs"]] != NUM_QTRS[tag] or r[ix["coreg"]] or (seg is not None and r[seg]):
                    continue
                if not r[ix["value"]]:
                    continue
                rows.append((r[ix["adsh"]], tag, r[ix["ddate"]], r[ix["qtrs"]], r[ix["value"]]))
        return subs, rows


def filter_fullindex(gzpath):
    """form.gz から 10-K 系の (cik, filed) を返す。固定幅: 先頭 12 桁が form type、末尾が日付とパス。"""
    out = []
    with gzip.open(gzpath, "rt", encoding="latin-1") as f:
        for line in f:
            form = line[:12].strip()
            if form not in FORMS:
                continue
            parts = line.split()
            try:
                date_s, path = parts[-2], parts[-1]
                cik = path.split("/")[2]
                out.append((cik, date_s.replace("-", ""), form))
            except IndexError:
                continue
    return out


def fetch_all(cache):
    os.makedirs(cache, exist_ok=True)
    tmp = os.path.join(cache, "tmp")
    os.makedirs(tmp, exist_ok=True)
    for y, q in quarters(FIRST_QUARTER, LAST_QUARTER):
        name = "%dq%d" % (y, q)
        sub_p, num_p = (os.path.join(cache, "%s_%s.tsv" % (k, name)) for k in ("sub", "num"))
        if not os.path.exists(num_p):
            z = os.path.join(tmp, name + ".zip")
            if not curl(FSDS_URL % name, z):
                print("FAILED", name, file=sys.stderr)
                continue
            subs, rows = filter_fsds_zip(z)
            with open(sub_p, "w", encoding="utf-8") as f:
                for adsh, v in sorted(subs.items()):
                    f.write("\t".join((adsh,) + v) + "\n")
            with open(num_p + ".part", "w", encoding="utf-8") as f:
                for r in rows:
                    f.write("\t".join(r) + "\n")
            os.replace(num_p + ".part", num_p)
            os.remove(z)
            print(name, "sub", len(subs), "num", len(rows), flush=True)
        idx_p = os.path.join(cache, "fullindex_%s.tsv" % name)
        if not os.path.exists(idx_p) and (y, q) >= (2009, 2):
            g = os.path.join(tmp, "form_%s.gz" % name)
            if curl(FULLINDEX_URL % (y, q), g):
                rows = filter_fullindex(g)
                with open(idx_p, "w", encoding="utf-8") as f:
                    for r in rows:
                        f.write("\t".join(r) + "\n")
                os.remove(g)
                print(name, "fullindex", len(rows), flush=True)


def load_cache(cache):
    """戻り値: (records_by_cik, subs_by_cik, fullindex_by_cik)。
    records: cik -> [(filed, adsh, tag, ddate, qtrs, value)] を filed 昇順。"""
    sub_meta, subs_by_cik, fi = {}, {}, {}
    names = sorted(n for n in os.listdir(cache) if n.startswith("sub_"))
    for n in names:
        for line in open(os.path.join(cache, n), encoding="utf-8"):
            adsh, cik, sic, countryinc, stprinc, form, period, filed = line.rstrip("\n").split("\t")
            sub_meta[adsh] = (int(cik), int(filed))
            subs_by_cik.setdefault(int(cik), []).append((int(filed), stprinc, countryinc, sic))
    for v in subs_by_cik.values():
        v.sort()
    records = {}
    for n in sorted(x for x in os.listdir(cache) if x.startswith("num_")):
        for line in open(os.path.join(cache, n), encoding="utf-8"):
            adsh, tag, ddate, qtrs, value = line.rstrip("\n").split("\t")
            m = sub_meta.get(adsh)
            if m is None:
                continue
            records.setdefault(m[0], []).append((m[1], adsh, tag, int(ddate), qtrs, float(value)))
    for v in records.values():
        v.sort()
    for n in sorted(x for x in os.listdir(cache) if x.startswith("fullindex_")):
        for line in open(os.path.join(cache, n), encoding="utf-8"):
            cik, filed, _form = line.rstrip("\n").split("\t")
            fi.setdefault(int(cik), []).append(int(filed))
    return records, subs_by_cik, fi


def count_window_ciks(by_cik, F, months=18):
    """filed が (F - months, F] にある提出が 1 つでもある CIK の数。by_cik: cik -> [filed 日の int]。"""
    lo, hi = to_int(add_months(F, -months)), to_int(F)
    return sum(1 for fl in by_cik.values() if any(lo < f <= hi for f in fl))


def compute_all(records, subs_by_cik, fi):
    rows = []
    fsds_filed = {c: [x[0] for x in v] for c, v in subs_by_cik.items()}
    for year in COHORT_YEARS:
        F = formation_date(year)
        snaps = {}
        for cik, recs in records.items():
            s = company_snapshot(recs, F, subs_by_cik.get(cik, []))
            if s is not None:
                snaps[cik] = s
        row, _ = a_stage(snaps)
        row.update({"cohort_year": year, "formation_date": F.isoformat(),
                    "n_fullindex_ciks_18m": count_window_ciks(fi, F),
                    "n_fsds_10k_ciks_18m": count_window_ciks(fsds_filed, F)})
        rows.append(row)
        print(year, row["n_population"], row["n_a_pass"], file=sys.stderr, flush=True)
    return rows


def fmt(v):
    if isinstance(v, float):
        return "%.4f" % v
    return v


def write_csv(rows, out):
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUT_FIELDS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: fmt(r.get(k, "")) for k in OUT_FIELDS})


def check_roe(records, holdings_path):
    """実験 1 の holdings.csv の ROE と、FSDS の「最初に提出された値」から出した ROE の一致を見る。"""
    ok = bad = miss = 0
    for r in csv.DictReader(open(holdings_path, encoding="utf-8")):
        m = re.search(r"CIK(\d+)\.json", r.get("financials_source_url", ""))   # holdings.csv に cik 列は無い
        if not r.get("fy_end") or not r.get("roe") or not m:
            continue
        try:
            cik, end = int(m.group(1)), date.fromisoformat(r["fy_end"])
        except ValueError:
            continue
        got = first_filed_roe(records.get(cik, []), end)
        want = float(r["roe"])
        if got is None:
            miss += 1
            print("MISSING", r["ticker"], r["fy_end"], want)
        elif abs(got - want) <= 0.0001:
            ok += 1
            print("OK     ", r["ticker"], r["fy_end"], "%.4f %.4f" % (got, want))
        else:
            bad += 1
            print("DIFF   ", r["ticker"], r["fy_end"], "fsds=%.4f exp1=%.4f" % (got, want))
    print("ok=%d diff=%d missing=%d" % (ok, bad, miss))
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "compute", "check-roe"])
    ap.add_argument("--cache", default=DEFAULT_CACHE)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--holdings", default=DEFAULT_HOLDINGS)
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        fetch_all(a.cache)
        return 0
    records, subs_by_cik, fi = load_cache(a.cache)
    if a.cmd == "check-roe":
        return 0 if check_roe(records, a.holdings) == 0 else 1
    rows = compute_all(records, subs_by_cik, fi)
    write_csv(rows, a.out)
    print("wrote", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
