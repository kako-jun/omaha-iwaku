"""日本の該当銘柄のうち、紙面に載せる分だけを data/ に書き出す（Issue #73）。

入力は japan_screen.py の出力（passed.csv・summary.json）と、edinet_fetch.py の正規化レコード。
判定はしない。通過した会社の全件を、証券コード順に写すだけである。

使い方:
  uv run python3 scripts/build_picks_japan.py --screen DIR --records records-YYYY-MM-DD.jsonl
"""
import argparse
import csv
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

COLUMNS = ("sec_code", "name", "edinet_code", "doc_id", "industry", "financial", "accounting_standard",
           "period_end", "roe", "debt_to_equity", "debt_basis", "ni_periods", "loss_years", "ni_cv", "per", "judgement")
HISTORY_COLUMNS = ("sec_code", "period_end_month", "net_income_jpy")


def period_months(period_end, n):
    """当期から過去へ n 期ぶんの決算月（YYYY-MM）。通期であることは判定側が確かめている。"""
    year, month = int(period_end[:4]), period_end[5:7]
    return [f"{year - i}-{month}" for i in range(n)]


def build(screen_dir, records_path, out_dir):
    with open(os.path.join(screen_dir, "summary.json"), encoding="utf-8") as f:
        summary = json.load(f)
    if not summary["complete"]:
        raise ValueError("判定が完了していない: " + ", ".join(summary["incomplete_reasons"]))
    with open(os.path.join(screen_dir, "passed.csv"), newline="", encoding="utf-8") as f:
        passed = sorted(csv.DictReader(f), key=lambda r: r["sec_code"])
    if len(passed) != summary["n_pass"]["all"]:
        raise ValueError("passed.csv の社数が summary.json と合わない")
    if any(r["judgement"] != "pass" for r in passed):
        raise ValueError("passed.csv に該当でない会社がある")
    wanted = {r["doc_id"] for r in passed}
    records = {}
    with open(records_path, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r.get("doc_id") in wanted:
                records[r["doc_id"]] = r

    history = []
    for row in passed:
        record = records[row["doc_id"]]
        if (record["as_of"], record["period_end"]) != (summary["as_of"], row["period_end"]):
            raise ValueError(f"レコードの基準日か決算期が判定と合わない: {row['sec_code']}")
        values = record["net_income"]
        for month, value in zip(period_months(row["period_end"], len(values)), values):
            if value is not None:
                history.append({"sec_code": row["sec_code"], "period_end_month": month,
                                "net_income_jpy": f"{value:.0f}"})

    def write(name, columns, rows):
        with open(os.path.join(out_dir, name), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, columns, extrasaction="ignore", lineterminator="\n")
            w.writeheader()
            w.writerows(rows)

    write("picks_japan.csv", COLUMNS, passed)
    write("picks_japan_history.csv", HISTORY_COLUMNS,
          sorted(history, key=lambda r: (r["sec_code"], r["period_end_month"])))
    meta = {"as_of": summary["as_of"], "n_population": summary["n_population"],
            "n_pass": len(passed), "thresholds": summary["thresholds"],
            "attribution": summary["attribution"]}
    with open(os.path.join(out_dir, "picks_japan.meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return len(passed)


def main(argv=None):
    ap = argparse.ArgumentParser(description="日本の該当銘柄を data/ に書き出す")
    ap.add_argument("--screen", required=True, help="japan_screen.py の出力先")
    ap.add_argument("--records", required=True, help="正規化レコード（jsonl）")
    ap.add_argument("--out", default=os.path.join(ROOT, "data"))
    args = ap.parse_args(argv)
    print(f"{build(args.screen, args.records, args.out)} 社 -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
