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
    verdict = mod.load_csv("prereg_simulation_verdict.csv")
    page = mod.verdict_box(verdict) + mod.year_table(verdict) + mod.verdict_notes(verdict)
    found = re.findall(r"<table>.*?</table>", page, flags=re.S)
    assert len(found) == 3
    return found


def body_rows(table):
    body = re.search(r"<tbody>(.*?)</tbody>", table, flags=re.S)[1]
    return [re.findall(r"<(th|td)([^>]*)>(.*?)</\1>", r) for r in re.findall(r"<tr>(.*?)</tr>", body)]


def kind(attrs):
    for name, value in (("num", "num"), ("verdict-word", "mid"), ("won", "mid"),
                        ("lost", "mid"), ("pending", "mid")):
        if f'class="{name}"' in attrs:
            return value
    return "text"


def test_every_row_is_one_item_with_a_row_header(tables):
    for table in tables:
        for row in body_rows(table):
            assert row[0][0] == "th" and 'scope="row"' in row[0][1], row
            assert all(tag == "td" for tag, _a, _t in row[1:]), row


def test_period_tables_share_the_same_rows(tables):
    for table in (tables[0], tables[2]):
        assert [r[0][2] for r in body_rows(table)] == ["5年持つ", "10年持つ"]


def test_figures_are_right_judgements_centred_and_text_left(tables):
    for table in tables:
        for row in body_rows(table):
            for _tag, attrs, text in row[1:]:
                plain = re.sub(r"<[^>]+>", "", text)
                if plain in ("勝ち", "負け", "合格", "不合格", "10年未経過"):
                    assert kind(attrs) == "mid", plain
                elif re.fullmatch(r"[+\-−]?[\d,.]+%?|\d+回|\d+回中.*|[+\-−][\d,.]+[○×]|上位.*", plain):
                    assert kind(attrs) == "num", plain
                else:
                    assert kind(attrs) == "text", plain


@pytest.mark.parametrize("index", [0, 2])
def test_column_heads_follow_their_cells(tables, index):
    heads = re.findall(r"<th([^>]*)>", re.search(r"<thead>(.*?)</thead>", tables[index], flags=re.S)[1])
    head_kinds = ["mid" if 'class="judge"' in a else kind(a) for a in heads]
    for row in body_rows(tables[index]):
        assert [kind(a) for _t, a, _x in row] == head_kinds


def test_alignment_rules_in_css():
    assert "th, td {" in CSS and "text-align: left;" in CSS
    assert "td.num, th.num { text-align: right;" in CSS
    assert "td.verdict-word, th.judge { text-align: center; }" in CSS
    assert ".verdict td.verdict-word { text-align: right; }" not in CSS
    assert ".verdict .mark { display: inline-block; width: 18px;" in CSS
