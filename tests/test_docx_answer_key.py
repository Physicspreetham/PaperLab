import io
import shutil
import xml.etree.ElementTree as ET
import zipfile

import pytest

from backend.routers.export import html_to_docx


@pytest.mark.skipif(not shutil.which("pandoc"), reason="Pandoc is required for Word export")
def test_answer_key_preserves_widths_and_does_not_indent_answers_as_options():
    columns = '<col style="width:8%"><col style="width:12%">' * 5
    html = f"""
    <table class="pl-key-table" style="width:100%">
      <colgroup>{columns}</colgroup>
      <tbody>
        <tr><td>Q5</td><td><p><b>5 A</b></p></td><td colspan="8"></td></tr>
        <tr><td>Q8</td><td><p>(A),(B),(C)</p></td><td>Q9</td>
          <td colspan="5"><span class="math inline">E_0=15.5</span></td>
          <td colspan="2"></td></tr>
      </tbody>
    </table>
    <p>A) Ordinary question option</p>
    """
    ns = {
        "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    }
    w = f"{{{ns['w']}}}"
    with zipfile.ZipFile(io.BytesIO(html_to_docx(html))) as docx:
        root = ET.fromstring(docx.read("word/document.xml"))
    table = root.find(".//w:tbl", ns)
    widths = [int(col.get(w + "w")) for col in table.findall("w:tblGrid/w:gridCol", ns)]
    assert len(widths) == 10
    assert widths[1] / widths[0] == pytest.approx(12 / 8, rel=0.01)  # wide enough for 3-digit question numbers
    assert widths == widths[:2] * 5
    assert [s.get(w + "val") for s in table.findall(".//w:gridSpan", ns)] == ["8", "5", "2"]
    assert table.find(".//m:oMath", ns) is not None
    assert not table.findall(".//w:pStyle[@w:val='QOpt']", ns)
    assert root.find(".//w:pStyle[@w:val='QOpt']", ns) is not None
    texts = [t.text for t in table.findall(".//w:t", ns) if t.text != "\u200b"]
    assert texts == ["Q5", "5 A", "Q8", "(A),(B),(C)", "Q9"]
