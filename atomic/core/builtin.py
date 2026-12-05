"""The starting set of core tools: files, app tables, fetch, notifications."""
from __future__ import annotations

import asyncio
import base64
import difflib
import mimetypes
import os
import platform
import shutil
import sys
import time
from datetime import timedelta
from pathlib import Path

import httpx

from .. import config
from . import documents, ocr
from .errors import Denied, ToolError
from .notify import notify_owner
from .registry import CoreTool

_STARTED_MONO = time.monotonic()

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
    # top: nothing above this folder is shared, so there is nowhere to go up to
    try:
        top = p.parent == p or not _path(ctx, str(p.parent))
    except Denied:
        top = True
    return {"path": str(p), "items": items, "top": top}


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


async def fs_mkdir(ctx, path: str) -> dict:
    p = _path(ctx, path)
    if p.exists():
        raise ToolError(f"{p} already exists.")
    p.mkdir(parents=True, exist_ok=True)
    return {"created": str(p)}


# doc: PDF, Office, OpenDocument and CSV files

async def doc_read(ctx, path: str) -> dict:
    p = _path(ctx, path)
    if not p.is_file():
        raise ToolError(f"{p} is not a file.")
    doc = await asyncio.to_thread(documents.parse, p)
    return {"path": str(p), "size": p.stat().st_size, **doc}


async def doc_ocr(ctx, path: str) -> dict:
    p = _path(ctx, path)
    if not p.is_file():
        raise ToolError(f"{p} is not a file.")
    return {"path": str(p), **await asyncio.to_thread(ocr.read, p)}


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
    app = ctx.app.id if ctx.app else None
    sent = await notify_owner(ctx.core.bus, title, text, app=app)
    ctx.core.bus.publish("notification", title=title, text=text, app=app)
    return {"system": sent}


def _secret_path(args: dict, ctx) -> dict:
    from .shell import SECRET_PATHS
    p = str(args.get("path") or "")
    if SECRET_PATHS.search(p) or SECRET_PATHS.search(str(Path(p).expanduser())):
        return {"class": "approve", "reason": "It is a folder with keys or credentials.", "warnings": ["reads keys or credentials"]}
    return {"class": "read", "reason": "", "warnings": []}


# telemetry

def _table_exists(db, name: str) -> bool:
    return bool(db.q("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)))


def _memory_mb() -> float:
    """Memory in use now: the footprint Activity Monitor shows on macOS, RSS on Linux, 0 where unknown."""
    try:
        if sys.platform == "darwin":
            import ctypes
            info = (ctypes.c_uint64 * 32)()   # rusage_info_v0: a 16 byte id, then counters; the 8th is the footprint
            if ctypes.CDLL(None).proc_pid_rusage(os.getpid(), 0, ctypes.byref(info)):
                return 0.0
            used = info[9]
        else:
            used = int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        return round(used / (1024 * 1024), 1)
    except Exception:
        return 0.0


def _latency_summary(rows: list[dict]) -> dict:
    if not rows:
        return {"count": 0, "errors": 0, "avg_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0, "total_tokens": 0, "avg_tps": 0.0, "max_tps": 0.0}
    durs = sorted(float(r["duration_ms"] or 0.0) for r in rows)
    errs = sum(1 for r in rows if not r["ok"])
    p95_idx = min(len(durs) - 1, max(0, int(0.95 * (len(durs) - 1))))
    toks = sum(int(r.get("tokens") or 0) for r in rows)
    tps_vals = [float(r["tok_per_sec"]) for r in rows if (r.get("tok_per_sec") or 0) > 0]
    return {
        "count": len(durs),
        "errors": errs,
        "avg_ms": round(sum(durs) / len(durs), 1),
        "p95_ms": round(durs[p95_idx], 1),
        "max_ms": round(durs[-1], 1),
        "total_tokens": toks,
        "avg_tps": round(sum(tps_vals) / len(tps_vals), 1) if tps_vals else 0.0,
        "max_tps": round(max(tps_vals), 1) if tps_vals else 0.0,
    }


def _model_events(events: list[dict], model: str) -> list[dict]:
    """The model's own calls, and the tool and MCP calls made in a run while it was the one answering.

    events are newest first. Tool rows do not name a model, so each belongs to the last model call of its run.
    """
    answering: dict[str, str] = {}
    mine = []
    for ev in reversed(events):
        run = ev["run_id"]
        if ev["kind"] == "model":
            answering[run] = ev["name"]
            name = ev["name"]
        else:
            name = answering.get(run) if run else None
        if name == model:
            mine.append(ev)
    return mine[::-1]


async def telemetry_snapshot(ctx, model: str = "") -> dict:
    db = ctx.core.db
    now_dt = ctx.core.now()
    now_ts = now_dt.timestamp()

    conv_row = db.q("SELECT COUNT(*) AS n FROM conversations")
    conversations = conv_row[0]["n"] if conv_row else 0

    role_rows = db.q("SELECT role, COUNT(*) AS n FROM messages GROUP BY role")
    by_role = {r["role"]: r["n"] for r in role_rows}
    total_messages = sum(by_role.values())

    # 7-day message activity buckets (oldest -> newest)
    daily = []
    start_day = (now_dt - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    day_ts_start = start_day.timestamp()
    recent_msgs = db.q("SELECT created FROM messages WHERE created >= ?", (day_ts_start,))
    if model:   # for one model the chart counts its calls: messages do not record which model wrote them
        recent_msgs = db.q("SELECT ts AS created FROM telemetry_events WHERE kind='model' AND name=? AND ts >= ?",
                           (model, day_ts_start))
    counts_by_day: dict[str, int] = {}
    for m in recent_msgs:
        day_key = now_dt.fromtimestamp(m["created"], now_dt.tzinfo).strftime("%Y-%m-%d")
        counts_by_day[day_key] = counts_by_day.get(day_key, 0) + 1
    for offset in range(7):
        d = start_day + timedelta(days=offset)
        key = d.strftime("%Y-%m-%d")
        daily.append({"date": key, "label": d.strftime("%a"), "count": counts_by_day.get(key, 0)})

    app_rows = db.q("SELECT app, COUNT(*) AS n FROM app_data GROUP BY app ORDER BY n DESC")
    app_data = {r["app"]: r["n"] for r in app_rows}

    timers = db.q("SELECT COUNT(*) AS n FROM timers")[0]["n"] if _table_exists(db, "timers") else 0
    memory_facts = db.q("SELECT COUNT(*) AS n FROM memory")[0]["n"] if _table_exists(db, "memory") else 0

    jobs = {"total": 0, "ok": 0, "error": 0}
    if _table_exists(db, "job_runs"):
        for r in db.q("SELECT status, COUNT(*) AS n FROM job_runs GROUP BY status"):
            st = r["status"]
            jobs["total"] += r["n"]
            if st in ("ok", "success"):
                jobs["ok"] += r["n"]
            elif st in ("error", "failed"):
                jobs["error"] += r["n"]

    home = config.home()
    db_file = home / "atomic.db"
    db_size_kb = round(db_file.stat().st_size / 1024, 1) if db_file.is_file() else 0.0
    try:
        du = shutil.disk_usage(home if home.exists() else Path.home())
        disk = {
            "total_gb": round(du.total / (1024 ** 3), 1),
            "free_gb": round(du.free / (1024 ** 3), 1),
            "used_pct": round((du.used / du.total) * 100, 1) if du.total else 0.0,
        }
    except Exception:
        disk = {"total_gb": 0.0, "free_gb": 0.0, "used_pct": 0.0}

    try:
        load_avg = [round(x, 2) for x in os.getloadavg()]
    except (AttributeError, OSError):
        load_avg = []

    events = db.q(
        "SELECT id,ts,kind,name,target,run_id,conversation,ok,duration_ms,tokens,tok_per_sec,detail FROM telemetry_events ORDER BY id DESC LIMIT 500"
    ) if _table_exists(db, "telemetry_events") else []

    # Every model seen, for the picker, whichever one is selected.
    models = sorted({ev["name"] for ev in events if ev["kind"] == "model"})
    if model:
        events = _model_events(events, model)

    by_kind: dict[str, list[dict]] = {"model": [], "tool": [], "mcp": []}
    tool_groups: dict[str, list[dict]] = {}
    mcp_server_groups: dict[str, list[dict]] = {}
    mcp_tool_groups: dict[tuple[str, str], list[dict]] = {}
    model_groups: dict[tuple[str, str], list[dict]] = {}

    for ev in events:
        k = ev["kind"]
        if k in by_kind:
            by_kind[k].append(ev)
        if k == "tool":
            tool_groups.setdefault(ev["name"], []).append(ev)
        elif k == "mcp":
            srv_name = ev["target"] or "mcp"
            mcp_server_groups.setdefault(srv_name, []).append(ev)
            mcp_tool_groups.setdefault((srv_name, ev["name"]), []).append(ev)
        elif k == "model":
            model_groups.setdefault((ev["name"], ev["target"]), []).append(ev)

    by_tool = [
        {"name": name, **_latency_summary(grp)}
        for name, grp in sorted(tool_groups.items(), key=lambda x: -len(x[1]))[:15]
    ]
    mcp_servers = [
        {"target": srv_name, **_latency_summary(grp)}
        for srv_name, grp in sorted(mcp_server_groups.items(), key=lambda x: -len(x[1]))
    ]
    mcp_tools = [
        {"target": srv_name, "name": tname, **_latency_summary(grp)}
        for (srv_name, tname), grp in sorted(mcp_tool_groups.items(), key=lambda x: -len(x[1]))[:15]
    ]
    by_model = [
        {"name": mname, "target": tgt, **_latency_summary(grp)}
        for (mname, tgt), grp in sorted(model_groups.items(), key=lambda x: -len(x[1]))
    ]
    traces = [
        {
            "id": ev["id"],
            "ts": ev["ts"],
            "kind": ev["kind"],
            "name": ev["name"],
            "target": ev["target"],
            "run_id": ev["run_id"],
            "ok": bool(ev["ok"]),
            "duration_ms": round(float(ev["duration_ms"] or 0.0), 1),
            "tokens": int(ev.get("tokens") or 0),
            "tok_per_sec": round(float(ev.get("tok_per_sec") or 0.0), 1),
            "detail": ev["detail"],
        }
        for ev in events[:30]
    ]

    return {
        "timestamp": now_dt.isoformat(),
        "now_epoch": round(now_ts, 3),
        "system": {
            "os": platform.system(),
            "arch": platform.machine(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count() or 1,
            "load_avg": load_avg,
            "memory_mb": _memory_mb(),
            "uptime_seconds": int(max(0, time.monotonic() - _STARTED_MONO)),
            "disk": disk,
        },
        "storage": {
            "db_size_kb": db_size_kb,
            "app_data": app_data,
            "memory_facts": memory_facts,
            "timers": timers,
        },
        "activity": {
            "conversations": conversations,
            "messages": total_messages,
            "by_role": by_role,
            "daily_7d": daily,
            "jobs": jobs,
        },
        "latency": {k: _latency_summary(v) for k, v in by_kind.items()},
        "by_tool": by_tool,
        "by_mcp": {"servers": mcp_servers, "tools": mcp_tools},
        "by_model": by_model,
        "model": model,
        "models": models,
        "traces": traces,
        "apps": sorted(ctx.core.apps.keys()),
    }


async def ui_open(ctx, panel: str, params: dict) -> dict:
    ctx.core.ui.show(panel, params)
    return {"opened": panel}


def register(reg) -> None:
    # Only changes what is on screen, so it never needs a card.
    reg.add(CoreTool("ui.open", "read", ui_open, describe="Show an item in {panel}", limits=("panel",)))
    # Reads of credential folders (.ssh, .aws, keys) ask first: classify makes every other read a plain read.
    reg.add(CoreTool("fs.read", "write", fs_read, describe="Read {path}", limits=("path",), untrusted=True, classify=_secret_path))
    reg.add(CoreTool("fs.list", "write", fs_list, describe="List {path}", limits=("path",), classify=_secret_path))
    reg.add(CoreTool("doc.read", "write", doc_read, describe="Read {path}", limits=("path",), untrusted=True, classify=_secret_path))
    reg.add(CoreTool("doc.ocr", "write", doc_ocr, describe="Read the words in {path}", limits=("path",), untrusted=True, classify=_secret_path))
    reg.add(CoreTool("fs.search", "read", fs_search, describe="Search files for {query}", limits=("path",), untrusted=True))
    reg.add(CoreTool("fs.write", "write", fs_write, describe="Write {path}", limits=("path",), detail=fs_write_detail))
    reg.add(CoreTool("fs.move", "write", fs_move, describe="Move {path} to {to}", limits=("path", "to")))
    reg.add(CoreTool("fs.delete", "delete", fs_delete, describe="Move {path} to the trash", limits=("path",)))
    reg.add(CoreTool("fs.mkdir", "write", fs_mkdir, describe="Create folder {path}", limits=("path",)))
    reg.add(CoreTool("db.get", "read", db_get))
    reg.add(CoreTool("db.query", "read", db_query))
    reg.add(CoreTool("db.put", "write", db_put, reversible=True, describe="Save {key} in {table}"))
    reg.add(CoreTool("db.delete", "write", db_delete, reversible=True, describe="Delete {key} from {table}"))
    reg.add(CoreTool("cache.get", "read", cache_get))
    reg.add(CoreTool("cache.put", "read", cache_put))   # read: it changes nothing the owner sees
    reg.add(CoreTool("net.fetch", "read", net_fetch, describe="Fetch {url}", limits=("url",), untrusted=True))
    reg.add(CoreTool("notify", "write", notify, reversible=True, describe="Notify: {title}"))
    reg.add(CoreTool("telemetry.snapshot", "read", telemetry_snapshot))
