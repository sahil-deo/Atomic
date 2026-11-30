"""schedule.* core tools: an app's timers. Each firing calls the app's on_timer."""
from __future__ import annotations

from .errors import ToolError
from .registry import CoreTool


def _owner(ctx) -> str:
    if ctx.app is None:
        raise ToolError("Only apps have timers.")
    return f"app:{ctx.app.id}"


async def schedule_set(ctx, key: str, schedule: dict, payload: dict | None = None) -> dict:
    timers = ctx.core.timers
    owner = _owner(ctx)
    before = timers.get(owner, key)
    row = timers.set(owner, key, schedule, payload or {}, ctx.project)

    async def undo():
        if before:
            timers.restore(before)
        else:
            timers.cancel(owner, key)
        ctx.core.bus.publish("timers")

    ctx.add_undo(f"Scheduled {key} {row['describe']}", undo)
    ctx.core.bus.publish("timers")
    return row


async def schedule_cancel(ctx, key: str) -> dict:
    timers = ctx.core.timers
    owner = _owner(ctx)
    before = timers.get(owner, key)
    if not before:
        return {"cancelled": False}
    timers.cancel(owner, key)

    async def undo():
        timers.restore(before)
        ctx.core.bus.publish("timers")

    ctx.add_undo(f"Cancelled {key}", undo)
    ctx.core.bus.publish("timers")
    return {"cancelled": True}


async def schedule_list(ctx) -> list[dict]:
    return ctx.core.timers.list(_owner(ctx))


async def schedule_get(ctx, key: str) -> dict | None:
    return ctx.core.timers.get(_owner(ctx), key)


async def schedule_pause(ctx, key: str, paused: bool = True) -> dict:
    timers = ctx.core.timers
    owner = _owner(ctx)
    if not timers.pause(owner, key, paused):
        raise ToolError(f"There is no timer {key}.")

    async def undo():
        timers.pause(owner, key, not paused)
        ctx.core.bus.publish("timers")

    ctx.add_undo(f"{'Paused' if paused else 'Resumed'} {key}", undo)
    ctx.core.bus.publish("timers")
    return {"key": key, "paused": paused}


def register(reg) -> None:
    reg.add(CoreTool("schedule.set", "write", schedule_set, reversible=True, describe="Schedule {key}"))
    reg.add(CoreTool("schedule.cancel", "write", schedule_cancel, reversible=True, describe="Cancel {key}"))
    reg.add(CoreTool("schedule.pause", "write", schedule_pause, reversible=True, describe="Pause {key}"))
    reg.add(CoreTool("schedule.list", "read", schedule_list))
    reg.add(CoreTool("schedule.get", "read", schedule_get))
