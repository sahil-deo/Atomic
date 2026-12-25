"""Telemetry: live system, storage, and activity statistics for Atomic."""
from __future__ import annotations

from atomic.core.api import App, Tool


def _fmt_uptime(seconds: int) -> str:
    mins, sec = divmod(max(0, int(seconds)), 60)
    hrs, mins = divmod(mins, 60)
    days, hrs = divmod(hrs, 24)
    if days:
        return f"{days}d {hrs}h {mins}m"
    if hrs:
        return f"{hrs}h {mins}m"
    if mins:
        return f"{mins}m {sec}s"
    return f"{sec}s"


async def get_stats(h, model: str = "") -> dict:
    return await h.call("telemetry.snapshot", model=model)


def render_stats(result: dict, args: dict) -> str:
    sys_info = result.get("system", {})
    disk = sys_info.get("disk", {})
    storage = result.get("storage", {})
    act = result.get("activity", {})
    jobs = act.get("jobs", {})
    lat = result.get("latency", {})
    by_tool = result.get("by_tool", [])
    by_mcp = result.get("by_mcp", {}).get("servers", [])
    lines = [
        "**Atomic Telemetry**" + (f" for {result['model']}" if result.get("model") else ""),
        f"- **System**: {sys_info.get('os')} ({sys_info.get('arch')}), Python {sys_info.get('python')}, "
        f"{sys_info.get('cpu_count')} CPUs, uptime {_fmt_uptime(sys_info.get('uptime_seconds', 0))}",
        f"- **Memory & Disk**: {sys_info.get('memory_mb', 0)} MB in use · "
        f"Disk {disk.get('used_pct', 0)}% used ({disk.get('free_gb', 0)} GB free) · "
        f"DB {storage.get('db_size_kb', 0)} KB",
        f"- **Activity**: {act.get('conversations', 0)} conversations, {act.get('messages', 0)} messages, "
        f"{storage.get('memory_facts', 0)} memory facts, {storage.get('timers', 0)} timers",
        f"- **Latencies**: Model avg {lat.get('model', {}).get('avg_ms', 0)}ms (p95 {lat.get('model', {}).get('p95_ms', 0)}ms) · "
        f"Tool avg {lat.get('tool', {}).get('avg_ms', 0)}ms (p95 {lat.get('tool', {}).get('p95_ms', 0)}ms) · "
        f"MCP avg {lat.get('mcp', {}).get('avg_ms', 0)}ms (p95 {lat.get('mcp', {}).get('p95_ms', 0)}ms)",
        f"- **Scheduler Runs**: {jobs.get('total', 0)} total ({jobs.get('ok', 0)} ok, {jobs.get('error', 0)} errors)",
    ]
    if by_tool:
        top = ", ".join(f"{t['name']} ({t['count']}×, {t['avg_ms']}ms)" for t in by_tool[:6])
        lines.append(f"- **Top Tools**: {top}")
    if by_mcp:
        mcp_s = ", ".join(f"{m['target']} ({m['count']}×, {m['avg_ms']}ms)" for m in by_mcp[:6])
        lines.append(f"- **MCP Access**: {mcp_s}")
    return "\n".join(lines)


APP = App(
    id="telemetry",
    name="Telemetry",
    category="Developer",
    icon="activity",
    description="System, storage, and activity stats for Atomic.",
    keywords=("telemetry", "stats", "metrics", "usage", "uptime", "memory", "disk", "health"),
    uses={"telemetry.snapshot": {}},
    tools=[
        Tool("get_stats", "Get system, storage, and activity telemetry stats.", get_stats,
             params={"model": {"type": "string", "description": "Exact model name, to see only that model"}},
             render=render_stats),
    ],
)
