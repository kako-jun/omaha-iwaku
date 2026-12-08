"""銘柄チャート（累積リターン指数）のテスト。観点表 charts-test-design.md の実装。

幾何・キャプション系（GEO / CAP）の期待値は、実装の return_chart_points を
使わず、data/forward_returns.csv と仕様（viewBox 320x190、余白 L40/R8/T12/B24、
実日付比例の x、範囲の 6% パッド・全点同値なら 10、座標は小数1桁）から
テスト側で独立に再計算する。関数を直接叩くのは境界系（CNT / ABS / NEG の合成行）のみ。
重量は正確値を固定せず、予算上限と、親状態（このブランチの v7 コミット
69b20eb。チャートとカウンタが入る前の状態）のビルド成果物をチェックインした
スナップショット fixture（tests/fixtures/parent_dist/）との差分で担保する
（git 履歴には依存しない）。

観点とテストの対応:
  GEO-01..09 座標・点マーカー・直線のみ・軸と viewBox・最大最小ラベル・
               値ラベルの左余白フィット・年ラベルの位置
  SIZE-01..02 CSS の表示幅上限（固定でなく上限）・ラベルの実効フォントサイズ
               （SIZE-02 の表示幅はテスト側の定数でなく CSS の実宣言から、
               表示倍率の分母は生成 SVG の viewBox から、それぞれパース）
  CAP-01..05 キャプションの期間・必須要素・ホライズン列挙・first/last_trade_date 不在・図の題
  PRES-01..03 モーダル/詳細への配置と位置
  ABS-01..03  2点・0点銘柄に出ない（関数/ページ）、点が落ちる条件
  CNT-01..04  3点ルールの境界と全銘柄の点数内訳
  COL-01..02  CSS と生成 SVG に新色を持ち込まない
  JS-01..02   JS 追加なし・外部リソース読み込みなし
  WGT-01..03  総量予算・親コミットとの差分・図1点のサイズ
  NEG-01..04  100割れ・全点負・平坦/同値系列・パッドの存在
  REG-01..05  既存内容の無傷（親ビルドとの正規化比較）・noscript・決定性・裸の年
"""
import datetime
import re
import subprocess
import sys
from pathlib import Path

import pytest

import build_site  # tests/conftest.py が scripts/ を sys.path に入れる

# 既存の module-scope フィクスチャ（実ビルド成果物）を再利用する
from test_build_site import (  # noqa: F401
    TOTAL_BUDGET,
    built,
    css,
    detail_html,
    index_html,
    read_csv,
)

ROOT = Path(__file__).resolve().parent.parent
HORIZONS = (1, 3, 5, 10)
TOL = 0.1  # 座標の比較許容差（小数1桁丸め1単位分＋余裕）

# 仕様の定数（docs/site.md「銘柄チャート」節）
LEFT, RIGHT, TOP, BOTTOM = 40.0, 8.0, 12.0, 24.0
WIDTH, HEIGHT = 320.0, 190.0
PLOT_W, PLOT_H = WIDTH - LEFT - RIGHT, HEIGHT - TOP - BOTTOM
BASE_Y = TOP + PLOT_H  # 166.0


# ---------- 独立再計算（実装関数を使わない） ----------
def fwd_rows():
    return {r["ticker"]: r for r in read_csv("forward_returns.csv")}


def spec_points(row):
    """CSV の1行から仕様どおりに [(date, 指数値, ホライズン or None), ...] を作る。"""
    if not (row.get("entry_price") or "").strip():
        return []
    try:
        entry = datetime.date.fromisoformat((row.get("window_end") or "").strip())
    except ValueError:
        return []
    pts = [(entry, 100.0, None)]
    for n in HORIZONS:
        raw = (row.get(f"ret_{n}y") or "").strip()
        if not raw:
            continue
        try:
            ret = float(raw)
            d = datetime.date.fromisoformat((row.get(f"exit_date_{n}y") or "").strip())
        except ValueError:
            continue
        pts.append((d, 100.0 * (1.0 + ret), n))
    return sorted(pts, key=lambda p: p[0])


def spec_coords(points):
    """仕様の座標変換: 実日付比例の x、6% パッド（同値なら 10）の y。"""
    t0 = points[0][0].toordinal()
    t1 = points[-1][0].toordinal()
    span = max(1, t1 - t0)
    values = [v for _d, v, _n in points]
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.06 if hi > lo else 10.0
    lo, hi = lo - pad, hi + pad
    return [
        (LEFT + PLOT_W * (d.toordinal() - t0) / span,
         TOP + PLOT_H * (hi - v) / (hi - lo))
        for d, v, _n in points
    ]


def passing_tickers():
    return sorted(t for t, r in fwd_rows().items() if r["win_10y"] == "win")


# ---------- 図の切り出し ----------
def dialog_segment(page, ticker):
    # ダイアログ id は v7 から市場キー付き（stock-<市場>-<ティッカー>）
    m = re.search(
        r'<dialog[^>]*id="stock-[a-z]+-%s"[^>]*>(.*?)</dialog>' % ticker.lower(),
        page, flags=re.S,
    )
    assert m, ticker
    return m.group(1)


def figure_segments(segment):
    return re.findall(r'<figure class="chart-figure">.*?</figure>', segment, flags=re.S)


@pytest.fixture(scope="module")
def figures_by_ticker(index_html, detail_html):
    """面に出る7図（通過6モーダル＋IBM詳細）をティッカー -> 図セグメントで返す。"""
    out = {}
    for ticker in passing_tickers():
        figs = figure_segments(dialog_segment(index_html, ticker))
        assert len(figs) == 1, ticker
        out[ticker] = figs[0]
    figs = figure_segments(detail_html)
    assert len(figs) == 1, "IBM 詳細ページの図は1つだけのはず"
    out["IBM"] = figs[0]
    return out


def polyline_points(fig):
    m = re.search(r'<polyline class="chart-line" points="([^"]+)"/>', fig)
    assert m, "chart-line の polyline が無い"
    return [tuple(float(c) for c in pair.split(",")) for pair in m.group(1).split()]


def polyline_point_strings(fig):
    m = re.search(r'<polyline class="chart-line" points="([^"]+)"/>', fig)
    assert m
    return m.group(1).split()


def circle_strings(fig):
    return re.findall(
        r'<circle class="chart-dot" cx="([^"]+)" cy="([^"]+)" r="3"/>', fig)


def value_labels(fig):
    """[(x 属性文字列, y 属性文字列, テキスト), ...]（最大・最小の順。

    全点同値なら最大の1件だけ）。
    """
    return re.findall(
        r'<text class="chart-value" x="([^"]+)" y="([^"]+)" text-anchor="end">([^<]+)</text>',
        fig,
    )


def caption_of(fig):
    m = re.search(r'<p class="chart-caption">(.*?)</p>', fig, flags=re.S)
    assert m, "chart-caption が無い"
    return m.group(1)


def assert_coords_match(fig, row):
    """polyline の全座標が独立再計算と ±0.1 以内で一致することを assert する。"""
    pts = spec_points(row)
    expected = spec_coords(pts)
    actual = polyline_points(fig)
    assert len(actual) == len(expected), (len(actual), len(expected))
    for (ax, ay), (ex, ey) in zip(actual, expected):
        assert abs(ax - ex) <= TOL and abs(ay - ey) <= TOL, ((ax, ay), (ex, ey))
    return pts, actual


# ---------- GEO: 幾何 ----------
def test_geo_ma_polyline_matches_independent_recompute(index_html, figures_by_ticker):
    # GEO-01: 強上昇系列 MA の全5点が独立再計算と一致する
    row = fwd_rows()["MA"]
    _pts, actual = assert_coords_match(figures_by_ticker["MA"], row)
    xs = [x for x, _y in actual]
    assert xs == sorted(xs) and len(set(xs)) == len(xs)  # x は単調増加
    assert abs(xs[-1] - (WIDTH - RIGHT)) <= TOL  # 末点は右端 312.0
    assert actual[-1][1] == min(y for _x, y in actual)  # 末点が最大値＝最上


def test_geo_cmcsa_negative_midpoint_not_inverted(figures_by_ticker):
    # GEO-02: 負の途中点を含む CMCSA でも y の上下が反転しない
    row = fwd_rows()["CMCSA"]
    pts, actual = assert_coords_match(figures_by_ticker["CMCSA"], row)
    by_horizon = {n: xy for (_d, _v, n), xy in zip(pts, actual)}
    # +5年点（指数 75.8448）が全点中最も下（最大 y）で、初点より下にある
    assert by_horizon[5][1] == max(y for _x, y in actual)
    assert by_horizon[5][1] > actual[0][1]
    # 指数が小さい点ほど y が大きい（順序の保存）
    by_value = sorted(zip([v for _d, v, _n in pts], [y for _x, y in actual]))
    ys = [y for _v, y in by_value]
    assert ys == sorted(ys, reverse=True)


@pytest.mark.parametrize("ticker", ["MA", "CMCSA"])
def test_geo_x_is_real_date_proportional(figures_by_ticker, ticker):
    # GEO-03: x は等間隔でなく実日付比例（区間幅の比が実日数比と一致）
    row = fwd_rows()[ticker]
    pts = spec_points(row)
    actual = polyline_points(figures_by_ticker[ticker])
    xs = [x for x, _y in actual]
    ords = [d.toordinal() for d, _v, _n in pts]
    for i in range(len(xs) - 2):
        dx_ratio = (xs[i + 1] - xs[i]) / (xs[i + 2] - xs[i + 1])
        dd_ratio = (ords[i + 1] - ords[i]) / (ords[i + 2] - ords[i + 1])
        assert abs(dx_ratio - dd_ratio) <= 0.01, (ticker, i, dx_ratio, dd_ratio)
    # 等間隔配置（2点目 = 40 + 272/4 = 108.0）にはなっていない
    assert abs(xs[1] - (LEFT + PLOT_W / 4)) > 20


def test_geo_dots_match_vertices(figures_by_ticker):
    # GEO-04: 点マーカーが polyline 頂点と 1:1 で同位置・同数（全7図）
    assert len(figures_by_ticker) == 7
    for ticker, fig in figures_by_ticker.items():
        vertices = polyline_point_strings(fig)
        dots = circle_strings(fig)
        assert len(vertices) == 5, ticker
        assert len(dots) == len(vertices), ticker
        for (cx, cy), vertex in zip(dots, vertices):
            assert f"{cx},{cy}" == vertex, ticker  # 文字列レベルで一致


def test_geo_only_straight_polyline_elements(figures_by_ticker):
    # GEO-05: 図形要素は polyline のみ。path 等の曲線要素や中間点の追加が無い
    allowed = {"figure", "div", "svg", "line", "text", "polyline", "circle",
               "figcaption", "p"}
    rows = fwd_rows()
    for ticker, fig in figures_by_ticker.items():
        tags = set(re.findall(r"<([a-zA-Z][a-zA-Z0-9]*)\b", fig))
        assert tags <= allowed, (ticker, tags - allowed)
        assert "<path" not in fig and "<spline" not in fig
        assert len(polyline_points(fig)) == len(spec_points(rows[ticker])), ticker


def test_geo_axes_and_viewbox(figures_by_ticker):
    # GEO-06: viewBox と軸線2本が仕様どおり（全7図）
    for ticker, fig in figures_by_ticker.items():
        assert 'viewBox="0 0 320 190"' in fig, ticker
        axes = re.findall(
            r'<line class="chart-axis" x1="([^"]+)" y1="([^"]+)" '
            r'x2="([^"]+)" y2="([^"]+)"/>', fig)
        assert len(axes) == 2, ticker
        assert ("40.0", "12.0", "40.0", "166.0") in axes, ticker  # 縦軸
        # 横軸の右端 312.0 は WIDTH - RIGHT から導出される値
        assert ("40.0", "166.0", "312.0", "166.0") in axes, ticker  # 横軸


@pytest.mark.parametrize("ticker", ["MA", "CMCSA", "JNJ", "IBM"])
def test_geo_value_labels_are_observed_extremes(figures_by_ticker, ticker):
    # GEO-07: 最大・最小ラベルは観測値そのもので、対応点の y 高さに置かれる
    row = fwd_rows()[ticker]
    fig = figures_by_ticker[ticker]
    pts = spec_points(row)
    coords = spec_coords(pts)
    values = [v for _d, v, _n in pts]
    labels = {text: float(y) for _x, y, text in value_labels(fig)}
    exp_max = f"{max(values):,.0f}"
    exp_min = f"{min(values):,.0f}"
    assert set(labels) == {exp_max, exp_min}, (ticker, labels)
    y_at_max = coords[values.index(max(values))][1]
    y_at_min = coords[values.index(min(values))][1]
    assert abs(labels[exp_max] - y_at_max) <= TOL, ticker
    assert abs(labels[exp_min] - y_at_min) <= TOL, ticker


def test_geo_value_labels_fit_left_margin_by_estimated_width(figures_by_ticker):
    # GEO-08（GEO-07 の拡張）: 値ラベルは全図で x = LEFT-5 = 35.0（右端揃え）に
    # 置かれ、最長ラベルでも左端が viewBox の外へはみ出さない。
    # ただし左端の判定は推定幅ベースであり、ブラウザ描画による実測ではない:
    # 最長は MA の「1,544」で、docs/site.md の算定では 11px の --num で
    # 約 25px 幅と推定する。左端の推定位置 = 35.0 - 25 ≒ 10.0 で、0 以上に
    # 収まることだけを保証する（実際の字幅はフォント依存であり、ここでは
    # 描画して測っていない）。
    longest_width = 25.0  # 「1,544」の推定幅（ハードコードの推定値。描画実測ではない）
    for ticker, fig in figures_by_ticker.items():
        labels = value_labels(fig)
        assert labels, ticker
        for x, _y, _text in labels:
            assert float(x) == LEFT - 5 == 35.0, (ticker, x)
    ma_texts = [text for _x, _y, text in value_labels(figures_by_ticker["MA"])]
    assert "1,544" in ma_texts, ma_texts  # 最長ラベルが MA に実在すること
    assert (LEFT - 5) - longest_width >= 0  # 推定左端 ≒ 10.0 でクリップしない（推定ベース）


def test_geo_year_labels_sit_below_axis_within_viewbox(figures_by_ticker):
    # GEO-09: 年ラベルは y = HEIGHT-6 = 184.0 で、横軸より下（フォントサイズ
    # 11px 分の余地あり）かつ viewBox の内側に収まる（全7図・各2件）
    for ticker, fig in figures_by_ticker.items():
        ys = re.findall(r'<text class="chart-year" x="[^"]+" y="([^"]+)"', fig)
        assert len(ys) == 2, ticker
        for y_str in ys:
            y = float(y_str)
            assert y == HEIGHT - 6 == 184.0, (ticker, y)
            assert BASE_Y < y - 11, (ticker, y)  # 軸の下に文字高さ分の余地
            assert y <= HEIGHT, (ticker, y)


# ---------- CAP: キャプションと題 ----------
def test_cap_period_matches_drawn_endpoints(figures_by_ticker):
    # CAP-01: キャプションの期間が実際に描いた初点・末点の年と一致する（全7図）
    rows = fwd_rows()
    for ticker, fig in figures_by_ticker.items():
        pts = spec_points(rows[ticker])
        head = f"{pts[0][0].year}年から{pts[-1][0].year}年。"
        assert caption_of(fig).startswith(head), (ticker, caption_of(fig)[:30])


def test_cap_contains_honesty_elements(figures_by_ticker):
    # CAP-02: 正直さの必須要素 (a)(b)(d)(e) と (c) の骨格が全キャプションに入る
    elements = [
        "買付期間の平均価格を100とした累積リターンの指数",  # (a)
        "配当再投資を前提とする調整後終値ベース",  # (b)
        "その間は直線で結んだ参考図",  # (d)
        "区間の途中の値動きはデータに無い",  # (e)
    ]
    for ticker, fig in figures_by_ticker.items():
        cap = caption_of(fig)
        for e in elements:
            assert e in cap, (ticker, e)
        # (c) 観測時点の限定（ホライズン列挙そのものは CAP-03 で検証）
        assert "観測は買付期間の末日と、到達した" in cap, ticker
        assert "の時点のみであり" in cap, ticker


def test_cap_horizons_list_only_reached(figures_by_ticker):
    # CAP-03: ホライズン列挙は到達分だけ（全7図）
    rows = fwd_rows()
    for ticker, fig in figures_by_ticker.items():
        listed = {int(n) for n in re.findall(r"\+(\d+)年", caption_of(fig))}
        reached = {n for _d, _v, n in spec_points(rows[ticker]) if n is not None}
        assert listed == reached, (ticker, listed, reached)


def test_cap_no_first_last_trade_date_in_figure(figures_by_ticker):
    # CAP-04: first_trade_date / last_trade_date が図セグメントのどこにも無い
    rows = fwd_rows()
    for ticker, fig in figures_by_ticker.items():
        assert "first_trade_date" not in fig, ticker
        assert "last_trade_date" not in fig, ticker
        for field in ("first_trade_date", "last_trade_date"):
            value = (rows[ticker].get(field) or "").strip()
            if value:
                assert value not in fig, (ticker, field, value)


def test_cap_title_is_not_a_price_title(figures_by_ticker):
    # CAP-05: 図の題は価格推移と誤認させない
    for ticker, fig in figures_by_ticker.items():
        m = re.search(r'<div class="chart-title">([^<]+)</div>', fig)
        assert m and m.group(1) == "Cumulative Return — Indexed", ticker
        assert "Price" not in m.group(1) and "価格" not in m.group(1), ticker


# ---------- PRES: 配置 ----------
def test_pres_all_passing_modals_have_one_chart(index_html):
    # PRES-01: 通過6銘柄のモーダル全てに図がちょうど1つ（5点）、面全体でも6つだけ
    assert passing_tickers() == ["AAPL", "CMCSA", "JNJ", "MA", "V", "VRSN"]
    for ticker in passing_tickers():
        seg = dialog_segment(index_html, ticker)
        figs = figure_segments(seg)
        assert len(figs) == 1, ticker
        assert len(polyline_points(figs[0])) == 5, ticker
        assert len(circle_strings(figs[0])) == 5, ticker
    assert index_html.count('<figure class="chart-figure">') == 6


def test_pres_detail_page_chart_position(detail_html):
    # PRES-02: IBM 詳細の図は指標表の後・「Net Income History」節の前
    figs = figure_segments(detail_html)
    assert len(figs) == 1
    assert len(polyline_points(figs[0])) == 5
    fig_pos = detail_html.index('<figure class="chart-figure">')
    table = re.search(r"Figures at Acquisition.*?</table>", detail_html, flags=re.S)
    assert table and table.end() < fig_pos  # 指標表（と注記）の後
    assert fig_pos < detail_html.index("Net Income History")


def test_pres_modal_chart_position(index_html):
    # PRES-03: モーダル内では Record 表の後・手紙引用の byline の前
    for ticker in passing_tickers():
        seg = dialog_segment(index_html, ticker)
        fig_pos = seg.index('<figure class="chart-figure">')
        assert seg.index(f"Record — {ticker}") < fig_pos, ticker
        assert seg.index("</table>") < fig_pos, ticker
        assert fig_pos < seg.index("The Letters Behind the Criteria"), ticker


# ---------- ABS / CNT: 出さない条件と3点ルールの境界 ----------
def synth_row(**over):
    """合成行: 2020-03-31 を買付窓末尾とする全ホライズン到達の行。"""
    row = {
        "ticker": "TEST", "window_end": "2020-03-31", "entry_price": "10.0",
        "ret_1y": "0.1", "exit_date_1y": "2021-03-31",
        "ret_3y": "0.2", "exit_date_3y": "2023-03-31",
        "ret_5y": "0.3", "exit_date_5y": "2025-03-31",
        "ret_10y": "0.5", "exit_date_10y": "2030-03-31",
    }
    row.update(over)
    return row


@pytest.mark.parametrize("ticker", ["DPZ", "POOL", "USG", "BNI"])
def test_abs_sparse_rows_produce_no_figure(ticker):
    # ABS-01: 2点（DPZ/POOL）・0点（USG/BNI）の実 CSV 行では図も代替文言も出ない
    fig = build_site.return_chart_figure(fwd_rows()[ticker])
    assert fig == ""
    assert "chart-figure" not in fig and "Cumulative Return" not in fig


@pytest.mark.parametrize("ticker", ["DPZ", "POOL"])
def test_cnt_two_points_produce_no_figure(ticker):
    # CNT-02: ちょうど2点（entry＋1y）では描かない（ABS-01 とは別の境界ケース）
    row = fwd_rows()[ticker]
    assert len(build_site.return_chart_points(row)) == 2
    assert build_site.return_chart_figure(row) == ""


def test_abs_sparse_tickers_have_no_figure_anywhere(index_html, detail_html):
    # ABS-02: 2点・0点銘柄は生成ページのどこにも現れず、図総数も過不足ない
    for ticker in ("DPZ", "POOL", "USG", "BNI"):
        for page in (index_html, detail_html):
            assert f">{ticker}<" not in page, ticker
            assert not re.search(
                r'id="stock-[a-z]+-%s"' % ticker.lower(), page), ticker
    assert index_html.count('<figure class="chart-figure">') == 6
    assert detail_html.count('<figure class="chart-figure">') == 1


def test_abs_point_dropping_rules():
    # ABS-03: 点が落ちる条件（部分欠損はその点だけ、基盤の欠損は全体）
    base = synth_row()
    # (a) ret あり・exit_date 空/不正 → その点だけ落ちる
    for bad_exit in ("", "not-a-date", "2021-13-40"):
        pts = build_site.return_chart_points(synth_row(exit_date_1y=bad_exit))
        assert [n for _d, _v, n in pts] == [None, 3, 5, 10], bad_exit
    # (b) exit_date あり・ret 空 → その点だけ落ちる
    pts = build_site.return_chart_points(synth_row(ret_3y=""))
    assert [n for _d, _v, n in pts] == [None, 1, 5, 10]
    # (c) entry_price 空 → 全体で空リスト
    assert build_site.return_chart_points(synth_row(entry_price="")) == []
    # (d) window_end 不正 → 空リスト
    assert build_site.return_chart_points(synth_row(window_end="bogus")) == []
    # (e) 行が None → 例外なしで空
    assert build_site.return_chart_points(None) == []
    assert build_site.return_chart_figure(None) == ""
    assert base  # 前提の合成行が組み立てられていること


def test_abs_exit_date_not_after_entry_is_dropped():
    # ABS-03 追加（レビュー指摘）: 終了日がエントリー日（window_end）より
    # 後でないホライズンは点として落とす。手組みの合成行で期待値を固定する:
    # entry 2020-03-31 に対し +1年を 2019-03-31（前年）・+3年を同日 2020-03-31
    # にすると、残るのは entry と +5年（2025-03-31）・+10年（2030-03-31）だけ。
    row = synth_row(exit_date_1y="2019-03-31", exit_date_3y="2020-03-31")
    pts = build_site.return_chart_points(row)
    assert [(d.isoformat(), n) for d, _v, n in pts] == [
        ("2020-03-31", None), ("2025-03-31", 5), ("2030-03-31", 10),
    ]
    fig = build_site.return_chart_figure(row)
    assert fig != ""
    assert len(polyline_points(fig)) == 3
    cap = caption_of(fig)
    # 期間はエントリー年から末点年で、列挙は到達した +5年・+10年 のみ。
    # 壊れたキャプション（"+None年" 等）にならないこと。
    assert cap.startswith("2020年から2030年。"), cap[:30]
    assert {int(n) for n in re.findall(r"\+(\d+)年", cap)} == {5, 10}
    assert "None" not in cap


@pytest.mark.parametrize("ticker", ["ALLY", "HPQ"])
def test_cnt_exactly_three_points_draws(ticker):
    # CNT-01: ちょうど3点（entry＋1y＋3y）で描く。面に出ない銘柄でも実データで固定
    row = fwd_rows()[ticker]
    assert len(build_site.return_chart_points(row)) == 3
    fig = build_site.return_chart_figure(row)
    assert fig != "" and '<figure class="chart-figure">' in fig
    assert len(polyline_points(fig)) == 3
    assert len(circle_strings(fig)) == 3
    cap = caption_of(fig)
    assert {int(n) for n in re.findall(r"\+(\d+)年", cap)} == {1, 3}
    assert cap.startswith("2022年から2025年。"), cap[:30]


@pytest.mark.parametrize("n_horizons", [0, 1, 2, 3, 4])
def test_cnt_boundary_by_reached_horizon_count(n_horizons):
    # CNT-03: 到達ホライズン 0..4 本で、点数 1/2 のときだけ描かない
    over = {}
    for i, n in enumerate(HORIZONS):
        if i >= n_horizons:
            over[f"ret_{n}y"] = ""
            over[f"exit_date_{n}y"] = ""
    row = synth_row(**over)
    pts = build_site.return_chart_points(row)
    assert len(pts) == 1 + n_horizons  # entry のみの1点でも例外・ゼロ除算なし
    fig = build_site.return_chart_figure(row)
    if len(pts) < 3:
        assert fig == ""
    else:
        assert fig != ""
        assert len(polyline_points(fig)) == len(pts)


def test_cnt_point_counts_match_docs_breakdown():
    # CNT-04: 全銘柄の点数が CSV 独立計算と一致し、docs の内訳とも一致する
    rows = fwd_rows()
    by_count = {}
    for ticker, row in rows.items():
        expected = len(spec_points(row))
        actual = len(build_site.return_chart_points(row))
        assert actual == expected, ticker
        by_count.setdefault(actual, set()).add(ticker)
    assert by_count[5] == {"MA", "V", "VRSN", "AAPL", "JNJ", "CMCSA", "IBM",
                           "DVA", "VZ", "CHTR", "DAL", "COP"}
    assert len(by_count[4]) == 6
    assert by_count[3] == {"ALLY", "HPQ", "LEN", "NVR", "CB"}
    assert by_count[2] == {"DPZ", "POOL"}
    assert by_count[0] == {"USG", "BNI"}


# ---------- COL: 色の規律 ----------
def chart_css_section(css):
    m = re.search(
        r"/\* ---------- Cumulative return chart.*?/\* ----------",
        css, flags=re.S,
    )
    assert m, "CSS にチャート節が無い"
    return m.group(0)


def test_col_chart_css_uses_only_ink(css):
    # COL-01: チャート用 CSS の色指定は var(--ink) のみ。新色の持ち込みなし
    section = chart_css_section(css)
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", section)
    assert not re.search(r"\b(?:rgb|rgba|hsl|hsla)\s*\(", section)
    named = re.findall(
        r":\s*(red|blue|green|white|black|gray|grey|pink|yellow|orange|purple|brown)\b",
        section,
    )
    assert named == []
    # 色に関わる宣言は var(--ink) か fill: none（色ではない）だけ
    for prop, value in re.findall(
            r"(stroke|fill|color|background|border)\s*:\s*([^;]+);", section):
        v = value.strip()
        assert v == "none" or "var(--ink)" in v, (prop, v)


def test_col_svg_has_no_color_attributes(figures_by_ticker):
    # COL-02: 生成 SVG 側に色指定が混入しない（色は CSS クラス経由のみ）
    for ticker, fig in figures_by_ticker.items():
        assert "stroke=" not in fig and "fill=" not in fig, ticker
        assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", fig), ticker
        assert not re.search(r"\b(?:rgb|rgba|hsl|hsla)\s*\(", fig), ticker
        styles = re.findall(r'style="([^"]*)"', fig)
        assert styles == ["max-width:100%;height:auto"], (ticker, styles)


# ---------- SIZE: 表示サイズ ----------
def css_rule(css, selector):
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert m, selector
    return m.group(1)


def css_display_max_width(css):
    """表示幅上限（px）を site/style.css の .chart-figure svg 規則の実宣言
    （width: min(300px, 100%)）からパースする。テスト側に 300.0 を複写した
    定数ではなく CSS の実宣言を使うので、CSS 側の上限が変われば SIZE-02 の
    実効サイズ計算も連動して変わる（viewBox 幅 WIDTH に対する表示倍率の分子）。"""
    rule = css_rule(css, ".chart-figure svg")
    m = re.search(r"width:\s*min\(\s*([\d.]+)px\s*,\s*100%\s*\)", rule)
    assert m, rule
    return float(m.group(1))


def test_size_svg_display_width_is_capped_not_fixed(css):
    # SIZE-01: .chart-figure svg の幅は 300px 固定ではなく上限であること。
    # width: min(300px, 100%) により、狭い画面ではコンテナ幅（100%）まで
    # 縮む。中央寄せの margin: 0 auto も併せて固定する。
    rule = css_rule(css, ".chart-figure svg")
    assert "width: min(300px, 100%)" in rule
    assert "width: 300px" not in rule.replace("width: min(300px, 100%)", "")
    assert "margin: 0 auto" in rule


def svg_viewbox_width(fig):
    """生成された図の SVG viewBox（例: viewBox="0 0 320 190"）から幅を
    パースする。SIZE-02 の表示倍率の分母をテスト側の仕様定数 WIDTH の
    複写でなく生成 SVG の実宣言から取るためのヘルパー。"""
    m = re.search(r'viewBox="0 0 ([\d.]+) [\d.]+"', fig)
    assert m, fig[:200]
    return float(m.group(1))


def test_size_label_effective_font_size_stays_readable(css, figures_by_ticker):
    # SIZE-02: 年・値ラベルは 11px のまま、表示倍率を掛けた実効サイズが
    # 10.3125px で、判読の下限 9px を満たす。表示倍率は、CSS の
    # .chart-figure svg 規則の実宣言からパースした表示幅上限（300px）を、
    # 生成 SVG の viewBox からパースした幅（320）で割ったもので、
    # 分子・分母ともテスト側の定数の複写ではない。
    display_max_width = css_display_max_width(css)
    assert display_max_width == 300.0
    viewbox_widths = {svg_viewbox_width(fig) for fig in figures_by_ticker.values()}
    assert len(viewbox_widths) == 1, viewbox_widths  # 全図で viewBox 幅は同一
    viewbox_width = viewbox_widths.pop()
    assert viewbox_width == WIDTH  # パース値が仕様定数と一致することの確認
    rule = css_rule(css, ".chart-year, .chart-value")
    m = re.search(r"font-size:\s*([\d.]+)px", rule)
    assert m and float(m.group(1)) == 11.0
    effective = float(m.group(1)) * display_max_width / viewbox_width
    assert effective == 10.3125
    assert effective >= 9.0


# ---------- JS: スクリプトと外部リソース ----------
def test_js_chart_adds_no_script(index_html, detail_html):
    # JS-01: チャートは JS を追加していない（script は従来の1つだけ・chart 言及なし）
    # （Issue #24 以降: 外部ファイル counter.js の <script src> は別に両ページにある。
    #  Issue #32 以降は clearance.js も同様に両ページにある）
    assert len(re.findall(r"<script>", index_html)) == 1
    assert "<script>" not in detail_html
    script = re.search(r"<script>(.*?)</script>", index_html, flags=re.S).group(1)
    assert "chart" not in script.lower()
    assert "<canvas" not in index_html and "<canvas" not in detail_html


def test_js_chart_loads_no_external_resource(figures_by_ticker, css):
    # JS-02: 図もチャート CSS も外部リソースを読み込まない
    for ticker, fig in figures_by_ticker.items():
        for bad in ("<img", "<use", "<image", "href", "http://", "https://"):
            assert bad not in fig, (ticker, bad)
    section = chart_css_section(css)
    assert "url(" not in section and "@import" not in section


# ---------- WGT: 重量 ----------
# 親状態（このブランチの v7 コミット 69b20eb。チャートとカウンタが入る前の
# 状態）のビルド成果物は、git 履歴に依存しないよう
# tests/fixtures/parent_dist/ にスナップショットとしてチェックインしてある
# （2026-12-06 に当該コミットをビルドして保存したもの。当初は main 側で
# 0f18eda のスナップショットだったが、v7 との統合にあたり、このブランチの
# 統合前の状態を取り直した）。
PARENT_DIST = Path(__file__).resolve().parent / "fixtures" / "parent_dist"
# docs/site.md 記録の per-file 増加分（bytes）。日付行などの日付依存差を
# 吸収するため ±128 bytes の許容を持たせ、正確値の固定はしない。
# チャート分 + Issue #24 の最下部1行（.site-foot と counter.js 587 bytes）の増加と、
# Issue #27 の最下部構造変更分（.guidance-clear の文言が各ページに1つ・
# colophon の移動・style.css の flex 化と双子の規則）と、
# Issue #30 の .build-version { margin-left: auto } とその説明コメント
# （style.css のみ +259 bytes）と、
# Issue #32 の clearance.js 828 bytes と両ページの読み込みタグ
# （index +37 bytes / detail +40 bytes）と style.css の改訂
# （コメント改訂と双子の overflow: hidden で +996 bytes）と、
# Issue #35 の紙テクスチャ作り替え（paper.webp 7,550 → 30,304 bytes で
# +22,754 bytes、style.css は v10 コメントと background-size の変更で
# さらに +387 bytes）を含む（2026-12-06 実測）。
# Issue #37 の複数ペイン化（index.html は .lead-split の包みと分割表の
# キャプション・見出し行の複製で +778 bytes、style.css は v11 の組版
# ルールとコメントで +2,300 bytes）を含む（2026-12-06 実測）。
# PR #40 のレビュー nit 対応で、分割表の列幅共有（種別クラスと colgroup で
# index.html +233 bytes、固定レイアウトと列幅の規則・コメントで style.css
# +1,242 bytes）が加わった（2026-12-06 実測）。
# Issue #44（基準と代表引用の追加・原文欄の折りたたみ）と、Issue #42 の分割表
# （列幅規則とコメントで style.css +2,942 bytes、買付期間の日付の包みなどで
# index.html +292 bytes）を含む（2026-12-09 実測）。
# Issue #50（基準の表の廃止ほか重複の解消）で index.html は約 -12KB、詳細ページと
# style.css も縮んだ（2026-12-09 実測）。
EXPECTED_DELTAS = {"index.html": 17748, "stocks/ibm.html": 1707, "style.css": 11665}
EXPECTED_TOTAL_DELTA = 55289


@pytest.fixture(scope="module")
def parent_built():
    """親状態のスナップショット fixture のディレクトリ（WGT-02 / REG 用）。"""
    for rel in ("index.html", "stocks/ibm.html", "style.css",
                "assets/paper.webp", "assets/scene-moat.webp",
                "assets/scene-mill.webp", "assets/scene-shoes.webp"):
        p = PARENT_DIST / rel
        assert p.is_file() and p.stat().st_size > 0, rel
    return PARENT_DIST


def dist_total(out_dir):
    return sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file())


def test_wgt_total_within_budget(built):
    # WGT-01: dist 総量が既存予算（test_build_site の TOTAL_BUDGET）内に収まる。
    # 正確値は固定しない
    total = dist_total(built)
    assert 0 < total <= TOTAL_BUDGET, total


def test_wgt_growth_is_chart_only(built, parent_built):
    # WGT-02: 増加分がチャート分だけで説明できる（親状態スナップショットとの差分）
    for rel, expected in EXPECTED_DELTAS.items():
        delta = (built / rel).stat().st_size - (parent_built / rel).stat().st_size
        assert abs(delta - expected) <= 128, (rel, delta, expected)
        # 差分上限（肥大化の検出）。Issue #37 で index.html の説明済み差分が
        # 10,394 bytes（PR #40 の nit 対応後は 10,627 bytes）となり 10KB を
        # 超えたため、上限を 12KB に引き上げる
        # （総量予算 TOTAL_BUDGET の側は不変で、そちらが本命の歯止め）。
        assert delta <= 32 * 1024, (rel, delta)  # Issue #44 で 12KB から引き上げ
    total_delta = dist_total(built) - dist_total(parent_built)
    assert abs(total_delta - EXPECTED_TOTAL_DELTA) <= 256, total_delta
    # 場面イラスト3点はバイト不変（paper.webp は Issue #35 で作り替えたため、
    # その差分 +22,754 bytes は総量差分の側で説明する）
    for name in ("scene-moat.webp", "scene-mill.webp", "scene-shoes.webp"):
        assert (built / "assets" / name).read_bytes() == \
            (parent_built / "assets" / name).read_bytes(), name


def test_wgt_single_figure_size(figures_by_ticker):
    # WGT-03: 図1点は概ね 1.5KB 級（上限 2KB）。座標は小数1桁整形のまま
    for ticker, fig in figures_by_ticker.items():
        size = len(fig.encode("utf-8"))
        assert size <= 2 * 1024, (ticker, size)
        tokens = []
        for pair in polyline_point_strings(fig):
            tokens.extend(pair.split(","))
        for cx, cy in circle_strings(fig):
            tokens.extend([cx, cy])
        assert tokens, ticker
        for tok in tokens:
            assert re.fullmatch(r"-?\d+\.\d", tok), (ticker, tok)


# ---------- NEG: 負・平坦な系列 ----------
def test_neg_cmcsa_below_100_stays_inside_axis(figures_by_ticker):
    # NEG-01: 100を割り込む点が軸内に収まり、最小ラベルがその値になる
    fig = figures_by_ticker["CMCSA"]
    pts, actual = assert_coords_match(fig, fwd_rows()["CMCSA"])
    for _x, y in actual:
        assert TOP <= y <= BASE_Y
    by_horizon = {n: xy for (_d, _v, n), xy in zip(pts, actual)}
    assert by_horizon[5][1] == max(y for _x, y in actual)  # 最下だが軸内
    labels = {text: float(y) for _x, y, text in value_labels(fig)}
    assert "76" in labels  # 75.8448 の整形値
    assert abs(labels["76"] - by_horizon[5][1]) <= TOL


def test_neg_all_negative_series_draws():
    # NEG-02: 全ホライズン負の合成行でも描ける。最大ラベルは初点の 100
    row = synth_row(ret_1y="-0.5", ret_3y="-0.6", ret_5y="-0.4", ret_10y="-0.2")
    fig = build_site.return_chart_figure(row)
    assert fig != ""
    assert "nan" not in fig.lower() and "inf" not in fig.lower()
    for _x, y in polyline_points(fig):
        assert TOP <= y <= BASE_Y
    texts = {text for _x, _y, text in value_labels(fig)}
    assert texts == {"100", "40"}  # 最大=初点 100、最小=100×(1-0.6)=40


def test_neg_flat_and_all_equal_series(figures_by_ticker):
    # NEG-03: JNJ の初期点は潰れていない。全点同値の合成行でも例外なく描ける
    jnj = polyline_points(figures_by_ticker["JNJ"])
    first_three_y = [y for _x, y in jnj[:3]]
    assert len(set(first_three_y)) == 3, first_three_y  # 207.7 / 202.9 / 212.8
    row = synth_row(ret_1y="0", ret_3y="0", ret_5y="0", ret_10y="0")
    fig = build_site.return_chart_figure(row)
    assert fig != ""
    assert "nan" not in fig.lower() and "inf" not in fig.lower()
    ys = [y for _x, y in polyline_points(fig)]
    assert len(set(ys)) == 1  # パッド代替値 10 で域が作られ、全頂点 y は同一で有限
    texts = [text for _x, _y, text in value_labels(fig)]
    # レビュー指摘による仕様変更: max=min=100 では同じ値・同じ高さのラベルが
    # 重なるため、ラベルはちょうど1つだけ出す（2つ出る旧期待値から変更）
    assert texts == ["100"]


def test_neg_extremes_rounding_to_same_label_emit_one_label():
    # NEG-03 追加（レビュー指摘）: 浮動小数としては最大・最小が異なるが、
    # ,.0f 整形後の表示ラベルが同じになる系列でも、ラベルは1つだけ出す。
    # 手組みの期待値: entry 100、+1年 100×(1+0.004)=100.4、+3年
    # 100×(1-0.004)=99.6、+5年 100×(1+0.002)=100.2（+10年は到達なし）。
    # 最大 100.4 と最小 99.6 はどちらも整数表示では "100" になるので、
    # 値ラベルは "100" がちょうど1つだけのはず（手計算で固定した期待値）。
    row = synth_row(ret_1y="0.004", ret_3y="-0.004", ret_5y="0.002",
                    ret_10y="", exit_date_10y="")
    fig = build_site.return_chart_figure(row)
    assert fig != ""
    assert "nan" not in fig.lower() and "inf" not in fig.lower()
    assert len(polyline_points(fig)) == 4  # entry + 到達した3ホライズン
    texts = [text for _x, _y, text in value_labels(fig)]
    assert texts == ["100"]


@pytest.mark.parametrize("ticker", ["MA", "CMCSA"])
def test_neg_padding_keeps_points_off_edges(figures_by_ticker, ticker):
    # NEG-04: 最大・最小の観測点が域の端に張り付かない（6% パッドの存在）
    row = fwd_rows()[ticker]
    pts, actual = assert_coords_match(figures_by_ticker[ticker], row)
    values = [v for _d, v, _n in pts]
    y_at_max = actual[values.index(max(values))][1]
    y_at_min = actual[values.index(min(values))][1]
    assert y_at_max > TOP, ticker
    assert y_at_min < BASE_Y, ticker


# ---------- REG: 既存内容の回帰 ----------
# Issue #38 の番号振り直し（新→旧）。現行ビルドの基準番号を親スナップショットの
# 旧番号に戻すための対応表（正本は docs/criteria.md の「番号の振り直し」）。
_NEW2OLD_38 = {
    "C01": "C01", "C02": "C13", "C03": "C02", "C04": "C10", "C05": "C06",
    "C06": "C05", "C07": "C11", "C08": "C07", "C09": "C03", "C10": "C12",
    "C11": "C08", "C12": "C04", "C13": "C09", "C14": "C14",
}


# Issue #44 の振り直し（現行 → #38 の番号）。現行ビルドをまずこれで #38 の番号に戻す。
_NEW2OLD_44 = {
    "C01": "C01", "C02": "C02", "C04": "C03", "C05": "C04", "C06": "C05",
    "C07": "C06", "C08": "C07", "C09": "C08", "C10": "C09", "C14": "C10",
    "C17": "C11", "C18": "C12", "C23": "C13", "C24": "C14",
}


def _undo_renumber38(page):
    """現行ビルドの基準番号を Issue #38 以前の旧番号に戻す（REG 比較用）。

    あわせて「関係する基準（…）」の列挙は、両時代とも台帳の並び順で書かれて
    おり順序が違うだけなので、旧番号の昇順にそろえる。番号と列挙順以外の
    本文・引用は従来どおり一字単位で比べる。
    """
    page = re.sub(r"C(?:[0-2][0-9])(?![0-9])",
                  lambda m: _NEW2OLD_44[m.group(0)], page)
    # #44 で定義を広げた基準の英名を、スナップショットの名前に戻す
    page = page.replace("Conservative debt and ample cash", "Conservative use of debt")
    page = re.sub(r"C(?:0[1-9]|1[0-4])(?![0-9])",
                  lambda m: _NEW2OLD_38[m.group(0)], page)

    def sort_list(m):
        ids = sorted(m.group(1).split("・"), key=lambda c: int(c[1:]))
        return "基準（" + "・".join(ids) + "）"

    return re.sub(r"基準（((?:C\d\d)(?:・C\d\d)*)）", sort_list, page)


def _sort_quote_groups(page):
    """`.quotes` 内の引用グループ（byline + blockquote 群）を並べ替えてそろえる。

    引用は基準の並び順に出力されるため、Issue #38 の振り直しでグループの
    順序だけが変わる。グループの中身は一字単位で比べる。
    """
    def repl(m):
        parts = m.group(2).split('<p class="byline">')
        groups = sorted('<p class="byline">' + p for p in parts[1:])
        return m.group(1) + parts[0] + "".join(groups) + "</div>"

    return re.sub(r'(<div class="quotes">)(.*?)</div>', repl, page, flags=re.S)


# Issue #50 で意図的に直した文言。親状態のスナップショット側へ同じ置換を掛けて
# から比べる（それ以外は一字単位で同じであることの担保を保つ）
_ISSUE50_REWRITES = (
    (r"<p>記録上の判定:.*?</p>",
     "<p>掲載の根拠: 事前登録の判定で10年の結果が「通る」となり、この保有銘柄はその10年で"
     "ベンチマークを上回って終えた。以下は買付時点の数値と10年の結果であり、"
     "過去の事実にすぎない。</p>"),
    # 内部の列名・記録の言い回しを読者向けに直した
    (r"Earnings variability \(ni_cv\)", "Earnings variability"),
    (r"Entry price \(recorded\)", "Entry price"),
    (r"10-year record closes", "10-year period ends"),
    (r"軸の中の数値は記録された生の値である。", "軸に添えた数値は換算前の値である。"),
    (r"PBRは基準 C\d\d の関連指標に PER と並んで挙がるため、価格を収益側と簿価側の両方から読む。",
     "PBRは、価格の妥当さ（基準 C04）を PER の収益側だけでなく簿価側からも読むために置いた。"),
    (r" （出典：保有の記録と10年の結果の記録）", ""),
    (r"出典は保有の記録における IBM の行である。", ""),
    (r"、価格は保有の記録に記された価格の出典による。注記: .*?</p>", "。</p>"),
    (r"保有の記録の純利益履歴に記録されたままの値。", ""),
    (r"基準（C[0-9・C]+）について", "基準について"),
    (r'<footer class="colophon">\s*<p>本紙は.*?</p>', '<footer class="colophon"> <p>発行: オマハ曰く研究デスク。</p>'),
)


def _split_provisional(m):
    """レーダーの「軸名 (provisional)」を2行に分けた現行の形にする。"""
    cls, x, y, anchor, name, value = m.groups()
    attrs = f'x="{x}" y="{{}}" text-anchor="{anchor}"'
    return (f'<text class="{cls}" {attrs.format(y)}>{name}</text>'
            f'<text class="radar-value" {attrs.format(f"{float(y) + 15:.1f}")}>(provisional)</text>'
            f'<text class="radar-value" {attrs.format(f"{float(y) + 30:.1f}")}>{value}</text>')


def _apply_issue50(page):
    for pattern, new in _ISSUE50_REWRITES:
        page = re.sub(pattern, new, page, flags=re.S)
    page = re.sub(
        r'<text class="(radar-label)" x="([^"]+)" y="([^"]+)" text-anchor="([^"]+)">'
        r'([^<]+) \(provisional\)</text><text class="radar-value"[^>]*>([^<]*)</text>',
        _split_provisional, page)
    # C06 の代表引用の片方を、同じ定型文の1986年から1995年の一節へ差し替えた
    return re.sub(
        r'<blockquote><p>(?:(?!</p>).)*</p><footer>Berkshire Hathaway Letter 1986 — '
        r'<a href="[^"]*/1986\.html"',
        '<blockquote><p>&ldquo;In any case, why potential buyers even look at projections '
        'prepared by sellers baffles me. Charlie and I never give them a glance&rdquo;</p>'
        '<footer>Berkshire Hathaway Letter 1995 — '
        '<a href="https://www.berkshirehathaway.com/letters/1995.html"', page)


def _normalized_without_chart(page):
    """図セグメントを取り除き、空白を正規化したページ文字列（内容比較用）。

    スナップショット fixture はビルド日が凍結されているため、日付帯の
    ビルド日（ISO 日付＋曜日）だけはプレースホルダに置いてから比べる。
    それ以外の本文・表・引用は従来どおり一字単位で比べる。
    フッタ領域は例外: site-foot（#24）と余白要素 .guidance-clear（#27）は
    対象外とし、colophon は #27 で main の外へ移ったため、位置に依らず
    内容だけを比べる（本体から抜き出して末尾に寄せて比較する）。
    基準の引用グループの並びは Issue #38 の振り直しで変わるため、
    順序に依らず内容だけを比べる（_sort_quote_groups）。
    """
    stripped = re.sub(r'<figure class="chart-figure">.*?</figure>', "", page, flags=re.S)
    # Issue #24 の最下部1行（カウンタ・バージョン・counter.js の読み込み）も内容比較の対象外
    stripped = re.sub(
        r'<div class="site-foot">.*?</div>\s*<script src="[^"]*counter\.js"></script>',
        "", stripped, flags=re.S)
    # Issue #27 の余白要素（固定ガイダンスバーの双子）も内容比較の対象外
    stripped = re.sub(
        r'<div class="guidance-clear"[^>]*>.*?</div>', "", stripped, flags=re.S)
    # Issue #32 の clearance.js 読み込み（双子の高さをバーの実高さに合わせる）も対象外
    stripped = re.sub(
        r'<script src="[^"]*clearance\.js"></script>', "", stripped, flags=re.S)
    stripped = _sort_quote_groups(stripped)
    colophon = re.search(r'<footer class="colophon">.*?</footer>', stripped, flags=re.S)
    colophon_text = colophon.group(0) if colophon else ""
    if colophon:
        stripped = stripped[:colophon.start()] + stripped[colophon.end():]
    stripped = re.sub(
        r"\d{4}-\d{2}-\d{2} \((?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\)",
        "<build-date>", stripped)
    return re.sub(r"\s+", " ", stripped) + " " + re.sub(r"\s+", " ", colophon_text)


def test_reg_modal_content_unharmed(index_html, parent_built):
    # REG-01: モーダルの既存内容（根拠・Record 表・引用）が親状態スナップショットと同一
    parent_index = (parent_built / "index.html").read_text(encoding="utf-8")
    # ダイアログ id は市場キー付き（stock-<市場>-<ティッカー>）なので末尾の
    # ティッカーで対応付ける
    current = dict(re.findall(
        r'<dialog[^>]*id="stock-[a-z]+-([a-z]+)"[^>]*>(.*?)</dialog>', index_html, flags=re.S))
    parent = dict(re.findall(
        r'<dialog[^>]*id="stock-[a-z]+-([a-z]+)"[^>]*>(.*?)</dialog>', parent_index, flags=re.S))
    assert set(current) == set(parent)  # dialog 総数・対応ティッカー不変
    for ticker, seg in current.items():
        assert _normalized_without_chart(seg) == \
            _normalized_without_chart(_apply_issue50(parent[ticker])), ticker


def test_reg_detail_content_unharmed(detail_html, parent_built):
    # REG-02: 詳細ページの既存内容（指標表・純利益履歴・レーダー・引用）が無傷
    # Issue #38 で基準番号が振り直されたため、現行ビルド側だけ番号を旧番号に
    # 戻してから比べる（番号・並び以外が変わっていないことの担保は維持する）
    parent_detail = (parent_built / "stocks" / "ibm.html").read_text(encoding="utf-8")
    assert _normalized_without_chart(_undo_renumber38(detail_html)) == \
        _normalized_without_chart(_apply_issue50(parent_detail))
    shape = re.search(r'<polygon class="radar-shape" points="([^"]+)"', detail_html)
    assert shape and len(shape.group(1).split()) == 6  # レーダーは6頂点のまま


def test_reg_noscript_has_no_chart_duplicate(index_html):
    # REG-03: noscript 側に図の複製や専用分岐が増えていない
    blocks = re.findall(r"<noscript>(.*?)</noscript>", index_html, flags=re.S)
    assert blocks
    for b in blocks:
        assert "chart-figure" not in b
    in_dialogs = sum(
        dialog_segment(index_html, t).count('<figure class="chart-figure">')
        for t in passing_tickers()
    )
    assert in_dialogs == index_html.count('<figure class="chart-figure">') == 6


def test_reg_build_is_deterministic(built, tmp_path):
    # REG-04: 同一日内の2ビルドで図を含むページがバイト一致する
    out2 = tmp_path / "dist2"
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_site.py"),
         "--out", str(out2)],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, r.stderr
    for rel in ("index.html", "stocks/ibm.html"):
        assert (built / rel).read_bytes() == (out2 / rel).read_bytes(), rel


# 既存テスト test_build_site.test_v5_all_full_dates_are_iso と同じ非 ISO
# 完全日付パターン（同じ走査方法を再利用する。パターンの正例コントロール付き）。
_NON_ISO_DATE_PATTERNS = [
    r"(?:January|February|March|April|May|June|July|August|"
    r"September|October|November|December)\s+\d{1,2},?\s+\d{4}\b",
    r"\b\d{1,2}\s+(?:January|February|March|April|May|June|July|August|"
    r"September|October|November|December)\s+\d{4}\b",
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+\d{1,2},\s+\d{4}\b",
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+\d{1,2}\s+\d{4}\b",
    r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+\d{4}\b",
    r"\b\d{4}/\d{1,2}/\d{1,2}\b",
    r"\b\d{1,2}/\d{1,2}/\d{4}\b",
    r"\d{4}年\d{1,2}月\d{1,2}日",
    r"\b\d{4}\.\d{1,2}\.\d{1,2}\b",
    r"\b\d{4}-\d{1}-\d{1,2}\b",
    r"\b\d{4}-\d{2}-\d{1}\b",
]


def test_reg_bare_year_labels_are_not_full_dates(figures_by_ticker, index_html, detail_html):
    # REG-05: 年ラベルは裸の4桁年であり、完全な日付表記ではない。
    for ticker, fig in figures_by_ticker.items():
        years = re.findall(r'<text class="chart-year"[^>]*>(\d{4})</text>', fig)
        assert len(years) == 2 and all(re.fullmatch(r"\d{4}", y) for y in years), ticker
        assert not re.search(r"\d{4}-\d{2}-\d{2}", fig), ticker
    # 強化（レビュー指摘）: 設計の保証は「キャプション／裸の年がサイト全体の
    # ISO 日付規律を壊さない」こと。図セグメントだけでなく、生成ページ全体
    # （index・詳細）と全キャプションを、既存 ISO テストと同じ非 ISO 完全日付
    # パターンで走査し、チャート由来の非 ISO 日付文字列が無いことを確認する。
    for sample in ("December 4, 2026", "December 4 2026", "4 December 2026",
                   "Dec 4 2026", "4 Dec 2026", "december 4, 2026"):
        assert any(re.search(p, sample, flags=re.IGNORECASE)
                   for p in _NON_ISO_DATE_PATTERNS), sample
    captions = [caption_of(fig) for fig in figures_by_ticker.values()]
    assert captions
    for page_name, page in (("index", index_html), ("detail", detail_html),
                            *[(f"caption:{i}", c) for i, c in enumerate(captions)]):
        for pat in _NON_ISO_DATE_PATTERNS:
            m = re.search(pat, page, flags=re.IGNORECASE)
            assert m is None, (page_name, pat, m.group(0) if m else "")
    # キャプションの期間表記は「YYYY年からYYYY年。」の裸の年だけであり、
    # 年に月日が付いた完全日付の形にはなっていない
    for cap in captions:
        assert re.match(r"\d{4}年から\d{4}年。", cap), cap[:30]
        assert not re.search(r"\d{4}年\d", cap), cap[:30]
