"""Views: what a read tool's `render=` can return instead of markdown, so the chat shows a list with buttons.

    View(title="Open to-dos", items=[Item("Buy milk", meta="today 17:00",
                                          actions=[Action("Done", "complete_todo", todo="r1a2")])])

The model never writes a view; the app's own code builds it from the tool's result. A button runs one of the
app's own tools with fixed arguments, as the owner, like a button in its panel: no model call. Give `confirm=True`
for anything that deletes or sends, so it needs a second click.

`text` is the markdown kept in the conversation and shown to the model. Left out, it is made from the view.
"""
from __future__ import annotations

from typing import Any

MAX_ITEMS = 50


class Action:
    def __init__(self, label: str, tool: str, confirm: bool = False, **args: Any):
        self.label, self.tool, self.confirm, self.args = label, tool, confirm, {k: v for k, v in args.items() if v is not None}


class Item:
    def __init__(self, title: str, detail: str = "", meta: str = "", actions: list[Action] | tuple = (), muted: bool = False,
                 link: str = ""):
        self.title, self.detail, self.meta, self.actions, self.muted = title, detail, meta, list(actions), muted
        self.link = link if link.startswith(("https://", "http://")) else ""   # opened in a new tab


class View:
    def __init__(self, title: str = "", items: list[Item] | None = None, fields: list[tuple[str, Any]] | None = None,
                 actions: list[Action] | tuple = (), empty: str = "Nothing to show.", text: str | None = None):
        self.title, self.items, self.fields = title, items, fields
        self.actions, self.empty, self._text = list(actions), empty, text

    def markdown(self) -> str:
        if self._text is not None:
            return self._text
        if self.items is not None and not self.items:
            return self.empty
        lines = [f"{self.title}:"] if self.title else []
        for it in (self.items or [])[:MAX_ITEMS]:
            line = f"- {it.title}"
            if it.meta:
                line += f" ({it.meta})"
            if it.detail:
                line += f" — {it.detail}"
            lines.append(line)
        for label, value in self.fields or []:
            lines.append(f"- **{label}:** {value}")
        return "\n".join(lines) or self.empty

    def to_dict(self, app) -> dict:
        """The JSON the chat draws. Buttons may only run this app's own tools."""
        def act(a: Action) -> dict | None:
            if not app.tool(a.tool):
                return None
            return {"label": a.label, "tool": f"{app.id}_{a.tool}", "args": a.args, **({"confirm": True} if a.confirm else {})}

        def acts(lst) -> list[dict]:
            return [d for d in (act(a) for a in lst) if d]

        out: dict = {"title": self.title, "empty": self.empty}
        if self.items is not None:
            out["items"] = [{"title": str(it.title), "detail": str(it.detail), "meta": str(it.meta), "actions": acts(it.actions),
                             **({"muted": True} if it.muted else {}), **({"link": it.link} if it.link else {})}
                            for it in self.items[:MAX_ITEMS]]
        if self.fields is not None:
            out["fields"] = [[str(k), str(v)] for k, v in self.fields]
        if self.actions:
            out["actions"] = acts(self.actions)
        return out


def rendered(app, tool, value: Any, args: dict) -> tuple[str | None, dict | None]:
    """Run a tool's render= safely: (markdown, view JSON or None)."""
    if not tool.render:
        return None, None
    try:
        r = tool.render(value, args)
    except Exception:
        return None, None
    if isinstance(r, View):
        return r.markdown(), r.to_dict(app)
    return r, None


def form_for(app, tool, args: dict) -> dict:
    """A form for a call that is missing required arguments, built from the tool's own argument list."""
    fields = []
    for name, spec in tool.params.items():
        kind = spec.get("type", "string")
        if kind == "array" and (spec.get("items") or {}).get("type", "string") != "string":
            continue
        if kind not in ("string", "integer", "number", "boolean", "array"):
            continue
        f = {"name": name, "label": name.replace("_", " ").capitalize(), "type": kind,
             "help": spec.get("description", ""), "required": name in tool.required}
        if spec.get("enum"):
            f["enum"] = list(spec["enum"])
        if args.get(name) not in (None, ""):
            f["value"] = args[name]
        fields.append(f)
    # Required first, so a short form shows what is missing at the top.
    fields.sort(key=lambda f: not f["required"])
    return {"tool": f"{app.id}_{tool.name}", "title": f"{app.name}: {tool.name.replace('_', ' ')}", "fields": fields}
