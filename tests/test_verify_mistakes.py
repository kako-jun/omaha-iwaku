"""scripts/verify_mistakes.py と verify_quotes.verify の id_key 引数のテスト（Issue #7）。観点表。

split_ids
  正常: "A;B" -> [A, B]、前後の空白は除く
  境界: 空文字・None・空白のみ -> []、空要素（"A;;B"・先頭/末尾の ';'）は捨てる
check_mistakes_ledger（違反ごとに1件ずつ。正常な台帳は []）
  正常: 事例＋その原因（cause_of が事例を指す）・引用あり・year_first が最古の年 -> []
        related_criterion_id が ';' 区切りで複数、すべて定義済み -> []
  異常: id が空 / id 重複 / kind が 事例・原因 以外（空含む）
        事例に cause_of がある / cause_of が存在しない id / cause_of が原因を指す
        related_criterion_id が未定義（複数のうち1つだけ未定義でもその1つだけ報告）
        引用の mistake_id が未定義 / source_url が空（空白のみ含む）/ 引用が1件もない失敗
        year_first が引用の最古の年と違う（複数引用では最古と比較。空の year_first も不一致）
  境界: 台帳が空・引用が空（ヘッダのみ CSV 相当）-> 問題なし / 全失敗が「引用なし」
        year が数字でない引用は年の集計に入らない
        行番号はヘッダを1として2始まり
verify(id_key)
  正常: 既定（criterion_id）の詳細表示が従来どおり（既存挙動の不変）
        id_key="mistake_id" で詳細表示に mistake_id が出る（empty_quote / fragment・短すぎ / not_found）
  境界: 理由コード・行番号は id_key に依存しない
main
  正常: 全件通る -> 終了コード 0、サマリ行に 事例・原因・quotes の件数
  異常: 引用が本文に無い -> 1（NG 行に mistake_quotes.csv）、台帳の違反だけでも 1
        手紙本文が1件も無い -> 1 で fetch_letters.py の案内、本文があれば案内は出ない
        sources.json が無いと SKIP 理由を表示、有って URL が合わなければ url_not_in_sources
        ヘッダのみの台帳・引用 -> 通る（件数 0、years=-）が引用なしの失敗がなければ違反なし
  列欠落: quotes に mistake_id 列が無い -> 例外でなく終了コード 1。
        criteria に id 列が無い -> KeyError でなく NG（check_mistakes_ledger は列欠落の1件、main は終了コード 1）
        name_ja / summary_ja が空・空白のみ -> 各1件の NG
        main は mistakes / quotes / criteria の必須列欠落（ヘッダ検査）を NG にして終了コード 1
実データ（スモーク。件数は固定せず下限）
  data/mistakes.csv / mistake_quotes.csv が読め必須列がある、id 一意、kind は 事例/原因
  全 cause_of が事例を指す、全 related_criterion_id が criteria.csv に存在する
  原因の行は必ず引用を持つ、事例の cause_of は空、check_mistakes_ledger が []
  .cache/letters があるときだけ全引用を本文照合（無ければ skip）。既存 quotes.csv の検証が不変
"""
import csv
import json
from pathlib import Path

import pytest

import verify_mistakes as vm
import verify_quotes as vq

ROOT = Path(__file__).resolve().parent.parent

MH = ["id", "name_en", "name_ja", "kind", "year_first", "summary_ja", "related_criterion_id", "cause_of", "note"]
QH = ["mistake_id", "year", "source_url", "quote", "note"]
CH = ["id", "name_en", "name_ja", "definition_ja", "kind", "metric_link", "note"]

LT = {
    1990: "Alpha beta gamma delta epsilon zeta eta theta iota kappa lambda.",
    1991: "Delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron.",
}


def m(id="M01", kind="事例", year="1990", crit="C01", cause_of=""):
    return {"id": id, "name_ja": "名", "summary_ja": "要約", "kind": kind, "year_first": year,
            "related_criterion_id": crit, "cause_of": cause_of}


def q(mid="M01", year="1990", url="http://x/1990", quote="Alpha beta gamma delta epsilon"):
    return {"mistake_id": mid, "year": year, "source_url": url, "quote": quote}


CRIT = [{"id": "C01"}, {"id": "C02"}]


def good():
    return (
        [m("M01"), m("M02", "原因", "1991", "C01;C02", "M01")],
        [q("M01"), q("M02", "1991", "http://x/1991", "Delta epsilon zeta eta theta")],
    )


def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


# ---------- split_ids ----------
@pytest.mark.parametrize(
    "s,exp",
    [
        ("A;B", ["A", "B"]),
        (" A ; B ", ["A", "B"]),
        ("A", ["A"]),
        ("", []),
        (None, []),
        ("   ", []),
        ("A;;B", ["A", "B"]),
        (";A;", ["A"]),
        (" ; ", []),
    ],
)
def test_split_ids(s, exp):
    assert vm.split_ids(s) == exp


# ---------- check_mistakes_ledger ----------
def test_ledger_ok():
    ms, qs = good()
    assert vm.check_mistakes_ledger(ms, qs, CRIT) == []


def test_ledger_empty():
    assert vm.check_mistakes_ledger([], [], CRIT) == []
    assert vm.check_mistakes_ledger([], [], []) == []


def test_ledger_all_missing_quotes():
    ms, _ = good()
    p = vm.check_mistakes_ledger(ms, [], CRIT)
    assert len(p) == 2 and all("引用が1件もない" in x for x in p)


def test_ledger_empty_id():
    ms, qs = good()
    ms.append(m(id=" "))
    assert any("id が空" in x and "4 行" in x for x in vm.check_mistakes_ledger(ms, qs, CRIT))


def test_ledger_duplicate_id():
    ms, qs = good()
    ms.append(m("M01"))
    p = vm.check_mistakes_ledger(ms, qs, CRIT)
    assert any("重複" in x and "4 行" in x for x in p)


@pytest.mark.parametrize("kind", ["", "other", "事件"])
def test_ledger_bad_kind(kind):
    ms, qs = good()
    ms[0]["kind"] = kind
    assert any("kind" in x and "2 行" in x for x in vm.check_mistakes_ledger(ms, qs, CRIT))


def test_ledger_case_with_cause_of():
    ms, qs = good()
    ms[0]["cause_of"] = "M01"
    assert any("事例に cause_of がある" in x for x in vm.check_mistakes_ledger(ms, qs, CRIT))


def test_ledger_cause_of_missing_id():
    ms, qs = good()
    ms[1]["cause_of"] = "M01;M99"
    p = vm.check_mistakes_ledger(ms, qs, CRIT)
    assert len(p) == 1 and "M99" in p[0]


def test_ledger_cause_of_points_to_cause():
    ms, qs = good()
    ms.append(m("M03", "原因", "1990", "", "M02"))
    qs.append(q("M03"))
    p = vm.check_mistakes_ledger(ms, qs, CRIT)
    assert len(p) == 1 and "M02" in p[0] and "存在する事例ではない" in p[0]


def test_ledger_cause_of_forward_reference_ok():
    # 原因の行が事例より前に書かれていても、事例を指していれば通る
    ms, qs = good()
    ms.reverse()
    assert vm.check_mistakes_ledger(ms, qs, CRIT) == []


def test_ledger_related_criterion_undefined_only_that_one():
    ms, qs = good()
    ms[1]["related_criterion_id"] = "C01;C77; C02"
    p = vm.check_mistakes_ledger(ms, qs, CRIT)
    assert len(p) == 1 and "C77" in p[0]


def test_ledger_related_criterion_empty_ok():
    ms, qs = good()
    ms[0]["related_criterion_id"] = ""
    ms[1]["related_criterion_id"] = None
    assert vm.check_mistakes_ledger(ms, qs, CRIT) == []


def test_ledger_quote_undefined_mistake_id():
    ms, qs = good()
    qs.append(q("M55"))
    p = vm.check_mistakes_ledger(ms, qs, CRIT)
    assert len(p) == 1 and "M55" in p[0] and "4 行" in p[0]


@pytest.mark.parametrize("url", ["", "   "])
def test_ledger_source_url_empty(url):
    ms, qs = good()
    qs[0]["source_url"] = url
    assert any("source_url が空" in x and "2 行" in x for x in vm.check_mistakes_ledger(ms, qs, CRIT))


def test_ledger_mistake_without_quote():
    ms, qs = good()
    ms.append(m("M03"))
    p = vm.check_mistakes_ledger(ms, qs, CRIT)
    assert p == ["M03: 引用が1件もない"]


def test_ledger_year_first_mismatch():
    ms, qs = good()
    ms[0]["year_first"] = "1991"
    p = vm.check_mistakes_ledger(ms, qs, CRIT)
    assert len(p) == 1 and "year_first" in p[0] and "1990" in p[0]


def test_ledger_year_first_uses_oldest_of_many():
    ms, qs = good()
    qs.append(q("M01", "1991", "http://x/1991"))
    assert vm.check_mistakes_ledger(ms, qs, CRIT) == []
    ms[0]["year_first"] = "1991"
    assert len(vm.check_mistakes_ledger(ms, qs, CRIT)) == 1


def test_ledger_year_first_empty_is_mismatch():
    ms, qs = good()
    ms[0]["year_first"] = ""
    assert len(vm.check_mistakes_ledger(ms, qs, CRIT)) == 1


def test_ledger_nonnumeric_year_not_counted():
    ms, qs = good()
    qs[0]["year"] = "abcd"
    p = vm.check_mistakes_ledger(ms, qs, CRIT)
    assert p == ["M01: 引用が1件もない"]


def test_ledger_does_not_mutate_inputs():
    ms, qs = good()
    import copy
    a, b = copy.deepcopy(ms), copy.deepcopy(qs)
    vm.check_mistakes_ledger(ms, qs, CRIT)
    assert (ms, qs) == (a, b)


def test_ledger_criteria_missing_id_column_is_ng_not_keyerror():
    ms, qs = good()
    out = vm.check_mistakes_ledger(ms, qs, [{"name_en": "x"}])
    assert any("id 列が無い" in p for p in out)


@pytest.mark.parametrize("col", ["name_ja", "summary_ja"])
@pytest.mark.parametrize("val", ["", "   ", None])
def test_ledger_empty_ja_fields(col, val):
    ms, qs = good()
    ms[0][col] = val
    out = vm.check_mistakes_ledger(ms, qs, CRIT)
    assert len(out) == 1 and f"M01 の {col} が空" in out[0] and "mistakes.csv 2 行" in out[0]


# ---------- verify(id_key) ----------
LETTERS = {1990: vq.normalize_text(LT[1990]), 1991: vq.normalize_text(LT[1991])}


def test_verify_default_key_unchanged():
    rows = [{"criterion_id": "C09", "year": "1990", "source_url": "http://x/1990", "quote": "Not in the text at all anywhere"}]
    out = vq.verify(rows, LETTERS)
    assert [(n, c) for n, c, _ in out] == [(2, "not_found")]
    assert out[0][2].startswith("C09 1990")


def test_verify_default_key_ignores_mistake_id():
    rows = [{"mistake_id": "M09", "criterion_id": "C09", "year": "1990", "quote": ""}]
    assert vq.verify(rows, LETTERS)[0][2] == "C09 1990"
    assert vq.verify(rows, LETTERS, id_key="mistake_id")[0][2] == "M09 1990"


@pytest.mark.parametrize(
    "quote,code",
    [("", "empty_quote"), ("short one", "quote_too_short"), ("Nothing like this in the letter text", "not_found")],
)
def test_verify_id_key_mistake_id_in_detail(quote, code):
    rows = [{"mistake_id": "M09", "year": "1990", "source_url": "http://x/1990", "quote": quote}]
    out = vq.verify(rows, LETTERS, id_key="mistake_id")
    assert len(out) == 1 and out[0][1] == code and out[0][2].startswith("M09 1990")


def test_verify_id_key_fragment_too_short():
    rows = [{"mistake_id": "M09", "year": "1990", "quote": "Alpha beta gamma delta epsilon ... zeta"}]
    out = vq.verify(rows, LETTERS, id_key="mistake_id")
    assert out[0][1] == "fragment_too_short" and "M09" in out[0][2]


def test_verify_id_key_does_not_change_codes_or_line_numbers():
    rows = [
        {"mistake_id": "M01", "criterion_id": "C01", "year": "1990", "source_url": "http://x/1990", "quote": "Alpha beta gamma delta epsilon"},
        {"mistake_id": "M01", "criterion_id": "C01", "year": "x", "quote": "q"},
        {"mistake_id": "M01", "criterion_id": "C01", "year": "2000", "quote": "q"},
    ]
    a = vq.verify(rows, LETTERS)
    b = vq.verify(rows, LETTERS, id_key="mistake_id")
    assert [(n, c) for n, c, _ in a] == [(n, c) for n, c, _ in b] == [(3, "bad_year"), (4, "letter_missing")]


# ---------- main ----------
def make_env(tmp_path, mistakes=None, quotes=None, criteria=None, letters=None, sources=False):
    cache = tmp_path / "cache"
    cache.mkdir()
    for y, t in (LT if letters is None else letters).items():
        (cache / f"{y}.txt").write_text(t, encoding="utf-8")
    if sources:
        (cache / "sources.json").write_text(json.dumps({"1990": "http://x/1990", "1991": "http://x/1991"}), encoding="utf-8")
    mrows = mistakes if mistakes is not None else [
        ["M01", "", "名", "事例", "1990", "要約", "C01", "", ""],
        ["M02", "", "名", "原因", "1991", "要約", "C01;C02", "M01", ""],
    ]
    qrows = quotes if quotes is not None else [
        ["M01", "1990", "http://x/1990", "Alpha beta gamma delta epsilon", ""],
        ["M02", "1991", "http://x/1991", "Delta epsilon zeta eta theta", ""],
    ]
    crows = criteria if criteria is not None else [["C01", "", "", "", "qualitative", "", ""], ["C02", "", "", "", "qualitative", "", ""]]
    return [
        "--mistakes", str(write_csv(tmp_path / "m.csv", MH, mrows)),
        "--quotes", str(write_csv(tmp_path / "q.csv", QH, qrows)),
        "--criteria", str(write_csv(tmp_path / "c.csv", CH, crows)),
        "--cache", str(cache),
    ]


def test_main_all_pass(tmp_path, capsys):
    assert vm.main(make_env(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "failed=0 ledger_issues=0" in out and "事例=1 原因=1" in out and "quotes=2" in out and "years=1990-1991" in out


def test_main_quote_not_found_exit1(tmp_path, capsys):
    args = make_env(tmp_path, quotes=[
        ["M01", "1990", "http://x/1990", "This sentence is not in the letter text", ""],
        ["M02", "1991", "http://x/1991", "Delta epsilon zeta eta theta", ""],
    ])
    assert vm.main(args) == 1
    out = capsys.readouterr().out
    assert "NG mistake_quotes.csv 2 行 [not_found] M01 1990" in out


def test_main_ledger_violation_only_exit1(tmp_path, capsys):
    args = make_env(tmp_path, mistakes=[
        ["M01", "", "名", "事例", "1990", "要約", "C99", "", ""],
        ["M02", "", "名", "原因", "1991", "要約", "", "M01", ""],
    ])
    assert vm.main(args) == 1
    out = capsys.readouterr().out
    assert "NG mistakes.csv 2 行: 未定義の related_criterion_id 'C99'" in out and "failed=0 ledger_issues=1" in out


def test_main_no_letters_shows_fetch_hint(tmp_path, capsys):
    assert vm.main(make_env(tmp_path, letters={})) == 1
    out = capsys.readouterr().out
    assert "fetch_letters.py を先に実行" in out and "letters=0" in out


def test_main_no_hint_when_letters_exist(tmp_path, capsys):
    vm.main(make_env(tmp_path))
    assert "を先に実行" not in capsys.readouterr().out


def test_main_sources_skip_message(tmp_path, capsys):
    vm.main(make_env(tmp_path))
    assert "SKIP" in capsys.readouterr().out


def test_main_sources_present_and_matching(tmp_path, capsys):
    assert vm.main(make_env(tmp_path, sources=True)) == 0
    assert "SKIP" not in capsys.readouterr().out


def test_main_sources_mismatch(tmp_path, capsys):
    args = make_env(tmp_path, sources=True, quotes=[
        ["M01", "1990", "http://other/1990", "Alpha beta gamma delta epsilon", ""],
        ["M02", "1991", "http://x/1991", "Delta epsilon zeta eta theta", ""],
    ])
    assert vm.main(args) == 1
    assert "url_not_in_sources" in capsys.readouterr().out


def test_main_header_only_ledgers(tmp_path, capsys):
    assert vm.main(make_env(tmp_path, mistakes=[], quotes=[])) == 0
    out = capsys.readouterr().out
    assert "mistakes=0" in out and "quotes=0" in out and "years=-" in out


def test_main_header_only_quotes_with_mistakes_fails(tmp_path, capsys):
    assert vm.main(make_env(tmp_path, quotes=[])) == 1
    assert "引用が1件もない" in capsys.readouterr().out


def test_main_missing_quote_column_raises(tmp_path):
    args = make_env(tmp_path)
    qpath = Path(args[args.index("--quotes") + 1])
    write_csv(qpath, ["year", "source_url", "quote"], [["1990", "http://x/1990", "Alpha beta gamma delta epsilon"]])
    assert vm.main(args) == 1  # mistake_id 列が無くても例外で落ちず、未定義の mistake_id として NG になる


def test_main_criteria_missing_id_column_exit1(tmp_path, capsys):
    args = make_env(tmp_path)
    cpath = Path(args[args.index("--criteria") + 1])
    write_csv(cpath, ["name_en"], [["x"]])
    assert vm.main(args) == 1
    assert "criteria.csv: 必須列 'id' が無い" in capsys.readouterr().out


def test_main_criteria_header_without_id_and_no_rows_exit1(tmp_path, capsys):
    args = make_env(tmp_path)
    cpath = Path(args[args.index("--criteria") + 1])
    write_csv(cpath, ["name_en"], [])
    assert vm.main(args) == 1
    assert "必須列 'id'" in capsys.readouterr().out


def test_main_mistakes_missing_column_exit1(tmp_path, capsys):
    args = make_env(tmp_path)
    mpath = Path(args[args.index("--mistakes") + 1])
    write_csv(mpath, ["id", "kind", "year_first"], [["M01", "事例", "1990"], ["M02", "原因", "1991"]])
    assert vm.main(args) == 1
    assert "mistakes.csv: 必須列 'summary_ja' が無い" in capsys.readouterr().out


# ---------- 実データ（スモーク） ----------
def real():
    return (
        vq.read_csv(ROOT / "data" / "mistakes.csv"),
        vq.read_csv(ROOT / "data" / "mistake_quotes.csv"),
        vq.read_csv(ROOT / "data" / "criteria.csv"),
    )


def test_real_data_readable_with_required_columns():
    ms, qs, cs = real()
    assert len(ms) >= 5 and len(qs) >= len(ms)
    assert set(MH) <= set(ms[0]) and set(QH) <= set(qs[0])
    ids = [x["id"] for x in ms]
    assert len(ids) == len(set(ids)) and all(ids)
    assert {x["kind"] for x in ms} <= set(vm.KINDS)
    for x in qs:
        assert x["quote"].strip() and x["source_url"].strip()


def test_real_ledger_invariants():
    ms, qs, cs = real()
    kind = {x["id"]: x["kind"] for x in ms}
    crit = {c["id"] for c in cs}
    quoted = {x["mistake_id"] for x in qs}
    for x in ms:
        for t in vm.split_ids(x["cause_of"]):
            assert kind.get(t) == "事例", (x["id"], t)
        for c in vm.split_ids(x["related_criterion_id"]):
            assert c in crit, (x["id"], c)
        if x["kind"] == "原因":
            assert x["id"] in quoted, x["id"]
        else:
            assert vm.split_ids(x["cause_of"]) == [], x["id"]
    assert vm.check_mistakes_ledger(ms, qs, cs) == []


def test_real_quotes_all_found_in_cached_letters():
    cache = ROOT / ".cache" / "letters"
    if not any(cache.glob("[0-9][0-9][0-9][0-9].txt")):
        pytest.skip(".cache/letters に手紙本文が無い（fetch_letters.py で取得した環境でのみ実行）")
    _, qs, _ = real()
    sp = cache / "sources.json"
    sources = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else None
    assert vq.verify(qs, vq.load_letters(cache), sources, id_key="mistake_id") == []


def test_real_main_exit0_with_cache():
    cache = ROOT / ".cache" / "letters"
    if not any(cache.glob("[0-9][0-9][0-9][0-9].txt")):
        pytest.skip(".cache/letters に手紙本文が無い（fetch_letters.py で取得した環境でのみ実行）")
    assert vm.main(["--mistakes", str(ROOT / "data/mistakes.csv"), "--quotes", str(ROOT / "data/mistake_quotes.csv"),
                    "--criteria", str(ROOT / "data/criteria.csv"), "--cache", str(cache)]) == 0
