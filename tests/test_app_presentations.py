"""Tests for the Presentations app: markdown to slides, safe HTML, and changing one slide of a file."""
from __future__ import annotations

import base64

import pytest
from conftest import make_run

from atomic.apps.presentations.app import _spaced, parse
from atomic.core.api import ToolError


async def call(srv, tool, args, origin="owner"):
    out, _ = await srv.core.call_app_tool("presentations", tool, args, run=make_run(srv), origin=origin)
    return out


def html(text: str) -> str:
    return "".join(s["html"] for s in parse(text)["slides"])


def test_splitting():
    deck = parse("---\ntitle: Q3\n---\n# One\n<!-- say hi -->\n\n---\n\n```\n---\n```\n\n---\n\n| a |\n|---|\n| 1 |\n")
    assert deck["title"] == "Q3" and [s["title"] for s in deck["slides"]] == ["One", "", ""]
    assert deck["slides"][0]["notes"] == "say hi" and "say hi" not in deck["slides"][0]["html"]
    assert [s["line"] for s in deck["slides"]] == [3, 7, 13]
    assert [s["title"] for s in parse("intro\n\n# A\nx\n## B\ny\n### C\n")["slides"]] == ["", "A", "B"]   # no --- lines
    assert [s["title"] for s in parse("---\n# A\n\n---\n# B")["slides"]] == ["A", "B"]   # a rule on line 1 is not settings
    assert parse("")["slides"] == []


def test_markdown():
    out = html("| L | R |\n|:--|--:|\n| ~~a~~ | **b** |\n\n- [x] done\n- [ ] todo\n\n[site][r] [deck](other%20deck.md) https://b.com notes.md\n\n![alt text](my%20pic.png) ![w](https://c.com/p.png)\n\n[r]: https://a.com")
    for part in ('<th style="text-align:right">R</th>', "<s>a</s>", "<strong>b</strong>", "☑ done", "☐ todo", 'href="https://a.com" target="_blank"',
                 'data-link="other%20deck.md"', 'href="https://b.com"', 'data-src="my%20pic.png" alt="alt text"', 'src="https://c.com/p.png"'):
        assert part in out, part
    assert out.count("<a ") == 3   # notes.md is not a web address
    assert '<img data-src="a.png" alt="" width="300">' in html('<img src="a.png" width="300">')


def test_html_in_markdown_is_made_safe():
    out = html('<script>alert(1)</script>\n\n<img src=x onerror="alert(2)">\n\n<div onclick="x()">ok <svg onload=y></svg></div>\n\n'
               'a <a href="javascript:z()">b</a> <iframe src="//e"></iframe> [c](javascript:z()) ![d](javascript:z)\n\n```a"onx=1\n<b>\n```\n\n<a href=\'"><script>q\'>e</a>')
    for bad in ("<script", "alert(1)", "onerror", "onclick", "<svg", "<iframe", 'href="javascript', 'src="javascript'):
        assert bad not in out, bad
    assert "<div>ok </div>" in out and "&lt;b&gt;" in out


def test_rules_right_under_text_get_room():
    assert [s["title"] for s in parse(_spaced("# A\ntext\n---\n# B\n```\nx\n---\n```\n---\n# C"))["slides"]] == ["A", "B", "C"]
    assert _spaced("# A\n```\nx\n---\n```") == "# A\n```\nx\n---\n```"


async def test_create_list_open_and_read(srv):
    srv.core.settings.set(["fs.write"], "always_allow")
    made = await call(srv, "create_presentation", {"title": "Q3: Review", "text": "# Q3 review\nhello\n---\n## Numbers"}, origin="agent")
    assert made["slides"] == 2 and made["path"].endswith("Q3 Review.md")
    assert await call(srv, "list_presentations", {}) == [{"title": "Q3 review", "path": made["path"], "slides": 2}]
    assert await call(srv, "open_presentation", {"presentation": "q3", "slide": 9}) == {"opened": "Q3 review", "slide": 2, "slides": 2}
    assert (await call(srv, "read_presentation", {"presentation": "Q3 Review.md"}))["slides"][1] == {"slide": 2, "text": "## Numbers"}
    with pytest.raises(ToolError, match="already exists"):
        await call(srv, "create_presentation", {"title": "Q3: Review", "text": "x"})
    with pytest.raises(ToolError, match="No presentation matches"):
        await call(srv, "read_presentation", {"presentation": "budget"})


async def test_change_slides(srv, tmp_path):
    f = tmp_path / "shared" / "talk.md"      # outside the Presentations folder, split by headings
    f.write_bytes(b"---\r\ntitle: Talk\r\n---\r\n# A\r\n[x][r]\r\n\r\n[r]: https://a.com\r\n# B\r\n")
    r = await call(srv, "add_slide", {"presentation": "talk.md", "text": "# C\n## more"})
    assert (r["title"], r["slide"], r["slides"]) == ("Talk", 3, 3)
    await call(srv, "add_slide", {"presentation": "talk.md", "text": "# Start", "position": 1})
    await call(srv, "edit_slide", {"presentation": "talk.md", "slide": 3, "text": "# B2"})
    await call(srv, "remove_slide", {"presentation": "talk.md", "slide": 1})
    text = f.read_bytes().decode()
    assert text.replace("\r\n", "\n") == "---\ntitle: Talk\n---\n\n# A\n[x][r]\n\n[r]: https://a.com\n\n---\n\n# B2\n\n---\n\n# C\n## more\n"
    assert "\n" not in text.replace("\r\n", "")
    with pytest.raises(ToolError, match="no slide 7"):
        await call(srv, "remove_slide", {"presentation": "talk.md", "slide": 7})
    with pytest.raises(ToolError, match="code block"):
        await call(srv, "edit_slide", {"presentation": "talk.md", "slide": 1, "text": "```\nopen"})
    for _ in range(2):
        await call(srv, "remove_slide", {"presentation": "talk.md", "slide": 1})
    assert len(parse(f.read_text())["slides"]) == 1    # one slide with two headings stays one
    with pytest.raises(ToolError, match="only slide"):
        await call(srv, "remove_slide", {"presentation": "talk.md", "slide": 1})


async def test_slide_theme(srv, tmp_path):
    f = tmp_path / "shared" / "talk.md"
    f.write_bytes(b"# A\r\n## B\r\n")
    look = lambda theme: call(srv, "set_slide_theme", {"presentation": "talk.md", "theme": theme})
    await look("auto")
    assert f.read_bytes() == b"# A\r\n## B\r\n"
    await look("paper")
    assert f.read_bytes() == b"---\r\ntheme: paper\r\n---\r\n\r\n# A\r\n## B\r\n"
    d = await call(srv, "load", {"path": str(f)})
    assert d["theme"] == "paper" and [s["title"] for s in d["slides"]] == ["A", "B"]
    await call(srv, "edit_slide", {"presentation": "talk.md", "slide": 2, "text": "# C"})
    await look("bold")
    assert parse(f.read_text())["theme"] == "bold" and f.read_text().count("theme:") == 1
    f.write_text("---\ntitle: T\n---\n# A\n")
    await look("dark")
    assert f.read_text() == "---\ntitle: T\ntheme: dark\n---\n# A\n"
    assert parse("---\ntheme: gaia\n---\n# A")["theme"] == "auto"    # another tool's theme
    with pytest.raises(ToolError, match="not one of"):
        await look("neon")


async def test_panel_save_and_pictures(srv, tmp_path):
    made = await call(srv, "new_presentation", {"title": "Trip"})
    d = await call(srv, "load", {"path": made["path"]})
    saved = await call(srv, "save", {"path": d["path"], "text": "# Trip\n", "modified": d["modified"]})
    with pytest.raises(ToolError, match="changed"):
        await call(srv, "save", {"path": d["path"], "text": "x", "modified": saved["modified"] - 5})

    data = base64.b64encode(b"png").decode()
    assert (await call(srv, "add_picture", {"path": d["path"], "name": "My pic.PNG", "base64": data}))["src"] == "images/My-pic.png"
    assert (await call(srv, "add_picture", {"path": d["path"], "name": "My pic.png", "base64": data}))["src"] == "images/My-pic-2.png"
    assert await call(srv, "picture", {"path": d["path"], "src": "images/My-pic.png"}) == {"base64": data, "mime_type": "image/png"}
    (tmp_path / "secret.png").write_bytes(b"x")
    with pytest.raises(ToolError, match="outside"):
        await call(srv, "picture", {"path": d["path"], "src": "../../secret.png"})
    with pytest.raises(ToolError, match="not a picture"):
        await call(srv, "picture", {"path": d["path"], "src": "Trip.md"})
    assert (await call(srv, "rename", {"path": d["path"], "name": "Holiday"}))["path"].endswith("Holiday.md")
