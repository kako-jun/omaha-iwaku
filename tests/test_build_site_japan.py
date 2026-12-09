"""第一面の日本タブの「過去検証の総括」（Issue #54）。観点表。

転記    黒い箱・年ごとの表・選定一覧が data/japan_backtest_*.csv どおり（回数・差の中央値・各社の成績）
判定    4回は6回未満なので「上回った」「傾向なし」と言わない。6回に届いたらビルドを止める
未評価  5年がたっていない年は、毎年1行ずつ増える「未評価」の行
その後  買収・3月31日より前の上場廃止・期間未到来の会社に理由の1行。成績の欄は「—」
出典    EDINET・PDL1.0 の表記。Yahoo 由来の値は出さない
重量    過去の選定の行は件数に比例する予算に入る
"""
import csv
import datetime
import importlib.util
import re
import statistics
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def load_mod():
    spec = importlib.util.spec_from_file_location("build_site_jp", ROOT / "scripts" / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_csv(name):
    with open(ROOT / "data" / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def mod():
    return load_mod()


@pytest.fixture(scope="module")
def picks(mod):
    return mod.site_picks.load(mod.DATA)


@pytest.fixture(scope="module")
def japan(mod, picks):
    return mod.market_block(mod.summary_rows(), picks, datetime.date(2026, 12, 9)).split('id="japan"')[1]


def test_black_box_matches_cohorts(mod):
    cohorts = read_csv("japan_backtest_cohorts.csv")
    html = mod.jp_verdict_box(cohorts, {})
    wins = sum(r["win"] == "True" for r in cohorts)
    gap = abs(statistics.median(float(r["excess"]) for r in cohorts)) * 100
    assert f"指数を上回った回は、{len(cohorts)}回中{wins}回だった。" in html
    assert f"{gap:,.1f}ポイント下" in html
    assert "判定はしない" in html and "上回った」「傾向なし" in html


def test_stops_at_six_rounds(mod):
    cohorts = read_csv("japan_backtest_cohorts.csv")
    more = cohorts + [dict(cohorts[-1], cohort=str(2022 + i)) for i in range(2)]
    with pytest.raises(ValueError):
        mod.jp_verdict_box(more, {})


def test_year_table_rows_and_unrated(mod):
    cohorts = read_csv("japan_backtest_cohorts.csv")
    html = mod.jp_year_table(cohorts, datetime.date(2026, 12, 9))
    rows = re.findall(r'<tr><th scope="row">(\d{4})</th>(.*?)</tr>', html)
    assert [int(y) for y, _ in rows] == list(range(2018, 2027))
    for (y, cells), c in zip(rows, cohorts):
        assert f'{float(c["excess"]) * 100:+,.1f}' in cells and "負け" in cells
    assert all("未評価" in cells for y, cells in rows if int(y) >= 2022)
    # 翌年は1行増える
    more = mod.jp_year_table(cohorts, datetime.date(2027, 1, 5))
    assert len(re.findall(r'<tr><th scope="row">', more)) == len(rows) + 1


def test_year_table_alignment(mod):
    html = mod.jp_year_table(read_csv("japan_backtest_cohorts.csv"), datetime.date(2026, 12, 9))
    body = html.split("<tbody>")[1]
    for tr in re.findall(r"<tr>.*?</tr>", body):
        cells = re.findall(r'<t[dh][^>]*class="([^"]*)"|<th scope="row">', tr)
        assert cells[0] == "" and all(c in ("num", "won", "lost", "unrated") for c in cells[1:]), tr


def test_past_picks_one_row_per_pick(japan, picks):
    assert japan.count("<tr data-past>") == sum(len(v) for v in picks["bt_picks"].values()) == 55
    assert "当時の提出書類に4つの条件を後から当てはめた再現" in japan


def test_past_picks_after_lines(japan):
    assert "三井住友建設: 2025年9月、公開買付け（1株600円）" in japan
    assert "ソニーフィナンシャルホールディングス: 3月31日より前の2020年9月に上場を終えていた" in japan
    assert "日本たばこ産業: 2026年12月の決算が出たら評価する" in japan
    # 成績の出ていない会社の欄は「—」（数字を作らない）
    row = re.search(r"<tr data-past>(?:(?!</tr>).)*ソニーフィナンシャル.*?</tr>", japan).group(0)
    assert row.count("—") == 3


def test_source_and_no_yahoo(japan, picks):
    assert "PDL1.0" in japan and "EDINET" in japan
    assert picks["bt_meta"]["attribution"] in __import__("html").unescape(re.sub(r"<[^>]+>", "", japan))
    assert "yahoo" not in japan.lower()


def test_only_picks_and_exits_csv_words(mod, picks):
    # 未知の状態は文を作れずビルドを止める
    bad = dict(next(r for r in picks["bt_picks"]["2021"] if r["status"] == "cash"), status="mystery")
    with pytest.raises(ValueError):
        mod.site_picks.past_after(bad, picks["bt_exits"])
