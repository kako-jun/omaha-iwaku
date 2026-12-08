"""日本株の正規化レコードに、事前登録（docs/simulation-preregistration.md §4）の 4 条件を当てる（Issue #47）。

条件の番号は現在の台帳（data/criteria.csv）で C07（ROE）・C17（負債比率）・C06（一貫した収益力）・C18（PER の近似）。
A 段（C07・C17・C06）の判定は凍結済みの scripts/prereg_a_stage.py の a_stage をそのまま呼ぶ。閾値は日本向けに調整しない。
レコードの形式・事前登録との違い・限界の正本は docs/japan-screen.md。ネットワークは使わない。

使い方:
  uv run python3 scripts/japan_screen.py --records .cache/edinet/records-YYYY-MM-DD.jsonl --as-of YYYY-MM-DD [--out DIR]
通過した会社は全件を証券コード順に出す（順位付け・手による取捨はしない）。
欠けている・疑わしいときは合格にしない。データが足りないとき（complete=false）は passed.csv を出さず、終了コード 2。
"""
import argparse
import csv
import json
import math
import os
import statistics
import sys
from datetime import date

import prereg_a_stage as pas

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT_ROOT = os.path.join(ROOT, ".cache", "japan")
SCHEMA = 1
ANNUAL_DAYS = (330, 400)   # 通期とみなす期の日数（事前登録 §2.1 の約 330〜400 日）
SIZE_THRESHOLD_JPY = 300_000_000_000   # 総資産 3,000 億円（事前登録の 20 億ドルに対応させた線）
# 事前登録 §4.4 の SIC 6000〜6499（銀行・信用・証券・保険）に対応させた EDINET の提出者業種
FINANCIAL_INDUSTRIES = {"銀行業", "証券、商品先物取引業", "保険業", "その他金融業"}

ATTRIBUTION = ("出典：EDINET閲覧（提出）サイト（https://disclosure2.edinet-fsa.go.jp/）、"
               "PDL1.0（https://www.digital.go.jp/resources/open_data/public_data_license_v1.0）。"
               "有価証券報告書の値をもとに omaha-iwaku が抽出・計算して作成（国が作成した未加工の情報ではありません）。")
DISCLAIMER = "情報提供・教育目的の分析であり、投資助言ではありません。個別銘柄の売買を勧めるものではありません。"

# 母集団から除く理由（上から順に最初に当たったもの 1 つに数える）
EXCLUSIONS = ["extract_error", "period_end_missing", "submitted_missing", "filed_after_as_of", "period_after_as_of", "stale_period",
              "period_length_missing", "irregular_period",
              "total_assets_missing", "below_size", "equity_missing", "non_positive_equity", "net_income_missing"]

COMPANY_FIELDS = ["sec_code", "name", "edinet_code", "doc_id", "period_end", "submitted", "industry", "financial",
                  "accounting_standard", "consolidated", "excluded", "total_assets", "equity", "equity_basis",
                  "roe", "debt", "debt_to_equity", "ni_periods", "loss_years", "ni_cv", "per",
                  "c07_roe_ok", "c17_debt_ok", "c06_consistent_ok", "c18_per_ok", "ni_gap", "ni_period_problem",
                  "unapplied_amendments",
                  "passed", "debt_check", "debt_basis", "judgement"]

# 結果として使わない線（4 条件の閾値ではなく、データの欠けの検査。実データを見る前に置いた暫定値）
QUALITY_LIMITS = {"extract_error": 0.05, "key_value_missing": 0.05,
                  "debt_missing_nonfinancial": 0.5, "per_missing_listed": 0.5, "history_unverified": 0.5}
VERDICT_FIELDS = ["c07_roe_ok", "c17_debt_ok", "c06_consistent_ok", "c18_per_ok", "passed", "judgement"]


def number(v):
    """有限の数だけを返す。それ以外（None・文字列・bool・NaN・inf）は None。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def parse_day(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def history(rec):
    """直近 5 期の純利益（新しい順の配列。欠けは null）から、取れた期だけを返す。"""
    ni = rec.get("net_income") or []
    return [v for v in (number(x) for x in ni[:5]) if v is not None]


def has_gap(rec):
    """直近 5 期の途中に欠けた年があるか（古い側がまとめて無いのは欠けに数えない）。"""
    present = [number(x) is not None for x in (rec.get("net_income") or [])[:5]]
    while present and not present[-1]:
        present.pop()
    return not all(present)


def days_of(rec, i):
    days = rec.get("period_days") or []
    return number(days[i]) if i < len(days) else None


def is_annual(days):
    return days is not None and ANNUAL_DAYS[0] <= days <= ANNUAL_DAYS[1]


def period_problem(rec):
    """純利益がある過去の期のうち、変則（irregular）や長さを確かめられない（unverified）期があるか。無ければ空。"""
    used = [i for i, v in enumerate((rec.get("net_income") or [])[:5]) if number(v) is not None]
    if any(days_of(rec, i) is not None and not is_annual(days_of(rec, i)) for i in used):
        return "irregular"
    if any(days_of(rec, i) is None for i in used):
        return "unverified"
    return ""


def annual_history(rec):
    """変則と分かっている期の純利益を除いた履歴（事前登録は通期の値だけを数える）。"""
    return history({"net_income": [v if days_of(rec, i) is None or is_annual(days_of(rec, i)) else None
                                   for i, v in enumerate((rec.get("net_income") or [])[:5])]})


def is_listed(rec):
    return rec.get("listed") is True and bool(rec.get("sec_code"))


def exclusion_reason(rec, as_of):
    if rec.get("extract_error"):
        return "extract_error"
    end = parse_day(rec.get("period_end"))
    if end is None:
        return "period_end_missing"
    filed = parse_day(rec.get("submitted"))
    if filed is None:
        return "submitted_missing"
    if filed > as_of:
        return "filed_after_as_of"
    if end > as_of:
        return "period_after_as_of"
    if end < pas.add_months(as_of, -pas.MAX_AGE_MONTHS):
        return "stale_period"
    if days_of(rec, 0) is None:
        return "period_length_missing"
    if not is_annual(days_of(rec, 0)):
        return "irregular_period"
    assets = number(rec.get("total_assets"))
    if assets is None:
        return "total_assets_missing"
    if assets < SIZE_THRESHOLD_JPY:
        return "below_size"
    equity = number(rec.get("equity"))
    if equity is None:
        return "equity_missing"
    if equity <= 0:
        return "non_positive_equity"
    ni = rec.get("net_income") or []
    if not ni or number(ni[0]) is None:
        return "net_income_missing"
    return ""


def is_financial(rec):
    return rec.get("industry") in FINANCIAL_INDUSTRIES


def to_snapshot(rec):
    """母集団に入ったレコードを pas.a_stage の入力にする。
    a_stage には米国向けの絞り込み（総資産 20 億ドル・米国の州）があるが、日本の母集団は exclusion_reason で
    絞り終えているので、その絞り込みを必ず通る値（assets・stprinc）を渡す。金融業は SIC 6000 で表す。"""
    return {"assets": pas.SIZE_THRESHOLD, "stprinc": "DE", "countryinc": "US", "age_months": 0.0,
            "sic": "6000" if is_financial(rec) else "",
            "equity": number(rec["equity"]), "ni": number(rec["net_income"][0]),
            "debt": number(rec.get("debt")), "hist": annual_history(rec)}


def screen(records, as_of):
    """戻り値: (全レコードの判定行（証券コード順）, 集計 dict)。"""
    keys = [r.get("edinet_code") for r in records]
    if any(not k for k in keys):
        raise ValueError("edinet_code が空のレコードがある")
    dup = sorted({k for k in keys if keys.count(k) > 1})
    if dup:
        raise ValueError("edinet_code が重複している: %s" % ", ".join(dup[:10]))
    bad = sorted({str(r.get("schema")) for r in records if r.get("schema") != SCHEMA})
    if bad:
        raise ValueError("未対応の schema: %s" % ", ".join(bad))

    other = sorted({str(r.get("as_of")) for r in records if r.get("as_of") != as_of.isoformat()})
    if other:
        raise ValueError("レコードの生成時の基準日（%s）が --as-of %s と違う" % (", ".join(other[:5]), as_of))

    reasons = {r["edinet_code"]: exclusion_reason(r, as_of) for r in records}
    pop = {r["edinet_code"]: r for r in records if not reasons[r["edinet_code"]]}
    a_row, a_res = pas.a_stage({c: to_snapshot(r) for c, r in pop.items()})

    # C06: 欠けた年が赤字でも通りうるので不合格にする（中央値の集合は a_stage のまま）
    gaps = {c for c, r in pop.items() if has_gap(r)}
    problems = {c: period_problem(r) for c, r in pop.items()}
    for c in gaps | {c for c, p in problems.items() if p}:
        a_res[c]["c05_ok"] = a_res[c]["a_ok"] = False

    # C18: PER の中央値は、母集団のうち上場（コードリストで上場・証券コードあり）で PER が正の会社すべてで取る（A 段通過に限らない）
    per = {}
    for c, r in pop.items():
        v = number(r.get("per"))
        if is_listed(r) and v is not None and v > 0:
            per[c] = v
    per_med = statistics.median(per.values()) if per else None

    rows = []
    for r in records:
        c = r["edinet_code"]
        row = {k: "" for k in COMPANY_FIELDS}
        for k in ("sec_code", "name", "edinet_code", "doc_id", "period_end", "submitted", "industry",
                  "accounting_standard", "consolidated", "equity_basis", "total_assets", "equity", "debt", "debt_basis",
                  "per"):
            row[k] = "" if r.get(k) is None else r.get(k)
        row["financial"] = is_financial(r)
        row["excluded"] = reasons[c]
        row["passed"] = False
        if c in pop:
            res = a_res[c]
            hist = annual_history(r)
            equity, debt = number(r["equity"]), number(r.get("debt"))
            cv = pas.ni_cv(hist)
            per_ok = c in per and per[c] <= per_med
            unapplied = r.get("unapplied_amendment_ids") or []
            row.update({"roe": number(r["net_income"][0]) / equity,
                        "debt_to_equity": "" if debt is None or res["fin"] else debt / equity,
                        "ni_periods": len(hist), "loss_years": sum(1 for x in hist if x < 0),
                        "ni_cv": "" if cv is None else cv,
                        "c07_roe_ok": res["roe_ok"], "c17_debt_ok": "not_applied" if res["fin"] else res["debt_ok"],
                        "c06_consistent_ok": res["c05_ok"],   # a_stage の c05 は凍結時の番号（現 C06）
                        "c18_per_ok": per_ok, "ni_gap": c in gaps, "ni_period_problem": problems[c],
                        "unapplied_amendments": " ".join(unapplied),
                        "passed": res["a_ok"] and per_ok and not unapplied})
            # 負債が分からないだけで決まらない会社（ほかの条件はすべて満たす）は、不合格と区別する
            unknown = (not res["fin"] and debt is None and res["roe_ok"] and res["c05_ok"] and per_ok
                       and not unapplied)
            row["judgement"] = "pass" if row["passed"] else "undeterminable" if unknown else "fail"
        rows.append(row)
    rows.sort(key=lambda x: (x["sec_code"] == "", str(x["sec_code"]), x["edinet_code"]))

    quality, incomplete = check_quality(records, pop, a_res)
    if incomplete:
        for row in rows:
            row.update({k: "" for k in VERDICT_FIELDS})

    # IFRS の「その他の金融負債」を全部借入とみなすと中央値を超える通過社に印を付ける（中央値と合否は変えない）
    for row in rows:
        if row["passed"] is True and not row["financial"]:
            r = pop[row["edinet_code"]]
            other = number(r.get("other_financial_liabilities"))
            row["debt_check"] = (r.get("debt_basis") != "checked" and other is not None and
                                 (number(r["debt"]) + other) / number(r["equity"]) > a_row["debt_ratio_median"])

    summary = {
        "as_of": as_of.isoformat(),
        "n_records": len(records),
        "codelist_date": ", ".join(sorted({r["codelist_date"] for r in records if r.get("codelist_date")})) or None,
        "n_debt_check": None if incomplete else sum(1 for x in rows if x["debt_check"] is True),
        "n_excluded": {k: sum(1 for v in reasons.values() if v == k) for k in EXCLUSIONS},
        "extract_errors": _count(r.get("extract_error") for r in records if r.get("extract_error")),
        "complete": not incomplete,
        "incomplete_reasons": incomplete,
        "quality": quality,
        "n_population": len(pop),
        "n_financial": a_row["n_financial"],
        "n_industry_unknown": sum(1 for r in pop.values() if not r.get("industry")),
        "accounting_standards": _count(r.get("accounting_standard") or "unknown" for r in pop.values()),
        "equity_basis": _count(r.get("equity_basis") or "unknown" for r in pop.values()),
        "missing": {
            "debt_nonfinancial": a_row["n_debt_missing_fail"],
            "net_income_gap": len(gaps),
            "unapplied_amendment": sum(1 for r in pop.values() if r.get("unapplied_amendment_ids")),
            "net_income_under_3_periods": sum(1 for r in pop.values() if len(annual_history(r)) < pas.MIN_HIST),
            "history_irregular": sum(1 for p in problems.values() if p == "irregular"),
            "history_unverified": sum(1 for p in problems.values() if p == "unverified"),
            "not_listed": sum(1 for r in pop.values() if not is_listed(r)),
            "per_not_positive_or_missing": sum(1 for r in pop.values()
                                               if number(r.get("per")) is None or number(r.get("per")) <= 0),
            "no_sec_code": sum(1 for r in pop.values() if not r.get("sec_code")),
        },
        "thresholds": {"size_jpy": SIZE_THRESHOLD_JPY, "roe_quantile_min": 0.75,
                       "debt_to_equity_median": a_row["debt_ratio_median"] if a_row["debt_ratio_median"] != "" else None,
                       "ni_cv_median": a_row["cv_median"] if a_row["cv_median"] != "" else None,
                       "per_median": per_med},
        "n_pass": None if incomplete else {
            "c07_roe": a_row["n_roe_pass"], "c17_debt_nonfinancial": a_row["n_debt_pass"],
            "c06_consistent": sum(1 for x in a_res.values() if x["c05_ok"]),
            "a_stage": sum(1 for x in a_res.values() if x["a_ok"]),
            "c18_per": sum(1 for x in rows if x["c18_per_ok"] is True),
            "all": sum(1 for x in rows if x["passed"])},
        "undeterminable": None if incomplete else [{"sec_code": x["sec_code"], "name": x["name"]}
                                                   for x in rows if x["judgement"] == "undeterminable"],
        "per_basis": "有価証券報告書の「主要な経営指標等の推移」の値（決算期末の株価）。今日の株価ではない",
        "attribution": ATTRIBUTION,
        "disclaimer": DISCLAIMER,
    }
    return rows, summary


def check_quality(records, pop, a_res):
    """欠損率の内訳と、結果として使えない理由のリスト。"""
    readable = [r for r in records if not r.get("extract_error")]
    listed = [r for r in pop.values() if is_listed(r)]
    nonfin = [x for x in a_res.values() if not x["fin"]]
    counts = {
        "extract_error": (len(records) - len(readable), len(records)),
        "key_value_missing": (sum(1 for r in readable
                                  if number(r.get("total_assets")) is None or number(r.get("equity")) is None
                                  or not history({"net_income": (r.get("net_income") or [])[:1]})), len(readable)),
        "debt_missing_nonfinancial": (sum(1 for x in nonfin if x["debt_missing"]), len(nonfin)),
        "per_missing_listed": (sum(1 for r in listed
                                   if number(r.get("per")) is None or number(r.get("per")) <= 0), len(listed)),
        "history_unverified": (sum(1 for r in pop.values() if period_problem(r) == "unverified"), len(pop)),
    }
    quality = {k: {"n": n, "of": d, "rate": n / d if d else None, "limit": QUALITY_LIMITS[k]}
               for k, (n, d) in counts.items()}
    reasons = [k for k, q in quality.items() if q["rate"] is not None and q["rate"] > q["limit"]]
    if any(r.get("extract_error") == "csv_not_downloaded" for r in records):
        reasons.append("csv_not_downloaded")
    if not pop:
        reasons.append("empty_population")
    elif not listed:
        reasons.append("no_listed_company")
    return quality, reasons


def _count(values):
    out = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items()))


def load_records(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def remove_passed(out_dir):
    try:
        os.remove(os.path.join(out_dir, "passed.csv"))
    except FileNotFoundError:
        pass


def write_outputs(rows, summary, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    outputs = [("companies.csv", rows)]
    if summary["complete"]:
        outputs.append(("passed.csv", [r for r in rows if r["passed"]]))
    else:
        remove_passed(out_dir)
    for name, subset in outputs:
        with open(os.path.join(out_dir, name), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COMPANY_FIELDS, lineterminator="\n")
            w.writeheader()
            w.writerows(subset)
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
        f.write("\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="日本株の 4 条件の判定（Issue #47）")
    ap.add_argument("--records", required=True, help="正規化レコード（JSON Lines）")
    ap.add_argument("--as-of", required=True, type=date.fromisoformat, help="判定の基準日 YYYY-MM-DD")
    ap.add_argument("--out", help="出力先ディレクトリ（既定 .cache/japan/<基準日>/）")
    a = ap.parse_args(argv)
    out = a.out or os.path.join(DEFAULT_OUT_ROOT, a.as_of.isoformat())
    try:
        # 先に消す。途中で失敗しても、前の実行の結果が今回の結果に見えない
        remove_passed(out)
        rows, summary = screen(load_records(a.records), a.as_of)
        write_outputs(rows, summary, out)
    except (OSError, ValueError) as e:
        print("判定できません: %s" % e, file=sys.stderr)
        return 1
    if not summary["complete"]:
        print("データが足りないので結果を出しません（%s）。内訳は %s/summary.json"
              % (", ".join(summary["incomplete_reasons"]), out), file=sys.stderr)
        return 2
    print("母集団 %d 社 / 4 条件すべて通過 %d 社 -> %s" % (summary["n_population"], summary["n_pass"]["all"], out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
