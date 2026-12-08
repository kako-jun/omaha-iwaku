"""静的ファイルの参照に内容の版が付くこと（Issue #63）。"""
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
    assert mod.main(["--out", str(out), "--build-date", "2026-01-02"]) == 0
    return out


def references(out):
    """HTML（インライン JS の挿絵を含む）と CSS の url() にある静的ファイルの参照。"""
    page = (out / "index.html").read_text(encoding="utf-8")
    css = (out / "style.css").read_text(encoding="utf-8")
    found = re.findall(r'"([^"<>\s]+\.(?:css|js|webp|png|jpg|svg|ico|woff2)(?:\?[^"]*)?)"', page)
    # data URI（題字のマスク）と #id（SVG フィルタ）は、静的ファイルの参照ではない
    return found + [u for u in re.findall(r"url\(\s*[\"']?([^\"')]+)", css)
                    if not u.startswith(("data:", "#"))]


def versions(out):
    return dict(r.split("?v=") for r in references(out))


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return build(load(), tmp_path_factory.mktemp("bust"))


def test_every_reference_is_versioned_with_file_content(built):
    refs = references(built)
    for ref in refs:
        match = re.fullmatch(r"([^?]+)\?v=([0-9a-f]{8})", ref)
        assert match, ref
        data = (built / match[1]).read_bytes()
        assert match[2] == hashlib.sha256(data).hexdigest()[:8], ref
    # 出力した静的ファイルは、すべてどこかから版つきで参照されている
    files = {p.relative_to(built).as_posix() for p in built.rglob("*") if p.is_file()}
    assert {r.split("?")[0] for r in refs} == files - {"index.html", "_redirects"}


def test_scene_script_sources_are_versioned(built):
    page = (built / "index.html").read_text(encoding="utf-8")
    script = re.search(r"<script>(.*?)</script>", page, flags=re.S)[1]
    assert len(re.findall(r'"src": "assets/scene-\w+\.webp\?v=[0-9a-f]{8}"', script)) == 6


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
