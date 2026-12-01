"""Tests for the Telemetry app: latencies, tracing, tool counts, MCP access, and system stats."""
from __future__ import annotations

from conftest import make_run


async def test_telemetry_get_stats_and_render(srv):
    core = srv.core
    # Seed conversation + message + app data + model/tool/mcp telemetry events.
    c = srv.db.create_conversation("Telemetry check")
    srv.db.add_message(c["id"], "user", "hello")
    await core.call_app_tool("notes", "create_page", {"title": "Scratch"}, run=make_run(srv))

    srv.db.record_telemetry("model", "qwen3:4b-instruct", target="ollama", run_id="r1", conversation=c["id"], ok=True, duration_ms=420.5, tokens=42, tok_per_sec=98.4)
    srv.db.record_telemetry("tool", "notes_read_page", target="notes", run_id="r1", conversation=c["id"], ok=True, duration_ms=12.3)
    srv.db.record_telemetry("tool", "notes_read_page", target="notes", run_id="r1", conversation=c["id"], ok=False, duration_ms=5.0, detail="Not found")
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
    assert stats["by_tool"][0]["name"] == "notes_read_page"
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
