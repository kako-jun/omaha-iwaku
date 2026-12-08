"""紙テクスチャ（site/assets/paper.webp）の生成スクリプト（Issue #35・#41）。

旧々タイル（768×768）は鏡像タイリングで、鏡像の対称模様そのものが周期と
して見えた（#35）。#35 の作り替えは繰り返しを消したが、同時に細かい粒と
繊維まで消してしまい、模様がほぼ無くなった（#41）。本スクリプトは次の
両方を満たすタイルを手続き的に生成する:

- 2048×2048 と大きく取り、鏡像を使わない。
- 地は、トーラス上のフラクタルノイズ（FFT で帯域整形した白色ノイズ）。
  端同士は構造的に連続し、継ぎ目は出ない。
- 地の上に、濃い小さな粒と短い繊維を多数刷る。タイルを格子に分けて
  各マスに1つずつ位置を揺らして置くので、偏りや単独で目立つ染みが
  できない。座標はタイルの端で回り込ませる。濃さには上限がある。
- 平均色は旧テクスチャの実測平均に一致させる。

依存: numpy と Pillow（保守用ツールであり、ビルド本体 build_site.py の
標準ライブラリのみという前提には含まれない）。乱数シードは固定。生成後に
WebP をデコードした画像で自己検証し、模様が弱すぎても強すぎても異常終了
する。

使い方: uv run --with numpy --with pillow python3 \
    scripts/generate_paper_texture.py [--out PATH]
"""

import argparse
import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image

SEED = 20261206
SIZE = 2048
WEBP_QUALITY = 80  # 75 以下だと粒がやや鈍る。85 以上は重くなるだけ
# 旧テクスチャの実測平均色（この平均に合わせると --paper #FFBE9D との差は
# 従来どおり1階調以内に収まる）。
TARGET_MEAN = np.array([254.493, 190.465, 157.644])
# 地のノイズのチャンネルごとの標準偏差の目標（クランプ前の連続場）。
TARGET_STD = np.array([1.51, 2.37, 3.00])
# 粒と繊維: 1辺あたりの格子数（マスごとに1つ）と、濃さ（グレー階調）の範囲。
SPECK_GRID = 48          # 粒 2,304 個
SPECK_RADIUS = (0.5, 1.2)
SPECK_DEPTH = (16, 52)
FIBRE_GRID = 60          # 繊維 3,600 本
FIBRE_LENGTH = (4, 11)
FIBRE_DEPTH = (9, 24)
# 模様の強さの下限。旧タイル（41585b6^）のデコード後の実測は、グレー標準
# 偏差 1.97・細部（9px 平均との差）の標準偏差 1.35・3階調超の暗点 0.60%。
# それ以上を要求する。上限は強すぎ（本文の邪魔）の検出。
STD_RANGE = (1.95, 2.8)
DETAIL_STD_RANGE = (1.35, 2.5)
DARK_RATIO_RANGE = (0.006, 0.025)
# 地のノイズのずれの頭打ち（σ比）。大きな外れ値を潰すための pointwise 処理で、
# トーラス上の関数への点ごとの適用なので周期性（継ぎ目の無さ）は保たれる。
CLAMP_SIGMA = 2.4


def toroidal_field(rng, n, filt):
    """白色ノイズを FFT で帯域整形した、トーラス上の連続場（継ぎ目なし）。"""
    noise = rng.standard_normal((n, n))
    spectrum = np.fft.rfft2(noise)
    fy = np.fft.fftfreq(n)[:, None]
    fx = np.fft.rfftfreq(n)[None, :]
    r = np.sqrt(fx**2 + fy**2) * n  # タイルあたりの周期数
    out = np.fft.irfft2(spectrum * filt(r), s=(n, n))
    return out / out.std()


def build_fields(n):
    rng = np.random.default_rng(SEED)
    # ムラ: 波長およそ n/12 以上の低周波。
    mottle = lambda r: 1.0 / (1.0 + (r / 6.0) ** 2)
    # 紙目: 波長 2〜数十 px の帯域。
    grain = lambda r: np.exp(
        -((np.log(np.maximum(r, 1e-9) / (n / 10.0))) ** 2) / (2 * 0.9**2))
    shared = 0.75 * toroidal_field(rng, n, mottle) \
        + 0.85 * toroidal_field(rng, n, grain)
    fields = []
    for c in range(3):
        indep = 0.75 * toroidal_field(rng, n, mottle) \
            + 0.85 * toroidal_field(rng, n, grain)
        f = np.sqrt(0.65) * shared + np.sqrt(0.35) * indep
        f = f / f.std() * TARGET_STD[c]
        lim = CLAMP_SIGMA * TARGET_STD[c]
        fields.append(lim * np.tanh(f / lim))
    return np.stack(fields, axis=2)


def _splat(canvas, y, x, depth):
    """小数座標へ濃さを置く（4近傍へ分配、端は回り込み、重なりは濃い方）。"""
    n = canvas.shape[0]
    y0, x0 = int(np.floor(y)), int(np.floor(x))
    fy, fx = y - y0, x - x0
    for dy, wy in ((0, 1 - fy), (1, fy)):
        for dx, wx in ((0, 1 - fx), (1, fx)):
            i, j = (y0 + dy) % n, (x0 + dx) % n
            canvas[i, j] = max(canvas[i, j], depth * min(1.0, 1.6 * wy * wx))


def _jittered_points(rng, n, k):
    """n 四方を k×k に分け、各マスに1点ずつ置いた座標（均一に散る）。"""
    cells = np.stack(
        np.meshgrid(np.arange(k), np.arange(k), indexing="ij"), -1)
    return (cells.reshape(-1, 2) + rng.random((k * k, 2))) * (n / k)


def build_marks(n):
    """粒と短い繊維の濃さ（グレー階調で暗くする量）の面。"""
    rng = np.random.default_rng(SEED + 1)
    canvas = np.zeros((n, n))
    for y, x in _jittered_points(rng, n, SPECK_GRID):
        r = rng.uniform(*SPECK_RADIUS)
        depth = rng.uniform(*SPECK_DEPTH)
        for dy in np.arange(-r, r + 0.01, 0.5):
            for dx in np.arange(-r, r + 0.01, 0.5):
                if dy * dy + dx * dx <= r * r:
                    _splat(canvas, y + dy, x + dx, depth)
    for y, x in _jittered_points(rng, n, FIBRE_GRID):
        length = rng.uniform(*FIBRE_LENGTH)
        angle = rng.uniform(0, 2 * np.pi)
        bend = rng.uniform(-0.12, 0.12)
        depth = rng.uniform(*FIBRE_DEPTH)
        for _ in np.arange(0, length, 0.5):
            angle += bend * 0.5
            y += 0.5 * np.sin(angle)
            x += 0.5 * np.cos(angle)
            _splat(canvas, y, x, depth)
    return canvas


def compose(fields, marks, base):
    # 粒と繊維は紙色の比率のまま暗くする（色味を持ち込まない）。
    ink = marks[..., None] * (TARGET_MEAN / TARGET_MEAN.mean())
    img = base[None, None, :] + fields - ink
    for _ in range(3):
        img = np.clip(img, 0, 255)
        img = img + (base - img.mean(axis=(0, 1)))[None, None, :]
    return Image.fromarray(np.clip(img, 0, 255).round().astype(np.uint8), "RGB")


def encode(img):
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=WEBP_QUALITY, method=6)
    return buf.getvalue()


def box_mean(gray, k):
    """トーラス上の k×k 移動平均。"""
    for axis in (0, 1):
        gray = sum(np.roll(gray, s, axis)
                   for s in range(-(k // 2), k // 2 + 1)) / k
    return gray


def verify(data):
    im = Image.open(io.BytesIO(data)).convert("RGB")
    a = np.asarray(im).astype(float)
    gray = a.mean(axis=2)
    assert im.size == (SIZE, SIZE), im.size
    mean = a.mean(axis=(0, 1))
    assert np.all(np.abs(mean - TARGET_MEAN) <= 0.75), mean
    # 模様の強さ（デコード後）: 圧縮で粒が潰れても、強くなりすぎても落ちる。
    gray_std = gray.std()
    assert STD_RANGE[0] <= gray_std <= STD_RANGE[1], gray_std
    detail = gray - box_mean(gray, 9)
    detail_std = detail.std()
    assert DETAIL_STD_RANGE[0] <= detail_std <= DETAIL_STD_RANGE[1], detail_std
    dark = (detail < -3).mean()
    assert DARK_RATIO_RANGE[0] <= dark <= DARK_RATIO_RANGE[1], dark
    # 均一さ: 256px 角ごとの細部の強さが揃っていること（偏り・単独の染みなし）。
    k = SIZE // 256
    blocks = detail.reshape(k, 256, k, 256).std(axis=(1, 3))
    assert blocks.max() <= blocks.min() * 1.6, (blocks.min(), blocks.max())
    # 32px 角の平均が全体平均から大きく外れない（大きい染みなし）。
    coarse = gray.reshape(SIZE // 32, 32, SIZE // 32, 32).mean(axis=(1, 3))
    assert np.abs(coarse - gray.mean()).max() <= 5.0, \
        np.abs(coarse - gray.mean()).max()
    # 端の連続性: 左右端・上下端の画素値差の絶対値が小さいこと。
    edge_lr = np.abs(a[:, 0, :] - a[:, -1, :]).mean()
    edge_tb = np.abs(a[0, :, :] - a[-1, :, :]).mean()
    assert edge_lr <= 2.0 and edge_tb <= 2.0, (edge_lr, edge_tb)
    # 鏡像対称を持たない（旧々タイルの実測は 0.59。周期模様の正体だった）。
    mirror = np.abs(gray - gray[:, ::-1]).mean()
    assert mirror >= 1.0, mirror
    # 目立つ濃点を持たない: 最も暗い画素にも下限がある（旧タイルは 77）。
    assert gray.min() >= 120 and gray.max() - gray.mean() <= 15, \
        (gray.min(), gray.max())
    return {
        "bytes": len(data), "mean": mean, "std": a.std(axis=(0, 1)),
        "gray_std": gray_std, "detail_std": detail_std, "dark": dark,
        "edge_lr": edge_lr, "edge_tb": edge_tb, "mirror": mirror,
        "gray_range": (gray.min(), gray.max()),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out", type=Path,
        default=Path(__file__).resolve().parent.parent
        / "site" / "assets" / "paper.webp")
    args = parser.parse_args()

    fields = build_fields(SIZE)
    marks = build_marks(SIZE)
    base = TARGET_MEAN.copy()
    # WebP の量子化で平均色が僅かにずれるため、デコード後の実測で補正する。
    for _ in range(3):
        data = encode(compose(fields, marks, base))
        decoded = Image.open(io.BytesIO(data)).convert("RGB")
        err = np.asarray(decoded).astype(float).mean(axis=(0, 1)) - TARGET_MEAN
        base = base - err
        if np.all(np.abs(err) <= 0.2):
            break
    stats = verify(data)
    args.out.write_bytes(data)
    print(f"wrote {args.out} ({stats['bytes']} bytes)")
    print(f"  mean={stats['mean'].round(2)} std={stats['std'].round(2)}")
    print(f"  gray std={stats['gray_std']:.3f} detail std={stats['detail_std']:.3f} "
          f"dark<-3={stats['dark']:.3%}")
    print(f"  edge diff L-R={stats['edge_lr']:.3f} T-B={stats['edge_tb']:.3f} "
          f"mirror self-diff={stats['mirror']:.3f} "
          f"gray range={stats['gray_range'][0]:.0f}..{stats['gray_range'][1]:.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
