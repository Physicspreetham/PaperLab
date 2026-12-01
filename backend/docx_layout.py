"""Word layout fixes applied to pandoc's .docx (document.xml) after conversion.

1. Figures: stay inline (pandoc's own layout) unless the options column leaves
   a blank strip beside them. Then the figure floats there, right aligned with
   square wrapping, anchored in the first option paragraph.
2. Answer key table: exact table and cell widths (twips), with a wider
   question-number column, so Word does not re-fit the columns.
3. Figure alt text: pandoc copies the whole data: URI into `descr`, doubling
   the file size; replace it with a short description.
"""
from __future__ import annotations

import io
import re
import zipfile

EMU_IN = 914400
TEXT_W = 11906 - 2 * 1008  # twips: A4 minus the 0.7in margins in docx_reference.SECT_PR

# Floating figure limits (inches) and spacing around it.
FLOAT_MAX_W = 2.6
FLOAT_MAX_H = 2.8
GAP_L = 137160  # EMU between the text and the figure (0.15in)
GAP_B = 45720
MIN_FIG_H = 0.8  # inches; a smaller strip beside the options is not worth a floating figure
SPILL = 1.3  # the figure may run slightly past the last option (text below wraps around it)
OPT_MAX_CHARS = 40  # longer options would wrap around the figure awkwardly

LINE_IN = 0.27  # 13pt text at 1.5 line spacing

# Answer key: 5 (number, answer) pairs; number column is 8% of the text width, answer 12%.
KEY_NUM = round(TEXT_W * 0.08)
KEY_ANS = round(TEXT_W * 0.12)
KEY_CELL_MARGIN = 60


_BLOCK = re.compile(r"\s*(?:<w:tbl>.*?</w:tbl>|<w:p>.*?</w:p>|<w:p [^>]*>.*?</w:p>)", re.S)
_STYLE = re.compile(r'<w:pStyle w:val="([^"]+)"')


def _text_len(xml: str) -> int:
    return sum(len(t) for t in re.findall(r"<(?:w|m):t(?:\s[^>]*)?>([^<]*)</(?:w|m):t>", xml))


def _style(xml: str) -> str | None:
    m = _STYLE.search(xml)
    return m.group(1) if m else None


class _Block:
    __slots__ = ("lead", "xml", "kind", "style", "chars", "drawing")

    def __init__(self, xml: str):
        self.lead = xml[: len(xml) - len(xml.lstrip())]  # whitespace between blocks, kept verbatim
        xml = self.xml = xml.lstrip()
        self.kind = "tbl" if xml.startswith("<w:tbl>") else "p"
        self.style = _style(xml) if self.kind == "p" else None
        self.chars = max(0, _text_len(xml)) if self.kind == "p" else 0
        self.drawing = self.kind == "p" and "<w:drawing>" in xml


# ---- figures ---------------------------------------------------------------

_EXTENT = re.compile(r'<wp:extent cx="(\d+)" cy="(\d+)"\s*/>')


def _float_run(run_xml: str, serial: int, max_h: float = FLOAT_MAX_H, side: bool = True) -> tuple[str, float] | None:
    """Rewrite a pandoc inline picture run as a right-floating anchor.

    Returns (run xml, figure height in inches) or None when it is not a plain inline picture.
    """
    m = re.search(r"<wp:inline[^>]*>(.*?)</wp:inline>", run_xml, re.S)
    if not m or run_xml.count("<w:drawing>") != 1:
        return None
    inner = m.group(1)
    ext = _EXTENT.search(inner)
    docpr = re.search(r"<wp:docPr [^>]*/>", inner)
    graphic = re.search(r"<a:graphic[ >].*</a:graphic>", inner, re.S)
    if not (ext and docpr and graphic):
        return None
    cx, cy = int(ext.group(1)), int(ext.group(2))
    scale = min(1.0, FLOAT_MAX_W * EMU_IN / cx, max_h * EMU_IN / cy) if side else 1.0
    ncx, ncy = max(1, round(cx * scale)), max(1, round(cy * scale))
    g = graphic.group(0)
    # The picture's own frame must match the layout extent or Word distorts it.
    g = re.sub(r'(<a:ext cx=")\d+(" cy=")\d+(")', rf"\g<1>{ncx}\g<2>{ncy}\g<3>", g, count=1)
    fcpr = re.search(r"<wp:cNvGraphicFramePr>.*?</wp:cNvGraphicFramePr>", inner, re.S)
    align = "right" if side else "center"
    wrap = '<wp:wrapSquare wrapText="left"/>' if side else "<wp:wrapTopAndBottom/>"
    anchor = (
        f'<wp:anchor distT="0" distB="{GAP_B}" distL="{GAP_L}" distR="0" simplePos="0" '
        f'relativeHeight="{251658240 + serial}" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="0">'
        '<wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="margin"><wp:align>{align}</wp:align></wp:positionH>'
        '<wp:positionV relativeFrom="paragraph"><wp:posOffset>0</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{ncx}" cy="{ncy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/>'
        f'{wrap}'
        f'{docpr.group(0)}{fcpr.group(0) if fcpr else "<wp:cNvGraphicFramePr/>"}{g}</wp:anchor>'
    )
    return f"<w:r><w:drawing>{anchor}</w:drawing></w:r>", ncy / EMU_IN


def _option_run(blocks: list, i: int) -> list[int]:
    """Consecutive one-per-line option paragraphs right after (else right before) figure i."""
    def run(rng):
        got = []
        for k in rng:
            nb = blocks[k]
            if nb.kind != "p" or nb.style != "QOpt" or nb.drawing or nb.chars > OPT_MAX_CHARS:
                break
            got.append(k)
        return got

    after = run(range(i + 1, len(blocks)))
    if after:
        return after
    return run(range(i - 1, -1, -1))[::-1]


STATEMENT_TAIL = {None, "QItemCont", "QSubCont", "BodyText", "FirstParagraph", "Compact"}


def _figures_after_statement(blocks: list) -> list:
    """A figure goes after the whole problem statement: lines that follow it in the
    source (before the options / next question) are moved above it."""
    out, i = [], 0
    while i < len(blocks):
        b = blocks[i]
        if b.style == "QFig" and b.drawing:
            figs = [b]
            j = i + 1
            while j < len(blocks) and blocks[j].style == "QFig" and blocks[j].drawing:
                figs.append(blocks[j])
                j += 1
            tail = []
            while j < len(blocks) and blocks[j].kind == "p" and not blocks[j].drawing and blocks[j].style in STATEMENT_TAIL:
                tail.append(blocks[j])
                j += 1
            out.extend(tail + figs)
            i = j
        else:
            out.append(b)
            i += 1
    return out


def float_figures(doc_xml: str) -> str:
    """Figures stay inline, except where the options column leaves a blank strip
    beside them: then the figure sits there (right aligned, text wrapping left)."""
    start = doc_xml.index("<w:body>") + len("<w:body>")
    end = doc_xml.rindex("<w:sectPr")
    head, body, tail = doc_xml[:start], doc_xml[start:end], doc_xml[end:]
    blocks = [_Block(m.group(0)) for m in _BLOCK.finditer(body)]
    consumed = "".join(b.lead + b.xml for b in blocks)
    if body[: len(consumed)] != consumed or body[len(consumed):].strip():  # unexpected markup: leave the document alone
        return doc_xml
    tail = body[len(consumed):] + tail
    blocks = _figures_after_statement(blocks)

    out: list[_Block | None] = list(blocks)
    used: set[int] = set()
    serial = 0
    for i, b in enumerate(blocks):
        if b.style != "QFig" or not b.drawing:
            continue
        opts = _option_run(blocks, i)
        gap_h = len(opts) * LINE_IN  # inches of blank strip beside the options
        beside = bool(opts) and opts[0] not in used and gap_h >= MIN_FIG_H
        run = re.search(r"<w:r>(?:(?!</w:r>).)*<w:drawing>.*?</w:drawing>.*?</w:r>", b.xml, re.S)
        if not run:
            continue
        serial += 1
        floated = _float_run(run.group(0), serial, max_h=gap_h * SPILL, side=beside)
        if not floated:
            continue
        new_run, _ = floated
        if not beside:
            # No gap: same place and size as before (after the full statement, before the options),
            # but a floating object the user can drag/rewrap in Word. It is anchored in the next
            # paragraph, so no empty paragraph is left under the picture.
            nxt = blocks[i + 1] if i + 1 < len(blocks) else None
            if nxt and nxt.kind == "p" and not nxt.drawing and nxt.style in ("QOpt", "QOptRow") and (i + 1) not in used:
                a = nxt
                ppr = re.match(r"(<w:p[^>]*>)(<w:pPr>.*?</w:pPr>)?", a.xml, re.S)
                a.xml = a.xml[: ppr.end()] + new_run + a.xml[ppr.end():]
                used.add(i + 1)
                rest = b.xml.replace(run.group(0), "", 1)
                out[i] = None if not re.search(r"<w:t[ >]|<m:oMath", rest) else _Block(rest)
            else:
                b.xml = b.xml.replace(run.group(0), new_run, 1)
            continue
        a = blocks[opts[0]]
        ppr = re.match(r"(<w:p[^>]*>)(<w:pPr>.*?</w:pPr>)?", a.xml, re.S)
        a.xml = a.xml[: ppr.end()] + new_run + a.xml[ppr.end():]
        used.add(opts[0])
        rest = b.xml.replace(run.group(0), "", 1)
        out[i] = None if not re.search(r"<w:t[ >]|<m:oMath", rest) else _Block(rest)
    new_body = "".join(x.lead + x.xml for x in out if x is not None)
    return head + new_body + tail


# ---- answer key table ------------------------------------------------------

def _key_table(tbl: str) -> str:
    grid = re.findall(r'<w:gridCol w:w="(\d+)"', tbl)
    look = re.search(r'<w:tblLook [^>]*w:firstRow="(\d)"', tbl)
    if len(grid) != 10 or (look and look.group(1) == "1"):
        return tbl  # not the 10-column answer key
    cols = [KEY_NUM, KEY_ANS] * 5
    width = sum(cols)
    tbl = re.sub(r"<w:tblW [^>]*/>", f'<w:tblW w:w="{width}" w:type="dxa"/>', tbl, count=1)
    tbl = re.sub(r"<w:tblGrid>.*?</w:tblGrid>", "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{c}"/>' for c in cols) + "</w:tblGrid>", tbl, count=1, flags=re.S)
    mar = (f'<w:tblCellMar><w:top w:w="40" w:type="dxa"/><w:left w:w="{KEY_CELL_MARGIN}" w:type="dxa"/>'
           f'<w:bottom w:w="40" w:type="dxa"/><w:right w:w="{KEY_CELL_MARGIN}" w:type="dxa"/></w:tblCellMar>')
    tbl = re.sub(r"(<w:tblLayout [^>]*/>)", r"\1" + mar, tbl, count=1)

    def row(m: re.Match) -> str:
        pos = 0

        def cell(c: re.Match) -> str:
            nonlocal pos
            span = int((re.search(r'<w:gridSpan w:val="(\d+)"', c.group(0)) or [0, 1])[1])
            w = sum(cols[pos:pos + span])
            pos += span
            tcw = f'<w:tcW w:w="{w}" w:type="dxa"/>'
            x = c.group(0)
            if re.search(r"<w:tcW [^>]*/>", x):
                return re.sub(r"<w:tcW [^>]*/>", tcw, x, count=1)
            if "<w:tcPr>" in x:
                return x.replace("<w:tcPr>", "<w:tcPr>" + tcw, 1)
            if "<w:tcPr/>" in x or "<w:tcPr />" in x:
                return re.sub(r"<w:tcPr\s*/>", f"<w:tcPr>{tcw}</w:tcPr>", x, count=1)
            return x.replace("<w:tc>", f"<w:tc><w:tcPr>{tcw}</w:tcPr>", 1)

        return re.sub(r"<w:tc>.*?</w:tc>", cell, m.group(0), flags=re.S)

    return re.sub(r"<w:tr[ >].*?</w:tr>", row, tbl, flags=re.S)


def fix_key_tables(doc_xml: str) -> str:
    return re.sub(r"<w:tbl>.*?</w:tbl>", lambda m: _key_table(m.group(0)), doc_xml, flags=re.S)


# ---- entry points ----------------------------------------------------------

def tidy_document(doc_xml: str) -> str:
    doc_xml = re.sub(r'(<pic:cNvPr [^>]*?)descr="data:[^"]*"', r'\1descr="Question figure"', doc_xml)
    doc_xml = re.sub(r'(<wp:docPr [^>]*?)descr="data:[^"]*"', r'\1descr="Question figure"', doc_xml)
    return fix_key_tables(float_figures(doc_xml))


def improve_layout(docx: bytes) -> bytes:
    zin = zipfile.ZipFile(io.BytesIO(docx))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                data = tidy_document(data.decode("utf-8")).encode("utf-8")
            zout.writestr(item, data)
    zin.close()
    return buf.getvalue()
