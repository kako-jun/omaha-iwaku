"""scripts/build_site.py（第一面だけの静的サイト）のテスト。観点表。

ビルド     出力がそろう／2回で一致／ネットワーク系を import しない
内容       基準の一覧と代表引用が data/*.csv どおり。買付銘柄は書かない（Issue #60。銘柄の欄は test_build_site_picks.py）
検証欄     5年不合格・10年合格を並べ、注意（有意性・欠損・生存者バイアス）を添える
規律       絵文字・勧誘の言葉・テーマ外の色・外部読み込みが無い。JS は場面の抽選と3ファイルだけ
画像と重量 紙・場面イラストの寸法と予算、dist 総量の予算
組版       下部の帯と双子、日付は ISO、和文の禁則、2列と1列
カウンタ   訪問カウンタと最終更新日（Issue #24）
"""
import csv
import html as html_mod
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "build_site.py"

GUIDANCE = (
    "本紙は情報提供・教育を目的とした調査レポートであり、投資助言ではありません。"
    "個別銘柄の売買を勧めるものではありません。掲載している検証は過去のデータによるもので、将来を示すものではありません。"
)

PAPER_BUDGET = 72 * 1024  # Issue #41 の新聞用紙は3枚の合計で 67,896 bytes
PAPERS = ("paper.webp", "paper-grain.webp", "paper-fold.webp")
SCENE_BUDGET = 64 * 1024  # 場面イラスト1点の予算（Issue #41 の描き直しは最大 48,718 bytes）
SCENES = ("scene-moat.webp", "scene-mill.webp", "scene-shoes.webp",
          "scene-rail.webp", "scene-candy.webp", "scene-market.webp")
# dist 総量の予算（v7: 場面イラストが3点→6点に増えた分を反映。dist 総量は
# 全アセットの所持コストで、1回の表示で読み込むのはランダムに選ばれた1点だけ。
# ただし最重イラストが 70,292→82,090 bytes に増えたため、表示重量の最大は
# v6 の約132KB から約147KB に増えている。main 側の銘柄チャート＋訪問カウンタ
# との統合後は実測 499,693 bytes（表示重量の最大は約159KB）となり、余裕は
# 約8KB（約1.6%）の薄い予算。増やすときは表示重量と合わせて見直す）
# Issue #35: 紙テクスチャの作り替えで dist 総量の実測が 527,149 bytes に
# なった（paper.webp +22,754 が主因）。テクスチャは毎画面で読むため表示重量の
# 最大も約186KB に増えるが、繰り返しを知覚させないためのタイル大型化であり、
# 予算は 520KB に引き上げて実測との余裕を約1.0% 確保する。
# Issue #44: 基準と代表引用の追加で実測 551,958 bytes。予算を 544KB にする（余裕約1%）。
# Issue #42 の分割表を足した実測は 555,090 bytes で、予算内。
# Issue #41: 場面イラストの描き直し（520x347）で 176,630 bytes 減り、実測は
# 378,460 bytes。予算を 374KB にする（余裕約1%）。
# Issue #54 の文面の変更に Issue #41 の紙（3枚で +37,592 bytes）と CSS を足した
# 実測は 407,642 bytes。予算を 402KB にする（余裕約1%）。
# Issue #57（奥付の削除）後の実測は 406,974 bytes。
# Issue #59: 開始年ごとの表で実測 411,668 bytes。予算を 407KB にする（余裕約1%）。
# Issue #60: 銘柄の一覧と詳細ページを削除して実測 365,543 bytes。予算を 361KB にする（余裕約1%）。
# Issue #53: インクの素材（画像 144,896 bytes と CSS 内のマスク）。#70 の後の実測は 530,864 bytes。
# 予算を 523KB にする（余裕約1%）。
# Issue #73: 銘柄の一覧（JS が無くても読めるよう index.html に全件置く）と、会社ごとの詳細が増えた。
# どちらも該当する会社の数で増えるので、予算は「固定分＋件数×1件分」にする（根拠は docs/site.md の v24）。
# 会社の詳細（company/）は開いたときだけ読むので別枠。
# Issue #54: 日本タブの総括（黒い箱・年ごとの表・過去の選定55行）を足した。過去の選定の行も件数に入れる
# （`<tr data-past>`）。固定分は黒い箱・表の分の CSS と HTML だけ増えたので 580KB のまま。
FRONT_BASE_BUDGET = 580 * 1024   # 一覧の行を除く第一面一式（実測の総量 779,913 bytes・行 812 のとき、予算は 580KB＋812×300）
FRONT_ROW_BUDGET = 300           # 一覧の1行（実測の平均 259 bytes）
DETAIL_FILE_BUDGET = 32 * 1024   # 詳細1件（実測の最大 19,881 bytes）
DETAIL_AVERAGE_BUDGET = 20 * 1024  # 詳細の平均（実測 14,220 bytes）

def read_csv(name):
    with open(ROOT / "data" / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def build(out_dir):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out_dir)],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("dist")
    r = build(out)
    assert r.returncode == 0, r.stderr
    return out


@pytest.fixture(scope="module")
def index_html(built):
    return (built / "index.html").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def css(built):
    return asset(built, "style.css").read_text(encoding="utf-8")


def asset(out, name):
    """版つきの名前で出力されたファイル（style.css → style.<8桁>.css、Issue #74）。"""
    p = Path(name)
    found = [f for f in (out / p.parent).glob(f"{p.stem}.*{p.suffix}")
             if re.fullmatch(re.escape(p.stem) + r"\.[0-9a-f]{8}" + re.escape(p.suffix), f.name)]
    assert len(found) == 1, (name, found)
    return found[0]


def versioned_ref(name):
    """JS と画像は原本のまま出力されるので、原本の内容から版つきの参照を作る（Issue #63）。"""
    return load_build_module().versioned(name, (ROOT / "site" / name).read_bytes())


def load_build_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_site_mod", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------- ビルド ----------
def test_build_outputs_exist(built):
    for rel in ("index.html", "style.css", *[f"assets/{n}" for n in (*PAPERS, *SCENES)]):
        p = built / rel if rel == "index.html" else asset(built, rel)
        assert p.is_file() and p.stat().st_size > 0, rel
    assert not list((built / "assets").glob("cartoon*"))  # 人物の風刺画は v2 で廃止


def test_build_index_key_sections(index_html):
    for marker in ("The Omaha Iwaku", "オマハ曰く", 'class="verdict"', 'class="years"',
                   "From the Letters Themselves", "条件で選んだ株は、指数に勝てた？",
                   "米国株の過去で調べた", "年により34〜54社",
                   "ウォーレン・バフェット", "バークシャー・ハサウェイ（本社はオマハ）"):
        assert marker in index_html, marker


def test_headline_has_no_line_above_it(index_html):
    assert "A Research Paper in One Sheet</p>" not in index_html
    assert re.search(r'<main>\s*<div class="lead-split">\s*<div class="lead-text">\s*<h2 class="lead-headline">', index_html)


def test_old_stock_urls_redirect_to_front(built):
    # Cloudflare Pages は出力直下の _redirects を読む
    assert (built / "_redirects").read_text(encoding="utf-8") == "/stocks/* / 301\n"


def test_no_purchased_stocks_on_the_site(built, index_html):
    # Issue #60: バークシャーが実際に買った銘柄は紙面に書かない。市場の欄（Issue #73）は
    # 条件に当てはまった会社を全件載せるので、買付と重なる会社があっても落とさない
    assert not (built / "stocks").exists()
    assert "stocks/" not in index_html
    holdings = {r["ticker"]: r["name"] for r in read_csv("holdings.csv")}
    outside = re.sub(r"<blockquote>.*?</blockquote>", "", index_html, flags=re.S)  # 手紙の原文は除く
    outside = re.sub(r'<div class="markets".*?<dialog', "", outside, flags=re.S)
    names = [n for n in holdings.values() if re.search(rf"(?<![A-Za-z]){re.escape(n)}(?![A-Za-z])", outside)]
    assert names == []
    for word in ("BNSF", "シーズ・キャンディ", "デクスター"):
        assert word not in index_html, word


def test_build_removes_stale_stock_pages(tmp_path):
    (tmp_path / "stocks").mkdir()
    (tmp_path / "stocks" / "ibm.html").write_text("old", encoding="utf-8")
    assert build(tmp_path).returncode == 0
    assert not (tmp_path / "stocks").exists()


def test_build_is_deterministic(built, tmp_path):
    out2 = tmp_path / "dist2"
    r = build(out2)
    assert r.returncode == 0, r.stderr
    for rel in ("index.html", "style.css", *[f"assets/{n}" for n in (*PAPERS, *SCENES)]):
        a, b = (o / rel if rel == "index.html" else asset(o, rel) for o in (built, out2))
        assert a.name == b.name and a.read_bytes() == b.read_bytes(), rel


def test_build_script_uses_no_network():
    src = SCRIPT.read_text(encoding="utf-8")
    for mod in ("urllib", "requests", "socket", "http.client"):
        assert f"import {mod}" not in src and f"from {mod}" not in src, mod


# ---------- 内容の忠実さ ----------
def test_criteria_list_matches_csv(index_html):
    # Issue #50: 基準の一覧は原文欄の1つだけで、番号順に全件並ぶ。番号は画面に出さない（Issue #60）
    criteria = read_csv("criteria.csv")
    mod = load_build_module()
    assert re.findall(r'<details class="quote-group" data-id="(C\d\d)">', index_html) == [
        c["id"] for cat in ("selection", "stance") for c in criteria if c["category"] == cat]
    summaries = re.findall(r'<details class="quote-group"[^>]*><summary>(.*?)</summary>', index_html, flags=re.S)
    assert len(summaries) == len(criteria)
    for c, summary in zip(criteria, summaries):
        plain = html_mod.unescape(summary)
        assert plain.startswith(mod.name_ja(c)), c["id"]
        assert c["name_en"] in plain and c["id"] not in plain, c["id"]
        assert ('class="metric-tag"' in summary) == bool(c["metric_link"]), c["id"]
        assert 'class="letter-years"' in summary, c["id"]


def picked_quotes():
    """生成側の規則（基準ごとに featured 優先の最大2件を年順）で選ばれる引用を CSV から再現する。"""
    quotes = read_csv("quotes.csv")
    by = {}
    for q in quotes:
        by.setdefault(q["criterion_id"], []).append(q)
    picked = []
    for cid in sorted(by, key=lambda c: [r["id"] for r in read_csv("criteria.csv")].index(c)):
        rows = sorted(by[cid], key=lambda q: int(q["year"]))
        two = ([q for q in rows if q["featured"] == "1"] or rows)[:2]
        picked.extend(sorted(two, key=lambda q: int(q["year"])))
    return picked


def test_quotes_shown_match_csv_originals(index_html):
    plain = html_mod.unescape(index_html)
    for q in picked_quotes():
        assert q["quote"] in plain, (q["criterion_id"], q["year"])
        assert f"Berkshire Hathaway Letter {q['year']}" in plain
        assert f'href="{q["source_url"]}"' in index_html, q["source_url"]


def test_quote_spotcheck_exact_strings(index_html):
    quotes = read_csv("quotes.csv")
    plain = html_mod.unescape(index_html)
    # 先頭行（C01 / 1978）を含む数件を、年・出典つきで厳密にスポットチェックする
    for q in picked_quotes()[:4]:
        assert q["quote"] in plain
        footer = f"Berkshire Hathaway Letter {q['year']} — "
        assert footer in plain, q["year"]
    first = quotes[0]
    assert first["criterion_id"] == "C01" and first["year"] == "1978"
    assert first["quote"] in plain


def test_quote_groups_are_folded_by_category(index_html):
    # Issue #44: 原文欄は基準ごとの <details>（初期状態は閉じる）で、区分ごとに見出しが立つ
    criteria = read_csv("criteria.csv")
    assert index_html.count('<details class="quote-group"') == len(criteria)
    assert "<details open" not in index_html
    sel = index_html.index('<h3 class="quote-category">銘柄選び</h3>')
    stance = index_html.index('<h3 class="quote-category">経営・投資姿勢</h3>')
    for c in criteria:
        pos = index_html.index(f'data-id="{c["id"]}"')
        assert (sel < pos < stance) if c["category"] == "selection" else pos > stance, c["id"]
    assert f"本紙が整理した{len(criteria)}の基準" in index_html
    assert "a formidable barrier" in index_html


# ---------- 判定の正直さ ----------
@pytest.fixture(scope="module")
def verdict_section(index_html):
    m = re.search(r'<section class="verdict".*?</section>', index_html, flags=re.S)
    assert m
    return m.group(0)


def test_verdict_states_the_result_of_every_case(verdict_section):
    rows = [r for r in read_csv("recalc_us_summary.csv")
            if r["version"] == "i" and r["stage"] in ("4_by_reason", "4s_proceeds_to_index")]
    assert len(rows) == 4
    assert "指数を上回った回は、どの場合も半分以下だった。" in verdict_section
    for r in rows:
        assert 2 * int(r["n_wins"]) <= int(r["n_valid"])
        assert f'{r["n_valid"]}回中{r["n_wins"]}回' in verdict_section
        assert f'{abs(float(r["median_excess"])) * 100:.1f}ポイント下' in verdict_section


def test_page_carries_no_hedging_or_research_terms(index_html):
    # Issue #70: 紙面は事実だけ。合否・順位・再計算・検定の話は docs に置く
    for word in ("合格", "無作為", "計算し直", "検定", "有意", "生存者", "良く見え",
                 "日本株の検証", "将来を保証", "この検証を読むときの注意", "verdict-notes"):
        assert word not in index_html, word


# ---------- 規律 ----------
EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u26FF\u2700-\u27BF\uFE0F\u203C\u2049\u3030\u303D\u3297\u3299]"
)


@pytest.mark.parametrize("which", ["index", "css"])
def test_no_emoji(which, index_html, css):
    text = {"index": index_html, "css": css}[which]
    assert EMOJI_RE.findall(text) == []


FORBIDDEN = ["買うべき", "狙い目", "おすすめ", "お勧め", "買い時", "今が買い",
             "今すぐ買", "buy now", "Buy Now", "BUY NOW", "儲かる", "必勝"]


@pytest.mark.parametrize("phrase", FORBIDDEN)
def test_forbidden_copy_absent(phrase, index_html, css):
    assert phrase not in index_html
    assert phrase not in css


def test_css_colors_only_theme_two(css):
    hexes = [(m.group(0).lower(), m.start()) for m in re.finditer(r"#[0-9A-Fa-f]{3,8}\b", css)]
    assert {h for h, _ in hexes} == {"#ffbe9d", "#111111"}
    # 16進数色はすべて最初の :root テーマブロックの中だけにある
    theme = re.search(r":root\s*\{(?P<body>[^}]*)\}", css)
    assert theme and "--paper: #FFBE9D" in theme.group(0) and "--ink: #111111" in theme.group(0)
    for _, pos in hexes:
        assert theme.start() <= pos < theme.end()
    assert not re.search(r"\b(?:rgb|rgba|hsl|hsla)\s*\(", css)
    # transparent は色ではなく「描かない」（Issue #85 の表の罫は透明な罫線色の下に背景の帯を敷く）
    named = re.findall(
        r":\s*(red|blue|green|white|black|gray|grey|pink|yellow|orange|purple|brown)\b",
        css,
    )
    assert named == []


def test_html_has_no_color_values(index_html):
    assert not re.search(r"#[0-9A-Fa-f]{6}\b", index_html)
    assert not re.search(r"\b(?:rgb|rgba|hsl|hsla)\s*\(", index_html)


def test_tables_are_plain(index_html):
    tags = re.findall(r"<table[^>]*>", index_html)
    assert tags and all(t == "<table>" for t in tags), tags


def test_no_external_resource_loads(index_html, css):
    # 読み込み（link/img/script の src・href と CSS の url()/@import）は相対パスのみ。
    # <a href> の内容リンク（引用の出典など）は読み込みではないので対象外にする。
    loads = re.findall(r"<(?:link|img|script)\b[^>]*(?:src|href)=\"([^\"]+)\"", index_html)
    assert loads, "前提: ローカル読み込みが存在する"
    assert all(not u.startswith(("http://", "https://", "//")) for u in loads), loads
    assert "@import" not in css
    for u in re.findall(r"url\(\"([^\"]+)\"\)", css):
        assert not u.startswith(("http://", "https://", "//")), u
    assert "fonts.googleapis" not in css and "fonts.gstatic" not in css


def test_anchor_links_are_content_links(index_html):
    # 外へのリンクは、引用の出典（berkshirehathaway.com）と日本の面の出典表記だけ
    anchors = re.findall(r'<a href="(https?://[^"]+)"', index_html)
    others = [u for u in anchors if "berkshirehathaway.com" not in u]
    assert len(others) < len(anchors)
    assert others == ["https://disclosure2.edinet-fsa.go.jp/",
                      "https://www.digital.go.jp/resources/open_data/public_data_license_v1.0"]


def test_script_is_minimal_and_local(index_html):
    # インライン JS は場面イラストのランダム選択だけ。外部ファイルは counter.js（訪問カウンタ）、
    # clearance.js（最下部の余白、Issue #32）、markets.js（市場のタブと会社の詳細、Issue #73）だけ。
    assert len(re.findall(r"<script>", index_html)) == 1
    assert re.findall(r'<script src="([^"]+)">', index_html) == [
        versioned_ref("counter.js"), versioned_ref("clearance.js"), versioned_ref("markets.js")]
    script = re.search(r"<script>(.*?)</script>", index_html, flags=re.S).group(1)
    assert "SCENES" in script and "showModal" not in script
    assert "http" not in script  # 外部読み込みなし
    for name in SCENES:
        assert versioned_ref(f"assets/{name}") in script, name


# ---------- 重量予算 ----------
def test_paper_tile_budget(built):
    size = sum(asset(built, "assets/" + n).stat().st_size for n in PAPERS)
    assert size <= PAPER_BUDGET, size


def test_paper_tile_has_no_perceivable_repeat(built):
    # Issue #35: 旧タイル（768px・鏡像タイリング）は鏡像の対称模様そのものが
    # 周期として知覚できた。地の画像は新聞用紙8枚を継いだ周期画像（Issue #41、
    # 保存 1074x2148）で、継ぎ目・鏡像対称・濃い斑点が無いことを固定する。
    from PIL import Image as PIL
    from PIL import ImageChops
    im = PIL.open(asset(built, "assets/" + "paper.webp")).convert("RGB")
    assert im.size == (1074, 2148), im.size
    # 平均色は旧テクスチャの実測平均（≒ #FEBE9E、--paper と1階調差以内）。
    thumb = im.resize((32, 32))
    px = list(thumb.getdata())
    mean = tuple(sum(p[c] for p in px) / len(px) for c in range(3))
    for got, want in zip(mean, (254.493, 190.465, 157.644)):
        assert abs(got - want) <= 1.0, mean
    gray = im.convert("L")
    # 目印になる濃い斑点が無い: グレーの全レンジはシワの陰影の分だけ（旧タイルは 77..213）。
    lo, hi = gray.getextrema()
    assert hi - lo <= 36, (lo, hi)
    # 継ぎ目が無い: 左右端・上下端の平均差の絶対値が小さい。
    def _mean_diff(a, b):
        px = list(ImageChops.difference(a, b).getdata())
        return sum(sum(p) for p in px) / (len(px) * 3)
    w, h = im.size
    assert _mean_diff(im.crop((0, 0, 1, h)), im.crop((w - 1, 0, w, h))) <= 2.0
    assert _mean_diff(im.crop((0, 0, w, 1)), im.crop((0, h - 1, w, h))) <= 2.0
    # 鏡像対称を持たない: 左右反転した自分との平均差が十分大きい
    # （旧タイルの実測は 0.59）。全面の平均は BOX 縮小の
    # ブロック平均の平均として取る（面積平均なので全体平均と一致する）。
    diff = ImageChops.difference(
        gray, gray.transpose(PIL.Transpose.FLIP_LEFT_RIGHT))
    blocks = list(diff.resize((64, 64), PIL.Resampling.BOX).getdata())
    assert sum(blocks) / len(blocks) >= 1.0


def test_paper_background_size_matches_tile(built, css):
    # CSS の表示寸法は画像の実寸と対応させる: 地は保存寸法の 2.5 倍（縦横比を
    # 保ち、画面幅より大きい）、粒は等倍。ずれると質感の尺度が変わる。
    from PIL import Image as PIL
    relief = PIL.open(asset(built, "assets/" + "paper.webp")).size
    grain = PIL.open(asset(built, "assets/" + "paper-grain.webp")).size
    m = re.search(
        r'background-image:\s*url\("assets/paper-grain\.\w{8}\.webp"\),\s*url\("assets/paper\.\w{8}\.webp"\);'
        r"\s*background-size:\s*(\d+)px\s+(\d+)px,\s*(\d+)px\s+(\d+)px;"
        r"\s*background-blend-mode:\s*soft-light,\s*normal;",
        css)
    assert m, "紙の2層の指定が無い"
    gw, gh, rw, rh = map(int, m.groups())
    assert (gw, gh) == grain, (gw, gh, grain)
    assert (rw, rh) == (relief[0] * 5 // 2, relief[1] * 5 // 2), (rw, rh, relief)


def test_scenes_share_one_pixel_size(built):
    # Issue #41: 絵ごとの寸法と線の細かさの不揃いを無くす。6点とも同じ画素
    # 寸法（表示幅の上限 520px と等倍の 3:2）にする。
    from PIL import Image as PIL
    sizes = {n: PIL.open(asset(built, "assets/" + n)).size for n in SCENES}
    assert set(sizes.values()) == {(520, 347)}, sizes


def scene_pixels(path):
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"), dtype=float)


@pytest.mark.parametrize("name", SCENES)
def test_scene_ground_is_white(built, name):
    # 四隅の4点だけでなく外周全体を見る（灰色の地は multiply で矩形が浮く）。
    import numpy as np
    a = scene_pixels(asset(built, "assets/" + name))
    edge = np.ones(a.shape[:2], dtype=bool)
    edge[4:-4, 4:-4] = False
    assert a[edge].mean() >= 254, (name, a[edge].mean())


@pytest.mark.parametrize("name", SCENES)
def test_scene_is_achromatic(built, name):
    a = scene_pixels(asset(built, "assets/" + name))
    spread = (a.max(axis=2) - a.min(axis=2)).max()
    assert spread <= 2, (name, spread)


@pytest.mark.parametrize("name", SCENES)
def test_scene_budget(built, name):
    size = asset(built, "assets/" + name).stat().st_size
    assert size <= SCENE_BUDGET, (name, size)


def test_total_dist_size_budget(built):
    total = sum(p.stat().st_size for p in built.rglob("*") if p.is_file() and p.parent.name != "company")
    page = (built / "index.html").read_text(encoding="utf-8")
    # 一覧の行（詳細つき）と、日本の過去の選定の行（Issue #54）。どちらも件数に比例させる
    rows = page.count("<tr data-detail=") + page.count("<tr data-past>")
    assert rows > 0 and 0 < total <= FRONT_BASE_BUDGET + rows * FRONT_ROW_BUDGET, (total, rows)
    details = [p.stat().st_size for p in (built / "company").iterdir()]
    assert max(details) <= DETAIL_FILE_BUDGET, max(details)
    assert sum(details) <= len(details) * DETAIL_AVERAGE_BUDGET, (len(details), sum(details))


def test_assets_copied_verbatim(built):
    for name in (*PAPERS, *SCENES):
        assert asset(built, "assets/" + name).read_bytes() == \
            (ROOT / "site" / "assets" / name).read_bytes(), name
    # style.css は url() の名前に版を入れるだけで、他は原本のまま（Issue #63・#74）
    css = asset(built, "style.css").read_text(encoding="utf-8")
    assert re.sub(r"\.[0-9a-f]{8}(?=\.webp)", "", css) == (ROOT / "site" / "style.css").read_text(encoding="utf-8")


# ---------- 常時表示の案内 ----------
def test_guidance_bar_present(index_html):
    assert '<div class="guidance-bar" role="note">' in index_html
    assert GUIDANCE in html_mod.unescape(index_html)


def test_guidance_bar_is_fixed(css):
    # 本体の定義（モバイル側のサイズ上書きではなく）が fixed であること
    bodies = re.findall(r"\.guidance-bar\s*\{(?P<body>[^}]*)\}", css)
    fixed = [b for b in bodies if "position: fixed" in b]
    assert fixed and "bottom: 0" in fixed[0]


# ---------- v3 の分担（色・画風・言語・フォント・ボタンの見せ方） ----------
def _luminance(hex_color):
    rgb = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def test_paper_ink_contrast_at_least_7(css):
    # v4 の紙色 #FFBE9D は v3 #FFD1B6 よりピンク寄りだが、黒文字とのコントラストは 7:1 以上を保つ（実測 11.78:1）
    paper = re.search(r"--paper:\s*(#[0-9A-Fa-f]{6})", css).group(1)
    ink = re.search(r"--ink:\s*(#[0-9A-Fa-f]{6})", css).group(1)
    ratio = (_luminance(paper) + 0.05) / (_luminance(ink) + 0.05)
    assert ratio >= 7.0, ratio


def test_css_uses_serif_only(css):
    # v3: ゴシック体スタックは使わない（"sans" の語自体が CSS に現れない）
    assert "sans" not in css.lower()
    assert "--serif" in css


def test_body_copy_is_japanese_titles_stay_english(index_html):
    # 本文は日本語、題・見出しは英語のまま
    assert "手紙から、投資の基準を27件取り出した" in index_html
    for marker in ("The Omaha Iwaku", "The Criteria Are in the Letters", "From the Letters Themselves"):
        assert marker in index_html, marker


def test_scene_display_width_is_about_half_of_v2(css):
    m = re.search(r"\.scene img\s*\{(?P<body>[^}]*)\}", css)
    assert m and "min(520px, 100%)" in m.group("body")


def test_scene_img_has_no_initial_src(index_html):
    # D1: 初期 HTML の場面 <img> は src を持たず、JS が選んだ1点だけが読み込まれる。
    # JS 無効時は <noscript> の1点目（堀の城）が出る。
    tag = re.search(r'<img id="scene-img"[^>]*>', index_html)
    assert tag and "src=" not in tag.group(0)
    assert f'<noscript><img src="{versioned_ref("assets/scene-moat.webp")}"' in index_html


# ---------- v4（紙色・モバイル改行） ----------
def test_v4_paper_is_pinker_than_v3(css):
    # v4 の紙色は v3 #FFD1B6 と v2 #FF9E7D の中間域で、ピンク寄り（G/B が下がる）
    paper = re.search(r"--paper:\s*#([0-9A-F]{2})([0-9A-F]{2})([0-9A-F]{2})", css)
    r, g, b = (int(x, 16) for x in paper.groups())
    assert (r, g, b) == (0xFF, 0xBE, 0x9D)
    assert 0x7D < b < 0xB6 and 0x9E < g < 0xD1  # v2 と v3 の間にある


def test_v4_mobile_header_rules(css):
    # モバイルでは題字が流動サイズで1行に収まり、帯の要素は語の途中で割れず、
    # 2要素の帯は左右の端に振り分けたままになる（Issue #57）
    mobile = re.search(r"@media \(max-width: 620px\) \{(?P<body>.*?)\n\}", css, flags=re.S)
    assert mobile, "モバイル用メディアクエリが無い"
    body = mobile.group("body")
    assert ".masthead h1" in body and "7.9vw" in body and "white-space: nowrap" in body
    assert "flex-basis: 100%" not in body
    for strip in (r"\.top-strip", r"\.date-strip"):
        assert re.search(rf"^{strip} \{{[^}}]*justify-content: space-between", css, flags=re.M)
        assert not re.search(rf"{strip} \{{[^}}]*justify-content: center", body)
    # 帯の要素そのものにも nowrap が効いている（基本ルール側）
    assert ".top-strip span, .date-strip span { white-space: nowrap; }" in css
    # リード見出しは均等割り
    assert "text-wrap: balance" in css


# ---------- v5（日付・数値の整列／イラストの紙への合成／モバイル改行の細部） ----------
def build_with_dates(out, checked, updated):
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out), "--checked-date", checked, "--updated-date", updated],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, r.stderr
    return (out / "index.html").read_text(encoding="utf-8")


def test_v5_masthead_date_is_iso(tmp_path):
    # 日付はサイト全体で ISO 形式 YYYY-MM-DD の1形式だけ。題字の下は最終チェック日、末尾は最終更新日
    page = build_with_dates(tmp_path / "d", "2031-02-03", "2031-01-05")
    assert "2031-02-03 (Monday)" in page and "最終更新 2031-01-05" in page
    assert not re.search(
        r"\b(?:January|February|March|April|May|June|July|August|"
        r"September|October|November|December) \d{4}\b", page)


def test_v5_numeric_alignment_rules(index_html, css):
    # 等幅数字は body と表の両方に掛かり、数値列は class="num"（右寄せ）で揃う
    assert css.count("font-variant-numeric: tabular-nums") >= 2
    assert re.search(r"td\.num, th\.num \{ text-align: right", css)
    verdict = re.search(r'<section class="verdict".*?</section>', index_html, flags=re.S).group(0)
    assert '<td class="num">11回中5回</td><td class="num">6.6ポイント下</td>' in verdict
    assert '<td class="num">32.8ポイント下</td>' in verdict


def test_all_full_dates_are_iso(index_html):
    months = (r"(?:January|February|March|April|May|June|July|August|"
              r"September|October|November|December)")
    for pat in (months + r"\s+\d{1,2},?\s+\d{4}\b", r"\b\d{1,2}\s+" + months + r"\s+\d{4}\b",
                r"\b\d{4}/\d{1,2}/\d{1,2}\b", r"\d{4}年\d{1,2}月\d{1,2}日"):
        assert not re.search(pat, index_html, flags=re.IGNORECASE), pat


def test_v6_numeric_cells_use_equal_width_figure_stack(css):
    # v6: tabular-nums だけでは実レンダリングで桁が揃わなかった（本文スタックの
    # 代替フォントは数字がプロポーショナルで 'tnum' 自体を持たないため無効だった）。
    # 数値セルは「デフォルトで等幅数字」のセリフ体スタック --num を使う。
    assert "--num:" in css
    num_stack = re.search(r"--num:\s*([^;]+);", css).group(1)
    for face in ("Noto Serif", "Times New Roman"):
        assert face in num_stack, num_stack
    assert re.search(r"td\.num, th\.num \{[^}]*font-family: var\(--num\)", css)
    # ウェブフォントは依然として読み込まない（test_no_external_resource_loads と併せて担保）


def test_v5_scene_images_are_white_ground_ink(css, built):
    # イラストの地は純白に正規化され、CSS の multiply で紙テクスチャに合成される:
    # 白×紙＝紙そのものになるため矩形の境界・色調の段差が出ない
    from PIL import Image as PIL
    for name in SCENES:
        im = PIL.open(asset(built, "assets/" + name)).convert("RGB")
        w, h = im.size
        for xy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
            assert im.getpixel(xy) == (255, 255, 255), (name, xy)
        r, g, b = im.getpixel((w // 2, h // 2))
        assert r == g == b  # インクはグレースケール（色味を持たない）
    scene = re.search(r"\.scene img\s*\{(?P<body>[^}]*)\}", css)
    assert scene and "mix-blend-mode: multiply" in scene.group("body")


def test_v5_mobile_line_break_fixes(index_html, css):
    # 引用フッターの出典リンクは1単位（nbsp＋nowrap）で、"(original letter)"
    # だけが次行に落ちない
    assert "Source&nbsp;(original&nbsp;letter)" in index_html
    link = re.search(r"blockquote footer \.source-link\s*\{(?P<body>[^}]*)\}", css)
    assert link and "white-space: nowrap" in link.group("body")
    # 和文の禁則処理は厳格モードで、本文系の要素に明示されている
    assert "line-break: strict" in css
    assert ".standfirst" in css and ".lead-text > ul" in css


# ---------- v11（PC幅の複数ペイン、Issue #37） ----------
def test_v11_two_columns_at_pc_width(index_html, css):
    # DOM は見出しと要約 → 挿絵。PC幅は横に並べ、米国の検証欄は全幅の2段組
    split = re.search(r'<div class="lead-split">(.*?)<div class="markets"', index_html, flags=re.S)
    assert split, "lead-split が無い"
    seg = split.group(1)
    assert seg.index('class="lead-text"') < seg.index('class="scene"')
    wide = next(b for b in css.split("@media") if b.startswith(" (min-width: 1000px) {"))
    assert ".lead-split { display: grid; grid-template-columns: 7fr 5fr;" in wide
    assert ".market .verdict { display: grid; grid-template-columns: 5fr 6fr;" in wide


# ---------- v6（JS 無効時の到達性・重複表記・本文の日本語ラベル） ----------


# ---------- 読者向けの文面の抽出 ----------
def _reader_text(page):
    """読者が目にする・聞くテキストを取り出す。タグと style は落とすが、
    <script> の中身は残す: 場面イラストの title/note は script 内の SCENES が
    唯一の出所で、JS が textContent で読者面に出すため、検査対象に含める。
    リンク先・画像ファイルの URL そのもの（href/src の値、SEC のアーカイブ
    URL 等）は本文の説明ではないため値だけを落とす。alt の文はスクリーン
    リーダーが読むので残す。"""
    # 注意: script の中身を残す都合で JS コード自体も検査文字列に混ざる。
    # 現行の禁止パターン（読者向けの語・パス）とは衝突しないが、将来 JS 側に
    # それらを含む文字列やコメントを書くと誤検出する点は承知のうえの設計。
    body = re.sub(r"<style\b.*?</style>", " ", page, flags=re.S)
    body = re.sub(r'\b(?:href|src)="[^"]*"', " ", body)
    body = re.sub(r"https://[A-Za-z0-9./_\-]+", " ", body)  # 出典表記の URL
    alts = " ".join(re.findall(r'\balt="([^"]*)"', body))
    return html_mod.unescape(re.sub(r"<[^>]+>", " ", body)) + " " + alts


def test_no_mock_or_repo_paths_in_reader_text(index_html):
    # 読者向け面に「モック／mockup」と、ファイルパス・リポジトリ都合の説明が現れないこと
    text = _reader_text(index_html)
    assert "モック" not in text
    assert "mockup" not in text.lower()
    assert "data/" not in text
    assert "docs/" not in text
    assert ".csv" not in text


# ---------- 訪問カウンタとバージョン（Issue #24） ----------
COUNTER_ID = "omaha-iwaku-c61dd68b"
COUNTER_URL = (
    "https://api.nostalgic.llll-ll.com/visit?action=increment"
    f"&id={COUNTER_ID}&format=text"
)


def test_footer_has_counter_and_version(index_html):
    m = re.search(
        r'<div class="site-foot">\s*'
        r'<span id="visit-counter" hidden>閲覧 <span id="visit-count"></span> 回</span>\s*'
        r'<span class="build-version">(最終更新 \d{4}-\d{2}-\d{2})</span>\s*</div>',
        index_html,
    )
    assert m
    # main より下、ページ最下部（案内帯の前）にある
    assert index_html.index("</main>") < m.start() < index_html.index('class="guidance-bar"')


def test_check_date_older_than_update_date_stops_the_build(tmp_path):
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(tmp_path), "--checked-date", "2031-01-04",
         "--updated-date", "2031-01-05"], cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert r.returncode != 0 and "最終チェック日" in r.stderr


def test_dates_come_from_the_committed_file(index_html):
    # Issue #73: ビルドした日ではなく data/site_dates.json の日付。チェック日は掲載データの基準日以後
    import datetime
    import json
    saved = json.loads((ROOT / "data" / "site_dates.json").read_text(encoding="utf-8"))
    checked = datetime.date.fromisoformat(saved["checked"])
    assert f"{saved['checked']} ({checked.strftime('%A')})" in index_html
    assert f'<span class="build-version">最終更新 {saved["updated"]}</span>' in index_html
    assert saved["checked"] >= saved["updated"]
    for meta in ("picks_us.meta.json", "picks_japan.meta.json"):
        as_of = json.loads((ROOT / "data" / meta).read_text(encoding="utf-8"))["as_of"]
        assert saved["checked"] >= as_of, meta


def test_counter_js_id_url_and_silent_failure(built):
    js = asset(built, "counter.js").read_text(encoding="utf-8")
    assert js == (ROOT / "site" / "counter.js").read_text(encoding="utf-8")
    assert COUNTER_URL in js
    assert "cache: 'no-store'" in js
    assert "/^\\d+$/" in js and "toLocaleString()" in js
    assert "catch" in js and "response.ok" in js
    # 外部読み込みはこの API 1か所だけ
    assert re.findall(r"https?://[^'\"\s]+", js) == [COUNTER_URL]


def test_counter_id_documented(built):
    assert COUNTER_ID in (ROOT / "docs" / "site.md").read_text(encoding="utf-8")


def test_clearance_js_pins_twin_to_measured_bar_height(built, index_html):
    # Issue #32: 双子はバーより僅かに狭く、文面の組み上がりだけでは高さが
    # バーと一致しない（幅540px 実測で +6px）。clearance.js がバーの
    # offsetHeight を実測して双子の height に反映し、リサイズにも追随する。
    # JS 無効時は双子自身の高さがフォールバックとして残る。
    js = asset(built, "clearance.js").read_text(encoding="utf-8")
    assert js == (ROOT / "site" / "clearance.js").read_text(encoding="utf-8")
    assert "querySelector('.guidance-bar')" in js
    assert "querySelector('.guidance-clear')" in js
    assert "offsetHeight" in js and "style.height" in js
    assert "addEventListener('resize'" in js
    # ネットワーク読み込みは一切しない（同一オリジンの静的ファイルのみ）
    assert "http" not in js and "fetch" not in js
    # 読み込みタグは両ページとも案内帯の後（バーと双子の両方が DOM にある位置）
    assert index_html.index('class="guidance-bar"') < index_html.index(versioned_ref("clearance.js"))


def test_site_foot_uses_theme_colors_only(css):
    block = re.search(r"\.site-foot \{.*?\}", css, flags=re.S).group(0)
    assert "#" not in block and "rgb" not in block
    assert "[hidden]" in css and "display: none" in css


def test_build_version_stays_right_without_counter(css):
    # Issue #30: カウンタは取得成功時のみ表示される。カウンタが無い行でも
    # バージョンが左へ寄らないよう、.build-version 自身が右寄せを担う
    # （space-between だけでは単独アイテムが左端に来てしまう）。
    block = re.search(r"\.build-version \{.*?\}", css, flags=re.S).group(0)
    assert "margin-left: auto" in block


# ---------- 最下部の余白（Issue #27） ----------
def test_guidance_clear_twin_ends_the_sheet(index_html):
    # 固定バーと同じ文を持つ不可視の双子が、.site-foot より下・シートの
    # 末尾（案内帯より前）にちょうど1つある
    m = re.search(
        r'<div class="guidance-clear" aria-hidden="true">(.*?)</div>', index_html, flags=re.S)
    assert m
    assert html_mod.unescape(m.group(1)) == GUIDANCE
    assert index_html.count('class="guidance-clear"') == 1
    assert index_html.index('class="site-foot"') < m.start() < index_html.index('class="guidance-bar"')


def test_sheet_bottom_clearance_is_the_twin_not_padding(css):
    # .sheet の下パディングにバー用の余白（56px の calc）は残っていない
    assert not re.search(r"(?<![\d.])56px", css)  # 256px などは別物
    sheet = re.search(r"\.sheet \{(?P<body>[^}]*)\}", css).group("body")
    assert "display: flex" in sheet and "flex-direction: column" in sheet
    # 短いページでフッタブロックを底へ付けるための auto マージン
    assert re.search(r"\.sheet > main \{[^}]*margin-bottom: auto", css)
    # 双子はバーとタイポグラフィを共有し、シート全幅に広がる
    assert re.search(r"\.guidance-bar, \.guidance-clear \{", css)
    twin = re.search(r"^\.guidance-clear \{(?P<body>[^}]*)\}", css, flags=re.M).group("body")
    assert "visibility: hidden" in twin and "margin: 0 -22px" in twin


# ---------- 最下部の並びと双子のマージン（Issue #29 フォローアップ） ----------
def test_no_publisher_line_and_site_foot_follows_main(index_html):
    # Issue #57: 発行元の表記も、空になる奥付の要素も出さない。カウンタ行は
    # main の外（シートの直接の子）で main の直後に並ぶ。
    for word in ("発行:", "発行：", "編集部", "研究デスク", "colophon"):
        assert word not in index_html, word
    assert re.search(r'</main>\s*<div class="site-foot">', index_html)


def test_masthead_strips_have_two_items(index_html):
    # Issue #57: 内容が重なる "Research Edition" と "Built from the Letters" は帯に置かない
    for page in (index_html,):
        top = re.search(r'<div class="top-strip">(.*?)</div>', page, flags=re.S).group(1)
        assert re.findall(r"<span[^>]*>(.*?)</span>", top) == [
            "Shareholder Letters Research", "Omaha — Letters Desk"]
        date = re.search(r'<div class="date-strip">(.*?)</div>', page, flags=re.S).group(1)
        spans = re.findall(r"<span[^>]*>(.*?)</span>", date)
        assert len(spans) == 2 and spans[1] == "The Evidence Is in the Letters"


def test_css_has_no_colophon_rules(css):
    assert "colophon" not in css


def test_twin_margins_track_sheet_padding_including_mobile(css):
    # 双子（.guidance-clear）の負の左右マージンは、シートの左右パディングを
    # 打ち消して双子をシート全幅に広げるためのもの。通常幅とモバイル
    # （620px 以下）の両方で、パディングの値に追随していること。
    # #32 以降、双子の高さは clearance.js が実測で決めるが、幅の広げ方は
    # 依然このマージンが担い、JS 無効時のフォールバック（双子自身の高さ）が
    # バーに近づくのもこの全幅化による。
    sheet = re.search(r"\.sheet \{(?P<body>[^}]*)\}", css).group("body")
    assert "padding: 12px 22px 0" in sheet
    twin = re.search(r"^\.guidance-clear \{(?P<body>[^}]*)\}", css, flags=re.M)
    assert "margin: 0 -22px" in twin.group("body")
    # モバイルではシートのパディングが左右 12px になり、双子も -12px になる
    assert re.search(r"\.sheet \{ padding: 10px 12px 0;", css)
    mobile_twin = re.search(
        r"@media \(max-width: 620px\) \{\s*\.guidance-clear \{ margin: 0 -12px; \}\s*\}",
        css,
    )
    assert mobile_twin
    # モバイル側の双子規則は基本規則より後ろにあり、カスケードで勝つ
    # （先行するモバイル用ブロックからは届かない位置。CSS 内コメントの意図）
    assert mobile_twin.start() > twin.start()
