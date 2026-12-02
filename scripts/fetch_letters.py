"""株主への手紙（1977-）を公式一覧から取得し、プレーンテキスト化して .cache/letters/ に置く。

- 1977-2003: HTML（{year}.html）  2004-: PDF（{year}ltr.pdf、pdftotext でテキスト化）
- 1998-2003 は案内ページ経由（HTML 版があればそれ、なければ PDF）。実際に取得した URL は
  .cache/letters/sources.json に残す。取得失敗の年は failures.json に理由を残す（推測で埋めない）
- .cache はコミットしない（全文再配布を避ける）
- curl で取得する（施設内プロキシ環境でも素で通るため）

使い方: uv run python3 scripts/fetch_letters.py [--first 1977] [--last 2024]
"""
import argparse
import html
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urljoin

BASE = "https://www.berkshirehathaway.com/letters/"
CACHE = Path(".cache/letters")
MIN_CHARS = 2000


def letter_url(year: int) -> str:
    """年から公式の手紙 URL を返す（純粋関数）。"""
    return f"{BASE}{year}.html" if year <= 2003 else f"{BASE}{year}ltr.pdf"


def html_to_text(raw: str) -> str:
    """HTML をプレーンテキストにする（純粋関数）。"""
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>", "\n", raw)
    raw = re.sub(r"(?s)<[^>]+>", "", raw)
    return html.unescape(raw)


def pick_target(landing_html: str, page_url: str) -> str | None:
    """案内ページ（"IMPORTANT NOTE"）から実体への URL を選ぶ（純粋関数）。

    HTML 版があればそれを、なければ PDF を返す。Adobe へのリンクは除く。見つからなければ None。
    """
    links = [h for h in re.findall(r'(?i)href="([^"]+)"', landing_html) if "adobe.com" not in h.lower()]
    for pred in (lambda h: h.lower().endswith((".html", ".htm")), lambda h: h.lower().endswith(".pdf")):
        for h in links:
            if pred(h):
                return urljoin(page_url, h)
    return None


def curl(url: str, dest: Path) -> None:
    subprocess.run(["curl", "-sS", "-f", "-L", "-m", "120", "-o", str(dest), url], check=True)


def extract(url: str, dest_base: Path) -> tuple[str, str]:
    """URL を取得して生ファイルを残し、(本文, 生HTML or 空) を返す。"""
    if url.lower().endswith(".pdf"):
        raw_path = dest_base.with_suffix(".pdf")
        curl(url, raw_path)
        # -layout は必須。付けないと 2014 年の買収基準の "(2)" "(3)" の番号が本文から分離し、
        # verify_quotes.py で C05/C06 の引用が一致しなくなる（列・行の並びを保つ必要がある）
        out = subprocess.run(["pdftotext", "-layout", str(raw_path), "-"], check=True, capture_output=True)
        return out.stdout.decode("utf-8", errors="replace"), ""
    raw_path = dest_base.with_suffix(".html")
    curl(url, raw_path)
    raw = raw_path.read_bytes().decode("cp1252", errors="replace")
    return html_to_text(raw), raw


def fetch_year(year: int, cache: Path) -> tuple[str, str]:
    """(本文, 実際に取得した URL) を返す。"""
    url = letter_url(year)
    text, raw = extract(url, cache / f"{year}.raw")
    if len(text.strip()) < MIN_CHARS and raw:  # 案内ページだった場合は実体へ辿る
        target = pick_target(raw, url)
        if target is None:
            raise RuntimeError("案内ページに実体へのリンクが見つからない")
        url = target
        text, _ = extract(url, cache / f"{year}.body")
    if len(text.strip()) < MIN_CHARS:
        raise RuntimeError(f"本文が短すぎる（{len(text.strip())} 文字）")
    return text, url


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--first", type=int, default=1977)
    ap.add_argument("--last", type=int, default=2024)
    ap.add_argument("--cache", type=Path, default=CACHE)
    args = ap.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    failures, sources = {}, {}
    for year in range(args.first, args.last + 1):
        try:
            text, url = fetch_year(year, args.cache)
            (args.cache / f"{year}.txt").write_text(text, encoding="utf-8")
            sources[year] = url
            print(f"{year}: ok {len(text)} chars  {url}")
        except Exception as e:  # 取得失敗は推測で埋めず記録する
            failures[year] = {"url": letter_url(year), "reason": str(e)}
            print(f"{year}: FAILED {e}", file=sys.stderr)
    (args.cache / "sources.json").write_text(json.dumps(sources, indent=2), encoding="utf-8")
    (args.cache / "failures.json").write_text(json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
