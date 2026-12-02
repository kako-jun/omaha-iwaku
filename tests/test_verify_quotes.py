"""scripts/verify_quotes.py のテスト。観点表（正常系 / 境界 / 異常系）。

normalize_text
  正常: 引用符 ‘’“” -> ' "、ダッシュ類（‐‑‒–—―−）と -- -> -、soft hyphen 除去、NFKC（全角英数）
  境界: 行末ハイフネーション "much-\\nsought"・" - "・"much - sought" がすべて同じ形、
        連続空白・改行・タブは半角1つ、前後 strip、空文字 -> 空文字
  異常: 大文字小文字は区別する（同一視しない）
split_fragments
  正常: "..." と "…" の両方で分割、断片は正規化済み
  境界: 先頭・末尾の省略は捨てる、省略なしは1断片、"..." だけ -> 断片なし（[]）。quote_in_text で偽
  異常: 省略が連続（"a ... ... b"）-> 空断片が残る
quote_in_text
  正常: そのまま含む、省略をまたぐ（順序どおり）、表記揺れ（引用符・ダッシュ）を吸収
  境界: 先頭・末尾省略 OK、同じ断片が2回必要な場合は本文に2回必要
  異常: 空引用 / "..." だけ / 連続省略は偽、断片の順序が逆は偽、
        重なり（後の断片が前の断片の範囲内にしか無い）は偽、大文字小文字違いは偽
load_letters / read_csv
  正常: {year}.txt だけを年->正規化本文にする（sources.json 等は無視）、空ディレクトリ -> 空辞書
verify
  正常: 通る引用 -> 問題なし
  異常: year が数値でない/空 -> bad_year、未取得の年 -> letter_missing、空引用 -> empty_quote、
        本文に無い -> not_found、行番号はヘッダを1として2始まり
check_ledger
  正常: 全基準が引用・年とも min 以上 -> 問題なし
  異常: 未定義の criterion_id、source_url が空（空白のみ含む）、引用数不足、
        引用数は足りるが年の種類が不足
  境界: min_quotes 丁度 -> OK、criteria が空、quotes が空（ヘッダのみ CSV）-> 全基準が不足
main
  正常: 全件通る -> 終了コード 0
  異常: 違反で 1（NG 行を出力）、キャッシュディレクトリが空 -> 1（letter_missing）、
        ヘッダのみ quotes -> 1（引用不足）
実データ（スモーク）
  data/*.csv が読め必須列があり、各引用の criterion_id が存在し引用が空でない（件数は固定しない）
  .cache/letters があるときだけ全件検証（なければ skip）
"""
import csv
from pathlib import Path

import pytest

import verify_quotes as vq

ROOT = Path(__file__).resolve().parent.parent


# ---------- normalize_text ----------
def test_normalize_quotes():
    assert vq.normalize_text("‘a’ “b”") == "'a' \"b\""


@pytest.mark.parametrize("d", list("‐‑‒–—―−") + ["--", "---"])
def test_normalize_dashes(d):
    assert vq.normalize_text(f"a{d}b") == "a-b"


def test_normalize_soft_hyphen_removed():
    assert vq.normalize_text("inter­est") == "interest"


def test_normalize_nfkc():
    assert vq.normalize_text("ＡＢＣ１") == "ABC1"


@pytest.mark.parametrize("s", ["much-\nsought", "much - sought", "much -\n  sought", "much—sought", "much-sought"])
def test_normalize_hyphenation_variants_equal(s):
    assert vq.normalize_text(s) == "much-sought"


def test_normalize_whitespace_collapse_and_strip():
    assert vq.normalize_text("  a \n\t b\n\n c  ") == "a b c"


def test_normalize_empty():
    assert vq.normalize_text("") == ""
    assert vq.normalize_text(" \n ") == ""


def test_normalize_case_sensitive():
    assert vq.normalize_text("Abc") != vq.normalize_text("abc")


# ---------- split_fragments ----------
def test_split_both_ellipsis_kinds():
    assert vq.split_fragments("a ... b … c") == ["a", "b", "c"]


def test_split_leading_trailing_dropped():
    assert vq.split_fragments("... a ...") == ["a"]
    assert vq.split_fragments("…a…") == ["a"]


def test_split_no_ellipsis_single():
    assert vq.split_fragments("  plain  text ") == ["plain text"]


def test_split_only_ellipsis_has_empty():
    assert vq.split_fragments("...") in ([], [""])  # 実装は [] を返す。どちらでも quote_in_text は偽


def test_split_consecutive_ellipsis_leaves_empty():
    assert "" in vq.split_fragments("a ... ... b")


# ---------- quote_in_text ----------
TEXT = vq.normalize_text("We like the “much-sought” moat. Price is what you pay; value is what you get. End.")


def test_quote_plain_and_variants():
    assert vq.quote_in_text("Price is what you pay", TEXT)
    assert vq.quote_in_text("the \"much - sought\" moat", TEXT)
    assert vq.quote_in_text("the ‘much’sought’", TEXT) is False  # 区切りが違えば偽


def test_quote_across_ellipsis_in_order():
    assert vq.quote_in_text("We like ... value is what you get", TEXT)
    assert vq.quote_in_text("We like … value is what you get", TEXT)


def test_quote_leading_trailing_ellipsis_ok():
    assert vq.quote_in_text("... Price is what you pay ...", TEXT)


@pytest.mark.parametrize("q", ["", "   ", "...", "…", "We like ... ... End.", "... ..."])
def test_quote_empty_or_empty_fragment_false(q):
    assert vq.quote_in_text(q, TEXT) is False


def test_quote_reverse_order_false():
    assert vq.quote_in_text("value is what you get ... We like", TEXT) is False


def test_quote_overlap_false():
    t = vq.normalize_text("abcdef xyz")
    assert vq.quote_in_text("abcdef ... cdef", t) is False  # cdef は abcdef の範囲内にしかない
    assert vq.quote_in_text("abc ... def", t) is True


def test_quote_repeated_fragment_needs_two_occurrences():
    assert vq.quote_in_text("foo ... foo", vq.normalize_text("foo bar")) is False
    assert vq.quote_in_text("foo ... foo", vq.normalize_text("foo bar foo")) is True


def test_quote_case_sensitive():
    assert vq.quote_in_text("price is what you pay", TEXT) is False


# ---------- helpers ----------
def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


QH = ["criterion_id", "year", "source_url", "quote", "note"]
CH = ["id", "name_en", "name_ja", "definition_ja", "kind", "metric_link", "note"]


def make_env(tmp_path, quotes, criteria=None, letters=None):
    cache = tmp_path / "cache"
    cache.mkdir()
    for y, t in (letters if letters is not None else {1990: "Alpha beta gamma.", 1991: "Delta epsilon.", 1992: "Zeta eta."}).items():
        (cache / f"{y}.txt").write_text(t, encoding="utf-8")
    c = write_csv(tmp_path / "c.csv", CH, criteria if criteria is not None else [["C01", "", "", "", "qualitative", "", ""]])
    q = write_csv(tmp_path / "q.csv", QH, quotes)
    return ["--quotes", str(q), "--criteria", str(c), "--cache", str(cache)]


GOOD = [
    ["C01", "1990", "http://x/1990", "Alpha beta", ""],
    ["C01", "1991", "http://x/1991", "Delta", ""],
    ["C01", "1992", "http://x/1992", "Zeta ... eta", ""],
]


# ---------- load_letters / read_csv ----------
def test_load_letters_only_year_txt(tmp_path):
    (tmp_path / "1990.txt").write_text("A  b\n", encoding="utf-8")
    (tmp_path / "sources.json").write_text("{}", encoding="utf-8")
    (tmp_path / "1990.raw.html").write_text("x", encoding="utf-8")
    (tmp_path / "abcd.txt").write_text("x", encoding="utf-8")
    assert vq.load_letters(tmp_path) == {1990: "A b"}


def test_load_letters_empty_dir(tmp_path):
    assert vq.load_letters(tmp_path) == {}


def test_read_csv_header_only(tmp_path):
    p = write_csv(tmp_path / "e.csv", QH, [])
    assert vq.read_csv(p) == []


# ---------- verify ----------
def row(year="1990", quote="Alpha"):
    return {"criterion_id": "C01", "year": year, "quote": quote}


L = {1990: vq.normalize_text("Alpha beta gamma.")}


def test_verify_ok():
    assert vq.verify([row()], L) == []


@pytest.mark.parametrize("y", ["abc", "", "199x", "19.9"])
def test_verify_bad_year(y):
    assert [p[1] for p in vq.verify([row(year=y)], L)] == ["bad_year"]


def test_verify_bad_year_missing_key():
    assert [p[1] for p in vq.verify([{"criterion_id": "C01", "quote": "a"}], L)] == ["bad_year"]


def test_verify_letter_missing():
    assert [p[1] for p in vq.verify([row(year="2000")], L)] == ["letter_missing"]


@pytest.mark.parametrize("q", ["", "   "])
def test_verify_empty_quote(q):
    assert [p[1] for p in vq.verify([row(quote=q)], L)] == ["empty_quote"]


def test_verify_not_found_and_line_numbers():
    ps = vq.verify([row(), row(quote="nope"), row(year="x")], L)
    assert [(p[0], p[1]) for p in ps] == [(3, "not_found"), (4, "bad_year")]


# ---------- check_ledger ----------
def crit(*ids):
    return [{"id": i} for i in ids]


def qs(cid, years, url="http://x"):
    return [{"criterion_id": cid, "year": y, "source_url": url} for y in years]


def test_ledger_ok():
    assert vq.check_ledger(crit("C01"), qs("C01", ["1990", "1991", "1992"]), 3) == []


def test_ledger_undefined_criterion():
    ps = vq.check_ledger(crit("C01"), qs("C01", ["1", "2", "3"]) + qs("C99", ["1"]), 3)
    assert len(ps) == 1 and "C99" in ps[0]


@pytest.mark.parametrize("url", ["", "   "])
def test_ledger_empty_source_url(url):
    ps = vq.check_ledger(crit("C01"), qs("C01", ["1", "2", "3"], url=url), 3)
    assert len(ps) == 3 and all("source_url" in p for p in ps)


def test_ledger_too_few_quotes():
    ps = vq.check_ledger(crit("C01"), qs("C01", ["1", "2"]), 3)
    assert len(ps) == 1 and "C01" in ps[0]


def test_ledger_enough_quotes_but_few_years():
    ps = vq.check_ledger(crit("C01"), qs("C01", ["1990", "1990", "1991"]), 3)
    assert len(ps) == 1


def test_ledger_min_boundary():
    assert vq.check_ledger(crit("C01"), qs("C01", ["1", "2"]), 2) == []


def test_ledger_header_only_quotes():
    assert len(vq.check_ledger(crit("C01", "C02"), [], 3)) == 2


def test_ledger_no_criteria():
    assert vq.check_ledger([], [], 3) == []


# ---------- main ----------
def test_main_all_pass(tmp_path, capsys):
    assert vq.main(make_env(tmp_path, GOOD)) == 0
    assert "failed=0" in capsys.readouterr().out


def test_main_violation_exit1(tmp_path, capsys):
    bad = GOOD[:2] + [["C01", "1992", "http://x", "not in letter", ""]]
    assert vq.main(make_env(tmp_path, bad)) == 1
    assert "not_found" in capsys.readouterr().out


def test_main_empty_cache(tmp_path, capsys):
    assert vq.main(make_env(tmp_path, GOOD, letters={})) == 1
    assert "letter_missing" in capsys.readouterr().out


def test_main_header_only_quotes(tmp_path, capsys):
    assert vq.main(make_env(tmp_path, [])) == 1
    assert "years=-" in capsys.readouterr().out


def test_main_min_quotes_option(tmp_path):
    args = make_env(tmp_path, GOOD[:2])
    assert vq.main(args) == 1
    assert vq.main(args + ["--min-quotes", "2"]) == 0


# ---------- 実データのスモーク ----------
def test_real_data_smoke():
    criteria = vq.read_csv(ROOT / "data" / "criteria.csv")
    quotes = vq.read_csv(ROOT / "data" / "quotes.csv")
    assert criteria and quotes
    assert {"id"} <= set(criteria[0])
    assert set(QH) <= set(quotes[0])
    ids = {c["id"] for c in criteria}
    for q in quotes:
        assert q["criterion_id"] in ids
        assert q["quote"].strip()


def test_real_quotes_all_found_in_cached_letters():
    cache = ROOT / ".cache" / "letters"
    if not any(cache.glob("[0-9][0-9][0-9][0-9].txt")):
        pytest.skip(".cache/letters に手紙本文が無い（fetch_letters.py で取得した環境でのみ実行）")
    letters = vq.load_letters(cache)
    quotes = vq.read_csv(ROOT / "data" / "quotes.csv")
    assert vq.verify(quotes, letters) == []
