"""scripts/build_site.py（Issue #12 新聞紙面モックアップ v6）のテスト。観点表。

ビルド（正常系）
  正常: 終了コード0で dist 相当の出力に index.html / stocks/ibm.html / style.css /
        assets/paper.webp と場面イラスト6点（scene-moat / scene-mill / scene-shoes /
        scene-rail / scene-candy / scene-market）が揃い、
        第一面の主要セクション（題字・判定ボックス・通過銘柄一覧・基準の台帳・原文引用・奥付）が全部ある
  境界: 2回ビルドすると生成物（HTML/CSS/画像）がバイト単位で一致する（同一日内での決定性。
        イラストのランダム選択は実行時 JS で、生成物自体は決定的）
  異常: ビルドスクリプトはネットワーク系モジュール（urllib / requests / socket）を
        import しない（オフラインで動く前提の静的確認）
内容の忠実さ（data/*.csv が正本）
  正常: 基準の台帳表の行数 = data/criteria.csv の行数で、全基準の ID・和名・英名が出る
  正常: 引用は基準ごとに代表（featured=1。足りなければ年順で補う）の最大2件が選ばれ、原文（unescape 後）が一字一句そのまま載り、
        年と source_url（Berkshire Hathaway Letter の出典リンク）も一致する
銘柄の見せ方（追加仕様 2026-12-04）
  正常: 一覧（Table 2）に出るのは data/forward_returns.csv の win_10y = "win" の銘柄だけ。
        行数 = win 件数で、不通過のティッカー（IBM 等）は一覧表に出ない
  正常: 一覧の各ティッカーに <dialog> のモーダルが対応し、判定根拠（win_10y・10年超過成績）、
        取得時指標、手紙の引用（C18・C07 の原文）がその場で読める
判定の正直さ
  正常: 判定ボックスに 5年「通らない」・10年「通る」・全体「混在」が揃って載り、
        有意性を主張しない文言と未判定率の注記がある
  異常: 都合のよい側（「通る」）だけが単独で載る形になっていない（「通らない」が同じ節内にある）
規律（生成 HTML/CSS の機械チェック）
  異常: 絵文字（絵文字レンジの文字）が HTML/CSS に無い
  異常: 禁止コピー（買うべき / 狙い目 / おすすめ / お勧め / 買い時 / 今が買い / buy now 等）が無い
  異常: 色はテーマの2色（--paper #FFBE9D / --ink #111111）だけ。16進数色・rgb()/hsl() は
        テーマ定義ブロックの外に出ず、色名（red / white 等）も使わない。HTML 側にも色指定は無い
  異常: 表は属性なしの素の <table> だけ。外部リソース読み込み（http(s) の link/img/script、
        CSS の @import / 外部 url()）は無い。引用の出典などの <a> 内容リンクは読み込みと区別する
  異常: インライン <script> は第一面に1つだけ（場面イラストのランダム選択とモーダルの開閉のみ・
        外部読み込みなし）。詳細ページのインライン JS は無い。両ページが読む外部ファイルは
        counter.js と clearance.js だけ（どちらも同一オリジンの静的ファイル）
訪問カウンタとバージョン（Issue #24）
  正常: 両ページの最下部（colophon より下）に左=カウンタ（初期 hidden）・右=vYYYY-MM-DD の1行がある。
        --build-date で日付を差し替えられ、省略時は JST の日付形式
  異常: counter.js のカウンタ ID・API URL が正しく、取得失敗は握りつぶす。ID は docs/site.md と一致
  異常: 外部ネットワーク読み込みは counter.js の API 1か所だけ。HTML に色指定・絵文字は無い
最下部の並びと双子のマージン（Issue #29 フォローアップ）
  正常: colophon（奥付）は両ページとも main の外（シートの直接の子）で、main の後・
        カウンタ行（.site-foot）の前にちょうど1つある。短いページでフッタブロックが
        シートの底に付く並びの前提を、生成 HTML の順序で担保する
  正常: 双子（.guidance-clear）の負の左右マージンはシートの左右パディングに追随する
        （通常幅 -22px / モバイル（620px以下） -12px）。モバイル側の規則は基本規則より
        後ろにあり、カスケードで勝つ位置にある
重量予算
  境界: 紙テクスチャ paper.webp は 32KB（32*1024）以下。2048px の目印なし
        ノイズタイルで、鏡像対称も濃い斑点も無く、繰り返しが知覚できない
        （寸法・平均色・端の連続性・鏡像非対称・グレーのレンジを別テストで担保）
  境界: 場面イラストは6点とも 520x347 で、各 64KB（64*1024）以下。読み込みごとに表示されるのは1点だけ
  境界: 場面イラストは外周 4px の平均が 254 以上（地が白）、全画素の RGB の差が 2 以下
  異常: 画像のテストは Pillow / numpy が無ければ skip せず失敗する
  境界: dist 総量は TOTAL_BUDGET 以下として記録・検証する。コピーされた画像は
        site/assets/ の原物とバイト一致する
レーダーチャート
  正常: 詳細ページに inline SVG の六角形（radar-shape の頂点6つ・グリッド4環）があり、
        6軸ラベル（測れる4軸 ROE / Debt / Equity / Earnings Stability / PER と、仮の2軸
        PBR (provisional) / Years Observed (provisional)）が全部出る。仮の軸の説明文もある
常時表示の案内
  正常: 全ページに class="guidance-bar" の帯と免責文言そのものがあり、
        CSS で .guidance-bar が position: fixed（画面下部に常時表示）になっている
v6 の到達性・表記（レビュー指摘対応）
  正常: JS 無効時もモーダルの内容に届く: <noscript> 内の <style> が <dialog> を
        面内表示に切り替え（閉じるボタンは隠す・高さとあふれの制限も外す）、
        内容自体は複製しない。通過銘柄すべての <dialog> が常在し、
        各々に判定根拠（win_10y・10年超過成績）と引用が入っている
  異常: 判定ボックスの全体ラベル文に「混在（混在）」のような重複表記が無い
  異常: 両ページに非 ISO の完全な日付表記（英語月名・カンマ無しの略称月名・
        小文字の月名・スラッシュ・和暦風・ゼロ埋め無し）が1件も無い
        （ISO 窓の存在確認だけでなく走査で担保する）
  異常: 詳細ページの指標表に CSV の英語トークン（medium / xbrl 等）が
        セル値として出ず、日本語の表示ラベル（中／XBRLデータ）で出る
  異常: holdings.csv に現れる信頼度・手法のトークンはすべて生成側の対応表に
        あり、未知のトークンは英語のまま出ず日本語フォールバックになる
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
    "本紙は情報提供・教育目的の研究紙であり、投資助言ではありません。"
    "個別銘柄の売買を勧めるものではありません。掲載する指標は過去の買付時点の歴史的データです。"
)

PAPER_BUDGET = 32 * 1024  # Issue #35 で改訂: 2048px の目印なしタイルは 30,304 bytes（旧 768px 鏡像タイル 7,550 bytes）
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
TOTAL_BUDGET = 374 * 1024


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
def detail_html(built):
    return (built / "stocks" / "ibm.html").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def css(built):
    return (built / "style.css").read_text(encoding="utf-8")


def table_segment(page, caption_head):
    """caption に caption_head を含む <table>…</table> の断片をすべて返す。

    v11（Issue #37）で Table 1・Table 2 は前半／後半の2表に分かれるため、
    論理的な1表として扱えるよう、該当する表すべての連結を返す。"""
    segs = re.findall(
        r"<table><caption>[^<]*" + re.escape(caption_head) + r".*?</table>",
        page, flags=re.S,
    )
    assert segs, caption_head
    return "".join(segs)


def tbody_row_count(segment):
    bodies = re.findall(r"<tbody>(.*?)</tbody>", segment, flags=re.S)
    assert bodies
    return sum(b.count("<tr>") for b in bodies)


# ---------- ビルド ----------
def test_build_outputs_exist(built):
    for rel in ("index.html", "stocks/ibm.html", "style.css", "assets/paper.webp",
                *[f"assets/{n}" for n in SCENES]):
        p = built / rel
        assert p.is_file() and p.stat().st_size > 0, rel
    assert not (built / "assets" / "cartoon.webp").exists()  # 人物の風刺画は v2 で廃止


def test_build_index_key_sections(index_html):
    for marker in ("The Omaha Iwaku", "オマハ曰く", 'class="verdict"', "The Criteria Ledger",
                   "From the Letters Themselves", "Stocks That Passed",
                   'class="colophon"', "The Simulation Verdict"):
        assert marker in index_html, marker


def test_build_detail_key_sections(detail_html):
    for marker in ("IBM", "The Six-Axis Radar", "Figures at Acquisition",
                   "Net Income History", "The Related Criteria"):
        assert marker in detail_html, marker


def test_build_is_deterministic(built, tmp_path):
    out2 = tmp_path / "dist2"
    r = build(out2)
    assert r.returncode == 0, r.stderr
    for rel in ("index.html", "stocks/ibm.html", "style.css", "assets/paper.webp",
                *[f"assets/{n}" for n in SCENES]):
        assert (built / rel).read_bytes() == (out2 / rel).read_bytes(), rel


def test_build_script_uses_no_network():
    src = SCRIPT.read_text(encoding="utf-8")
    for mod in ("urllib", "requests", "socket", "http.client"):
        assert f"import {mod}" not in src and f"from {mod}" not in src, mod


# ---------- 内容の忠実さ ----------
def test_criteria_table_matches_csv(index_html):
    criteria = read_csv("criteria.csv")
    seg = table_segment(index_html, "Table 1")
    assert tbody_row_count(seg) == len(criteria)
    plain = html_mod.unescape(seg)  # 英名の ' などは HTML エスケープされて出るため戻して比べる
    for c in criteria:
        assert f"<td>{c['id']}</td>" in seg, c["id"]
        assert c["name_ja"] in plain and c["name_en"] in plain, c["id"]


def picked_quotes():
    """生成側の規則（基準ごとに featured 優先の最大2件を年順）で選ばれる引用を CSV から再現する。"""
    quotes = read_csv("quotes.csv")
    by = {}
    for q in quotes:
        by.setdefault(q["criterion_id"], []).append(q)
    picked = []
    for cid in sorted(by, key=lambda c: [r["id"] for r in read_csv("criteria.csv")].index(c)):
        two = sorted(sorted(by[cid], key=lambda q: int(q["year"])),
                     key=lambda q: q["featured"] != "1")[:2]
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


def passing_tickers():
    """一覧に出る銘柄 = forward_returns.csv で win_10y が "win" のティッカー。"""
    return {r["ticker"] for r in read_csv("forward_returns.csv") if r["win_10y"] == "win"}


def test_passing_table_lists_only_passing_stocks(index_html):
    holdings = read_csv("holdings.csv")
    passing = passing_tickers()
    assert passing  # 前提: 通過銘柄が存在する
    seg = table_segment(index_html, "Table 2")
    assert tbody_row_count(seg) == len(passing)
    for h in holdings:
        if h["ticker"] in passing:
            assert f'data-dialog="stock-us-{h["ticker"].lower()}"' in seg, h["ticker"]
        else:
            assert f'>{h["ticker"]}<' not in seg, h["ticker"]


def test_stock_modals_carry_the_record(index_html):
    fwd = {r["ticker"]: r for r in read_csv("forward_returns.csv")}
    found = dict(re.findall(
        r'<dialog[^>]*id="stock-us-([a-z]+)"[^>]*>(.*?)</dialog>', index_html, flags=re.S))
    assert set(found) == {t.lower() for t in passing_tickers()}
    plain = html_mod.unescape(index_html)
    for ticker in passing_tickers():
        d = html_mod.unescape(found[ticker.lower()])
        assert f"{ticker} —" in d  # 見出しにティッカーと銘柄名
        assert "記録上の判定" in d and "「通る」" in d  # 判定根拠が読者向けの言葉で明示されている
        assert "<blockquote>" in d  # 手紙の引用がモーダル内で読める
        assert "data-close" in index_html  # 閉じる導線がある
        # 取得時の数値根拠（ROE）と10年超過成績がモーダル内に出ている
        # v5: %表示も桁区切り付き・小数1桁に統一したため、期待値も同規則で作る
        excess = float(fwd[ticker]["excess_10y"]) * 100
        assert f"{excess:+,.1f}%" in d, ticker
        assert f"{excess:+,.1f}%" in plain, ticker


def test_quote_groups_are_folded_by_category(index_html):
    # Issue #44: 原文欄は基準ごとの <details>（初期状態は閉じる）で、区分ごとに見出しが立つ
    criteria = read_csv("criteria.csv")
    assert index_html.count('<details class="quote-group">') == len(criteria)
    assert "<details open" not in index_html
    sel = index_html.index('<h3 class="quote-category">銘柄選び</h3>')
    stance = index_html.index('<h3 class="quote-category">経営・投資姿勢</h3>')
    for c in criteria:
        pos = index_html.index(f'<summary>{c["id"]} — ')
        assert (sel < pos < stance) if c["category"] == "selection" else pos > stance, c["id"]
    assert f"台帳には現在{len(criteria)}の基準が載る" in index_html
    assert "a formidable barrier" in index_html


# ---------- 判定の正直さ ----------
@pytest.fixture(scope="module")
def verdict_section(index_html):
    m = re.search(r'<section class="verdict".*?</section>', index_html, flags=re.S)
    assert m
    return m.group(0)


def test_verdict_shows_all_three_labels(verdict_section):
    assert "5 years" in verdict_section and "通らない" in verdict_section
    assert "10 years" in verdict_section and "通る" in verdict_section
    assert "Overall" in verdict_section and "混在" in verdict_section


def test_verdict_rows_match_csv(verdict_section):
    rows = {r["item"]: r for r in read_csv("prereg_simulation_verdict.csv")
            if r["scope"] == "included"}
    assert rows["window5"]["state"] == "通らない"
    assert rows["window10"]["state"] == "通る"
    assert rows["overall"]["label"] == "混在"
    # 生成側も CSV の state/label をそのまま使っていること
    assert f'<td class="verdict-word">{rows["window5"]["state"]}</td>' in verdict_section
    assert f'<td class="verdict-word">{rows["window10"]["state"]}</td>' in verdict_section


def test_verdict_no_significance_claim(verdict_section):
    assert "有意性は主張しない" in verdict_section
    assert "p値は報告しない" in verdict_section
    assert "26.5%" in verdict_section


def test_verdict_favourable_side_not_alone(verdict_section):
    # 「通る」だけを掲げる形になっていないこと（同じ節内に不利側と全体ラベルがある）
    assert "通らない" in verdict_section and "混在" in verdict_section
    assert "都合のよい側だけを切り取ることはしない" in verdict_section


# ---------- 規律 ----------
EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u26FF\u2700-\u27BF\uFE0F\u203C\u2049\u3030\u303D\u3297\u3299]"
)


@pytest.mark.parametrize("which", ["index", "detail", "css"])
def test_no_emoji(which, index_html, detail_html, css):
    text = {"index": index_html, "detail": detail_html, "css": css}[which]
    assert EMOJI_RE.findall(text) == []


FORBIDDEN = ["買うべき", "狙い目", "おすすめ", "お勧め", "買い時", "今が買い",
             "今すぐ買", "buy now", "Buy Now", "BUY NOW", "儲かる", "必勝"]


@pytest.mark.parametrize("phrase", FORBIDDEN)
def test_forbidden_copy_absent(phrase, index_html, detail_html, css):
    assert phrase not in index_html
    assert phrase not in detail_html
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
    named = re.findall(
        r":\s*(red|blue|green|white|black|gray|grey|pink|yellow|orange|purple|brown|transparent)\b",
        css,
    )
    assert named == []


def test_html_has_no_color_values(index_html, detail_html):
    for page in (index_html, detail_html):
        assert not re.search(r"#[0-9A-Fa-f]{6}\b", page)
        assert not re.search(r"\b(?:rgb|rgba|hsl|hsla)\s*\(", page)


def test_tables_are_plain(index_html, detail_html):
    for page in (index_html, detail_html):
        tags = re.findall(r"<table[^>]*>", page)
        assert tags and all(t == "<table>" for t in tags), tags


def test_no_external_resource_loads(index_html, detail_html, css):
    # 読み込み（link/img/script の src・href と CSS の url()/@import）は相対パスのみ。
    # <a href> の内容リンク（引用の出典など）は読み込みではないので対象外にする。
    for page in (index_html, detail_html):
        loads = re.findall(r"<(?:link|img|script)\b[^>]*(?:src|href)=\"([^\"]+)\"", page)
        assert loads, "前提: ローカル読み込みが存在する"
        assert all(not u.startswith(("http://", "https://", "//")) for u in loads), loads
    assert "@import" not in css
    for u in re.findall(r"url\(\"([^\"]+)\"\)", css):
        assert not u.startswith(("http://", "https://", "//")), u
    assert "fonts.googleapis" not in css and "fonts.gstatic" not in css


def test_anchor_links_are_content_links(index_html):
    # 引用の出典リンクは berkshirehathaway.com への内容リンクとして存在する
    anchors = re.findall(r'<a href="(https?://[^"]+)"', index_html)
    assert anchors and all("berkshirehathaway.com" in u for u in anchors), anchors[:3]


def test_script_is_minimal_and_local(index_html, detail_html):
    # インライン JS は第一面の1ブロックだけ: 場面イラストのランダム選択とモーダル開閉のみ。
    # 外部ファイルは両ページとも counter.js（訪問カウンタ）と
    # clearance.js（最下部の余白の厳密化、Issue #32）だけ。
    assert len(re.findall(r"<script>", index_html)) == 1
    assert "<script>" not in detail_html
    assert re.findall(r'<script src="([^"]+)">', index_html) == ["counter.js", "clearance.js"]
    assert re.findall(r'<script src="([^"]+)">', detail_html) == ["../counter.js", "../clearance.js"]
    script = re.search(r"<script>(.*?)</script>", index_html, flags=re.S).group(1)
    assert "SCENES" in script and "showModal" in script
    assert "http" not in script  # 外部読み込みなし
    # ランダム選択の対象は場面イラスト3点すべて
    for name in SCENES:
        assert f"assets/{name}" in script, name


# ---------- 重量予算 ----------
def test_paper_tile_budget(built):
    size = (built / "assets" / "paper.webp").stat().st_size
    assert size <= PAPER_BUDGET, size


def test_paper_tile_has_no_perceivable_repeat(built):
    # Issue #35: 旧タイル（768px・鏡像タイリング）は鏡像の対称模様そのものが
    # 周期として知覚できた。新タイルは 2048px のトーラス上ノイズで、
    # 継ぎ目・鏡像対称・目印になる特徴のいずれも持たないことを固定する。
    from PIL import Image as PIL
    from PIL import ImageChops
    im = PIL.open(built / "assets" / "paper.webp").convert("RGB")
    assert im.size == (2048, 2048), im.size
    # 平均色は旧テクスチャの実測平均（≒ #FEBE9E、--paper と1階調差以内）。
    thumb = im.resize((32, 32))
    px = list(thumb.getdata())
    mean = tuple(sum(p[c] for p in px) / len(px) for c in range(3))
    for got, want in zip(mean, (254.493, 190.465, 157.644)):
        assert abs(got - want) <= 1.0, mean
    gray = im.convert("L")
    # 目印になる特徴が無い: グレーの全レンジが狭い（旧タイルは 77..213）。
    lo, hi = gray.getextrema()
    assert hi - lo <= 16, (lo, hi)
    # 継ぎ目が無い: 左右端・上下端の平均差の絶対値が小さい（実測 0.68／0.75。
    # 内部の隣接画素差 0.105 よりは大きいが、1階調未満で知覚されない）。
    def _mean_diff(a, b):
        px = list(ImageChops.difference(a, b).getdata())
        return sum(sum(p) for p in px) / (len(px) * 3)
    w, h = im.size
    assert _mean_diff(im.crop((0, 0, 1, h)), im.crop((w - 1, 0, w, h))) <= 2.0
    assert _mean_diff(im.crop((0, 0, w, 1)), im.crop((0, h - 1, w, h))) <= 2.0
    # 鏡像対称を持たない: 左右反転した自分との平均差が十分大きい
    # （旧タイルの実測は 0.59。新タイルは 1.26）。全面の平均は BOX 縮小の
    # ブロック平均の平均として取る（面積平均なので全体平均と一致する）。
    diff = ImageChops.difference(
        gray, gray.transpose(PIL.Transpose.FLIP_LEFT_RIGHT))
    blocks = list(diff.resize((64, 64), PIL.Resampling.BOX).getdata())
    assert sum(blocks) / len(blocks) >= 1.0


def test_paper_background_size_matches_tile(built, css):
    # Issue #35 フォローアップ: CSS の background-size はタイルの実寸と一致
    # させる。CSS 側だけ旧値（768px 等）へ巻き戻ると 2048px タイルが縮小
    # 表示されて質感の尺度が変わってしまうため、対応を固定する。
    from PIL import Image as PIL
    im = PIL.open(built / "assets" / "paper.webp")
    m = re.search(
        r'background-image:\s*url\("assets/paper\.webp"\);'
        r"\s*background-repeat:\s*repeat;"
        r"\s*background-size:\s*(\d+)px\s+(\d+)px;",
        css)
    assert m, "paper.webp の background-size 指定が無い"
    assert (int(m.group(1)), int(m.group(2))) == im.size, (m.groups(), im.size)


def test_scenes_share_one_pixel_size(built):
    # Issue #41: 絵ごとの寸法と線の細かさの不揃いを無くす。6点とも同じ画素
    # 寸法（表示幅の上限 520px と等倍の 3:2）にする。
    from PIL import Image as PIL
    sizes = {n: PIL.open(built / "assets" / n).size for n in SCENES}
    assert set(sizes.values()) == {(520, 347)}, sizes


def scene_pixels(path):
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"), dtype=float)


@pytest.mark.parametrize("name", SCENES)
def test_scene_ground_is_white(built, name):
    # 四隅の4点だけでなく外周全体を見る（灰色の地は multiply で矩形が浮く）。
    import numpy as np
    a = scene_pixels(built / "assets" / name)
    edge = np.ones(a.shape[:2], dtype=bool)
    edge[4:-4, 4:-4] = False
    assert a[edge].mean() >= 254, (name, a[edge].mean())


@pytest.mark.parametrize("name", SCENES)
def test_scene_is_achromatic(built, name):
    a = scene_pixels(built / "assets" / name)
    spread = (a.max(axis=2) - a.min(axis=2)).max()
    assert spread <= 2, (name, spread)


@pytest.mark.parametrize("name", SCENES)
def test_scene_budget(built, name):
    size = (built / "assets" / name).stat().st_size
    assert size <= SCENE_BUDGET, (name, size)


def test_total_dist_size_budget(built):
    total = sum(p.stat().st_size for p in built.rglob("*") if p.is_file())
    assert 0 < total <= TOTAL_BUDGET, total


def test_assets_copied_verbatim(built):
    for name in ("paper.webp", *SCENES):
        assert (built / "assets" / name).read_bytes() == \
            (ROOT / "site" / "assets" / name).read_bytes(), name
    assert (built / "style.css").read_bytes() == (ROOT / "site" / "style.css").read_bytes()


# ---------- レーダーチャート ----------
def test_radar_svg_hexagon_with_six_axes(detail_html):
    svg = re.search(r"<svg\b.*?</svg>", detail_html, flags=re.S)
    assert svg, "inline SVG が無い"
    svg = svg.group(0)
    shape = re.search(r'<polygon class="radar-shape" points="([^"]+)"', svg)
    assert shape and len(shape.group(1).split()) == 6  # 六角形の頂点6つ
    assert svg.count('class="radar-grid"') == 4  # グリッド4環
    for label in ("ROE", "Debt / Equity", "Earnings Stability", "PER",
                  "PBR (provisional)", "Years Observed (provisional)"):
        assert f">{label}</text>" in svg, label
    # 仮の2軸であることの説明がページ側にもある
    assert "仮の2軸" in detail_html


# ---------- 常時表示の案内 ----------
@pytest.mark.parametrize("which", ["index", "detail"])
def test_guidance_bar_present_on_every_page(which, index_html, detail_html):
    page = {"index": index_html, "detail": detail_html}[which]
    assert '<div class="guidance-bar" role="note">' in page
    assert GUIDANCE in html_mod.unescape(page)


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


def test_body_copy_is_japanese_titles_stay_english(index_html, detail_html):
    # 本文（リード・モーダル本文・詳細の説明）は日本語、題・見出しは英語のまま
    assert "手紙が実際に述べたこと" in index_html
    assert "記録上の判定" in index_html  # モーダル本文
    assert "バークシャーが買った時点で記録された数値の銘柄ファイル" in detail_html
    assert "Nothing is admitted as a criterion" not in index_html
    assert "The judgement on record" not in index_html
    for marker in ("The Omaha Iwaku", "Stocks That Passed", "The Criteria Ledger"):
        assert marker in index_html, marker


def test_scene_display_width_is_about_half_of_v2(css):
    m = re.search(r"\.scene img\s*\{(?P<body>[^}]*)\}", css)
    assert m and "min(520px, 100%)" in m.group("body")


def test_scene_img_has_no_initial_src(index_html):
    # D1: 初期 HTML の場面 <img> は src を持たず、JS が選んだ1点だけが読み込まれる。
    # JS 無効時は <noscript> の1点目（堀の城）が出る。
    tag = re.search(r'<img id="scene-img"[^>]*>', index_html)
    assert tag and "src=" not in tag.group(0)
    assert "<noscript><img src=\"assets/scene-moat.webp\"" in index_html


# ---------- v4（紙色・モバイル改行・市場の扱い） ----------
def test_v4_paper_is_pinker_than_v3(css):
    # v4 の紙色は v3 #FFD1B6 と v2 #FF9E7D の中間域で、ピンク寄り（G/B が下がる）
    paper = re.search(r"--paper:\s*#([0-9A-F]{2})([0-9A-F]{2})([0-9A-F]{2})", css)
    r, g, b = (int(x, 16) for x in paper.groups())
    assert (r, g, b) == (0xFF, 0xBE, 0x9D)
    assert 0x7D < b < 0xB6 and 0x9E < g < 0xD1  # v2 と v3 の間にある


def test_v4_mobile_header_rules(css):
    # モバイルでは題字が流動サイズで1行に収まり、帯の要素は語の途中で割れず、
    # スローガンは独立行になる
    mobile = re.search(r"@media \(max-width: 620px\) \{(?P<body>.*?)\n\}", css, flags=re.S)
    assert mobile, "モバイル用メディアクエリが無い"
    body = mobile.group("body")
    assert ".masthead h1" in body and "8.4vw" in body and "white-space: nowrap" in body
    assert ".date-strip .slogan" in body and "flex-basis: 100%" in body
    assert ".top-strip" in body and "flex-wrap: wrap" in body
    # 帯の要素そのものにも nowrap が効いている（基本ルール側）
    assert ".top-strip span, .date-strip span { white-space: nowrap; }" in css
    # リード見出しは均等割り
    assert "text-wrap: balance" in css


def test_v4_market_follows_data_not_hardcoded_country(index_html):
    # 市場は固定しない（基本は日本）: repo に日本株データが無い現状では、
    # 基本は日本市場を対象とし、現在は米国市場の記録を掲載している旨を
    # 読者向けの言葉で明記し、通貨はデータ側の記述に従う
    assert not (ROOT / "data" / "holdings_jp.csv").exists()  # 前提: 日本株データは未投入
    assert "基本として日本市場" in index_html
    assert "米国市場の記録" in index_html
    assert "Stocks That Passed — United States" in index_html
    seg = table_segment(index_html, "Table 2")
    assert "Entry Price (USD)" in seg  # 通貨表記はデータセット（米国）の記述から出る
    assert "market: United States" in seg


# ---------- v5（日付・数値の整列／イラストの紙への合成／モバイル改行の細部） ----------
def test_v5_masthead_date_is_iso(tmp_path):
    # 日付はサイト全体で ISO 形式 YYYY-MM-DD の1形式だけ: 題字下の日付帯も
    # 英語の月名表記（"Friday, 4 December 2026" 型）ではなく ISO で出す。
    # 日付は固定して渡す（0時をまたいでも落ちない）。版表記と同じ日になる
    out = tmp_path / "d"
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out), "--build-date", "2031-02-03"],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, r.stderr
    for rel in ("index.html", "stocks/ibm.html"):
        page = (out / rel).read_text(encoding="utf-8")
        assert "2031-02-03 (Monday)" in page and "v2031-02-03" in page, rel
        assert not re.search(
            r"\b(?:January|February|March|April|May|June|July|August|"
            r"September|October|November|December) \d{4}\b", page)


def test_v5_all_full_dates_are_iso(index_html, detail_html):
    # 表・モーダル・詳細の完全な日付はすべて YYYY-MM-DD 形で出る
    seg = table_segment(index_html, "Table 2")
    seg = re.sub(r'</?span[^>]*>', "", seg)  # 日付の nowrap の包みを外す
    for window in re.findall(r"\d{4}-\d{2}-\d{2} – \d{4}-\d{2}-\d{2}", seg):
        assert window  # 買付期間が ISO 範囲で揃っている前提の確認
    assert re.search(r"\d{4}-\d{2}-\d{2} – \d{4}-\d{2}-\d{2}", seg)
    modal = re.search(r'<dialog[^>]*id="stock-us-ma".*?</dialog>', index_html, flags=re.S)
    assert modal and re.search(r"10-year record closes</td><td class=\"num\">\d{4}-\d{2}-\d{2}</td>",
                                modal.group(0))
    assert re.search(r"Reference fiscal year-end</td><td class=\"num\">\d{4}-\d{2}-\d{2}</td>",
                     detail_html)
    # 強化（v6）: ISO 窓が「ある」ことだけでなく、両ページを走査して
    # 非 ISO の完全な日付表記が1件も無いことを確認する。手紙の引用年
    # （「1993年」だけの年次）や出典 URL は完全な日付ではないので対象外。
    months = (r"(?:January|February|March|April|May|June|July|August|"
              r"September|October|November|December)")
    months_abbr = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
    # 照合は大文字小文字を区別しない（december 4, 2026 のような小文字月名も拾う）。
    # 略称・小文字形まで広げても、手紙の引用・URL・英語見出し
    # （The Simulation Verdict 等）に誤検出が無いことは走査で確認済み。
    non_iso_patterns = [
        months + r"\s+\d{1,2},?\s+\d{4}\b",       # December 4, 2026 / December 4 2026 型（カンマ任意）
        r"\b\d{1,2}\s+" + months + r"\s+\d{4}\b",  # 4 December 2026 型
        r"\b" + months_abbr + r"\.?\s+\d{1,2},\s+\d{4}\b",   # Dec. 4, 2026 型
        r"\b" + months_abbr + r"\.?\s+\d{1,2}\s+\d{4}\b",    # Dec 4 2026 型（カンマ無し）
        r"\b\d{1,2}\s+" + months_abbr + r"\.?\s+\d{4}\b",    # 4 Dec 2026 型（カンマ無し）
        r"\b\d{4}/\d{1,2}/\d{1,2}\b",              # 2026/12/4 型
        r"\b\d{1,2}/\d{1,2}/\d{4}\b",              # 12/4/2026 型
        r"\d{4}年\d{1,2}月\d{1,2}日",              # 2026年12月4日 型
        r"\b\d{4}\.\d{1,2}\.\d{1,2}\b",            # 2026.12.4 型
        r"\b\d{4}-\d{1}-\d{1,2}\b",               # ゼロ埋め無し 2026-1-04 型
        r"\b\d{4}-\d{2}-\d{1}\b",                 # ゼロ埋め無し 2026-12-4 型
    ]
    # 正例コントロール: 拾うべき形は実際にどれかのパターンに掛かること
    # （パターンの書き間違いで走査が空振りになるのを防ぐ）
    for sample in ("December 4, 2026", "December 4 2026", "4 December 2026",
                   "Dec 4 2026", "4 Dec 2026", "december 4, 2026"):
        assert any(re.search(p, sample, flags=re.IGNORECASE)
                   for p in non_iso_patterns), sample
    for page_name, page in (("index", index_html), ("detail", detail_html)):
        for pat in non_iso_patterns:
            m = re.search(pat, page, flags=re.IGNORECASE)
            assert m is None, (page_name, pat, m.group(0) if m else "")


def test_v5_numeric_alignment_rules(index_html, detail_html, css):
    # 等幅数字は body と表の両方に掛かり、数値列は class="num"（右寄せ）で揃う
    assert css.count("font-variant-numeric: tabular-nums") >= 2
    assert re.search(r"td\.num, th\.num \{ text-align: right", css)
    seg = table_segment(index_html, "Table 2")
    assert '<th class="num">Acquisition Window</th>' in seg
    assert '<td class="num">' in seg
    # 判定ボックスの件数も右寄せの数値列になっている
    verdict = re.search(r'<section class="verdict".*?</section>', index_html, flags=re.S).group(0)
    assert '<td class="num">11</td>' in verdict and '<td class="num">7</td>' in verdict
    # 小数桁の統一: モーダルの PER は価格・比率と同じ小数2桁で出る（v4 は1桁だった）
    modal = re.search(r'<dialog[^>]*id="stock-us-ma".*?</dialog>', index_html, flags=re.S).group(0)
    assert re.search(r"PER at acquisition</td><td class=\"num\">\d+\.\d{2}</td>", modal)
    assert re.search(r"Entry price \(recorded\)</td><td class=\"num\">[\d,]+\.\d{2} USD</td>", modal)
    # %表示は小数1桁で統一（超過成績・中央値）
    assert re.search(r"\+\d[\d,]*\.\d%", seg)
    assert re.search(r"ROE</td><td class=\"num\">\d+\.\d%</td>", detail_html)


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
        im = PIL.open(built / "assets" / name).convert("RGB")
        w, h = im.size
        for xy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
            assert im.getpixel(xy) == (255, 255, 255), (name, xy)
        r, g, b = im.getpixel((w // 2, h // 2))
        assert r == g == b  # インクはグレースケール（色味を持たない）
    scene = re.search(r"\.scene img\s*\{(?P<body>[^}]*)\}", css)
    assert scene and "mix-blend-mode: multiply" in scene.group("body")


def test_v5_mobile_line_break_fixes(index_html, css):
    # 判定語は語の途中で割らない
    word = re.search(r"\.verdict \.verdict-word\s*\{(?P<body>[^}]*)\}", css)
    assert word and "white-space: nowrap" in word.group("body")
    # 引用フッターの出典リンクは1単位（nbsp＋nowrap）で、"(original letter)"
    # だけが次行に落ちない
    assert "Source&nbsp;(original&nbsp;letter)" in index_html
    link = re.search(r"blockquote footer \.source-link\s*\{(?P<body>[^}]*)\}", css)
    assert link and "white-space: nowrap" in link.group("body")
    # 和文の禁則処理は厳格モードで、本文系の要素に明示されている
    assert "line-break: strict" in css
    assert ".standfirst" in css and ".cols p" in css


# ---------- v11（PC幅の複数ペイン、Issue #37） ----------
def test_v11_multi_pane_structure(index_html, css):
    # リードは風刺画と本文（byline＋.cols）が .lead-split の中で横並びの対象になる
    split = re.search(r'<div class="lead-split">(.*?)<p class="market-index">',
                      index_html, flags=re.S)
    assert split, "lead-split が無い"
    seg = split.group(1)
    assert 'class="scene"' in seg and 'class="lead-text"' in seg
    assert seg.index('class="scene"') < seg.index('class="lead-text"')
    # 行の多い表（基準台帳・通過銘柄）は前半／後半の2表に割れる。割れる表の
    # 数はデータ依存（基準の行数と、データファイルの揃った市場ごとの通過
    # 銘柄数）なので、固定値でなく台帳と市場データから期待値を組み立てる
    # （生成側の available_markets と pane_tables の「4行以上で割る」に対応。
    # 日本株データが入れば市場が増え、期待値も増える）
    n_criteria_panes = 1 if len(read_csv("criteria.csv")) > 3 else 0
    n_passing_panes = 0
    for holdings_name, forward_name in (
            ("holdings_jp.csv", "forward_returns_jp.csv"),
            ("holdings.csv", "forward_returns.csv")):
        if not all((ROOT / "data" / n).is_file()
                   for n in (holdings_name, forward_name)):
            continue
        fwd = {r["ticker"]: r for r in read_csv(forward_name)}
        n_passing = sum(1 for h in read_csv(holdings_name)
                        if fwd.get(h["ticker"], {}).get("win_10y") == "win")
        if n_passing > 3:
            n_passing_panes += 1
    expected_panes = n_criteria_panes + n_passing_panes
    assert expected_panes > 0  # 前提: 割れる表が少なくとも1つある
    assert len(re.findall(r'class="table-panes[ "]', index_html)) == expected_panes
    # 割れた表は種別クラスと colgroup を持ち（各半分に1つずつ）、PC幅では
    # 固定レイアウト＋共通列幅で両半分の列幅を一致させる（style.css の v11 注記）
    assert index_html.count('class="table-panes panes-criteria"') == n_criteria_panes
    assert index_html.count('class="table-panes panes-passing"') == n_passing_panes
    assert index_html.count("<colgroup>") == 2 * expected_panes
    # 基準台帳（Table 1）: 2表に割れ、両半分の行数の合計が台帳と一致し、
    # 後半のキャプションには「続き」の明示がある
    tables = re.findall(
        r"<table><caption>[^<]*Table 1.*?</table>", index_html, flags=re.S)
    assert len(tables) == 2, "Table 1"
    counts = [tbody_row_count(t) for t in tables]
    assert sum(counts) == len(read_csv("criteria.csv")) \
        and all(c > 0 for c in counts), counts
    assert "続き" in tables[1].split("</caption>")[0], "Table 1"
    # 通過銘柄表（Table 2）は市場ごとに1組ずつ出て、キャプションに市場名
    # （market: Japan / United States）が入る。米国ファイル前提の
    # passing_tickers() で一括りにせず、市場ごとにその市場の台帳から
    # 通過数を組み立てて照合する（上のペイン数の期待値と同じ方針）。
    # 4行以上の市場だけが2表に割れ、3行以下の市場は1表のままになる
    # （生成側 pane_tables の条件に対応）
    for holdings_name, forward_name, label_en in (
            ("holdings_jp.csv", "forward_returns_jp.csv", "Japan"),
            ("holdings.csv", "forward_returns.csv", "United States")):
        if not all((ROOT / "data" / n).is_file()
                   for n in (holdings_name, forward_name)):
            continue
        fwd = {r["ticker"]: r for r in read_csv(forward_name)}
        total = sum(1 for h in read_csv(holdings_name)
                    if fwd.get(h["ticker"], {}).get("win_10y") == "win")
        tables = re.findall(
            r"<table><caption>[^<]*Table 2[^<]*market: "
            + re.escape(label_en) + r"[^<]*</caption>.*?</table>",
            index_html, flags=re.S)
        if total > 3:
            assert len(tables) == 2, label_en
            counts = [tbody_row_count(t) for t in tables]
            assert sum(counts) == total and all(c > 0 for c in counts), \
                (label_en, counts)
            # 後半のキャプションには「続き」の明示がある
            assert "続き" in tables[1].split("</caption>")[0], label_en
        else:
            assert len(tables) == 1, label_en
            assert tbody_row_count(tables[0]) == total, label_en
    # PC幅でのみペイン化し、狭い幅では2表が1つの続いた表に見える（Issue #42）
    blocks = css.split("@media")
    wide = next(b for b in blocks if b.startswith(" (min-width: 901px)"))
    assert ".lead-split" in wide and "grid-template-columns: 5fr 6fr" in wide
    assert ".lead-split .cols { columns: 2; }" in wide
    assert ".table-panes" in wide and "grid-template-columns: 1fr 1fr" in wide
    assert ".table-panes table { table-layout: fixed; }" in wide
    # 引用欄は実測で節約にならなかったため2段のまま（docs/site.md の v11 節）
    assert ".quotes { columns: 3; }" not in wide
    narrow = next(b for b in blocks
                  if b.startswith(" (max-width: 900px)") and ".table-panes" in b)
    # PC幅では後半の見出しを潰さない
    assert "display: none" not in wide and "font-size: 0" not in wide


def media_block(css, query):
    """"@media <query> {" の中身（入れ子の規則まで）を返す。"""
    m = re.search(r"@media " + re.escape(query) + r" \{\n(.*?)\n\}", css, flags=re.S)
    assert m, query
    return m.group(1)


def col_widths(block, kind):
    return {int(n): v for n, v in re.findall(
        rf"\.panes-{kind} col:nth-child\((\d)\) \{{ width: ([\d.]+(?:px|%)); \}}",
        block)}


def test_v13_narrow_split_tables_read_as_one(css, index_html):
    # Issue #42: 画面の狭い幅では後半のキャプションと見出し行を高さ0に潰す。
    # display: none や visibility: collapse は読み上げから列見出しが消えるので使わない
    screen = media_block(css, "screen and (max-width: 900px)")
    folded = re.search(
        r"\.table-panes \.table-wrap \+ \.table-wrap caption,\s*"
        r"\.table-panes \.table-wrap \+ \.table-wrap thead th \{(.*?)\}",
        screen, flags=re.S)
    assert folded
    for decl in ("height: 0;", "border: 0;", "font-size: 0;", "line-height: 0;"):
        assert decl in folded.group(1), decl
    assert (".table-panes .table-wrap:first-child tbody tr:last-child td "
            "{ border-bottom: none; }") in screen
    rules = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for block in re.findall(r"[^{}]*\.table-panes[^{}]*\{[^{}]*\}", rules):
        assert "display: none" not in block and "visibility" not in block, block
    # 印刷は潰さない（潰す規則は screen 限定の1か所だけ）
    assert rules.count("font-size: 0;") == 1
    # 新しい行の長い名前はセル内で折り返し、買付期間は日付の途中で割らない
    assert (".panes-criteria td:nth-child(2), .panes-criteria td:nth-child(4),\n"
            ".panes-passing td:nth-child(2) { overflow-wrap: anywhere; }") in rules
    assert "td .date { white-space: nowrap; }" in rules
    assert re.search(r'<span class="date">\d{4}-\d\d-\d\d</span> – '
                     r'<span class="date">\d{4}-\d\d-\d\d</span>', index_html)


@pytest.mark.parametrize("query, criteria_cols, passing_cols", [
    ("(max-width: 900px)", {1, 3, 4, 5}, {1, 3, 4, 5}),
    ("(max-width: 359px)", {1, 3, 4, 5}, {1, 3, 4, 5}),
    ("(min-width: 901px) and (max-width: 1179px)", {1, 3}, set()),
    ("(min-width: 1180px)", set(), {3, 4}),
])
def test_v13_split_table_column_blocks(css, query, criteria_cols, passing_cols):
    block = media_block(css, query)
    for kind, expected in (("criteria", criteria_cols), ("passing", passing_cols)):
        widths = col_widths(block, kind)
        assert set(widths) == expected, (query, kind, widths)
        # 割合の合計は 100% 未満（px 列の分の余地を残す）
        assert sum(float(v[:-1]) for v in widths.values() if v.endswith("%")) < 100


def test_v13_split_tables_have_one_col_per_column(index_html):
    # <col> が列数より多いと、固定レイアウトで表の右に空きが出る（"<thead" を
    # "<th" と数えていた不具合）
    panes = re.findall(r'<div class="table-panes[^"]*">(.*?</table></div>)</div>',
                       index_html, flags=re.S)
    tables = [t for p in panes for t in re.findall(r"<table>.*?</table>", p, re.S)]
    assert tables and len(tables) == 2 * len(panes)
    for t in tables:
        n_th = len(re.findall(r"<th[ >]", t))
        first_row = re.search(r"<tbody><tr>(.*?)</tr>", t, re.S).group(1)
        assert t.count("<col>") == n_th == len(re.findall(r"<td[ >]", first_row)) == 5


def test_v13_text_column_takes_the_surplus(css):
    assert not re.search(r"\.panes-(criteria|passing) col:nth-child\(2\)", css)


def test_v13_year_range_fits_its_column(css):
    # 年の範囲（Issue #44 で折り返さない指定）は、360px 以上では px の列に収め、
    # それより狭い幅ではダッシュの後で折り返せるようにする
    assert col_widths(media_block(css, "(max-width: 900px)"), "criteria")[5] == "70px"
    assert (".panes-criteria td .nowrap { white-space: normal; }"
            in media_block(css, "(max-width: 359px)"))


def test_v13_column_blocks_override_in_cascade_order(css):
    # 後から書いた幅の規則が勝つので、基本 → 359px 以下の順であること
    order = [css.index("@media " + q + " {\n") for q in (
        "(max-width: 900px)",
        "(max-width: 359px)")]
    assert order == sorted(order), order


# ---------- v6（JS 無効時の到達性・重複表記・本文の日本語ラベル） ----------
def test_no_js_modal_content_is_reachable(index_html):
    # JS 無効時も通過銘柄モーダルの内容（判定根拠・数値・引用）に届くこと。
    # <dialog> の内容は HTML に常在するので、<noscript> 内の <style> が
    # ダイアログを面内表示に切り替える（内容の複製はしない）。
    blocks = re.findall(r"<noscript>(?P<body>.*?)</noscript>", index_html, flags=re.S)
    fallback = [b for b in blocks if ".stock-dialog" in b]
    assert fallback, "モーダル用の <noscript> フォールバックが無い"
    style = fallback[0]
    assert re.search(r"\.stock-dialog\s*\{[^}]*display:\s*block", style)
    assert re.search(r"\.stock-dialog\s*\{[^}]*position:\s*static", style)
    # モーダルとしての高さ・あふれ制限も外し、内容が面内で全文読めるようにする
    assert re.search(r"\.stock-dialog\s*\{[^}]*max-height:\s*none", style)
    assert re.search(r"\.stock-dialog\s*\{[^}]*overflow:\s*visible", style)
    # JS が無いと働かない閉じるボタンは隠す
    assert re.search(r"\.dialog-close\s*\{[^}]*display:\s*none", style)
    # フォールバックの案内文は本文なので日本語
    assert "JavaScript が無効なため" in style
    # 切り替え先のダイアログ本体（根拠・数値・引用）は常在している
    assert 'class="stock-dialog"' in index_html
    assert "記録上の判定" in index_html
    # 通過銘柄すべてのダイアログが常在し、各々に根拠が入っていること。
    # 期待する集合は一覧テストと同じく passing_tickers()（CSV 由来）から作る
    fwd = {r["ticker"]: r for r in read_csv("forward_returns.csv")}
    found = dict(re.findall(
        r'<dialog[^>]*id="stock-us-([a-z]+)"[^>]*>(.*?)</dialog>', index_html, flags=re.S))
    assert set(found) == {t.lower() for t in passing_tickers()}
    for ticker in passing_tickers():
        d = html_mod.unescape(found[ticker.lower()])
        assert f"{ticker} —" in d, ticker  # 見出し（ティッカーと銘柄名）
        assert "記録上の判定" in d, ticker  # 判定根拠（読者向けの言葉で）
        assert "<blockquote>" in d, ticker  # 手紙の引用
        excess = float(fwd[ticker]["excess_10y"]) * 100
        assert f"{excess:+,.1f}%" in d, ticker  # 10年超過成績


def test_verdict_overall_label_not_duplicated(index_html):
    # v6: overall には既に「混在」が入るため、本文で「混在（混在）」と重ねない
    assert "混在（混在）" not in index_html
    verdict = re.search(r'<section class="verdict".*?</section>', index_html, flags=re.S).group(0)
    assert "全体ラベルは「混在」である" in verdict


def test_detail_metric_labels_are_japanese(detail_html):
    # 詳細ページの本文は日本語: CSV の英語トークン（信頼度・手法）は
    # セル値としてそのまま出さず、表示ラベルに置き換える（IBM は medium / xbrl）
    assert "<td>medium</td>" not in detail_html
    assert "<td>xbrl</td>" not in detail_html
    assert "Data confidence</td><td>中</td>" in detail_html
    assert "Method</td><td>XBRLデータ</td>" in detail_html


def _build_site_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_site", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_detail_label_maps_cover_csv_tokens():
    # holdings.csv に実際に現れる信頼度・手法のトークンは、すべて生成側の
    # 対応表（CONFIDENCE_JA / METHOD_JA）でカバーされていること。将来 CSV に
    # 未対応のトークンが増えたら、ページに漏れる前にここで失敗させる。
    mod = _build_site_module()
    holdings = read_csv("holdings.csv")
    for value in sorted({h["confidence"] for h in holdings}):
        assert value in mod.CONFIDENCE_JA, value
    for value in sorted({h["method"] for h in holdings}):
        assert value in mod.METHOD_JA, value


def test_detail_unknown_token_uses_japanese_fallback():
    # 未知のトークンは英語のまま本文に出ず、固定の日本語フォールバックになる
    import datetime
    mod = _build_site_module()
    holding = dict(next(h for h in read_csv("holdings.csv") if h["ticker"] == "IBM"))
    holding["confidence"] = "unmapped-confidence-token"
    holding["method"] = "unmapped-method-token"
    page = mod.build_detail(holding, read_csv("criteria.csv"),
                            read_csv("quotes.csv"), datetime.date.today())
    assert "unmapped-confidence-token" not in page
    assert "unmapped-method-token" not in page
    assert f"Data confidence</td><td>{mod.UNKNOWN_LABEL_JA}</td>" in page
    assert f"Method</td><td>{mod.UNKNOWN_LABEL_JA}</td>" in page


def test_clickables_do_not_look_like_buttons(css):
    close = re.search(r"\.dialog-close\s*\{(?P<body>[^}]*)\}", css)
    assert close and "border: none" in close.group("body")
    assert "text-decoration: underline" in close.group("body")
    opener = re.search(r"\.stock-open\s*\{(?P<body>[^}]*)\}", css)
    assert opener and "border: none" in opener.group("body")
    assert "background: none" in opener.group("body")
    # フォーカス表示はボタンの箱ではなくオフセット付きアウトライン
    assert ":focus-visible" in css and "outline-offset" in css


# ---------- v7（市場の縦積み／本文の本番化／backdrop クリックで閉じる） ----------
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
    alts = " ".join(re.findall(r'\balt="([^"]*)"', body))
    return html_mod.unescape(re.sub(r"<[^>]+>", " ", body)) + " " + alts


@pytest.mark.parametrize("which", ["index", "detail"])
def test_no_mock_or_repo_paths_in_reader_text(which, index_html, detail_html):
    # 読者向け面に「モック／mockup」と、ファイルパス・リポジトリ都合の説明
    # （data/・docs/・.csv）が現れないこと（本番の新聞記事として読める文面）
    text = _reader_text({"index": index_html, "detail": detail_html}[which])
    assert "モック" not in text
    assert "mockup" not in text.lower()
    assert "data/" not in text
    assert "docs/" not in text
    assert ".csv" not in text


def test_market_sections_stacked_with_anchor_band(index_html):
    # データが存在する市場（現状は米国だけ）が、市場の見出し付きセクションとして
    # 描かれ、上部の索引帯からアンカーで辿れること
    assert 'id="market-us"' in index_html
    assert 'href="#market-us"' in index_html
    assert "Stocks That Passed — United States" in index_html
    # 索引帯はリードの下・判定ボックスの前にある
    assert index_html.index('href="#market-us"') < index_html.index('class="verdict"')
    assert index_html.index('class="verdict"') < index_html.index('id="market-us"')
    # セクション内に対象市場の表が入っている
    section = re.search(r'<section class="market-section" id="market-us">.*?</section>',
                        index_html, flags=re.S)
    assert section and "Entry Price (USD)" in section.group(0)


def test_dialog_ids_are_unique_per_market(index_html):
    # ダイアログ id と data-dialog は市場キーを含んで一意で、対応が取れていること
    dialog_ids = re.findall(r'<dialog[^>]*id="([^"]+)"', index_html)
    assert dialog_ids and len(dialog_ids) == len(set(dialog_ids))
    assert all(d.startswith("stock-us-") for d in dialog_ids)
    targets = re.findall(r'data-dialog="([^"]+)"', index_html)
    assert sorted(targets) == sorted(dialog_ids)


def test_two_markets_stack_jp_first_and_dialog_ids_do_not_collide(tmp_path):
    # v7 の中核: JP と US の両市場にデータがある場合、節は JP→US の順に縦積みされ、
    # 同一ティッカーが両市場にあってもダイアログ id が衝突しないこと。
    # available_markets() の順序は、両市場のファイルが揃った一時ディレクトリで担保する。
    import datetime
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_site_mod", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    for name in ("holdings_jp.csv", "forward_returns_jp.csv",
                 "holdings.csv", "forward_returns.csv"):
        (tmp_path / name).write_text("", encoding="utf-8")
    mod.DATA = str(tmp_path)
    assert [k for k, _m in mod.available_markets()] == ["JP", "US"]

    def holding():
        return {"ticker": "XXX", "name": "Example Co", "window_start": "2010-01-01",
                "window_end": "2010-03-31", "per": "10", "pbr": "1", "roe": "0.2",
                "debt_to_equity": "0.5", "ni_cv": "0.3", "loss_years": "0"}

    def forward():
        return {"ticker": "XXX", "win_10y": "win", "entry_price": "100",
                "ret_10y": "0.5", "bench_10y": "0.2", "excess_10y": "0.3",
                "exit_date_10y": "2020-03-31"}

    verdict = [
        {"item": "overall", "scope": "included", "state": "", "label": "混在",
         "n_valid": "6", "n_wins": "4", "median_excess": "0.1"},
        {"item": "window5", "scope": "included", "state": "通らない", "label": "",
         "n_valid": "11", "n_wins": "7", "median_excess": "0.029"},
        {"item": "window10", "scope": "included", "state": "通る", "label": "",
         "n_valid": "6", "n_wins": "4", "median_excess": "0.163"},
    ]
    datasets = [
        ("JP", mod.MARKETS["JP"], [holding()], [forward()]),
        ("US", mod.MARKETS["US"], [holding()], [forward()]),
    ]
    page = mod.build_index(read_csv("criteria.csv"), read_csv("quotes.csv"),
                           datasets, verdict, datetime.date(2026, 12, 5))
    assert page.index('id="market-jp"') < page.index('id="market-us"')
    assert 'id="stock-jp-xxx"' in page and 'id="stock-us-xxx"' in page
    assert 'data-dialog="stock-jp-xxx"' in page and 'data-dialog="stock-us-xxx"' in page
    dialog_ids = re.findall(r'<dialog[^>]*id="([^"]+)"', page)
    assert len(dialog_ids) == len(set(dialog_ids))


def test_dialog_backdrop_click_closes(index_html):
    # <dialog> の枠外（backdrop）クリックで閉じる処理がスクリプトに入っていること:
    # pointerdown の開始点と click 点の両方が矩形外のときだけ close する
    # （内側でドラッグを始めて外で離した場合は閉じない）
    script = re.search(r"<script>(.*?)</script>", index_html, flags=re.S).group(1)
    assert "getBoundingClientRect" in script
    assert 'addEventListener("pointerdown"' in script
    assert 'addEventListener("click"' in script
    assert "downOutside" in script
    assert "dlg.close()" in script
    # 肝心の結合条件そのもの: 開始点（downOutside）と click 点の両方が矩形外の
    # ときだけ閉じる。この条件が外れると（ドラッグ誤閉防止が消えると）落ちる
    assert "downOutside && isOutside(e)" in script


# ---------- 訪問カウンタとバージョン（Issue #24） ----------
COUNTER_ID = "omaha-iwaku-c61dd68b"
COUNTER_URL = (
    "https://api.nostalgic.llll-ll.com/visit?action=increment"
    f"&id={COUNTER_ID}&format=text"
)


@pytest.mark.parametrize("which", ["index", "detail"])
def test_footer_has_counter_and_version(which, index_html, detail_html):
    page = {"index": index_html, "detail": detail_html}[which]
    m = re.search(
        r'<div class="site-foot">\s*'
        r'<span id="visit-counter" hidden><span id="visit-count"></span> views</span>\s*'
        r'<span class="build-version">(v\d{4}-\d{2}-\d{2})</span>\s*</div>',
        page,
    )
    assert m, which
    # 既存の colophon より下、ページ最下部（案内帯の前）にある
    assert page.index("</footer>") < m.start() < page.index('class="guidance-bar"')


def test_version_is_build_date_override(tmp_path):
    out = tmp_path / "d"
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out), "--build-date", "2031-02-03"],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, r.stderr
    for rel in ("index.html", "stocks/ibm.html"):
        assert '<span class="build-version">v2031-02-03</span>' in (out / rel).read_text(encoding="utf-8")


def test_default_version_is_jst_date(index_html):
    import datetime
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
    ok = {(now + datetime.timedelta(days=d)).date().isoformat() for d in (-1, 0)}  # 日跨ぎの余裕
    v = re.search(r'class="build-version">v(\d{4}-\d{2}-\d{2})<', index_html).group(1)
    assert v in ok


def test_counter_js_id_url_and_silent_failure(built):
    js = (built / "counter.js").read_text(encoding="utf-8")
    assert js == (ROOT / "site" / "counter.js").read_text(encoding="utf-8")
    assert COUNTER_URL in js
    assert "cache: 'no-store'" in js
    assert "/^\\d+$/" in js and "toLocaleString()" in js
    assert "catch" in js and "response.ok" in js
    # 外部読み込みはこの API 1か所だけ
    assert re.findall(r"https?://[^'\"\s]+", js) == [COUNTER_URL]


def test_counter_id_documented(built):
    assert COUNTER_ID in (ROOT / "docs" / "site.md").read_text(encoding="utf-8")


def test_clearance_js_pins_twin_to_measured_bar_height(built, index_html, detail_html):
    # Issue #32: 双子はバーより僅かに狭く、文面の組み上がりだけでは高さが
    # バーと一致しない（幅540px 実測で +6px）。clearance.js がバーの
    # offsetHeight を実測して双子の height に反映し、リサイズにも追随する。
    # JS 無効時は双子自身の高さがフォールバックとして残る。
    js = (built / "clearance.js").read_text(encoding="utf-8")
    assert js == (ROOT / "site" / "clearance.js").read_text(encoding="utf-8")
    assert "querySelector('.guidance-bar')" in js
    assert "querySelector('.guidance-clear')" in js
    assert "offsetHeight" in js and "style.height" in js
    assert "addEventListener('resize'" in js
    # ネットワーク読み込みは一切しない（同一オリジンの静的ファイルのみ）
    assert "http" not in js and "fetch" not in js
    # 読み込みタグは両ページとも案内帯の後（バーと双子の両方が DOM にある位置）
    for page in (index_html, detail_html):
        assert page.index('class="guidance-bar"') < page.index("clearance.js")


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
@pytest.mark.parametrize("which", ["index", "detail"])
def test_guidance_clear_twin_ends_the_sheet(which, index_html, detail_html):
    # 固定バーと同じ文を持つ不可視の双子が、.site-foot より下・シートの
    # 末尾（案内帯より前）にちょうど1つある
    page = {"index": index_html, "detail": detail_html}[which]
    m = re.search(
        r'<div class="guidance-clear" aria-hidden="true">(.*?)</div>', page, flags=re.S)
    assert m, which
    assert html_mod.unescape(m.group(1)) == GUIDANCE
    assert page.count('class="guidance-clear"') == 1
    assert page.index('class="site-foot"') < m.start() < page.index('class="guidance-bar"')


def test_sheet_bottom_clearance_is_the_twin_not_padding(css):
    # .sheet の下パディングにバー用の余白（56px の calc）は残っていない
    assert "56px" not in css
    sheet = re.search(r"\.sheet \{(?P<body>[^}]*)\}", css).group("body")
    assert "display: flex" in sheet and "flex-direction: column" in sheet
    # 短いページでフッタブロックを底へ付けるための auto マージン
    assert re.search(r"\.sheet > main \{[^}]*margin-bottom: auto", css)
    # 双子はバーとタイポグラフィを共有し、シート全幅に広がる
    assert re.search(r"\.guidance-bar, \.guidance-clear \{", css)
    twin = re.search(r"^\.guidance-clear \{(?P<body>[^}]*)\}", css, flags=re.M).group("body")
    assert "visibility: hidden" in twin and "margin: 0 -22px" in twin


# ---------- 最下部の並びと双子のマージン（Issue #29 フォローアップ） ----------
@pytest.mark.parametrize("which", ["index", "detail"])
def test_colophon_sits_between_main_and_site_foot(which, index_html, detail_html):
    # colophon（奥付）は main の外（シートの直接の子）で、main の後・
    # カウンタ行（.site-foot）の前に並ぶ。短いページでフッタブロック
    # （colophon＋カウンタ行）がシートの底に付き、長いページでもこの
    # 並びが崩れない前提を、生成 HTML の順序で担保する。底付き自体は
    # .sheet の flex 構成（main の下マージン auto）が担う
    # （test_sheet_bottom_clearance_is_the_twin_not_padding で担保）。
    page = {"index": index_html, "detail": detail_html}[which]
    assert page.count('<footer class="colophon">') == 1, which
    main_open = page.index("<main")
    main_end = page.index("</main>")
    colophon = page.index('<footer class="colophon">')
    foot = page.index('class="site-foot"')
    # main の内側には colophon が無く、並びは main → colophon → カウンタ行
    assert 'class="colophon"' not in page[main_open:main_end], which
    assert main_end < colophon < foot, which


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
