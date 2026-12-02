"""scripts/build_holdings.py の純粋関数のテスト（ネットワーク不使用）。観点表。

derive
  正常: PER / PBR / ROE / 負債比率 / ni_cv / loss_years が式どおり
  境界: EPS=0 と EPS<0 -> per None、純資産=0 / <0 -> pbr・roe・debt_to_equity None、
        履歴ちょうど3期 -> ni_cv あり、2期 -> None（loss_years は数える）
  異常/欠損: 株数なし -> bvps/pbr None、price/eps 欠損 -> per None、debt なし -> D/E None、
        金融業 -> D/E None（他は計算）、ni 平均0 -> ni_cv None、ni_history 空 -> loss_years None、
        赤字年を数える、負の ROE は負のまま残る、純利益 0 は赤字でない
confidence
  正常: 全部揃えば high
  境界: price なし or 純利益なし -> low、EPS/純資産/株数/債務欠損・-A・midpoint/implied -> medium、金融業は債務なしでも high
quarter_bounds: 四半期末 -> 四半期初日と末日
fmt: None -> ""、float の桁（1e6 未満は小数4桁、極小は有効4桁）、1e6 以上の float は丸めず整数
        （2e9 -> "2000000000"、-1.5e10、31813000000.0 など）、int/str、
        inf・-inf・nan（float）は欠損として空欄
split 補正（純粋関数）:
  unadjust_factor: 分割より前の時刻は比率が掛かる、後の時刻は掛からない、複数分割は積、境界（分割時刻ちょうど）は掛けない、空は 1.0
  window_closes: 分割で補正された終値を当時の水準に戻す（2:1 分割後に補正された 50 -> 分割前の窓では 100）、
        窓外・None の終値は除く、窓の末日を含む、分割が窓内にある場合は前後で水準が連続する
  split_ratio_between: FY 末（含まず）〜窓末（含む）の分割だけを積に、範囲外は 1.0、複数は積
  adjust_for_split: 2:1 分割で EPS は半分・株数は2倍（EPS×株数は不変）、逆分割（比率 0.1）で逆向き、None はそのまま
pick_fy_ends: 窓開始日ちょうどに終わる決算を含む（<=）、開始日の翌日に終わる決算は含まない、昇順、空
stale_fy_note: 7か月以下は None、超えると月数つきの注記、不正な日付は None
annual_facts / instant_facts / equity_value: XBRL 風の合成データで、
        約1年の期間のみ・10-K のみ・最初に提出された値を採る・非支配持分に近い値を選ぶ
ts: UTC 0時の epoch
"""
from datetime import date

import pytest

import build_holdings as B


def base(**kw):
    r = {"price_avg": 100.0, "eps_diluted": 5.0, "equity": 1000.0, "net_income": 150.0,
         "debt": 500.0, "shares_diluted": 100.0, "financial": False,
         "ni_history": "2018-12-31:100;2019-12-31:120;2020-12-31:150"}
    r.update(kw)
    return r


def test_derive_normal():
    r = B.derive(base())
    assert r["per"] == pytest.approx(20.0)
    assert r["bvps"] == pytest.approx(10.0)
    assert r["pbr"] == pytest.approx(10.0)
    assert r["roe"] == pytest.approx(0.15)
    assert r["debt_to_equity"] == pytest.approx(0.5)
    assert r["loss_years"] == 0
    assert r["ni_cv"] is not None and r["ni_cv"] > 0


@pytest.mark.parametrize("eps", [0, -1.0, None])
def test_derive_eps_nonpositive_or_missing(eps):
    assert B.derive(base(eps_diluted=eps))["per"] is None


def test_derive_price_missing():
    r = B.derive(base(price_avg=None))
    assert r["per"] is None and r["pbr"] is None


@pytest.mark.parametrize("eq", [0, -500.0])
def test_derive_equity_nonpositive(eq):
    r = B.derive(base(equity=eq))
    assert r["pbr"] is None and r["roe"] is None and r["debt_to_equity"] is None


def test_derive_equity_missing():
    r = B.derive(base(equity=None))
    assert r["bvps"] is None and r["pbr"] is None and r["roe"] is None and r["debt_to_equity"] is None


@pytest.mark.parametrize("sh", [None, 0])
def test_derive_shares_missing(sh):
    r = B.derive(base(shares_diluted=sh))
    assert r["bvps"] is None and r["pbr"] is None
    assert r["roe"] == pytest.approx(0.15)  # 株数がなくても ROE は出る


def test_derive_debt_missing_and_zero():
    assert B.derive(base(debt=None))["debt_to_equity"] is None
    assert B.derive(base(debt=0.0))["debt_to_equity"] == 0.0


def test_derive_financial_skips_debt_only():
    r = B.derive(base(financial=True))
    assert r["debt_to_equity"] is None
    assert r["roe"] == pytest.approx(0.15) and r["per"] == pytest.approx(20.0)


def test_derive_negative_roe_kept():
    r = B.derive(base(net_income=-50.0))
    assert r["roe"] == pytest.approx(-0.05)


def test_derive_loss_years_counts_negatives_only():
    r = B.derive(base(ni_history="2017-12-31:-10;2018-12-31:0;2019-12-31:-5;2020-12-31:30"))
    assert r["loss_years"] == 2  # 0 は赤字でない


def test_derive_history_three_vs_two_periods():
    r3 = B.derive(base(ni_history="a:1;b:2;c:3"))
    assert r3["ni_cv"] is not None
    r2 = B.derive(base(ni_history="a:-1;b:2"))
    assert r2["ni_cv"] is None
    assert r2["loss_years"] == 1


def test_derive_ni_cv_value():
    # 平均 2、母標準偏差 sqrt(2/3)
    r = B.derive(base(ni_history="a:1;b:2;c:3"))
    assert r["ni_cv"] == pytest.approx((2 / 3) ** 0.5 / 2)


def test_derive_ni_cv_mean_zero():
    r = B.derive(base(ni_history="a:-1;b:0;c:1"))
    assert r["ni_cv"] is None
    assert r["loss_years"] == 1


def test_derive_ni_cv_negative_mean_uses_abs():
    r = B.derive(base(ni_history="a:-1;b:-2;c:-3"))
    assert r["ni_cv"] > 0
    assert r["loss_years"] == 3


@pytest.mark.parametrize("h", ["", None])
def test_derive_empty_history(h):
    r = B.derive(base(ni_history=h))
    assert r["loss_years"] is None and r["ni_cv"] is None


def test_derive_missing_history_key():
    r = base()
    del r["ni_history"]
    out = B.derive(r)
    assert out["loss_years"] is None


def test_derive_net_income_missing():
    assert B.derive(base(net_income=None))["roe"] is None


# ---- confidence ----
def full(**kw):
    r = base(purchase_form="13F-HR")
    r.update(kw)
    return r


def test_confidence_high():
    assert B.confidence(full(), []) == "high"


@pytest.mark.parametrize("k", ["price_avg", "net_income"])
def test_confidence_low(k):
    assert B.confidence(full(**{k: None}), []) == "low"


@pytest.mark.parametrize("k,v", [("eps_diluted", None), ("equity", None), ("shares_diluted", None),
                                 ("shares_diluted", 0), ("debt", None)])
def test_confidence_medium_missing_inputs(k, v):
    assert B.confidence(full(**{k: v}), []) == "medium"


def test_confidence_medium_amended_and_notes():
    assert B.confidence(full(purchase_form="13F-HR-A"), []) == "medium"
    assert B.confidence(full(), ["price midpoint of range"]) == "medium"
    assert B.confidence(full(), ["shares implied"]) == "medium"


def test_confidence_financial_without_debt_is_high():
    assert B.confidence(full(debt=None, financial=True), []) == "high"


def test_confidence_low_beats_medium():
    assert B.confidence(full(price_avg=None, eps_diluted=None), []) == "low"


# ---- quarter_bounds / fmt / ts ----
@pytest.mark.parametrize("q,s,e", [
    ("2011-03-31", date(2011, 1, 1), date(2011, 3, 31)),
    ("2011-06-30", date(2011, 4, 1), date(2011, 6, 30)),
    ("2011-12-31", date(2011, 10, 1), date(2011, 12, 31)),
])
def test_quarter_bounds(q, s, e):
    assert B.quarter_bounds(q) == (s, e)


def test_fmt():
    assert B.fmt(None) == ""
    assert B.fmt(12) == "12"
    assert B.fmt("x") == "x"
    assert B.fmt(0.5) == "0.5000"
    assert B.fmt(2e9) == "2000000000"
    assert B.fmt(31813000000.0) == "31813000000"
    assert B.fmt(-1.5e10) == "-15000000000"
    assert B.fmt(1e6) == "1000000"
    assert B.fmt(999999.5) == "999999.5000"
    assert B.fmt(0.0) == "0"  # abs<1e-3 は %.4g
    assert B.fmt(0.0004) == "0.0004"
    assert B.fmt(float("inf")) == ""
    assert B.fmt(float("-inf")) == ""
    assert B.fmt(float("nan")) == ""


def test_ts_epoch_utc():
    assert B.ts(date(1970, 1, 2)) == 86400


# ---- XBRL 風の合成データ ----
def duration(start, end, val, filed, form="10-K"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form}


def instant(end, val, filed, form="10-K"):
    return {"end": end, "val": val, "filed": filed, "form": form}


def test_annual_facts_filters_and_first_filed():
    facts = {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [
        duration("2019-01-01", "2019-12-31", 100, "2020-02-01"),
        duration("2019-01-01", "2019-12-31", 999, "2021-02-01"),   # 後年の訂正は採らない
        duration("2019-10-01", "2019-12-31", 5, "2020-02-01"),     # 四半期は除外
        duration("2018-01-01", "2018-12-31", 7, "2019-02-01", form="10-Q"),  # 10-K 以外
        instant("2017-12-31", 3, "2018-02-01"),                    # start なしは除外
    ]}}}}
    assert B.annual_facts(facts, "NetIncomeLoss") == {date(2019, 12, 31): 100}
    assert B.annual_facts(facts, "Missing") == {}
    assert B.annual_facts(facts, "NetIncomeLoss", "shares") == {}


def test_instant_facts():
    facts = {"us-gaap": {"LongTermDebt": {"units": {"USD": [
        instant("2019-12-31", 10, "2020-02-01"),
        instant("2019-12-31", 11, "2021-02-01"),
        instant("2018-12-31", 5, "2019-02-01", form="10-Q"),
        duration("2019-01-01", "2019-12-31", 1, "2020-02-01"),
    ]}}}}
    assert B.instant_facts(facts, "LongTermDebt") == {date(2019, 12, 31): 10}
    assert B.instant_facts(facts, "Nope") == {}


def test_equity_value_variants():
    at = date(2019, 12, 31)
    assert B.equity_value({"us-gaap": {}}, at) is None
    only = {"us-gaap": {"StockholdersEquity": {"units": {"USD": [instant("2019-12-31", 50, "2020-02-01")]}}}}
    assert B.equity_value(only, at) == 50
    other_date = {"us-gaap": {"StockholdersEquity": {"units": {"USD": [instant("2018-12-31", 50, "2019-02-01")]}}}}
    assert B.equity_value(other_date, at) is None
    conflict = {"us-gaap": {
        "StockholdersEquity": {"units": {"USD": [instant("2019-12-31", 50, "2020-02-01"),
                                                 instant("2019-12-31", 80, "2021-02-01")]}},
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": {
            "units": {"USD": [instant("2019-12-31", 85, "2020-02-01")]}},
    }}
    assert B.equity_value(conflict, at) == 80  # 総資本 85 に近い方
    no_incl = {"us-gaap": {"StockholdersEquity": {"units": {"USD": [
        instant("2019-12-31", 50, "2020-02-01"), instant("2019-12-31", 80, "2021-02-01")]}}}}
    assert B.equity_value(no_incl, at) == 50  # 総資本がなければ最初の提出


# ---- 株式分割の補正（方向を固定する）----
DAY = 86400
T0 = 1_600_000_000  # 任意の基準時刻


def test_unadjust_factor_direction():
    splits = [(T0, 2.0)]
    assert B.unadjust_factor(splits, T0 - DAY) == 2.0   # 分割前の日は 2 倍（当時の高い水準に戻す）
    assert B.unadjust_factor(splits, T0 + DAY) == 1.0   # 分割後の日はそのまま
    assert B.unadjust_factor(splits, T0) == 1.0         # 分割時刻ちょうどは分割後扱い
    assert B.unadjust_factor([], T0) == 1.0


def test_unadjust_factor_multiple_splits_multiply():
    splits = [(T0, 2.0), (T0 + 10 * DAY, 3.0)]
    assert B.unadjust_factor(splits, T0 - DAY) == 6.0
    assert B.unadjust_factor(splits, T0 + DAY) == 3.0
    assert B.unadjust_factor(splits, T0 + 11 * DAY) == 1.0


def test_unadjust_factor_reverse_split():
    assert B.unadjust_factor([(T0, 0.1)], T0 - DAY) == pytest.approx(0.1)


def test_window_closes_restores_pre_split_level():
    # 2:1 分割（窓の後）。Yahoo の補正済み終値 50 は、分割前の当時は 100 だった
    start, end = date(2020, 1, 1), date(2020, 3, 31)
    t = B.ts(date(2020, 2, 1))
    split_t = B.ts(date(2020, 6, 1))
    assert B.window_closes([t], [50.0], [(split_t, 2.0)], start, end) == [100.0]
    # 分割が窓より前なら補正を外さない
    assert B.window_closes([t], [50.0], [(B.ts(date(2019, 6, 1)), 2.0)], start, end) == [50.0]


def test_window_closes_window_edges_and_missing():
    start, end = date(2020, 1, 1), date(2020, 3, 31)
    stamps = [B.ts(date(2019, 12, 31)), B.ts(date(2020, 1, 1)), B.ts(date(2020, 2, 1)),
              B.ts(date(2020, 3, 31)), B.ts(date(2020, 4, 1))]
    closes = [1.0, 2.0, None, 4.0, 5.0]
    assert B.window_closes(stamps, closes, [], start, end) == [2.0, 4.0]  # 窓の初日・末日を含み、None と窓外は除く


def test_window_closes_split_inside_window_is_continuous():
    # 窓の途中（2/15）で 2:1 分割。補正済みの 50（分割前も後も）を当時の水準に戻すと 100 -> 50 と実際の動きになる
    start, end = date(2020, 1, 1), date(2020, 3, 31)
    split_t = B.ts(date(2020, 2, 15))
    stamps = [B.ts(date(2020, 2, 14)), B.ts(date(2020, 2, 16))]
    assert B.window_closes(stamps, [50.0, 50.0], [(split_t, 2.0)], start, end) == [100.0, 50.0]


def test_split_ratio_between_range():
    t = lambda d: B.ts(d)  # noqa: E731
    fy, end = date(2019, 12, 31), date(2020, 3, 31)
    assert B.split_ratio_between([], fy, end) == 1.0
    assert B.split_ratio_between([(t(date(2020, 2, 1)), 4.0)], fy, end) == 4.0
    assert B.split_ratio_between([(t(date(2019, 6, 1)), 4.0)], fy, end) == 1.0      # FY 末より前
    assert B.split_ratio_between([(t(date(2020, 6, 1)), 4.0)], fy, end) == 1.0      # 窓末より後
    assert B.split_ratio_between([(t(date(2019, 12, 31)), 4.0)], fy, end) == 1.0    # FY 末当日は含まない
    assert B.split_ratio_between([(t(date(2020, 3, 31)), 4.0)], fy, end) == 4.0     # 窓末当日は含む
    two = [(t(date(2020, 1, 10)), 2.0), (t(date(2020, 2, 10)), 3.0)]
    assert B.split_ratio_between(two, fy, end) == 6.0


def test_adjust_for_split_direction():
    eps, sh = B.adjust_for_split(10.0, 100.0, 2.0)
    assert eps == 5.0 and sh == 200.0       # 2:1 分割 -> EPS は半分、株数は2倍
    assert eps * sh == pytest.approx(10.0 * 100.0)  # 純利益 (EPS×株数) は不変
    eps, sh = B.adjust_for_split(1.0, 1000.0, 0.1)   # 1:10 の逆分割 -> EPS は 10 倍、株数は 1/10
    assert eps == pytest.approx(10.0) and sh == pytest.approx(100.0)
    assert B.adjust_for_split(10.0, 100.0, 1.0) == (10.0, 100.0)


def test_adjust_for_split_none_passthrough():
    assert B.adjust_for_split(None, 100.0, 2.0) == (None, 200.0)
    assert B.adjust_for_split(10.0, None, 2.0) == (5.0, None)
    assert B.adjust_for_split(None, None, 2.0) == (None, None)


def test_adjusted_per_matches_pre_split_price():
    # FY の EPS 5・株数 100 のあと 2:1 分割。窓の株価が分割後の水準 50 なら、EPS 2.5・株数 200 に直して PER=20 で一貫する
    eps, sh = B.adjust_for_split(5.0, 100.0, 2.0)
    r = B.derive(base(price_avg=50.0, eps_diluted=eps, shares_diluted=sh, equity=1000.0))
    assert r["per"] == pytest.approx(20.0)
    assert r["pbr"] == pytest.approx(50.0 / (1000.0 / 200.0))


# ---- 参照決算 ----
def test_pick_fy_ends_includes_start_day():
    start = date(2006, 1, 1)
    ends = [date(2006, 1, 2), date(2006, 1, 1), date(2005, 1, 2), date(2004, 1, 3)]
    assert B.pick_fy_ends(ends, start) == [date(2004, 1, 3), date(2005, 1, 2), date(2006, 1, 1)]
    assert B.pick_fy_ends(ends, start)[-1] == date(2006, 1, 1)  # 開始日ちょうどに終わる決算を採る
    assert B.pick_fy_ends([date(2006, 1, 2)], start) == []       # 開始日の翌日は採らない
    assert B.pick_fy_ends([], start) == []


def test_stale_fy_note():
    assert B.stale_fy_note("2019-12-31", "2020-01-01") is None
    assert B.stale_fy_note("2015-12-31", "2016-07-01") is None       # 約6か月は注記しない
    assert B.stale_fy_note("2010-12-31", "2011-07-31") is None       # 7か月ちょうど付近は注記しない
    n = B.stale_fy_note("2019-02-02", "2019-10-01")
    assert n and "8 months" in n
    n = B.stale_fy_note("2011-12-31", "2012-10-01")
    assert n and "9 months" in n


@pytest.mark.parametrize("fy,start", [("", "2020-01-01"), ("x", "2020-01-01"), (None, "2020-01-01"),
                                      ("2019-12-31", ""), ("2019-12-31", None)])
def test_stale_fy_note_invalid_dates(fy, start):
    assert B.stale_fy_note(fy, start) is None
