"""Files: browse, read, write, move, delete and search files in the shared folders and the project's folders."""
from __future__ import annotations

from datetime import datetime

from atomic.core.api import App, Tool, ToolError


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
    return {"folder": r["path"], "items": items, "count": len(r["items"])}


def render_list(result: dict, args: dict) -> str:
    if not result["items"]:
        return f"{result['folder']} is empty."
    lines = [f"- {i['name']}" + (f" ({i['size']})" if i["size"] else "") for i in result["items"][:60]]
    more = f"\n…and {result['count'] - 60} more." if result["count"] > 60 else ""
    return f"**{result['folder']}**\n" + "\n".join(lines) + more


async def read_file(h, path: str) -> dict:
    r = await h.call("fs.read", path=path)
    if r["binary"]:
        return {"path": r["path"], "binary": True, "size": _size(r["size"]), "note": "This is not a text file."}
    return {"path": r["path"], "text": r["text"], "size": _size(r["size"])}


async def write_file(h, path: str, text: str) -> dict:
    r = await h.call("fs.write", path=path, text=text)
    return {"written": r["path"], "size": _size(r["size"])}


async def move_file(h, path: str, to: str) -> dict:
    return await h.call("fs.move", path=path, to=to)


async def delete_file(h, path: str) -> dict:
    return await h.call("fs.delete", path=path)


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
    """Panel only: a file's text for the preview pane."""
    r = await h.call("fs.read", path=path, max_chars=200_000)
    if r["binary"]:
        raise ToolError("No preview: this is not a text file.")
    return r


APP = App(
    id="files",
    name="Files",
    icon="folder",
    description="Browse, read, write, move, delete and search your files.",
    keywords=("file", "files", "folder", "folders", "directory", "document", "documents", "txt", "pdf", "csv", "md", "path"),
    private=True,
    uses={"fs.list": {}, "fs.read": {}, "fs.write": {}, "fs.move": {}, "fs.delete": {}, "fs.search": {}},
    tools=[
        Tool("list_files", "List what is in a folder.", list_files, {"folder": {"type": "string", "description": "a folder path; empty for the main folder"}},
             render=render_list),
        Tool("read_file", "Read a text file.", read_file, {"path": {"type": "string"}}, ("path",)),
        Tool("write_file", "Write text to a file, creating or replacing it.", write_file,
             {"path": {"type": "string"}, "text": {"type": "string"}}, ("path", "text")),
        Tool("move_file", "Move or rename a file or folder.", move_file, {"path": {"type": "string"}, "to": {"type": "string"}}, ("path", "to")),
        Tool("delete_file", "Move a file or folder to the trash.", delete_file, {"path": {"type": "string"}}, ("path",)),
        Tool("search_files", "Find files by name, or by the words inside them.", search_files,
             {"query": {"type": "string"}, "folder": {"type": "string"}, "in_content": {"type": "boolean", "description": "also search inside files"}},
             ("query",), render=render_search),
        Tool("folders", "The folders the panel may show.", folders, model=False),
        Tool("preview", "A file's text for the preview.", preview, {"path": {"type": "string"}}, ("path",), model=False),
    ],
)
