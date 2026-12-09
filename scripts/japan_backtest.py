"""日本株の過去検証を計算する（Issue #54。手法の正本は docs/japan-backtest.md）。ネットワークは使わない。

使い方:
  uv run --with numpy python3 scripts/japan_backtest.py [--cache DIR] [--out DIR]
入力は japan_backtest_fetch.py のキャッシュと data/japan_backtest_delisted.csv（上場廃止の理由と価格）。
出力は data/japan_backtest_{picks,cohorts,index}.csv と japan_backtest.meta.json。
上場廃止の計算に足りない書類は、キャッシュの missing.json に書く。
"""
import argparse
import csv
import json
import os
import re
import statistics
import sys
import unicodedata
from collections import Counter
from datetime import date, timedelta

import edinet_fetch as ef
import japan_backtest_fetch as bf
import japan_screen as js
import prereg_a_stage as pas

BASE_YEARS = (2018, 2019, 2020, 2021)   # 基準日は各年の 3 月 31 日
DATA_END = date(2026, 12, 8)
HOLD_YEARS = 5
SEED_BASE = 20261202
N_DRAWS = 1000
DEI_INDUSTRY = ["jpdei_cor:IndustryCodeWhen%sFinancialStatementsArePreparedInAccordanceWithIndustrySpecificRegulationsDEI" % c
                for c in ("Consolidated", "")]
DEI_FINANCIAL = {"BNK": "銀行業", "SEC": "証券、商品先物取引業", "INS": "保険業", "IN1": "保険業", "IN2": "保険業",
                 "SPF": "その他金融業"}
EPS = ["jpcrp_cor:BasicEarningsLossPerShare%sSummaryOfBusinessResults" % s for s in ("IFRS", "JMIS", "USGAAP", "")]
DPS = ["jpcrp_cor:DividendPaidPerShareSummaryOfBusinessResults"]
TSR_NAMES = ("TotalShareholderReturn", "TotalShareholderReturnSummaryOfBusinessResults")
PROFILE_BLOCK = "jpcrp_cor:BusinessResultsOfReportingCompanyTextBlock"
TABLE_BLOCKS = ("jpcrp_cor:BusinessResultsOfGroupTextBlock", PROFILE_BLOCK)
ERA = {"平成": 1988, "令和": 2018}
PICK_FIELDS = ["cohort", "edinet_code", "sec_code", "name", "doc_id", "report_period_end", "roe", "debt_to_equity",
               "ni_cv", "per", "debt_check", "start", "end", "status", "end_doc_id", "return", "index_return", "excess",
               "note"]
COHORT_FIELDS = ["cohort", "as_of", "complete", "population", "selected", "excluded_before_base", "not_reached", "with_end_report",
                 "delisted_resolved", "unresolved", "evaluated", "portfolio", "index", "excess", "win",
                 "excess_unresolved_total_loss", "excess_unresolved_index", "excess_survivors",
                 "population_survivors", "population_excess", "random_quantile"]


# ---------- 純粋関数 ----------

def add_years(d, n):
    return pas.add_months(d, 12 * n)


def table_months(text):
    """経営指標の表の「決算年月」の列を、古い順の通算月のリストにする。読めなければ空。"""
    t = unicodedata.normalize("NFKC", text or "")
    i = t.find("決算年月")
    if i < 0:
        return []
    cell = re.compile(r"\s*(?:自?\s*)?(?:(平成|令和)\s*(\d{1,2}|元)|(20\d{2}))\s*(?:年|\.|/)\s*(\d{1,2})\s*月?期?")
    pos, out = i + len("決算年月"), []
    while len(out) < 5:
        m = cell.match(t, pos)
        if not m:
            break
        year = int(m[3]) if m[3] else ERA[m[1]] + (1 if m[2] == "元" else int(m[2]))
        out.append(year * 12 + int(m[4]))
        pos = m.end()
    return out if len(out) >= 2 else []


def fill_period_days(days, months):
    """確かめられない期（None）を、表の決算年月の間隔で埋める。days は新しい順、months は古い順。"""
    out = list(days)
    newest = months[::-1]
    for p in range(len(out)):
        if out[p] is not None or p >= len(newest):
            continue
        if p + 1 < len(newest):
            gap = newest[p] - newest[p + 1]
        elif p >= 1:
            gap = newest[p - 1] - newest[p]   # 表の最も古い列は、次の列との間隔で代える
        else:
            continue
        out[p] = 365 if gap == 12 else int(gap * 30.4)
    return out


def index_value(text):
    """本文の比較指標が配当込み TOPIX（業種別でない）なら、当期の値（％）。違う・読めないときは None。"""
    t = unicodedata.normalize("NFKC", text or "")
    i = t.find("株主総利回り")
    j = t.find("最高株価", i)
    if i < 0 or j < 0 or j - i > 600:
        return None
    seg = t[i:j]
    flat = re.sub(r"\s", "", seg)
    if "配当込" not in flat or not ("TOPIX" in flat or "東証株価指数" in flat) or "業種" in flat or "TOPIX-" in flat:
        return None
    # 値は小数点以下の桁が決まっていて区切りが無いので、小数点ごとに切り出す
    places = Counter(len(m) for m in re.findall(r"\.(\d{1,2})(?=\D|$)", seg))
    n = places.most_common(1)[0][0] if places else 1
    found = re.findall(r"(?:\d,\d{3}|\d{1,3})\.\d{%d}" % n, seg)
    return float(found[-1].replace(",", "")) if found else None


def common_value(values):
    """最も多い値（同数なら中央値）と、その値と一致した割合。"""
    rounded = [round(v, 1) for v in values]
    counts = Counter(rounded).most_common()
    top = [v for v, n in counts if n == counts[0][1]]
    value = round(statistics.median(top), 2)
    return value, sum(1 for v in rounded if abs(v - value) < 0.15) / len(rounded)


def end_report(ends, start):
    """start より後の期末を並べた 5 番目。5 本そろわない、または 5 年を超えて飛んでいれば None。"""
    later = sorted(e for e in ends if e > start)
    if len(later) < HOLD_YEARS or later[HOLD_YEARS - 1] > add_years(start, HOLD_YEARS) + timedelta(days=31):
        return None
    return later[HOLD_YEARS - 1]


def start_date(ends, as_of, last_before):
    """基準日以後で最初の期末。無ければ、直前の期末の 1 年後（以後）。"""
    after = sorted(e for e in ends if e >= as_of)
    if after and after[0] < add_years(as_of, 1):
        return after[0], True
    expected = last_before
    while expected < as_of:
        expected = add_years(expected, 1)
    return expected, False


def not_reached(ends, start, data_end=DATA_END):
    """5 年後の報告書がまだ提出されていないだけか（会社は提出を続けている）。"""
    end = add_years(start, HOLD_YEARS)
    return (end > pas.add_months(data_end, -3) and bool(ends)
            and max(ends) >= pas.add_months(data_end, -16))


def delisted_return(buy, dividends, exit_value):
    """（持ち分の価値 ＋ 受け取った配当）÷ 買値 − 1。いずれも買った 1 株あたり。"""
    return (exit_value + dividends) / buy - 1.0


def quantile(value, draws):
    less = sum(1 for d in draws if d < value)
    same = sum(1 for d in draws if d == value)
    return (less + 0.5 * same) / len(draws)


def random_means(pool, n, year, draws=N_DRAWS):
    """pool（EDINET コード順の超過成績）から非復元で n 件を draws 回。"""
    import numpy as np
    rng = np.random.default_rng([SEED_BASE, year])
    return [float(sum(pool[i] for i in rng.choice(len(pool), size=n, replace=False)) / n) for _ in range(draws)]


def mean(values):
    return sum(values) / len(values) if values else None


def summarize(picks):
    """該当社の行から、(i)(ii)(iii) と残った会社だけの超過成績を出す。"""
    done = [p for p in picks if p["status"] in ("end_report", "cash", "stock", "bankrupt")]
    unresolved = [p for p in picks if p["status"] == "unresolved"]
    survivors = [p for p in done if p["status"] == "end_report"]
    out = {"evaluated": len(done), "unresolved": len(unresolved),
           "delisted_resolved": len(done) - len(survivors), "with_end_report": len(survivors),
           "not_reached": sum(1 for p in picks if p["status"] == "not_reached"),
           "portfolio": mean([p["return"] for p in done]), "index": mean([p["index_return"] for p in done])}
    excess = [p["excess"] for p in done]
    known = [p for p in unresolved if p["index_return"] != ""]
    out["excess"] = mean(excess)
    out["win"] = "" if not excess else out["excess"] > 0
    out["excess_unresolved_total_loss"] = mean(excess + [-1.0 - p["index_return"] for p in known])
    out["excess_unresolved_index"] = mean(excess + [0.0 for _ in known])
    out["excess_survivors"] = mean([p["excess"] for p in survivors])
    return out


# ---------- 副作用: 読み込み ----------

class Store:
    """書類一覧と CSV のキャッシュ。"""

    def __init__(self, cache):
        self.cache = cache
        self.entries = bf.usable(bf.all_entries(cache, DATA_END))
        self.reports = {}   # {edinet: {期末: 行}}。同じ期末は提出が新しい方
        for e in sorted(self.entries, key=lambda x: (x.get("submitDateTime") or "", x.get("docID") or "")):
            if bf.is_report(e) and ef.parse_day(e.get("periodEnd")):
                self.reports.setdefault(e["edinetCode"], {})[ef.parse_day(e["periodEnd"])] = e
        self.amendments = {}
        by_id = {e["docID"]: e for e in self.entries if e.get("docID")}
        for e in self.entries:
            if bf.is_amendment(e):
                root = ef.amendment_root(e, by_id)
                if root:
                    self.amendments.setdefault(root, []).append(e)
        self.missing = set()
        self._facts = {}
        with open(os.path.join(cache, "Edinetcode.zip"), "rb") as f:
            self.codes = ef.parse_codelist(f.read())

    def facts(self, doc, amended=True):
        """報告書の CSV（amended なら訂正で上書き）。取れていなければ None。"""
        key = (doc["docID"], amended)
        if key not in self._facts:
            docs = [doc]
            if amended:
                docs += sorted(self.amendments.get(doc["docID"], []), key=lambda e: e.get("submitDateTime") or "")
            facts = None
            for d in docs:
                if d.get("csvFlag") != "1":
                    continue
                path = ef.csv_path(self.cache, d["docID"])
                if not os.path.exists(path):
                    self.missing.add(d["docID"])
                    continue
                try:
                    got = ef.read_zip_facts(path)
                except ef.ZIP_ERRORS + (csv.Error,):
                    continue
                facts = got if facts is None else {**facts, **got}
            self._facts[key] = facts
        return self._facts[key]

    def tsr(self, doc):
        """当期末の株主総利回り（1.234 = 123.4%）。無ければ None。"""
        facts = self.facts(doc) or {}
        for (el, ctx), (unit, text) in facts.items():
            if el.split(":")[-1] in TSR_NAMES and ctx in ("CurrentYearInstant_NonConsolidatedMember",
                                                          "CurrentYearDuration_NonConsolidatedMember"):
                v = ef.to_number(unit, text, "pure")
                if v is not None:
                    return v
        return None


def records_as_of(store, as_of, codes_wanted):
    """基準日の時点で公開されていた書類だけから、japan_screen の入力を作る。"""
    first = max(bf.LIST_START, pas.add_months(as_of, -pas.MAX_AGE_MONTHS))
    history = ef.load_entries(store.cache, ef.days_between(bf.LIST_START, as_of))
    selected = ef.select_reports(ef.load_entries(store.cache, ef.days_between(first, as_of)), history)
    periods = ef.report_periods(history)
    out = []
    for code in sorted(set(selected) & codes_wanted):
        doc = selected[code]["doc"]
        sec = (doc.get("secCode") or "").strip()
        info = {"listed": bool(sec), "sec_code": sec, "industry": store.codes.get(code, {}).get("industry", "")}
        rec = ef.build_record(selected[code], {code: info}, periods, store.cache, as_of)
        if not rec["extract_error"]:
            facts = ef.read_zip_facts(ef.csv_path(store.cache, doc["docID"]))
            if not rec["industry"]:
                for el in DEI_INDUSTRY:
                    flag = facts.get((el, "FilingDateInstant"), ("", ""))[1].upper()
                    if flag in DEI_FINANCIAL:
                        rec["industry"] = DEI_FINANCIAL[flag]
            for el in TABLE_BLOCKS if rec["consolidated"] else (PROFILE_BLOCK,):
                months = table_months(facts.get((el, "FilingDateInstant"), ("", ""))[1])
                if months:
                    rec["period_days"] = fill_period_days(rec["period_days"], months)
                    break
        out.append(rec)
    return out


def index_table(store, codes):
    """{(起点の年月, 終点の年月): [配当込み TOPIX の値]}。"""
    out = {}
    for code in codes:
        reports = store.reports.get(code, {})
        ends = sorted(reports)
        for i, end in enumerate(ends):
            if end < date.fromisoformat(bf.END_START):
                continue
            start = ends[i - HOLD_YEARS] if i >= HOLD_YEARS else add_years(end, -HOLD_YEARS)
            facts = store.facts(reports[end])
            if facts is None:
                continue
            v = index_value(facts.get((PROFILE_BLOCK, "FilingDateInstant"), ("", ""))[1])
            if v is not None:
                out.setdefault((month(start), month(end)), []).append(v)
    return out


def month(d):
    return d.strftime("%Y-%m")


def load_delisted(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return {r["edinet_code"]: r for r in csv.DictReader(f)}


def per_share(store, doc):
    """(期末の株価 = PER × 1 株利益 または None, 1 株配当 または None)。"""
    facts = store.facts(doc)
    if facts is None:
        return None, None
    price = None
    for consolidated in (True, False):
        ctx = ef.context(0, "Duration", consolidated)
        per, _ = ef.first_value(facts, ef.PER, ctx, unit="pure")
        eps, _ = ef.first_value(facts, EPS, ctx, unit="JPYPerShares")
        if per and eps and per > 0 and eps > 0:
            price = per * eps
            break
    dps = None
    for consolidated in (False, True):
        v, _ = ef.first_value(facts, DPS, ef.context(0, "Duration", consolidated), unit="JPYPerShares")
        if v is not None:
            dps = v
            break
    return price, dps


def split_factor(text, since, until):
    """"2020-04-01:2;2022-10-01:3" のうち、since より後・until 以前の比率の積。"""
    factor = 1.0
    for item in filter(None, (text or "").split(";")):
        day, ratio = item.split(":")
        if since < date.fromisoformat(day) <= until:
            factor *= float(ratio)
    return factor


def resolve_delisted(store, code, start, end, info):
    """上場廃止の会社の成績。戻り値: (status, 成績または None, 注記)。"""
    if not info or info["reason"] == "unresolved":
        return "unresolved", None, (info or {}).get("note", "理由を未確認")
    reason = info["reason"]
    if reason == "bankrupt":
        return "bankrupt", -1.0, info["note"]
    reports = store.reports.get(code, {})
    if start not in reports:
        return "unresolved", None, "起点の期の報告書が無く、買値が分からない"
    buy, _ = per_share(store, reports[start])
    if buy is None:
        return "unresolved", None, "起点の期の PER か 1 株利益が無く、買値が分からない"
    exit_day = date.fromisoformat(info["exit_date"])
    splits = info.get("splits", "")
    dividends = 0.0
    for period_end in sorted(reports):
        if start < period_end <= min(exit_day, end):
            _, dps = per_share(store, reports[period_end])
            if dps is None:
                return "unresolved", None, "保有中の配当が読めない（%s）" % period_end
            dividends += dps * split_factor(splits, start, period_end)
    shares = split_factor(splits, start, exit_day)
    dividends += float(info.get("extra_dividends") or 0) * shares
    if reason == "cash":
        return "cash", delisted_return(buy, dividends, float(info["cash_price"]) * shares), info["note"]
    ratio = float(info["ratio"]) * shares
    succ = store.reports.get(info["successor"], {})
    near = [d for d in succ if abs((d - end).days) <= 45]
    if not near:
        return "unresolved", None, "存続会社の終点の期の報告書が無い"
    last = min(near, key=lambda d: abs((d - end).days))
    price, _ = per_share(store, succ[last])
    if price is None:
        return "unresolved", None, "存続会社の終点の株価が出せない（PER か 1 株利益が無い）"
    for period_end in sorted(succ):
        if exit_day < period_end <= last:
            _, dps = per_share(store, succ[period_end])
            if dps is None:
                return "unresolved", None, "存続会社の配当が読めない（%s）" % period_end
            dividends += dps * ratio * split_factor(info.get("successor_splits", ""), exit_day, period_end)
    value = ratio * split_factor(info.get("successor_splits", ""), exit_day, last) * price
    return "stock", delisted_return(buy, dividends, value), info["note"]


def evaluate(store, code, as_of, report_end, index, delisted):
    """1 社の起点・終点・成績・指数。"""
    reports = store.reports.get(code, {})
    info = delisted.get(code)
    if info and info["reason"] == "before_base" and date.fromisoformat(info["exit_date"]) < as_of:
        return {"start": "", "end": "", "end_doc_id": "", "return": "", "index_return": "", "excess": "",
                "status": "excluded_before_base", "note": info["note"]}
    start, _ = start_date(reports, as_of, report_end)
    end = end_report(reports, start) if start in reports else None
    row = {"start": start.isoformat(), "end": "", "end_doc_id": "", "return": "", "index_return": "", "excess": "",
           "note": ""}
    window_end = end or add_years(start, HOLD_YEARS)
    row["end"] = window_end.isoformat()
    values = index.get((month(start), month(window_end)))
    if values:
        row["index_return"] = common_value(values)[0] / 100.0 - 1.0
    value = None
    if end is not None:
        row["end_doc_id"] = reports[end]["docID"]
        tsr = store.tsr(reports[end])
        if tsr is None:
            row["status"], row["note"] = "unresolved", "終点の報告書に株主総利回りが無い"
        else:
            row["status"], value = "end_report", tsr - 1.0
    elif not_reached(reports, start):
        row["status"] = "not_reached"
        return row
    else:
        row["status"], value, row["note"] = resolve_delisted(store, code, start, window_end, delisted.get(code))
    if value is not None:
        row["return"] = value
        if row["index_return"] == "":
            row["status"], row["note"] = "unresolved", "この期間の配当込み TOPIX の値が無い"
        else:
            row["excess"] = value - row["index_return"]
    return row


def run(cache, delisted_path):
    store = Store(cache)
    with open(os.path.join(cache, "candidates.json"), encoding="utf-8") as f:
        wanted = set(json.load(f))
    delisted = load_delisted(delisted_path)
    index = index_table(store, sorted(wanted))
    picks, cohorts, screens = [], [], {}
    for year in BASE_YEARS:
        as_of = date(year, 3, 31)
        rows, summary = js.screen(records_as_of(store, as_of, wanted), as_of)
        screens[year] = summary
        cohort = {k: "" for k in COHORT_FIELDS}
        cohort.update(cohort=year, as_of=as_of.isoformat(), complete=summary["complete"],
                      population=summary["n_population"])
        if summary["complete"]:
            mine, pool = [], []
            for r in rows:
                if r["excluded"]:
                    continue
                report_end = date.fromisoformat(r["period_end"])
                if r["passed"]:
                    got = evaluate(store, r["edinet_code"], as_of, report_end, index, delisted)
                    mine.append(dict(got, cohort=year, edinet_code=r["edinet_code"], sec_code=r["sec_code"],
                                     name=r["name"], doc_id=r["doc_id"], report_period_end=r["period_end"],
                                     roe=r["roe"], debt_to_equity=r["debt_to_equity"], ni_cv=r["ni_cv"], per=r["per"],
                                     debt_check=r["debt_check"]))
                else:
                    got = evaluate(store, r["edinet_code"], as_of, report_end, index, {})
                if got["status"] == "end_report" and got["excess"] != "":
                    pool.append((r["edinet_code"], got["return"], got["excess"]))
            pool.sort()
            cohort.update(selected=sum(1 for p in mine if p["status"] != "excluded_before_base"),
                          excluded_before_base=sum(1 for p in mine if p["status"] == "excluded_before_base"),
                          **summarize(mine))
            n = cohort["with_end_report"]
            cohort["population_survivors"] = mean([x[1] for x in pool])
            cohort["population_excess"] = mean([x[2] for x in pool])
            if n:
                cohort["random_quantile"] = quantile(cohort["excess_survivors"],
                                                     random_means([x[2] for x in pool], n, year))
            picks += mine
        cohorts.append(cohort)
    used = {(p["start"][:7], p["end"][:7]) for p in picks}
    index_rows = [{"start_month": k[0], "end_month": k[1], "topix_tr_percent": common_value(v)[0], "reports": len(v),
                   "agreement": common_value(v)[1]} for k, v in sorted(index.items()) if k in used]
    return store, picks, cohorts, index_rows, screens


def rounded(row):
    return {k: round(v, 6) if isinstance(v, float) else v for k, v in row.items()}


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rounded(r) for r in rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description="日本株の過去検証（Issue #54）")
    ap.add_argument("--cache", default=os.path.join(ef.ROOT, ".cache", "japan-backtest"))
    ap.add_argument("--out", default=os.path.join(ef.ROOT, "data"))
    ap.add_argument("--delisted", default=os.path.join(ef.ROOT, "data", "japan_backtest_delisted.csv"))
    a = ap.parse_args(argv)
    store, picks, cohorts, index_rows, screens = run(a.cache, a.delisted)
    os.makedirs(a.out, exist_ok=True)
    write_csv(os.path.join(a.out, "japan_backtest_picks.csv"), PICK_FIELDS, picks)
    write_csv(os.path.join(a.out, "japan_backtest_cohorts.csv"), COHORT_FIELDS, cohorts)
    write_csv(os.path.join(a.out, "japan_backtest_index.csv"),
              ["start_month", "end_month", "topix_tr_percent", "reports", "agreement"], index_rows)
    meta = {"documents_listed_until": DATA_END.isoformat(), "attribution": js.ATTRIBUTION,
            "disclaimer": js.DISCLAIMER,
            "screens": {y: {k: s[k] for k in ("n_records", "n_population", "n_financial", "n_excluded", "missing",
                                              "thresholds", "n_pass", "n_debt_check", "complete",
                                              "incomplete_reasons")} for y, s in screens.items()}}
    with open(os.path.join(a.out, "japan_backtest.meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
        f.write("\n")
    ef.write_atomic(os.path.join(a.cache, "missing.json"), json.dumps(sorted(store.missing)).encode("utf-8"))
    for c in cohorts:
        print(c["cohort"], "母集団", c["population"], "該当", c["selected"], "超過", c["excess"])
    if store.missing:
        print("未取得の書類 %d 件（missing.json）" % len(store.missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
