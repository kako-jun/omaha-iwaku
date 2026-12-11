"""インクの味の素材（site/assets/ink-*.webp と style.css のマスク）の生成スクリプト（Issue #53）。

kako が比較ページで選んだ「中」の素材を、同じ seed と同じ乱数の順で作る。元になる画像は
無く、すべて手続き生成である。画素は表示の CSS px の2倍で作る。どれも単色＋不透明度で、
色は不透明度の下の1色だけ（紙色・インク色・黒）。

比較ページとの違いは軽量化だけ: 不透明度の段数を各画像の最大値を基準に減らし、
なだらかな濃淡（ink-mottle）は縦横半分で保存する（表示寸法は同じ）。

出力:
- ink-grain / ink-holes / ink-mottle  紙面全体に重ねる紙色の抜け（紙の上では見えない）
- ink-tooth / ink-pin                 黒ベタ（検証欄・下の帯）の抜け
- ink-rule-*                          太さが揺れる罫線（hl=太罫+細罫、ll=細罫2本）
- ink-frame / ink-side / ink-box      図の枠、紙面の左右の罫、黒ベタの縁
- ink-prule* / ink-brule*             表のセルの罫（紙色=黒ベタの中、ink=紙の上。Issue #85）。
                                     乱数の順で最後に作るので、上の素材は変わらない
- 題字と大見出しのかすれのマスクは site/style.css の1行に data URI で書き込む。
  外部ファイルにすると、読み込みの失敗や file:// での確認で見出しが消えるため

依存: numpy と Pillow（保守用ツール。ビルド本体 build_site.py には要らない）。
同じ環境では同じ画像が再生成できる。

使い方: uv run --with numpy --with pillow python3 scripts/generate_ink_texture.py
        （--out-dir DIR を付けると DIR に書くだけで style.css は変えない）
"""

import argparse
import base64
import io
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "site" / "assets"
CSS = ROOT / "site" / "style.css"

SEED = 202
PAPER = (254, 190, 157)  # 紙の平均色
INK = (17, 17, 17)
BLACK = (0, 0, 0)        # マスク用（不透明度だけが効く）
MASK_LINE = re.compile(r'mask-image: url\("data:image/webp;base64,[^"]*"\);')


def noise(h, w, scale, rng):
    """上下左右がつながる帯域制限ノイズ（平均0・標準偏差1）。scale は模様の画素数。"""
    f = np.fft.rfft2(rng.standard_normal((h, w)))
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.rfftfreq(w)[None, :]
    f *= np.exp(-((fx ** 2 + fy ** 2) * (scale ** 2) * 6))
    n = np.fft.irfft2(f, s=(h, w))
    return (n - n.mean()) / n.std()


def smooth_line(length, sigma, rng):
    f = np.fft.rfft(rng.standard_normal(length))
    f *= np.exp(-(np.fft.rfftfreq(length) ** 2) * sigma ** 2 * 6)
    n = np.fft.irfft(f, length)
    return (n - n.mean()) / n.std()


def alpha8(alpha, levels):
    """0..1 の不透明度を levels 段に丸めて8bitにする（比較ページと同じ丸め）。"""
    return (np.round(np.clip(alpha, 0, 1) * levels) * 255 / levels).astype(np.uint8)


def reduce_steps(a, steps):
    """軽量化: 0〜その画像の最大値を steps 段に丸める。"""
    top = int(a.max())
    return np.rint(np.rint(a / top * steps) * top / steps).astype(np.uint8)


def webp(rgb, a):
    rgba = np.zeros(a.shape + (4,), np.uint8)
    rgba[..., :3] = rgb
    rgba[..., 3] = a
    out = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(out, "WEBP", lossless=True, quality=100, method=5)
    return out.getvalue()


def fibres(size, count, rng, cluster, sliver):
    """インクが乗らなかった短い繊維と針穴。cluster が高い所に集まる。"""
    ss = 2
    im = Image.new("L", (size * ss, size * ss), 0)
    d = ImageDraw.Draw(im)
    p = np.exp(cluster * 1.1).ravel()
    for i in rng.choice(p.size, count, p=p / p.sum()):
        y, x = divmod(int(i), size)
        v = int(rng.uniform(110, 255))
        if rng.random() < sliver:
            ang = rng.uniform(0, np.pi)
            ln = rng.uniform(3, 10)
            dx, dy = np.cos(ang) * ln / 2, np.sin(ang) * ln / 2
            d.line([((x - dx) * ss, (y - dy) * ss), ((x + dx) * ss, (y + dy) * ss)],
                   fill=v, width=int(rng.integers(2, 4)))
        else:
            r = rng.uniform(0.7, 1.9)
            d.ellipse([(x - r) * ss, (y - r) * ss, (x + r) * ss, (y + r) * ss], fill=v)
    return np.array(im.resize((size, size), Image.LANCZOS), float) / 255


def rule_strip(length, region, thick, rng):
    """罫1本（高さ region、インクの太さ thick）。縁が揺れ、ときどき薄れて切れる。"""
    slow = smooth_line(length, 60, rng)
    top = (region - thick) / 2 - (slow * 0.5 + smooth_line(length, 2.5, rng) * 0.5) * 0.35 * 0.7
    bot = (region + thick) / 2 + (slow * 0.5 + smooth_line(length, 2.5, rng) * 0.5) * 0.35 * 0.7
    bot = np.maximum(bot, top + thick * 0.55)
    y = np.arange(region)[:, None]
    cov = np.clip(np.minimum(y + 1, bot) - np.maximum(y, top), 0, 1)
    cov = cov * (1 - np.clip(smooth_line(length, 14, rng) - 0.7, 0, 1.5) / 1.5 * 0.3)
    for _ in range(length // 3000):
        x = int(rng.integers(0, length - 8))
        cov[:, x:x + int(rng.integers(2, 7))] *= rng.uniform(0.05, 0.35)
    return cov


def thin(length, rng):
    return rule_strip(length, 6, 2.1, rng)


def generate():
    """(画像 {ファイル名: bytes}, マスクの bytes)。乱数の順は比較ページと同じ。"""
    rng = np.random.default_rng(SEED)
    out = {}

    def put(name, rgb, a):
        out[f"ink-{name}.webp"] = webp(rgb, a)

    grain = np.clip(noise(766, 766, 1.4, rng) - 0.9, 0, None) * 0.55 * 0.36
    put("grain", PAPER, reduce_steps(alpha8(grain, 15), 5))
    holes = fibres(1238, 2800, rng, noise(1238, 1238, 90, rng), 0.45) * 0.30
    put("holes", PAPER, reduce_steps(alpha8(holes, 31), 4))
    mottle = noise(433, 378, 35, rng) * 0.65 + noise(433, 378, 9, rng) * 0.35
    mottle = alpha8(np.clip((mottle + 0.35) / 1.9, 0, 1) * 0.07, 127)
    put("mottle", PAPER, np.asarray(Image.fromarray(mottle).resize((189, 217), Image.BOX)))

    tooth = np.clip(noise(512, 512, 2.0, rng) - 0.2, 0, 2.5) * 0.055
    put("tooth", PAPER, reduce_steps(alpha8(tooth, 31), 3))
    pin = fibres(1426, 420, rng, noise(1426, 1426, 70, rng) * 0.35, 0.05) * 0.45
    put("pin", PAPER, reduce_steps(alpha8(pin, 31), 7))

    patch = np.clip((noise(200, 1200, 17, rng) - 0.2) / 1.6, 0, 1)
    bite = np.clip((noise(200, 1200, 1.2, rng) - 0.1) / 1.4, 0, 1)
    cut = patch * bite * 0.13 + patch * 0.055 * 0.5 + np.clip(bite - 0.6, 0, 1) * 0.055
    mask = webp(BLACK, alpha8(1 - cut, 15))

    def rule(name, a):
        put(name, INK, reduce_steps(alpha8(a, 31), 7))

    for i in range(3):
        rule(f"rule-hl{i}", np.vstack([rule_strip(2902, 10, 6, rng), thin(2902, rng)]))
        rule(f"rule-ll{i}", np.vstack([thin(2902, rng), thin(2902, rng)]))

    n = 1601
    frame = np.zeros((n, n))
    frame[:6, :] = thin(n, rng)
    frame[-6:, :] = np.maximum(frame[-6:, :], thin(n, rng))
    frame[:, :6] = np.maximum(frame[:, :6], thin(n, rng).T)
    frame[:, -6:] = np.maximum(frame[:, -6:], thin(n, rng).T)
    corner = np.zeros((6, 6))
    corner[2:4, 2:] = 1
    corner[2:, 2:4] = 1
    frame[:6, :6], frame[:6, -6:] = corner, corner[:, ::-1]
    frame[-6:, :6], frame[-6:, -6:] = corner[::-1, :], corner[::-1, ::-1]
    rule("frame", frame)

    rule("side", np.hstack([thin(3998, rng).T, thin(3998, rng).T]))

    n = 1801

    def edge():
        e = smooth_line(n, 2.2, rng)
        e = 2.0 - e * 0.6
        return np.clip(np.arange(8)[:, None] + 1 - e[None, :], 0, 1)

    box = np.ones((n, n))
    box[:8, :] *= edge()
    box[-8:, :] *= edge()[::-1]
    box[:, :8] *= edge().T
    box[:, -8:] *= edge().T[:, ::-1]
    box[8:-8, 8:-8] = 0
    rule("box", box)

    # 黒ベタの中の紙色の罫（Issue #85）。既存素材の乱数の順を変えないよう、必ず最後に作る。
    # 1px 用は高さ 3px（画素 6）、2px 用は高さ 4px（画素 8）で、線は中央にある。
    def prule(name, a):
        put(name, PAPER, reduce_steps(alpha8(a, 31), 7))

    prule("prule1-0", rule_strip(2902, 6, 2.1, rng))
    prule("prule1-1", rule_strip(2902, 6, 2.1, rng))
    prule("prule2-0", rule_strip(2902, 8, 4.2, rng))

    # 表のセルの罫（インク色、Issue #85）。紙色の罫と同じ形で、これも最後に作る。
    def brule(name, a):
        put(name, INK, reduce_steps(alpha8(a, 31), 7))

    brule("brule1-0", rule_strip(2902, 6, 2.1, rng))
    brule("brule1-1", rule_strip(2902, 6, 2.1, rng))
    brule("brule2-0", rule_strip(2902, 8, 4.2, rng))
    return out, mask


def mask_declaration(mask):
    return f'mask-image: url("data:image/webp;base64,{base64.b64encode(mask).decode()}");'


def main(argv=None):
    ap = argparse.ArgumentParser(description="インクの素材を生成する")
    ap.add_argument("--out-dir", type=Path, help="指定すると画像と mask.webp を書くだけ")
    args = ap.parse_args(argv)
    images, mask = generate()
    out = args.out_dir or ASSETS
    out.mkdir(parents=True, exist_ok=True)
    for name, data in images.items():
        (out / name).write_bytes(data)
        print(f"{name}: {len(data)} bytes")
    if args.out_dir:
        (out / "mask.webp").write_bytes(mask)
    else:
        css, n = MASK_LINE.subn(lambda _m: mask_declaration(mask), CSS.read_text(encoding="utf-8"))
        if n != 1:
            raise SystemExit("style.css のマスクの行が1つではない")
        CSS.write_text(css, encoding="utf-8")
    print(f"mask: {len(mask)} bytes / images total: {sum(map(len, images.values()))} bytes")


if __name__ == "__main__":
    main()
