"""scripts/summarize.py のテスト。観点表（正常系 / 境界 / 異常系）。

to_float
  正常: "1.5" -> 1.5、"-2" -> -2.0、前後空白、0
  境界: 0 は欠損ではない（None にならない）
  異常: None / "" / 空白のみ / "nan" / "inf" / "-" / "abc" -> None
load_rows / values
  正常: CSV を dict 行で読む、指標列だけ数値を抜く
  境界: ヘッダのみ -> 空リスト、欠損値は values から落ちる
  異常: 列そのものが無い行 -> 無視
percentile
  正常: 線形補間（1..5 の 25% = 2）
  境界: 件数0 -> None、件数1 -> その値、p=0 / p=100 は最小 / 最大
describe
  正常: n/min/q1/median/q3/max/IQR÷|中央値|
  境界: 件数0 -> {"n": 0}、件数1 -> IQR=0、負の中央値は絶対値で割る
  異常: 中央値0 -> iqr_over_median は None（ゼロ除算しない）
share_within
  正常: >= と <= の割合
  境界: 閾値ちょうどの値は両方向とも「満たす」、空 -> None、全員/誰も満たさない
  異常: 未知の op（"<", ">", "==", ""）-> ValueError（黙って <= 扱いにしない。空の vals でも）
subset / era_of
  正常: 2008 以前 / 2009 以降の分類
  境界: 2008-12-31 は前期、2009-01-01 は後期
  異常: window_end 欠損・空・非数字・4桁に満たない数字（"20" "200" "99"）-> None（どちらの時代にも入らない）
summarize / format_report / build_reports
  正常: 全指標のキー、閾値の分母は指標のある行数
  境界: 空の行 -> "(no data)"、"-" 表示
build_reports: all / high / 2 つの時代
main
  正常: 終了コード0、標準出力にレポート
  異常: ヘッダのみ CSV -> "no rows" と終了コード1
スモーク: 本物の data/holdings.csv が読めて指標が計算でき、行数が下限（20 行）以上で必須列がある（値・行数は固定しない）
"""
import os

import pytest

import summarize as S

HEADER = "ticker,window_end,confidence,per,pbr,roe,debt_to_equity,ni_cv,loss_years\n"


def write_csv(tmp_path, body, header=HEADER, name="h.csv"):
    p = tmp_path / name
    p.write_text(header + body, encoding="utf-8")
    return str(p)


# ---- to_float ----
@pytest.mark.parametrize("s,exp", [("1.5", 1.5), ("-2", -2.0), ("  3 ", 3.0), ("0", 0.0), (0, 0.0)])
def test_to_float_ok(s, exp):
    assert S.to_float(s) == exp


@pytest.mark.parametrize("s", [None, "", "   ", "nan", "NaN", "inf", "-inf", "-", "abc", "1,5"])
def test_to_float_missing(s):
    assert S.to_float(s) is None


# ---- load_rows / values ----
def test_load_rows_header_only(tmp_path):
    assert S.load_rows(write_csv(tmp_path, "")) == []


def test_values_drops_missing_and_absent_column(tmp_path):
    rows = S.load_rows(write_csv(tmp_path, "A,2010-03-31,high,10,,0.2,nan,x,0\nB,2010-03-31,high,20,,,,,\n"))
    assert S.values(rows, "per") == [10.0, 20.0]
    assert S.values(rows, "pbr") == []
    assert S.values(rows, "roe") == [0.2]
    assert S.values(rows, "debt_to_equity") == []
    assert S.values(rows, "ni_cv") == []
    assert S.values(rows, "no_such_column") == []


# ---- percentile ----
def test_percentile_basic_and_edges():
    s = [1, 2, 3, 4, 5]
    assert S.percentile(s, 25) == 2
    assert S.percentile(s, 50) == 3
    assert S.percentile(s, 0) == 1
    assert S.percentile(s, 100) == 5
    assert S.percentile([1, 2], 50) == 1.5
    assert S.percentile([7], 25) == 7
    assert S.percentile([], 50) is None


# ---- describe ----
def test_describe_empty():
    assert S.describe([]) == {"n": 0}


def test_describe_single():
    d = S.describe([4.0])
    assert d["n"] == 1 and d["min"] == d["median"] == d["max"] == 4.0
    assert d["iqr_over_median"] == 0.0


def test_describe_normal_unsorted_input():
    d = S.describe([5, 1, 3, 2, 4])
    assert (d["min"], d["q1"], d["median"], d["q3"], d["max"]) == (1, 2, 3, 4, 5)
    assert d["iqr_over_median"] == pytest.approx(2 / 3)


def test_describe_median_zero_gives_none():
    d = S.describe([-1, 0, 1])
    assert d["median"] == 0
    assert d["iqr_over_median"] is None


def test_describe_negative_median_uses_abs():
    d = S.describe([-5, -3, -1])
    assert d["iqr_over_median"] == pytest.approx(2 / 3)
    assert d["iqr_over_median"] > 0


# ---- share_within ----
def test_share_within_boundaries_inclusive():
    assert S.share_within([0.15, 0.10], ">=", 0.15) == 0.5
    assert S.share_within([20.0, 25.0], "<=", 20.0) == 0.5


def test_share_within_empty_and_extremes():
    assert S.share_within([], ">=", 1) is None
    assert S.share_within([1, 2], ">=", 0) == 1.0
    assert S.share_within([1, 2], "<=", 0) == 0.0


@pytest.mark.parametrize("op", ["<", ">", "==", "", "=>", None])
def test_share_within_unknown_op_raises(op):
    with pytest.raises(ValueError):
        S.share_within([1, 2], op, 1)
    with pytest.raises(ValueError):
        S.share_within([], op, 1)


# ---- era_of / subset ----
@pytest.mark.parametrize("we,exp", [
    ("2008-12-31", "1999-2008"), ("2009-01-01", "2009-"), ("1999-03-31", "1999-2008"),
    ("2024-12-31", "2009-"), ("", None), ("abcd-01-01", None),
    ("20", None), ("200", None), ("99", None), ("2o24-01-01", None),
])
def test_era_of(we, exp):
    assert S.era_of({"window_end": we}) == exp


def test_era_of_missing_key_and_none():
    assert S.era_of({}) is None
    assert S.era_of({"window_end": None}) is None


def test_subset():
    rows = [{"a": 1}, {"a": 2}]
    assert S.subset(rows, lambda r: r["a"] > 1) == [{"a": 2}]


# ---- summarize / format_report / build_reports ----
def test_summarize_share_denominator_is_rows_with_metric():
    rows = [{"roe": "0.2"}, {"roe": "0.1"}, {"roe": ""}]
    stats, shares = S.summarize(rows)
    assert stats["roe"]["n"] == 2
    assert shares[("roe", ">=", 0.15)] == (0.5, 2)
    assert shares[("per", "<=", 20.0)] == (None, 0)
    assert set(stats) == set(S.METRICS)


def test_format_report_empty_rows_no_crash():
    out = S.format_report("t", [])
    assert "rows=0" in out and "(no data)" in out
    assert "-" in out


def test_format_report_negative_and_none_iqr():
    out = S.format_report("t", [{"roe": "-1"}, {"roe": "0"}, {"roe": "1"}])
    assert "roe" in out and "-1.000" in out


def test_build_reports_partition():
    rows = [
        {"confidence": "high", "window_end": "2005-03-31"},
        {"confidence": "low", "window_end": "2015-03-31"},
        {"confidence": "high", "window_end": ""},
    ]
    r = dict(S.build_reports(rows))
    assert len(r["all"]) == 3
    assert len(r["confidence=high"]) == 2
    assert len(r["era 1999-2008"]) == 1
    assert len(r["era 2009-"]) == 1  # 日付欠損行はどの時代にも入らない


# ---- main ----
def test_main_ok(tmp_path, capsys):
    p = write_csv(tmp_path, "A,2010-03-31,high,10,2,0.2,0.5,0.3,0\nB,2005-03-31,low,30,4,-0.1,,,2\n")
    assert S.main(["x", p]) == 0
    out = capsys.readouterr().out
    assert "== all (rows=2) ==" in out and "era 1999-2008" in out


def test_main_header_only_returns_1(tmp_path, capsys):
    assert S.main(["x", write_csv(tmp_path, "")]) == 1
    assert "no rows" in capsys.readouterr().out


def test_main_zero_byte_file(tmp_path, capsys):
    p = tmp_path / "e.csv"
    p.write_text("", encoding="utf-8")
    assert S.main(["x", str(p)]) == 1
    assert "no rows" in capsys.readouterr().out


def test_main_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        S.main(["x", str(tmp_path / "nope.csv")])


# ---- smoke: 本物のデータ ----
def test_real_holdings_smoke(capsys):
    rows = S.load_rows(S.DEFAULT_CSV)
    assert len(rows) >= 20  # 件数は固定しない（銘柄を足しても壊れない）
    for col in ["ticker", "window_end", "confidence", *S.METRICS]:
        assert col in rows[0]
    stats, _ = S.summarize(rows)
    assert all(stats[m]["n"] > 0 for m in ("per", "pbr", "roe"))
    assert S.main(["x"]) == 0
