"""scripts/verify_quotes.py のテスト。観点表（正常系 / 境界 / 異常系）。

normalize_text
  正常: 引用符 ‘’“” -> ' "、ダッシュ類（‐‑‒–—―−）と -- -> -、soft hyphen 除去、NFKC（全角英数）
  境界: 行末ハイフネーション "much-\\nsought"・" - "・"much - sought" がすべて同じ形、
        連続空白・改行・タブは半角1つ、前後 strip、空文字 -> 空文字
  異常: 大文字小文字は区別する（同一視しない）
split_fragments
  正常: "..." と "…" の両方で分割、断片は正規化済み
  境界: 先頭・末尾の省略は捨てる、省略なしは1断片、"..." だけ -> 断片なし（[]）。quote_in_text で偽
  異常: 省略が連続（"a ... ... b"）-> 途中の空断片が残る（['a', '', 'b']）、"We never ...." -> 断片 "." が残る
alnum_len / short_fragment_reason / url_year（最小長 MIN_ALNUM=20・URL の年）
  正常: 20 文字ちょうどは通る、全断片が十分長ければ None、記号・空白は数えない
  境界: 19 文字は落ちる（省略なし -> quote_too_short、省略あり -> fragment_too_short）
  異常: レビューの反例（"We ... it" の短い断片、語の途中の断片、無関係な文の縫い合わせ、
        "We never ...."、空断片）はすべて最小長で落ちる。URL に年が無い形式は None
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
        ヘッダのみ quotes -> 1（引用不足）、本文が1件も無いときだけ fetch_letters.py を先に実行する案内を出す
実データ（スモーク）
  data/*.csv が読め必須列があり、各引用の criterion_id が存在し引用が空でない（件数は固定しない）
  .cache/letters があるときだけ全件検証（なければ skip）。sources.json があれば URL 照合も行う
  差し替えた引用（C14 の 1983 の基準宣言、C17 の 2005・2017、C10 の 2019、C09 の 1986 の定義など）が
  引用台帳に残り、最小長・URL 整合・本文照合を通る（キャッシュがあるときだけ）
Issue #44（件数条件・区分・代表引用・落とした言葉・候補）
  正常: 引用1件・1年で通る（既定の下限は1）。実データは区分が2種類のいずれかで、代表引用は基準ごと1〜2件、
        2007年の "a formidable barrier" が堀の基準にある。通読の候補は全部、行き先か不採用の理由を持つ
  異常: 引用ゼロの基準、不正な category / featured、代表3件以上、落とした言葉の理由なし・採用側との重複・
        本文に無い、候補の未定義の行き先・不採用の理由なし
"""
import csv
import json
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


def test_split_never_four_dots_leaves_dot_fragment():
    assert vq.split_fragments("We never ....") == ["We never", "."]


def test_split_docstring_behaviour():
    assert vq.split_fragments("...") == []
    assert vq.split_fragments("a ... ... b") == ["a", "", "b"]


# ---------- alnum_len / short_fragment_reason / url_year ----------
A20 = "abcdefghij klmnopqrst"  # 英数字ちょうど 20
A19 = "abcdefghij klmnopqrs"


def test_alnum_len_ignores_symbols_and_spaces():
    assert vq.alnum_len("a b, c.(3) -") == 4
    assert vq.alnum_len("") == 0


def test_min_alnum_constant():
    assert vq.MIN_ALNUM == 20


def test_short_reason_boundary_whole_quote():
    assert vq.short_fragment_reason(A20) is None
    assert vq.short_fragment_reason(A19) == "quote_too_short"


def test_short_reason_boundary_per_fragment():
    assert vq.short_fragment_reason(f"{A20} ... {A20}") is None
    assert vq.short_fragment_reason(f"{A20} ... {A19}") == "fragment_too_short"
    assert vq.short_fragment_reason(f"{A19} ... {A20}") == "fragment_too_short"


@pytest.mark.parametrize(
    "q",
    [
        f"{A20} ... it",  # 短い断片 it
        f"We ... {A20}",  # 短い断片 We
        f"{A20} ... ent ... {A20}",  # 語の途中の断片
        "We never ....",  # 4点で断片 "." が残る
        "...",
        f"{A20} ... ... {A20}",  # 連続省略（空断片）
    ],
)
def test_short_reason_review_counterexamples(q):
    assert vq.short_fragment_reason(q) is not None


@pytest.mark.parametrize("q", ["We", "it", "", "   "])
def test_short_reason_tiny_whole_quote(q):
    assert vq.short_fragment_reason(q) == "quote_too_short" or vq.short_fragment_reason(q) == "fragment_too_short"


def test_short_reason_symbols_dont_count():
    assert vq.short_fragment_reason("(2) (3) ,,, --- ... ... ...") is not None


@pytest.mark.parametrize(
    "u,y",
    [
        ("https://www.berkshirehathaway.com/letters/1978.html", 1978),
        ("https://www.berkshirehathaway.com/letters/1999htm.html", 1999),
        ("https://www.berkshirehathaway.com/letters/2002pdf.pdf", 2002),
        ("https://www.berkshirehathaway.com/letters/2007ltr.pdf", 2007),
        ("http://x/1990", None),
        ("", None),
    ],
)
def test_url_year(u, y):
    assert vq.url_year(u) == y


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


LT = {  # 最小長（英数字20）を満たす引用を切り出せる本文
    1990: "Alpha beta gamma delta epsilon zeta eta theta iota kappa lambda.",
    1991: "Delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron.",
    1992: "Zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau.",
}
QH = ["criterion_id", "year", "source_url", "quote", "note"]
CH = ["id", "name_en", "name_ja", "definition_ja", "kind", "metric_link", "note"]


def make_env(tmp_path, quotes, criteria=None, letters=None):
    cache = tmp_path / "cache"
    cache.mkdir()
    for y, t in (letters if letters is not None else {1990: LT[1990], 1991: LT[1991], 1992: LT[1992]}).items():
        (cache / f"{y}.txt").write_text(t, encoding="utf-8")
    c = write_csv(tmp_path / "c.csv", CH, criteria if criteria is not None else [["C01", "", "", "", "qualitative", "", ""]])
    q = write_csv(tmp_path / "q.csv", QH, quotes)
    return ["--quotes", str(q), "--criteria", str(c), "--cache", str(cache)]


GOOD = [
    ["C01", "1990", "http://x/1990", "Alpha beta gamma delta epsilon", ""],
    ["C01", "1991", "http://x/1991", "Delta epsilon zeta eta theta", ""],
    ["C01", "1992", "http://x/1992", "Zeta eta theta iota kappa ... mu nu xi omicron pi rho sigma", ""],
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
def row(year="1990", quote="Alpha beta gamma delta epsilon", url=None):
    url = url if url is not None else f"https://www.berkshirehathaway.com/letters/{year}.html"
    return {"criterion_id": "C01", "year": year, "quote": quote, "source_url": url}


L = {1990: vq.normalize_text(LT[1990])}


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
    ps = vq.verify([row(), row(quote="nope nope nope nope nope nope"), row(year="x")], L)
    assert [(p[0], p[1]) for p in ps] == [(3, "not_found"), (4, "bad_year")]


def test_verify_short_fragment_codes():
    ps = vq.verify([row(quote="Alpha beta"), row(quote="Alpha beta gamma delta ... it")], L)
    assert [p[1] for p in ps] == ["quote_too_short", "fragment_too_short"]


def test_verify_stitching_unrelated_sentences_blocked():
    # 本文に両方あっても、短い断片で縫い合わせる引用は落ちる
    t = {1990: vq.normalize_text("We like it. Totally unrelated words appear here. Later we leave.")}
    assert [p[1] for p in vq.verify([row(quote="We ... it")], t)] == ["fragment_too_short"]
    assert [p[1] for p in vq.verify([row(quote="We never ....")], t)] == ["fragment_too_short"]


def test_verify_url_year_mismatch():
    ps = vq.verify([row(year="1990", url="https://www.berkshirehathaway.com/letters/1991.html")], L)
    assert [p[1] for p in ps] == ["url_year_mismatch"]


def test_verify_url_without_year_is_not_checked():
    assert vq.verify([row(url="http://x/whatever")], L) == []


def test_verify_sources_match_and_mismatch():
    u = "https://www.berkshirehathaway.com/letters/1990.html"
    assert vq.verify([row()], L, sources={"1990": u}) == []
    assert [p[1] for p in vq.verify([row()], L, sources={"1990": u + "x"})] == ["url_not_in_sources"]
    assert [p[1] for p in vq.verify([row()], L, sources={})] == ["url_not_in_sources"]


def test_verify_sources_none_skips():
    assert vq.verify([row(url="http://x/1990")], L, sources=None) == []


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


def test_main_sources_json_skipped_with_reason(tmp_path, capsys):
    assert vq.main(make_env(tmp_path, GOOD)) == 0
    assert "SKIP" in capsys.readouterr().out


def test_main_sources_json_used_when_present(tmp_path, capsys):
    args = make_env(tmp_path, GOOD)
    cache = Path(args[args.index("--cache") + 1])
    (cache / "sources.json").write_text('{"1990": "http://x/1990", "1991": "http://x/1991", "1992": "http://x/1992"}', encoding="utf-8")
    assert vq.main(args) == 0
    (cache / "sources.json").write_text('{"1990": "http://other/1990"}', encoding="utf-8")
    assert vq.main(args) == 1
    assert "url_not_in_sources" in capsys.readouterr().out


def test_main_violation_exit1(tmp_path, capsys):
    bad = GOOD[:2] + [["C01", "1992", "http://x", "this sentence is not in the letter at all", ""]]
    assert vq.main(make_env(tmp_path, bad)) == 1
    assert "not_found" in capsys.readouterr().out


def test_main_empty_cache(tmp_path, capsys):
    assert vq.main(make_env(tmp_path, GOOD, letters={})) == 1
    out = capsys.readouterr().out
    assert "letter_missing" in out
    assert "fetch_letters.py を先に実行" in out


def test_main_no_fetch_hint_when_letters_exist(tmp_path, capsys):
    bad = GOOD[:2] + [["C01", "1992", "http://x", "this sentence is not in the letter at all", ""]]
    vq.main(make_env(tmp_path, bad))
    assert "を先に実行" not in capsys.readouterr().out


def test_main_header_only_quotes(tmp_path, capsys):
    assert vq.main(make_env(tmp_path, [])) == 1
    assert "years=-" in capsys.readouterr().out


def test_main_min_quotes_option(tmp_path):
    args = make_env(tmp_path, GOOD[:2])
    assert vq.main(args) == 0
    assert vq.main(args + ["--min-quotes", "3"]) == 1


def test_main_one_quote_is_enough_by_default(tmp_path):
    assert vq.main(make_env(tmp_path, GOOD[:1])) == 0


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
    sp = cache / "sources.json"
    sources = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else None  # 無ければ URL 照合は skip
    assert vq.verify(quotes, letters, sources) == []


# ---------- 差し替えた引用（キャッシュがあるときだけ） ----------
REPLACED = [  # (criterion_id, year, quote の先頭)
    ("C14", "1983", "We test the wisdom of retaining earnings"),
    ("C17", "2005", "Except for token amounts, we shun debt"),
    ("C17", "2017", "Our aversion to leverage"),
    ("C10", "2019", "Second, they must be run by able and honest managers"),
    ("C06", "1986", "(2) demonstrated consistent earning power"),
    ("C09", "1986", "These represent (a) reported earnings"),
    ("C04", "2005", "When our long-term competitive position improves"),
    ("C24", "1992", "We've long felt that the only value of stock forecasters"),
    ("C24", "2012", "Charlie and I believe it"),
    ("C07", "1987", "First, most use very little leverage"),
    ("C08", "2019", "First, they must earn good returns on the net tangible capital"),
]


def test_replaced_quotes_present_and_pass_all_checks():
    quotes = vq.read_csv(ROOT / "data" / "quotes.csv")
    picked = []
    for cid, year, head in REPLACED:
        hits = [q for q in quotes if q["criterion_id"] == cid and q["year"] == year and q["quote"].startswith(head)]
        assert len(hits) == 1, (cid, year, head)
        picked.append(hits[0])
    for q in picked:  # 最小長・URL の年は本文キャッシュなしでも検査できる
        assert vq.short_fragment_reason(q["quote"]) is None, q["quote"][:40]
        assert vq.url_year(q["source_url"]) == int(q["year"])
    cache = ROOT / ".cache" / "letters"
    if not any(cache.glob("[0-9][0-9][0-9][0-9].txt")):
        pytest.skip(".cache/letters に手紙本文が無い（最小長・URL の年の検査のみ実施）")
    assert vq.verify(picked, vq.load_letters(cache)) == []


def test_real_quotes_have_no_cross_criterion_duplicates():
    quotes = vq.read_csv(ROOT / "data" / "quotes.csv")
    seen = {}
    for q in quotes:
        key = (q["year"], vq.normalize_text(q["quote"]))
        assert seen.setdefault(key, q["criterion_id"]) == q["criterion_id"], key


def test_real_quotes_url_year_and_min_length():
    quotes = vq.read_csv(ROOT / "data" / "quotes.csv")
    for n, q in enumerate(quotes, start=2):
        assert vq.short_fragment_reason(q["quote"]) is None, n
        uy = vq.url_year(q["source_url"])
        assert uy is None or uy == int(q["year"]), n


# ---------- Issue #44 ----------
def test_columns_category_and_featured():
    assert vq.check_columns([{"id": "C01", "category": "selection"}], [{"criterion_id": "C01", "featured": "1"}]) == []
    assert vq.check_columns([{"id": "C01", "category": "other"}], [])
    assert vq.check_columns([], [{"criterion_id": "C01", "featured": "yes"}])
    assert vq.check_columns([], [{"criterion_id": "C01", "featured": "1"}] * 3)


def dropped_row(**kw):
    row = {"year": "1990", "source_url": "http://x/1990", "quote": "Alpha beta gamma delta epsilon",
           "reason_code": "others", "reason_ja": "他人の言葉", "covered_by": ""}
    row.update(kw)
    return row


def test_dropped_ledger_rules():
    c = [{"id": "C01"}]
    assert vq.check_dropped(c, [], [dropped_row(covered_by="C01")]) == []
    assert vq.check_dropped(c, [], [dropped_row(reason_ja="")])
    assert vq.check_dropped(c, [], [dropped_row(source_url="")])
    assert vq.check_dropped(c, [], [dropped_row(covered_by="C99")])
    assert vq.check_dropped(c, [dropped_row()], [dropped_row()])


def test_main_checks_dropped_quotes_against_letters(tmp_path, capsys):
    args = make_env(tmp_path, GOOD)
    header = list(dropped_row())
    write_csv(tmp_path / "dropped_quotes.csv", header, [list(dropped_row(quote="Epsilon is not this delta epsilon zeta eta theta").values())])
    assert vq.main(args) == 1
    write_csv(tmp_path / "dropped_quotes.csv", header, [list(dropped_row(quote="this sentence is not in the letter at all").values())])
    assert vq.main(args) == 1
    assert "not_found" in capsys.readouterr().out


def test_proposals_ledger_rules():
    c = [{"id": "C01"}, {"id": "C02"}]
    assert vq.check_proposals(c, [{"criterion_id": "C01;C02"}, {"criterion_id": "", "note": "理由"}]) == []
    assert vq.check_proposals(c, [{"criterion_id": "C09"}])
    assert vq.check_proposals(c, [{"criterion_id": "", "note": ""}])


def test_real_ledgers_issue44():
    d = ROOT / "data"
    criteria, quotes = vq.read_csv(d / "criteria.csv"), vq.read_csv(d / "quotes.csv")
    dropped, proposals = vq.read_csv(d / "dropped_quotes.csv"), vq.read_csv(d / "criteria_proposals.csv")
    assert [c["id"] for c in criteria] == [f"C{i:02d}" for i in range(1, len(criteria) + 1)]
    assert {c["category"] for c in criteria} == set(vq.CATEGORIES)
    assert vq.check_ledger(criteria, quotes, 1) == []
    assert vq.check_columns(criteria, quotes) == []
    assert vq.check_dropped(criteria, quotes, dropped) == []
    assert vq.check_proposals(criteria, proposals) == []
    for c in criteria:
        assert any(q["criterion_id"] == c["id"] and q["featured"] == "1" for q in quotes), c["id"]
    barrier = [q for q in quotes if "a formidable barrier" in q["quote"]]
    assert [(q["criterion_id"], q["year"], q["featured"]) for q in barrier] == [("C04", "2007", "1")]
    cache = ROOT / ".cache" / "letters"
    if any(cache.glob("[0-9][0-9][0-9][0-9].txt")):
        assert vq.verify(dropped, vq.load_letters(cache), id_key="reason_code") == []
