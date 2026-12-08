"""Issue #50（紙面の重複の解消）の境界と事故パターン。

期待値は生成側の定数や CSV から導かず、仕様の値（11行、C06/C07/C17/C18、27件）を
ここに固定する。生成側の値がずれたら落ちる。
"""
import datetime
import html as html_mod
import re

import pytest

from test_build_site import (  # noqa: F401  (fixtures)
    GUIDANCE, _reader_text, built, css, detail_html, index_html,
    load_build_module, read_csv,
)

PAGES = ["index", "detail"]


@pytest.fixture(scope="module")
def mod():
    return load_build_module()


@pytest.fixture
def pages(index_html, detail_html):
    return {"index": index_html, "detail": detail_html}


def holding(ticker="XXX"):
    return {"ticker": ticker, "name": f"{ticker} Co", "window_start": "2010-01-01",
            "window_end": "2010-03-31", "per": "10", "pbr": "1", "roe": "0.2",
            "debt_to_equity": "0.5", "ni_cv": "0.3", "loss_years": "0"}


def forward(ticker="XXX"):
    return {"ticker": ticker, "win_10y": "win", "entry_price": "100",
            "ret_10y": "0.5", "bench_10y": "0.2", "excess_10y": "0.3",
            "exit_date_10y": "2020-03-31"}


# ---------- 銘柄表の分割の境界 ----------
@pytest.mark.parametrize("n, sizes", [
    (0, [0]), (1, [1]), (10, [10]), (11, [6, 5]), (12, [6, 6]),
])
def test_passing_table_split_boundary(mod, n, sizes):
    tickers = [f"T{i:02d}" for i in range(n)]
    out = mod.passing_table([(holding(t), forward(t)) for t in tickers],
                            40, mod.MARKETS["US"], "US")
    bodies = re.findall(r"<tbody>(.*?)</tbody>", out, flags=re.S)
    assert [b.count("<tr>") for b in bodies] == sizes
    assert ("table-panes" in out) == (len(sizes) == 2)
    assert re.findall(r'data-dialog="stock-us-(t\d\d)"', out) == [t.lower() for t in tickers]
    captions = re.findall(r"<caption>(.*?)</caption>", out)
    assert [c.endswith("（続き）") for c in captions] == [False, True][:len(sizes)]
    # 割らない表も狭い幅の固定列幅（.panes-passing + colgroup）を使う
    assert "panes-passing" in out and out.count("<col>") == 5 * len(sizes)


# ---------- 市場の数と索引帯 ----------
@pytest.mark.parametrize("keys", [["US"], ["JP"], ["JP", "US"]])
def test_market_index_band_only_for_two_or_more(mod, keys):
    datasets = [(k, mod.MARKETS[k], [holding()], [forward()]) for k in keys]
    page = mod.build_index(read_csv("criteria.csv"), read_csv("quotes.csv"), datasets,
                           read_csv("prereg_simulation_verdict.csv"),
                           datetime.date(2026, 12, 9))
    two = len(keys) > 1
    assert ('class="market-index"' in page) == two
    assert ("Markets in This Issue" in page) == two
    assert re.findall(r'href="#market-(\w+)"', page) == ([k.lower() for k in keys] if two else [])
    # 米国の節にだけ「基本は日本」の注記が出る
    assert page.count("本紙は基本として日本市場を対象としている") == keys.count("US")
    assert '<p class="section-sub"></p>' not in page


# ---------- 免責 ----------
def _rules(text):
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


@pytest.mark.parametrize("which", PAGES)
def test_disclaimer_is_plain_static_html(which, pages):
    # JS 無効でも読める: 帯は静的 HTML で、畳み・隠しの入れ物の中に無い
    page = pages[which]
    bar = f'<div class="guidance-bar" role="note">{GUIDANCE}</div>'
    assert page.count(bar) == 1
    outside = page
    for tag in ("noscript", "template", "dialog", "details", "script"):
        outside = re.sub(rf"<{tag}\b.*?</{tag}>", "", outside, flags=re.S)
    assert bar in outside
    for style in re.findall(r"<style\b.*?</style>", page, flags=re.S):
        assert "guidance" not in style
    # 本文として見える免責は帯の1回だけ（残りの1回は不可視の双子）
    assert page.count("投資助言ではありません") == 2


def test_no_rule_hides_the_guidance_bar(css):
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", _rules(css)):
        if ".guidance-bar" not in selector:
            continue
        assert not re.search(r"display:\s*none|visibility:\s*hidden|opacity:\s*0\b", body), selector


def test_print_turns_guidance_bar_into_plain_text(css):
    rules = _rules(css)
    block = re.search(r"@media print \{(.*?)\n\}", rules, flags=re.S)
    assert block
    bar = re.search(r"\.guidance-bar \{([^}]*)\}", block.group(1)).group(1)
    for decl in ("position: static", "background: none", "color: var(--ink)"):
        assert decl in bar, decl
    assert re.search(r"\.guidance-clear \{ display: none; \}", block.group(1))
    # 詳細度が同じなので、印刷の規則は画面の固定表示より後ろに無いと負ける
    fixed = [m.start() for m in re.finditer(r"\.guidance-bar[^{}]*\{[^}]*\}", rules)
             if "position: fixed" in m.group(0)]
    assert fixed and max(fixed) < block.start()


# ---------- シミュレーション判定 ----------
def test_verdict_shows_both_windows_side_by_side(index_html):
    outside = re.sub(r"<(dialog|details|noscript)\b.*?</\1>", "", index_html, flags=re.S)
    section = re.search(r'<section class="verdict".*?</section>', outside, flags=re.S).group(0)
    body = re.search(r"<tbody>(.*?)</tbody>", section, flags=re.S).group(1)
    rows = [re.findall(r"<td[^>]*>(.*?)</td>", r) for r in re.findall(r"<tr>(.*?)</tr>", body)]
    assert [(r[0], r[-1]) for r in rows] == [("5 years", "通らない"), ("10 years", "通る")]
    assert "有意性は主張しない" in section


# ---------- 基準の一覧 ----------
ALL_IDS = [f"C{i:02d}" for i in range(1, 28)]


def _summaries(page):
    return {s[:3]: s for s in re.findall(r"<summary>(.*?)</summary>", page, flags=re.S)}


def test_all_27_criteria_listed_once_each(index_html):
    ids = [s[:3] for s in re.findall(r"<summary>(.*?)</summary>", index_html, flags=re.S)]
    assert ids == ALL_IDS
    for group in re.findall(r'<details class="quote-group">(.*?)</details>', index_html, flags=re.S):
        assert "<blockquote>" in group, group[:80]


def test_metric_tag_only_on_the_four_screened_criteria(index_html):
    tags = {cid: m.group(1) for cid, s in _summaries(index_html).items()
            if (m := re.search(r'<span class="metric-tag">(.*?)</span>', s))}
    assert tags == {"C06": "数値判定", "C07": "数値判定",
                    "C17": "数値判定", "C18": "数値判定（近似）"}
    # 一覧の外（地の文は引用符つきの「数値判定」）に印が漏れない
    assert index_html.count('class="metric-tag"') == 4


@pytest.mark.parametrize("years, expected", [
    ([1990], "1990"),
    ([1992, 1990, 1990, 1991], "1990, 1991, 1992"),
    ([1990, 1991, 1992, 1995], "1990–1995"),
])
def test_basis_years_boundary(mod, years, expected):
    assert mod.basis_years({"X": [{"year": str(y)} for y in years]}, "X") == expected


# ---------- 内部の記録・パスが読者面に出ない ----------
INTERNAL = (
    r"(?<![A-Za-z0-9])M\d\d(?!\d)",           # 失敗記録の番号
    r"(?<![A-Za-z0-9])U-\d{3,}",              # 未決事項の番号
    r"Issue\s*#?\d",
    r"(?:data|docs|scripts|tests|\.cache)/",
    r"\.(?:csv|md|py|json)(?![a-z])",
    r"件を掲載|記録は\s*\d+\s*件",             # 掲載数／記録数
    r"引用の記録|判定記録|保有の記録|結果の記録",
    r"metric_link|win_10y|excess_10y|entry_price",
)


@pytest.mark.parametrize("which", PAGES)
def test_no_internal_record_ids_or_paths(which, pages):
    text = _reader_text(pages[which])
    for pattern in INTERNAL:
        hit = re.search(pattern, text)
        assert not hit, (pattern, text[max(0, hit.start() - 30):hit.end() + 30])


def test_detail_does_not_print_the_acquisition_memo(mod):
    row = dict(next(h for h in read_csv("holdings.csv") if h["ticker"] == "IBM"))
    row["note"] = "SENTINEL fetch memo from the pipeline"
    page = mod.build_detail(row, read_csv("criteria.csv"), read_csv("quotes.csv"),
                            datetime.date(2026, 12, 9))
    assert "SENTINEL" not in page


@pytest.mark.xfail(strict=True, reason="製紙工場の場面注記に「手紙自身の台帳」が残っている"
                                       "（docs/site.md v14 は台帳への言及を載せないとする）")
def test_no_ledger_wording_in_reader_text(index_html):
    assert "台帳" not in _reader_text(index_html)


# ---------- 狭い幅 ----------
def test_radar_provisional_note_is_on_its_own_line(detail_html):
    labels = re.findall(r'<text class="radar-label"[^>]*>(.*?)</text>', detail_html)
    assert len(labels) == 6 and not any("(" in t for t in labels)
    assert detail_html.count(">(provisional)</text>") == 2


def test_narrow_width_fixes_are_present(css):
    rules = _rules(css)
    assert re.search(r"\.stock-dialog p\.kicker, \.stock-dialog p\.byline \{ text-align: left; \}", rules)
    # 基本の両端揃えより詳細度が高いこと（p.kicker）と、320px の判定表の縮小
    narrow = re.findall(r"@media \(max-width: 359px\) \{(.*?)\n\}", rules, flags=re.S)
    assert any(".verdict table { font-size: 12px; }" in b for b in narrow)
    base = rules.index(".verdict .verdict-word {")
    assert base < rules.index(".verdict table { font-size: 12px; }")
