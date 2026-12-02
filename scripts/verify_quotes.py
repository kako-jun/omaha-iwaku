"""data/quotes.csv の引用が、手紙の本文（.cache/letters/{year}.txt）にそのまま含まれるかを検査する。

規則（正規化・省略記号の扱い。正本は docs/criteria.md の「引用の検証」）:
  1. 正規化: 本文・引用の両方に同じ処理をかける
     - Unicode NFKC
     - 引用符 ‘ ’ → '、“ ” → "
     - 各種ダッシュ・ハイフン（‐ ‑ ‒ – — ― −）→ '-'、soft hyphen は除去
     - '-' の連続は1つに、'-' の前後の空白は除去（行末ハイフネーション・" - " の揺れを吸収）
     - 連続する空白（改行含む）は1つの半角スペース、前後は strip
     - 大文字小文字は区別する
  2. 省略: 引用中の '...' または '…' は省略を表す。省略で区切った各断片を正規化し、本文中に
     この順に（前の断片より後ろに）出現することを検査する。空の断片は不可
  3. 通らない行を列挙して終了コード 1

使い方: uv run python3 scripts/verify_quotes.py [--quotes data/quotes.csv] [--criteria data/criteria.csv]
                                                  [--cache .cache/letters] [--min-quotes 3]
"""
import argparse
import csv
import re
import sys
import unicodedata
from pathlib import Path

_QUOTE_MAP = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})
_DASHES = "‐‑‒–—―−"
_ELLIPSIS = re.compile(r"\.\.\.|…")


def normalize_text(s: str) -> str:
    """検査用の正規化（純粋関数。規則は上記）。"""
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("­", "")
    s = s.translate(_QUOTE_MAP)
    for d in _DASHES:
        s = s.replace(d, "-")
    s = re.sub(r"\s*-[-\s]*", "-", s)  # 連続ハイフンと前後の空白を畳む
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def split_fragments(quote: str) -> list[str]:
    """引用を省略記号で区切り、正規化した断片のリストを返す（純粋関数）。

    空の断片（'...' だけ・先頭/末尾以外の連続省略など）が含まれる場合は空文字を含めて返す。
    先頭・末尾の省略記号は許し、その外側の空断片は捨てる。
    """
    parts = _ELLIPSIS.split(quote)
    frags = [normalize_text(p) for p in parts]
    if len(frags) > 1:  # 先頭・末尾の省略は許容
        if frags[0] == "":
            frags = frags[1:]
        if frags and frags[-1] == "":
            frags = frags[:-1]
    return frags


def quote_in_text(quote: str, normalized_text: str) -> bool:
    """引用の各断片が、正規化済み本文に順に出現するか（純粋関数）。"""
    frags = split_fragments(quote)
    if not frags or any(f == "" for f in frags):
        return False
    pos = 0
    for f in frags:
        i = normalized_text.find(f, pos)
        if i < 0:
            return False
        pos = i + len(f)
    return True


def load_letters(cache_dir: Path) -> dict[int, str]:
    """cache_dir の {year}.txt を読み、正規化して年→本文の辞書にする。"""
    out = {}
    for p in sorted(Path(cache_dir).glob("[0-9][0-9][0-9][0-9].txt")):
        out[int(p.stem)] = normalize_text(p.read_text(encoding="utf-8"))
    return out


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def verify(rows: list[dict], letters: dict[int, str]) -> list[tuple[int, str, str]]:
    """各引用行を検査し、(行番号(ヘッダ=1)、理由コード、詳細) のリストを返す（純粋関数）。

    理由コード: bad_year / letter_missing / empty_quote / not_found
    """
    problems = []
    for n, r in enumerate(rows, start=2):
        q = (r.get("quote") or "").strip()
        try:
            year = int(r.get("year") or "")
        except ValueError:
            problems.append((n, "bad_year", f"year={r.get('year')!r}"))
            continue
        if year not in letters:
            problems.append((n, "letter_missing", f"{year} の本文が .cache にない"))
        elif not q:
            problems.append((n, "empty_quote", f"{r.get('criterion_id')} {year}"))
        elif not quote_in_text(q, letters[year]):
            problems.append((n, "not_found", f"{r.get('criterion_id')} {year}: {q[:80]}"))
    return problems


def check_ledger(criteria: list[dict], quotes: list[dict], min_quotes: int) -> list[str]:
    """台帳の整合（基準 id の対応、基準ごとの引用数・年の異なり）を検査する（純粋関数）。"""
    problems = []
    ids = {c["id"] for c in criteria}
    for n, q in enumerate(quotes, start=2):
        if q.get("criterion_id") not in ids:
            problems.append(f"quotes.csv {n} 行: 未定義の criterion_id {q.get('criterion_id')!r}")
        if not (q.get("source_url") or "").strip():
            problems.append(f"quotes.csv {n} 行: source_url が空")
    for c in criteria:
        qs = [q for q in quotes if q.get("criterion_id") == c["id"]]
        years = {q.get("year") for q in qs}
        if len(qs) < min_quotes or len(years) < min_quotes:
            problems.append(f"{c['id']}: 引用 {len(qs)} 件・年 {len(years)} 種（各 {min_quotes} 以上が必要）")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quotes", type=Path, default=Path("data/quotes.csv"))
    ap.add_argument("--criteria", type=Path, default=Path("data/criteria.csv"))
    ap.add_argument("--cache", type=Path, default=Path(".cache/letters"))
    ap.add_argument("--min-quotes", type=int, default=3)
    args = ap.parse_args(argv)

    letters = load_letters(args.cache)
    quotes = read_csv(args.quotes)
    criteria = read_csv(args.criteria)
    problems = verify(quotes, letters)
    ledger = check_ledger(criteria, quotes, args.min_quotes)

    for n, code, detail in problems:
        print(f"NG quotes.csv {n} 行 [{code}] {detail}")
    for msg in ledger:
        print(f"NG {msg}")
    years = sorted({int(q["year"]) for q in quotes if (q.get("year") or "").isdigit()})
    print(
        f"letters={len(letters)} criteria={len(criteria)} quotes={len(quotes)} "
        f"years={years[0] if years else '-'}-{years[-1] if years else '-'} "
        f"failed={len(problems)} ledger_issues={len(ledger)}"
    )
    return 1 if (problems or ledger) else 0


if __name__ == "__main__":
    sys.exit(main())
