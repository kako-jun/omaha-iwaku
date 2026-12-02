"""scripts/compare_baseline.py の純粋関数のテスト。観点表（正常系 / 境界 / 異常系）。

median / share_at_least
  正常: 奇数・偶数件の中央値、閾値以上の割合
  境界: 閾値ちょうどを含む（>= 0.75）、空 -> None、全員・誰も満たさない
binom_sf（P(X >= k)、X ~ Bin(n, p)。正確確率）
  正常: 手計算（n=3, p=0.5: k=1 -> 7/8、k=2 -> 1/2、k=3 -> 1/8、n=3, p=0.25, k=2 -> 5/32）
  境界: k=0 -> 1、k<0 -> 1、k=n -> p^n、k>n -> 0、n=0・k=0 -> 1、p=0 / p=1
  性質: k について単調非増加、k=1 は 1-(1-p)^n
percentile_array
  正常: 手計算（[1,2,3] -> 0,1/3,2/3、同値 [1,1,2] -> 1/6,1/6,2/3）
  境界: 空 -> []、1 件 -> [0]、全部同値、同値は同じ値、昇順で非減少、値は 0 以上 1 未満
  整合: build_baseline.midrank_percentile と一致（test_build_baseline 側で確認）
permutation_p（片側・+1 補正）
  正常: 手計算できる小例に対し p が理論値の許容内（1 銘柄で [0,1] の表・観測 1 -> 0.5）
  境界: 観測が表の最大より大きい -> ちょうど 1/(n+1)（+1 補正）、観測が最小以下 -> 1、
        観測と同値ちょうども数える、種固定で再現、n_sims 回の合計が (hits+1)/(n+1) の形
  異常: 空の表を含むとエラー（呼び出し側は空の表を渡さない前提）
summarize / format_summary
  正常: n・中央値・上位 25% の件数と割合・上位 50%・p 値、手計算（[0.9,0.8,0.1] -> k=2、二項 5/32）
  境界: n=0 -> 最小の辞書と "n=0"、分位がちょうど 0.75 は上位に数える
main
  正常: 合成 CSV と合成 universe で出力が出る（終了しない・外部取得なし）、見出しの項目
  境界: 大企業の分位が空の行は large から除く、分位が空の行は skipped に列挙
スモーク: 本物の data/baseline_roe_percentiles.csv を集計関数に通せる（件数・中央値は固定しない）。
  .cache の frames が揃うときだけ main を実データで走らせる（無ければ skip）
"""
import csv
import os

import pytest

import build_baseline as bb
import compare_baseline as cb
from test_build_baseline import make_universe, REAL_HOLDINGS, REAL_OUT


# ---------- median / share_at_least ----------

def test_median_and_share():
    assert cb.median([3, 1, 2]) == 2
    assert cb.median([1, 2, 3, 4]) == 2.5
    assert cb.median([]) is None
    assert cb.share_at_least([0.75, 0.5, 0.9, 0.1], 0.75) == 0.5     # ちょうどを含む
    assert cb.share_at_least([0.1, 0.2], 0.75) == 0.0
    assert cb.share_at_least([0.8, 0.9], 0.75) == 1.0
    assert cb.share_at_least([], 0.5) is None


# ---------- binom_sf ----------

@pytest.mark.parametrize("k,n,p,expected", [
    (1, 3, 0.5, 7 / 8), (2, 3, 0.5, 1 / 2), (3, 3, 0.5, 1 / 8),
    (2, 3, 0.25, 5 / 32),            # 3*(1/16)(3/4) + 1/64 = 10/64
    (0, 3, 0.5, 1.0), (-2, 3, 0.5, 1.0), (0, 0, 0.25, 1.0),
    (4, 3, 0.5, 0.0), (1, 0, 0.25, 0.0),
    (5, 5, 0.25, 0.25 ** 5),
    (1, 4, 0.0, 0.0), (4, 4, 1.0, 1.0),
])
def test_binom_sf_values(k, n, p, expected):
    assert cb.binom_sf(k, n, p) == pytest.approx(expected)


def test_binom_sf_properties():
    n, p = 12, 0.25
    vals = [cb.binom_sf(k, n, p) for k in range(0, n + 2)]
    assert all(a >= b for a, b in zip(vals, vals[1:]))
    assert cb.binom_sf(1, n, p) == pytest.approx(1 - (1 - p) ** n)
    assert cb.binom_sf(0, n, p) == 1.0 and vals[-1] == 0.0


# ---------- percentile_array ----------

def test_percentile_array_hand_computed():
    assert cb.percentile_array([1, 2, 3]) == pytest.approx([0, 1 / 3, 2 / 3])
    assert cb.percentile_array([1, 1, 2]) == pytest.approx([1 / 6, 1 / 6, 2 / 3])
    assert cb.percentile_array([]) == []
    assert cb.percentile_array([5]) == [0.0]
    assert cb.percentile_array([2, 2, 2, 2]) == pytest.approx([1.5 / 4] * 4)


def test_percentile_array_properties():
    v = sorted([-1.0, -1.0, 0.0, 0.1, 0.1, 0.1, 0.5, 1.0, 1.0])
    a = cb.percentile_array(v)
    assert all(x <= y for x, y in zip(a, a[1:]))
    assert all(0.0 <= x < 1.0 for x in a)
    for i in range(len(v) - 1):
        if v[i] == v[i + 1]:
            assert a[i] == a[i + 1]


# ---------- permutation_p ----------

def test_permutation_p_one_group_matches_theory():
    # 表 [0, 1]: 1 件引いて中央値 >= 1 になる確率 = 1/2
    p = cb.permutation_p([[0.0, 1.0]], 1.0, n_sims=20000, seed=1)
    assert abs(p - 0.5) < 0.02


def test_permutation_p_two_groups_theory():
    # 2 銘柄・各表 [0, 1]。中央値は平均。>= 0.5 になる確率 = 3/4、>= 1 は 1/4
    assert abs(cb.permutation_p([[0.0, 1.0], [0.0, 1.0]], 0.5, n_sims=20000, seed=2) - 0.75) < 0.02
    assert abs(cb.permutation_p([[0.0, 1.0], [0.0, 1.0]], 1.0, n_sims=20000, seed=2) - 0.25) < 0.02


def test_permutation_p_plus_one_correction_floor_and_ceiling():
    n = 500
    assert cb.permutation_p([[0.1, 0.2, 0.3]], 0.9, n_sims=n, seed=3) == pytest.approx(1 / (n + 1))
    assert cb.permutation_p([[0.1, 0.2, 0.3]], 0.0, n_sims=n, seed=3) == 1.0


def test_permutation_p_tie_with_observed_counts_as_hit():
    # 表が全部 0.5、観測も 0.5 ちょうど（浮動小数の許容 1e-12 内）-> すべて命中
    assert cb.permutation_p([[0.5, 0.5]], 0.5, n_sims=100, seed=1) == 1.0
    assert cb.permutation_p([[0.5]], 0.5 + 1e-13, n_sims=100, seed=1) == 1.0
    assert cb.permutation_p([[0.5]], 0.5 + 1e-9, n_sims=100, seed=1) == pytest.approx(1 / 101)


def test_permutation_p_seed_reproducible_and_discrete_form():
    g = [[0.0, 0.2, 0.9, 0.95], [0.1, 0.5, 0.6]]
    a = cb.permutation_p(g, 0.5, n_sims=1000, seed=42)
    b = cb.permutation_p(g, 0.5, n_sims=1000, seed=42)
    assert a == b
    assert abs(a * 1001 - round(a * 1001)) < 1e-9 and 1 <= round(a * 1001) <= 1001   # (hits+1)/(n+1)
    assert 0 < a <= 1


def test_permutation_p_default_seed_is_documented_value():
    assert cb.SEED == 20261202 and cb.N_SIMS == 100_000 and cb.TOP_Q == 0.75


def test_permutation_p_empty_table_raises():
    with pytest.raises(ValueError):
        cb.permutation_p([[]], 0.5, n_sims=10, seed=1)


# ---------- summarize / format_summary ----------

def test_summarize_hand_computed():
    s = cb.summarize("all", [0.9, 0.8, 0.1], [[0.0, 0.5, 0.9]] * 3, n_sims=200, seed=1)
    assert s["n"] == 3 and s["median"] == 0.8
    assert s["k_top25"] == 2 and s["share_top25"] == pytest.approx(2 / 3)
    assert s["share_top50"] == pytest.approx(2 / 3)
    assert s["p_binom_top25"] == pytest.approx(5 / 32)
    assert 0 < s["p_perm"] <= 1


def test_summarize_boundary_075_counts_as_top():
    s = cb.summarize("x", [0.75, 0.74999], [[0.0, 1.0]] * 2, n_sims=50, seed=1)
    assert s["k_top25"] == 1 and s["share_top50"] == 1.0


def test_summarize_empty():
    s = cb.summarize("large", [], [])
    assert s == {"label": "large", "n": 0}
    assert cb.format_summary(s) == "large: n=0"


def test_format_summary_contains_fields():
    s = cb.summarize("all", [0.9, 0.8, 0.1], [[0.0, 0.5, 0.9]] * 3, n_sims=100, seed=1)
    text = cb.format_summary(s)
    assert text.startswith("all: n=3 median_percentile=0.800 top25%=2/3 (66.7%)")
    assert "p_binomial(top25%)=0.1562" in text or "p_binomial(top25%)=0.1563" in text


# ---------- main（合成データ・外部取得なし） ----------

def write_percentiles(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=bb.OUT_FIELDS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            full = {k: "" for k in bb.OUT_FIELDS}
            full.update(r)
            w.writerow(full)


def test_main_with_synthetic_inputs(tmp_path, monkeypatch, capsys):
    p = tmp_path / "pct.csv"
    write_percentiles(p, [
        {"ticker": "AAA", "ref_year": "2015", "roe_frames": "0.1", "pct_all": "0.3", "pct_large": "0.3333",
         "n_all": "5", "n_large": "3"},
        {"ticker": "BBB", "ref_year": "2015", "roe_frames": "0.2", "pct_all": "0.6", "pct_large": "",
         "missing_reason_large": "below_size_threshold", "n_all": "5", "n_large": "3"},
        {"ticker": "OLD", "missing_reason": "out_of_range_pre2010"},
    ])
    monkeypatch.setattr(bb, "load_universe", lambda y: make_universe())
    cb.main(["x", str(p)])
    out = capsys.readouterr().out
    assert "rows=3; with percentile=2" in out and "OLD(out_of_range_pre2010)" in out
    assert "-(below_size_threshold)" in out
    assert "all: n=2" in out and "large(assets>=2B USD): n=1" in out
    assert "n_sims=100000 seed=20261202" in out


def test_main_all_rows_skipped_prints_n0(tmp_path, monkeypatch, capsys):
    p = tmp_path / "pct.csv"
    write_percentiles(p, [{"ticker": "OLD", "missing_reason": "out_of_range_pre2010"}])
    monkeypatch.setattr(bb, "load_universe", lambda y: pytest.fail("取得しない"))
    cb.main(["x", str(p)])
    out = capsys.readouterr().out
    assert "all: n=0" in out and "large(assets>=2B USD): n=0" in out


# ---------- 本物のデータのスモーク ----------

def test_real_csv_through_summarize():
    if not os.path.exists(REAL_OUT):
        pytest.skip("data/baseline_roe_percentiles.csv が無い")
    rows = cb.load_rows(REAL_OUT)
    pa = [float(r["pct_all"]) for r in rows if r["pct_all"] != ""]
    assert pa
    groups = [cb.percentile_array([0.0, 0.5, 1.0])] * len(pa)    # 分布の中身は固定しない。形だけ確認
    s = cb.summarize("all", pa, groups, n_sims=200, seed=1)
    assert 0.0 <= s["median"] <= 1.0 and 0.0 < s["p_perm"] <= 1.0 and 0.0 < s["p_binom_top25"] <= 1.0
    assert s["k_top25"] <= s["n"] == len(pa)


def test_main_on_real_data_with_cache_only(tmp_path, monkeypatch, capsys):
    if not (os.path.exists(REAL_HOLDINGS) and os.path.exists(REAL_OUT)):
        pytest.skip("data が無い")
    rows = cb.load_rows(REAL_OUT)
    years = sorted({int(r["ref_year"]) for r in rows if r["pct_all"] != ""})
    needed = []
    for y in years:
        needed += ["%s_%s.json" % (t, bb.duration_frame(y)) for t in bb.NI_TAGS]
        for t in bb.EQ_TAGS + [bb.ASSET_TAG]:
            needed += ["%s_%s.json" % (t, pt) for pt in bb.instant_frames(y)]
    missing = [f for f in needed if not os.path.exists(os.path.join(bb.CACHE, f))]
    if missing:
        pytest.skip(".cache/baseline の frames が揃っていない（%d 件不足）" % len(missing))
    monkeypatch.setattr(bb.subprocess, "run", lambda *a, **k: pytest.fail("ネットワークは使わない"))
    monkeypatch.setattr(cb, "N_SIMS", 100_000)
    cb.main(["x", REAL_OUT])
    out = capsys.readouterr().out
    assert "median_percentile=" in out and "p_permutation(median)=" in out
