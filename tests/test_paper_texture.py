"""紙テクスチャと中折れのテスト（Issue #41）。

観点（適用）
  紙の模様: 消えない下限と強すぎない上限（シワ・ざらつき・合成後）
  点と線: 暗い点の割合と、細長い暗部（繊維）の数の上限
  繰り返し: 画像の内部に周期が無い。上下の鏡像でない（左右は test_build_site）
  平均色: soft-light で合成した後の色
  中折れ: 検証の直後に1本だけ付き、印刷で出ない、
          ポインタを受けず本文の後ろ、横はみ出しを作らない、上が明るく下が影
  再現と配布: 生成スクリプトの出力と一致、素材 art/ は dist に入らない
観点（非適用・別の場所）
  重量予算・CSS の表示寸法・左右の継ぎ目と鏡像は test_build_site が持つ。
  実ブラウザの座標・ヒットテストは依存（ブラウザ）が要るのでここでは持たず、
  それを決める CSS の条件を固定する。
画像の依存（numpy / Pillow）が無ければ skip せず失敗する。
しきい値の横の「実測」はコミット済みの画像の値。
"""
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "site" / "assets"
CSS = (ROOT / "site" / "style.css").read_text(encoding="utf-8")
PAPERS = ("paper.webp", "paper-grain.webp", "paper-fold.webp")
LUMA = np.array([0.299, 0.587, 0.114])
FOLD_SELECTOR = ".fold"

sys.path.insert(0, str(ROOT / "scripts"))
import build_site  # noqa: E402


def pixels(path, mode="RGB"):
    return np.asarray(Image.open(path).convert(mode), dtype=float)


def box(a, radius):
    im = Image.fromarray(np.clip(np.rint(a), 0, 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.BoxBlur(radius)), dtype=float)


@pytest.fixture(scope="module")
def sheet():
    """画面に出る紙: 地を表示寸法に拡大し、粒を等倍で敷いて soft-light で合成。"""
    relief = Image.open(ASSETS / "paper.webp").convert("RGB")
    w, h = relief.width * 5 // 2, relief.height * 5 // 2
    cb = np.asarray(relief.resize((w, h), Image.BILINEAR), dtype=float) / 255
    grain = pixels(ASSETS / "paper-grain.webp", "L") / 255
    reps = (h // grain.shape[0] + 1, w // grain.shape[1] + 1)
    cs = np.tile(grain, reps)[:h, :w, None]
    d = np.where(cb <= 0.25, ((16 * cb - 12) * cb + 4) * cb, np.sqrt(cb))
    return 255 * np.where(cs <= 0.5, cb - (1 - 2 * cs) * cb * (1 - cb),
                          cb + (2 * cs - 1) * (d - cb))


@pytest.fixture(scope="module")
def sheet_gray(sheet):
    return sheet @ LUMA


@pytest.fixture(scope="module")
def sheet_detail(sheet_gray):
    return sheet_gray - box(sheet_gray, 8)


# ---------- 模様の強さ ----------
def test_pattern_is_neither_gone_nor_loud(sheet_gray, sheet_detail):
    # 全体（実測 2.58。模様が消えた #35 の紙は約 1.0）
    assert 2.0 <= sheet_gray.std() <= 3.4, sheet_gray.std()
    # ざらつき（実測 2.19）
    assert 1.6 <= sheet_detail.std() <= 2.8, sheet_detail.std()


def test_creases_are_visible_but_faint():
    # 大きいシワは地の画像だけで測る（実測 std 1.45）
    relief = pixels(ASSETS / "paper.webp") @ LUMA
    broad = box(relief, 6)
    assert 0.8 <= broad.std() <= 2.0, broad.std()


# ---------- 点と線 ----------
def test_dark_specks_stay_rare(sheet_detail):
    # 周囲より 10 階調以上暗い画素（実測 0.011%）、14 階調以上（実測 0.0008%）
    assert (sheet_detail < -10).mean() <= 0.0004
    assert (sheet_detail < -14).mean() <= 0.00004


def components(mask):
    points = set(zip(*(a.tolist() for a in np.nonzero(mask))))
    while points:
        stack, found = [points.pop()], []
        while stack:
            y, x = stack.pop()
            found.append((y, x))
            for n in ((y + dy, x + dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1)):
                if n in points:
                    points.remove(n)
                    stack.append(n)
        yield found


def test_no_fibre_like_lines(sheet_detail):
    # 長さ 8px 以上で縦横比 3 以上の暗いつながり（実測 0 本）
    lines = 0
    for c in components(sheet_detail[:1536, :1536] < -6):
        if len(c) >= 6:
            minor, major = np.linalg.eigvalsh(np.cov(np.array(c, dtype=float).T))
            if np.sqrt(12 * major) >= 8 and major >= 9 * max(minor, 0.08):
                lines += 1
    assert lines <= 2, lines


# ---------- 繰り返し ----------
def strongest_echo(a, exclude):
    """原点から exclude px より離れた位置の、自己相関（巡回）の最大値。"""
    a = a - a.mean()
    f = np.fft.rfft2(a)
    r = np.fft.irfft2(f * np.conj(f), s=a.shape)
    r /= r[0, 0]
    h, w = r.shape
    y = np.minimum(np.arange(h), h - np.arange(h))[:, None]
    x = np.minimum(np.arange(w), w - np.arange(w))[None, :]
    return r[y * y + x * x > exclude * exclude].max()


def test_relief_has_no_repeat_inside_the_tile():
    # 実測 0.034。素材1枚が二度使われると約 0.17
    gray = pixels(ASSETS / "paper.webp") @ LUMA
    assert strongest_echo(gray - box(gray, 8), 48) <= 0.08


def test_grain_has_no_repeat_inside_the_tile():
    # 実測 0.039
    assert strongest_echo(pixels(ASSETS / "paper-grain.webp", "L"), 24) <= 0.10


def test_relief_is_not_mirrored_vertically():
    gray = pixels(ASSETS / "paper.webp") @ LUMA
    assert np.abs(gray - gray[::-1]).mean() >= 1.0


# ---------- 平均色 ----------
def test_composited_mean_colour_matches_paper(sheet):
    # --paper #FFBE9D との差は約1階調まで（実測 254.3 / 190.2 / 158.0）
    mean = sheet.mean(axis=(0, 1))
    assert np.abs(mean - (255, 190, 157)).max() <= 1.2, mean


# ---------- 中折れ: DOM ----------


def test_fold_follows_the_verification(tmp_path):
    assert build_site.main(["--out", str(tmp_path), "--checked-date", "2026-12-09", "--updated-date", "2026-12-09"]) == 0
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert page.count('class="fold"') == 1
    fold = page.index('class="fold"')
    assert page.index('class="years"') < fold < page.index("From the Letters Themselves")


# ---------- 中折れ: CSS ----------
def css_rules(css):
    """(at ルールの並び, セレクタ, {プロパティ: 値}) を出現順に返す。"""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    context, rules, buf = [], [], ""
    for token in re.split(r"([{}])", css):
        if token == "{":
            context.append(buf.strip())
            buf = ""
        elif token == "}":
            selector = context.pop()
            if not selector.startswith("@"):
                decls = dict(
                    (k.strip(), v.strip()) for k, v in
                    (d.split(":", 1) for d in buf.split(";") if ":" in d))
                rules.append((tuple(context), selector, decls))
            buf = ""
        else:
            buf = token
    return rules


def fold_rule():
    found = [(c, d) for c, s, d in css_rules(CSS) if "paper-fold" in d.get("background", "")]
    assert len(found) == 1, found
    assert found[0][0] == ()
    selectors = [s for _, s, d in css_rules(CSS) if "paper-fold" in d.get("background", "")]
    assert selectors == [FOLD_SELECTOR]
    return found[0][1]


def test_fold_is_behind_text_and_ignores_the_pointer():
    d = fold_rule()
    assert d["pointer-events"] == "none"
    assert d["z-index"] == "-1"
    assert d["position"] == "absolute"


def test_fold_cannot_widen_the_page():
    d = fold_rule()
    assert (d["left"], d["right"]) == ("0", "0")
    assert not {"width", "min-width", "transform", "margin-left", "margin-right",
                "padding"} & set(d)
    assert not any("vw" in v for v in d.values())
    assert "repeat-x" in d["background"]


def test_fold_is_centred_on_its_place_in_the_flow():
    d = fold_rule()
    assert "top" not in d and "bottom" not in d  # 流れの中の位置に置く
    assert d["height"] == "240px" and d["margin-top"] == "-120px"
    w, h = Image.open(ASSETS / "paper-fold.webp").size
    assert f"{w * 4}px {h}px" in d["background"] and h == 240


def test_no_ancestor_of_the_fold_traps_it():
    # 祖先に position や transform があると、左右がページ全幅にならない
    ancestor = re.compile(r"(^|[\s>+~])(html|body|main|:root|\*|\.sheet)$")
    for _, selector, d in css_rules(CSS):
        if any(ancestor.search(s.strip()) for s in selector.split(",")):
            # Issue #53: インクの重ねの基準として body だけは relative にする。
            # body は余白0で全幅なので、中折れの左右は変わらない
            allowed = {"static", "relative"} if selector == "body" else {"static"}
            assert d.get("position", "static") in allowed, selector
            assert not {"transform", "filter", "perspective", "contain",
                        "will-change", "z-index"} & set(d), selector


def test_fold_is_not_printed():
    hides = [d for c, s, d in css_rules(CSS)
             if c == ("@media print",) and s == ".fold"]
    # !important が無いと、後勝ちでも詳細度で本体の規則に負ける
    assert hides == [{"display": "none !important"}]


# ---------- 中折れ: 画像 ----------
def test_fold_is_light_above_dark_below_and_fades_out():
    a = pixels(ASSETS / "paper-fold.webp", "RGBA")
    alpha, ink = a[..., 3] / 255, a[..., :3] @ LUMA
    paper = np.array([254.5, 190.5, 157.6]) @ LUMA
    shift = ((ink - paper) * alpha).mean(axis=1)  # 行ごとの明暗の変化
    assert shift[100:118].mean() >= 4, shift[100:118].mean()
    assert shift[122:140].mean() <= -4, shift[122:140].mean()
    assert alpha.max() <= 0.5  # 濃い帯にしない
    assert alpha[0].max() <= 0.01 and alpha[-1].max() <= 0.01
    assert np.abs(alpha[:, 0] - alpha[:, -1]).mean() <= 0.01  # 横の継ぎ目


# ---------- 再現と配布 ----------
def test_committed_textures_match_the_generator(tmp_path):
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "generate_paper_texture.py"),
         "--out-dir", str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for name in PAPERS:
        got, want = pixels(tmp_path / name, "RGBA"), pixels(ASSETS / name, "RGBA")
        # libwebp の版の差は許し、作り方の差は落とす
        assert got.shape == want.shape, name
        assert np.abs(got - want).mean() <= 0.3, name


def test_source_art_stays_out_of_dist(tmp_path):
    sources = [p for p in (ROOT / "art" / "paper").iterdir() if p.is_file()]
    assert len(sources) == 9
    assert sum(p.stat().st_size for p in sources) <= 2 * 1024 * 1024
    assert build_site.main(["--out", str(tmp_path), "--checked-date", "2026-12-09", "--updated-date", "2026-12-09"]) == 0
    built = [p for p in tmp_path.rglob("*") if p.is_file()]
    originals = {p.read_bytes() for p in sources}
    for p in built:
        assert p.read_bytes() not in originals, p
        assert not re.fullmatch(r"(sheet\d+|grain)\.\w+", p.name), p
    assert {re.sub(r"\.[0-9a-f]{8}(?=\.webp)", "", p.name) for p in built if p.name.startswith("paper")} == set(PAPERS)
