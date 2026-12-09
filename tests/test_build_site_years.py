"""第一面の「投資開始年ごとの勝ち負け」の表（Issue #59・#69）。

観点:
  転記    各行が直した計算の CSV の累計リターン（%）と勝敗どおり（現金・指数の2通り）
  期間    5年は全開始年、10年は 2016 年開始まで
  勝敗    win 列と「勝ち・負け」の対応。超過の符号とも一致
  整合    開始年の数・勝った数・超過の中央値が検証欄の集計と一致し、
          合わなければビルドを止める
  配置    米国の面の中で、検証欄 → 年の表（Issue #73）
"""
import csv
import importlib.util
import re
import statistics
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
YEARS = list(range(2011, 2022))


def load_build_site():
    spec = importlib.util.spec_from_file_location("build_site_years", ROOT / "scripts" / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_csv(name):
    with open(ROOT / "data" / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


CASES = ("4_by_reason", "4s_proceeds_to_index")
COHORTS = {(r["stage"], int(r["cohort_year"]), r["window_years"]): r
           for r in read_csv("recalc_us_cohorts.csv")}
SUMMARY = {(r["stage"], r["window_years"]): r
           for r in read_csv("recalc_us_summary.csv") if r["version"] == "i"}


def table_rows(page):
    """{保有年数: {開始年: [セルの文字]}}"""
    return {window: {int(y): re.findall(r"<td[^>]*>([^<]*)</td>", cells)
                     for y, cells in re.findall(r'<tr><th scope="row">(\d{4})</th>(.*?)</tr>', body)}
            for window, body in re.findall(r'<tbody><tr class="period"><th[^>]*>(\d+)年持つ</th></tr>(.*?)</tbody>', page)}


@pytest.fixture(scope="module")
def rows():
    mod = load_build_site()
    return table_rows(mod.year_table(mod.summary_rows()))


def test_values_match_the_cohort_csv(rows):
    assert sorted(rows["5"]) == YEARS and sorted(rows["10"]) == list(range(2011, 2017))
    for window, by_year in rows.items():
        for year, cells in by_year.items():
            assert cells[0] == f"{float(COHORTS[CASES[0], year, window]['a_return']) * 100:+,.1f}"
            for i, stage in enumerate(CASES):
                r = COHORTS[stage, year, window]
                port, result = cells[1 + 2 * i:3 + 2 * i]
                assert port == f"{float(r['port_return']) * 100:+,.1f}", (stage, year, window)
                assert result == ("勝ち" if r["win"] == "1" else "負け"), (stage, year, window)
                assert (result == "勝ち") == (float(r["port_return"]) > float(r["a_return"]))


@pytest.mark.parametrize("i,window,wins,total", [(0, "5", 5, 11), (0, "10", 2, 6), (1, "5", 5, 11), (1, "10", 3, 6)])
def test_results_agree_with_the_verdict_box(rows, i, window, wins, total):
    shown = [cells[2 + 2 * i] for cells in rows[window].values()]
    assert (len(shown), shown.count("勝ち"), shown.count("負け")) == (total, wins, total - wins)
    excess = [float(r["port_return"]) - float(r["a_return"]) for (stage, _y, w), r in COHORTS.items()
              if stage == CASES[i] and w == window and r["status"] == "ok"]
    assert statistics.median(excess) == pytest.approx(float(SUMMARY[CASES[i], window]["median_excess"]), abs=1e-7)


@pytest.mark.parametrize("column", ["n_wins", "n_valid"])
def test_build_stops_when_the_table_and_the_summary_disagree(column):
    mod = load_build_site()
    changed = mod.summary_rows()
    target = changed[CASES[0], "5"]
    target[column] = str(int(target[column]) - 1)
    with pytest.raises(ValueError):
        mod.year_table(changed)


def test_order_and_placement(tmp_path):
    assert load_build_site().main(["--out", str(tmp_path)]) == 0
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    order = [page.index(c) for c in ('class="scene"', 'id="us"', 'class="verdict"', 'class="years"',
                                     'id="japan"', 'class="fold"')]
    assert order == sorted(order)
    assert "持っていた期間全体の増減率（%、配当込み）" in page and "S&amp;P500" in page
