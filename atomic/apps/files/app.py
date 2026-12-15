"""Files: browse, read, write, move, delete and search files in the shared folders and the project's folders."""
from __future__ import annotations

from datetime import datetime
from pathlib import PurePath

from atomic.core.api import DOCUMENT_EXTENSIONS as _DOC_EXTS
from atomic.core.api import OCR_IMAGE_EXTENSIONS, App, Tool, ToolError, document_text as to_text

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".avif"}
_VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v", ".ogv"}
_AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".opus"}
_MD_EXTS = {".md", ".markdown"}
_MIME_FALLBACK = {
    ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime", ".m4v": "video/mp4", ".ogv": "video/ogg",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".flac": "audio/flac", ".opus": "audio/opus", ".webp": "image/webp", ".avif": "image/avif", ".svg": "image/svg+xml",
}


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


async def list_files(h, folder: str = "") -> dict:
    r = await h.call("fs.list", path=folder)
    items = [{"name": i["name"] + ("/" if i["dir"] else ""), "size": None if i["dir"] else _size(i["size"]),
              "modified": datetime.fromtimestamp(i["modified"]).strftime("%Y-%m-%d %H:%M")} for i in r["items"][:200]]
    return {"folder": r["path"], "items": items, "count": len(r["items"]), "top": r["top"]}


def render_list(result: dict, args: dict) -> str:
    if not result["items"]:
        return f"{result['folder']} is empty."
    lines = [f"- {i['name']}" + (f" ({i['size']})" if i["size"] else "") for i in result["items"][:60]]
    more = f"\n…and {result['count'] - 60} more." if result["count"] > 60 else ""
    return f"**{result['folder']}**\n" + "\n".join(lines) + more


def _is_document(path: str) -> bool:
    return PurePath(path).suffix.lower() in _DOC_EXTS


async def ocr_file(h, path: str) -> dict:
    d = await h.call("doc.ocr", path=path)
    text = to_text({"kind": "pdf", "pages": d["pages"]}).strip()
    return {"path": d["path"], "text": text} if text else {"path": d["path"], "text": "", "note": "No words were found."}


def render_ocr(result: dict, args: dict) -> str:
    return result["text"] or result["note"]


async def read_file(h, path: str) -> dict:
    if PurePath(path).suffix.lower() in OCR_IMAGE_EXTENSIONS:
        return await ocr_file(h, path)
    if _is_document(path):
        d = await h.call("doc.read", path=path)
        if d["kind"] == "pdf" and not any(d["pages"]):   # a scan: there is no text to take out
            return await ocr_file(h, path)
        out = {"path": d["path"], "text": to_text(d), "size": _size(d["size"])}
        if "page_count" in d:
            out = {"path": d["path"], "pages": d["page_count"], **out}
        return out
    r = await h.call("fs.read", path=path)
    if r["binary"]:
        return {"path": r["path"], "binary": True, "size": _size(r["size"]), "note": "This is not a text file."}
    return {"path": r["path"], "text": r["text"], "size": _size(r["size"])}


async def open_file(h, path: str) -> dict:
    """Show a file's preview, or a folder's contents. A bare name is looked for in the shared folders."""
    want = path.strip().rstrip("/\\")
    if not want:
        raise ToolError("Say which file or folder.")
    full = PurePath(want)
    parent = str(full.parent) if str(full.parent) != "." else ""
    try:
        listing = await h.call("fs.list", path=parent)
        hit = next((i for i in listing["items"] if i["name"].lower() == full.name.lower()), None)
    except ToolError:
        hit = None
    if not hit:
        top = await h.call("fs.list", path="", recursive=True, limit=5000)
        items = [i for i in top["items"] if not _hidden(i["path"], top["path"])]
        q = full.name.lower()
        hit = next((i for i in items if i["name"].lower() == q), None) or next((i for i in items if q in i["name"].lower()), None)
        if not hit:
            raise ToolError(f"There is no file or folder called {path!r}.")
    params = {"folder": hit["path"], "file": None} if hit["dir"] else {"folder": str(PurePath(hit["path"]).parent), "file": hit["path"]}
    await h.call("ui.open", panel="files", params=params)
    return {"opened": hit["path"]}


def _hidden(path: str, root: str) -> bool:
    return any(p.startswith(".") or p in ("node_modules", "__pycache__", "venv") for p in PurePath(path).relative_to(root).parts)


def render_opened(result: dict, args: dict) -> str:
    return f"Opened {result['opened']}."


async def write_file(h, path: str, text: str) -> dict:
    r = await h.call("fs.write", path=path, text=text)
    return {"written": r["path"], "size": _size(r["size"])}


async def append_file(h, path: str, text: str) -> dict:
    """Add lines to the end of a text file, creating it if needed, without rewriting what is there."""
    if _is_document(path):
        raise ToolError("Only plain text files can be added to. Use write_file to make a new one.")
    try:
        r = await h.call("fs.read", path=path)
    except ToolError:
        r = None   # a new file; fs.write says so if the path is not allowed
    if r and r["binary"]:
        raise ToolError("This is not a text file.")
    old = r["text"] if r else ""
    new = (old if not old or old.endswith("\n") else old + "\n") + text + ("" if text.endswith("\n") else "\n")
    w = await h.call("fs.write", path=path, text=new)
    return {"appended": w["path"], "size": _size(w["size"])}


async def move_file(h, path: str, to: str) -> dict:
    return await h.call("fs.move", path=path, to=to)


async def delete_file(h, path: str) -> dict:
    return await h.call("fs.delete", path=path)


async def create_folder(h, path: str) -> dict:
    return await h.call("fs.mkdir", path=path)


async def search_files(h, query: str, folder: str = "", in_content: bool = False) -> dict:
    return await h.call("fs.search", query=query, path=folder, content=in_content)


def render_search(result: dict, args: dict) -> str:
    if not result["hits"]:
        return f"No files in {result['path']} match {args.get('query')!r}."
    lines = [f"- {x['path']}" + (f" ({x['match']})" if x["match"] != "name" else "") for x in result["hits"]]
    return "\n".join(lines) + (f"\n{result['note']}" if result.get("note") else "")


async def folders(h) -> list[str]:
    """Panel only: the folders this panel may show (the project's, or the shared ones)."""
    r = await h.call("fs.list", path="")
    return [r["path"]]


async def preview(h, path: str) -> dict:
    """Panel only: a file's text, markdown, document content, or base64 media for the preview pane."""
    ext = PurePath(path).suffix.lower()
    if ext in (".tif", ".tiff"):     # browsers cannot show these, so show their words
        return {"kind": "text", **await ocr_file(h, path)}
    if ext != ".pdf" and _is_document(path):
        d = await h.call("doc.read", path=path)
        return {**d, "size": _size(d["size"])}
    if ext in _IMAGE_EXTS or ext in _VIDEO_EXTS or ext in _AUDIO_EXTS or ext == ".pdf":
        r = await h.call("fs.read", path=path, encoding="base64")
        kind = (
            "image" if ext in _IMAGE_EXTS else
            "video" if ext in _VIDEO_EXTS else
            "audio" if ext in _AUDIO_EXTS else
            "pdf"
        )
        mime = _MIME_FALLBACK.get(ext) or r.get("mime_type") or "application/octet-stream"
        return {"kind": kind, "path": r["path"], "base64": r["base64"], "mime_type": mime, "size": _size(r["size"])}
    r = await h.call("fs.read", path=path, max_chars=200_000)
    if r["binary"]:
        raise ToolError("No preview: this file type is not supported.")
    kind = "markdown" if ext in _MD_EXTS else "text"
    return {"kind": kind, "path": r["path"], "text": r["text"], "size": _size(r["size"])}


APP = App(
    id="files",
    name="Files",
    icon="folder",
    description="Browse, read, write, move, delete and search your files, and get the words from scans.",
    keywords=("file", "files", "folder", "folders", "directory", "document", "documents", "txt", "pdf", "csv", "md", "path",
              "docx", "word", "xlsx", "excel", "spreadsheet", "pptx", "slides", "presentation",
              "ocr", "scan", "scanned", "screenshot"),
    private=True,
    uses={"ui.open": {"panel": ["files"]}, "fs.list": {}, "fs.read": {}, "doc.read": {}, "doc.ocr": {}, "fs.write": {}, "fs.move": {}, "fs.delete": {}, "fs.mkdir": {}, "fs.search": {}},
    tools=[
        Tool("list_files", "List what is in a folder.", list_files, {"folder": {"type": "string", "description": "a folder path; empty for the main folder"}},
             render=render_list),
        Tool("open_file", "Open one file or folder on screen in the Files panel.", open_file,
             {"path": {"type": "string", "description": "the path or file name"}}, ("path",), render=render_opened),
        Tool("read_file", "Read a text file, PDF, Word document, slide deck or spreadsheet.", read_file, {"path": {"type": "string"}}, ("path",)),
        Tool("ocr_file", "Get the words from a picture, screenshot or scanned PDF (OCR).", ocr_file,
             {"path": {"type": "string"}}, ("path",), render=render_ocr),
        Tool("write_file", "Write text to a file, creating or replacing it.", write_file,
             {"path": {"type": "string"}, "text": {"type": "string"}}, ("path", "text")),
        Tool("append_file", "Add text to the end of a text file, keeping what is there.", append_file,
             {"path": {"type": "string"}, "text": {"type": "string", "description": "the lines to add"}}, ("path", "text")),
        Tool("create_folder", "Create a new folder.", create_folder, {"path": {"type": "string"}}, ("path",)),
        Tool("move_file", "Move or rename a file or folder.", move_file, {"path": {"type": "string"}, "to": {"type": "string"}}, ("path", "to")),
        Tool("delete_file", "Move a file or folder to the trash.", delete_file, {"path": {"type": "string"}}, ("path",)),
        Tool("search_files", "Find files by name, or by the words inside them.", search_files,
             {"query": {"type": "string"}, "folder": {"type": "string"}, "in_content": {"type": "boolean", "description": "also search inside files"}},
             ("query",), render=render_search),
        Tool("folders", "The folders the panel may show.", folders, model=False),
        Tool("preview", "A file's text for the preview.", preview, {"path": {"type": "string"}}, ("path",), model=False),
    ],
)
