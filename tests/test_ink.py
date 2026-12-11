"""インクの味のテスト（Issue #53）。

観点（適用）
  素材の再現: 生成スクリプトの出力が、コミット済みの画像と style.css のマスクに一致
  印刷: インクの指定はすべて screen の中にある
  重量: 画像の合計とマスク
  レイアウト不変: インクのブロックは描画だけのプロパティしか使わない
  読み: 白抜きの文字には、にじみを付けない。重ねはポインタを受けない
  崩れの回避: 字を切りうる効果（マスクと SVG フィルタ）は WebKit に当てない
  配布と参照: CSS が使う素材とフィルタが dist にある
観点（非適用・別の場所）
  dist 総量の予算は test_build_site が持つ。実ブラウザの座標・選択・描画は依存が要るので
  ここでは持たず、実測を docs/site.md に記録する。
"""
import io
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import build_site  # noqa: E402
import generate_ink_texture as ink  # noqa: E402
from test_paper_texture import css_rules  # noqa: E402

CSS = (ROOT / "site" / "style.css").read_text(encoding="utf-8")
BLOCK = CSS[CSS.index("/* ---------- Ink (v23"):]
IMAGES = sorted(p.name for p in (ROOT / "site" / "assets").glob("ink-*.webp"))
IMAGE_BUDGET = 160 * 1024  # 実測 154,276 bytes（Issue #85 で表の罫6点 約9KB を追加）
MASK_BUDGET = 14 * 1024    # 実測 12,916 bytes（CSS 内では base64 で約 17KB）
# 箱の大きさや位置を変えないプロパティ。position は body と .verdict の relative だけ
PAINT_ONLY = {
    "text-shadow", "content", "z-index", "pointer-events", "inset", "filter",
    "mask-image", "mask-size", "mask-position", "mask-clip", "display",
    "background-image", "background-size", "background-position",
    "border-image", "border-image-source",
    # Issue #85: 表のセルの罫は背景の帯と透明な罫線色で描く（太さは変えない）
    "background-repeat", "background-origin", "border-top-color", "border-bottom-color",
    "--r1", "--r2", "--rx",
}


@pytest.fixture(scope="module")
def generated():
    return ink.generate()


def rgba(source):
    a = np.array(Image.open(source).convert("RGBA"))
    a[a[..., 3] == 0] = 0  # 透明な画素の色は保存されない
    return a


# ---------- 素材の再現 ----------
def test_generator_reproduces_the_committed_images(generated):
    images, _mask = generated
    assert sorted(images) == IMAGES
    for name, data in images.items():
        assert np.array_equal(rgba(io.BytesIO(data)), rgba(ROOT / "site" / "assets" / name)), name


def test_mask_in_css_is_the_generated_one(generated):
    found = ink.MASK_LINE.findall(CSS)
    assert found == [ink.mask_declaration(generated[1])]


# ---------- 重量 ----------
def test_ink_weight(generated):
    total = sum((ROOT / "site" / "assets" / n).stat().st_size for n in IMAGES)
    assert total <= IMAGE_BUDGET, total
    assert len(generated[1]) <= MASK_BUDGET, len(generated[1])


# ---------- 印刷 ----------
def test_every_ink_rule_is_screen_only():
    for context, selector, d in css_rules(BLOCK):
        if selector == ".ink-defs":  # 寸法0の定義置き場
            continue
        media = [c for c in context if c.startswith("@media")]
        assert media, selector
        assert all(q.strip().startswith("screen") for q in media[-1][len("@media"):].split(",")), media


def test_no_ink_outside_the_ink_block():
    before = CSS[:len(CSS) - len(BLOCK)]
    for needle in ("assets/ink-", "text-shadow", "border-image", "mask-image", "url(#ink"):
        assert needle not in before, needle


# ---------- レイアウト不変 ----------
def test_ink_changes_paint_only():
    for _, selector, d in css_rules(BLOCK):
        for prop, value in d.items():
            if prop == "position":
                assert (selector, value) in {("body", "relative"), ("body::after", "absolute"),
                                             (".verdict", "relative"), (".ink-defs", "absolute")}, selector
            elif prop == "border":
                assert (selector, value) == (".verdict", "0 solid transparent")
            else:
                assert prop in PAINT_ONLY, (selector, prop)


# ---------- コントラストを上げる設定 ----------
def test_more_contrast_removes_every_inked_border():
    rules = css_rules(BLOCK)
    high = [(s, d) for c, s, d in rules if any("prefers-contrast" in x for x in c)]
    cleared = {p.strip().removesuffix(":nth-of-type(n)")
               for s, d in high if d.get("border-image") == "none" for p in s.split(",")}
    inked = {p.strip().split(":nth-of-type")[0]
             for c, s, d in rules if "border-image" in d or "border-image-source" in d
             if not any("prefers-contrast" in x for x in c) for p in s.split(",")}
    assert inked and inked <= cleared, inked - cleared


# ---------- 読みと操作 ----------
def test_reversed_text_has_no_spread_and_overlay_ignores_the_pointer():
    rules = css_rules(BLOCK)
    assert any(s == ".verdict, .guidance-bar, .years .lost" and d.get("text-shadow") == "none"
               for _, s, d in rules)
    overlay = [d for _, s, d in rules if s == "body::after" and "content" in d]
    assert len(overlay) == 1 and overlay[0]["pointer-events"] == "none"
    assert overlay[0]["content"] == '""'  # 読み上げに足さない


def test_glyph_effects_are_withheld_from_webkit():
    for context, selector, d in css_rules(BLOCK):
        applies = [p for p in ("filter", "mask-image") if d.get(p, "none") != "none"]
        if applies:
            assert "@supports not (hanging-punctuation: first)" in context, (selector, applies)


# ---------- 配布と参照 ----------
def test_referenced_images_and_filters_are_shipped(tmp_path):
    assert build_site.main(["--out", str(tmp_path), "--checked-date", "2026-12-09", "--updated-date", "2026-12-09"]) == 0
    used = set(re.findall(r'url\("assets/(ink-[a-z0-9-]+\.webp)"\)', CSS))
    assert used == set(IMAGES)
    assert used <= {re.sub(r"\.[0-9a-f]{8}(?=\.webp)", "", p.name) for p in (tmp_path / "assets").iterdir()}
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'<filter id="([^"]+)"', page))
    assert ids == set(re.findall(r"url\(#([a-z-]+)\)", CSS))
    assert '<svg class="ink-defs" width="0" height="0" aria-hidden="true"' in page
