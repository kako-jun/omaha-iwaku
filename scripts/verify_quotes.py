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
  3. 最小長: 断片（'...' で区切った各断片。省略がなければ引用全体）は英数字（str.isalnum）を
     MIN_ALNUM 文字以上含むこと。短い断片は本文のどこかに偶然ヒットし、無関係な文を縫い合わせられる
     ため。満たさなければ fragment_too_short（省略を含まない引用全体なら quote_too_short）
  4. source_url の年（URL から取れる形式のみ）が year 列と一致すること（url_year_mismatch）。
     .cache/letters/sources.json があれば、source_url が実際に取得した URL と一致すること
     （url_not_in_sources）。sources.json が無い環境では後者を skip（理由を出力）
  5. 通らない行を列挙して終了コード 1

台帳の整合: 基準ごとの引用は1件以上（--min-quotes）。category・featured の値、
quotes.csv と同じ場所にある dropped_quotes.csv（落とした言葉。本文一致も同じ規則で検査）と
criteria_proposals.csv（通読の候補がどの基準に入ったか）があれば、それも検査する

使い方: uv run python3 scripts/verify_quotes.py [--quotes data/quotes.csv] [--criteria data/criteria.csv]
                                                  [--cache .cache/letters] [--min-quotes 1]
"""
import argparse
import csv
import json
import re
import sys
import unicodedata
from pathlib import Path

_QUOTE_MAP = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})
_DASHES = "‐‑‒–—―−"
_ELLIPSIS = re.compile(r"\.\.\.|…")
_URL_YEAR = re.compile(r"/letters/(\d{4})")

# 断片（省略なしの引用は全体）に必要な英数字の最小数。docs/criteria.md「引用の検証」と合わせる
MIN_ALNUM = 20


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

    先頭・末尾の省略記号の外側にできる空断片は捨てる（先頭と末尾は、それぞれ空のときだけ1つ）。
    途中の空断片は空文字のまま残す（例: 'a ... ... b' は ['a', '', 'b']）。
    '...' だけの引用は断片が全部捨てられて [] になる（'...' は先頭かつ末尾の省略のため）。
    """
    parts = _ELLIPSIS.split(quote)
    frags = [normalize_text(p) for p in parts]
    if len(frags) > 1:  # 先頭・末尾の省略は許容
        if frags[0] == "":
            frags = frags[1:]
        if frags and frags[-1] == "":
            frags = frags[:-1]
    return frags


def alnum_len(s: str) -> int:
    """英数字（str.isalnum が真の文字）の数（純粋関数）。"""
    return sum(1 for ch in s if ch.isalnum())


def short_fragment_reason(quote: str, min_alnum: int = MIN_ALNUM) -> str | None:
    """断片が短すぎれば理由コードを返し、問題なければ None（純粋関数）。

    省略を含まない引用は引用全体を断片とみなし、quote_too_short。省略を含む引用で
    いずれかの断片が短ければ fragment_too_short。空の断片も短い断片として扱う。
    """
    frags = split_fragments(quote)
    if not frags:
        return "fragment_too_short"
    short = any(alnum_len(f) < min_alnum for f in frags)
    if not short:
        return None
    return "fragment_too_short" if _ELLIPSIS.search(quote) else "quote_too_short"


def url_year(url: str) -> int | None:
    """source_url の '/letters/{4桁}' から年を取る。取れない形式は None（純粋関数）。"""
    m = _URL_YEAR.search(url or "")
    return int(m.group(1)) if m else None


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


def verify(
    rows: list[dict],
    letters: dict[int, str],
    sources: dict[str, str] | None = None,
    min_alnum: int = MIN_ALNUM,
    id_key: str = "criterion_id",
) -> list[tuple[int, str, str]]:
    """各引用行を検査し、(行番号(ヘッダ=1)、理由コード、詳細) のリストを返す（純粋関数）。

    理由コード: bad_year / letter_missing / empty_quote / fragment_too_short / quote_too_short /
    not_found / url_year_mismatch / url_not_in_sources
    sources は {年(文字列): 取得 URL}。None なら sources.json の照合を行わない（skip）。
    id_key は詳細表示に使う ID 列名（基準の台帳は criterion_id、失敗の台帳は mistake_id）。
    """
    problems = []
    for n, r in enumerate(rows, start=2):
        q = (r.get("quote") or "").strip()
        try:
            year = int(r.get("year") or "")
        except ValueError:
            problems.append((n, "bad_year", f"year={r.get('year')!r}"))
            continue
        url = (r.get("source_url") or "").strip()
        uy = url_year(url)
        if uy is not None and uy != year:
            problems.append((n, "url_year_mismatch", f"year={year} url={url}"))
        if sources is not None and url and url != sources.get(str(year)):
            problems.append((n, "url_not_in_sources", f"{year}: {url}"))
        if year not in letters:
            problems.append((n, "letter_missing", f"{year} の本文が .cache にない"))
        elif not q:
            problems.append((n, "empty_quote", f"{r.get(id_key)} {year}"))
        elif (why := short_fragment_reason(q, min_alnum)):
            problems.append((n, why, f"{r.get(id_key)} {year}: {q[:80]}"))
        elif not quote_in_text(q, letters[year]):
            problems.append((n, "not_found", f"{r.get(id_key)} {year}: {q[:80]}"))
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


CATEGORIES = ("selection", "stance")  # 銘柄選びの基準 / 経営・投資姿勢
MAX_FEATURED = 2  # サイトに出す代表引用の上限（基準ごと）


def check_columns(criteria: list[dict], quotes: list[dict]) -> list[str]:
    """category と featured の値を検査する（列が無い行は対象外。純粋関数）。"""
    problems = []
    for c in criteria:
        if "category" in c and c["category"] not in CATEGORIES:
            problems.append(f"{c['id']}: category が不正 {c['category']!r}")
    count = {}
    for n, q in enumerate(quotes, start=2):
        v = q.get("featured") or ""
        if v not in ("", "1"):
            problems.append(f"quotes.csv {n} 行: featured は空か 1（{v!r}）")
        if v == "1":
            count[q.get("criterion_id")] = count.get(q.get("criterion_id"), 0) + 1
    for cid, k in count.items():
        if k > MAX_FEATURED:
            problems.append(f"{cid}: featured が {k} 件（上限 {MAX_FEATURED}）")
    return problems


def check_dropped(criteria: list[dict], quotes: list[dict], dropped: list[dict]) -> list[str]:
    """落とした言葉の台帳の整合（理由がある、採用側と同じ文が無い。純粋関数）。"""
    problems = []
    ids = {c["id"] for c in criteria}
    adopted = {(q.get("year"), normalize_text(q.get("quote") or "")) for q in quotes}
    for n, d in enumerate(dropped, start=2):
        if not (d.get("reason_code") or "").strip() or not (d.get("reason_ja") or "").strip():
            problems.append(f"dropped_quotes.csv {n} 行: 理由が空")
        if not (d.get("source_url") or "").strip():
            problems.append(f"dropped_quotes.csv {n} 行: source_url が空")
        if (d.get("covered_by") or "") and d["covered_by"] not in ids:
            problems.append(f"dropped_quotes.csv {n} 行: 未定義の covered_by {d['covered_by']!r}")
        if (d.get("year"), normalize_text(d.get("quote") or "")) in adopted:
            problems.append(f"dropped_quotes.csv {n} 行: 同じ引用が quotes.csv に採用されている")
    return problems


def check_proposals(criteria: list[dict], proposals: list[dict]) -> list[str]:
    """通読の候補の台帳の整合（行き先の基準があるか、不採用なら理由があるか。純粋関数）。"""
    problems = []
    ids = {c["id"] for c in criteria}
    for n, p in enumerate(proposals, start=2):
        targets = [t for t in (p.get("criterion_id") or "").split(";") if t]
        for t in targets:
            if t not in ids:
                problems.append(f"criteria_proposals.csv {n} 行: 未定義の criterion_id {t!r}")
        if not targets and not (p.get("note") or "").strip():
            problems.append(f"criteria_proposals.csv {n} 行: 不採用の理由が空")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quotes", type=Path, default=Path("data/quotes.csv"))
    ap.add_argument("--criteria", type=Path, default=Path("data/criteria.csv"))
    ap.add_argument("--cache", type=Path, default=Path(".cache/letters"))
    ap.add_argument("--min-quotes", type=int, default=1)
    args = ap.parse_args(argv)

    letters = load_letters(args.cache)
    quotes = read_csv(args.quotes)
    criteria = read_csv(args.criteria)
    sources_path = args.cache / "sources.json"
    sources = None
    if sources_path.is_file():
        sources = json.loads(sources_path.read_text(encoding="utf-8"))
    else:
        print(f"SKIP source_url と sources.json の照合: {sources_path} が無い（fetch_letters.py 未実行の環境）")
    problems = verify(quotes, letters, sources)
    ledger = check_ledger(criteria, quotes, args.min_quotes) + check_columns(criteria, quotes)
    dropped_path = args.quotes.parent / "dropped_quotes.csv"
    dropped = read_csv(dropped_path) if dropped_path.is_file() else []
    ledger += check_dropped(criteria, quotes, dropped)
    ledger += [f"dropped_quotes.csv {n} 行 [{code}] {detail}"
               for n, code, detail in verify(dropped, letters, sources, id_key="reason_code")]
    proposals_path = args.quotes.parent / "criteria_proposals.csv"
    if proposals_path.is_file():
        ledger += check_proposals(criteria, read_csv(proposals_path))

    if problems and not letters:
        print(f"NG 手紙の本文が {args.cache} に1件も無い。.cache が無い場合は scripts/fetch_letters.py を先に実行してください")
    for n, code, detail in problems:
        print(f"NG quotes.csv {n} 行 [{code}] {detail}")
    for msg in ledger:
        print(f"NG {msg}")
    years = sorted({int(q["year"]) for q in quotes if (q.get("year") or "").isdigit()})
    print(
        f"letters={len(letters)} criteria={len(criteria)} quotes={len(quotes)} dropped={len(dropped)} "
        f"years={years[0] if years else '-'}-{years[-1] if years else '-'} "
        f"failed={len(problems)} ledger_issues={len(ledger)}"
    )
    return 1 if (problems or ledger) else 0


if __name__ == "__main__":
    sys.exit(main())
