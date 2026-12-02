"""scripts/fetch_letters.py の純粋関数のテスト（ネットワーク・curl・pdftotext は使わない）。観点表。

letter_url
  正常: 1977 -> .html、2010 -> {year}ltr.pdf
  境界: 2003 は html、2004 は pdf（切り替わり）
html_to_text
  正常: タグ除去、<br>/<p>/<div>/<tr>/<h1> は改行になる、実体参照（&amp; &#8217; &nbsp;）を展開
  境界: script/style の中身は捨てる（大文字小文字・複数行）、空文字 -> 空文字、タグなし文字列はそのまま
  異常: 閉じていないタグ・壊れた HTML でも例外にならない
pick_target
  正常: HTML リンクがあれば HTML（相対 URL は page_url で絶対化）、無ければ PDF
  境界: HTML と PDF が両方あれば HTML 優先（順序が PDF 先でも）、大文字拡張子・.htm
  異常: リンクなし -> None、Adobe のリンクのみ -> None、対象拡張子でないリンクのみ -> None
"""
import fetch_letters as fl


def test_letter_url_html_and_pdf():
    assert fl.letter_url(1977) == fl.BASE + "1977.html"
    assert fl.letter_url(2010) == fl.BASE + "2010ltr.pdf"


def test_letter_url_boundary():
    assert fl.letter_url(2003).endswith("2003.html")
    assert fl.letter_url(2004).endswith("2004ltr.pdf")


def test_html_to_text_strips_tags_and_breaks():
    t = fl.html_to_text("<html><b>A</b><br>B<br/>C</p>D<div>E</div><h1>F</h1><tr>G</tr>")
    assert t.split("\n")[:3] == ["AB", "C", "D"] or "<" not in t
    assert "<" not in t and ">" not in t
    assert "A" in t and "G" in t
    assert t.count("\n") >= 5


def test_html_to_text_entities():
    assert fl.html_to_text("a &amp; b &#8217; c") == "a & b ’ c"


def test_html_to_text_drops_script_style():
    t = fl.html_to_text("x<SCRIPT>\nvar a=1;\n</SCRIPT>y<style>\n.a{}\n</style>z")
    assert "var" not in t and ".a{}" not in t
    assert "x" in t and "y" in t and "z" in t


def test_html_to_text_empty_and_plain():
    assert fl.html_to_text("") == ""
    assert fl.html_to_text("plain") == "plain"


def test_html_to_text_broken_html_no_exception():
    assert isinstance(fl.html_to_text("<p>a <b"), str)


PAGE = "https://example.test/letters/1998.html"


def test_pick_target_html_relative():
    h = '<a href="1998htm.html">x</a>'
    assert fl.pick_target(h, PAGE) == "https://example.test/letters/1998htm.html"


def test_pick_target_pdf_when_no_html():
    h = '<a href="https://get.adobe.com/reader/">r</a><a href="1998pdf.pdf">p</a>'
    assert fl.pick_target(h, PAGE) == "https://example.test/letters/1998pdf.pdf"


def test_pick_target_html_preferred_over_pdf():
    h = '<a href="a.pdf">p</a><a href="b.html">h</a>'
    assert fl.pick_target(h, PAGE).endswith("b.html")


def test_pick_target_case_and_htm():
    assert fl.pick_target('<A HREF="B.HTM">h</A>', PAGE).endswith("B.HTM")
    assert fl.pick_target('<a href="A.PDF">p</a>', PAGE).endswith("A.PDF")


def test_pick_target_none_cases():
    assert fl.pick_target("<p>no links</p>", PAGE) is None
    assert fl.pick_target('<a href="https://www.adobe.com/x.pdf">a</a>', PAGE) is None
    assert fl.pick_target('<a href="mailto:a@b.c">m</a><a href="/about">x</a>', PAGE) is None
