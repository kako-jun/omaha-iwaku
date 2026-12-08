"""紙テクスチャ3枚（site/assets/paper*.webp）の生成スクリプト（Issue #41）。

サーモンピンクの新聞用紙に見せる。手続き生成のノイズ（Issue #35）は紙に
見えなかったため、gpt-image-2 で生成した無地の新聞用紙8枚（art/paper/、
明度だけを保存）を素材にする。線状の繊維は入れず、点はごく少ない。

出力:
- paper.webp       大きく緩いシワと波打ち。8枚を重なりをぼかしながら2列4段に
                   継いだ周期画像（鏡像と回転はしない。光は左上で一定）。
                   表示は 2685×5370px で、画面幅より大きい
- paper-grain.webp 細かいざらつき。中間灰を soft-light で重ねる 512px タイル
- paper-fold.webp  タブロイドの中折れ。稜線の上が明るく下が影。横にだけ繰り返す

平均色は従来の紙と同じにする（背景色 --paper と1階調差以内）。

依存: numpy と Pillow（保守用ツールであり、ビルド本体 build_site.py の
標準ライブラリのみという前提には含まれない）。同じ環境では同じ画像が
再生成できる。生成後に自己検証し、満たさなければ異常終了する。

使い方: uv run --with numpy --with pillow python3 scripts/generate_paper_texture.py [--out-dir DIR]

素材（art/paper/）は、生成した元の PNG（sheet1.png〜sheet8.png、1254×1254）から
--import-originals DIR で作る: 8枚を明度だけの WebP（q90）にし、sheet1 の
(300, 280)-(812, 792) を可逆の grain.png に切り出す。粒は非可逆圧縮で失われるので、
grain.png は sheet1.webp からではなく元の PNG から切り出す。元の PNG は約 16MB
あるのでリポに置かない。出所（プロンプト・生成日・モデル・SHA-256）は docs/site.md。
"""

import argparse
import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "art" / "paper"

# 紙の平均色（--paper #FFBE9D との差は1階調以内）
MEAN = np.array([254.493, 190.465, 157.644])
# 明度の増減を RGB に配る比。R は 255 に近いので小さくする
TINT = np.array([0.35, 1.25, 1.40])
# 折れ目の半透明色（明るい側と影の側）
LIGHT = np.array([255.0, 255.0, 255.0])
SHADE = np.array([120.0, 62.0, 40.0])

SHEETS = 8
OVERLAP = 180            # 素材を継ぐときの重なり（px）
RELIEF_SIZE = (1074, 2148)   # 保存寸法。表示はこの 2.5 倍
GRAIN_SIZE = 512
FOLD_SIZE = (700, 240)   # 表示は 2800×240
BYTE_BUDGET = 72 * 1024  # 3枚の合計
GRAIN_BOX = (300, 280, 812, 792)  # grain.png: sheet1 の切り出し位置（左, 上, 右, 下）


def blur(a, sigma):
    """端を折り返してから掛けるガウスぼかし。"""
    r = int(sigma * 3) + 1
    p = np.pad(a, r, mode="reflect")
    fy = np.fft.fftfreq(p.shape[0])[:, None]
    fx = np.fft.rfftfreq(p.shape[1])[None, :]
    h = np.exp(-2 * (np.pi * sigma) ** 2 * (fx ** 2 + fy ** 2))
    return np.fft.irfft2(np.fft.rfft2(p) * h, s=p.shape)[r:-r, r:-r]


def periodic(u):
    """周期成分と滑らかな成分への分解（Moisan）。鏡像なしで端が連続する。"""
    h, w = u.shape
    v = np.zeros_like(u)
    v[0] += u[-1] - u[0]
    v[-1] += u[0] - u[-1]
    v[:, 0] += u[:, -1] - u[:, 0]
    v[:, -1] += u[:, 0] - u[:, -1]
    den = (2 * np.cos(2 * np.pi * np.arange(h) / h)[:, None]
           + 2 * np.cos(2 * np.pi * np.arange(w) / w)[None, :] - 4)
    den[0, 0] = 1
    s = np.fft.fft2(v) / den
    s[0, 0] = 0
    return u - np.real(np.fft.ifft2(s))


def load_gray(name):
    # 素材は明度だけ。RGB に開いてから重み付けし、モードの違いを吸収する
    im = Image.open(SOURCE / name).convert("RGB")
    return np.asarray(im).astype(float) @ np.array([0.299, 0.587, 0.114])


def encode(arr, **options):
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "WEBP", method=6, **options)
    return buf.getvalue()


def make_relief():
    sheets = [load_gray(f"sheet{i}.webp") for i in range(1, SHEETS + 1)]
    n = sheets[0].shape[0]
    step = n - OVERLAP
    width, height = step * 2, step * (SHEETS // 2)
    edge = np.minimum(np.arange(n), n - 1 - np.arange(n))
    ramp = np.clip((edge + 0.5) / OVERLAP, 0, 1)
    window = np.outer(ramp, ramp)
    acc = np.zeros((height, width))
    weight = np.zeros((height, width))
    for i, lum in enumerate(sheets):
        detail = blur(lum, 1.6) - blur(lum, 55)  # 素材ごとの明るさの差は捨てる
        ys = (np.arange(n) + (i // 2) * step) % height
        xs = (np.arange(n) + (i % 2) * step) % width
        acc[np.ix_(ys, xs)] += detail * window
        weight[np.ix_(ys, xs)] += window
    canvas = Image.fromarray((acc / weight).astype(np.float32))
    canvas = np.asarray(canvas.resize(RELIEF_SIZE, Image.LANCZOS)).astype(float)
    canvas = np.sign(canvas) * np.maximum(np.abs(canvas) - 0.5, 0)  # 斑を落とす
    canvas = np.clip(canvas * 1.7, -14, 11)
    rgb = MEAN + (canvas - canvas.mean())[..., None] * TINT
    return encode(np.clip(np.rint(rgb), 0, 255).astype(np.uint8), quality=80)


def make_grain():
    crop = load_gray("grain.png")
    grain = np.clip(periodic(crop - blur(crop, 2.5)), -13, 9)
    grain = np.clip(grain * 3.0 / grain.std(), -22, 12)
    soft = np.clip(np.rint(128 + grain * 3.2), 0, 255).astype(np.uint8)
    return encode(soft, quality=74)


def make_fold():
    width, height = FOLD_SIZE
    ridge = height // 2
    rng = np.random.default_rng(5)

    def wobble(scale, amp):
        count = width // scale
        v = rng.normal(0, 1, count)
        xp = np.arange(count + 1) * width / count
        return amp * np.interp(np.arange(width), xp, np.append(v, v[0]))

    shift = wobble(70, 1.8) + wobble(14, 0.6)
    strength = 1 + wobble(60, 0.13)
    y = np.arange(height)[:, None] - ridge - shift[None, :]
    above = np.where(y < 0, 17 * np.exp(y / 13) + 7 * np.exp(-((y + 34) / 34) ** 2), 0)
    below = np.where(y >= 0, -23 * np.exp(-y / 15) - 9 * np.exp(-((y - 38) / 36) ** 2), 0)
    delta = (above + below) * strength[None, :]
    delta = (delta + np.roll(delta, 1, 0) + np.roll(delta, -1, 0)) / 3
    edge = np.minimum(np.arange(height), height - 1 - np.arange(height))
    delta = delta * np.clip(edge / 40, 0, 1)[:, None]
    gain_light = (LIGHT - MEAN).mean()
    gain_shade = (MEAN - SHADE).mean()
    alpha = np.where(delta > 0, delta / gain_light, -delta / gain_shade)
    color = np.where((delta > 0)[..., None], LIGHT, SHADE)
    rgba = np.rint(np.dstack([color, np.clip(alpha, 0, 1) * 255])).astype(np.uint8)
    rgba[..., 3] = (np.rint(rgba[..., 3] / 2) * 2).astype(np.uint8)
    rgba[rgba[..., 3] == 0] = (255, 255, 255, 0)
    return encode(rgba, lossless=True, quality=100)


def import_originals(source_dir):
    """生成した元の PNG から art/paper/ を作り直す。"""
    SOURCE.mkdir(parents=True, exist_ok=True)
    for i in range(1, SHEETS + 1):
        gray = Image.open(Path(source_dir) / f"sheet{i}.png").convert("L")
        gray.save(SOURCE / f"sheet{i}.webp", "WEBP", quality=90, method=6)
        if i == 1:
            gray.crop(GRAIN_BOX).save(SOURCE / "grain.png", optimize=True)


def decode(data, mode="RGB"):
    return np.asarray(Image.open(io.BytesIO(data)).convert(mode)).astype(float)


def verify(files):
    errors = []
    relief = decode(files["paper.webp"])
    grain = decode(files["paper-grain.webp"], "L")
    fold = decode(files["paper-fold.webp"], "RGBA")
    if relief.shape[:2] != RELIEF_SIZE[::-1]:
        errors.append(f"relief size {relief.shape}")
    mean = relief.mean(axis=(0, 1))
    if np.abs(mean - MEAN).max() > 0.75:
        errors.append(f"relief mean {mean}")
    gray = relief.mean(axis=2)
    if np.abs(gray[:, 0] - gray[:, -1]).mean() > 2 or np.abs(gray[0] - gray[-1]).mean() > 2:
        errors.append("relief edges do not wrap")
    if np.abs(gray - gray[:, ::-1]).mean() < 1:
        errors.append("relief looks mirrored")
    if grain.shape != (GRAIN_SIZE, GRAIN_SIZE) or abs(grain.mean() - 128) > 1.5:
        errors.append(f"grain {grain.shape} mean {grain.mean()}")
    if not 5 <= grain.std() <= 12:
        errors.append(f"grain std {grain.std()}")
    if fold.shape[:2] != FOLD_SIZE[::-1] or fold[0, :, 3].max() > 2 or fold[-1, :, 3].max() > 2:
        errors.append("fold strip size or edges")
    total = sum(len(d) for d in files.values())
    if total > BYTE_BUDGET:
        errors.append(f"bytes {total}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", default=str(ROOT / "site" / "assets"))
    parser.add_argument("--import-originals", metavar="DIR",
                        help="rebuild art/paper/ from the original PNGs first")
    args = parser.parse_args()
    if args.import_originals:
        import_originals(args.import_originals)
    files = {"paper.webp": make_relief(), "paper-grain.webp": make_grain(),
             "paper-fold.webp": make_fold()}
    errors = verify(files)
    if errors:
        sys.exit("verification failed: " + "; ".join(errors))
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (out / name).write_bytes(data)
        print(f"{name}: {len(data):,} bytes")


if __name__ == "__main__":
    main()
