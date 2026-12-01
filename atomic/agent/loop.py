"""The agent loop: model calls, tool calls, budgets, guards and streaming to the UI.

Messages use one neutral shape that every provider converts:
  {"role": "system"|"user"|"assistant", "content": str, "tool_calls"?: [{"id", "name", "arguments"}]}
  {"role": "tool", "tool_call_id": str, "name": str, "content": str}
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Protocol

from . import guards
from .providers import Provider, ProviderError
from .run import BudgetExceeded, Cancelled, Run


@dataclass
class ToolResult:
    ok: bool
    content: str                 # what the model sees
    effect: str = "read"
    render: str | None = None    # markdown answer for a plain lookup, no second model call
    data: object = None          # what the UI sees
    undo: str | None = None      # id of an undo record


class ToolBox(Protocol):
    def schemas(self) -> list[dict]: ...
    async def call(self, run: Run, name: str, args: dict) -> ToolResult: ...


@dataclass
class Turn:
    answer: str = ""
    messages: list[dict] = field(default_factory=list)   # new assistant/tool messages to keep in history
    notice: str | None = None


NUDGE_NARRATION = "Do not describe what you will do. Call the tool now, or answer if no tool is needed."


async def _stream(run: Run, provider: Provider, messages: list[dict], tools: list[dict], options: dict | None):
    """Yield chunks, enforcing the time-to-first-token and idle budgets."""
    it = provider.stream(messages, tools or None, options).__aiter__()
    first = True
    while True:
        run.check()
        limit = run.budgets["first_token_seconds"] if first else run.budgets["idle_seconds"]
        try:
            chunk = await asyncio.wait_for(it.__anext__(), limit)
        except StopAsyncIteration:
            return
        except asyncio.TimeoutError:
            await _close(it)
            raise BudgetExceeded(f"The model gave no output for {int(limit)} seconds, so I stopped.")
        first = False
        yield chunk


async def _close(it) -> None:
    try:
        await it.aclose()
    except Exception:
        pass


async def _call_model(run: Run, provider: Provider, messages: list[dict], tools: list[dict]) -> tuple[str, list[dict], str | None]:
    """One model call with the repetition cut-off. Returns (text, tool_calls, notice)."""
    options = None
    for attempt in range(2):
        run.count_model_call()
        text, calls, looped = "", [], False
        run.emit("model_start", attempt=attempt)
        gen = _stream(run, provider, messages, tools, options)
        try:
            async for chunk in gen:
                if "content" in chunk:
                    text += chunk["content"]
                    run.emit("token", text=chunk["content"])
                    if len(text) > run.budgets["reply_chars"]:
                        run.emit("notice", text="The reply hit the length limit, so it was cut off.")
                        return text, [], "The reply hit the length limit, so it was cut off."
                    if guards.repeating(text):
                        looped = True
                        break
                for c in chunk.get("tool_calls") or []:
                    calls.append(c)
        finally:
            await gen.aclose()
        if not looped:
            return text, calls, None
        run.emit("discard", reason="repetition")
        if attempt == 0:
            options = {"repeat_penalty": 1.25, "temperature": 0.6}
            continue
        part = text[: max(0, len(text) - 200)].rstrip()
        return part, [], "The model started repeating itself, so I stopped it. The answer above may be incomplete."
    raise AssertionError("unreachable")


_FOLLOWUP_RE = re.compile(
    r"\b(summari[sz]\w*|summeri[sz]\w*|summary|digest|overview|tl;?dr|explain|analy[sz]\w*|what did|what does|how many|count|compare|reply|respond|forward)\b",
    re.I,
)


def _key(name: str, args: dict) -> str:
    return name + json.dumps(args, sort_keys=True)


async def run_agent(run: Run, provider: Provider, messages: list[dict], toolbox: ToolBox | None, user_text: str) -> Turn:
    turn = Turn()
    tools = toolbox.schemas() if toolbox else []
    convo = list(messages)
    nudged = checked = False
    done_keys: dict[str, ToolResult] = {}
    call_n = 0
    try:
        while True:
            run.check()
            text, calls, notice = await _call_model(run, provider, convo, tools)
            if notice and not calls:
                turn.answer, turn.notice = text, notice
                break
            if not calls:
                if tools and not nudged and not run.calls and guards.narrates(text):
                    nudged = True
                    run.emit("discard", reason="narration")
                    convo += [{"role": "assistant", "content": text}, {"role": "user", "content": NUDGE_NARRATION}]
                    continue
                if not checked and (why := guards.unbacked(text, user_text, run.calls)):
                    checked = True
                    run.emit("discard", reason="unbacked", detail=why)
                    convo += [{"role": "assistant", "content": text}, {"role": "user", "content": why}]
                    continue
                turn.answer = text
                break
            # Tool calls.
            ids = []
            for c in calls:
                call_n += 1
                ids.append(f"call_{call_n}")
            amsg = {"role": "assistant", "content": text,
                    "tool_calls": [{"id": i, "name": c["name"], "arguments": c.get("arguments") or {}} for i, c in zip(ids, calls)]}
            convo.append(amsg)
            turn.messages.append(amsg)
            single_render = None
            for cid, c in zip(ids, calls):
                run.check()
                name, args = c["name"], c.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args or "{}")
                    except json.JSONDecodeError:
                        args = {"_raw": args}
                key = _key(name, args)
                run.emit("tool_start", id=cid, name=name, args=args)
                if key in done_keys:
                    prev = done_keys[key]
                    if prev.effect == "read":
                        res = prev
                    else:
                        res = ToolResult(False, "You already made this exact call in this request. Do not repeat it.", effect=prev.effect)
                else:
                    run.count_tool_call()
                    try:
                        res = await toolbox.call(run, name, args)
                    except (Cancelled, BudgetExceeded):
                        raise
                    except Exception as e:  # a bug in a tool must not kill the run
                        res = ToolResult(False, f"The tool failed: {type(e).__name__}: {e}"[:300])
                    if res.ok:
                        done_keys[key] = res
                run.calls.append({"name": name, "args": args, "ok": res.ok, "effect": res.effect, "content": res.content})
                run.emit("tool_end", id=cid, name=name, ok=res.ok, effect=res.effect, content=res.content[:2000],
                         data=res.data, undo=res.undo)
                tmsg = {"role": "tool", "tool_call_id": cid, "name": name, "content": res.content, "ok": res.ok, "undo": res.undo}
                convo.append(tmsg)
                turn.messages.append(tmsg)
                single_render = res.render if (len(calls) == 1 and res.ok and run.model_calls == 1 and not _FOLLOWUP_RE.search(user_text)) else None
            if single_render is not None:
                # A plain lookup: the tool's own rendering is the answer.
                turn.answer = single_render
                run.emit("token", text=single_render)
                break
    except Cancelled:
        turn.notice = "Stopped."
    except BudgetExceeded as e:
        turn.notice = str(e)
    except ProviderError as e:
        turn.notice = str(e)
    if turn.notice:
        run.emit("notice", text=turn.notice)
    return turn
