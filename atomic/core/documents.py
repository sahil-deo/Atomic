"""Reading document formats into a small common shape the Files panel can draw and the agent can read.

    parse(path) -> {"kind": "pdf",    "pages": [text, ...], "page_count": n}
                   {"kind": "doc",    "blocks": [{"type": "h"|"p"|"li"|"table"|"image", ...}]}
                   {"kind": "slides", "slides": [{"title", "blocks", "notes"}]}
                   {"kind": "sheet",  "sheets": [{"name", "rows": [[str]], "truncated": bool}]}

Office and OpenDocument files are zips of XML, so the standard library is enough. PDFs use pypdfium2.
These show the content, not the exact page layout.
"""
from __future__ import annotations

import base64
import csv
import io
import posixpath
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

from .errors import ToolError

MAX_FILE = 50 * 1024 * 1024
MAX_MEMBER = 60 * 1024 * 1024        # one unpacked part of a zipped document
MAX_IMAGES = 8 * 1024 * 1024         # pictures sent along with a document, in total
MAX_ROWS, MAX_COLS = 2000, 100
MAX_PAGES = 500

LEGACY = {".xls": ".xlsx", ".ppt": ".pptx"}
EXTENSIONS = {".pdf", ".docx", ".odt", ".rtf", ".doc", ".pptx", ".odp", ".xlsx", ".xlsm", ".ods", ".csv", ".tsv", *LEGACY}

pdf_lock = threading.Lock()          # PDFium is not thread-safe


def supported(name: str) -> bool:
    return Path(name).suffix.lower() in EXTENSIONS


def parse(path: Path) -> dict:
    ext = path.suffix.lower()
    if ext in LEGACY:
        raise ToolError(f"The old {ext} format cannot be read. Save the file as {LEGACY[ext]} first.")
    reader = _READERS.get(ext)
    if reader is None:
        raise ToolError(f"{path.name} is not a document format that can be read.")
    if path.stat().st_size > MAX_FILE:
        raise ToolError(f"{path.name} is too large (limit is 50 MB).")
    try:
        return reader(path)
    except ToolError:
        raise
    except Exception as e:
        raise ToolError(f"Could not read {path.name}: it may be damaged or password protected ({type(e).__name__}).")


def to_text(doc: dict) -> str:
    """The same content as plain text, for the agent."""
    if doc["kind"] == "pdf":
        if len(doc["pages"]) == 1:
            return doc["pages"][0]
        return "\n\n".join(f"[page {n}]\n{t}" for n, t in enumerate(doc["pages"], 1) if t)
    if doc["kind"] == "doc":
        return _blocks_text(doc["blocks"])
    if doc["kind"] == "slides":
        out = []
        for n, s in enumerate(doc["slides"], 1):
            part = [f"[slide {n}] {s['title']}".rstrip(), _blocks_text(s["blocks"])]
            if s["notes"]:
                part.append("Notes: " + s["notes"])
            out.append("\n".join(p for p in part if p))
        return "\n\n".join(out)
    out = []
    for s in doc["sheets"]:
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerows(s["rows"])
        head = f"[sheet {s['name']}]\n" if s["name"] else ""
        out.append(head + buf.getvalue().rstrip("\n") + ("\n(more rows not shown)" if s["truncated"] else ""))
    return "\n\n".join(out)


def _blocks_text(blocks: list[dict]) -> str:
    out = []
    for b in blocks:
        if b["type"] == "table":
            out += [" | ".join(row) for row in b["rows"]]
        elif b["type"] == "li":
            out.append("- " + b["text"])
        elif b["type"] != "image":
            out.append(b["text"])
    return "\n".join(out)


# PDF

def _pdf(path: Path) -> dict:
    import pypdfium2 as pdfium
    with pdf_lock:
        pdf = pdfium.PdfDocument(path)
        try:
            count = len(pdf)
            pages = []
            for i in range(min(count, MAX_PAGES)):
                page = pdf[i]
                text = page.get_textpage().get_text_bounded()
                pages.append(text.replace("\r\n", "\n").replace("\r", "\n").strip())
                page.close()
        finally:
            pdf.close()
    return {"kind": "pdf", "pages": pages, "page_count": count}


# zipped XML helpers

def _local(el) -> str:
    return el.tag.rsplit("}", 1)[-1]


def _attr(el, name: str, default=None):
    """An attribute by local name, whatever its namespace."""
    for k, v in el.attrib.items():
        if k.rsplit("}", 1)[-1] == name:
            return v
    return default


def _find(el, name: str):
    return next((c for c in el.iter() if _local(c) == name), None)


def _all(el, name: str):
    return [c for c in el.iter() if _local(c) == name]


def _children(el, name: str):
    return [c for c in el if _local(c) == name]


class _Zip:
    def __init__(self, path: Path):
        self.z = zipfile.ZipFile(path)
        self.images_left = MAX_IMAGES

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.z.close()

    def has(self, name: str) -> bool:
        return name in self.z.namelist()

    def read(self, name: str) -> bytes:
        if self.z.getinfo(name).file_size > MAX_MEMBER:
            raise ToolError("This document is too large to open.")
        return self.z.read(name)

    def xml(self, name: str):
        return ET.fromstring(self.read(name))

    def rels(self, part: str) -> dict[str, tuple[str, str]]:
        """Relationship id -> (type, member name) for one part of an Office file."""
        folder, base = posixpath.split(part)
        name = posixpath.join(folder, "_rels", base + ".rels")
        if not self.has(name):
            return {}
        out = {}
        for r in self.xml(name):
            target = r.get("Target", "")
            if r.get("TargetMode") != "External":
                target = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
            out[r.get("Id")] = (r.get("Type", "").rsplit("/", 1)[-1], target)
        return out

    def image(self, name: str) -> dict | None:
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                ".webp": "image/webp"}.get(posixpath.splitext(name)[1].lower())
        if not mime or not self.has(name):
            return None
        size = self.z.getinfo(name).file_size
        if size > self.images_left:
            return None
        self.images_left -= size
        return {"type": "image", "mime_type": mime, "base64": base64.b64encode(self.z.read(name)).decode("ascii")}


# Word

def _word_text(p) -> str:
    out = []
    for el in p.iter():
        tag = _local(el)
        if tag == "t":
            out.append(el.text or "")
        elif tag == "tab" and "val" not in [k.rsplit("}", 1)[-1] for k in el.attrib]:
            out.append("\t")
        elif tag in ("br", "cr"):
            out.append("\n")
    return "".join(out).strip()


def _docx(path: Path) -> dict:
    blocks: list[dict] = []
    with _Zip(path) as z:
        part = "word/document.xml"
        rels = z.rels(part)

        def walk(el):
            for child in el:
                tag = _local(child)
                if tag == "p":
                    text = _word_text(child)
                    style = _find(child, "pStyle")
                    style = (_attr(style, "val", "") if style is not None else "").lower()
                    level = re.match(r"heading(\d)", style)
                    if text:
                        if level or style == "title":
                            blocks.append({"type": "h", "level": int(level[1]) if level else 1, "text": text})
                        else:
                            listed = _find(child, "numPr") is not None or style.startswith("list")
                            blocks.append({"type": "li" if listed else "p", "text": text})
                    for blip in _all(child, "blip"):
                        target = rels.get(_attr(blip, "embed"), ("", ""))[1]
                        if img := z.image(target):
                            blocks.append(img)
                elif tag == "tbl":
                    rows = [["\n".join(t for p in _all(c, "p") if (t := _word_text(p))) for c in _children(r, "tc")]
                            for r in _children(child, "tr")]
                    blocks.append({"type": "table", "rows": rows[:MAX_ROWS]})
                elif tag in ("body", "sdt", "sdtContent", "customXml"):
                    walk(child)

        walk(z.xml(part))
    return {"kind": "doc", "blocks": blocks}


# PowerPoint

def _drawing_paragraphs(el) -> list[str]:
    out = []
    for p in _all(el, "p"):
        text = "".join((c.text or "") if _local(c) == "t" else "\n" if _local(c) == "br" else "" for c in p.iter()).strip()
        if text:
            out.append(text)
    return out


def _placeholder(shape) -> str:
    ph = _find(shape, "ph")
    return "" if ph is None else ph.get("type", "body")


def _pptx(path: Path) -> dict:
    slides = []
    with _Zip(path) as z:
        main = "ppt/presentation.xml"
        rels = z.rels(main)
        for ref in _all(z.xml(main), "sldId"):
            rid = next((v for k, v in ref.attrib.items() if k.endswith("}id")), None)
            part = rels[rid][1]
            srels = z.rels(part)
            title, blocks, notes = "", [], ""

            def walk(el):
                nonlocal title
                for child in el:
                    tag = _local(child)
                    if tag == "sp":
                        lines = _drawing_paragraphs(child)
                        kind = _placeholder(child)
                        if kind in ("title", "ctrTitle") and not title:
                            title = " ".join(lines)
                        elif kind not in ("sldNum", "dt", "ftr"):
                            blocks.extend({"type": "li" if kind in ("body", "obj") else "p", "text": t} for t in lines)
                    elif tag == "graphicFrame":
                        for tbl in _all(child, "tbl"):
                            blocks.append({"type": "table", "rows": [
                                [" ".join(_drawing_paragraphs(c)) for c in _children(r, "tc")] for r in _children(tbl, "tr")]})
                    elif tag == "pic":
                        blip = _find(child, "blip")
                        if blip is not None and (img := z.image(srels.get(_attr(blip, "embed"), ("", ""))[1])):
                            blocks.append(img)
                    elif tag in ("cSld", "spTree", "grpSp"):
                        walk(child)

            walk(z.xml(part))
            for kind, target in srels.values():
                if kind == "notesSlide" and z.has(target):
                    notes = "\n".join(t for sp in _all(z.xml(target), "sp") if _placeholder(sp) == "body"
                                      for t in _drawing_paragraphs(sp))
            slides.append({"title": title, "blocks": blocks, "notes": notes})
    return {"kind": "slides", "slides": slides}


# spreadsheets

def _sheet(name: str, rows: list[list[str]], truncated: bool) -> dict:
    while rows and not any(rows[-1]):
        rows.pop()
    return {"name": name, "rows": rows, "truncated": truncated}


def _column(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


def _date_style(num_fmt: int, custom: dict[int, str]) -> bool:
    if 14 <= num_fmt <= 22 or 45 <= num_fmt <= 47:
        return True
    code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", custom.get(num_fmt, "")).lower()
    return any(c in code for c in "ydhs")


def _excel_date(value: str, mac1904: bool) -> str:
    n = float(value)
    when = (datetime(1904, 1, 1) if mac1904 else datetime(1899, 12, 30)) + timedelta(seconds=round(n * 86400))
    if n < 1:
        return when.strftime("%H:%M")
    return when.strftime("%Y-%m-%d" if n == int(n) else "%Y-%m-%d %H:%M")


def _number(value: str) -> str:
    try:
        n = float(value)
    except ValueError:
        return value
    return str(int(n)) if n.is_integer() and abs(n) < 1e15 else f"{n:.12g}"


def _xlsx(path: Path) -> dict:
    sheets = []
    with _Zip(path) as z:
        main = "xl/workbook.xml"
        book, rels = z.xml(main), z.rels(main)
        shared = []
        if z.has("xl/sharedStrings.xml"):
            for si in _children(z.xml("xl/sharedStrings.xml"), "si"):
                parts = _children(si, "t") + [t for r in _children(si, "r") for t in _children(r, "t")]
                shared.append("".join(t.text or "" for t in parts))
        dates: set[int] = set()
        if z.has("xl/styles.xml"):
            styles = z.xml("xl/styles.xml")
            custom = {int(f.get("numFmtId")): f.get("formatCode", "") for f in _all(styles, "numFmt")}
            xfs = _find(styles, "cellXfs")
            for i, xf in enumerate(_children(xfs, "xf") if xfs is not None else []):
                if _date_style(int(xf.get("numFmtId", 0)), custom):
                    dates.add(i)
        pr = _find(book, "workbookPr")
        mac1904 = pr is not None and pr.get("date1904") in ("1", "true")

        for s in _all(book, "sheet"):
            rid = next((v for k, v in s.attrib.items() if k.endswith("}id")), None)
            rows: list[list[str]] = []
            truncated = False
            for row in _all(z.xml(rels[rid][1]), "row"):
                number = int(row.get("r") or len(rows) + 1)
                if number > MAX_ROWS:
                    truncated = True
                    break
                rows.extend([] for _ in range(number - len(rows)))
                cells = rows[number - 1]
                for c in _children(row, "c"):
                    col = _column(c.get("r", "")) if c.get("r") else len(cells)
                    if col >= MAX_COLS:
                        truncated = True
                        continue
                    kind = c.get("t", "n")
                    v = _find(c, "v")
                    v = None if v is None else v.text or ""
                    if kind == "inlineStr":
                        text = "".join(t.text or "" for t in _all(c, "t"))
                    elif not v:
                        f = _find(c, "f")
                        text = "=" + f.text if f is not None and f.text else ""
                    elif kind == "s":
                        text = shared[int(v)]
                    elif kind == "b":
                        text = "TRUE" if v == "1" else "FALSE"
                    elif kind == "n":
                        text = _excel_date(v, mac1904) if int(c.get("s", 0)) in dates else _number(v)
                    else:
                        text = v
                    cells.extend("" for _ in range(col + 1 - len(cells)))
                    cells[col] = text
            sheets.append(_sheet(s.get("name", ""), rows, truncated))
    return {"kind": "sheet", "sheets": sheets}


def _csv(path: Path) -> dict:
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1252", errors="replace")
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    if delimiter == ",":
        first = text.split("\n", 1)[0]
        delimiter = max(",;\t|", key=first.count)
    rows, truncated = [], False
    csv.field_size_limit(10_000_000)
    for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
        if len(rows) >= MAX_ROWS:
            truncated = True
            break
        truncated = truncated or len(row) > MAX_COLS
        rows.append(row[:MAX_COLS])
    return {"kind": "sheet", "sheets": [_sheet("", rows, truncated)]}


# OpenDocument

def _odf_text(el) -> str:
    out = []

    def walk(node):
        tag = _local(node)
        if tag == "s":
            out.append(" " * min(int(_attr(node, "c", 1)), 100))
        elif tag == "tab":
            out.append("\t")
        elif tag == "line-break":
            out.append("\n")
        elif tag in ("annotation", "note"):
            pass
        else:
            out.append(node.text or "")
            for child in node:
                walk(child)
                out.append(child.tail or "")

    walk(el)
    return "".join(out).strip()


def _odf_table(table) -> tuple[list[list[str]], bool]:
    rows: list[list[str]] = []
    truncated, blank_rows = False, 0
    for row in _all(table, "table-row"):
        cells: list[str] = []
        blank_cells = 0
        for c in row:
            if _local(c) not in ("table-cell", "covered-table-cell"):
                continue
            repeat = int(_attr(c, "number-columns-repeated", 1))
            text = "\n".join(_odf_text(p) for p in _children(c, "p"))
            if not text:
                blank_cells += repeat
                continue
            cells += [""] * min(blank_cells, MAX_COLS) + [text] * min(repeat, MAX_COLS)
            blank_cells = 0
        repeat = int(_attr(row, "number-rows-repeated", 1))
        if not cells:
            blank_rows += repeat        # sheets end in a million empty rows: keep them only if data follows
            continue
        new = [[] for _ in range(min(blank_rows, MAX_ROWS))] + [cells[:MAX_COLS] for _ in range(min(repeat, MAX_ROWS))]
        blank_rows = 0
        truncated = truncated or len(cells) > MAX_COLS or len(rows) + len(new) > MAX_ROWS
        rows += new[: MAX_ROWS - len(rows)]
    return rows, truncated


def _ods(path: Path) -> dict:
    with _Zip(path) as z:
        root = z.xml("content.xml")
        return {"kind": "sheet", "sheets": [_sheet(_attr(t, "name", ""), *_odf_table(t)) for t in _all(root, "table")]}


def _odf_blocks(el, z: _Zip, blocks: list[dict], listed: bool = False) -> None:
    for child in el:
        tag = _local(child)
        if tag == "h":
            blocks.append({"type": "h", "level": int(_attr(child, "outline-level", 1)), "text": _odf_text(child)})
        elif tag == "p":
            if text := _odf_text(child):
                blocks.append({"type": "li" if listed else "p", "text": text})
            for image in _all(child, "image"):
                if img := z.image(_attr(image, "href", "")):
                    blocks.append(img)
        elif tag == "table":
            blocks.append({"type": "table", "rows": _odf_table(child)[0]})
        elif tag == "image":
            if img := z.image(_attr(child, "href", "")):
                blocks.append(img)
        elif tag != "notes":
            _odf_blocks(child, z, blocks, listed or tag == "list")


def _odt(path: Path) -> dict:
    blocks: list[dict] = []
    with _Zip(path) as z:
        _odf_blocks(_find(z.xml("content.xml"), "body"), z, blocks)
    return {"kind": "doc", "blocks": blocks}


def _odp(path: Path) -> dict:
    slides = []
    with _Zip(path) as z:
        for page in _all(z.xml("content.xml"), "page"):
            title, blocks = "", []
            for child in page:
                if _local(child) == "notes":
                    continue
                if _attr(child, "class") == "title" and not title:
                    title = " ".join(_odf_text(p) for p in _all(child, "p"))
                else:
                    _odf_blocks([child], z, blocks)
            notes = "\n".join(t for n in _children(page, "notes") for p in _all(n, "p") if (t := _odf_text(p)))
            slides.append({"title": title, "blocks": blocks, "notes": notes})
    return {"kind": "slides", "slides": slides}


# RTF and the old Word format

_RTF = re.compile(r"\\([a-z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\([^a-z])|([{}])|[\r\n]+|([^\\{}\r\n]+)")
_RTF_SKIP = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "header", "footer", "object", "listtable", "themedata"}
_RTF_CHARS = {"par": "\n", "line": "\n", "row": "\n", "sect": "\n", "tab": "\t", "cell": "\t", "emdash": "—", "endash": "–",
              "bullet": "•", "lquote": "‘", "rquote": "’", "ldblquote": "“", "rdblquote": "”"}


def _rtf(path: Path) -> dict:
    out: list[str] = []
    stack: list[bool] = []
    skip, fallback = False, 0
    for word, num, hexa, symbol, brace, text in _RTF.findall(path.read_bytes().decode("latin-1")):
        if brace == "{":
            stack.append(skip)
        elif brace == "}":
            skip = stack.pop() if stack else False
        elif symbol == "*":
            skip = True
        elif word in _RTF_SKIP:
            skip = True
        elif skip:
            continue
        elif word == "u" and num:
            out.append(chr(int(num) % 65536))
            fallback = 1                     # the character that follows is a stand-in for old readers
        elif word in _RTF_CHARS:
            out.append(_RTF_CHARS[word])
        elif hexa:
            if fallback:
                fallback = 0
            else:
                out.append(bytes.fromhex(hexa).decode("cp1252", errors="replace"))
        elif symbol in ("\\", "{", "}"):
            out.append(symbol)
        elif symbol in ("\n", "\r"):
            out.append("\n")
        elif symbol == "~":
            out.append(" ")
        elif text:
            out.append(text[fallback:])
            fallback = 0
    return _paragraphs("".join(out))


def _doc(path: Path) -> dict:
    if sys.platform != "darwin" or not shutil.which("textutil"):
        raise ToolError("The old .doc format can only be read on macOS. Save the file as .docx first.")
    r = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(path)], capture_output=True, timeout=60, check=True)
    return _paragraphs(r.stdout.decode("utf-8", errors="replace"))


def _paragraphs(text: str) -> dict:
    return {"kind": "doc", "blocks": [{"type": "p", "text": t.strip()} for t in text.split("\n") if t.strip()]}


_READERS = {".pdf": _pdf, ".docx": _docx, ".pptx": _pptx, ".xlsx": _xlsx, ".xlsm": _xlsx, ".csv": _csv, ".tsv": _csv,
            ".ods": _ods, ".odt": _odt, ".odp": _odp, ".rtf": _rtf, ".doc": _doc}
