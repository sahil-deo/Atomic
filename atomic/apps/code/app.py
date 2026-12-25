"""Code: an editor for the project's files, and the tools the model uses to read, search, change and check code."""
from __future__ import annotations

from pathlib import PurePath

from atomic.core.api import App, Tool, ToolError

READ_CHARS = 11_000
PATH = {"type": "string", "description": "the file's path"}


async def _find(h, path: str) -> str:
    """The full path of a file given by path, or by its name alone."""
    want = path.strip().strip("`'\"")
    if not want:
        raise ToolError("Say which file.")
    try:
        r = await h.call("fs.read", path=want, max_chars=1)
        return r["path"]
    except ToolError as e:
        problem = e
    name = PurePath(want).name.lower()
    hits = [x["path"] for x in (await h.call("fs.search", query=name))["hits"] if PurePath(x["path"]).name.lower() == name]
    tail = [x for x in hits if PurePath(x).as_posix().lower().endswith("/" + PurePath(want).as_posix().lower().lstrip("./"))]
    hits = tail or hits
    if len(hits) > 1:
        raise ToolError("Several files are called that. Use one of these paths: " + ", ".join(hits[:8]))
    if not hits:
        raise problem
    return hits[0]


async def _text(h, path: str) -> dict:
    r = await h.call("fs.read", path=path)
    if r["binary"]:
        raise ToolError(f"{r['path']} is not a text file.")
    return r


def _say(problems: list[dict]) -> list[str]:
    return [f"line {p['line']}: {p['severity']}: {p['message']}" + (f" ({p['code']})" if p["code"] else "") for p in problems[:40]]


async def _checked(h, path: str) -> dict:
    r = await h.call("code.check", path=path)
    return {"problems": _say(r["problems"]) or "none"} if r["checked"] else {}


async def open_code(h, path: str, line: int = 0) -> dict:
    full = await _find(h, path)
    await h.call("ui.open", panel="code", params={"file": full, "line": line or None})
    return {"opened": full, **({"line": line} if line else {})}


async def open_project(h, project: str) -> dict:
    every = [p for p in (await h.call("project.list"))["projects"] if not p["missing"]]
    want = project.strip().lower()
    hits = [p for p in every if want in (p["id"], p["name"].lower(), p["path"].lower())] or [p for p in every if want and want in p["name"].lower()]
    if len(hits) != 1:
        names = ", ".join(p["name"] for p in (hits or every)) or "none yet"
        raise ToolError(f"{'Several projects match' if hits else 'No project is called that'}. Projects: {names}. Only the owner can add one, with Open folder in Code.")
    p = await h.call("project.open", id=hits[0]["id"])
    await h.call("ui.open", panel="code", params={"project": p["id"]})
    return {"opened": p["name"], "folder": p["path"]}


async def read_code(h, path: str, start_line: int = 1) -> dict:
    r = await _text(h, await _find(h, path))
    lines = r["text"].splitlines()
    out, used, n = [], 0, max(1, start_line)
    while n <= len(lines) and used < READ_CHARS:
        row = f"{n}\t{lines[n - 1][:1000]}"
        out.append(row)
        used += len(row) + 2
        n += 1
    return {"path": r["path"], "lines": len(lines), "code": "\n".join(out),
            **({"more": f"Call again with start_line {n} for the rest."} if n <= len(lines) else {})}


async def search_code(h, query: str, folder: str = "") -> dict:
    r = await h.call("code.search", query=query, path=folder, limit=60)
    return {"matches": [f"{x['path']}:{x['line']}: {x['text'].strip()[:160]}" for x in r["hits"]], **({"note": r["note"]} if r.get("note") else {})}


def render_search(result: dict, args: dict) -> str:
    if not result["matches"]:
        return f"No code matches {args.get('query')!r}."
    return "\n".join(f"- `{m}`" for m in result["matches"]) + (f"\n{result['note']}" if result.get("note") else "")


async def edit_code(h, path: str, old: str, new: str, every: bool = False) -> dict:
    r = await _text(h, await _find(h, path))
    text = r["text"]
    if not r["exact"]:
        raise ToolError("This file is too large, or not plain UTF-8 text, so it cannot be changed safely here.")
    if not old:
        raise ToolError("old is empty. Give the exact text to replace, or use new_code for a new file.")
    if "\r\n" in text and "\r\n" not in old:
        old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
    count = text.count(old)
    if not count:
        raise ToolError("That text is not in the file. Read it again and copy the part to replace exactly, without line numbers.")
    if count > 1 and not every:
        raise ToolError(f"That text is in the file {count} times. Include more of the lines around it, or set every to true.")
    w = await h.call("fs.write", path=r["path"], text=text.replace(old, new), expect_modified=r["modified"])
    return {"changed": w["path"], "places": count, **await _checked(h, w["path"])}


async def new_code(h, path: str, code: str) -> dict:
    """Create a file, and only create: a file that is there is changed with edit_code, so nothing is lost by accident."""
    w = await h.call("fs.write", path=path, text=code if code.endswith("\n") or not code else code + "\n", expect_modified=0)
    return {"created": w["path"], **await _checked(h, w["path"])}


async def check_code(h, path: str) -> dict:
    full = await _find(h, path)
    r = await h.call("code.check", path=full)
    if not r["checked"]:
        raise ToolError("Only Python, JavaScript, JSON and TOML files can be checked here.")
    return {"path": full, "problems": _say(r["problems"])}


def render_check(result: dict, args: dict) -> str:
    name = PurePath(result["path"]).name
    return f"**{name}**\n" + "\n".join(f"- {p}" for p in result["problems"]) if result["problems"] else f"No problems in {name}."


# panel only

async def tree(h, folder: str = "") -> dict:
    r = await h.call("fs.list", path=folder, hidden=True, limit=3000)
    return {"folder": r["path"], "items": [{"name": i["name"], "path": i["path"], "dir": i["dir"]} for i in r["items"]]}


async def load(h, path: str) -> dict:
    r = await _text(h, path)
    return {k: r[k] for k in ("path", "text", "modified", "exact")}


async def save(h, path: str, text: str, modified: float | None = None) -> dict:
    r = await h.call("fs.write", path=path, text=text, expect_modified=modified)
    return {"path": r["path"], "modified": r["modified"]}


async def lint(h, path: str, text: str) -> dict:
    return await h.call("code.check", path=path, text=text)


async def tidy(h, path: str, text: str) -> dict:
    return await h.call("code.format", path=path, text=text)


async def find_text(h, query: str, folder: str = "", case: bool = False, regex: bool = False) -> dict:
    return await h.call("code.search", query=query, path=folder, case=case, regex=regex)


async def find_file(h, query: str, folder: str = "") -> dict:
    r = await h.call("fs.search", query=query, path=folder, limit=60)
    return {"root": r["path"], "paths": [x["path"] for x in r["hits"]]}


async def move(h, path: str, to: str) -> dict:
    return await h.call("fs.move", path=path, to=to)


async def delete(h, path: str) -> dict:
    return await h.call("fs.delete", path=path)


async def new_folder(h, path: str) -> dict:
    return await h.call("fs.mkdir", path=path)


S = {"type": "string"}
APP = App(
    id="code",
    name="Code",
    category="Developer",
    icon="code",
    description="A code editor. Read, search, write, change and check the code in your project.",
    keywords=("project", "projects", "repo", "codebase", "code", "coding", "program", "script", "function", "class", "method", "variable", "bug", "debug", "refactor", "lint", "linter",
              "syntax", "compile", "implement", "editor", "ide", "python", "javascript", "typescript", "html", "css", "py", "js", "ts", "import"),
    private=True,
    uses={"ui.open": {"panel": ["code"]}, "project.list": {}, "project.open": {}, "fs.list": {}, "fs.read": {}, "fs.write": {}, "fs.search": {}, "fs.move": {}, "fs.delete": {}, "fs.mkdir": {},
          "code.search": {}, "code.check": {}, "code.format": {}},
    tools=[
        Tool("open_code", "Open a code file in the editor, at a line if given.", open_code,
             {"path": PATH, "line": {"type": "integer"}}, ("path",), render=lambda r, a: f"Opened {r['opened']}" + (f" at line {r['line']}." if r.get("line") else ".")),
        Tool("open_project", "Open one of the owner's code projects in the editor.", open_project,
             {"project": {"type": "string", "description": "the project's name"}}, ("project",), render=lambda r, a: f"Opened the project {r['opened']}."),
        Tool("read_code", "Read a code file with line numbers.", read_code,
             {"path": PATH, "start_line": {"type": "integer", "description": "where to start, for a long file"}}, ("path",), result_chars=14_000),
        Tool("search_code", "Find text inside code files, with line numbers.", search_code,
             {"query": {"type": "string", "description": "the exact text to look for"}, "folder": S}, ("query",), render=render_search, result_chars=8_000),
        Tool("edit_code", "Change part of a code file: replace some exact text with new text. Read the file first.", edit_code,
             {"path": PATH, "old": {"type": "string", "description": "the exact text now in the file, with enough lines to be unique"},
              "new": {"type": "string", "description": "what to put there"},
              "every": {"type": "boolean", "description": "true to replace every place it appears"}}, ("path", "old", "new")),
        Tool("new_code", "Create a new code file.", new_code, {"path": PATH, "code": {"type": "string", "description": "the whole file"}}, ("path", "code")),
        Tool("check_code", "Find errors and warnings in a code file.", check_code, {"path": PATH}, ("path",), render=render_check),
        Tool("tree", "A folder's contents for the sidebar.", tree, {"folder": S}, model=False),
        Tool("load", "A file for the editor.", load, {"path": S}, ("path",), model=False),
        Tool("save", "Save the editor's text.", save, {"path": S, "text": S, "modified": {"type": "number"}}, ("path", "text"), model=False),
        Tool("lint", "Problems in the editor's text.", lint, {"path": S, "text": S}, ("path", "text"), model=False),
        Tool("tidy", "The editor's text, formatted.", tidy, {"path": S, "text": S}, ("path", "text"), model=False),
        Tool("find_text", "Search inside files for the sidebar.", find_text,
             {"query": S, "folder": S, "case": {"type": "boolean"}, "regex": {"type": "boolean"}}, ("query",), model=False),
        Tool("find_file", "Find files by name for the sidebar.", find_file, {"query": S, "folder": S}, ("query",), model=False),
        Tool("move", "Rename or move.", move, {"path": S, "to": S}, ("path", "to"), model=False),
        Tool("delete", "Move to the trash.", delete, {"path": S}, ("path",), model=False),
        Tool("new_folder", "Make a folder.", new_folder, {"path": S}, ("path",), model=False),
    ],
)
