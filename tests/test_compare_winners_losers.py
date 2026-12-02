"""scripts/compare_winners_losers.py の純粋関数のテスト。観点表（正常系 / 境界 / 異常系）。

to_float
  正常: "1.5" -> 1.5、前後空白、0 / "0"（欠損ではない）
  異常: None / "" / 空白 / "abc" / "nan" / "inf" -> None
quartiles
  正常: 1..5 -> (2, 3, 4)（inclusive の線形補間）
  境界: 件数0 -> None、件数1 -> 同じ値 3 つ、件数2
midranks
  正常: 重複なしは 1..n
  境界: 同順位は平均順位、全部同値、元の並びを保つ（入力順の位置に対応）、空
rank_biserial / u_statistic
  正常: 完全分離で +1 / -1（正＝a 群（勝ち）が大きい）、手計算 -0.75（同値を含む例）
  境界: 同分布で 0、同値のみ 0、a・b を入れ替えると符号反転、非対称サイズ
permutation_p
  正常: 手計算の厳密値（[1,2] vs [3,4] = 1/3、[1,2,3] vs [4,5,6] = 1/10）、手法名 exact
  境界: a,b を入れ替えても同じ p、p は (0,1]、全同値で p=1
        EXACT_LIMIT 以下は全列挙・超えると monte-carlo（種固定で再現可能、(hit+1)/(rounds+1) 形式）
        組み合わせ数が EXACT_LIMIT ちょうどは exact
split_groups
  正常: win / loss を指標行（holdings）に引き当てる
  境界: tie と空（欠損）は除く、holdings に無い ticker は除く、期間ごとに独立（5 年と 10 年で別群）
  異常: 列そのものが無い fwd 行 -> 無視
compare_metric
  正常: 件数・四分位・効果量・p が埋まる
  境界: どちらかの群が MIN_GROUP 未満（MIN_GROUP-1）-> p / effect が None（検定省略）、ちょうど MIN_GROUP -> 検定する
        指標の欠損は群の件数から除く（検定の件数は有効値のみ）
  異常: 全欠損 -> n=0・quartiles None
format_report / main
  正常: 指標 6 つ分の行と効果量の符号説明、main は終了せず出力する
スモーク: 本物の data から全指標・全期間でレポートが作れる（件数・値は固定しない）
"""
import csv
import math
import os

import pytest

import compare_winners_losers as C


def test_to_float():
    assert C.to_float("1.5") == 1.5
    assert C.to_float(" 2 ") == 2.0
    assert C.to_float("0") == 0.0
    assert C.to_float(0) == 0.0
    for bad in (None, "", "  ", "abc", "nan", "inf", "-inf"):
        assert C.to_float(bad) is None


def test_quartiles():
    assert C.quartiles([1, 2, 3, 4, 5]) == (2, 3, 4)
    assert C.quartiles([]) is None
    assert C.quartiles([7.0]) == (7.0, 7.0, 7.0)
    q = C.quartiles([1.0, 3.0])
    assert q == (1.5, 2.0, 2.5)


def test_midranks():
    assert C.midranks([10, 30, 20]) == [1.0, 3.0, 2.0]
    assert C.midranks([1, 2, 2, 3]) == [1.0, 2.5, 2.5, 4.0]
    assert C.midranks([5, 5, 5]) == [2.0, 2.0, 2.0]
    assert C.midranks([]) == []
    assert C.midranks([2, 1, 2, 1]) == [3.5, 1.5, 3.5, 1.5]


def test_rank_biserial_sign_and_exact():
    assert C.rank_biserial([4, 5, 6], [1, 2, 3]) == pytest.approx(1.0)   # 勝ち群が大きい -> 正
    assert C.rank_biserial([1, 2, 3], [4, 5, 6]) == pytest.approx(-1.0)
    assert C.rank_biserial([1, 2], [2, 3]) == pytest.approx(-0.75)       # 同値の対は 0.5 扱い
    assert C.rank_biserial([1, 2], [1, 2]) == pytest.approx(0.0)
    assert C.rank_biserial([5, 5], [5, 5, 5]) == pytest.approx(0.0)
    a, b = [1, 5, 9], [2, 3]
    assert C.rank_biserial(a, b) == pytest.approx(-C.rank_biserial(b, a))
    # 非対称: a>b の対 = (5>2,5>3,9>2,9>3)=4、a<b = (1<2,1<3)=2 -> (4-2)/6
    assert C.rank_biserial(a, b) == pytest.approx(2 / 6)


def test_u_statistic():
    assert C.u_statistic([4, 5, 6], [1, 2, 3]) == 9.0
    assert C.u_statistic([1, 2, 3], [4, 5, 6]) == 0.0
    assert C.u_statistic([1, 2], [2, 3]) == 0.5


def test_permutation_p_exact_small():
    p, m = C.permutation_p([1, 2], [3, 4])
    assert m == "exact" and p == pytest.approx(2 / 6)
    p, m = C.permutation_p([1, 2, 3], [4, 5, 6])
    assert m == "exact" and p == pytest.approx(2 / 20)
    p2, _ = C.permutation_p([4, 5, 6], [1, 2, 3])
    assert p2 == pytest.approx(p)  # 入れ替えても両側 p は同じ


def test_permutation_p_all_equal_and_range():
    p, m = C.permutation_p([1, 1, 1], [1, 1, 1])
    assert m == "exact" and p == pytest.approx(1.0)
    p, _ = C.permutation_p([1, 4, 5], [2, 3, 6, 7])
    assert 0 < p <= 1


def test_permutation_p_with_ties_hand_value():
    # a=[1,2], b=[2,3]: 平均順位 [1, 2.5, 2.5, 4]。a の順位和の取りうる値（6 通り）
    # {1,2.5}=3.5 {1,2.5}=3.5 {1,4}=5 {2.5,2.5}=5 {2.5,4}=6.5 {2.5,4}=6.5
    # base=3, mean_u=2 -> |和-5|: 1.5,1.5,0,0,1.5,1.5 、観測は a={1,2.5}=3.5 -> 1.5 -> 4/6
    p, m = C.permutation_p([1, 2], [2, 3])
    assert m == "exact" and p == pytest.approx(4 / 6)


def test_permutation_p_switches_to_monte_carlo(monkeypatch):
    a, b = [1, 2, 3], [4, 5, 6]  # C(6,3)=20
    monkeypatch.setattr(C, "EXACT_LIMIT", 20)
    assert C.permutation_p(a, b)[1] == "exact"       # ちょうど上限は全列挙
    monkeypatch.setattr(C, "EXACT_LIMIT", 19)
    monkeypatch.setattr(C, "MC_ROUNDS", 2000)
    p, m = C.permutation_p(a, b)
    assert m == "monte-carlo"
    assert p == C.permutation_p(a, b)[0]              # 種固定で再現
    assert abs(p - 0.1) < 0.04
    assert p * (2000 + 1) == pytest.approx(round(p * 2001))  # (hit+1)/(rounds+1) 形式


def test_permutation_p_monte_carlo_never_zero(monkeypatch):
    monkeypatch.setattr(C, "EXACT_LIMIT", 0)
    monkeypatch.setattr(C, "MC_ROUNDS", 50)
    p, m = C.permutation_p([1, 2, 3, 4], [5, 6, 7, 8])
    assert m == "monte-carlo" and p > 0


HOLD = [{"ticker": t, "per": v} for t, v in
        [("A", "1"), ("B", "2"), ("C", "3"), ("D", "4"), ("E", "5"), ("F", "6")]]


def test_split_groups_excludes_tie_missing_unknown():
    fwd = [{"ticker": "A", "win_5y": "win", "win_10y": "loss"},
           {"ticker": "B", "win_5y": "loss", "win_10y": "win"},
           {"ticker": "C", "win_5y": "tie", "win_10y": ""},
           {"ticker": "D", "win_5y": "", "win_10y": "tie"},
           {"ticker": "ZZ", "win_5y": "win", "win_10y": "win"},   # holdings に無い
           {"ticker": "E"}]                                        # 列そのものが無い
    w5, l5 = C.split_groups(HOLD, fwd, 5)
    assert [r["ticker"] for r in w5] == ["A"] and [r["ticker"] for r in l5] == ["B"]
    w10, l10 = C.split_groups(HOLD, fwd, 10)
    assert [r["ticker"] for r in w10] == ["B"] and [r["ticker"] for r in l10] == ["A"]


def test_compare_metric_threshold_and_missing():
    def rows(vals):
        return [{"per": v} for v in vals]
    r = C.compare_metric(rows(["1", "2", "3"]), rows(["4", "5", "6"]), "per")
    assert r["n_win"] == 3 and r["n_loss"] == 3
    assert r["effect"] == pytest.approx(-1.0) and r["p"] == pytest.approx(0.1)
    assert r["method"] == "exact" and r["win_q"] == (1.5, 2.0, 2.5)
    # MIN_GROUP 未満 -> 検定省略
    r = C.compare_metric(rows(["1", "2"]), rows(["4", "5", "6"]), "per")
    assert r["p"] is None and r["effect"] is None and r["method"] == "" and r["win_q"] is not None
    # 欠損は件数から除かれ、有効値が MIN_GROUP 未満なら省略
    r = C.compare_metric(rows(["1", "", "3", "nan"]), rows(["4", "5", "6"]), "per")
    assert r["n_win"] == 2 and r["p"] is None
    assert C.MIN_GROUP == 3
    # 全欠損
    r = C.compare_metric(rows(["", ""]), rows(["x"]), "per")
    assert r["n_win"] == 0 and r["win_q"] is None and r["p"] is None


def test_format_report_has_all_metrics_and_handles_empty():
    txt = C.format_report(5, [], [])
    for m in C.METRICS:
        assert m in txt
    assert "win=0 loss=0" in txt


def test_main_prints_report(tmp_path, capsys):
    h = tmp_path / "h.csv"
    f = tmp_path / "f.csv"
    cols = ["ticker"] + C.METRICS
    with open(h, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for i, t in enumerate("ABCDEF"):
            w.writerow([t] + [str(i + 1)] * len(C.METRICS))
    with open(f, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ticker", "win_5y", "win_10y"])
        for t, a in zip("ABCDEF", ["win", "win", "win", "loss", "loss", "loss"]):
            w.writerow([t, a, a])
    C.main(["x", str(h), str(f)])
    out = capsys.readouterr().out
    assert "== 5 years: win=3 loss=3 ==" in out and "== 10 years" in out
    assert "winners larger" in out


def test_smoke_real_data():
    if not (os.path.exists(C.DEFAULT_HOLDINGS) and os.path.exists(C.DEFAULT_FWD)):
        pytest.skip("data が無い")
    hold, fwd = C.load_rows(C.DEFAULT_HOLDINGS), C.load_rows(C.DEFAULT_FWD)
    for n in C.HORIZONS:
        w, l = C.split_groups(hold, fwd, n)
        assert all(r["ticker"] for r in w + l)
        txt = C.format_report(n, w, l)
        for m in C.METRICS:
            assert m in txt
            r = C.compare_metric(w, l, m)
            if r["p"] is not None:
                assert 0 < r["p"] <= 1 and -1 <= r["effect"] <= 1 and not math.isnan(r["effect"])
