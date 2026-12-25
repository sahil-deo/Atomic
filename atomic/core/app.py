"""The app contract: what an app folder declares. This and Handle are the whole public API for apps."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass
class Tool:
    """A tool the model (or the app's own panel) can call.

    The model sees it as `<app>_<name>`. Names are verb_noun; the description is one short sentence.
    handler: async (h: Handle, **args) -> JSON-able value
    render:  (result, args) -> markdown or a View, used as the whole answer for a plain lookup
    """
    name: str
    description: str
    handler: Callable[..., Awaitable[Any]]
    params: dict = field(default_factory=dict)       # JSON Schema "properties"
    required: tuple[str, ...] = ()
    render: Callable[[Any, dict], Any] | None = None   # markdown str or View
    model: bool = True                               # False: only the app's panel can call it
    result_chars: int = 4000                         # how much of the result the model sees
    cache: bool = False                              # a slow read: the panel may show the last answer while a new one is fetched

    def schema(self) -> dict:
        return {"type": "object", "properties": self.params, "required": list(self.required)}


@dataclass
class Setting:
    key: str
    label: str
    kind: str = "text"            # text | number | bool | choice | secret
    default: Any = None
    choices: tuple[str, ...] = ()
    help: str = ""


@dataclass
class App:
    id: str
    name: str
    description: str
    icon: str = "box"
    category: str = "Other"                       # the heading it is listed under when picking an app to open
    keywords: tuple[str, ...] = ()
    private: bool = False                         # its data should stay on local models when the owner asks
    uses: dict[str, dict] = field(default_factory=dict)   # core tool name -> limits; this is the app's grant
    tools: list[Tool] = field(default_factory=list)
    settings: list[Setting] = field(default_factory=list)
    panel: bool = False                           # the folder has panel.js
    on_timer: Callable[..., Awaitable[None]] | None = None   # async (h, payload) for timers the app set
    on_start: Callable[..., Awaitable[None]] | None = None   # async (h) once the server is up
    folder: Any = None                            # filled by the loader

    def tool(self, name: str) -> Tool | None:
        return next((t for t in self.tools if t.name == name), None)
