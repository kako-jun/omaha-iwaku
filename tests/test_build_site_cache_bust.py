"""静的ファイルの名前に内容の版が入ること（Issue #63・#74）。"""
import hashlib
import importlib.util
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def load():
    spec = importlib.util.spec_from_file_location("build_site_bust", ROOT / "scripts" / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build(mod, out):
    assert mod.main(["--out", str(out), "--checked-date", "2026-01-02", "--updated-date", "2026-01-02"]) == 0
    return out


def stylesheet(out):
    [css] = out.glob("style.*.css")
    return css


def references(out):
    """HTML（インライン JS の挿絵を含む）と CSS の url() にある静的ファイルの参照。"""
    page = (out / "index.html").read_text(encoding="utf-8")
    css = stylesheet(out).read_text(encoding="utf-8")
    found = re.findall(r'"([^"<>\s]+\.(?:css|js|webp|png|jpg|svg|ico|woff2)(?:\?[^"]*)?)"', page)
    # data URI（題字のマスク）と #id（SVG フィルタ）は、静的ファイルの参照ではない
    return found + [u for u in re.findall(r"url\(\s*[\"']?([^\"')]+)", css)
                    if not u.startswith(("data:", "#"))]


def versions(out):
    """{版を除いた名前: 版}"""
    found = {}
    for ref in references(out):
        match = re.fullmatch(r"([^?]+)\.([0-9a-f]{8})(\.\w+)", ref)
        assert match, ref
        found[match[1] + match[3]] = match[2]
    return found


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return build(load(), tmp_path_factory.mktemp("bust"))


def static_files(out):
    files = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    return {f for f in files if not f.startswith("company/")} - {"index.html", "404.html", "_redirects"}


def test_every_reference_is_versioned_with_file_content(built):
    versions(built)  # すべての参照がファイル名に版を持ち、クエリは無い
    refs = references(built)
    for ref in refs:
        assert hashlib.sha256((built / ref).read_bytes()).hexdigest()[:8] == ref.split(".")[-2], ref
    # 出力した静的ファイルは、すべてどこかから参照されている（版なしの名前は出力しない）
    assert set(refs) == static_files(built)


def test_404_page_is_self_contained(built):
    # 404.html が無いと Cloudflare Pages は存在しないパスに index.html を 200 で返す（Issue #74）
    page = (built / "404.html").read_text(encoding="utf-8")
    assert re.findall(r'(?:href|src)="([^"]*)"', page) == ["/"]
    assert "url(" not in page and "<script" not in page


def test_rebuild_removes_old_static_files_only(tmp_path):
    out = tmp_path / "out"
    (out / "assets").mkdir(parents=True)
    old = ["style.css", "style.0123abcd.css", "counter.js", "assets/paper.webp", "assets/paper.0123abcd.webp"]
    keep = ["notes.txt", "style.backup.css", "assets/other.webp"]
    for name in old + keep:
        (out / name).write_bytes(b"x")
    build(load(), out)
    assert not [n for n in old if (out / n).exists()]
    assert all((out / n).exists() for n in keep)


def test_scene_script_sources_are_versioned(built):
    page = (built / "index.html").read_text(encoding="utf-8")
    script = re.search(r"<script>(.*?)</script>", page, flags=re.S)[1]
    assert len(re.findall(r'"src": "assets/scene-\w+\.[0-9a-f]{8}\.webp"', script)) == 6


def test_versions_are_deterministic(built, tmp_path):
    assert versions(build(load(), tmp_path)) == versions(built)


@pytest.mark.parametrize("changed, also", [
    ("assets/paper.webp", {"style.css"}),
    ("assets/scene-rail.webp", set()),
    ("style.css", set()),
    ("counter.js", set()),
])
def test_only_affected_versions_change(built, tmp_path, changed, also):
    src = tmp_path / "site"
    shutil.copytree(ROOT / "site", src)
    with open(src / changed, "ab") as f:
        f.write(b"\n")
    mod = load()
    mod.SITE_SRC = str(src)
    before, after = versions(built), versions(build(mod, tmp_path / "out"))
    assert {k for k in before if before[k] != after[k]} == {changed} | also
