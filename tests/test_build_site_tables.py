"""表の向きとセルのそろえ（Issue #64）。決まりは docs/site.md の「表の決まり」。"""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "site" / "style.css").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def tables():
    spec = importlib.util.spec_from_file_location("build_site_tables", ROOT / "scripts" / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    summary = mod.summary_rows()
    page = mod.verdict_box(summary) + mod.year_table(summary)
    found = re.findall(r"<table>.*?</table>", page, flags=re.S)
    assert len(found) == 3
    return found


def body_rows(table):
    """データの行。10年・5年の区切りの行（class="period"）は含めない。"""
    body = "".join(re.findall(r"<tbody>(.*?)</tbody>", table, flags=re.S))
    return [re.findall(r"<(th|td)([^>]*)>(.*?)</\1>", r) for r in re.findall(r"<tr>(.*?)</tr>", body)]


def kind(attrs):
    for name, value in (("num", "num"), ("won", "mid"), ("lost", "mid"), ("case", "mid")):
        if f'class="{name}"' in attrs:
            return value
    return "text"


def test_every_row_is_one_item(tables):
    verdict, *years = tables
    assert [[re.sub(r"<[^>]+>", "", t) for _g, _a, t in r][-3] for r in body_rows(verdict)] == [
        "現金で持つ", "指数を買う"] * 2
    for table in years:
        for row in body_rows(table):
            assert row[0][0] == "th" and 'scope="row"' in row[0][1], row
            assert all(tag == "td" for tag, _a, _t in row[1:]), row


def test_period_table_rows(tables):
    assert [r[0][2] for r in body_rows(tables[0]) if r[0][0] == "th"] == ["5年持つ", "10年持つ"]
    assert [re.search(r"<caption>(.*?)</caption>", t)[1] for t in tables[1:]] == ["5年持つ", "10年持つ"]
    assert [len(body_rows(t)) for t in tables[1:]] == [11, 6]


def test_figures_are_right_judgements_centred_and_text_left(tables):
    for table in tables:
        for row in body_rows(table):
            for tag, attrs, text in row:
                if tag == "th":
                    continue
                plain = re.sub(r"<[^>]+>", "", text)
                if plain in ("勝ち", "負け", "現金で持つ", "指数を買う"):
                    assert kind(attrs) == "mid", plain
                else:
                    assert re.fullmatch(r"[+\-−]?[\d,.]+%?|\d+回中.*|[\d,.]+ポイント[上下]", plain), plain
                    assert kind(attrs) == "num", plain


def test_alignment_rules_in_css():
    assert "th, td {" in CSS and "text-align: left;" in CSS
    assert "td.num, th.num { text-align: right;" in CSS
