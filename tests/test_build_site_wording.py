"""読者向けの文面に、研究側の用語や直訳調の語が出ないこと（Issue #54）。

対象は生成した両ページの本文・場面イラストの説明・代替テキスト。
手紙の英語の引用（blockquote）は原文なので対象外。用語表は docs/site.md。
"""
import html as html_mod
import importlib.util
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "build_site.py"

BANNED = (
    "窓", "通る", "通らない", "コホート", "混在", "超過成績", "勝ち数", "未判定",
    "事前登録", "有意性は主張", "ベンチマーク", "数値判定", "台帳", "判定ボックス",
    "この面", "モーダル", "研究紙", "銘柄ファイル", "記録上の", "シミュレーション",
    "通った", "通過", "通らなかった", "分位", "閾値", "判定不能",
)


def banned_hits(text):
    """禁止語とその前後。「窓口」などの普通の語は数えない。"""
    hits = {}
    for w in BANNED:
        m = re.search("窓(?![口辺際])" if w == "窓" else re.escape(w), text)
        if m:
            hits[w] = text[max(0, m.start() - 20):m.end() + 20]
    return hits


def reader_text(page):
    texts = re.findall(r'(?:alt|aria-label|title)="([^"]*)"', page)
    scenes = re.search(r"var SCENES = (\[.*?\]);", page, flags=re.S)
    if scenes:
        texts += [v for s in json.loads(scenes.group(1)) for v in s.values()]
    body = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", page, flags=re.S)
    # noscript 内の文は読者が読むので残る（上の置換は script / style だけ）
    body = re.sub(r"<blockquote>.*?</blockquote>", "", body, flags=re.S)
    texts.append(re.sub(r"<[^>]+>", "", body))
    return html_mod.unescape("\n".join(texts))


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    out = tmp_path_factory.mktemp("wording")
    subprocess.run([sys.executable, str(SCRIPT), "--out", str(out)],
                   cwd=ROOT, check=True, capture_output=True)
    return {p: (out / p).read_text(encoding="utf-8")
            for p in ("index.html", "stocks/ibm.html")}


@pytest.mark.parametrize("name", ["index.html", "stocks/ibm.html"])
def test_no_research_jargon_in_reader_text(pages, name):
    found = banned_hits(reader_text(pages[name]))
    assert not found, found


def test_banned_words_do_not_catch_ordinary_words():
    assert banned_hits("相談窓口は窓辺にある") == {}
    assert set(banned_hits("5年の窓で閾値を通過した")) == {"窓", "閾値", "通過"}


def test_reader_text_covers_scenes_alt_and_noscript(pages):
    # 検査対象の抽出が空振りしていないこと
    text = reader_text(pages["index.html"])
    for marker in ("ミスター・マーケット", "ペン画", "JavaScript が無効", "基準未達", "投資助言"):
        assert marker in text, marker


def test_verdict_words_are_translated_without_changing_the_data(pages):
    section = re.search(r'<section class="verdict".*?</section>', pages["index.html"], flags=re.S).group(0)
    words = re.findall(r'<td class="verdict-word">([^<]+)</td>', section)
    assert words == ["基準未達", "基準達成"]
    for marker in ("米国株", "日本株の検証ではありません。将来を保証しません。",
                   "S&amp;P500 配当込み", "統計的な有意性は確認していない", "26.5%", "生存者バイアス"):
        assert marker in section, marker


def load_build_site():
    spec = importlib.util.spec_from_file_location("build_site_wording", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("item,column,value", [
    ("window10", "n_wins", "5"),
    ("window5", "state", "通る"),
    ("window10", "state", "通らない"),
])
def test_build_stops_when_the_result_no_longer_matches_the_summary(item, column, value):
    mod = load_build_site()
    rows = mod.load_csv("prereg_simulation_verdict.csv")
    mod.verdict_box(rows)  # 変更前は通常どおり作れる
    for r in rows:
        if r["scope"] == "included" and r["item"] == item:
            r[column] = value
    with pytest.raises(ValueError):
        mod.verdict_box(rows)


@pytest.mark.parametrize("item,state", [("window5", "通る"), ("window10", "通らない")])
def test_build_stops_when_the_recalculated_verdict_changes(monkeypatch, item, state):
    mod = load_build_site()
    rows = mod.load_csv("prereg_simulation_verdict.csv")
    original = mod.load_csv

    def changed(name):
        data = original(name)
        if name == "prereg_simulation_verdict_listed_equity.csv":
            for r in data:
                if r["scope"] == "included" and r["item"] == item:
                    r["state"] = state
        return data

    monkeypatch.setattr(mod, "load_csv", changed)
    with pytest.raises(ValueError):
        mod.verdict_box(rows)


def verdict_html(pages):
    return re.search(r'<section class="verdict".*?</section>', pages["index.html"], flags=re.S).group(0)


def test_verdict_shows_win_rates(pages):
    assert re.findall(r"勝率(\d+)%", verdict_html(pages)) == ["64", "67"]


def test_verdict_text_matches_cohort_csv(pages):
    mod = load_build_site()
    section = verdict_html(pages)
    rows = [r for r in mod.load_csv("prereg_simulation_cohorts.csv")
            if r["version"] == "i" and r["status"] == "ok"]
    years = {w: sorted(int(r["cohort_year"]) for r in rows if r["window_years"] == w) for w in ("5", "10")}
    rate = {w: statistics.median(float(r["unjudged_rate"]) for r in rows if r["window_years"] == w)
            for w in ("5", "10")}
    assert (f"5年保有は{years['5'][0]}〜{years['5'][-1]}年、"
            f"10年保有は{years['10'][0]}〜{years['10'][-1]}年に投資を始めた分") in section
    assert (f"投資開始年ごとの中央値で、{years['5'][0]}〜{years['5'][-1]}年は{rate['5'] * 100:.1f}%、"
            f"10年保有の対象となる{years['10'][0]}〜{years['10'][-1]}年は{rate['10'] * 100:.1f}%") in section
    alt = {r["item"]: r for r in mod.load_csv("prereg_simulation_verdict_listed_equity.csv")
           if r["scope"] == "included"}
    assert f"開始年は{alt['window5']['n_valid']}のうち{alt['window5']['n_wins']}（判定は同じ）" in section
    assert "総資産20億ドル以上" in section and "借入の条件を適用していない" in section
