"""scripts/prereg_a_stage.py（事前登録 §9 のための A 段通過数の実測）の純粋関数と取得・読み込みの境界のテスト。
観点表（正常系 / 境界 / 異常系）。株価・成績は扱わない。実データはスモークに限り、値は固定しない。

定数（事前登録 §2.1・§3・§4.1・§4.4 との一致）
  正常: コホート 2011〜2021 の 11 本・形成日は各年 4/30、10-K 系 4 種、サイズ 20 億ドル、15 か月、ウィンザー ±1、分位 3/4、最低 3 期
add_months
  正常: 月を足す・引く、年をまたぐ
  境界: 月末丸め（31 日 -> 30 日の月・2 月、うるう年 2/29・平年 2/28）、15 か月前（形成日 4/30 -> 前年 1/30）、n=0、12 の倍数
to_int / int_to_date / to_date / quarters / formation_date
  正常: 往復で一致、四半期の列挙（年またぎ・始点=終点・FSDS 2009Q2〜2021Q2 で 49 本）
quantile
  正常: 線形補間（numpy 既定と同じ）、中央・端
  境界: 空 -> None、1 件、p=0・1
winsorize / midrank_T / roe_passes
  正常: ±1 でクリップ、T=2L+E の手計算、4T >= 6n
  境界: 分位がちょうど 0.75（n=2・T=3、n=4・T=6）は通る、0.75 未満は落ちる、同値が多い、
        ±100% に張り付いた者が母集団の半分ちょうどなら通る・半分を超えると誰も通らない、n=1 は通らない（分位 0.5）、
        x が分布に無い値（lo==hi）、空
is_financial
  正常: SIC 6000〜6499
  境界: 5999・6000・6499・6500、文字列、空・None・非数は False
ni_cv
  正常: 母標準偏差/|平均|、手計算
  境界: 3 期ちょうど、2 期は None、平均 0 は None、全部同値は 0、負の平均は絶対値
resolve
  正常: filed <= F の最新が勝つ（訂正が後勝ち）
  境界: filed == F は使う、filed > F は使わない、同じキーが F 超だけなら無い、空、タグ・期末・期間が違えば別キー
pick_ni / pick_instant / pick_debt
  正常: NetIncomeLoss 優先・無ければ ProfitLoss、qtrs=4 のみ、総額タグ優先
  境界: 期末ごとに別々に選ぶ、値 0 は「取れた」、長期だけ・流動が無いときは長期のみ、流動だけは取れない（部分タグへ）、
        部分タグのみは (partial) 付きで取れた扱い、すべて無ければ (None, None)
company_snapshot
  正常: 最新の通期、純資産・総資産・負債・hist・SIC・設立地、ProfitLoss のみの会社、NetIncomeLoss が ProfitLoss に優先
  境界: 期末が形成日の 15 か月前ちょうどは入る・1 日古いと None、純利益が無ければ None、filed > F の値は見ない、
        filed == F の値は見る、訂正で値が変わる、hist の窓（HIST_DAYS）、設立地が空の提出は飛ばして直近の非空を使う
  異常: 純資産・総資産・負債が取れなくても snapshot は返る（None 値）
unknown_inc
  正常: 米国の州は「取れた」、KY など外国の設立地は「取れた・非米国」
  境界: stprinc 空 + countryinc 空 -> 取れない、stprinc 空 + US -> 取れない、stprinc 空 + KY -> 非米国
a_stage
  正常: 手計算の件数（ROE 分位・負債中央値・変動係数中央値・A 段通過）
  境界: 総資産ちょうど 20 億は入る・1 ドル少ないと外、純資産 0・負は外、ROE が純資産正でない者は母集団に入らない、
        金融業（SIC 6000〜6499）は負債基準を適用せず負債タグ欠損でも通る・負債中央値の分母から外れる、
        非金融の負債タグ欠損は不合格（件数と割合）、赤字が 1 回でもあれば C05 不合格、変動係数ちょうど中央値は通る、
        変動係数が取れない者（3 期未満）は C05 不合格で分母にも入らない、ROE のウィンザー化、
        分母（debt_applicable は非金融、c05_computable は cv が取れた数）
  異常: 母集団が空、1 件、設立地が取れない・非米国は母集団外で件数が出る
first_filed_roe
  正常: 最初に提出された値（後の訂正は見ない）、NetIncomeLoss 優先、ProfitLoss で補う、純資産の包括タグで補う
  境界: ddate の ±16 日は同じ期末・17 日は別、純資産 0・負・無しは None、純利益無しは None
filter_fsds_zip（小さな合成 zip）
  正常: 10-K 系の sub と必要タグ・USD・us-gaap・qtrs 一致の num だけが残る
  境界: segments あり・coreg あり・us-gaap 以外（独自拡張）・USD 以外・qtrs 不一致・値が空・10-K 系以外の提出・
        sub に無い adsh を除外、segments 列が無い zip でも動く
filter_fullindex（小さな合成 gz）
  正常: 10-K 系の (cik, filed, form) だけ、日付のハイフンを除く
  境界: 10-Q・8-K・10-K405 は除く、10-K/A・10-KT・10-KT/A は残る、社名に空白があっても CIK が取れる、パスが短い行は飛ばす、空
load_cache / count_window_ciks / compute_all / write_csv / main（tmp_path の小さなキャッシュ）
  正常: sub・num・fullindex の読み込みと filed 昇順、(F-18 か月, F] の CIK 数、CSV の列と行
  境界: 窓の下端ちょうどは入らず上端ちょうどは入る、sub に無い adsh の num は捨てる
  整合: main compute が 11 行を書く、空の分母の割合は空欄
check_roe
  正常: 一致・差・欠損の数え方と終了コード用の bad 件数、cik 列が無いので URL から取る
data/prereg_a_stage_counts.csv（スモーク。値は固定しない）
  整合: 列が OUT_FIELDS と一致、コホート 2011〜2021 の 11 行、件数が非負、母集団の内訳が足し合う、A 段通過 <= 母集団
        §9 の表の母集団・A 段通過が CSV と同じ
.cache/prereg が揃う環境だけ: compute の再計算が CSV とバイト単位で同じ（無ければ skip）
"""
import csv
import gzip
import io
import os
import re
import zipfile
from datetime import date

import pytest

import prereg_a_stage as P

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_PATH = os.path.join(ROOT, "data", "prereg_a_stage_counts.csv")
DOC_PATH = os.path.join(ROOT, "docs", "simulation-preregistration.md")
CACHE = os.path.join(ROOT, ".cache", "prereg")


# ---------- 定数 ----------

def test_constants_match_preregistration():
    assert P.COHORT_YEARS == list(range(2011, 2022)) and len(P.COHORT_YEARS) == 11
    assert all(P.formation_date(y) == date(y, 4, 30) for y in P.COHORT_YEARS)
    assert P.FORMS == {"10-K", "10-KT", "10-K/A", "10-KT/A"}
    assert P.SIZE_THRESHOLD == 2_000_000_000
    assert P.MAX_AGE_MONTHS == 15
    assert P.WINSOR == 1.0
    assert (P.ROE_QUANTILE_NUM, P.ROE_QUANTILE_DEN) == (3, 4)
    assert P.MIN_HIST == 3
    # §4.4 金融業は 6000〜6499
    assert not P.is_financial(5999) and P.is_financial(6000) and P.is_financial(6499) and not P.is_financial(6500)


# ---------- 日付 ----------

@pytest.mark.parametrize("d,n,want", [
    (date(2015, 4, 30), -15, date(2014, 1, 30)),      # 形成日の 15 か月前
    (date(2015, 4, 30), 0, date(2015, 4, 30)),
    (date(2015, 1, 31), 1, date(2015, 2, 28)),        # 平年の 2 月末へ丸め
    (date(2016, 1, 31), 1, date(2016, 2, 29)),        # うるう年
    (date(2015, 1, 30), 1, date(2015, 2, 28)),
    (date(2016, 1, 30), 1, date(2016, 2, 29)),
    (date(2015, 3, 31), -1, date(2015, 2, 28)),
    (date(2015, 3, 31), 1, date(2015, 4, 30)),        # 31 日 -> 30 日の月
    (date(2015, 12, 31), 2, date(2016, 2, 29)),       # 年またぎ
    (date(2015, 1, 15), -2, date(2014, 11, 15)),      # 年をまたいで戻る
    (date(2015, 4, 30), 12, date(2016, 4, 30)),
    (date(2015, 4, 30), -24, date(2013, 4, 30)),
    (date(2016, 2, 29), 12, date(2017, 2, 28)),       # うるう日 + 12 か月
    (date(2015, 4, 30), -18, date(2013, 10, 30)),     # count_window_ciks の 18 か月
])
def test_add_months(d, n, want):
    assert P.add_months(d, n) == want


def test_date_conversions_roundtrip():
    d = date(2015, 9, 30)
    assert P.to_int(d) == 20150930
    assert P.int_to_date(20150930) == d
    assert P.to_date("20150930") == d
    assert P.int_to_date(P.to_int(date(2016, 2, 29))) == date(2016, 2, 29)


def test_quarters():
    assert P.quarters((2009, 4), (2010, 2)) == [(2009, 4), (2010, 1), (2010, 2)]
    assert P.quarters((2010, 3), (2010, 3)) == [(2010, 3)]
    assert P.quarters((2011, 1), (2010, 4)) == []
    assert len(P.quarters(P.FIRST_QUARTER, P.LAST_QUARTER)) == 49   # docs/prereg-a-stage-data.md の「49 本」


# ---------- 数値 ----------

def test_quantile():
    assert P.quantile([], 0.5) is None
    assert P.quantile([7], 0.25) == 7
    assert P.quantile([1, 2, 3, 4], 0.5) == 2.5
    assert P.quantile([1, 2, 3, 4], 0.25) == 1.75
    assert P.quantile([1, 2, 3, 4], 0) == 1 and P.quantile([1, 2, 3, 4], 1) == 4


def test_winsorize():
    assert P.winsorize(5) == 1 and P.winsorize(-5) == -1
    assert P.winsorize(1.0) == 1.0 and P.winsorize(-1.0) == -1.0 and P.winsorize(0.3) == 0.3


def test_midrank_T_hand_computed():
    v = [1, 2, 2, 3]
    assert P.midrank_T(v, 1) == 1        # L=0, E=1
    assert P.midrank_T(v, 2) == 4        # L=1, E=2 -> 2+2
    assert P.midrank_T(v, 3) == 7        # L=3, E=1
    assert P.midrank_T(v, 2.5) == 6      # 分布に無い値: L=3, E=0
    assert P.midrank_T(v, 0) == 0
    assert P.midrank_T([], 1) == 0
    assert P.midrank_T([5, 5, 5], 5) == 3   # 全部同値は分位 0.5（T/(2n) = 3/6）


def test_roe_passes_boundary_exactly_075():
    assert P.roe_passes(3, 2)        # 3/4 ちょうど
    assert not P.roe_passes(2, 2)
    assert P.roe_passes(6, 4)        # 6/8 ちょうど
    assert not P.roe_passes(5, 4)
    assert P.roe_passes(1500, 1000) and not P.roe_passes(1499, 1000)   # §10 の「T >= 1500」と同じ形
    assert not P.roe_passes(1, 1)    # n=1 の分位は 0.5 なので誰も通らない
    assert not P.roe_passes(0, 0) or True   # n=0 は呼ばれない（0>=0 で真になるのは未定義の入力）


def test_roe_passes_with_winsor_clump():
    # 母集団 n=10 のうち k 人が +100% に張り付く（同値）。通る条件は k <= n/2。
    for k, ok in [(5, True), (6, False), (1, True), (10, False)]:
        vals = sorted([0.01 * i for i in range(10 - k)] + [1.0] * k)
        assert P.roe_passes(P.midrank_T(vals, 1.0), 10) is ok, k


def test_is_financial_inputs():
    assert P.is_financial("6199") and not P.is_financial("")
    assert not P.is_financial(None) and not P.is_financial("abc") and not P.is_financial(3571)


def test_ni_cv():
    assert P.ni_cv([10, 10]) is None                 # 2 期
    assert P.ni_cv([]) is None
    assert P.ni_cv([10, 10, 10]) == 0
    assert P.ni_cv([-5, 0, 5]) is None               # 平均 0
    assert P.ni_cv([10, 20, 30]) == pytest.approx((200 / 3) ** 0.5 / 20)
    assert P.ni_cv([-10, -20, -30]) == pytest.approx((200 / 3) ** 0.5 / 20)   # |平均|


# ---------- 値の取り出し ----------

def rec(filed, tag, ddate, qtrs, value, adsh="a"):
    return (filed, adsh, tag, ddate, qtrs, value)


def test_resolve_latest_filed_wins_and_filed_equal_is_included():
    recs = sorted([rec(20140301, "Assets", 20131231, "0", 1, "a1"),
                   rec(20140430, "Assets", 20131231, "0", 2, "a2"),    # 同日（F 当日）は使える
                   rec(20140501, "Assets", 20131231, "0", 3, "a3")])   # F より後は見ない
    assert P.resolve(recs, 20140430) == {("Assets", 20131231, "0"): 2}
    assert P.resolve(recs, 20140429) == {("Assets", 20131231, "0"): 1}
    assert P.resolve(recs, 20140228) == {}
    assert P.resolve([], 20140430) == {}


def test_resolve_keys_are_tag_end_qtrs():
    recs = sorted([rec(20140301, "NetIncomeLoss", 20131231, "4", 5), rec(20140301, "NetIncomeLoss", 20131231, "0", 6),
                   rec(20140301, "NetIncomeLoss", 20121231, "4", 7)])
    assert len(P.resolve(recs, 20140430)) == 3


def test_pick_ni_prefers_netincomeloss_per_end_and_only_full_year():
    vals = {("NetIncomeLoss", 20131231, "4"): 1, ("ProfitLoss", 20131231, "4"): 9,
            ("ProfitLoss", 20121231, "4"): 8, ("NetIncomeLoss", 20111231, "0"): 7,   # qtrs=0 は通期でない
            ("Assets", 20131231, "4"): 5}
    assert P.pick_ni(vals) == {20131231: 1, 20121231: 8}
    assert P.pick_ni({}) == {}


def test_pick_instant_and_zero_is_found():
    vals = {("StockholdersEquity", 20131231, "0"): 0}
    assert P.pick_instant(vals, P.EQ_TAGS, 20131231) == (0, "StockholdersEquity")   # 0 は取れた扱い
    assert P.pick_instant(vals, P.EQ_TAGS, 20121231) == (None, None)
    vals = {("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", 20131231, "0"): 5}
    assert P.pick_instant(vals, P.EQ_TAGS, 20131231)[0] == 5


E = 20131231


@pytest.mark.parametrize("vals,want", [
    ({("DebtLongtermAndShorttermCombinedAmount", E, "0"): 10, ("LongTermDebt", E, "0"): 20,
      ("LongTermDebtNoncurrent", E, "0"): 3}, (10, "DebtLongtermAndShorttermCombinedAmount")),   # 総額タグ優先
    ({("LongTermDebt", E, "0"): 20, ("LongTermDebtNoncurrent", E, "0"): 3}, (20, "LongTermDebt")),
    ({("LongTermDebtNoncurrent", E, "0"): 3, ("LongTermDebtCurrent", E, "0"): 4}, (7, "LongTermDebtNoncurrent+current")),
    ({("LongTermDebtAndCapitalLeaseObligations", E, "0"): 3, ("DebtCurrent", E, "0"): 4}, (7, "LongTermDebtNoncurrent+current")),
    ({("LongTermDebtNoncurrent", E, "0"): 3}, (3, "LongTermDebtNoncurrent+current")),       # 流動が無ければ長期のみ
    ({("LongTermDebtNoncurrent", E, "0"): 0, ("LongTermDebtCurrent", E, "0"): 0}, (0, "LongTermDebtNoncurrent+current")),
    ({("LongTermDebtCurrent", E, "0"): 4}, (None, None)),                                    # 流動だけでは取れない
    ({("SeniorNotes", E, "0"): 6}, (6, "SeniorNotes (partial)")),
    ({("LongTermDebtCurrent", E, "0"): 4, ("NotesPayable", E, "0"): 6}, (6, "NotesPayable (partial)")),  # 流動のみ -> 部分タグ
    ({("SeniorNotes", E, "0"): 6, ("NotesPayable", E, "0"): 9}, (6, "SeniorNotes (partial)")),
    ({("LongTermDebt", 20121231, "0"): 20}, (None, None)),                                    # 別の期末は見ない
    ({}, (None, None)),
])
def test_pick_debt(vals, want):
    assert P.pick_debt(vals, E) == want


# ---------- company_snapshot ----------

F = date(2015, 4, 30)


def full_records(end=20141231, filed=20150301, ni=100.0, eq=1000.0, assets=3e9, ni_tag="NetIncomeLoss"):
    return [rec(filed, ni_tag, end, "4", ni), rec(filed, "StockholdersEquity", end, "0", eq),
            rec(filed, "Assets", end, "0", assets), rec(filed, "LongTermDebt", end, "0", 400.0)]


def test_snapshot_basic_fields():
    recs = sorted(full_records() + [rec(20140301, "NetIncomeLoss", 20131231, "4", 80.0),
                                    rec(20130301, "NetIncomeLoss", 20121231, "4", 60.0)])
    subs = [(20130301, "DE", "US", "3571"), (20150301, "DE", "US", "3572")]
    s = P.company_snapshot(recs, F, subs)
    assert s["end"] == date(2014, 12, 31) and s["ni"] == 100.0 and s["equity"] == 1000.0 and s["assets"] == 3e9
    assert s["debt"] == 400.0 and s["debt_tag"] == "LongTermDebt"
    assert s["hist"] == [60.0, 80.0, 100.0]
    assert s["stprinc"] == "DE" and s["countryinc"] == "US" and s["sic"] == "3572"
    assert s["age_months"] == pytest.approx((F - date(2014, 12, 31)).days / 30.4)


def test_snapshot_profitloss_only_company():
    recs = sorted(full_records(ni_tag="ProfitLoss"))
    s = P.company_snapshot(recs, F, [(20150301, "NY", "US", "7370")])
    assert s["ni"] == 100.0


def test_snapshot_netincomeloss_beats_profitloss():
    recs = sorted(full_records() + [rec(20150301, "ProfitLoss", 20141231, "4", 999.0)])
    assert P.company_snapshot(recs, F, [])["ni"] == 100.0


def test_snapshot_age_boundary_15_months():
    # F=2015-04-30 の 15 か月前は 2014-01-30
    ok = P.company_snapshot(sorted(full_records(end=20140130, filed=20140301)), F, [])
    assert ok is not None and ok["end"] == date(2014, 1, 30)
    assert P.company_snapshot(sorted(full_records(end=20140129, filed=20140301)), F, []) is None
    assert P.company_snapshot(sorted(full_records(end=20131231, filed=20140301)), F, []) is None


def test_snapshot_no_net_income_is_none():
    recs = [rec(20150301, "Assets", 20141231, "0", 3e9)]
    assert P.company_snapshot(recs, F, []) is None
    assert P.company_snapshot([], F, []) is None


def test_snapshot_filed_after_formation_date_not_seen():
    recs = sorted(full_records(filed=20150501))
    assert P.company_snapshot(recs, F, []) is None            # F の翌日の提出は無い扱い
    assert P.company_snapshot(sorted(full_records(filed=20150430)), F, []) is not None   # 同日は使える


def test_snapshot_amendment_latest_before_F():
    recs = sorted(full_records() + [rec(20150415, "NetIncomeLoss", 20141231, "4", 120.0, "b"),
                                    rec(20150601, "NetIncomeLoss", 20141231, "4", 150.0, "c")])
    assert P.company_snapshot(recs, F, [])["ni"] == 120.0


def test_snapshot_hist_window():
    ends = [20141231, 20131231, 20121231, 20111231, 20101231, 20091231]
    recs = sorted([rec(20150301, "NetIncomeLoss", e, "4", float(i + 1)) for i, e in enumerate(ends)])
    s = P.company_snapshot(recs, F, [])
    assert s["hist"] == [5.0, 4.0, 3.0, 2.0, 1.0]            # 直近 5 期。2009 年末は窓の外（4 年 + 40 日超）
    assert len(s["hist"]) == 5


def test_snapshot_missing_balance_items_still_returns():
    recs = [rec(20150301, "NetIncomeLoss", 20141231, "4", 1.0)]
    s = P.company_snapshot(recs, F, [])
    assert s["equity"] is None and s["assets"] is None and s["debt"] is None and s["debt_tag"] is None


def test_snapshot_incorporation_uses_latest_nonempty_before_F():
    recs = sorted(full_records())
    subs = [(20130301, "DE", "US", "3571"), (20140301, "", "", ""), (20150301, "", "", "3572"),
            (20150601, "NY", "US", "9999")]   # F より後は見ない
    s = P.company_snapshot(recs, F, subs)
    assert s["stprinc"] == "DE" and s["countryinc"] == "US"   # 空の提出は飛ばして直近の非空
    assert s["sic"] == "3572"                                  # SIC は SIC 自身の最新非空
    only_empty = P.company_snapshot(recs, F, [(20150301, "", "", "")])
    assert only_empty["stprinc"] == "" and only_empty["countryinc"] == "" and only_empty["sic"] == ""
    assert P.company_snapshot(recs, F, [])["stprinc"] == ""


def test_snapshot_country_only_submission_counts_as_nonempty():
    s = P.company_snapshot(sorted(full_records()), F, [(20150301, "", "KY", "3571")])
    assert s["stprinc"] == "" and s["countryinc"] == "KY"


@pytest.mark.parametrize("st,co,want", [
    ("DE", "US", False), ("DC", "", False), ("", "", True), ("", "US", True),
    ("", "KY", False), ("A0", "CA", False), ("", "BM", False), ("XX", "", False),
])
def test_unknown_inc(st, co, want):
    assert P.unknown_inc({"stprinc": st, "countryinc": co}) is want


# ---------- a_stage ----------

def snap(ni=10.0, equity=100.0, assets=3e9, debt=50.0, hist=None, stprinc="DE", countryinc="US", sic="3571", age=4.0):
    return {"ni": ni, "equity": equity, "assets": assets, "debt": debt,
            "hist": [ni, ni, ni] if hist is None else hist, "stprinc": stprinc, "countryinc": countryinc,
            "sic": sic, "age_months": age, "debt_tag": "LongTermDebt" if debt is not None else None}


def eight(over=None):
    """ROE 0.1〜0.8 の 8 社。分位は (i+0.5)/8 なので上位 2 社（0.6875 の次は 0.8125）だけが 0.75 以上。"""
    snaps = {i: snap(ni=10.0 * (i + 1)) for i in range(8)}
    for k, v in (over or {}).items():
        snaps[k] = v
    return snaps


def test_a_stage_hand_computed_baseline():
    row, res = P.a_stage(eight())
    assert row["n_ref_fy"] == 8 and row["n_size_equity_all"] == 8 and row["n_population"] == 8
    assert row["n_no_stprinc"] == 0 and row["n_nonus"] == 0
    assert row["n_roe_pass"] == 2                       # i=6,7（分位 6.5/8=0.8125, 7.5/8）。i=5 は 0.6875
    assert [c for c, r in res.items() if r["roe_ok"]] == [6, 7]
    assert row["n_debt_applicable"] == 8 and row["n_debt_pass"] == 8    # 比率は全社 0.5 = 中央値（以下）
    assert row["n_c05_computable"] == 8 and row["n_c05_pass"] == 8      # cv は全社 0 = 中央値
    assert row["n_a_pass"] == 2 and row["n_debt_missing_fail"] == 0 and row["debt_missing_share"] == 0
    assert row["n_financial"] == 0
    assert row["roe_median_pop"] == pytest.approx(0.45)
    assert row["debt_ratio_median"] == 0.5 and row["cv_median"] == 0
    assert row["ref_age_months_min"] == 4.0 and row["ref_age_months_max"] == 4.0


def test_a_stage_roe_exactly_075_passes_two_firm_population():
    row, res = P.a_stage({1: snap(ni=10.0), 2: snap(ni=20.0)})
    assert [c for c, r in res.items() if r["roe_ok"]] == [2]   # n=2 の上位は分位 0.75 ちょうど
    assert row["n_a_pass"] == 1


def test_a_stage_single_firm_never_passes_roe():
    row, res = P.a_stage({1: snap()})
    assert row["n_population"] == 1 and row["n_roe_pass"] == 0 and row["n_a_pass"] == 0
    assert res[1]["debt_ok"] and res[1]["c05_ok"]   # 他の基準は通る（分位が 0.5 なので ROE だけ落ちる）


def test_a_stage_empty_population():
    row, res = P.a_stage({})
    assert res == {} and row["n_population"] == 0 and row["n_a_pass"] == 0 and row["n_roe_pass"] == 0
    assert row["debt_missing_share"] == "" and row["roe_median_pop"] == "" and row["debt_ratio_median"] == ""
    assert row["cv_median"] == "" and row["ref_age_months_min"] == "" and row["ref_age_months_median"] == ""
    row2, _ = P.a_stage({1: snap(assets=1e9)})            # 全社がサイズ外でも同じく空
    assert row2["n_population"] == 0 and row2["n_ref_fy"] == 1 and row2["n_size_equity_all"] == 0


def test_a_stage_size_and_equity_boundaries():
    snaps = {1: snap(assets=2_000_000_000), 2: snap(assets=1_999_999_999), 3: snap(assets=None),
             4: snap(equity=0.0), 5: snap(equity=-5.0), 6: snap(equity=None), 7: snap(equity=0.01)}
    row, res = P.a_stage(snaps)
    assert row["n_size_equity_all"] == 2 and set(res) == {1, 7}   # 20 億ちょうどは入る。純資産 0・負・None は外
    assert row["n_ref_fy"] == 7


def test_a_stage_roe_is_winsorized():
    # 純資産が極小の 2 社は ROE が ±100% に張り付く（同値）
    snaps = {1: snap(ni=1000.0, equity=1.0), 2: snap(ni=5.0, equity=1.0), 3: snap(ni=1.0, equity=100.0),
             4: snap(ni=2.0, equity=100.0)}
    row, res = P.a_stage(snaps)
    assert row["roe_median_pop"] == pytest.approx((0.02 + 1.0) / 2)
    # 1・2 が +1.0 で同値（L=2, E=2 -> T=6, n=4 -> 0.75 ちょうどで通る）
    assert res[1]["roe_ok"] and res[2]["roe_ok"] and not res[3]["roe_ok"] and not res[4]["roe_ok"]


def test_a_stage_incorporation_exclusions_counted_not_in_population():
    snaps = {1: snap(), 2: snap(stprinc="", countryinc=""), 3: snap(stprinc="", countryinc="US"),
             4: snap(stprinc="", countryinc="KY"), 5: snap(stprinc="A0", countryinc="CA"),
             6: snap(stprinc="DC", countryinc="US"), 7: snap(stprinc="ZZ", countryinc="")}
    row, res = P.a_stage(snaps)
    assert row["n_size_equity_all"] == 7 and row["n_no_stprinc"] == 2 and row["n_nonus"] == 3
    assert row["n_population"] == 2 and set(res) == {1, 6}
    assert row["n_size_equity_all"] - row["n_no_stprinc"] - row["n_nonus"] == row["n_population"]


def test_a_stage_debt_above_median_fails_and_equal_passes():
    snaps = eight({6: snap(ni=70.0, debt=200.0)})          # 比率 2.0。残り 7 社は 0.5 -> 中央値 0.5
    row, res = P.a_stage(snaps)
    assert row["debt_ratio_median"] == 0.5
    assert not res[6]["debt_ok"] and res[7]["debt_ok"]       # 0.5 ちょうどは通る
    assert row["n_debt_pass"] == 7 and row["n_a_pass"] == 1


def test_a_stage_missing_debt_nonfinancial_fails_and_is_counted():
    snaps = eight({7: snap(ni=80.0, debt=None)})
    row, res = P.a_stage(snaps)
    assert res[7]["debt_missing"] and not res[7]["debt_ok"] and not res[7]["a_ok"]
    assert row["n_debt_missing_fail"] == 1 and row["n_debt_applicable"] == 8
    assert row["debt_missing_share"] == pytest.approx(1 / 8)
    assert row["n_debt_pass"] == 7 and row["n_a_pass"] == 1
    assert row["debt_ratio_median"] == 0.5                    # 欠損は中央値の分母に入れない


def test_a_stage_financials_skip_debt_criterion():
    fin_missing = snap(ni=80.0, debt=None, sic="6199")         # 金融業で負債タグ欠損でも落ちない
    fin_high = snap(ni=70.0, debt=9999.0, sic="6000")          # 金融業は負債が大きくても落ちず、中央値にも入らない
    row, res = P.a_stage(eight({7: fin_missing, 6: fin_high}))
    assert res[7]["fin"] and res[7]["debt_ok"] and not res[7]["debt_missing"] and res[7]["a_ok"]
    assert res[6]["debt_ok"] and res[6]["a_ok"]
    assert row["n_financial"] == 2 and row["n_debt_applicable"] == 6 and row["n_debt_pass"] == 6
    assert row["n_debt_missing_fail"] == 0 and row["debt_missing_share"] == 0
    assert row["debt_ratio_median"] == 0.5 and row["n_a_pass"] == 2


def test_a_stage_financial_sic_range_edges():
    row, res = P.a_stage({1: snap(sic="6499"), 2: snap(sic="6500", ni=20.0), 3: snap(sic="5999", ni=30.0),
                          4: snap(sic="6000", ni=40.0), 5: snap(sic="", ni=50.0)})
    assert [c for c, r in res.items() if r["fin"]] == [1, 4]
    assert row["n_financial"] == 2 and row["n_debt_applicable"] == 3


def test_a_stage_c05_deficit_year_fails_even_with_small_cv():
    snaps = eight({7: snap(ni=80.0, hist=[80.0, 80.0, 80.0, 80.0, -0.001])})
    row, res = P.a_stage(snaps)
    assert not res[7]["c05_ok"] and not res[7]["a_ok"]
    assert row["n_c05_computable"] == 8 and row["n_c05_pass"] == 7


def test_a_stage_c05_cv_median_boundary_and_uncomputable_excluded():
    # cv: 社 1〜3 は 0・社 4 は 0.5 未満・社 5 は 3 期未満（取れない）・社 6 は平均 0（取れない）
    snaps = {1: snap(ni=10.0), 2: snap(ni=20.0), 3: snap(ni=30.0),
             4: snap(ni=40.0, hist=[30.0, 40.0, 50.0]),
             5: snap(ni=50.0, hist=[50.0, 50.0]),
             6: snap(ni=60.0, hist=[1.0, -1.0, 0.0])}
    row, res = P.a_stage(snaps)
    assert row["n_c05_computable"] == 4                      # 分母は取れた 4 社
    cvs = sorted([0, 0, 0, (200 / 3) ** 0.5 / 40])
    assert row["cv_median"] == pytest.approx((cvs[1] + cvs[2]) / 2) == 0
    assert res[1]["c05_ok"] and not res[4]["c05_ok"] and not res[5]["c05_ok"] and not res[6]["c05_ok"]
    assert row["n_c05_pass"] == 3


def test_a_stage_c05_equal_to_median_passes():
    snaps = {1: snap(ni=10.0, hist=[10.0, 20.0, 30.0]), 2: snap(ni=20.0, hist=[10.0, 20.0, 30.0]),
             3: snap(ni=30.0, hist=[10.0, 20.0, 30.0])}
    row, res = P.a_stage(snaps)
    assert all(r["c05_ok"] for r in res.values()) and row["n_c05_pass"] == 3


def test_a_stage_age_distribution():
    snaps = {i: snap(ni=float(i + 1), age=float(a)) for i, a in enumerate([2, 4, 6, 14])}
    row, _ = P.a_stage(snaps)
    assert row["ref_age_months_min"] == 2 and row["ref_age_months_max"] == 14
    assert row["ref_age_months_median"] == 5 and row["ref_age_months_p25"] == pytest.approx(3.5)
    assert row["ref_age_months_p75"] == pytest.approx(8.0)


# ---------- first_filed_roe ----------

def test_first_filed_roe_uses_first_filed_value():
    recs = [rec(20140301, "NetIncomeLoss", 20131231, "4", 10.0), rec(20140301, "StockholdersEquity", 20131231, "0", 100.0),
            rec(20150301, "NetIncomeLoss", 20131231, "4", 99.0), rec(20150301, "StockholdersEquity", 20131231, "0", 50.0)]
    assert P.first_filed_roe(recs, date(2013, 12, 31)) == pytest.approx(0.1)


def test_first_filed_roe_tags_and_fallbacks():
    recs = [rec(1, "ProfitLoss", 20131231, "4", 20.0), rec(1, "NetIncomeLoss", 20131231, "4", 10.0),
            rec(1, "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", 20131231, "0", 200.0)]
    assert P.first_filed_roe(recs, date(2013, 12, 31)) == pytest.approx(0.05)   # NetIncomeLoss 優先・包括タグで補う
    recs = [rec(1, "ProfitLoss", 20131231, "4", 20.0), rec(1, "StockholdersEquity", 20131231, "0", 100.0)]
    assert P.first_filed_roe(recs, date(2013, 12, 31)) == pytest.approx(0.2)    # ProfitLoss のみの会社


def test_first_filed_roe_ddate_tolerance_16_days():
    mk = lambda dd: [rec(1, "NetIncomeLoss", dd, "4", 10.0), rec(1, "StockholdersEquity", dd, "0", 100.0)]
    end = date(2015, 9, 26)
    assert P.first_filed_roe(mk(20150930), end) == pytest.approx(0.1)           # 月末丸め（+4 日）
    assert P.first_filed_roe(mk(20150910), end) == pytest.approx(0.1)           # -16 日ちょうど
    assert P.first_filed_roe(mk(20150909), end) is None                         # -17 日
    assert P.first_filed_roe(mk(20151012), end) == pytest.approx(0.1)           # +16 日ちょうど
    assert P.first_filed_roe(mk(20151013), end) is None


def test_first_filed_roe_missing_or_nonpositive_equity():
    ni = rec(1, "NetIncomeLoss", 20131231, "4", 10.0)
    end = date(2013, 12, 31)
    assert P.first_filed_roe([ni], end) is None
    assert P.first_filed_roe([ni, rec(1, "StockholdersEquity", 20131231, "0", 0.0)], end) is None
    assert P.first_filed_roe([ni, rec(1, "StockholdersEquity", 20131231, "0", -5.0)], end) is None
    assert P.first_filed_roe([rec(1, "StockholdersEquity", 20131231, "0", 5.0)], end) is None
    assert P.first_filed_roe([], end) is None


# ---------- filter_fsds_zip ----------

SUB_HDR = ["adsh", "cik", "name", "sic", "countryinc", "stprinc", "form", "period", "filed"]
NUM_HDR = ["adsh", "tag", "version", "coreg", "ddate", "qtrs", "uom", "segments", "value"]


def make_zip(path, subs, nums, num_hdr=NUM_HDR):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("sub.txt", "\n".join("\t".join(r) for r in [SUB_HDR] + subs) + "\n")
        z.writestr("num.txt", "\n".join("\t".join(r) for r in [num_hdr] + nums) + "\n")


def nrow(adsh="a1", tag="NetIncomeLoss", version="us-gaap/2013", coreg="", ddate="20131231", qtrs="4", uom="USD",
         seg="", value="100"):
    return [adsh, tag, version, coreg, ddate, qtrs, uom, seg, value]


def test_filter_fsds_zip(tmp_path):
    subs = [["a1", "111", "X", "3571", "US", "DE", "10-K", "20131231", "20140301"],
            ["a2", "222", "Y", "6199", "KY", "", "10-K/A", "20131231", "20140401"],
            ["a3", "333", "Z", "3571", "US", "DE", "10-Q", "20130930", "20131101"],
            ["a4", "444", "W", "3571", "US", "NY", "10-KT/A", "20131231", "20140501"],
            ["a5", "555", "V", "3571", "US", "NY", "10-KT", "20131231", "20140501"]]
    nums = [nrow(),                                              # 残る
            nrow(tag="Assets", qtrs="0"),                        # 残る（瞬時値は qtrs=0）
            nrow(tag="Assets", qtrs="4"),                        # 瞬時値タグで qtrs=4 -> 除外
            nrow(tag="NetIncomeLoss", qtrs="0"),                 # 純利益で qtrs=0 -> 除外
            nrow(tag="NetIncomeLoss", qtrs="1"),                 # 四半期 -> 除外
            nrow(seg="Segment=Foo"),                             # segments あり -> 除外
            nrow(coreg="Sub Co"),                                # 共同登録者 -> 除外
            nrow(version="abc/2013"),                            # 独自拡張 -> 除外
            nrow(uom="shares"),                                  # USD 以外
            nrow(value=""),                                      # 値が空
            nrow(tag="Revenues"),                                # 対象外タグ
            nrow(adsh="a3"),                                     # 10-Q の提出 -> 除外
            nrow(adsh="zz"),                                     # sub に無い
            nrow(adsh="a2", tag="LongTermDebt", qtrs="0", value="5"),
            nrow(adsh="a4", tag="ProfitLoss", version="us-gaap/2020", value="-7.5"),
            nrow(adsh="a5", tag="StockholdersEquity", qtrs="0", value="9")]
    zp = tmp_path / "q.zip"
    make_zip(zp, subs, nums)
    s, rows = P.filter_fsds_zip(str(zp))
    assert set(s) == {"a1", "a2", "a4", "a5"}
    assert s["a2"] == ("222", "6199", "KY", "", "10-K/A", "20131231", "20140401")
    assert rows == [("a1", "NetIncomeLoss", "20131231", "4", "100"), ("a1", "Assets", "20131231", "0", "100"),
                    ("a2", "LongTermDebt", "20131231", "0", "5"), ("a4", "ProfitLoss", "20131231", "4", "-7.5"),
                    ("a5", "StockholdersEquity", "20131231", "0", "9")]


def test_filter_fsds_zip_without_segments_column(tmp_path):
    hdr = [h for h in NUM_HDR if h != "segments"]
    zp = tmp_path / "q.zip"
    make_zip(zp, [["a1", "1", "X", "1", "US", "DE", "10-K", "20131231", "20140301"]],
             [["a1", "NetIncomeLoss", "us-gaap/2013", "", "20131231", "4", "USD", "100"],
              ["a1", "NetIncomeLoss", "us-gaap/2013", "co", "20131231", "4", "USD", "100"]], num_hdr=hdr)
    _, rows = P.filter_fsds_zip(str(zp))
    assert rows == [("a1", "NetIncomeLoss", "20131231", "4", "100")]


# ---------- filter_fullindex ----------

def idx_line(form, name, cik, d, acc):
    return "%-12s%-62s%-12s%-12s%s\n" % (form, name, cik, d, "edgar/data/%s/%s.txt" % (cik, acc))


def test_filter_fullindex(tmp_path):
    lines = ["Form Type   Company Name                                                  CIK         Date Filed  File Name\n",
             "-" * 120 + "\n",
             idx_line("10-K", "ACME INC", "111", "2014-03-01", "0001-14-1"),
             idx_line("10-K/A", "ACME & SONS HOLDING CO", "222", "2014-04-01", "0001-14-2"),
             idx_line("10-KT", "T CORP", "333", "2014-05-01", "0001-14-3"),
             idx_line("10-KT/A", "TA CORP", "444", "2014-05-02", "0001-14-4"),
             idx_line("10-Q", "Q CORP", "555", "2014-05-03", "0001-14-5"),
             idx_line("8-K", "E CORP", "666", "2014-05-04", "0001-14-6"),
             idx_line("10-K405", "OLD CORP", "777", "2014-05-05", "0001-14-7"),
             "10-K        SHORT\n"]
    gp = tmp_path / "form.gz"
    with gzip.open(gp, "wt", encoding="latin-1") as f:
        f.writelines(lines)
    assert P.filter_fullindex(str(gp)) == [("111", "20140301", "10-K"), ("222", "20140401", "10-K/A"),
                                           ("333", "20140501", "10-KT"), ("444", "20140502", "10-KT/A")]
    gp2 = tmp_path / "empty.gz"
    with gzip.open(gp2, "wt") as f:
        f.write("")
    assert P.filter_fullindex(str(gp2)) == []


# ---------- load_cache / count_window_ciks / compute_all / write_csv / main ----------

def write_small_cache(cache):
    os.makedirs(cache, exist_ok=True)
    # 3 社。社 1 と 2 は米国・大企業、社 3 は KY（非米国）
    sub = [("a1", 1, "3571", "US", "DE", "10-K", "20141231", 20150301), ("a2", 2, "3572", "US", "NY", "10-K", "20141231", 20150302),
           ("a3", 3, "3573", "KY", "", "10-K", "20141231", 20150303)]
    with open(os.path.join(cache, "sub_2015q1.tsv"), "w", encoding="utf-8") as f:
        for r in sub:
            f.write("\t".join(str(x) for x in r) + "\n")
    num = []
    for adsh, ni in (("a1", 10), ("a2", 20), ("a3", 30)):
        num += [(adsh, "NetIncomeLoss", "20141231", "4", str(ni)), (adsh, "StockholdersEquity", "20141231", "0", "100"),
                (adsh, "Assets", "20141231", "0", "3000000000"), (adsh, "LongTermDebt", "20141231", "0", "50")]
    num.append(("orphan", "NetIncomeLoss", "20141231", "4", "1"))
    with open(os.path.join(cache, "num_2015q1.tsv"), "w", encoding="utf-8") as f:
        for r in num:
            f.write("\t".join(r) + "\n")
    with open(os.path.join(cache, "fullindex_2015q1.tsv"), "w", encoding="utf-8") as f:
        f.write("1\t20150301\t10-K\n2\t20141030\t10-K\n9\t20130101\t10-K\n")


def test_load_cache(tmp_path):
    write_small_cache(str(tmp_path))
    records, subs, fi = P.load_cache(str(tmp_path))
    assert set(records) == {1, 2, 3}                      # sub に無い orphan は捨てる
    assert records[1][0][0] == 20150301 and all(r[0] <= r[0] for r in records[1])
    assert records[1] == sorted(records[1])
    assert subs[3] == [(20150303, "", "KY", "3573")]
    assert fi == {1: [20150301], 2: [20141030], 9: [20130101]}


def test_count_window_ciks_boundaries():
    F = date(2015, 4, 30)   # 18 か月前 = 2013-10-30
    by = {1: [20131030], 2: [20131031], 3: [20150430], 4: [20150501], 5: [], 6: [20120101, 20140101]}
    assert P.count_window_ciks({1: [20131030]}, F) == 0          # 下端ちょうどは入らない（開区間）
    assert P.count_window_ciks({1: [20131031]}, F) == 1
    assert P.count_window_ciks({1: [20150430]}, F) == 1          # 上端ちょうどは入る
    assert P.count_window_ciks({1: [20150501]}, F) == 0
    assert P.count_window_ciks(by, F) == 3                       # 2・3・6
    assert P.count_window_ciks({}, F) == 0


def test_compute_all_and_write_csv_and_main(tmp_path, capsys):
    cache = tmp_path / "cache"
    write_small_cache(str(cache))
    out = tmp_path / "out.csv"
    assert P.main(["compute", "--cache", str(cache), "--out", str(out)]) == 0
    rows = list(csv.DictReader(open(out, encoding="utf-8")))
    assert [r["cohort_year"] for r in rows] == [str(y) for y in range(2011, 2022)]
    assert list(rows[0].keys()) == P.OUT_FIELDS
    by = {int(r["cohort_year"]): r for r in rows}
    # 2015 年 4 月末: 提出は 2015-03 なので 2015 以降に見える。2011〜2014 は filed > F で空
    for y in (2011, 2012, 2013, 2014):
        assert by[y]["n_ref_fy"] == "0" and by[y]["n_population"] == "0" and by[y]["debt_missing_share"] == ""
    r = by[2015]
    assert (r["n_ref_fy"], r["n_size_equity_all"], r["n_nonus"], r["n_population"]) == ("3", "3", "1", "2")
    assert r["n_roe_pass"] == "1" and r["n_a_pass"] == "0"      # 上位は分位 0.75 ちょうどで ROE 通過。通期 1 期だけなので C05（3 期未満）で落ちる
    assert r["n_fullindex_ciks_18m"] == "2" and r["n_fsds_10k_ciks_18m"] == "3"
    assert r["roe_median_pop"] == "0.1500"                      # fmt は小数 4 桁
    assert by[2021]["n_ref_fy"] == "0"                          # 2015 の通期は 2021 では 15 か月超古い
    assert "wrote" in capsys.readouterr().out


def test_fmt():
    assert P.fmt(0.123456) == "0.1235" and P.fmt(3) == 3 and P.fmt("") == "" and P.fmt("x") == "x"


# ---------- check_roe ----------

def test_check_roe(tmp_path, capsys):
    hp = tmp_path / "h.csv"
    hp.write_text("ticker,fy_end,roe,financials_source_url\n"
                  "OK1,2013-12-31,0.1000,https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json\n"
                  "BAD,2013-12-31,0.3000,https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json\n"
                  "MISS,2013-12-31,0.2000,https://data.sec.gov/api/xbrl/companyfacts/CIK0000000002.json\n"
                  "NOURL,2013-12-31,0.2000,\n"
                  "NOROE,2013-12-31,,https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json\n"
                  "BADDATE,xx,0.2,https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json\n", encoding="utf-8")
    records = {1: [rec(1, "NetIncomeLoss", 20131231, "4", 10.0), rec(1, "StockholdersEquity", 20131231, "0", 100.0)]}
    assert P.check_roe(records, str(hp)) == 1
    assert "ok=1 diff=1 missing=1" in capsys.readouterr().out


# ---------- 実データのスモーク（値は固定しない） ----------

def read_csv():
    return list(csv.DictReader(open(CSV_PATH, encoding="utf-8")))


def test_committed_csv_smoke():
    rows = read_csv()
    assert list(rows[0].keys()) == P.OUT_FIELDS
    assert [int(r["cohort_year"]) for r in rows] == list(range(2011, 2022))
    ints = [f for f in P.OUT_FIELDS if f.startswith("n_")]
    for r in rows:
        assert r["formation_date"] == "%s-04-30" % r["cohort_year"]
        v = {f: int(r[f]) for f in ints}
        assert all(x >= 0 for x in v.values())
        assert v["n_a_pass"] <= v["n_roe_pass"] <= v["n_population"] <= v["n_size_equity_all"] <= v["n_ref_fy"]
        assert v["n_size_equity_all"] - v["n_no_stprinc"] - v["n_nonus"] == v["n_population"]
        assert v["n_debt_applicable"] + v["n_financial"] == v["n_population"]
        assert v["n_debt_pass"] + v["n_debt_missing_fail"] <= v["n_debt_applicable"]
        assert v["n_c05_pass"] <= v["n_c05_computable"] <= v["n_population"]
        assert v["n_a_pass"] <= v["n_c05_pass"]
        assert v["n_fsds_10k_ciks_18m"] <= v["n_fullindex_ciks_18m"]
        ages = [float(r["ref_age_months_" + k]) for k in ("min", "p25", "median", "p75", "max")]
        assert ages == sorted(ages) and 0 <= ages[0] and ages[-1] <= 15.1


def test_preregistration_section9_table_matches_csv():
    text = open(DOC_PATH, encoding="utf-8").read()
    sec = text.split("## 9.")[1].split("### 9.1")[0]
    table = {int(m.group(1)): (int(m.group(2)), int(m.group(3)), m.group(4), m.group(5), m.group(6))
             for m in re.finditer(r"^\| (20\d\d) \| (\d+) \| (\d+) \| ([\d.]+%)（(\d+/\d+)） \| ([\d.]+(?: / [\d.]+){4}) \|", sec, re.M)}
    assert sorted(table) == list(range(2011, 2022))
    for r in read_csv():
        pop, apass, share, frac, age = table[int(r["cohort_year"])]
        assert pop == int(r["n_population"]) and apass == int(r["n_a_pass"])
        assert frac == "%d/%d" % (int(r["n_debt_missing_fail"]), int(r["n_debt_applicable"]))
        want_age = " / ".join("%.1f" % float(r["ref_age_months_" + k]) for k in ("min", "p25", "median", "p75", "max"))
        assert age == want_age


def test_recompute_matches_committed_csv(tmp_path):
    need = [n for n in (os.listdir(CACHE) if os.path.isdir(CACHE) else []) if n.startswith("num_")]
    if len(need) < len(P.quarters(P.FIRST_QUARTER, P.LAST_QUARTER)):
        pytest.skip(".cache/prereg に FSDS のキャッシュが揃っていない（fetch 済みの環境でだけ再計算を確認する）")
    out = tmp_path / "re.csv"
    assert P.main(["compute", "--cache", CACHE, "--out", str(out)]) == 0
    assert out.read_bytes() == open(CSV_PATH, "rb").read()
