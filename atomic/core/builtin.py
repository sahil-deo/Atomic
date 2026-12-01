"""The starting set of core tools: files, app tables, fetch, notifications."""
from __future__ import annotations

import base64
import difflib
import mimetypes
import shutil
from pathlib import Path

import httpx

from .errors import ToolError
from .notify import send_notification
from .registry import CoreTool

MAX_READ = 400_000
MAX_BINARY_READ = 25 * 1024 * 1024


def _path(ctx, path: str) -> Path:
    return ctx.core.projects.check_path(ctx.project, path)


# fs

async def fs_read(ctx, path: str, max_chars: int = MAX_READ, encoding: str = "utf-8") -> dict:
    p = _path(ctx, path)
    if not p.is_file():
        raise ToolError(f"{p} is not a file.")
    size = p.stat().st_size
    if encoding == "base64":
        if size > MAX_BINARY_READ:
            raise ToolError(f"{p.name} is too large ({size} bytes; limit is 25 MB).")
        return {"path": str(p), "binary": True, "size": size,
                "base64": base64.b64encode(p.read_bytes()).decode("ascii"),
                "mime_type": mimetypes.guess_type(p.name)[0] or "application/octet-stream"}
    data = p.read_bytes()[: max_chars * 4]
    if b"\x00" in data[:4096]:
        return {"path": str(p), "binary": True, "size": size, "text": ""}
    text = data.decode("utf-8", errors="replace")[:max_chars]
    return {"path": str(p), "binary": False, "size": size, "text": text}


async def fs_list(ctx, path: str = "", pattern: str = "*", recursive: bool = False, limit: int = 500) -> dict:
    p = _path(ctx, path or ".")   # empty means the first allowed folder
    if not p.is_dir():
        raise ToolError(f"{p} is not a folder.")
    it = p.rglob(pattern) if recursive else p.glob(pattern)
    items = []
    for c in it:
        if c.name.startswith("."):
            continue
        try:
            st = c.stat()
        except OSError:
            continue
        items.append({"name": c.name, "path": str(c), "dir": c.is_dir(), "size": st.st_size, "modified": st.st_mtime})
        if len(items) >= limit:
            break
    items.sort(key=lambda i: (not i["dir"], i["name"].lower()))
    return {"path": str(p), "items": items}


SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".cache", "Library", "AppData", ".Trash"}


async def fs_search(ctx, query: str, path: str = "", content: bool = False, limit: int = 50) -> dict:
    """Files whose name (or, with content, whose text) contains the query. Skips hidden and build folders."""
    import os
    root = _path(ctx, path or ".")
    q = query.lower().strip()
    if not q:
        raise ToolError("Say what to search for.")
    hits, scanned = [], 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS]
        for f in files:
            if f.startswith("."):
                continue
            scanned += 1
            if scanned > 50_000:
                return {"path": str(root), "hits": hits, "note": "Stopped after 50,000 files; search a smaller folder."}
            fp = Path(dirpath) / f
            if q in f.lower():
                hits.append({"path": str(fp), "match": "name"})
            elif content:
                try:
                    if fp.stat().st_size > 1_000_000:
                        continue
                    with open(fp, "r", encoding="utf-8", errors="strict") as fh:
                        for n, line in enumerate(fh, 1):
                            if q in line.lower():
                                hits.append({"path": str(fp), "match": f"line {n}: {line.strip()[:160]}"})
                                break
                except (UnicodeDecodeError, OSError):
                    continue
            if len(hits) >= limit:
                return {"path": str(root), "hits": hits}
    return {"path": str(root), "hits": hits}


async def fs_write_detail(args: dict) -> dict:
    p = Path(args.get("path", "")).expanduser()
    if args.get("base64_data") is not None or args.get("encoding") == "base64":
        raw_len = len(str(args.get("base64_data") or args.get("text") or "")) * 3 // 4
        return {"diff": f"Binary file (~{raw_len} bytes) -> {p}", "new": not p.exists()}
    old = p.read_text("utf-8", errors="replace") if p.is_file() else ""
    diff = "".join(difflib.unified_diff(old.splitlines(True), str(args.get("text", "")).splitlines(True),
                                        fromfile=str(p) if old else "/dev/null", tofile=str(p)))
    return {"diff": diff[:20000] or "(no change)", "new": not p.exists()}


async def fs_write(ctx, path: str, text: str = "", encoding: str = "utf-8", base64_data: str | None = None) -> dict:
    p = _path(ctx, path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if base64_data is not None or encoding == "base64":
        raw = base64.b64decode(base64_data if base64_data is not None else text)
        p.write_bytes(raw)
    else:
        p.write_text(text, "utf-8")
    return {"path": str(p), "size": p.stat().st_size}


async def fs_move(ctx, path: str, to: str) -> dict:
    src, dst = _path(ctx, path), _path(ctx, to)
    if not src.exists():
        raise ToolError(f"{src} does not exist.")
    if dst.is_dir():
        dst = dst / src.name
    if dst.exists():
        raise ToolError(f"{dst} already exists.")
    shutil.move(str(src), str(dst))
    return {"from": str(src), "to": str(dst)}


async def fs_delete(ctx, path: str) -> dict:
    from send2trash import send2trash
    p = _path(ctx, path)
    if not p.exists():
        raise ToolError(f"{p} does not exist.")
    if p in [f.resolve() for f in ctx.folders()]:
        raise ToolError("A shared folder itself cannot be deleted.")
    send2trash(str(p))
    return {"trashed": str(p)}


# db: an app's own tables

def _app(ctx) -> str:
    if ctx.app is None:
        raise ToolError("Only apps have tables.")
    return ctx.app.id


async def db_get(ctx, table: str, key: str):
    return ctx.core.db.app_get(_app(ctx), table, key)


async def db_query(ctx, table: str, where: dict | None = None, limit: int = 1000) -> list[dict]:
    rows = []
    for k, v in ctx.core.db.app_query(_app(ctx), table):
        if where and not (isinstance(v, dict) and all(v.get(a) == b for a, b in where.items())):
            continue
        rows.append({"key": k, "value": v})
        if len(rows) >= limit:
            break
    return rows


async def db_put(ctx, table: str, key: str, value) -> dict:
    app = _app(ctx)
    db = ctx.core.db
    before = db.app_get(app, table, key)
    db.app_put(app, table, key, value)

    async def undo():
        if before is None:
            db.app_delete(app, table, key)
        else:
            db.app_put(app, table, key, before)
        ctx.core.bus.publish("app_data", app=app, table=table)

    label = (value.get("title") or value.get("text") or key) if isinstance(value, dict) else key
    ctx.add_undo(f"{'Changed' if before is not None else 'Added'} {str(label)[:60]}", undo)
    ctx.core.bus.publish("app_data", app=app, table=table)
    return {"key": key}


async def db_delete(ctx, table: str, key: str) -> dict:
    app = _app(ctx)
    db = ctx.core.db
    before = db.app_get(app, table, key)
    if before is None:
        raise ToolError(f"Nothing is stored under {key}.")
    db.app_delete(app, table, key)

    async def undo():
        db.app_put(app, table, key, before)
        ctx.core.bus.publish("app_data", app=app, table=table)

    label = (before.get("title") or before.get("text") or key) if isinstance(before, dict) else key
    ctx.add_undo(f"Deleted {str(label)[:60]}", undo)
    ctx.core.bus.publish("app_data", app=app, table=table)
    return {"deleted": key}


# cache: an app's own throwaway copies (fetched pages, lookups). Not a change the owner makes, so no card and no Undo.

async def cache_get(ctx, key: str, max_age: float | None = None):
    v = ctx.core.db.app_get(_app(ctx), "__cache__", key)
    if v is None:
        return None
    if max_age is not None and ctx.core.now().timestamp() - v["t"] > max_age:
        return None
    return v["value"]


async def cache_put(ctx, key: str, value) -> dict:
    ctx.core.db.app_put(_app(ctx), "__cache__", key, {"t": ctx.core.now().timestamp(), "value": value})
    return {"key": key}


# net

_http: httpx.AsyncClient | None = None


def http() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(timeout=httpx.Timeout(20, connect=8), follow_redirects=True,
                                  headers={"User-Agent": "Mozilla/5.0 (compatible; Atomic/0.1; personal assistant)"})
    return _http


async def net_fetch(ctx, url: str, method: str = "GET", headers: dict | None = None, body: str | None = None,
                    max_chars: int = 2_000_000) -> dict:
    if not url.startswith(("http://", "https://")):
        raise ToolError("Only http and https addresses can be fetched.")
    if method.upper() != "GET":
        raise ToolError("net.fetch only reads. Use a connector to change things on a service.")
    try:
        r = await http().request("GET", url, headers=headers or {})
    except httpx.HTTPError as e:
        raise ToolError(f"Could not fetch {url}: {type(e).__name__}.")
    return {"url": str(r.url), "status": r.status_code, "type": r.headers.get("content-type", ""),
            "text": r.text[:max_chars]}


# notify

async def notify(ctx, title: str, text: str = "") -> dict:
    sent = await send_notification(title, text)
    ctx.core.bus.publish("notification", title=title, text=text, app=ctx.app.id if ctx.app else None)
    return {"system": sent}


def _secret_path(args: dict, ctx) -> dict:
    from .shell import SECRET_PATHS
    p = str(args.get("path") or "")
    if SECRET_PATHS.search(p) or SECRET_PATHS.search(str(Path(p).expanduser())):
        return {"class": "approve", "reason": "It is a folder with keys or credentials.", "warnings": ["reads keys or credentials"]}
    return {"class": "read", "reason": "", "warnings": []}


def register(reg) -> None:
    # Reads of credential folders (.ssh, .aws, keys) ask first: classify makes every other read a plain read.
    reg.add(CoreTool("fs.read", "write", fs_read, describe="Read {path}", limits=("path",), untrusted=True, classify=_secret_path))
    reg.add(CoreTool("fs.list", "write", fs_list, describe="List {path}", limits=("path",), classify=_secret_path))
    reg.add(CoreTool("fs.search", "read", fs_search, describe="Search files for {query}", limits=("path",), untrusted=True))
    reg.add(CoreTool("fs.write", "write", fs_write, describe="Write {path}", limits=("path",), detail=fs_write_detail))
    reg.add(CoreTool("fs.move", "write", fs_move, describe="Move {path} to {to}", limits=("path", "to")))
    reg.add(CoreTool("fs.delete", "delete", fs_delete, describe="Move {path} to the trash", limits=("path",)))
    reg.add(CoreTool("db.get", "read", db_get))
    reg.add(CoreTool("db.query", "read", db_query))
    reg.add(CoreTool("db.put", "write", db_put, reversible=True, describe="Save {key} in {table}"))
    reg.add(CoreTool("db.delete", "write", db_delete, reversible=True, describe="Delete {key} from {table}"))
    reg.add(CoreTool("cache.get", "read", cache_get))
    reg.add(CoreTool("cache.put", "read", cache_put))   # read: it changes nothing the owner sees
    reg.add(CoreTool("net.fetch", "read", net_fetch, describe="Fetch {url}", limits=("url",), untrusted=True))
    reg.add(CoreTool("notify", "write", notify, reversible=True, describe="Notify: {title}"))
