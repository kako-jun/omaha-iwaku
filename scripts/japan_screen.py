"""日本株の正規化レコードに、事前登録（docs/simulation-preregistration.md §4）の 4 条件を当てる（Issue #47）。

条件の番号は現在の台帳（data/criteria.csv）で C07（ROE）・C17（負債比率）・C06（一貫した収益力）・C18（PER の近似）。
A 段（C07・C17・C06）の判定は凍結済みの scripts/prereg_a_stage.py の a_stage をそのまま呼ぶ。閾値は日本向けに調整しない。
レコードの形式・事前登録との違い・限界の正本は docs/japan-screen.md。ネットワークは使わない。

使い方:
  uv run python3 scripts/japan_screen.py --records .cache/edinet/records-YYYY-MM-DD.jsonl --as-of YYYY-MM-DD [--out DIR]
通過した会社は全件を証券コード順に出す（順位付け・手による取捨はしない）。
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
SIZE_THRESHOLD_JPY = 300_000_000_000   # 総資産 3,000 億円（事前登録の 20 億ドルに対応させた線）
# 事前登録 §4.4 の SIC 6000〜6499（銀行・信用・証券・保険）に対応させた EDINET の提出者業種
FINANCIAL_INDUSTRIES = {"銀行業", "証券、商品先物取引業", "保険業", "その他金融業"}

ATTRIBUTION = ("出典：EDINET閲覧（提出）サイト（https://disclosure2.edinet-fsa.go.jp/）、"
               "PDL1.0（https://www.digital.go.jp/resources/open_data/public_data_license_v1.0）。"
               "有価証券報告書の値をもとに omaha-iwaku が抽出・計算して作成（国が作成した未加工の情報ではありません）。")
DISCLAIMER = "情報提供・教育目的の分析であり、投資助言ではありません。個別銘柄の売買を勧めるものではありません。"

# 母集団から除く理由（上から順に最初に当たったもの 1 つに数える）
EXCLUSIONS = ["extract_error", "period_end_missing", "filed_after_as_of", "period_after_as_of", "stale_period",
              "total_assets_missing", "below_size", "equity_missing", "non_positive_equity", "net_income_missing"]

COMPANY_FIELDS = ["sec_code", "name", "edinet_code", "doc_id", "period_end", "submitted", "industry", "financial",
                  "accounting_standard", "consolidated", "excluded", "total_assets", "equity", "equity_basis",
                  "roe", "debt", "debt_to_equity", "ni_periods", "loss_years", "ni_cv", "per",
                  "c07_roe_ok", "c17_debt_ok", "c06_consistent_ok", "c18_per_ok", "passed"]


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


def exclusion_reason(rec, as_of):
    if rec.get("extract_error"):
        return "extract_error"
    end = parse_day(rec.get("period_end"))
    if end is None:
        return "period_end_missing"
    filed = parse_day(rec.get("submitted"))
    if filed is not None and filed > as_of:
        return "filed_after_as_of"
    if end > as_of:
        return "period_after_as_of"
    if end < pas.add_months(as_of, -pas.MAX_AGE_MONTHS):
        return "stale_period"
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
            "debt": number(rec.get("debt")), "hist": history(rec)}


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

    reasons = {r["edinet_code"]: exclusion_reason(r, as_of) for r in records}
    pop = {r["edinet_code"]: r for r in records if not reasons[r["edinet_code"]]}
    a_row, a_res = pas.a_stage({c: to_snapshot(r) for c, r in pop.items()})

    # C18: PER の中央値は、母集団のうち上場（証券コードあり）で PER が正の会社すべてで取る（A 段通過に限らない）
    per = {}
    for c, r in pop.items():
        v = number(r.get("per"))
        if r.get("sec_code") and v is not None and v > 0:
            per[c] = v
    per_med = statistics.median(per.values()) if per else None

    rows = []
    for r in records:
        c = r["edinet_code"]
        row = {k: "" for k in COMPANY_FIELDS}
        for k in ("sec_code", "name", "edinet_code", "doc_id", "period_end", "submitted", "industry",
                  "accounting_standard", "consolidated", "equity_basis", "total_assets", "equity", "debt", "per"):
            row[k] = "" if r.get(k) is None else r.get(k)
        row["financial"] = is_financial(r)
        row["excluded"] = reasons[c]
        row["passed"] = False
        if c in pop:
            res = a_res[c]
            hist = history(r)
            equity, debt = number(r["equity"]), number(r.get("debt"))
            cv = pas.ni_cv(hist)
            per_ok = c in per and per[c] <= per_med
            row.update({"roe": number(r["net_income"][0]) / equity,
                        "debt_to_equity": "" if debt is None or res["fin"] else debt / equity,
                        "ni_periods": len(hist), "loss_years": sum(1 for x in hist if x < 0),
                        "ni_cv": "" if cv is None else cv,
                        "c07_roe_ok": res["roe_ok"], "c17_debt_ok": "not_applied" if res["fin"] else res["debt_ok"],
                        "c06_consistent_ok": res["c05_ok"],   # a_stage の c05 は凍結時の番号（現 C06）
                        "c18_per_ok": per_ok, "passed": res["a_ok"] and per_ok})
        rows.append(row)
    rows.sort(key=lambda x: (x["sec_code"] == "", str(x["sec_code"]), x["edinet_code"]))

    summary = {
        "as_of": as_of.isoformat(),
        "n_records": len(records),
        "n_excluded": {k: sum(1 for v in reasons.values() if v == k) for k in EXCLUSIONS},
        "extract_errors": _count(r.get("extract_error") for r in records if r.get("extract_error")),
        "complete": not any(r.get("extract_error") == "csv_not_downloaded" for r in records),
        "n_population": len(pop),
        "n_financial": a_row["n_financial"],
        "n_industry_unknown": sum(1 for r in pop.values() if not r.get("industry")),
        "accounting_standards": _count(r.get("accounting_standard") or "unknown" for r in pop.values()),
        "equity_basis": _count(r.get("equity_basis") or "unknown" for r in pop.values()),
        "missing": {
            "debt_nonfinancial": a_row["n_debt_missing_fail"],
            "net_income_under_3_periods": sum(1 for r in pop.values() if len(history(r)) < pas.MIN_HIST),
            "per_not_positive_or_missing": sum(1 for r in pop.values()
                                               if number(r.get("per")) is None or number(r.get("per")) <= 0),
            "no_sec_code": sum(1 for r in pop.values() if not r.get("sec_code")),
        },
        "thresholds": {"size_jpy": SIZE_THRESHOLD_JPY, "roe_quantile_min": 0.75,
                       "debt_to_equity_median": a_row["debt_ratio_median"] if a_row["debt_ratio_median"] != "" else None,
                       "ni_cv_median": a_row["cv_median"] if a_row["cv_median"] != "" else None,
                       "per_median": per_med},
        "n_pass": {"c07_roe": a_row["n_roe_pass"], "c17_debt_nonfinancial": a_row["n_debt_pass"],
                   "c06_consistent": a_row["n_c05_pass"], "a_stage": a_row["n_a_pass"],
                   "c18_per": sum(1 for x in rows if x["c18_per_ok"] is True),
                   "all": sum(1 for x in rows if x["passed"])},
        "per_basis": "有価証券報告書の「主要な経営指標等の推移」の値（決算期末の株価）。今日の株価ではない",
        "attribution": ATTRIBUTION,
        "disclaimer": DISCLAIMER,
    }
    return rows, summary


def _count(values):
    out = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items()))


def load_records(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_outputs(rows, summary, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    for name, subset in (("companies.csv", rows), ("passed.csv", [r for r in rows if r["passed"]])):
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
    rows, summary = screen(load_records(a.records), a.as_of)
    out = a.out or os.path.join(DEFAULT_OUT_ROOT, a.as_of.isoformat())
    write_outputs(rows, summary, out)
    print("母集団 %d 社 / 4 条件すべて通過 %d 社 -> %s" % (summary["n_population"], summary["n_pass"]["all"], out))
    if not summary["complete"]:
        print("警告: CSV 未取得の会社がある。中央値と分位は母集団が欠けた状態の値で、結果として使えない",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
