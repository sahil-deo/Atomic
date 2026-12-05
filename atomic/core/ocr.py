"""OCR for pictures and scanned PDFs, with RapidOCR. Its models ship inside the package, so it works offline."""
from __future__ import annotations

import logging
import multiprocessing
import threading
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from . import documents
from .errors import ToolError

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
MAX_OCR_PAGES = 20          # about a second or more a page
MIN_PAGE_TEXT = 20          # a PDF page with less text than this is treated as a scan
IDLE_SECONDS = 180          # the helper is stopped after this long without use

_lock = threading.Lock()
_engine = None              # set only in the helper process
_worker: ProcessPoolExecutor | None = None
_idle: threading.Timer | None = None


def _recognize(image) -> str:
    """Runs in the helper process."""
    global _engine
    if _engine is None:     # imported and loaded on first use: it takes a moment
        from rapidocr import RapidOCR
        _engine = RapidOCR(params={"Global.log_level": "error"})
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
    result = _engine(image)
    if result.txts is None:
        return ""
    # Boxes on the same row of the picture belong on one line, left to right.
    rows: list[list] = []   # [middle, height, [(left, text)]]
    boxes = sorted(zip(result.boxes, result.txts), key=lambda b: float(b[0][:, 1].mean()))
    for box, text in boxes:
        middle, height = float(box[:, 1].mean()), float(box[:, 1].max() - box[:, 1].min())
        if rows and abs(middle - rows[-1][0]) < 0.5 * min(height, rows[-1][1]):
            rows[-1][2].append((float(box[:, 0].min()), text))
        else:
            rows.append([middle, height, [(float(box[:, 0].min()), text)]])
    return "\n".join("  ".join(t for _, t in sorted(words)) for _, _, words in rows)


def unload() -> None:
    """Stop the helper process, which is the only way to get the models' memory back."""
    global _worker
    with _lock:
        if _worker:
            _worker.shutdown()
            _worker = None


def recognize(image) -> str:
    """The text in an image (a path or a pixel array), one line of the picture per line.

    The models take hundreds of MB, so they run in a helper process that is stopped after IDLE_SECONDS without use.
    """
    global _worker, _idle
    with _lock:
        if _idle:
            _idle.cancel()
        if _worker is None:
            _worker = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
        try:
            return _worker.submit(_recognize, image).result()
        except BrokenProcessPool:
            _worker = None   # it crashed or was killed: the next picture starts a new one
            raise
        finally:
            _idle = threading.Timer(IDLE_SECONDS, unload)
            _idle.daemon = True
            _idle.start()


def read(path: Path) -> dict:
    """{"pages": [text, ...], "page_count": n}. PDF pages that already have text are not scanned again."""
    ext = path.suffix.lower()
    if ext != ".pdf" and ext not in IMAGE_EXTENSIONS:
        raise ToolError("OCR works on pictures (png, jpg, webp, tiff, bmp, gif) and PDFs.")
    if path.stat().st_size > documents.MAX_FILE:
        raise ToolError(f"{path.name} is too large (limit is 50 MB).")
    try:
        if ext != ".pdf":
            return {"pages": [recognize(str(path))], "page_count": 1}
        return _read_pdf(path)
    except ToolError:
        raise
    except Exception as e:
        raise ToolError(f"Could not read {path.name}: it may be damaged or password protected ({type(e).__name__}).")


def _read_pdf(path: Path) -> dict:
    import pypdfium2 as pdfium
    doc = documents.parse(path)
    pages, scanned = doc["pages"], 0
    for i, text in enumerate(pages):
        if len(text) >= MIN_PAGE_TEXT:
            continue
        if scanned == MAX_OCR_PAGES:
            pages[i] = text or f"(not scanned: only {MAX_OCR_PAGES} pages are scanned at a time)"
            continue
        scanned += 1
        with documents.pdf_lock:
            pdf = pdfium.PdfDocument(path)
            try:
                page = pdf[i]
                scale = min(200 / 72, 2500 / max(page.get_size()))
                pixels = page.render(scale=scale).to_numpy().copy()
                page.close()
            finally:
                pdf.close()
        pages[i] = recognize(pixels[:, :, :3]) or text
    return {"pages": pages, "page_count": doc["page_count"]}
