"""scripts/japan_screen.py（Issue #47）。架空のレコードだけを使う。"""
import csv
import itertools
import json
import random
import statistics
from datetime import date

import pytest

import japan_screen as js
import prereg_a_stage as pas

AS_OF = date(2026, 12, 1)
SIZE = 300_000_000_000


def rec(code, **kw):
    r = {"schema": 1, "as_of": AS_OF.isoformat(), "edinet_code": code, "sec_code": code[-4:] + "0",
         "name": "架空" + code, "industry": "化学", "doc_id": "S" + code, "period_end": "2026-03-31",
         "submitted": "2026-06-20 10:00", "total_assets": SIZE, "equity": 100.0, "net_income": [10.0] * 5,
         "debt": 50.0, "per": 10.0, "extract_error": "", "unapplied_amendment_ids": [],
         "listed": True, "period_days": [365] * 5}
    r.update(kw)
    if "as_of" not in kw:
        r["as_of"] = AS_OF.isoformat()
    return r


def run(records, as_of=AS_OF):
    rows, summary = js.screen(records, as_of)
    return {r["edinet_code"]: r for r in rows}, summary


def peers(n=3, **kw):
    """目立たない会社（ROE が低い・負債が多い・PER が高い）。complete を保つための土台。"""
    base = {"net_income": [1.0] * 5, "debt": 200.0, "per": 40.0}
    base.update(kw)
    return [rec("P%03d" % i, **base) for i in range(n)]


def star(**kw):
    """peers の中では 4 条件すべてを通る会社。"""
    base = {"net_income": [30.0] * 5, "debt": 10.0, "per": 5.0}
    base.update(kw)
    return rec("STAR", **base)


def test_star_passes_baseline():
    rows, s = run([star()] + peers())
    assert s["complete"] and rows["STAR"]["passed"] is True
    assert [c for c, r in rows.items() if r["passed"]] == ["STAR"]


# ---------- 誤って合格しない ----------

@pytest.mark.parametrize("override, column", [
    ({"per": None}, "c18_per_ok"),
    ({"per": 0.0}, "c18_per_ok"),
    ({"per": -3.0}, "c18_per_ok"),
    ({"per": "5"}, "c18_per_ok"),
    ({"per": float("nan")}, "c18_per_ok"),
    ({"sec_code": ""}, "c18_per_ok"),
    ({"debt": None}, "c17_debt_ok"),
    ({"debt": "0"}, "c17_debt_ok"),
    ({"debt": float("inf")}, "c17_debt_ok"),
    ({"net_income": [30.0, None, 30.0, 30.0, 30.0]}, "c06_consistent_ok"),
    ({"net_income": [30.0, 30.0, 30.0, None, 30.0]}, "c06_consistent_ok"),
    ({"net_income": [30.0, 30.0]}, "c06_consistent_ok"),
    ({"net_income": [30.0, 30.0, None, None, None]}, "c06_consistent_ok"),
    ({"net_income": [30.0, 30.0, 30.0, 30.0, -1.0]}, "c06_consistent_ok"),
])
def test_missing_or_bad_value_never_passes(override, column):
    rows, s = run([star(**override)] + peers())
    assert s["complete"]
    assert rows["STAR"][column] is False
    assert rows["STAR"]["passed"] is False


def test_gap_company_is_flagged_even_when_remaining_years_are_perfect():
    rows, s = run([star(net_income=[30.0, 30.0, None, 30.0, 30.0])] + peers())
    assert rows["STAR"]["ni_gap"] is True and s["missing"]["net_income_gap"] == 1
    assert s["n_pass"]["a_stage"] == 0 and s["n_pass"]["all"] == 0


def test_unapplied_amendment_never_passes_but_stays_in_distribution():
    clean = run([star()] + peers())[1]["thresholds"]
    rows, s = run([star(unapplied_amendment_ids=["S100X"])] + peers())
    assert rows["STAR"]["passed"] is False and rows["STAR"]["unapplied_amendments"] == "S100X"
    assert s["thresholds"] == clean and s["n_pass"]["all"] == 0


def test_stale_file_from_other_as_of_is_rejected():
    with pytest.raises(ValueError):
        js.screen([star(as_of="2026-11-30")], AS_OF)


@pytest.mark.parametrize("bad", [[rec("E1"), rec("E1")], [rec("")], [rec("E1", schema=2)]])
def test_invalid_input_is_rejected(bad):
    with pytest.raises(ValueError):
        js.screen(bad, AS_OF)


# ---------- 4 条件の組み合わせ ----------

def combo(code, roe, debt, c06, per, **kw):
    level = 50.0 if roe else 1.0
    ni = [level] * 5 if c06 else [level, level * 5, level * 9, level * 5, level * 9]
    return rec(code, net_income=ni, debt=10.0 if debt else 200.0, per=5.0 if per else 50.0, **kw)


COMBOS = list(itertools.product([True, False], repeat=4))


def test_all_16_combinations():
    records = [combo("E%03d" % i, *c) for i, c in enumerate(COMBOS)]
    rows, s = run(records)
    assert s["complete"]
    for i, (roe, debt, c06, per) in enumerate(COMBOS):
        r = rows["E%03d" % i]
        got = (r["c07_roe_ok"], r["c17_debt_ok"], r["c06_consistent_ok"], r["c18_per_ok"])
        assert got == (roe, debt, c06, per)
        assert r["passed"] is (roe and debt and c06 and per)
    assert s["n_pass"]["all"] == 1


def financial_base(c06=False, per=False):
    """16 通りに ROE が低い 1 社を足す。金融の 1 社を足しても ROE の上位が半数を超えず、
    C06・PER は反対側の値にすれば中央値が動かない。"""
    return [combo("E%03d" % i, *c) for i, c in enumerate(COMBOS)] + [combo("LOW", False, True, c06, per)]


@pytest.mark.parametrize("industry", sorted(js.FINANCIAL_INDUSTRIES))
@pytest.mark.parametrize("debt", [200.0, None])
def test_financial_skips_only_debt_and_leaves_debt_median(industry, debt):
    fin = combo("FIN", True, False, True, True, industry=industry)
    fin["debt"] = debt
    rows, s = run(financial_base() + [fin])
    assert rows["FIN"]["c17_debt_ok"] == "not_applied" and rows["FIN"]["debt_to_equity"] == ""
    assert rows["FIN"]["passed"] is True
    before = run(financial_base())[1]["thresholds"]["debt_to_equity_median"]
    assert s["thresholds"]["debt_to_equity_median"] == before


@pytest.mark.parametrize("roe, c06, per", [(False, True, True), (True, False, True), (True, True, False)])
def test_financial_still_needs_other_three(roe, c06, per):
    fin = combo("FIN", roe, False, c06, per, industry="銀行業")
    row = run(financial_base(not c06, not per) + [fin])[0]["FIN"]
    assert (row["c07_roe_ok"], row["c06_consistent_ok"], row["c18_per_ok"]) == (roe, c06, per)
    assert row["passed"] is False


def test_no_sec_code_is_ranked_but_not_in_per_median():
    base = [combo("E%03d" % i, *c) for i, c in enumerate(COMBOS)]
    unlisted = [rec("U%d" % i, sec_code="", per=1.0) for i in range(5)]
    rows, s = run(base + unlisted)
    assert s["n_population"] == 21
    assert s["thresholds"]["per_median"] == run(base)[1]["thresholds"]["per_median"]
    assert all(rows["U%d" % i]["passed"] is False for i in range(5))


@pytest.mark.parametrize("override", [
    {"total_assets": SIZE - 1}, {"equity": -1.0}, {"period_end": "2024-03-31"},
    {"submitted": "2026-12-02 09:00"}, {"submitted": ""}, {"period_end": ""},
    {"extract_error": "no_csv"}, {"net_income": [None, 1.0, 1.0, 1.0, 1.0]},
])
def test_excluded_companies_do_not_move_ranks_or_medians(override):
    base = [combo("E%03d" % i, *c) for i, c in enumerate(COMBOS)] + peers(20, net_income=[20.0] * 5,
                                                                           debt=100.0, per=20.0)
    out = rec("OUT0", net_income=[90.0] * 5, debt=0.0, per=0.01)
    out.update(override)
    rows0, s0 = run(base)
    rows1, s1 = run(base + [out])
    assert s1["thresholds"] == s0["thresholds"] and s1["n_population"] == s0["n_population"]
    assert rows1["OUT0"]["excluded"] and rows1["OUT0"]["passed"] in (False, "")
    assert {c: rows1[c]["passed"] for c in rows0} == {c: rows0[c]["passed"] for c in rows0}


def oracle(records):
    """事前登録 §4 の定義を、実装を使わずに素朴に書いたもの（母集団に入るレコードだけを渡す）。"""
    roe = {r["edinet_code"]: max(-1.0, min(1.0, r["net_income"][0] / r["equity"])) for r in records}
    hist = {r["edinet_code"]: [x for x in r["net_income"] if x is not None] for r in records}
    cv = {c: statistics.pstdev(h) / abs(statistics.mean(h)) for c, h in hist.items()
          if len(h) >= 3 and statistics.mean(h) != 0}
    ratio = {r["edinet_code"]: r["debt"] / r["equity"] for r in records
             if r["industry"] != "銀行業" and r["debt"] is not None}
    per = {r["edinet_code"]: r["per"] for r in records if r["sec_code"] and r["per"] and r["per"] > 0}
    out = {}
    for r in records:
        c = r["edinet_code"]
        q = (sum(v < roe[c] for v in roe.values()) + 0.5 * sum(v == roe[c] for v in roe.values())) / len(roe)
        debt_ok = r["industry"] == "銀行業" or (c in ratio and ratio[c] <= statistics.median(ratio.values()))
        c06 = c in cv and min(hist[c]) >= 0 and cv[c] <= statistics.median(cv.values())
        per_ok = c in per and per[c] <= statistics.median(per.values())
        out[c] = (q >= 0.75, debt_ok, c06, per_ok)
    return out


@pytest.mark.parametrize("seed", range(30))
def test_matches_preregistration_and_a_stage(seed):
    rnd = random.Random(seed)
    records = []
    for i in range(rnd.randint(8, 60)):
        n = rnd.choice([2, 3, 4, 5, 5, 5])   # 古い側の欠けだけ（途中の欠けは事前登録より厳しいので別テスト）
        ni = [float(rnd.choice([-20, 1, 5, 10, 10, 30, 150])) for _ in range(n)] + [None] * (5 - n)
        records.append(rec("R%03d" % i, equity=float(rnd.choice([50, 100, 200])), net_income=ni,
                           debt=rnd.choice([None] + [float(x) for x in (0, 10, 50, 50, 300)] * 3),
                           per=rnd.choice([None, -1.0] + [5.0, 10.0, 15.0, 15.0, 80.0] * 4),
                           industry=rnd.choice(["化学", "化学", "銀行業"]),
                           sec_code=rnd.choice(["", "12340", "12340", "12340"])))
    rows, summary = run(records)
    snaps = {r["edinet_code"]: {"assets": pas.SIZE_THRESHOLD, "equity": r["equity"], "ni": r["net_income"][0],
                                "debt": r["debt"], "hist": [x for x in r["net_income"] if x is not None],
                                "stprinc": "DE", "countryinc": "US", "age_months": 1.0,
                                "sic": "6021" if r["industry"] == "銀行業" else "2800"} for r in records}
    _, a_res = pas.a_stage(snaps)
    for c, want in oracle(records).items():
        row = rows[c]
        debt_ok = True if row["c17_debt_ok"] == "not_applied" else row["c17_debt_ok"]
        assert (row["c07_roe_ok"], debt_ok, row["c06_consistent_ok"], row["c18_per_ok"]) == want, c
        assert (row["c07_roe_ok"] and debt_ok and row["c06_consistent_ok"]) == a_res[c]["a_ok"], c
        if summary["complete"]:
            assert row["passed"] is all(want), c


# ---------- 境界 ----------

@pytest.mark.parametrize("assets, reason", [(SIZE - 1, "below_size"), (SIZE, ""), (SIZE + 1, "")])
def test_size_boundary(assets, reason):
    assert js.exclusion_reason(rec("E1", total_assets=assets), AS_OF) == reason


@pytest.mark.parametrize("equity, reason", [(-1, "non_positive_equity"), (0, "non_positive_equity"), (1, "")])
def test_equity_boundary(equity, reason):
    assert js.exclusion_reason(rec("E1", equity=equity), AS_OF) == reason


@pytest.mark.parametrize("n, passing", [(2, {1}), (4, {3}), (6, {4, 5}), (8, {6, 7}), (7, {5, 6}), (5, {4})])
def test_roe_quantile_075(n, passing):
    rows, _ = run([rec("E%d" % i, net_income=[float(i + 1)] * 5) for i in range(n)])
    assert {i for i in range(n) if rows["E%d" % i]["c07_roe_ok"]} == passing


@pytest.mark.parametrize("key, column", [("debt", "c17_debt_ok"), ("per", "c18_per_ok")])
@pytest.mark.parametrize("value, ok", [(19.999999, True), (20.0, True), (20.000001, False)])
def test_median_boundary_debt_and_per(key, column, value, ok):
    # 他の 4 社が 10・20・20・30 なので、対象を足しても中央値は 20
    records = [rec("E%d" % i, **{key: v}) for i, v in enumerate((10.0, 20.0, 20.0, 30.0))]
    rows, _ = run(records + [rec("T", **{key: value})])
    assert rows["T"][column] is ok


@pytest.mark.parametrize("spread, ok", [(9, True), (10, True), (11, False)])
def test_median_boundary_cv(spread, ok):
    def series(d):
        return [100.0, 100.0 + d, 100.0 - d, 100.0 + d, 100.0 - d]
    records = [rec("E%d" % i, net_income=series(d)) for i, d in enumerate((5, 10, 10, 15))]
    rows, _ = run(records + [rec("T", net_income=series(spread))])
    assert rows["T"]["c06_consistent_ok"] is ok


@pytest.mark.parametrize("ni, periods, ok", [
    ([10.0] * 2, 2, False),
    ([10.0] * 3, 3, True),
    ([10.0] * 5, 5, True),
    ([10.0] * 5 + [-99.0], 5, True),            # 6 期目は見ない
    ([10.0, 10.0, None, None, None, 10.0], 2, False),
])
def test_period_count(ni, periods, ok):
    rows, _ = run([rec("E1", net_income=ni)])
    assert rows["E1"]["ni_periods"] == periods and rows["E1"]["c06_consistent_ok"] is ok


@pytest.mark.parametrize("as_of, end, stale", [
    (date(2026, 12, 1), "2025-08-31", True),
    (date(2026, 12, 1), "2025-09-01", False),
    (date(2026, 12, 1), "2025-09-02", False),
    (date(2026, 5, 31), "2025-02-27", True),    # 月末は 2025-02-28 に丸める
    (date(2026, 5, 31), "2025-02-28", False),
    (date(2025, 5, 31), "2024-02-28", True),    # うるう年は 2024-02-29
    (date(2025, 5, 31), "2024-02-29", False),
    (date(2026, 11, 30), "2025-08-29", True),
    (date(2026, 11, 30), "2025-08-30", False),
])
def test_stale_boundary(as_of, end, stale):
    r = rec("E1", period_end=end, submitted=as_of.isoformat())
    assert js.exclusion_reason(r, as_of) == ("stale_period" if stale else "")


# ---------- complete=false ----------

def good(n, start=0, **kw):
    return [rec("G%03d" % i, **kw) for i in range(start, start + n)]


QUALITY_CASES = [
    ("extract_error", lambda k, i: {"extract_error": "no_csv"}, 20),
    ("key_value_missing", lambda k, i: {"total_assets": None}, 20),
    ("key_value_missing", lambda k, i: {"equity": None}, 20),
    ("key_value_missing", lambda k, i: {"net_income": [None, 1.0, 1.0, 1.0, 1.0]}, 20),
    ("debt_missing_nonfinancial", lambda k, i: {"debt": None}, 2),
    ("per_missing_listed", lambda k, i: {"per": None}, 2),
    ("per_missing_listed", lambda k, i: {"per": -1.0}, 2),
]


def quality_set(make, total, bad):
    return [rec("B%03d" % i, **make(bad, i)) for i in range(bad)] + good(total - bad)


@pytest.mark.parametrize("reason, make, unit", QUALITY_CASES)
def test_quality_exactly_on_line_is_complete(reason, make, unit):
    total = unit * 5
    _, s = run(quality_set(make, total, total // unit))
    assert s["complete"] is True and s["incomplete_reasons"] == []


def write_records(tmp_path, records):
    p = tmp_path / "records.jsonl"
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    return str(p)


def cli(tmp_path, records, out):
    return js.main(["--records", write_records(tmp_path, records), "--as-of", AS_OF.isoformat(), "--out", str(out)])


def assert_no_result(tmp_path, records, reason):
    out = tmp_path / "out"
    out.mkdir()
    (out / "passed.csv").write_text("古い結果\n", encoding="utf-8")
    assert cli(tmp_path, records, out) == 2
    assert not (out / "passed.csv").exists()
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["complete"] is False and reason in s["incomplete_reasons"] and s["n_pass"] is None
    with open(out / "companies.csv", encoding="utf-8") as f:
        assert {r["passed"] for r in csv.DictReader(f)} <= {""}


@pytest.mark.parametrize("reason, make, unit", QUALITY_CASES)
def test_quality_one_over_line_gives_exit_2_without_passed(tmp_path, reason, make, unit):
    total = unit * 5
    assert_no_result(tmp_path, quality_set(make, total, total // unit + 1), reason)


def test_one_csv_not_downloaded_is_enough(tmp_path):
    assert_no_result(tmp_path, good(200) + [rec("X", extract_error="csv_not_downloaded")], "csv_not_downloaded")


@pytest.mark.parametrize("records", [[], [rec("E1", total_assets=SIZE - 1)]])
def test_empty_population(tmp_path, records):
    assert_no_result(tmp_path, records, "empty_population")


def test_complete_run_lists_every_passer_in_code_order(tmp_path):
    records = [star(), rec("STAR2", sec_code="10000", net_income=[30.0] * 5, debt=10.0, per=5.0)] + peers(8)
    out = tmp_path / "out"
    assert cli(tmp_path, records, out) == 0
    with open(out / "passed.csv", encoding="utf-8") as f:
        assert [r["edinet_code"] for r in csv.DictReader(f)] == ["STAR2", "STAR"]
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["attribution"] and s["disclaimer"] and s["n_pass"]["all"] == 2


def test_unreadable_records_exit_1_without_passed(tmp_path):
    p = tmp_path / "records.jsonl"
    p.write_text("{broken\n", encoding="utf-8")
    out = tmp_path / "out"
    assert js.main(["--records", str(p), "--as-of", AS_OF.isoformat(), "--out", str(out)]) == 1
    assert not (out / "passed.csv").exists()


@pytest.mark.parametrize("content", ["{broken\n", json.dumps(rec("E1", as_of="2000-01-01")) + "\n", None])
def test_failed_run_removes_previous_passed(tmp_path, content):
    p = tmp_path / "records.jsonl"
    if content is not None:
        p.write_text(content, encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    (out / "passed.csv").write_text("古い結果\n", encoding="utf-8")
    assert js.main(["--records", str(p), "--as-of", AS_OF.isoformat(), "--out", str(out)]) == 1
    assert not (out / "passed.csv").exists()


@pytest.mark.parametrize("days, excluded", [(329, "irregular_period"), (330, ""), (400, ""),
                                            (401, "irregular_period"), (None, "period_length_missing")])
def test_current_period_length(days, excluded):
    rows, _ = run([star(period_days=[days] + [365] * 4)] + peers())
    assert rows["STAR"]["excluded"] == excluded


@pytest.mark.parametrize("prior, problem", [(456, "irregular"), (None, "unverified")])
def test_irregular_or_unverified_prior_period_fails_c06(prior, problem):
    rows, _ = run([star(period_days=[365, 365, prior, 365, 365])] + peers())
    row = rows["STAR"]
    assert row["ni_period_problem"] == problem and row["c06_consistent_ok"] is False and row["passed"] is False


def test_delisted_company_is_out_of_per_median_and_never_passes():
    rows, s = run([star(listed=False)] + peers())
    assert rows["STAR"]["passed"] is False and s["missing"]["not_listed"] == 1


def test_incomplete_run_has_no_verdict_at_all():
    rows, s = run([star(), rec("X", extract_error="csv_not_downloaded")] + peers())
    assert not s["complete"] and all(r[k] == "" for r in rows.values() for k in js.VERDICT_FIELDS)


@pytest.mark.parametrize("other, flag", [(None, False), (190.0, False), (191.0, True)])
def test_debt_check_flags_without_changing_the_verdict(other, flag):
    """peers の負債比率の中央値は 2.0。star は debt 10・equity 100。"""
    base_rows, base = run([star()] + peers())
    rows, s = run([star(other_financial_liabilities=other, codelist_date="2026-12-08")] + peers())
    assert rows["STAR"]["passed"] is True and rows["STAR"]["debt_check"] is flag
    assert s["thresholds"] == base["thresholds"] and s["n_debt_check"] == int(flag)
    assert s["codelist_date"] == "2026-12-08" and rows["P000"]["debt_check"] == ""


def test_population_without_any_listed_company_is_incomplete():
    _, s = run([star(listed=False)] + peers(listed=False))
    assert not s["complete"] and "no_listed_company" in s["incomplete_reasons"]


def test_unknown_debt_is_undeterminable_not_fail():
    """ほかの条件を満たし負債だけ分からない会社は、不合格と区別する。無借金（0）は判定できる。"""
    rows, summary = run(peers() + [star(), rec("E0001", net_income=[40.0] * 5, per=5.0, debt=None),
                                   rec("E0002", net_income=[40.0] * 5, per=5.0, debt=0.0, debt_basis="no_debt")])
    assert (rows["E0001"]["judgement"], rows["E0001"]["passed"]) == ("undeterminable", False)
    assert (rows["E0002"]["judgement"], rows["E0002"]["debt_basis"]) == ("pass", "no_debt")
    assert rows["P000"]["judgement"] == "fail"
    assert [x["name"] for x in summary["undeterminable"]] == ["架空E0001"]
