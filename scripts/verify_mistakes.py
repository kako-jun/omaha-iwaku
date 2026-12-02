"""data/mistake_quotes.csv の引用の検証と、失敗の台帳（data/mistakes.csv）の整合の検査（Issue #7）。

引用の検査規則（正規化・省略記号・最小長・出典 URL の整合）は scripts/verify_quotes.py と同じ
（docs/criteria.md の「引用の検証」）。ここでは verify_quotes.verify を ID 列 mistake_id で再利用する。

台帳の整合（check_mistakes_ledger）:
  - mistakes.csv の id が一意で、kind が「事例」または「原因」
  - mistake_quotes.csv の mistake_id が mistakes.csv に存在し、source_url が空でない
  - すべての失敗に引用が1件以上あり、year_first が引用の最も古い年と一致する
  - related_criterion_id（';' 区切り）が criteria.csv に存在する
  - cause_of（原因が説明する事例の id、';' 区切り）が、kind が「事例」の既存 id を指す。
    事例の cause_of は空

使い方: uv run python3 scripts/verify_mistakes.py [--mistakes data/mistakes.csv]
          [--quotes data/mistake_quotes.csv] [--criteria data/criteria.csv] [--cache .cache/letters]
"""
import argparse
import json
import sys
from pathlib import Path

import verify_quotes as vq

KINDS = ("事例", "原因")


def split_ids(s: str) -> list[str]:
    """';' 区切りの id 列を空要素なしのリストにする（純粋関数）。"""
    return [x.strip() for x in (s or "").split(";") if x.strip()]


def check_mistakes_ledger(mistakes: list[dict], quotes: list[dict], criteria: list[dict]) -> list[str]:
    """失敗の台帳の整合を検査し、問題の説明のリストを返す（純粋関数）。"""
    problems = []
    kinds: dict[str, str] = {}
    for n, m in enumerate(mistakes, start=2):
        mid = (m.get("id") or "").strip()
        if not mid:
            problems.append(f"mistakes.csv {n} 行: id が空")
            continue
        if mid in kinds:
            problems.append(f"mistakes.csv {n} 行: id {mid!r} が重複")
        kinds[mid] = m.get("kind") or ""
        if m.get("kind") not in KINDS:
            problems.append(f"mistakes.csv {n} 行: kind {m.get('kind')!r} は {'/'.join(KINDS)} のいずれか")
    crit_ids = {c["id"] for c in criteria}
    for n, m in enumerate(mistakes, start=2):
        for cid in split_ids(m.get("related_criterion_id")):
            if cid not in crit_ids:
                problems.append(f"mistakes.csv {n} 行: 未定義の related_criterion_id {cid!r}")
        targets = split_ids(m.get("cause_of"))
        if m.get("kind") == "事例" and targets:
            problems.append(f"mistakes.csv {n} 行: 事例に cause_of がある")
        for t in targets:
            if kinds.get(t) != "事例":
                problems.append(f"mistakes.csv {n} 行: cause_of {t!r} は存在する事例ではない")
    years: dict[str, list[int]] = {}
    for n, q in enumerate(quotes, start=2):
        mid = q.get("mistake_id")
        if mid not in kinds:
            problems.append(f"mistake_quotes.csv {n} 行: 未定義の mistake_id {mid!r}")
        if not (q.get("source_url") or "").strip():
            problems.append(f"mistake_quotes.csv {n} 行: source_url が空")
        if (q.get("year") or "").isdigit():
            years.setdefault(mid, []).append(int(q["year"]))
    for n, m in enumerate(mistakes, start=2):
        mid = m.get("id")
        if mid not in years:
            problems.append(f"{mid}: 引用が1件もない")
        elif str(min(years[mid])) != (m.get("year_first") or "").strip():
            problems.append(f"{mid}: year_first={m.get('year_first')!r} が引用の最古の年 {min(years[mid])} と違う")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mistakes", type=Path, default=Path("data/mistakes.csv"))
    ap.add_argument("--quotes", type=Path, default=Path("data/mistake_quotes.csv"))
    ap.add_argument("--criteria", type=Path, default=Path("data/criteria.csv"))
    ap.add_argument("--cache", type=Path, default=Path(".cache/letters"))
    args = ap.parse_args(argv)

    letters = vq.load_letters(args.cache)
    quotes = vq.read_csv(args.quotes)
    mistakes = vq.read_csv(args.mistakes)
    criteria = vq.read_csv(args.criteria)
    sources_path = args.cache / "sources.json"
    sources = None
    if sources_path.is_file():
        sources = json.loads(sources_path.read_text(encoding="utf-8"))
    else:
        print(f"SKIP source_url と sources.json の照合: {sources_path} が無い（fetch_letters.py 未実行の環境）")
    problems = vq.verify(quotes, letters, sources, id_key="mistake_id")
    ledger = check_mistakes_ledger(mistakes, quotes, criteria)

    if problems and not letters:
        print(f"NG 手紙の本文が {args.cache} に1件も無い。.cache が無い場合は scripts/fetch_letters.py を先に実行してください")
    for n, code, detail in problems:
        print(f"NG mistake_quotes.csv {n} 行 [{code}] {detail}")
    for msg in ledger:
        print(f"NG {msg}")
    years = sorted({int(q["year"]) for q in quotes if (q.get("year") or "").isdigit()})
    cases = sum(1 for m in mistakes if m.get("kind") == "事例")
    causes = sum(1 for m in mistakes if m.get("kind") == "原因")
    print(
        f"letters={len(letters)} mistakes={len(mistakes)} (事例={cases} 原因={causes}) quotes={len(quotes)} "
        f"years={years[0] if years else '-'}-{years[-1] if years else '-'} "
        f"failed={len(problems)} ledger_issues={len(ledger)}"
    )
    return 1 if (problems or ledger) else 0


if __name__ == "__main__":
    sys.exit(main())
