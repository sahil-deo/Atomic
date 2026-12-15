"""The agent loop: model calls, tool calls, budgets, guards and streaming to the UI.

Messages use one neutral shape that every provider converts:
  {"role": "system"|"user"|"assistant", "content": str, "tool_calls"?: [{"id", "name", "arguments"}]}
  {"role": "tool", "tool_call_id": str, "name": str, "content": str}
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Protocol

from . import guards
from .providers import Provider, ProviderError
from .run import BudgetExceeded, Cancelled, Run

log = logging.getLogger("atomic.agent")


@dataclass
class ToolResult:
    ok: bool
    content: str                 # what the model sees
    effect: str = "read"
    render: str | None = None    # markdown answer for a plain lookup, no second model call
    data: object = None          # what the UI sees
    undo: str | None = None      # id of an undo record
    view: dict | None = None     # a list or details with buttons, built by the app (core/view.py)
    form: dict | None = None     # required arguments were missing: a form for the owner to fill in


class ToolBox(Protocol):
    def schemas(self) -> list[dict]: ...
    async def call(self, run: Run, name: str, args: dict) -> ToolResult: ...


@dataclass
class Turn:
    answer: str = ""
    messages: list[dict] = field(default_factory=list)   # new assistant/tool messages to keep in history
    notice: str | None = None
    view: dict | None = None     # shown in place of the answer's markdown
    form: dict | None = None     # shown under the answer, for the owner to finish the call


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
        run._last_usage = {}
        run.emit("model_start", attempt=attempt)
        gen = _stream(run, provider, messages, tools, options)
        t_model = time.monotonic()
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
                if chunk.get("usage"):
                    run._last_usage = chunk["usage"]
        finally:
            await gen.aclose()
            log.info("model call run=%s %s attempt=%d tools=%d out_chars=%d %.1fs usage=%s", run.id,
                     getattr(provider, "model", None) or getattr(provider, "cfg", {}).get("model", "?"), attempt, len(calls),
                     len(text), time.monotonic() - t_model, run._last_usage or "-")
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


# Some servers (Groq) refuse the whole reply when the model calls a tool it was not given.
_UNKNOWN_TOOL = re.compile(r"attempted to call tool '([^']*)' which was not in request\.tools")


def _key(name: str, args: dict) -> str:
    return name + json.dumps(args, sort_keys=True)


async def run_agent(run: Run, provider: Provider, messages: list[dict], toolbox: ToolBox | None, user_text: str, db=None) -> Turn:
    turn = Turn()
    tools = toolbox.schemas() if toolbox else []
    convo = list(messages)
    nudged = checked = corrected = False
    done_keys: dict[str, ToolResult] = {}
    call_n = 0
    try:
        while True:
            run.check()
            tools = toolbox.schemas() if toolbox else []
            t_model = time.monotonic()
            try:
                text, calls, notice = await _call_model(run, provider, convo, tools)
                if db is not None:
                    dur_ms = (time.monotonic() - t_model) * 1000
                    u = getattr(run, "_last_usage", None) or {}
                    out_tok = int(u.get("completion") or u.get("completion_tokens") or u.get("output_tokens") or u.get("candidatesTokenCount") or 0)
                    gen_ms = float(u.get("eval_ms") or dur_ms)
                    tps = round(out_tok / (gen_ms / 1000.0), 1) if (out_tok > 0 and gen_ms > 0) else 0.0
                    tool_names = [t.get("name", "") for t in tools if t.get("name")]
                    detail_ok = f"tools ({len(tool_names)}): {', '.join(tool_names)}" if tool_names else "tools (0)"
                    db.record_telemetry(
                        "model",
                        getattr(provider, "model", None) or getattr(provider, "name", None) or type(provider).__name__,
                        target=getattr(provider, "kind", "") or type(provider).__name__,
                        run_id=run.id,
                        conversation=run.conversation,
                        ok=True,
                        duration_ms=dur_ms,
                        tokens=out_tok,
                        tok_per_sec=tps,
                        detail=detail_ok,
                    )
            except Exception as exc:
                if db is not None:
                    db.record_telemetry(
                        "model",
                        getattr(provider, "model", None) or getattr(provider, "name", None) or type(provider).__name__,
                        target=getattr(provider, "kind", "") or type(provider).__name__,
                        run_id=run.id,
                        conversation=run.conversation,
                        ok=False,
                        duration_ms=(time.monotonic() - t_model) * 1000,
                        detail=f"{type(exc).__name__}: {exc}",
                    )
                invented = _UNKNOWN_TOOL.search(str(exc)) if isinstance(exc, ProviderError) else None
                if not invented or corrected:
                    raise
                corrected = True
                run.emit("discard", reason="unknown_tool")
                names = ", ".join(t["name"] for t in tools)
                convo.append({"role": "user", "content": f"There is no tool called {invented.group(1)}. Use only these: {names}. "
                              "For anything else, call tools_list_categories, then tools_load_category."})
                continue
            if notice and not calls:
                turn.answer, turn.notice = text, notice
                break
            if not calls:
                if tools and not nudged and not run.calls and (guards.narrates(text) or guards.refuses(text)):
                    is_refusal = guards.refuses(text)
                    nudged = True
                    run.emit("discard", reason="refusal" if is_refusal else "narration")
                    names = [t.get("name", "") for t in tools[:6]]
                    has_disc = any(t.get("name") == "tools_list_categories" for t in tools)
                    extra_hint = " If the tool you need is not listed yet, call tools_list_categories and tools_load_category." if has_disc else ""
                    nudge = (
                        f"You DO have tools available in this request ({', '.join(names)}).{extra_hint} "
                        "Call the right tool now instead of saying it is not available."
                        if is_refusal else NUDGE_NARRATION
                    )
                    convo += [{"role": "assistant", "content": text}, {"role": "user", "content": nudge}]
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
                    "tool_calls": [{"id": i, "name": c["name"], "arguments": c.get("arguments") or {},
                                    **({"extra": c["extra"]} if c.get("extra") else {})} for i, c in zip(ids, calls)]}
            convo.append(amsg)
            turn.messages.append(amsg)
            single_render = single_view = form = None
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
                        # Say so, or a small model asks again until it runs out of calls.
                        res = ToolResult(prev.ok, "You already made this call. Do not repeat it: use this result and take the next step.\n"
                                         + prev.content, effect=prev.effect, data=prev.data)
                    else:
                        res = ToolResult(False, "You already made this exact call in this request. Do not repeat it.", effect=prev.effect)
                else:
                    run.count_tool_call()
                    t_tool = time.monotonic()
                    try:
                        res = await toolbox.call(run, name, args)
                    except (Cancelled, BudgetExceeded):
                        raise
                    except Exception as e:  # a bug in a tool must not kill the run
                        res = ToolResult(False, f"The tool failed: {type(e).__name__}: {e}"[:300])
                    dur_ms = round((time.monotonic() - t_tool) * 1000, 1)
                    (log.info if res.ok else log.warning)("tool %s run=%s ok=%s %.0f ms%s", name, run.id, res.ok, dur_ms,
                                                          "" if res.ok else ": " + res.content[:200])
                    if db is not None:
                        db.record_telemetry(
                            "tool",
                            name,
                            target=name.split("_", 1)[0] if "_" in name else "",
                            run_id=run.id,
                            conversation=run.conversation,
                            ok=res.ok,
                            duration_ms=dur_ms,
                            detail="" if res.ok else res.content[:200],
                        )
                    if res.ok:
                        done_keys[key] = res
                run.calls.append({"name": name, "args": args, "ok": res.ok, "effect": res.effect, "content": res.content})
                run.emit("tool_end", id=cid, name=name, ok=res.ok, effect=res.effect, content=res.content[:2000],
                         data=res.data, undo=res.undo, view=res.view)
                tmsg = {"role": "tool", "tool_call_id": cid, "name": name, "content": res.content, "ok": res.ok, "undo": res.undo,
                        "view": res.view}
                form = form or res.form
                convo.append(tmsg)
                turn.messages.append(tmsg)
                single_render = res.render if (len(calls) == 1 and res.ok and run.model_calls == 1 and not getattr(run, "skill", None)
                                                and not _FOLLOWUP_RE.search(user_text)) else None
                single_view = res.view if single_render is not None else None
            if form is not None:
                # A call was missing details: the owner finishes it on a form, so no second model call.
                turn.answer, turn.form = "I need a few more details to do that.", form
                run.emit("token", text=turn.answer)
                run.emit("form", form=form)
                break
            if single_render is not None:
                # A plain lookup: the tool's own rendering is the answer.
                turn.answer, turn.view = single_render, single_view
                run.emit("token", text=single_render)
                if single_view:
                    turn.messages[-1]["view"] = None   # shown as the answer, so not again in the tool's chip
                    run.emit("view", view=single_view)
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
