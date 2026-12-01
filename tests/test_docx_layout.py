"""Word export layout: figures float beside the question text; the key table has fixed widths."""
import base64
import io
import re
import shutil
import zipfile
from xml.etree import ElementTree as ET

import pytest
from PIL import Image

from backend.routers.export import html_to_docx

pytestmark = pytest.mark.skipif(not shutil.which("pandoc"), reason="Pandoc is required for Word export")

STEM = "A cylindrical adiabatic container of total volume is divided into two equal parts by a conducting piston. Find the final temperature of the gas when it is slowly compressed to half its volume."
SHORT = "".join(f"<p>{c}) {v} J</p>" for c, v in zip("ABCD", ("100", "500/3", "250", "150")))


def _img(w_px, h_px):
    buf = io.BytesIO()
    Image.new("RGB", (w_px, h_px), "white").save(buf, "PNG")
    uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    return f'<p><img src="{uri}" width="{w_px}"></p>'


def _doc(html):
    with zipfile.ZipFile(io.BytesIO(html_to_docx(html))) as z:
        for name in z.namelist():
            if name.endswith((".xml", ".rels")):
                ET.fromstring(z.read(name))  # every part must stay valid XML
        return z.read("word/document.xml").decode("utf-8")


def _styles(xml):
    return re.findall(r'<w:pStyle w:val="([^"]+)"', xml)


LONG_OPTS = "".join(f"<p>{c}) {v}</p>" for c, v in zip("ABCD", ("100", "500/3", "250", "150")))
# Options with long text are laid out one per line (QOpt); short ones share a row (QOptRow).
LINE_OPTS = "".join(f"<p>{c}) option {c} with a few more words</p>" for c in "ABCDEF")


def test_figure_goes_in_the_gap_beside_one_per_line_options():
    xml = _doc(f'<ol start="1"><li><p>{STEM}</p></li></ol>{_img(240, 110)}{LINE_OPTS}')
    assert xml.count("<wp:anchor") == 1 and "<wp:inline" not in xml
    assert '<wp:wrapSquare wrapText="left"' in xml and "<wp:align>right</wp:align>" in xml
    assert "QFig" not in _styles(xml)  # the centred figure line is gone
    anchor = xml[xml.index("<wp:anchor"):xml.index("</wp:anchor>")]
    ext = re.search(r'<wp:extent cx="(\d+)" cy="(\d+)"', anchor).groups()
    assert re.search(rf'<a:ext cx="{ext[0]}" cy="{ext[1]}"', anchor)  # picture frame matches layout
    # anchored in the first option, not in the stem
    assert xml.index("<wp:anchor") > xml.index("option A") - 2000 and xml.index("<wp:anchor") < xml.index("option A")


def test_figure_with_no_gap_is_a_floating_object_in_the_same_place():
    for opts in (SHORT, "<p>A) one</p><p>B) two</p>"):
        xml = _doc(f'<ol start="3"><li><p>{STEM}</p></li></ol>{_img(250, 240)}{opts}')
        assert xml.count("<wp:anchor") == 1 and "<wp:inline" not in xml
        assert "<wp:wrapTopAndBottom/>" in xml and "<wp:align>center</wp:align>" in xml
        assert "QFig" not in _styles(xml)  # no empty paragraph left under the picture
        assert xml.index("<wp:anchor") > xml.index("slowly compressed")  # after the full statement
        assert xml.index("<wp:anchor") < xml.index("one") if "one" in opts else True  # before the options


def test_statement_text_after_the_figure_moves_above_it():
    for opts in (SHORT, LINE_OPTS):
        xml = _doc(f'<ol start="1"><li><p>Stem one.</p>{_img(240, 110)}<p>Which of the following is correct?</p></li></ol>{opts}')
        text_end = xml.index("Which of the following is correct?")
        assert xml.index("<wp:anchor") > text_end or xml.index("<wp:inline") > text_end  # diagram after the whole statement
        assert xml.index("<wp:anchor") < xml.index("100") if "<wp:anchor" in xml else True


def test_figure_alt_text_is_not_the_whole_image():
    xml = _doc(f'<ol start="1"><li><p>{STEM}</p></li></ol>{_img(240, 110)}{LINE_OPTS}')
    assert "descr=\"data:" not in xml


def test_answer_key_has_exact_widths_and_wide_number_columns():
    cols = '<col style="width:8%"><col style="width:12%">' * 5
    rows = "".join("<tr>" + "".join(f"<td>{n}</td><td>(A)</td>" for n in range(r, r + 5)) + "</tr>" for r in (1, 96))
    xml = _doc(f'<table class="pl-key-table"><colgroup>{cols}</colgroup><tbody>{rows}</tbody></table>')
    grid = [int(g) for g in re.findall(r'<w:gridCol w:w="(\d+)"', xml)]
    assert len(grid) == 10 and sum(grid) == 9890  # the full text width, in twips
    assert grid[0] >= 700  # fits "100." without Word re-fitting the column
    assert '<w:tblW w:w="9890" w:type="dxa"/>' in xml
    widths = [int(w) for w in re.findall(r'<w:tcW w:w="(\d+)" w:type="dxa"/>', xml)]
    assert widths == grid * 2  # every cell carries its width
