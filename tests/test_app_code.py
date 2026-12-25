"""The Code app: reading, searching, changing and checking code, and safe saving. Nothing here needs the network."""
from __future__ import annotations

import asyncio

import pytest
from conftest import approve_next, make_run

from atomic.core.errors import Denied, ToolError

BAD = "import os\n\n\ndef f():\n    return missing\n"


@pytest.fixture
def code(srv):
    root = srv.root / "shared"
    (root / "pkg").mkdir()
    (root / "pkg" / "app.py").write_text("def add(a, b):\n    return a + b\n")

    async def call(tool, origin="owner", run=None, **args):
        return (await srv.core.call_app_tool("code", tool, args, origin=origin, run=run))[0]

    call.root = root
    return call


async def test_reading_by_name_in_parts(code):
    r = await code("read_code", path="app.py")
    assert r["code"].splitlines()[1] == "2\t    return a + b" and r["lines"] == 2 and "more" not in r
    (code.root / "long.py").write_text("".join(f"x{i} = {i}  # {'.' * 60}\n" for i in range(400)))
    first = await code("read_code", path="long.py")
    assert "start_line" in first["more"]
    start = int(first["more"].split("start_line ")[1].split(" ")[0])
    assert (await code("read_code", path="long.py", start_line=start))["code"].startswith(f"{start}\tx{start - 1} = ")
    (code.root / "app.py").write_text("")
    with pytest.raises(ToolError, match="Several files|pkg"):
        (code.root / "app.py").unlink()
        (code.root / "other").mkdir()
        (code.root / "other" / "app.py").write_text("")
        await code("read_code", path="app.py")


async def test_searching(code):
    (code.root / "node_modules").mkdir()
    (code.root / "node_modules" / "x.js").write_text("return a + b")
    (code.root / ".env").write_text("return a + b")
    r = await code("search_code", query="return A")
    assert len(r["matches"]) == 1 and r["matches"][0].endswith("app.py:2: return a + b")
    assert (await code("find_text", query=r"def \w+\(", regex=True))["hits"][0]["length"] == 8
    with pytest.raises(ToolError, match="not valid"):
        await code("find_text", query="(", regex=True)


async def test_an_edit_shows_its_diff_then_reports_problems(srv, code):
    run = make_run(srv)
    args = {"path": "app.py", "old": "return a + b", "new": "return a + c"}
    editing = asyncio.ensure_future(code("edit_code", "agent", run, **args))
    card = await approve_next(srv)
    assert "-    return a + b" in card["detail"]["diff"] and "+    return a + c" in card["detail"]["diff"]
    r = await editing
    assert "return a + c" in (code.root / "pkg" / "app.py").read_text()
    assert r["problems"] == ["line 2: error: Undefined name `c` (F821)"]


async def test_edits_that_do_not_fit_are_refused(code):
    f = code.root / "twice.py"
    f.write_text("a = 1\r\nb = 2\r\nb = 2\r\n", newline="")
    with pytest.raises(ToolError, match="2 times"):
        await code("edit_code", path="twice.py", old="b = 2", new="b = 3")
    with pytest.raises(ToolError, match="not in the file"):
        await code("edit_code", path="twice.py", old="c = 2", new="")
    await code("edit_code", path="twice.py", old="a = 1\nb = 2", new="a = 0\nb = 1")
    assert f.read_bytes() == b"a = 0\r\nb = 1\r\nb = 2\r\n"          # line endings kept
    with pytest.raises(ToolError, match="already exists"):
        await code("new_code", path="twice.py", code="")
    (code.root / "latin.py").write_bytes("x = 'é'".encode("latin-1"))
    with pytest.raises(ToolError, match="UTF-8"):
        await code("edit_code", path="latin.py", old="x", new="y")
    with pytest.raises(Denied):
        await code("new_code", path="/etc/nope.py", code="x")


async def test_checking(code):
    async def problems(name, text):
        r = await code("lint", path=str(code.root / name), text=text)
        return [(p["line"], p["severity"]) for p in r["problems"]] if r["checked"] else None

    assert await problems("a.py", BAD) == [(1, "warning"), (5, "error")]
    assert (await problems("a.py", "def f(:\n"))[0] == (1, "error")
    assert await problems("a.json", '{"a": }') == [(1, "error")]
    assert await problems("a.toml", "a = 1\nb = \n") == [(2, "error")]
    assert await problems("a.py", "x = 1\n") == [] and await problems("a.rs", "fn") is None
    assert not (code.root / "a.py").exists()
    assert (await code("tidy", path=str(code.root / "a.py"), text="x=1"))["text"] == "x = 1\n"


async def test_saving_never_overwrites_a_newer_file(code):
    path = str(code.root / "pkg" / "app.py")
    f = await code("load", path=path)
    again = await code("save", path=path, text="one\n", modified=f["modified"])
    with pytest.raises(ToolError, match="changed or removed"):
        await code("save", path=path, text="two\n", modified=f["modified"] - 5)
    assert (code.root / "pkg" / "app.py").read_text() == "one\n"
    await code("save", path=path, text="two\n", modified=again["modified"])
    assert [i["name"] for i in (await code("tree"))["items"]] == ["pkg"]


async def test_coding_gets_more_steps_unless_the_model_is_local(srv):
    srv.settings.set({"default": "c", "saved": {"c": {"provider": "anthropic", "model": "m"}, "l": {"provider": "ollama", "model": "m"}}}, "models")
    for model, calls in (("c", 40), ("l", 8)):
        run = srv.runs.start(srv.db.create_conversation("", None, model), "x", {"apps": ["code", "chat"]})
        run.cancelled.set()
        assert run.budgets["model_calls"] == calls
        run.task.cancel()
    assert srv.settings.get("budgets", "model_calls") == 8


async def test_opening_a_project_by_name(srv, code):
    for name in ("web-app", "web-api"):
        (srv.root / name).mkdir()
        srv.core.projects.add(str(srv.root / name))
    (srv.root / "web-api" / "main.py").write_text("x = 1\n")
    sent = []
    real = srv.bus.publish
    srv.bus.publish = lambda kind, **data: (sent.append((kind, data)), real(kind, **data))
    run = make_run(srv)
    assert (await code("open_project", "agent", run, project="Web-API"))["opened"] == "web-api"
    assert ("open_project", {"id": "web-api"}) in sent
    assert (await code("read_code", "agent", run, path="main.py"))["lines"] == 1      # the same request goes on in there
    with pytest.raises(ToolError, match="Several projects match. Projects: web-app, web-api"):
        await code("open_project", project="web")
    with pytest.raises(ToolError, match="Only the owner can add one"):
        await code("open_project", project="/etc")


async def test_a_chat_works_in_the_project_open_now(srv):
    import httpx

    from atomic.server import create_app
    (srv.root / "p").mkdir()
    pid = srv.core.projects.add(str(srv.root / "p"))["id"]
    c = srv.db.create_conversation("")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(srv)), base_url="http://127.0.0.1") as web:
        for project, want in ((pid, pid), ("gone", None)):
            await web.post(f"/api/conversations/{c['id']}/send", json={"text": "hi", "project": project})
            run = srv.runs.active[c["id"]]
            await run.task
            assert run.project == want and srv.db.conversation(c["id"])["project"] == want
    assert str(srv.root / "p") in srv.core.projects.about(pid)
