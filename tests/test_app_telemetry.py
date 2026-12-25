"""Tests for the Telemetry app: latencies, tracing, tool counts, MCP access, and system stats."""
from __future__ import annotations

from conftest import make_run


async def test_telemetry_get_stats_and_render(srv):
    core = srv.core
    # Seed conversation + message + app data + model/tool/mcp telemetry events.
    c = srv.db.create_conversation("Telemetry check")
    srv.db.add_message(c["id"], "user", "hello")
    await core.call_app_tool("notes", "create_note", {"title": "Scratch"}, run=make_run(srv))

    srv.db.record_telemetry("model", "qwen3:4b-instruct", target="ollama", run_id="r1", conversation=c["id"], ok=True, duration_ms=420.5, tokens=42, tok_per_sec=98.4)
    srv.db.record_telemetry("tool", "notes_read_note", target="notes", run_id="r1", conversation=c["id"], ok=True, duration_ms=12.3)
    srv.db.record_telemetry("tool", "notes_read_note", target="notes", run_id="r1", conversation=c["id"], ok=False, duration_ms=5.0, detail="Not found")
    srv.db.record_telemetry("mcp", "search_web", target="websearch", run_id="r1", conversation=c["id"], ok=True, duration_ms=215.0)

    stats, ctx = await core.call_app_tool("telemetry", "get_stats", {}, run=make_run(srv))
    assert not ctx.undo
    assert stats["system"]["cpu_count"] >= 1
    assert "disk" in stats["system"]
    assert stats["activity"]["conversations"] >= 1
    assert stats["activity"]["messages"] >= 1
    assert len(stats["activity"]["daily_7d"]) == 7
    assert stats["storage"]["app_data"]["notes"] >= 1
    assert "telemetry" in stats["apps"]

    assert stats["latency"]["model"]["count"] == 1
    assert stats["latency"]["model"]["avg_ms"] == 420.5
    assert stats["latency"]["model"]["total_tokens"] == 42
    assert stats["latency"]["model"]["avg_tps"] == 98.4
    assert stats["latency"]["model"]["max_tps"] == 98.4
    assert stats["latency"]["tool"]["count"] == 2
    assert stats["latency"]["tool"]["errors"] == 1
    assert stats["latency"]["mcp"]["count"] == 1
    assert stats["by_tool"][0]["name"] == "notes_read_note"
    assert stats["by_tool"][0]["count"] == 2
    assert stats["by_mcp"]["servers"][0]["target"] == "websearch"
    assert stats["by_mcp"]["tools"][0]["name"] == "search_web"
    assert stats["by_model"][0]["name"] == "qwen3:4b-instruct"
    assert len(stats["traces"]) == 4

    from atomic.apps.telemetry.app import render_stats

    md = render_stats(stats, {})
    assert "**Atomic Telemetry**" in md
    assert "Latencies" in md
    assert "Top Tools" in md
    assert "MCP Access" in md


async def test_a_voice_session_is_not_model_latency(srv):
    rec = srv.db.record_telemetry
    rec("model", "gemini-flash", target="gemini", run_id="r1", duration_ms=800)
    rec("voice", "gemini-live-model", target="gemini-live", run_id="v1", duration_ms=300_000)
    rec("model", "gemini-live-model", target="gemini-live", run_id="v2", duration_ms=60_000)   # as older versions saved it
    stats = (await srv.core.call_app_tool("telemetry", "get_stats", {}, run=make_run(srv)))[0]
    assert stats["latency"]["model"]["count"] == 1 and stats["latency"]["model"]["max_ms"] == 800
    assert [m["name"] for m in stats["by_model"]] == stats["models"] == ["gemini-flash"]
    assert stats["voice"] == {"sessions": 2, "errors": 0, "total_seconds": 360}
    assert [t["kind"] for t in stats["traces"]] == ["voice", "voice", "model"]


async def test_telemetry_for_one_model(srv):
    rec = srv.db.record_telemetry
    rec("model", "small", run_id="r1", duration_ms=100, tokens=10)
    rec("tool", "notes_read_note", run_id="r1", duration_ms=5)
    rec("model", "big", run_id="r2", duration_ms=900, tokens=90)
    rec("mcp", "search_web", target="web", run_id="r2", duration_ms=50)
    # A fallback mid-run: later calls belong to the model that took over.
    rec("model", "big", run_id="r1", duration_ms=700)
    rec("tool", "notes_create_note", run_id="r1", duration_ms=7)

    async def stats(**args):
        return (await srv.core.call_app_tool("telemetry", "get_stats", args, run=make_run(srv)))[0]

    small = await stats(model="small")
    assert small["models"] == ["big", "small"]
    assert small["latency"]["model"]["count"] == 1
    assert small["latency"]["model"]["total_tokens"] == 10
    assert [t["name"] for t in small["by_tool"]] == ["notes_read_note"]
    assert small["latency"]["mcp"]["count"] == 0

    big = await stats(model="big")
    assert big["latency"]["model"]["count"] == 2
    assert [t["name"] for t in big["by_tool"]] == ["notes_create_note"]
    assert big["latency"]["mcp"]["count"] == 1

    assert (await stats())["latency"]["model"]["count"] == 3
