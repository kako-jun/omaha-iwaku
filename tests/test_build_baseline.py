"""scripts/build_baseline.py の純粋関数と副作用の境界のテスト。観点表（正常系 / 境界 / 異常系）。

ref_year（決算期間の中点を含む暦年。期末の 182 日前の暦年）
  正常: 12 月決算は同年、AAPL 型(9 月末)は同年、KR 型(2 月初)は前年、V 型(9 月末)は同年
  境界: 12/31 と 1/1 の期末、52/53 週の年初期末（1/3・1/2 は前年）、中点が暦年をまたぐ日（6/30 は前年・7/1 は当年）、うるう年
duration_frame / instant_frames / frame_url
  正常: CY{年}、前年 Q4〜翌年 Q1 の 6 本、URL にタグと期間
parse_frame
  正常: cik・val・end・entityName の取り出し、cik/val が文字列でも数に直す、entityName 無しは ""
  境界: data が空配列、必須キー欠落の行だけ飛ばす、val が null の行を飛ばす、cik が数にならない行を飛ばす
  異常: 不正 JSON、空文字、None、S3 の XML エラー、トップが配列、data が無い、data が null / 数値（例外にせず {}）
instant_map
  正常: (cik, end) -> val、複数フレームを合流
  境界: 同じキーは先のフレームを残す、空
build_universe
  正常: NetIncomeLoss 優先・無ければ ProfitLoss、純資産は StockholdersEquity 優先・無ければ代替タグ、総資産を同じ期末日で突き合わせ
  境界: 純資産 0 は nonpositive_equity、負も同様、1 件目の純資産タグが 0 以下なら代替タグへ落とさない（先勝ち）
        期末日が違う純資産は突き合わせない（no_equity_match）、総資産の期末日違いは None、赤字は ok（ROE は負）
  異常: 純利益フレームが空、ProfitLoss にしか無い提出者
winsorize / roe_of
  正常: ±1 でクリップ、範囲内は不変、純資産が極小で ROE が巨大でも ±1
  境界: ちょうど ±1、赤字の ROE は負、status が ok 以外は None
distributions
  正常: 昇順・ウィンザー化後・件数の内訳（no_equity_match / nonpositive_equity / no_assets）
  境界: 総資産がちょうど閾値は大企業に入る、総資産なしは全体にだけ入る、空の universe は全部 0
midrank_percentile
  正常: 手計算（[1,2,3] で 2 -> 1/3）、同値は半分と数える、自分を含まない扱い
  境界: 最小は 0、最大は (n-1)/n（1 にならない）、分布外で全体より大きい値は自分を含まなければ 1、
        空 -> None、1 件、全部同値、ウィンザー化で ±100% に張り付いた者同士の同値
  整合: 位置ごとの分位が percentile_array（compare_baseline）と一致
cik_of
  正常: companyfacts URL、先頭ゼロ除去
  境界: ゼロだけ、桁の多い CIK、クエリ付き
  異常: None / 空 / CIK を含まない URL
eligible
  正常: 通る行は (True, "")
  境界: window_start がちょうど 2010-01-01、2009-12-31、roe が "0"（欠損ではない）
  異常: bad_window_start（キー無し・形式違い）、out_of_range_pre2010、exp1_roe_empty（空・空白）、no_cik、no_fy_end（空・空白・キー無し）
        複数該当時は先に判定する理由が出る
fmt
  正常: float は桁指定、整数・文字列はそのまま、None は ""
build_row
  正常: ok 行の各列（roe_frames・roe_diff・pct_all・pct_large・n_*）が手計算と一致
  境界: ROE が巨大（ウィンザー化後の分位と、未ウィンザー化の roe_frames）、同値の銘柄の分位、総資産ちょうど閾値
  異常: 対象外は理由だけ（ref_year 空）、not_in_frames_net_income、no_equity_match / nonpositive_equity、
        missing_reason_large の no_assets / below_size_threshold（全体の分位は出る）
fetch / load_frame（ネットワークは使わず subprocess を差し替える）
  正常: .cache にあれば取得しない、取得した JSON をキャッシュに保存
  異常: 取得失敗・XML エラーは RuntimeError でキャッシュを書かない、load_frame は {} に落とす
main
  正常: 合成の universe で CSV 出力（列・行数・対象外の理由）。外部取得なし
スモーク: 本物の data/baseline_roe_percentiles.csv の列・値域・実験1との整合（許容差つき）。
  .cache の frames が揃う環境でだけ、再計算した CSV が data と一致するか確認（無ければ skip）
"""
import csv
import json
import os
import random
from datetime import date

import pytest

import build_baseline as bb
import compare_baseline as cb

ROOT = bb.ROOT
REAL_OUT = os.path.join(ROOT, "data", "baseline_roe_percentiles.csv")
REAL_HOLDINGS = os.path.join(ROOT, "data", "holdings.csv")


def ni(val, end="2015-12-31", name="X"):
    return {"val": val, "end": end, "name": name}


def make_universe():
    """手計算用。2015-12-31 期末の 7 社。"""
    e = "2015-12-31"
    ni_frames = [{
        1: ni(10, name="A"), 2: ni(20, name="B"), 3: ni(-10, name="C"), 4: ni(50, name="D"),
        5: ni(5, name="E"), 6: ni(5, name="F"), 7: ni(5, name="G"),
    }]
    eq_maps = [{(1, e): 100, (2, e): 100, (3, e): 100, (4, e): 10, (5, e): 0, (7, e): 50}]
    assets = {(1, e): 3e9, (2, e): 1e9, (3, e): 5e9, (4, e): 2e9}
    return bb.build_universe(ni_frames, eq_maps, assets)


def holding(**kw):
    h = {"ticker": "T", "name": "Test", "window_start": "2015-01-01", "fy_end": "2015-12-31", "roe": "0.1",
         "financials_source_url": "https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json"}
    h.update(kw)
    return h


# ---------- ref_year ----------

@pytest.mark.parametrize("fy_end,expected", [
    (date(2015, 12, 31), 2015),   # 12 月決算
    (date(2015, 9, 26), 2015),    # AAPL 型
    (date(2019, 2, 2), 2018),     # KR 型（1〜3 月期末は前年）
    (date(2010, 9, 30), 2010),    # V 型
    (date(2016, 1, 2), 2015),     # 52/53 週: 年初の期末は前年
    (date(2015, 1, 3), 2014),
    (date(2016, 6, 30), 2015),    # 中点が 12/31 → 前年
    (date(2016, 7, 1), 2016),     # 中点が 1/1 → 当年
    (date(2016, 1, 1), 2015),
    (date(2016, 2, 29), 2015),    # うるう日
])
def test_ref_year(fy_end, expected):
    assert bb.ref_year(fy_end) == expected


# ---------- フレーム名・URL ----------

def test_frame_names_and_url():
    assert bb.duration_frame(2015) == "CY2015"
    assert bb.instant_frames(2015) == ["CY2014Q4I", "CY2015Q1I", "CY2015Q2I", "CY2015Q3I", "CY2015Q4I", "CY2016Q1I"]
    url = bb.frame_url("Assets", "CY2015Q4I")
    assert url.endswith("/us-gaap/Assets/USD/CY2015Q4I.json") and url.startswith("https://data.sec.gov/")


# ---------- parse_frame ----------

def frame_text(entries):
    return json.dumps({"data": entries})


def test_parse_frame_normal_and_coercion():
    t = frame_text([{"cik": 1, "val": 10, "end": "2015-12-31", "entityName": "A"},
                    {"cik": "2", "val": "1.5", "end": "2015-12-31"}])
    r = bb.parse_frame(t)
    assert r[1] == {"val": 10.0, "end": "2015-12-31", "name": "A"}
    assert r[2] == {"val": 1.5, "end": "2015-12-31", "name": ""}


def test_parse_frame_skips_bad_rows_only():
    t = frame_text([{"cik": 1, "val": 1, "end": "e"},
                    {"val": 1, "end": "e"},              # cik 欠落
                    {"cik": 3, "end": "e"},              # val 欠落
                    {"cik": 4, "val": None, "end": "e"},  # val null
                    {"cik": "abc", "val": 1, "end": "e"},  # cik が数でない
                    {"cik": 6, "val": 1},                # end 欠落
                    {"cik": 7, "val": 7, "end": "e"}])
    assert sorted(bb.parse_frame(t)) == [1, 7]


def test_parse_frame_empty_data():
    assert bb.parse_frame(frame_text([])) == {}


@pytest.mark.parametrize("text", [
    "", "not json", None, "[]", '{"nodata": 1}',
    '<?xml version="1.0"?><Error><Code>AccessDenied</Code></Error>',   # S3 の XML エラー
    '{"message": "Request Rate Threshold Exceeded"}',
])
def test_parse_frame_invalid_input_returns_empty(text):
    assert bb.parse_frame(text) == {}


@pytest.mark.parametrize("text", ['{"data": null}', '{"data": 5}', '{"data": "abc"}'])
def test_parse_frame_non_list_data_returns_empty(text):
    # docstring「形式が違えば空」。data が配列でない応答でも例外にしない。
    assert bb.parse_frame(text) == {}


# ---------- instant_map ----------

def test_instant_map_merges_and_first_wins():
    f1 = {1: {"val": 10.0, "end": "d1", "name": ""}}
    f2 = {1: {"val": 99.0, "end": "d1", "name": ""}, 2: {"val": 5.0, "end": "d2", "name": ""}}
    m = bb.instant_map([f1, f2])
    assert m == {(1, "d1"): 10.0, (2, "d2"): 5.0}
    assert bb.instant_map([]) == {}


def test_instant_map_same_cik_different_end_kept_separately():
    m = bb.instant_map([{1: {"val": 1.0, "end": "a", "name": ""}}, {1: {"val": 2.0, "end": "b", "name": ""}}])
    assert m == {(1, "a"): 1.0, (1, "b"): 2.0}


# ---------- build_universe ----------

E = "2015-12-31"


def test_universe_ni_priority_and_profitloss_fallback():
    ni_frames = [{1: ni(10)}, {1: ni(999), 2: ni(20)}]     # NetIncomeLoss, ProfitLoss
    u = bb.build_universe(ni_frames, [{(1, E): 100, (2, E): 100}], {})
    assert u[1]["ni"] == 10 and u[2]["ni"] == 20


def test_universe_equity_tag_priority_and_fallback():
    eq0 = {(1, E): 100}
    eq1 = {(1, E): 777, (2, E): 50}
    u = bb.build_universe([{1: ni(10), 2: ni(5)}], [eq0, eq1], {})
    assert u[1]["equity"] == 100       # 優先タグ
    assert u[2]["equity"] == 50        # 代替タグ
    assert u[1]["status"] == u[2]["status"] == "ok"


def test_universe_first_equity_tag_nonpositive_is_not_overridden():
    # 先に見つかった純資産タグが 0 以下でも、代替タグには落とさない（先勝ち）。
    u = bb.build_universe([{1: ni(10)}], [{(1, E): -5}, {(1, E): 100}], {})
    assert u[1]["equity"] == -5 and u[1]["status"] == "nonpositive_equity"


def test_universe_equity_end_date_must_match():
    u = bb.build_universe([{1: ni(10, end="2015-09-30")}], [{(1, "2015-12-31"): 100}], {})
    assert u[1]["equity"] is None and u[1]["status"] == "no_equity_match"


def test_universe_zero_and_negative_equity():
    u = bb.build_universe([{1: ni(10), 2: ni(10)}], [{(1, E): 0, (2, E): -1}], {})
    assert u[1]["status"] == u[2]["status"] == "nonpositive_equity"


def test_universe_assets_matched_on_same_end_only():
    u = bb.build_universe([{1: ni(10), 2: ni(10)}], [{(1, E): 100, (2, E): 100}],
                          {(1, E): 3e9, (2, "2015-09-30"): 3e9})
    assert u[1]["assets"] == 3e9 and u[2]["assets"] is None


def test_universe_loss_is_ok_with_negative_roe():
    u = bb.build_universe([{1: ni(-30)}], [{(1, E): 100}], {})
    assert u[1]["status"] == "ok" and bb.roe_of(u[1]) == pytest.approx(-0.3)


def test_universe_empty():
    assert bb.build_universe([{}, {}], [{}, {}], {}) == {}
    assert bb.build_universe([], [], {}) == {}


# ---------- winsorize / roe_of ----------

@pytest.mark.parametrize("x,expected", [(0.3, 0.3), (-0.3, -0.3), (1.0, 1.0), (-1.0, -1.0), (1.0001, 1.0),
                                        (-2.5, -1.0), (1e6, 1.0), (0.0, 0.0)])
def test_winsorize(x, expected):
    assert bb.winsorize(x) == expected


def test_roe_of_tiny_equity_is_huge_but_winsorized_to_one():
    rec = {"status": "ok", "ni": 1e6, "equity": 1.0}
    assert bb.roe_of(rec) == 1e6
    assert bb.winsorize(bb.roe_of(rec)) == 1.0


@pytest.mark.parametrize("status", ["no_equity_match", "nonpositive_equity", None])
def test_roe_of_none_unless_ok(status):
    assert bb.roe_of({"status": status, "ni": 1, "equity": 1}) is None


# ---------- distributions ----------

def test_distributions_hand_computed():
    all_v, large_v, st = bb.distributions(make_universe())
    assert all_v == pytest.approx([-0.1, 0.1, 0.1, 0.2, 1.0])     # 企業 4 は ROE 5 -> 1.0
    assert large_v == pytest.approx([-0.1, 0.1, 1.0])             # 企業 4 は総資産がちょうど閾値 -> 入る
    assert st == {"n_net_income": 7, "n_no_equity_match": 1, "n_nonpositive_equity": 1,
                  "n_all": 5, "n_large": 3, "n_no_assets": 1}


def test_distributions_empty():
    assert bb.distributions({}) == ([], [], {"n_net_income": 0, "n_no_equity_match": 0, "n_nonpositive_equity": 0,
                                             "n_all": 0, "n_large": 0, "n_no_assets": 0})


def test_distributions_custom_threshold():
    _, large_v, _ = bb.distributions(make_universe(), size_threshold=4e9)
    assert large_v == pytest.approx([-0.1])


# ---------- midrank_percentile ----------

def test_midrank_hand_computed():
    assert bb.midrank_percentile(2, [1, 2, 3]) == pytest.approx(1 / 3)
    assert bb.midrank_percentile(1, [1, 2, 3]) == 0.0
    assert bb.midrank_percentile(3, [1, 2, 3]) == pytest.approx(2 / 3)
    # 同値 3 件（自分含む）: (0 + 0.5 * 2) / 4
    assert bb.midrank_percentile(1, [1, 1, 1, 2]) == pytest.approx(0.25)


def test_midrank_self_not_included():
    assert bb.midrank_percentile(2, [1, 2, 3], self_included=False) == pytest.approx(0.5)  # (1 + 0.5*1)/3
    assert bb.midrank_percentile(5, [1, 2, 3], self_included=False) == 1.0
    assert bb.midrank_percentile(0, [1, 2, 3], self_included=False) == 0.0


def test_midrank_value_absent_with_self_included_does_not_go_negative():
    assert bb.midrank_percentile(5, [1, 2, 3], self_included=True) == 1.0
    assert bb.midrank_percentile(2.5, [1, 2, 3], self_included=True) == pytest.approx(2 / 3)


def test_midrank_empty_single_and_all_equal():
    assert bb.midrank_percentile(1, []) is None
    assert bb.midrank_percentile(5, [5]) == 0.0
    assert bb.midrank_percentile(1, [1, 1, 1, 1]) == pytest.approx(1.5 / 4)


def test_midrank_never_reaches_one_when_self_included():
    rng = random.Random(1)
    v = sorted(rng.random() for _ in range(50))
    assert max(bb.midrank_percentile(x, v) for x in v) == pytest.approx(49 / 50)
    assert min(bb.midrank_percentile(x, v) for x in v) == 0.0


def test_midrank_winsor_ties_at_limits():
    # ROE 3 と 7 は両方 +1.0 に張り付く。分布は [-0.2, 0.1, 1, 1, 1]（自分を含む 3 件が同値）
    dist = sorted(bb.winsorize(x) for x in [-0.2, 0.1, 3.0, 7.0, 1.0])
    assert bb.midrank_percentile(bb.winsorize(3.0), dist) == pytest.approx((2 + 0.5 * 2) / 5)
    # 下限の張り付き
    dist = sorted(bb.winsorize(x) for x in [-9.0, -4.0, 0.1])
    assert bb.midrank_percentile(bb.winsorize(-9.0), dist) == pytest.approx(0.5 / 3)


def test_midrank_range_in_unit_interval_random():
    rng = random.Random(7)
    v = sorted(round(rng.uniform(-1, 1), 1) for _ in range(200))   # 同値が多い
    for x in v:
        p = bb.midrank_percentile(x, v)
        assert 0.0 <= p < 1.0


def test_percentile_array_matches_midrank_percentile():
    rng = random.Random(3)
    v = sorted(round(rng.uniform(-1, 1), 1) for _ in range(300))
    arr = cb.percentile_array(v)
    assert len(arr) == len(v)
    for x, p in zip(v, arr):
        assert p == pytest.approx(bb.midrank_percentile(x, v, True))


# ---------- cik_of ----------

@pytest.mark.parametrize("url,expected", [
    ("https://data.sec.gov/api/xbrl/companyfacts/CIK0001141391.json", 1141391),
    ("https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json", 1),
    ("https://data.sec.gov/api/xbrl/companyfacts/CIK1234567890.json", 1234567890),
    ("https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json?x=1", 320193),
    ("https://data.sec.gov/api/xbrl/companyfacts/CIK0000.json", 0),
    (None, None), ("", None), ("https://example.com/no-cik.json", None),
])
def test_cik_of(url, expected):
    assert bb.cik_of(url) == expected


# ---------- eligible ----------

def test_eligible_ok_and_boundaries():
    assert bb.eligible(holding()) == (True, "")
    assert bb.eligible(holding(window_start="2010-01-01")) == (True, "")
    assert bb.eligible(holding(roe="0")) == (True, "")        # 0 は欠損ではない
    assert bb.eligible(holding(roe="-0.2")) == (True, "")


@pytest.mark.parametrize("kw,reason", [
    ({"window_start": "2009-12-31"}, "out_of_range_pre2010"),
    ({"window_start": "1995-01-01"}, "out_of_range_pre2010"),
    ({"window_start": "not-a-date"}, "bad_window_start"),
    ({"window_start": ""}, "bad_window_start"),
    ({"roe": ""}, "exp1_roe_empty"),
    ({"roe": "   "}, "exp1_roe_empty"),
    ({"financials_source_url": ""}, "no_cik"),
    ({"financials_source_url": "https://example.com/x"}, "no_cik"),
    ({"fy_end": ""}, "no_fy_end"),
    ({"fy_end": "  "}, "no_fy_end"),
])
def test_eligible_reasons(kw, reason):
    assert bb.eligible(holding(**kw)) == (False, reason)


def test_eligible_missing_keys():
    h = holding()
    del h["window_start"]
    assert bb.eligible(h) == (False, "bad_window_start")
    h = holding()
    del h["fy_end"]
    assert bb.eligible(h) == (False, "no_fy_end")
    h = holding()
    del h["roe"]
    assert bb.eligible(h) == (False, "exp1_roe_empty")


def test_eligible_reason_precedence():
    # 複数該当: window → roe → cik → fy_end の順
    assert bb.eligible(holding(window_start="2005-01-01", roe=""))[1] == "out_of_range_pre2010"
    assert bb.eligible(holding(roe="", financials_source_url="", fy_end=""))[1] == "exp1_roe_empty"
    assert bb.eligible(holding(financials_source_url="", fy_end=""))[1] == "no_cik"


@pytest.mark.parametrize("fy", ["2015/12/31", "2015-13-01", "abc"])
def test_eligible_bad_fy_end_is_rejected(fy):
    assert bb.eligible(holding(fy_end=fy)) == (False, "bad_fy_end")


def test_eligible_valid_fy_end_passes():
    assert bb.eligible(holding(fy_end="2015-12-31")) == (True, "")


# ---------- fmt ----------

def test_fmt():
    assert bb.fmt(None) == ""
    assert bb.fmt(0.123456789) == "0.123457"
    assert bb.fmt(0.123456789, 4) == "0.1235"
    assert bb.fmt(1846000000.0, 0) == "1846000000"
    assert bb.fmt(7) == "7"
    assert bb.fmt("x") == "x"


def test_fmt_negative_zero_normalized():
    assert bb.fmt(-0.00001, 4) == "0.0000"
    assert bb.fmt(-0.0, 4) == "0.0000"
    assert bb.fmt(-0.0001, 4) == "-0.0001"
    assert bb.fmt(0.00001, 4) == "0.0000"


# ---------- build_row ----------

def row_for(cik, roe, **kw):
    u = make_universe()
    all_v, large_v, st = bb.distributions(u)
    h = holding(roe=str(roe),
                financials_source_url="https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json" % cik, **kw)
    return bb.build_row(h, u, all_v, large_v, st)


def test_build_row_ok_with_large_percentile():
    r = row_for(1, 0.1)
    assert r["cik"] == 1 and r["ref_year"] == 2015 and r["period_end"] == E
    assert r["net_income"] == "10" and r["equity"] == "100" and r["total_assets"] == "3000000000"
    assert r["roe_frames"] == "0.1000" and float(r["roe_diff"]) == pytest.approx(0.0)
    assert r["pct_all"] == "0.3000"        # 同値 2 件: (1 + 0.5) / 5
    assert r["pct_large"] == "0.3333"      # (1 + 0) / 3
    assert (r["n_all"], r["n_large"], r["n_net_income"]) == (5, 3, 7)
    assert r["missing_reason"] == "" and r["missing_reason_large"] == ""
    assert r["source_url"].endswith("/NetIncomeLoss/USD/CY2015.json")
    assert set(r) == set(bb.OUT_FIELDS)


def test_build_row_below_size_threshold_keeps_all_percentile():
    r = row_for(2, 0.2)
    assert r["pct_all"] == "0.6000" and r["pct_large"] == ""
    assert r["missing_reason_large"] == "below_size_threshold" and r["missing_reason"] == ""


def test_build_row_assets_exactly_threshold_is_large_and_huge_roe_winsorized_for_percentile_only():
    r = row_for(4, 5.0)
    assert r["roe_frames"] == "5.0000"        # 未ウィンザー化の値を出す
    assert r["pct_all"] == "0.8000" and r["pct_large"] == "0.6667"   # 1.0 に張り付いた位置
    assert r["missing_reason_large"] == ""


def test_build_row_no_assets():
    r = row_for(7, 0.1)
    assert r["pct_all"] == "0.3000" and r["pct_large"] == "" and r["missing_reason_large"] == "no_assets"


def test_build_row_roe_diff_is_frames_minus_exp1():
    r = row_for(2, 0.15)
    assert float(r["roe_diff"]) == pytest.approx(0.05)


@pytest.mark.parametrize("cik,reason", [(5, "nonpositive_equity"), (6, "no_equity_match")])
def test_build_row_equity_problems(cik, reason):
    r = row_for(cik, 0.1)
    assert r["missing_reason"] == reason
    assert r["pct_all"] == "" and r["pct_large"] == "" and r["roe_frames"] == ""
    assert r["period_end"] == E and r["net_income"] == "5"


def test_build_row_not_in_net_income_frames():
    r = row_for(999, 0.1)
    assert r["missing_reason"] == "not_in_frames_net_income"
    assert r["ref_year"] == 2015 and r["pct_all"] == "" and r["period_end"] == ""


def test_build_row_ineligible_has_reason_only():
    r = bb.build_row(holding(window_start="2005-01-01"), None, [], [], {})
    assert r["missing_reason"] == "out_of_range_pre2010"
    assert r["ref_year"] == "" and r["pct_all"] == "" and r["ticker"] == "T" and r["cik"] == 1
    assert r["roe_exp1"] == "0.1"


def test_build_row_ineligible_no_cik_leaves_cik_blank():
    r = bb.build_row(holding(financials_source_url=""), None, [], [], {})
    assert r["missing_reason"] == "no_cik" and r["cik"] == ""


def test_build_row_ref_year_uses_midpoint_for_january_fy_end():
    u = {1: {"name": "K", "end": "2019-02-02", "ni": 1, "equity": 10, "assets": 3e9, "status": "ok"}}
    all_v, large_v, st = bb.distributions(u)
    r = bb.build_row(holding(fy_end="2019-02-02", roe="0.1"), u, all_v, large_v, st)
    assert r["ref_year"] == 2018 and r["source_url"].endswith("CY2018.json")


# ---------- fetch / load_frame（ネットワークなし） ----------

class FakeRun:
    def __init__(self, stdout="", returncode=0):
        self.stdout, self.returncode = stdout, returncode


@pytest.fixture
def isolated_fetch(tmp_path, monkeypatch):
    monkeypatch.setattr(bb, "CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(bb.time, "sleep", lambda s: None)
    calls = []

    def fail(*a, **k):
        calls.append(a)
        raise AssertionError("network must not be used")
    monkeypatch.setattr(bb.subprocess, "run", fail)
    return tmp_path / "cache", calls


def test_fetch_uses_cache_without_network(isolated_fetch):
    cache, calls = isolated_fetch
    cache.mkdir()
    (cache / "Assets_CY2015Q4I.json").write_text('{"data": []}', encoding="utf-8")
    assert bb.fetch("Assets", "CY2015Q4I") == '{"data": []}'


def test_fetch_saves_response_to_cache(isolated_fetch, monkeypatch):
    cache, _ = isolated_fetch
    monkeypatch.setattr(bb.subprocess, "run", lambda *a, **k: FakeRun('{"data": []}'))
    assert bb.fetch("Assets", "CY2015Q4I") == '{"data": []}'
    assert (cache / "Assets_CY2015Q4I.json").read_text(encoding="utf-8") == '{"data": []}'


@pytest.mark.parametrize("run", [
    FakeRun('<?xml version="1.0"?><Error><Code>AccessDenied</Code></Error>'),   # S3 の XML エラー
    FakeRun("", 0), FakeRun('{"data": []}', 7),
])
def test_fetch_failure_raises_and_does_not_cache(isolated_fetch, monkeypatch, run):
    cache, _ = isolated_fetch
    monkeypatch.setattr(bb.subprocess, "run", lambda *a, **k: run)
    with pytest.raises(RuntimeError):
        bb.fetch("Assets", "CY2015Q4I")
    assert not (cache / "Assets_CY2015Q4I.json").exists()


def test_load_frame_falls_back_to_empty_on_failure_and_parses_on_success(isolated_fetch, monkeypatch):
    monkeypatch.setattr(bb.subprocess, "run", lambda *a, **k: FakeRun("<Error/>"))
    assert bb.load_frame("Assets", "CY2015Q4I") == {}
    monkeypatch.setattr(bb.subprocess, "run",
                        lambda *a, **k: FakeRun(frame_text([{"cik": 1, "val": 2, "end": "e"}])))
    assert bb.load_frame("Assets", "CY2015Q3I") == {1: {"val": 2.0, "end": "e", "name": ""}}


# ---------- main（合成データ・外部取得なし） ----------

def test_main_writes_csv_with_synthetic_universe(tmp_path, monkeypatch, capsys):
    src = tmp_path / "holdings.csv"
    cols = ["ticker", "name", "window_start", "fy_end", "roe", "financials_source_url"]
    url = "https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json"
    rows = [
        ["OKA", "A", "2015-01-01", "2015-12-31", "0.1", url % 1],
        ["OKB", "B", "2015-01-01", "2015-12-31", "0.2", url % 2],
        ["OLD", "Old", "2001-01-01", "2001-12-31", "0.2", url % 2],
        ["NOROE", "N", "2015-01-01", "2015-12-31", "", url % 2],
    ]
    with open(src, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    u = make_universe()
    asked = []
    monkeypatch.setattr(bb, "load_universe", lambda y: (asked.append(y), u)[1])
    dst = tmp_path / "out.csv"
    bb.main(["x", str(src), str(dst)])
    assert asked == [2015]      # 対象の参照年だけ取りに行く
    out = list(csv.DictReader(open(dst, encoding="utf-8")))
    assert [r["ticker"] for r in out] == ["OKA", "OKB", "OLD", "NOROE"]
    assert list(out[0].keys()) == bb.OUT_FIELDS
    assert out[0]["pct_all"] == "0.3000" and out[1]["pct_all"] == "0.6000"
    assert out[2]["missing_reason"] == "out_of_range_pre2010" and out[3]["missing_reason"] == "exp1_roe_empty"
    printed = capsys.readouterr().out
    assert "rows=4 with_percentile_all=2" in printed and "below_size_threshold=1" in printed


# ---------- 本物のデータのスモーク（件数・中央値は固定しない） ----------

def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_real_csv_columns_and_ranges():
    if not os.path.exists(REAL_OUT):
        pytest.skip("data/baseline_roe_percentiles.csv が無い")
    with open(REAL_OUT, newline="", encoding="utf-8") as f:
        assert csv.DictReader(f).fieldnames == bb.OUT_FIELDS
    rows = read_csv(REAL_OUT)
    assert rows
    for r in rows:
        for k in ("pct_all", "pct_large"):
            if r[k]:
                assert 0.0 <= float(r[k]) <= 1.0, (r["ticker"], k)
        if r["pct_all"]:
            assert r["missing_reason"] == "" and r["roe_frames"] != "" and r["ref_year"] != ""
            assert int(r["n_all"]) >= int(r["n_large"]) > 0 or r["pct_large"] == ""
        else:
            assert r["missing_reason"] != "", r["ticker"]
        if r["pct_large"]:
            assert r["missing_reason_large"] == ""


def test_real_csv_ref_year_consistent_with_fy_end_and_roe_diff_with_holdings():
    if not (os.path.exists(REAL_OUT) and os.path.exists(REAL_HOLDINGS)):
        pytest.skip("data が無い")
    holdings = {h["ticker"]: h for h in read_csv(REAL_HOLDINGS)}
    for r in read_csv(REAL_OUT):
        h = holdings[r["ticker"]]
        assert r["roe_exp1"] == h["roe"]
        if r["ref_year"]:
            assert int(r["ref_year"]) == bb.ref_year(date.fromisoformat(r["fy_end"]))
        if r["roe_frames"] and r["roe_exp1"]:
            # roe_diff は 4 桁丸め同士の差。実験1との不一致は許容しつつ、列の整合だけを見る。
            assert abs(float(r["roe_diff"]) - (float(r["roe_frames"]) - float(r["roe_exp1"]))) <= 2e-4


# ---------- 再計算の同一性（.cache の frames が揃うときだけ） ----------

def needed_cache_files():
    holdings = read_csv(REAL_HOLDINGS)
    years = sorted({bb.ref_year(date.fromisoformat(h["fy_end"])) for h in holdings if bb.eligible(h)[0]})
    files = []
    for y in years:
        files += ["%s_%s.json" % (t, bb.duration_frame(y)) for t in bb.NI_TAGS]
        for t in bb.EQ_TAGS + [bb.ASSET_TAG]:
            files += ["%s_%s.json" % (t, p) for p in bb.instant_frames(y)]
    return files


@pytest.fixture
def real_cache_no_network(monkeypatch):
    if not os.path.exists(REAL_HOLDINGS):
        pytest.skip("data/holdings.csv が無い")
    missing = [f for f in needed_cache_files() if not os.path.exists(os.path.join(bb.CACHE, f))]
    if missing:
        pytest.skip(".cache/baseline の frames が揃っていない（%d 件不足。例: %s）" % (len(missing), missing[0]))

    def fail(*a, **k):
        raise AssertionError("network must not be used")
    monkeypatch.setattr(bb.subprocess, "run", fail)


def test_recompute_from_cache_matches_committed_csv(real_cache_no_network, tmp_path, capsys):
    dst = tmp_path / "recomputed.csv"
    bb.main(["x", REAL_HOLDINGS, str(dst)])
    assert open(dst, encoding="utf-8").read() == open(REAL_OUT, encoding="utf-8").read()
