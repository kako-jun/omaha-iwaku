"""第一面の「投資開始年ごとの勝ち負け」の表（Issue #59）。

観点:
  転記    2011〜2021 の各行が (i) 版の CSV の累計リターン（%）と勝敗どおり
  期間    5年は全開始年、10年は 2016 年開始まで。以降は「10年未経過」
  勝敗    win 列と「勝ち・負け」の対応。超過の符号とも一致
  整合    開始年の数・勝った数・超過の中央値が検証欄の集計と一致し、
          合わなければビルドを止める
  配置    DOM は挿絵 → 検証欄 → 年の表（1列表示の順）。2列では挿絵の下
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


COHORTS = {(int(r["cohort_year"]), r["window_years"]): r
           for r in read_csv("prereg_simulation_cohorts.csv") if r["version"] == "i"}
VERDICT = read_csv("prereg_simulation_verdict.csv")


def table_rows(page):
    body = re.search(r"<tbody>(.*?)</tbody>", page, flags=re.S).group(1)
    return {int(y): re.findall(r"<td([^>]*)>([^<]*)</td>", cells)
            for y, cells in re.findall(r'<tr><th scope="row">(\d{4})</th>(.*?)</tr>', body)}


@pytest.fixture(scope="module")
def rows():
    return table_rows(load_build_site().year_table(VERDICT))


def test_values_match_the_cohort_csv(rows):
    assert sorted(rows) == YEARS
    for year in YEARS:
        for window, offset in (("5", 0), ("10", 3)):
            r = COHORTS[year, window]
            if r["status"] != "ok":
                continue
            port, bench, result = (text for _attr, text in rows[year][offset:offset + 3])
            assert port == f"{float(r['port_return']) * 100:+,.1f}", (year, window)
            assert bench == f"{float(r['a_return']) * 100:+,.1f}", (year, window)
            assert result == ("勝ち" if r["win"] == "1" else "負け"), (year, window)
            assert (result == "勝ち") == (float(r["port_return"]) > float(r["a_return"]))


def test_ten_year_results_end_at_2016(rows):
    assert [y for y in YEARS if len(rows[y]) == 6] == list(range(2011, 2017))
    assert rows[2017][3:] == [(' class="pending" colspan="3" rowspan="5"', "10年未経過")]
    assert all(len(rows[y]) == 3 for y in range(2018, 2022))


@pytest.mark.parametrize("window,wins,total", [("5", 7, 11), ("10", 4, 6)])
def test_results_agree_with_the_verdict_box(rows, window, wins, total):
    offset = 0 if window == "5" else 3
    shown = [rows[y][offset + 2][1] for y in YEARS if COHORTS[y, window]["status"] == "ok"]
    assert (len(shown), shown.count("勝ち"), shown.count("負け")) == (total, wins, total - wins)
    summary = next(r for r in VERDICT if r["scope"] == "included" and r["item"] == f"window{window}")
    excess = [float(r["port_return"]) - float(r["a_return"])
              for (_y, w), r in COHORTS.items() if w == window and r["status"] == "ok"]
    assert statistics.median(excess) == pytest.approx(float(summary["median_excess"]), abs=1e-7)


@pytest.mark.parametrize("column", ["n_wins", "n_valid"])
def test_build_stops_when_the_table_and_the_summary_disagree(column):
    changed = [dict(r) for r in VERDICT]
    target = next(r for r in changed if r["scope"] == "included" and r["item"] == "window5")
    target[column] = str(int(target[column]) - 1)
    with pytest.raises(ValueError):
        load_build_site().year_table(changed)


def test_order_and_placement(tmp_path):
    assert load_build_site().main(["--out", str(tmp_path)]) == 0
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    order = [page.index(f'class="{c}"') for c in ("scene", "verdict", "years", "fold")]
    assert order == sorted(order)
    assert "持っていた期間全体の、配当を含む増減率（%）" in page and "S&amp;P500 配当込み" in page
    css = (ROOT / "site" / "style.css").read_text(encoding="utf-8")
    assert ".lead-split .years { grid-column: 1; grid-row: 2;" in css
