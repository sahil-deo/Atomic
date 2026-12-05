"""Reading PDFs, Office and OpenDocument files, spreadsheets and CSVs, through the Files app."""
from __future__ import annotations

import zipfile

import pytest

from atomic.core.errors import ToolError
from conftest import make_run

W = 'xmlns:w="w"'
A = 'xmlns:p="p" xmlns:a="a" xmlns:r="r"'
REL = '<Relationships><Relationship Id="rId1" Type="x/{}" Target="{}"/></Relationships>'
ODF = 'xmlns:office="o" xmlns:text="t" xmlns:table="tb"'


def make_zip(path, parts):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in parts.items():
            z.writestr(name, text)


def make_pdf(path, text):
    stream = f"BT /F1 18 Tf 20 100 Td ({text}) Tj ET" if text else ""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
               f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = "%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n"
    xref = "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"xref\n0 6\n0000000000 65535 f \n{xref}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF"
    path.write_bytes(out.encode("latin-1"))


async def read(srv, name):
    r, _ = await srv.core.call_app_tool("files", "read_file", {"path": name}, run=make_run(srv))
    return r


async def preview(srv, name):
    r, _ = await srv.core.call_app_tool("files", "preview", {"path": name}, run=make_run(srv), origin="owner")
    return r


async def test_pdf_text(srv, tmp_path):
    make_pdf(tmp_path / "shared" / "a.pdf", "Quarterly report")
    r = await read(srv, "a.pdf")
    assert r["pages"] == 1 and r["text"] == "Quarterly report"
    assert (await preview(srv, "a.pdf"))["kind"] == "pdf"


async def test_word_document(srv, tmp_path):
    body = (f'<w:document {W}><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Plan</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>Buy milk</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>k</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:t>v</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>')
    make_zip(tmp_path / "shared" / "a.docx", {"word/document.xml": body})
    assert (await read(srv, "a.docx"))["text"] == "Plan\nBuy milk\nk | v"
    assert (await preview(srv, "a.docx"))["blocks"][0] == {"type": "h", "level": 1, "text": "Plan"}


async def test_slide_deck_with_notes(srv, tmp_path):
    shape = '<p:sp><p:nvSpPr><p:nvPr><p:ph type="{}"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:r><a:t>{}</a:t></a:r></a:p></p:txBody></p:sp>'
    make_zip(tmp_path / "shared" / "a.pptx", {
        "ppt/presentation.xml": f'<p:presentation {A}><p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst></p:presentation>',
        "ppt/_rels/presentation.xml.rels": REL.format("slide", "slides/slide1.xml"),
        "ppt/slides/slide1.xml": f'<p:sld {A}><p:cSld><p:spTree>{shape.format("title", "Roadmap")}{shape.format("body", "Ship it")}</p:spTree></p:cSld></p:sld>',
        "ppt/slides/_rels/slide1.xml.rels": REL.format("notesSlide", "../notesSlides/n1.xml"),
        "ppt/notesSlides/n1.xml": f'<p:notes {A}>{shape.format("body", "smile")}</p:notes>',
    })
    assert (await read(srv, "a.pptx"))["text"] == "[slide 1] Roadmap\n- Ship it\nNotes: smile"


async def test_excel_values_dates_gaps_and_formulas(srv, tmp_path):
    make_zip(tmp_path / "shared" / "a.xlsx", {
        "xl/workbook.xml": '<workbook xmlns:r="r"><sheets><sheet name="Budget" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": REL.format("worksheet", "worksheets/sheet1.xml"),
        "xl/sharedStrings.xml": "<sst><si><t>Rent</t></si></sst>",
        "xl/styles.xml": '<styleSheet><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>',
        "xl/worksheets/sheet1.xml": '<worksheet><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" s="1"><v>46082</v></c></row>'
                                    '<row r="3"><c r="B3"><f>SUM(A1:A2)</f><v></v></c></row></sheetData></worksheet>',
    })
    sheet = (await preview(srv, "a.xlsx"))["sheets"][0]
    assert sheet["name"] == "Budget"
    assert sheet["rows"] == [["Rent", "", "2026-03-01"], [], ["", "=SUM(A1:A2)"]]


async def test_csv_and_open_document(srv, tmp_path):
    shared = tmp_path / "shared"
    (shared / "a.csv").write_text('name;qty\n"Apples; red";3\n')
    assert (await preview(srv, "a.csv"))["sheets"][0]["rows"] == [["name", "qty"], ["Apples; red", "3"]]
    cell = '<table:table-cell><text:p>{}</text:p></table:table-cell>'
    make_zip(shared / "a.ods", {"content.xml": f'<office:document-content {ODF}><table:table table:name="S"><table:table-row>{cell.format("x")}'
                                f'{cell.format("y")}</table:table-row><table:table-row table:number-rows-repeated="1048000"><table:table-cell/>'
                                '</table:table-row></table:table></office:document-content>'})
    assert (await preview(srv, "a.ods"))["sheets"][0]["rows"] == [["x", "y"]]
    make_zip(shared / "a.odt", {"content.xml": f'<office:document-content {ODF}><office:body><text:h>Title</text:h>'
                                '<text:p>one<text:s text:c="2"/>two</text:p></office:body></office:document-content>'})
    assert (await read(srv, "a.odt"))["text"] == "Title\none  two"


async def test_rtf(srv, tmp_path):
    (tmp_path / "shared" / "a.rtf").write_text(r"{\rtf1{\fonttbl{\f0 Arial;}}Caf\'e9\par second\\"[:-1] + "\nthird}")
    assert (await read(srv, "a.rtf"))["text"] == "Café\nsecond\nthird"


def draw(path, words):
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (900, 200), "white")
    ImageDraw.Draw(image).text((40, 60), words, font=ImageFont.load_default(size=56), fill="black")
    image.save(path)


async def test_ocr_of_a_picture_and_a_scanned_pdf(srv, tmp_path):
    shared = tmp_path / "shared"
    draw(shared / "a.png", "Invoice total 4821")
    draw(shared / "scan.pdf", "Signed by Sam")
    r, _ = await srv.core.call_app_tool("files", "ocr_file", {"path": "a.png"}, run=make_run(srv))
    assert "4821" in r["text"]
    # read_file falls back to OCR for a PDF with no text layer
    assert "Sam" in (await read(srv, "scan.pdf"))["text"]


async def test_ocr_keeps_a_pdfs_own_text_and_rejects_other_files(srv, tmp_path, monkeypatch):
    from atomic.core import ocr
    monkeypatch.setattr(ocr, "recognize", lambda image: pytest.fail("a page with text was scanned"))
    make_pdf(tmp_path / "shared" / "a.pdf", "This page already has its own text")
    (tmp_path / "shared" / "a.txt").write_text("x")
    r, _ = await srv.core.call_app_tool("files", "ocr_file", {"path": "a.pdf"}, run=make_run(srv))
    assert r["text"] == "This page already has its own text"
    with pytest.raises(ToolError, match="pictures"):
        await srv.core.call_app_tool("files", "ocr_file", {"path": "a.txt"}, run=make_run(srv))


@pytest.mark.parametrize("name,message", [("bad.docx", "damaged"), ("old.xls", ".xlsx")])
async def test_unreadable_files_say_what_to_do(srv, tmp_path, name, message):
    (tmp_path / "shared" / name).write_bytes(b"not a document")
    with pytest.raises(ToolError, match=message):
        await read(srv, name)
