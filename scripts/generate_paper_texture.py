"""紙テクスチャ（site/assets/paper.webp）の生成スクリプト（Issue #35）。

旧タイル（768×768）は鏡像タイリングで境界の画素値を連続化していたが、
鏡像の対称模様そのものが 768px 周期で並び、繰り返しが知覚できてしまった
（kako の指摘。v3 要件「繰り返し無し」にも反する）。本スクリプトは方式を
改め、次を満たすタイルを手続き的に生成する:

- 2048×2048 と大きく取り、周期そのものを画面の尺度から遠ざける。
- 内容はトーラス上のフラクタルノイズ（FFT で帯域整形した白色ノイズ）。
  DFT の周期性により端同士は構造的に連続し、継ぎ目は原理的に出ない。
  鏡像対称は持たない。
- 目印になる特徴（濃い斑点・シミ・強い繊維）は入れない。各画素の
  平均色からのずれを tanh で柔らかく頭打ちにし、グレーの全レンジを
  狭く保つ（docs/design-references.md の「±5% 以内・濃い斑点なし」に従う）。
- 平均色は旧テクスチャの実測平均に一致させる。背景色 --paper や
  multiply で刷る場面イラストとの馴染みは従来どおり。

依存: numpy と Pillow（保守用ツールであり、ビルド本体 build_site.py の
標準ライブラリのみという前提には含まれない）。乱数シードは固定で、
同じ環境では同じタイルが再生成できる。生成後に自己検証（寸法・平均色・
標準偏差・端の連続性・鏡像非対称・グレーのレンジ）を行い、満たさなければ
異常終了する。

使い方: python3 scripts/generate_paper_texture.py [--out PATH]
"""

import argparse
import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image

SEED = 20261206
SIZE = 2048
WEBP_QUALITY = 85
# 旧テクスチャの実測平均色（この平均に合わせると --paper #FFBE9D との差は
# 従来どおり1階調以内に収まる）。
TARGET_MEAN = np.array([254.493, 190.465, 157.644])
# チャンネルごとの標準偏差の目標。旧テクスチャの実測値を、クランプ前の
# 連続場への目標として使う。デコード後の標準偏差はこの値にはならない:
# tanh の頭打ちと WebP の量子化で減衰し、実測 (0.67, 1.46, 2.01) になる
# （DECODED_STD。verify() がこちらを検証する）。
TARGET_STD = np.array([1.51, 2.37, 3.00])
# デコード後の標準偏差の実測（シード固定の生成物に対する値）。
# verify() はこの近傍にあることを固定し、生成条件の変更でムラの強さが
# 実測から大きく外れたら検出できるようにする。
DECODED_STD = np.array([0.67, 1.46, 2.01])
DECODED_STD_TOL = 0.5
# ずれの頭打ち（σ比）。目印になる外れ値を潰すための pointwise 処理で、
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


def compose(fields, base):
    img = base[None, None, :] + fields
    for _ in range(3):
        img = np.clip(img, 0, 255)
        img = img + (base - img.mean(axis=(0, 1)))[None, None, :]
    return Image.fromarray(np.clip(img, 0, 255).round().astype(np.uint8), "RGB")


def encode(img):
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=WEBP_QUALITY, method=6)
    return buf.getvalue()


def verify(data):
    im = Image.open(io.BytesIO(data)).convert("RGB")
    a = np.asarray(im).astype(float)
    gray = a.mean(axis=2)
    assert im.size == (SIZE, SIZE), im.size
    mean = a.mean(axis=(0, 1))
    assert np.all(np.abs(mean - TARGET_MEAN) <= 0.75), mean
    # 標準偏差: デコード後の実測の近傍にあること。場への目標 TARGET_STD は
    # クランプと量子化で減衰するため、デコード値とは一致しない（コメント参照）。
    std = a.std(axis=(0, 1))
    assert np.all(np.abs(std - DECODED_STD) <= DECODED_STD_TOL), std
    # 端の連続性: 左右端・上下端の画素値差の絶対値が小さいこと。実測は
    # 左右 0.68／上下 0.75 で、内部の隣接画素差（0.105）よりは大きいが、
    # 1階調未満のため継ぎ目として知覚されない。
    edge_lr = np.abs(a[:, 0, :] - a[:, -1, :]).mean()
    edge_tb = np.abs(a[0, :, :] - a[-1, :, :]).mean()
    assert edge_lr <= 2.0 and edge_tb <= 2.0, (edge_lr, edge_tb)
    # 鏡像対称を持たない（旧タイルの実測は 0.59。これが周期模様の正体だった。
    # ランダムな場では 1.26 程度になる）。
    mirror = np.abs(gray - gray[:, ::-1]).mean()
    assert mirror >= 1.0, mirror
    # 目印になる特徴を持たない: グレーの全レンジが狭い（旧タイルは 136）。
    assert gray.max() - gray.min() <= 16, (gray.min(), gray.max())
    return {
        "bytes": len(data), "mean": mean, "std": std,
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
    base = TARGET_MEAN.copy()
    # WebP の量子化で平均色が僅かにずれるため、デコード後の実測で1回補正する。
    for _ in range(2):
        data = encode(compose(fields, base))
        decoded = Image.open(io.BytesIO(data)).convert("RGB")
        err = np.asarray(decoded).astype(float).mean(axis=(0, 1)) - TARGET_MEAN
        base = base - err
        if np.all(np.abs(err) <= 0.2):
            break
    stats = verify(data)
    args.out.write_bytes(data)
    print(f"wrote {args.out} ({stats['bytes']} bytes)")
    print(f"  mean={stats['mean'].round(2)} std={stats['std'].round(2)}")
    print(f"  edge diff L-R={stats['edge_lr']:.3f} T-B={stats['edge_tb']:.3f} "
          f"mirror self-diff={stats['mirror']:.3f} "
          f"gray range={stats['gray_range'][0]:.0f}..{stats['gray_range'][1]:.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
