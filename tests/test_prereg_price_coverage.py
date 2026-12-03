"""scripts/prereg_price_coverage.py（事前登録フェーズ1: 形成日に株価が取れた割合・途中終了率）の純粋関数と読み書きのテスト。
ネットワークには出ない。数値は手計算できる架空の小さな値。閾値は定数（NAME_MATCH_MIN / FORM_BAR_MAX_GAP_DAYS /
END_GRACE_DAYS）を参照した境界テスト。形成日 F は特記なき限り 2011-04-30。

name_words
  正常: 大文字化・. ' , の削除・他の記号は区切り（"AT&T" -> AT, T）・数字語
  境界: 空・None・記号だけは []
name_match_rate
  正常: 完全一致 1.0、一般語は分母から外す、全語が一般語なら全語で数える、複数名の最大、大文字小文字無視、重複語は集合化
  境界: 閾値ちょうど（3/5・6/10・9/15 が NAME_MATCH_MIN と等しい。浮動小数の割れを検知）、0.4・4/7 は下、
        Yahoo 名が空・None・SEC 側が空・空名/None 名はスキップ
parse_series
  正常: 日付・終値・調整後終値、gmtoffset で現地日付、gmtoffset 欠損/None は 0、adjclose 欠如は None 埋め、終値の None 保持
  異常: body None/{}、result null + error code、timestamp 空
last_bar_index
  正常: 一致・挟まる、重複日付は最後の添字
  境界: 空・先頭より前は -1、最終より後は len-1
check_series / classify
  正常: 全通過、longName 優先で空なら shortName、classify の優先順位（not_equity -> start -> name -> bar）
  境界: 開始日 == F は start_ok・F+1 は落ちる、足が F-GAP 日なら bar_ok・F-GAP-1 日は落ちる、直前足の終値 None は遡らず落ちる、
        F 当日の足、next_bar の有無、ETF・instrumentType 欠損は equity False、閾値ちょうどの名前一致
  異常: close が dates より短い（堅牢化）は bar_ok False で落ちない
ended_early
  境界: 最終足が E-GRACE 日は途中終了でない・E-GRACE-1 日は途中終了、E 以降は False、評価日 == data_end は判定・翌日は None（5・10 年）
choose_ticker / group_tickers / sec_name_list
  正常: 辞書順最初、同一 CIK の束ね・重複ティッカー 1 つ・cik 文字列は int・name は最初の行、[title, name, formerNames]
  境界: 空・None は None、None・空の名前の除去
pick_eps
  正常: 通期・10-K 系・filed <= F の最新（訂正が後勝ち）
  境界: filed == F 採用・F+1 は None、F 超の訂正は前の値、期末ずれ ±16 採用・±17 None、期間 330/400 採用・329/401 None、
        四半期・10-Q・form 欠損は None、val 0・負はそのまま、空は None、同 filed 同点はリスト順で後勝ち（現状固定）
  異常: 必須キー欠損・不正日付・None・数値の日付は飛ばす（堅牢化）
summarize_cohort
  正常: 手計算の件数と割合、3 条件の重複計上（n_fail_*）と先頭だけ（n_first_fail_*）、eps=0 は数えない
  境界: 5 年ちょうど到達・翌日未到達・10 年未到達は ""、A 通過 0 件、priced 0 件
reuse_row
  正常: 検知しない正常株、ETF、開始日が F 後、閾値ちょうどの名前一致、期待外れ、bar_ok は検知に使わない
  異常: series None は検知扱いで cond と series_start が空
fmt / target_ciks / safe_name
save_json / load_json / load_ticker_map / load_series / evaluate_cik / attach_eps
  正常: .json・.json.gz の往復、.part が残らない
  境界: 無ファイルは None・{}・(None, "not_fetched")
run_compute（tmp_path の最小キャッシュ・load_cohort_sets と COHORT_YEARS を差し替え）
  正常: 手計算の数値、2 回実行で CSV のバイト列が一致、ヘッダが OUT_FIELDS/REUSE_FIELDS と一致
  境界: A 通過かつティッカーありが 0 件でもヘッダだけの detail.csv を書く（堅牢化）
  異常: prices_fetched 欠如は SystemExit
"""
import argparse
import csv
import gzip
import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest

import prereg_a_stage as pas
import prereg_price_coverage as pc

F = date(2011, 4, 30)


# ---------- 補助 ----------

def ser(dates, closes=None, **meta):
    closes = [1.0] * len(dates) if closes is None else closes
    return {"meta": meta, "dates": dates, "close": closes, "adj": [None] * len(dates)}


def ts_of(d, hour=12):
    return int(datetime(d.year, d.month, d.day, hour, tzinfo=timezone.utc).timestamp())


def body_of(dates, closes=None, meta=None):
    closes = [10.0] * len(dates) if closes is None else closes
    return {"chart": {"result": [{"meta": meta or {}, "timestamp": [ts_of(d) for d in dates],
                                  "indicators": {"quote": [{"close": closes}]}}], "error": None}}


def chk(equity=True, start_ok=True, name_ok=True, bar_ok=True, next_bar=True, name_rate=1.0):
    return {"equity": equity, "start_ok": start_ok, "name_ok": name_ok, "bar_ok": bar_ok,
            "next_bar": next_bar, "name_rate": name_rate, "form_close": 1.0}


def fact(form="10-K", end="2010-12-31", start="2010-01-01", filed="2011-03-01", val=1.0):
    return {"form": form, "end": end, "start": start, "filed": filed, "val": val}


E5 = pas.add_months(F, 60)     # 2016-04-30
E10 = pas.add_months(F, 120)   # 2021-04-30


# ---------- name_words ----------

@pytest.mark.parametrize("name,expected", [
    ("Acme Corp.", ["ACME", "CORP"]),
    ("McDonald's, Inc.", ["MCDONALDS", "INC"]),
    ("AT&T Inc", ["AT", "T", "INC"]),
    ("3M Co", ["3M", "CO"]),
    ("", []), (None, []), ("&&&", []),
])
def test_name_words(name, expected):
    assert pc.name_words(name) == expected


# ---------- name_match_rate ----------

def test_name_match_rate_exact_and_case():
    assert pc.name_match_rate(["Acme Widgets"], "ACME widgets") == 1.0


def test_name_match_rate_generic_words_excluded():
    # 分母は {ACME} のみ。Holdings Group は一般語
    assert pc.name_match_rate(["Acme Holdings Group"], "Acme") == 1.0
    assert pc.name_match_rate(["Acme Holdings Group"], "Holdings Group") == 0.0


def test_name_match_rate_all_generic_counts_all_words():
    assert pc.name_match_rate(["The Company"], "The") == 0.5


def test_name_match_rate_max_over_names():
    assert pc.name_match_rate(["Zeta Omega", "Acme Corp"], "Acme Corporation") == 1.0


def test_name_match_rate_duplicate_words_are_set():
    assert pc.name_match_rate(["Foo Foo Bar"], "Foo") == 0.5


@pytest.mark.parametrize("sec,yahoo", [
    ("A B C D E", "A B C X Y"),                       # 3/5
    ("A B C D E F G H I J", "A B C D E F X Y Z W"),   # 6/10
    ("A B C D E F G H I J K L M N O", "A B C D E F G H I X Y Z W V U"),  # 9/15
])
def test_name_match_rate_threshold_exactly(sec, yahoo):
    r = pc.name_match_rate([sec], yahoo)
    assert r == pc.NAME_MATCH_MIN
    assert r >= pc.NAME_MATCH_MIN   # 浮動小数で割れない


def test_name_match_rate_below_threshold():
    assert pc.name_match_rate(["A B C D E"], "A B X Y Z") < pc.NAME_MATCH_MIN       # 2/5 = 0.4
    r = pc.name_match_rate(["A B C D E F G"], "A B C D X Y Z")                     # 4/7
    assert r == pytest.approx(4 / 7) and r < pc.NAME_MATCH_MIN


@pytest.mark.parametrize("sec,yahoo", [
    (["Acme"], ""), (["Acme"], None), ([], "Acme"), (["", None, "&&&"], "Acme"),
])
def test_name_match_rate_empty_cases(sec, yahoo):
    assert pc.name_match_rate(sec, yahoo) == 0.0


def test_name_match_rate_skips_empty_names_but_uses_others():
    assert pc.name_match_rate(["", None, "Acme"], "Acme") == 1.0


# ---------- parse_series ----------

def test_parse_series_normal():
    d = [date(2011, 4, 28), date(2011, 4, 29)]
    body = body_of(d, [10.0, 11.0], {"instrumentType": "EQUITY", "gmtoffset": 0})
    body["chart"]["result"][0]["indicators"]["adjclose"] = [{"adjclose": [9.0, 10.0]}]
    s, why = pc.parse_series(body)
    assert why == "" and s["dates"] == d and s["close"] == [10.0, 11.0] and s["adj"] == [9.0, 10.0]
    assert s["meta"]["instrumentType"] == "EQUITY"


def test_parse_series_gmtoffset_shifts_local_date():
    body = {"chart": {"result": [{"meta": {"gmtoffset": -18000},
                                  "timestamp": [ts_of(date(2011, 4, 29), 2)],
                                  "indicators": {"quote": [{"close": [1.0]}]}}]}}
    s, _ = pc.parse_series(body)
    assert s["dates"] == [date(2011, 4, 28)]


@pytest.mark.parametrize("meta", [{}, {"gmtoffset": None}])
def test_parse_series_gmtoffset_missing_or_none_is_zero(meta):
    body = {"chart": {"result": [{"meta": meta, "timestamp": [ts_of(date(2011, 4, 29), 2)],
                                  "indicators": {"quote": [{"close": [1.0]}]}}]}}
    s, _ = pc.parse_series(body)
    assert s["dates"] == [date(2011, 4, 29)]


def test_parse_series_adjclose_missing_and_none_close_kept():
    s, _ = pc.parse_series(body_of([date(2011, 4, 28), date(2011, 4, 29)], [None, 5.0]))
    assert s["adj"] == [None, None] and s["close"] == [None, 5.0]


@pytest.mark.parametrize("body", [None, {}])
def test_parse_series_empty_body(body):
    assert pc.parse_series(body) == (None, "no_result:empty")


def test_parse_series_error_code():
    body = {"chart": {"result": None, "error": {"code": "Not Found", "description": "x"}}}
    assert pc.parse_series(body) == (None, "no_result:Not Found")


def test_parse_series_no_timestamps():
    body = {"chart": {"result": [{"meta": {}, "timestamp": [], "indicators": {}}]}}
    assert pc.parse_series(body) == (None, "no_timestamps")


# ---------- last_bar_index ----------

def test_last_bar_index():
    ds = [date(2011, 1, 3), date(2011, 1, 5), date(2011, 1, 7)]
    assert pc.last_bar_index([], date(2011, 1, 1)) == -1
    assert pc.last_bar_index(ds, date(2011, 1, 2)) == -1
    assert pc.last_bar_index(ds, date(2011, 1, 5)) == 1
    assert pc.last_bar_index(ds, date(2011, 1, 6)) == 1
    assert pc.last_bar_index(ds, date(2012, 1, 1)) == 2
    assert pc.last_bar_index(ds, date(2011, 1, 3)) == 0


def test_last_bar_index_duplicate_dates_returns_last():
    ds = [date(2011, 1, 3), date(2011, 1, 5), date(2011, 1, 5), date(2011, 1, 7)]
    assert pc.last_bar_index(ds, date(2011, 1, 5)) == 2


# ---------- check_series / classify ----------

def good_series(**kw):
    meta = {"instrumentType": "EQUITY", "longName": "Acme Corp"}
    meta.update(kw)
    return ser([date(2010, 1, 4), F - timedelta(days=1), F + timedelta(days=3)], **meta)


def test_check_series_all_pass():
    c = pc.check_series(good_series(), ["Acme Corporation"], F)
    assert c["equity"] and c["start_ok"] and c["name_ok"] and c["bar_ok"] and c["next_bar"]
    assert c["name_rate"] == 1.0 and c["form_close"] == 1.0
    assert pc.classify(c) == ""


def test_check_series_start_boundary():
    on = pc.check_series(ser([F, F + timedelta(days=1)], instrumentType="EQUITY", longName="Acme"), ["Acme"], F)
    assert on["start_ok"] is True and on["bar_ok"] is True
    after = pc.check_series(ser([F + timedelta(days=1)], instrumentType="EQUITY", longName="Acme"), ["Acme"], F)
    assert after["start_ok"] is False
    assert pc.classify(after) == "start_after_formation"


def test_check_series_etf_and_missing_type_not_equity():
    assert pc.check_series(good_series(instrumentType="ETF"), ["Acme"], F)["equity"] is False
    s = ser([date(2010, 1, 4)], longName="Acme")
    assert pc.check_series(s, ["Acme"], F)["equity"] is False
    assert pc.classify(pc.check_series(s, ["Acme"], F)) == "not_equity"


def test_check_series_longname_preferred_then_shortname():
    s = good_series(longName="Zzz Qqq", shortName="Acme")
    assert pc.check_series(s, ["Acme"], F)["name_rate"] == 0.0
    s = good_series(longName="", shortName="Acme")
    assert pc.check_series(s, ["Acme"], F)["name_rate"] == 1.0


def test_check_series_bar_gap_boundary():
    g = pc.FORM_BAR_MAX_GAP_DAYS
    ok = ser([F - timedelta(days=g)], instrumentType="EQUITY", longName="Acme")
    ng = ser([F - timedelta(days=g + 1)], instrumentType="EQUITY", longName="Acme")
    assert pc.check_series(ok, ["Acme"], F)["bar_ok"] is True
    c = pc.check_series(ng, ["Acme"], F)
    assert c["bar_ok"] is False and c["form_close"] is None and pc.classify(c) == "no_bar_near_formation"


def test_check_series_none_close_does_not_walk_back():
    s = ser([F - timedelta(days=3), F - timedelta(days=1)], [5.0, None], instrumentType="EQUITY", longName="Acme")
    c = pc.check_series(s, ["Acme"], F)
    assert c["bar_ok"] is False and c["form_close"] is None


def test_check_series_next_bar_flag():
    s = ser([F - timedelta(days=1)], instrumentType="EQUITY", longName="Acme")
    assert pc.check_series(s, ["Acme"], F)["next_bar"] is False
    assert pc.check_series(good_series(), ["Acme"], F)["next_bar"] is True


def test_check_series_name_threshold_exactly():
    s = ser([F - timedelta(days=1)], instrumentType="EQUITY", longName="A B C X Y")
    assert pc.check_series(s, ["A B C D E"], F)["name_ok"] is True
    s = ser([F - timedelta(days=1)], instrumentType="EQUITY", longName="A B X Y Z")
    assert pc.check_series(s, ["A B C D E"], F)["name_ok"] is False


def test_check_series_short_close_list_does_not_raise():
    s = ser([F - timedelta(days=2), F - timedelta(days=1)], [5.0], instrumentType="EQUITY", longName="Acme")
    c = pc.check_series(s, ["Acme"], F)    # i=1 だが close は 1 要素
    assert c["bar_ok"] is False and c["form_close"] is None
    s0 = ser([F - timedelta(days=1)], [], instrumentType="EQUITY", longName="Acme")
    assert pc.check_series(s0, ["Acme"], F)["bar_ok"] is False


def test_classify_priority_order():
    assert pc.classify(chk(equity=False, start_ok=False, name_ok=False, bar_ok=False)) == "not_equity"
    assert pc.classify(chk(start_ok=False, name_ok=False, bar_ok=False)) == "start_after_formation"
    assert pc.classify(chk(name_ok=False, bar_ok=False)) == "name_mismatch"
    assert pc.classify(chk(bar_ok=False)) == "no_bar_near_formation"
    assert pc.classify(chk()) == ""


# ---------- ended_early ----------

@pytest.mark.parametrize("years,E", [(5, E5), (10, E10)])
def test_ended_early_boundaries(years, E):
    g = pc.END_GRACE_DAYS
    end = E + timedelta(days=5000)
    assert pc.ended_early(ser([E - timedelta(days=g)]), F, years, end) is False
    assert pc.ended_early(ser([E - timedelta(days=g + 1)]), F, years, end) is True
    assert pc.ended_early(ser([E]), F, years, end) is False
    assert pc.ended_early(ser([E + timedelta(days=100)]), F, years, end) is False


@pytest.mark.parametrize("years,E", [(5, E5), (10, E10)])
def test_ended_early_horizon_vs_data_end(years, E):
    s = ser([E - timedelta(days=100)])
    assert pc.ended_early(s, F, years, E) is True                            # data_end == 評価日 -> 判定する
    assert pc.ended_early(s, F, years, E - timedelta(days=1)) is None        # 翌日未到達


# ---------- choose_ticker / group_tickers / sec_name_list ----------

def test_choose_ticker():
    assert pc.choose_ticker(["BRK.B", "BRK.A"]) == "BRK.A"
    assert pc.choose_ticker(["zz", "AA"]) == "AA"      # 辞書順（大文字が小文字より前）
    assert pc.choose_ticker([]) is None and pc.choose_ticker(None) is None


def test_group_tickers():
    rows = [[1, "A Corp", "AAA", "Nasdaq"], ["2", "B Inc", "BBB", "NYSE"],
            [1, "A Corp Class B", "AAB", "Nasdaq"], [1, "A Corp dup", "AAA", "NYSE"]]
    g = pc.group_tickers(rows)
    assert g == {1: {"name": "A Corp", "tickers": ["AAA", "AAB"]}, 2: {"name": "B Inc", "tickers": ["BBB"]}}
    assert pc.group_tickers([]) == {}


def test_sec_name_list():
    sub = {"name": "New Name", "formerNames": [{"name": "Old One"}, {"name": None}, {}, {"name": "Old Two"}]}
    assert pc.sec_name_list(sub, "Title") == ["Title", "New Name", "Old One", "Old Two"]
    assert pc.sec_name_list(None, "Title") == ["Title"]
    assert pc.sec_name_list(None, "") == [] and pc.sec_name_list(None, None) == []
    assert pc.sec_name_list({"name": None, "formerNames": None}, None) == []


# ---------- pick_eps ----------

END = date(2010, 12, 31)


def test_pick_eps_basic_and_filed_boundary():
    assert pc.pick_eps([fact(filed="2011-04-30", val=1.5)], END, F) == 1.5
    assert pc.pick_eps([fact(filed="2011-05-01", val=1.5)], END, F) is None
    assert pc.pick_eps([], END, F) is None


def test_pick_eps_amendment_wins_if_not_after_F():
    facts = [fact(filed="2011-03-01", val=1.0), fact(form="10-K/A", filed="2011-04-01", val=2.0)]
    assert pc.pick_eps(facts, END, F) == 2.0
    assert pc.pick_eps(list(reversed(facts)), END, F) == 2.0
    late = [fact(filed="2011-03-01", val=1.0), fact(form="10-K/A", filed="2011-05-02", val=2.0)]
    assert pc.pick_eps(late, END, F) == 1.0


def test_pick_eps_same_filed_tie_last_in_list_wins():
    facts = [fact(val=1.0), fact(val=2.0)]
    assert pc.pick_eps(facts, END, F) == 2.0       # 現状固定: >= なので後勝ち


@pytest.mark.parametrize("shift,expected", [(16, 1.0), (-16, 1.0), (17, None), (-17, None)])
def test_pick_eps_end_tolerance(shift, expected):
    e = END + timedelta(days=shift)
    f = fact(end=e.isoformat(), start=(e - timedelta(days=364)).isoformat(), val=1.0)
    assert pc.pick_eps([f], END, F) == expected


@pytest.mark.parametrize("days,expected", [(330, 1.0), (329, None), (400, 1.0), (401, None), (90, None)])
def test_pick_eps_duration(days, expected):
    f = fact(start=(END - timedelta(days=days)).isoformat(), val=1.0)
    assert pc.pick_eps([f], END, F) == expected


def test_pick_eps_forms():
    assert pc.pick_eps([fact(form="10-Q")], END, F) is None
    f = fact()
    del f["form"]
    assert pc.pick_eps([f], END, F) is None
    assert pc.pick_eps([fact(form="10-KT", val=3.0)], END, F) == 3.0


def test_pick_eps_skips_broken_facts():
    broken = []
    for key in ("end", "start", "filed"):
        f = fact(val=9.0)
        del f[key]
        broken.append(f)
    broken.append(fact(filed="not-a-date", val=9.0))
    assert pc.pick_eps(broken + [fact(val=1.0)], END, F) == 1.0


@pytest.mark.parametrize("key", ["end", "start", "filed"])
@pytest.mark.parametrize("bad", [None, 20101231])
def test_pick_eps_skips_none_and_numeric_dates(key, bad):
    f = fact(val=9.0)
    f[key] = bad
    assert pc.pick_eps([f, fact(val=1.0)], END, F) == 1.0
    assert pc.pick_eps([f], END, F) is None


def test_pick_eps_zero_and_negative_kept():
    assert pc.pick_eps([fact(val=0)], END, F) == 0
    assert pc.pick_eps([fact(val=-1.25)], END, F) == -1.25


# ---------- summarize_cohort ----------

def ev_of(series=True, c=None, eps=None, ended=None):
    return {"series": object() if series else None, "chk": c, "eps": eps,
            "ended": ended or {5: False, 10: None}}


def test_summarize_cohort_hand_calc():
    sets = {"pop": {i: date(2010, 12, 31) for i in range(1, 11)}, "a_pass": set(range(1, 10))}
    ticker_map = {i: {"name": "n", "tickers": ["T%d" % i]} for i in range(1, 9)}
    ticker_map[2]["tickers"] = ["T2", "T2B"]
    ticker_map[99] = {"name": "x", "tickers": ["X"]}     # 母集団外
    evaluated = {
        1: ev_of(series=False),
        2: ev_of(c=chk(equity=False, start_ok=False, name_ok=False)),
        3: ev_of(c=chk(start_ok=False, name_ok=False)),
        4: ev_of(c=chk(name_ok=False, bar_ok=False)),
        5: ev_of(c=chk(bar_ok=False)),
        6: ev_of(c=chk(next_bar=True), eps=2.0, ended={5: True, 10: None}),
        7: ev_of(c=chk(next_bar=False), eps=0, ended={5: False, 10: None}),
        8: ev_of(c=chk(next_bar=True), eps=None, ended={5: False, 10: None}),
    }
    r = pc.summarize_cohort(2011, sets, ticker_map, evaluated, date(2017, 1, 1))
    assert (r["cohort_year"], r["formation_date"]) == (2011, "2011-04-30")
    assert (r["n_population"], r["n_population_with_ticker"]) == (10, 8)
    assert (r["n_a_pass"], r["n_a_no_ticker"], r["n_a_with_ticker"], r["n_a_multi_ticker"]) == (9, 1, 8, 1)
    assert (r["n_yahoo_series"], r["n_yahoo_fail"]) == (7, 1)
    # n_fail_* は重複計上
    assert (r["n_fail_not_equity"], r["n_fail_start_after_formation"], r["n_fail_name_mismatch"]) == (1, 2, 3)
    # n_first_fail_* は先頭の 1 つだけ
    assert (r["n_first_fail_not_equity"], r["n_first_fail_start_after_formation"],
            r["n_first_fail_name_mismatch"], r["n_no_bar_near_formation"]) == (1, 1, 1, 1)
    assert r["n_priced"] == 3 and r["n_unjudged"] == 6                  # 9 - 3
    assert r["unjudged_rate"] == pytest.approx(6 / 9)                   # 分母は A 通過数
    assert r["n_continues_after_formation"] == 2
    assert r["n_priced_eps_positive"] == 1                              # eps=0・None は数えない
    assert r["h5_reached"] == 1 and r["n_ended_early_5y"] == 1
    assert r["ended_early_rate_5y"] == pytest.approx(1 / 3)
    assert r["h10_reached"] == 0 and r["n_ended_early_10y"] == "" and r["ended_early_rate_10y"] == ""
    assert set(r) <= set(pc.OUT_FIELDS)


def priced_one_set():
    sets = {"pop": {1: END}, "a_pass": {1}}
    tm = {1: {"name": "n", "tickers": ["T"]}}
    ev = {1: ev_of(c=chk(), ended={5: True, 10: True})}
    return sets, tm, ev


def test_summarize_cohort_horizon_boundary_5y():
    sets, tm, ev = priced_one_set()
    r = pc.summarize_cohort(2011, sets, tm, ev, E5)
    assert r["h5_reached"] == 1 and r["n_ended_early_5y"] == 1 and r["ended_early_rate_5y"] == 1.0
    r = pc.summarize_cohort(2011, sets, tm, ev, E5 - timedelta(days=1))
    assert r["h5_reached"] == 0 and r["n_ended_early_5y"] == "" and r["ended_early_rate_5y"] == ""


def test_summarize_cohort_horizon_boundary_10y():
    sets, tm, ev = priced_one_set()
    r = pc.summarize_cohort(2011, sets, tm, ev, E10)
    assert r["h10_reached"] == 1 and r["ended_early_rate_10y"] == 1.0
    r = pc.summarize_cohort(2011, sets, tm, ev, E10 - timedelta(days=1))
    assert r["h10_reached"] == 0 and r["ended_early_rate_10y"] == ""


def test_summarize_cohort_no_a_pass():
    r = pc.summarize_cohort(2011, {"pop": {1: END}, "a_pass": set()}, {1: {"name": "n", "tickers": ["T"]}}, {}, E5)
    assert r["n_a_pass"] == 0 and r["unjudged_rate"] == "" and r["n_unjudged"] == 0 and r["n_priced"] == 0
    assert r["h5_reached"] == 1 and r["n_ended_early_5y"] == "" and r["ended_early_rate_5y"] == ""


def test_summarize_cohort_priced_zero_ended_blank():
    sets = {"pop": {1: END}, "a_pass": {1}}
    tm = {1: {"name": "n", "tickers": ["T"]}}
    r = pc.summarize_cohort(2011, sets, tm, {1: ev_of(c=chk(bar_ok=False))}, E5)
    assert r["n_priced"] == 0 and r["unjudged_rate"] == 1.0
    assert r["h5_reached"] == 1 and r["n_ended_early_5y"] == "" and r["ended_early_rate_5y"] == ""


# ---------- reuse_row ----------

def reuse(series, names=("Acme Corp",), is_reuse=False):
    return pc.reuse_row("L", F, is_reuse, "TKR", series, list(names))


def test_reuse_row_normal_stock_not_detected():
    s = ser([date(2005, 1, 3), F - timedelta(days=1)], instrumentType="EQUITY", longName="Acme Corp")
    r = reuse(s)
    assert (r["cond1_equity"], r["cond2_start_le_formation"], r["cond3_name_ok"], r["detected"]) == (1, 1, 1, 0)
    assert r["cond3_name_match_rate"] == 1.0 and r["series_start"] == "2005-01-03"
    assert r["as_expected"] == 1 and r["expected_detected"] == 0 and r["formation_date"] == "2011-04-30"
    assert set(r) == set(pc.REUSE_FIELDS)


def test_reuse_row_etf_detected():
    s = ser([date(2005, 1, 3)], instrumentType="ETF", longName="Acme Corp")
    r = reuse(s, is_reuse=True)
    assert r["cond1_equity"] == 0 and r["detected"] == 1 and r["as_expected"] == 1


def test_reuse_row_start_after_formation():
    s = ser([F + timedelta(days=1)], instrumentType="EQUITY", longName="Acme Corp")
    r = reuse(s)
    assert r["cond2_start_le_formation"] == 0 and r["detected"] == 1 and r["as_expected"] == 0


def test_reuse_row_name_threshold_exactly():
    s = ser([date(2005, 1, 3)], instrumentType="EQUITY", longName="A B C X Y")
    r = reuse(s, names=["A B C D E"])
    assert r["cond3_name_ok"] == 1 and r["detected"] == 0


def test_reuse_row_series_none():
    r = reuse(None, is_reuse=True)
    assert r["detected"] == 1 and r["as_expected"] == 1 and r["series_start"] == ""
    for k in ("instrument_type", "cond1_equity", "cond2_start_le_formation", "cond3_name_match_rate", "cond3_name_ok"):
        assert r[k] == ""


def test_reuse_row_bar_ok_not_used_for_detection():
    s = ser([date(2005, 1, 3), date(2005, 1, 4)], instrumentType="EQUITY", longName="Acme Corp")  # F の直前足が遠い
    assert pc.check_series(s, ["Acme Corp"], F)["bar_ok"] is False
    assert reuse(s)["detected"] == 0


# ---------- fmt / target_ciks / safe_name ----------

def test_fmt():
    assert pc.fmt(2 / 3) == "0.6667" and pc.fmt(1.0) == "1.0000"
    assert pc.fmt(3) == 3 and pc.fmt("") == "" and pc.fmt("x") == "x"


def test_target_ciks_union_with_ticker_sorted():
    sets = {2011: {"a_pass": {5, 1, 8}}, 2012: {"a_pass": {3, 5}}}
    assert pc.target_ciks(sets, {1: {}, 3: {}, 5: {}, 7: {}}) == [1, 3, 5]
    assert pc.target_ciks({}, {1: {}}) == []


def test_safe_name():
    assert pc.safe_name("BRK/B") == "BRK_B"
    assert pc.safe_name("BRK.B-x_1") == "BRK.B-x_1"


# ---------- 読み書き ----------

@pytest.mark.parametrize("fn", ["x.json", "sub/x.json.gz"])
def test_save_load_json_roundtrip(tmp_path, fn):
    p = str(tmp_path / fn)
    obj = {"a": [1, 2.5, None], "名前": "値"}
    pc.save_json(p, obj)
    assert pc.load_json(p) == obj
    assert not os.path.exists(p + ".part")
    if p.endswith(".gz"):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            assert json.load(f) == obj


def test_load_json_missing(tmp_path):
    assert pc.load_json(str(tmp_path / "nope.json")) is None


def test_load_ticker_map(tmp_path):
    assert pc.load_ticker_map(str(tmp_path)) == {}
    pc.save_json(str(tmp_path / "tickers.json"), {"data": [[1, "A", "AAA", "x"], [1, "A", "AAB", "x"]]})
    assert pc.load_ticker_map(str(tmp_path)) == {1: {"name": "A", "tickers": ["AAA", "AAB"]}}


def test_load_series(tmp_path):
    pdir = str(tmp_path)
    assert pc.load_series(pdir, "AAA") == (None, "not_fetched")
    pc.save_json(os.path.join(pdir, "BRK_B.json.gz"), {"_http": 200, "body": body_of([date(2011, 4, 29)])})
    s, why = pc.load_series(pdir, "BRK/B")
    assert why == "" and s["dates"] == [date(2011, 4, 29)]
    pc.save_json(os.path.join(pdir, "ZZ.json.gz"), {"_http": 404, "body": {"chart": {"result": None, "error": {"code": "Not Found"}}}})
    assert pc.load_series(pdir, "ZZ") == (None, "no_result:Not Found")


def test_evaluate_cik_not_fetched(tmp_path):
    tm = {5: {"name": "Acme Corp", "tickers": ["ZZ", "AA"]}}
    e = pc.evaluate_cik(5, tm, str(tmp_path / "c"), str(tmp_path / "p"), 2011, date(2017, 1, 1))
    assert e["ticker"] == "AA" and e["series"] is None and e["fail"] == "not_fetched"
    assert e["chk"] is None and e["eps"] is None and e["ended"] == {}


def test_evaluate_cik_with_series_and_submissions(tmp_path):
    cache, prices = str(tmp_path / "c"), str(tmp_path / "p")
    tm = {5: {"name": "Zzz Qqq", "tickers": ["ZZ", "AA"]}}
    dates = [date(2010, 1, 4), date(2011, 4, 29), date(2016, 4, 29)]
    pc.save_json(os.path.join(prices, "AA.json.gz"),
                 {"_http": 200, "body": body_of(dates, meta={"instrumentType": "EQUITY", "longName": "Old Name Corp"})})
    pc.save_json(os.path.join(cache, "submissions", "CIK%010d.json" % 5), {"name": "Foo", "formerNames": [{"name": "Old Name"}]})
    e = pc.evaluate_cik(5, tm, cache, prices, 2011, date(2017, 1, 1))
    assert e["fail"] == "" and e["chk"]["name_ok"] and pc.classify(e["chk"]) == ""
    assert e["ended"] == {5: False, 10: None}


def test_attach_eps(tmp_path):
    cache = str(tmp_path)
    ev = {"eps": None}
    pc.attach_eps(ev, 7, cache, F, END)
    assert ev["eps"] is None
    pc.save_json(os.path.join(cache, "eps", "CIK%010d.json" % 7), {"units": {"USD/shares": [fact(val=1.25)]}})
    pc.attach_eps(ev, 7, cache, F, END)
    assert ev["eps"] == 1.25
    pc.save_json(os.path.join(cache, "eps", "CIK%010d.json" % 8), {"_http": 404})
    ev8 = {"eps": 3}
    pc.attach_eps(ev8, 8, cache, F, END)
    assert ev8["eps"] is None


# ---------- run_compute ----------

def build_env(tmp_path, a_pass, pop_ciks=(1, 2, 3, 4), with_prices=True, prices_fetched="2017-01-01"):
    cache, pre, prices = tmp_path / "pc", tmp_path / "pre", tmp_path / "pr"
    cache.mkdir(exist_ok=True)
    if prices_fetched:
        pc.save_json(str(cache / "meta.json"), {"prices_fetched": prices_fetched})
    pc.save_json(str(cache / "tickers.json"),
                 {"data": [[1, "Alpha Corp", "AAA", "x"], [2, "Beta Inc", "BBB", "x"], [4, "Delta", "DDD", "x"]]})
    pc.save_json(str(cache / "eps" / ("CIK%010d.json" % 1)), {"units": {"USD/shares": [fact(val=2.0)]}})
    if with_prices:
        d = [date(2010, 6, 1), date(2011, 4, 29), date(2011, 5, 2)]
        pc.save_json(str(prices / "AAA.json.gz"),
                     {"_http": 200, "body": body_of(d, meta={"instrumentType": "EQUITY", "longName": "Alpha Corp"})})
    sets = {2011: {"pop": {c: END for c in pop_ciks}, "a_pass": set(a_pass)}}
    args = argparse.Namespace(cache=str(cache), prereg_cache=str(pre), prices=str(prices),
                              out=str(tmp_path / "o.csv"), reuse_out=str(tmp_path / "r.csv"))
    return args, sets


def patch(monkeypatch, sets):
    monkeypatch.setattr(pc, "load_cohort_sets", lambda _c: sets)
    monkeypatch.setattr(pas, "COHORT_YEARS", [2011])


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_run_compute_hand_calc_and_headers(tmp_path, monkeypatch):
    a, sets = build_env(tmp_path, {1, 2, 3})
    patch(monkeypatch, sets)
    assert pc.run_compute(a) == 0
    rows = read_csv(a.out)
    assert len(rows) == 1
    r = rows[0]
    # pop 4（ticker あり 1,2,4 -> 3）、A 通過 {1,2,3}: ticker なし 1 件（3）、あり 2 件（1,2）、1 は取得済み・2 は未取得
    assert (r["n_population"], r["n_population_with_ticker"], r["n_a_pass"]) == ("4", "3", "3")
    assert (r["n_a_no_ticker"], r["n_a_with_ticker"], r["n_a_multi_ticker"]) == ("1", "2", "0")
    assert (r["n_yahoo_series"], r["n_yahoo_fail"], r["n_priced"], r["n_unjudged"]) == ("1", "1", "1", "2")
    assert r["unjudged_rate"] == "0.6667"
    assert (r["n_continues_after_formation"], r["n_priced_eps_positive"]) == ("1", "1")
    assert (r["h5_reached"], r["n_ended_early_5y"], r["ended_early_rate_5y"]) == ("1", "1", "1.0000")
    assert (r["h10_reached"], r["n_ended_early_10y"], r["ended_early_rate_10y"]) == ("0", "", "")
    with open(a.out, encoding="utf-8") as f:
        assert next(csv.reader(f)) == pc.OUT_FIELDS
    with open(a.reuse_out, encoding="utf-8") as f:
        assert next(csv.reader(f)) == pc.REUSE_FIELDS
    assert len(read_csv(a.reuse_out)) == len(pc.KNOWN_CASES) * len(pc.KNOWN_FORMATION_DATES)
    detail = read_csv(os.path.join(a.cache, "detail.csv"))
    assert [(d["cik"], d["yahoo"]) for d in detail] == [("1", "ok"), ("2", "not_fetched")]


def test_run_compute_reproducible_bytes(tmp_path, monkeypatch):
    a, sets = build_env(tmp_path, {1, 2, 3})
    patch(monkeypatch, sets)
    pc.run_compute(a)
    first = (open(a.out, "rb").read(), open(a.reuse_out, "rb").read(),
             open(os.path.join(a.cache, "detail.csv"), "rb").read())
    a.out, a.reuse_out = str(tmp_path / "o2.csv"), str(tmp_path / "r2.csv")
    pc.run_compute(a)
    second = (open(a.out, "rb").read(), open(a.reuse_out, "rb").read(),
              open(os.path.join(a.cache, "detail.csv"), "rb").read())
    assert first == second


def test_run_compute_requires_prices_fetched(tmp_path, monkeypatch):
    a, sets = build_env(tmp_path, {1}, prices_fetched=None)
    patch(monkeypatch, sets)
    with pytest.raises(SystemExit):
        pc.run_compute(a)
    pc.save_json(os.path.join(a.cache, "meta.json"), {"other": 1})
    with pytest.raises(SystemExit):
        pc.run_compute(a)


def test_run_compute_no_target_ciks_writes_header_only_detail(tmp_path, monkeypatch):
    a, sets = build_env(tmp_path, {3}, with_prices=False)     # A 通過は ticker なしの 3 のみ
    patch(monkeypatch, sets)
    assert pc.run_compute(a) == 0
    r = read_csv(a.out)[0]
    assert r["n_a_pass"] == "1" and r["n_a_with_ticker"] == "0" and r["n_priced"] == "0" and r["unjudged_rate"] == "1.0000"
    with open(os.path.join(a.cache, "detail.csv"), encoding="utf-8") as f:
        lines = f.read().splitlines()
    assert len(lines) == 1 and lines[0].split(",")[:3] == ["cohort_year", "cik", "ticker"]
