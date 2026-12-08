"""Issue #50（紙面の重複の解消）の境界と事故パターン。

期待値は生成側の定数や CSV から導かず、仕様の値（C06/C07/C17/C18、27件）を
ここに固定する。生成側の値がずれたら落ちる。
"""
import re

import pytest

from test_build_site import (  # noqa: F401  (fixtures)
    GUIDANCE, _reader_text, built, css, index_html,
    load_build_module, read_csv,
)


@pytest.fixture(scope="module")
def mod():
    return load_build_module()



# ---------- 免責 ----------
def _rules(text):
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def test_disclaimer_is_plain_static_html(index_html):
    # JS 無効でも読める: 帯は静的 HTML で、畳み・隠しの入れ物の中に無い
    bar = f'<div class="guidance-bar" role="note">{GUIDANCE}</div>'
    assert index_html.count(bar) == 1
    outside = index_html
    for tag in ("noscript", "template", "details", "script"):
        outside = re.sub(rf"<{tag}\b.*?</{tag}>", "", outside, flags=re.S)
    assert bar in outside
    # 本文として見える免責は帯の1回だけ（残りの1回は不可視の双子）
    assert index_html.count("投資助言ではありません") == 2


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


# ---------- 米国株の検証欄 ----------
def test_verdict_shows_one_row_per_window(index_html):
    outside = re.sub(r"<(details|noscript)\b.*?</\1>", "", index_html, flags=re.S)
    section = re.search(r'<section class="verdict".*?</section>', outside, flags=re.S).group(0)
    body = re.search(r"<tbody>(.*?)</tbody>", section, flags=re.S).group(1)
    rows = [[re.sub(r"<[^>]+>", " ", c).split() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r)]
            for r in re.findall(r"<tr>(.*?)</tr>", body)]
    assert rows == [
        [["5年持つ"], ["11回中7回", "×", "64%"], ["+2.9", "○"], ["上位36%", "×"], ["不合格"]],
        [["10年持つ"], ["6回中4回", "○", "67%"], ["+16.3", "○"], ["上位22%", "○"], ["合格"]]]
    # 合格ラインは各列の見出しに添える
    assert re.findall(r'<span class="verdict-note">(.*?)</span>', section) == [
        "3分の2以上", "プラス", "上位25%以内", "3つ○で<br>合格"]
    assert "列名の下は合格ライン" in section


# ---------- 基準の一覧 ----------
ALL_IDS = [f"C{i:02d}" for i in range(1, 28)]


def _summaries(page):
    return dict(re.findall(r'<details class="quote-group" data-id="(C\d\d)"><summary>(.*?)</summary>',
                           page, flags=re.S))


def test_all_27_criteria_listed_once_each(index_html):
    assert sorted(re.findall(r'data-id="(C\d\d)"', index_html)) == ALL_IDS
    for group in re.findall(r'<details class="quote-group"[^>]*>(.*?)</details>', index_html, flags=re.S):
        assert "<blockquote>" in group, group[:80]


def test_metric_tag_only_on_the_four_screened_criteria(index_html):
    tags = {cid: m.group(1) for cid, s in _summaries(index_html).items()
            if (m := re.search(r'<span class="metric-tag">(.*?)</span>', s))}
    assert tags == {"C06": "検証の条件「利益が安定」", "C07": "検証の条件「ROEが高い」「借入が少ない」",
                    "C17": "検証の条件「借入が少ない」", "C18": "検証の条件「PERが低め」"}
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


def test_no_internal_record_ids_or_paths(index_html):
    text = _reader_text(re.sub(r' data-id="C\d\d"', "", index_html))
    for pattern in INTERNAL:
        hit = re.search(pattern, text)
        assert not hit, (pattern, text[max(0, hit.start() - 30):hit.end() + 30])


def test_no_ledger_wording_in_reader_text(index_html):
    assert "台帳" not in _reader_text(index_html)


# ---------- 狭い幅 ----------


def test_narrow_width_fixes_are_present(css):
    rules = _rules(css)
    # 320px の判定表の縮小は、基本の規則より後ろにある
    narrow = re.findall(r"@media \(max-width: 359px\) \{(.*?)\n\}", rules, flags=re.S)
    assert any(".verdict table { font-size: 11px; }" in b for b in narrow)
    base = rules.index(".verdict .verdict-word {")
    phone = rules.index(".verdict table { font-size: 12px; }")
    assert base < phone < rules.index(".verdict table { font-size: 11px; }")
