"""日本株の過去検証に使う書類一覧と CSV を取る（Issue #54。手法の正本は docs/japan-backtest.md）。

取得の間隔・再試行・キーの扱いは edinet_fetch.Client のまま。取得済みは取り直さないので、止めても続きから再開できる。

使い方（要ネットワーク・APIキー）:
  uv run python3 scripts/japan_backtest_fetch.py [--cache DIR] [--end YYYY-MM-DD]
順に、1) 10 年分の書類一覧 2) 各社の 2021 年 3 月期以前で最新の有価証券報告書
3) その総資産が線以上の会社（候補）の、選定に使う年と 5 年後の年の報告書と訂正。
"""
import argparse
import csv
import json
import os
import sys
from datetime import date

import edinet_fetch as ef

LIST_START = date(2016, 12, 12)      # 実行時点で書類一覧 API が返す最古の付近。以後は日ごとに古い日が消える
COVER_END = "2021-03-31"             # 選定に使う報告書の期末はこれ以前（最後の基準日 2021-03-31）
END_START = "2022-04-01"             # 5 年後の報告書の期末はこれ以後
CANDIDATE_ASSETS = 240_000_000_000   # 母集団の線 3,000 億円の 8 割。取得する会社を絞るだけで、判定には使わない


def is_report(e):
    return (e.get("ordinanceCode") == ef.ORDINANCE and e.get("docTypeCode") == ef.REPORT_TYPE
            and e.get("formCode") in ef.REPORT_FORMS and bool(e.get("edinetCode")))


def is_amendment(e):
    return (e.get("ordinanceCode") == ef.ORDINANCE and e.get("docTypeCode") == ef.AMEND_TYPE
            and e.get("formCode") in ef.AMEND_FORMS and bool(e.get("edinetCode")))


def usable(entries):
    """取下げられた書類と取下げの行を除く。"""
    dropped = {e.get("docID") for e in entries if e.get("withdrawalStatus") == "2"}
    dropped |= {e.get("parentDocID") for e in entries if e.get("withdrawalStatus") == "1"}
    return [e for e in entries if e.get("docID") not in dropped and e.get("withdrawalStatus") != "1"]


def cover_docs(entries):
    """会社ごとの、期末が COVER_END 以前で最新の有価証券報告書。"""
    best = {}
    for e in entries:
        if is_report(e) and e.get("csvFlag") == "1" and (e.get("periodEnd") or "9999") <= COVER_END:
            key = (e["periodEnd"], e.get("submitDateTime") or "", e["docID"])
            if e["edinetCode"] not in best or key > best[e["edinetCode"]]:
                best[e["edinetCode"]] = key
    return {code: key[2] for code, key in best.items()}


def max_assets(facts):
    """経営指標の 5 期の総資産の最大（連結・個別を問わない）。1 つも無ければ None。"""
    values = []
    for period in range(5):
        for consolidated in (True, False):
            v, _ = ef.first_value(facts, ef.TOTAL_ASSETS, ef.context(period, "Instant", consolidated))
            if v is not None:
                values.append(v)
    return max(values) if values else None


def candidates(cache, cover):
    out = []
    for code, doc_id in sorted(cover.items()):
        try:
            size = max_assets(ef.read_zip_facts(ef.csv_path(cache, doc_id)))
        except ef.ZIP_ERRORS + (csv.Error,):
            size = None
        if size is None or size >= CANDIDATE_ASSETS:   # 読めない会社は落とさない
            out.append(code)
    return out


def candidate_docs(entries, codes):
    """候補の会社の、選定に使う年（先）と 5 年後の年（後）の有価証券報告書と、すべての訂正。"""
    codes = set(codes)
    mine = [e for e in entries if e.get("edinetCode") in codes and e.get("csvFlag") == "1"]
    early = [e for e in mine if is_report(e) and (e.get("periodEnd") or "9999") <= COVER_END]
    late = [e for e in mine if is_report(e) and (e.get("periodEnd") or "") >= END_START]
    amends = [e for e in mine if is_amendment(e)]
    return [e["docID"] for e in early + amends + late]


def download(client, cache, doc_ids, label):
    todo = [d for d in dict.fromkeys(doc_ids) if not os.path.exists(ef.csv_path(cache, d))]
    print("%s: %d 件（取得済みを除く %d 件）" % (label, len(doc_ids), len(todo)), flush=True)
    failed, streak = [], 0
    for i, doc_id in enumerate(todo, 1):
        try:
            ef.write_atomic(ef.csv_path(cache, doc_id), client.document_csv(doc_id))
            streak = 0
        except ef.EdinetAuthError:
            raise
        except ef.EdinetError as e:
            print(e, flush=True)
            failed.append(doc_id)
            streak += 1
            if streak >= 10:
                raise ef.EdinetError("取得の失敗が 10 件続いたので止めます。") from None
        if i % 200 == 0:
            print(label, i, "/", len(todo), flush=True)
    return failed


def all_entries(cache, end):
    entries = []
    for day in ef.days_between(LIST_START, end):
        entries += ef.read_list(ef.list_path(cache, day)) or []
    return entries


def main(argv=None):
    ap = argparse.ArgumentParser(description="日本株の過去検証の取得（Issue #54）")
    ap.add_argument("--cache", default=os.path.join(ef.ROOT, ".cache", "japan-backtest"))
    ap.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 8), help="書類一覧の最後の日")
    ap.add_argument("--docs", nargs="+", help="書類管理番号を指定してその CSV だけを取る（上場廃止の計算で足りない書類用）")
    a = ap.parse_args(argv)
    client = ef.Client(ef.load_key())
    if a.docs:
        return 1 if download(client, a.cache, a.docs, "docs") else 0
    for day in ef.days_between(LIST_START, a.end):
        if ef.read_list(ef.list_path(a.cache, day)) is None:
            rows = client.document_list(day)
            ef.write_atomic(ef.list_path(a.cache, day), json.dumps(rows, ensure_ascii=False).encode("utf-8"))
            if day.day == 1:
                print("list", day, flush=True)
    if not os.path.exists(os.path.join(a.cache, "Edinetcode.zip")):
        ef.update_codelist(client, a.cache)
    entries = usable(all_entries(a.cache, a.end))
    cover = cover_docs(entries)
    failed = download(client, a.cache, list(cover.values()), "cover")
    codes = candidates(a.cache, cover)
    ef.write_atomic(os.path.join(a.cache, "candidates.json"), json.dumps(codes).encode("utf-8"))
    print("候補 %d 社 / %d 社" % (len(codes), len(cover)), flush=True)
    failed += download(client, a.cache, candidate_docs(entries, codes), "candidates")
    ef.write_atomic(os.path.join(a.cache, "failed.json"), json.dumps(failed).encode("utf-8"))
    print("完了。取得できなかった書類 %d 件" % len(failed), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
