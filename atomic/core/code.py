"""Core tools for code: search inside files, find mistakes, and tidy up. None of them runs the code or a project's own tools."""
from __future__ import annotations

import ast
import asyncio
import json
import os
import re
import shutil
import sys
import tomllib
from pathlib import Path

from .builtin import SKIP_DIRS, _path, _secret_path
from .errors import ToolError
from .registry import CoreTool

MAX_FILE = 1_000_000
PYTHON = {".py", ".pyi"}
JAVASCRIPT = {".js", ".mjs", ".cjs"}


def _ruff() -> str | None:
    return shutil.which("ruff", path=str(Path(sys.executable).parent)) or shutil.which("ruff")


async def _run(args: list[str], text: str, cwd: Path) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(*args, cwd=str(cwd), stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(text.encode()), 15)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise ToolError("Checking this file took too long.")
    return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace")


def _read(p: Path) -> str:
    if not p.is_file():
        raise ToolError(f"{p} is not a file.")
    if p.stat().st_size > MAX_FILE:
        raise ToolError(f"{p.name} is too large for this.")
    return p.read_bytes().decode("utf-8", errors="replace")


def _search(root: Path, query: str, case: bool, regex: bool, limit: int) -> dict:
    try:
        find = re.compile(query if regex else re.escape(query), 0 if case else re.I)
    except re.error as e:
        raise ToolError(f"That pattern is not valid: {e}.")
    hits, files = [], 0
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (d.startswith(".") and d != ".github"))
        for name in sorted(names):
            p = Path(folder) / name
            if name.startswith(".env"):          # keys and passwords, as a rule
                continue
            files += 1
            if files > 50_000:
                return {"root": str(root), "hits": hits, "note": "Stopped after 50,000 files. Search a smaller folder."}
            if _secret_path({"path": str(p)}, None)["class"] != "read":
                continue
            try:
                if p.stat().st_size > MAX_FILE:
                    continue
                data = p.read_bytes()
                if b"\x00" in data[:4096]:
                    continue
                lines = data.decode("utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for n, line in enumerate(lines, 1):
                if m := find.search(line[:2000]):
                    hits.append({"path": str(p), "line": n, "column": m.start() + 1, "length": m.end() - m.start(), "text": line[:300]})
                    if len(hits) >= limit:
                        return {"root": str(root), "hits": hits, "note": f"Only the first {limit} matches are shown."}
    return {"root": str(root), "hits": hits}


async def search(ctx, query: str, path: str = "", case: bool = False, regex: bool = False, limit: int = 300) -> dict:
    root = _path(ctx, path or ".")
    if not query.strip():
        raise ToolError("Say what to search for.")
    if not root.is_dir():
        raise ToolError(f"{root} is not a folder.")
    return await asyncio.to_thread(_search, root, query, case, regex, max(1, min(int(limit), 1000)))


def _problem(line, column, message, severity="error", end_line=None, end_column=None, code="") -> dict:
    return {"line": line or 1, "column": column or 1, "end_line": end_line or line or 1, "end_column": end_column or (column or 1) + 1,
            "message": message, "severity": severity, "code": code}


async def check(ctx, path: str, text: str | None = None) -> dict:
    """Mistakes in one file, or in `text` as its unsaved contents. checked is False when the file's kind is not covered."""
    p = _path(ctx, path)
    text = _read(p) if text is None else text
    ext, found = p.suffix.lower(), []
    if ext in PYTHON and (ruff := _ruff()):
        _, out, err = await _run([ruff, "check", "--no-cache", "--output-format", "json", "--stdin-filename", str(p), "-"], text, p.parent)
        try:
            rows = json.loads(out or "[]")
        except ValueError:
            raise ToolError(f"Ruff could not check this file: {err.strip()[:300]}")
        for r in rows:
            a, b, code = r["location"], r["end_location"], r.get("code") or ""
            # Names that do not exist and broken syntax stop the code; the rest is advice.
            bad = not code or code.startswith(("E9", "F82", "F7")) or "syntax" in code
            found.append(_problem(a["row"], a["column"], r["message"], "error" if bad else "warning", b["row"], b["column"], code))
    elif ext in PYTHON:
        try:
            ast.parse(text)
        except SyntaxError as e:
            found.append(_problem(e.lineno, e.offset, e.msg))
    elif ext == ".json":
        try:
            json.loads(text or "null")
        except json.JSONDecodeError as e:
            found.append(_problem(e.lineno, e.colno, e.msg))
    elif ext == ".toml":
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            m = re.search(r"line (\d+), column (\d+)", str(e))
            found.append(_problem(int(m[1]) if m else 1, int(m[2]) if m else 1, re.sub(r" \(at .*\)$", "", str(e))))
    elif ext in JAVASCRIPT and (node := shutil.which("node")):
        # --check only parses. A file with import or export is a module; any other file is tried as both.
        for kind in (["module"] if ext == ".mjs" else ["commonjs"] if ext == ".cjs" else ["module", "commonjs"]):
            code, _, err = await _run([node, f"--input-type={kind}", "--check", "-"], text, Path.home())
            if code == 0:
                found = []
                break
            line, why = re.search(r"^\[stdin\]:(\d+)", err, re.M), re.search(r"^SyntaxError: (.*)$", err, re.M)
            if why:
                found = found or [_problem(int(line[1]) if line else 1, 1, why[1])]
    else:
        return {"path": str(p), "checked": False, "problems": []}
    return {"path": str(p), "checked": True, "problems": found}


async def tidy(ctx, path: str, text: str) -> dict:
    """The text formatted, nothing written."""
    p = _path(ctx, path)
    ruff = _ruff()
    if p.suffix.lower() not in PYTHON or not ruff:
        raise ToolError("There is no formatter for this kind of file.")
    code, out, err = await _run([ruff, "format", "--no-cache", "--stdin-filename", str(p), "-"], text, p.parent)
    if code:
        raise ToolError("This file cannot be formatted until its syntax errors are fixed.")
    return {"text": out}


async def projects(ctx) -> dict:
    """The saved projects, and which one is open."""
    return {"open": ctx.project, "projects": ctx.core.projects.list()}


async def open_project(ctx, id: str) -> dict:
    p = ctx.core.projects.get(id)
    if not p or p["missing"]:
        raise ToolError("That project is not there.")
    if ctx.surface == "tui":
        ctx.core.bus.publish("show_project", id=id, conversation=ctx.conversation)
    else:
        ctx.core.bus.publish("open_project", id=id)
    if ctx.run is not None:
        ctx.run.project = id         # what follows in this request happens there
    return p


def register(reg) -> None:
    reg.add(CoreTool("project.list", "read", projects))
    reg.add(CoreTool("project.open", "read", open_project, describe="Open the project {id}"))
    reg.add(CoreTool("code.search", "read", search, describe="Search code for {query}", limits=("path",), untrusted=True))
    reg.add(CoreTool("code.check", "write", check, describe="Check {path} for mistakes", limits=("path",), untrusted=True, classify=_secret_path))
    reg.add(CoreTool("code.format", "read", tidy, describe="Format {path}", limits=("path",)))
