"""読者向けの文面に、研究側の用語や直訳調の語が出ないこと（Issue #54）。

対象は生成した両ページの本文・場面イラストの説明・代替テキスト。
手紙の英語の引用（blockquote）は原文なので対象外。用語表は docs/site.md。
"""
import html as html_mod
import json
import re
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
)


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
    text = reader_text(pages[name])
    found = {w: text[max(0, text.index(w) - 20):text.index(w) + 20] for w in BANNED if w in text}
    assert not found, found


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


def test_build_stops_when_the_result_no_longer_matches_the_summary():
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_site_wording", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rows = mod.load_csv("prereg_simulation_verdict.csv")
    for r in rows:
        if r["scope"] == "included" and r["item"] == "window10":
            r["n_wins"] = "5"
    with pytest.raises(ValueError):
        mod.verdict_box(rows)
