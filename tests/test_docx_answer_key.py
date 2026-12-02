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


@pytest.mark.skipif(not shutil.which("pandoc"), reason="Pandoc is required for Word export")
def test_question_key_solution_bank_is_one_continuous_table():
    rows = "".join(
        f"<tr><td><p>{n}. Question {n}</p><p>A) one</p><p>B) two</p></td></tr>"
        f"<tr><td><p><strong>Key:</strong> A</p></td></tr>"
        f"<tr><td><p><strong>Solution:</strong></p><p>Because <span class=\"math inline\">x^2</span>.</p></td></tr>"
        for n in (1, 2, 3)
    )
    html = f'<table class="qks-table" border="1"><tbody>{rows}</tbody></table>'
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(html_to_docx(html))) as docx:
        root = ET.fromstring(docx.read("word/document.xml"))
    tables = root.findall(".//w:tbl", ns)
    assert len(tables) == 1
    trs = tables[0].findall("w:tr", ns)
    assert len(trs) == 9  # question, key, solution for each of 3 questions
    labels = ["".join(t.text or "" for t in tr.findall(".//w:t", ns)) for tr in trs]
    assert labels[1].startswith("Key:") and labels[2].startswith("Solution:")
    assert labels[4].startswith("Key:") and labels[8].startswith("Solution:")


@pytest.mark.skipif(not shutil.which("pandoc"), reason="Pandoc is required for Word export")
def test_old_style_font_switches_become_word_math_not_raw_dollar_text():
    tex = r"F_{\rm d} \cos \omega_{\rm d} t + {\bf v}"
    html = f'<p>Driving force <span class="math inline">{tex}</span> acts.</p>'
    ns = {
        "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "m": "http://schemas.openxmlformats.org/officeDocument/2006/math",
    }
    with zipfile.ZipFile(io.BytesIO(html_to_docx(html))) as docx:
        root = ET.fromstring(docx.read("word/document.xml"))
    assert root.find(".//m:oMath", ns) is not None
    text = "".join(t.text or "" for t in root.findall(".//w:t", ns))
    assert "$" not in text and "\rm" not in text
