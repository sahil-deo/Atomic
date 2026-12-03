"""Skills: the owner's named instructions, run by typing /name in chat. Kept in settings under "skills"."""
from __future__ import annotations

import re

from ..core.errors import ToolError

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
MAX_CHARS = 4000   # the instructions share a small model's context with the tools and the history


def check(skills) -> dict:
    """The skills as they will be saved, or a ToolError saying what to change."""
    if not isinstance(skills, dict):
        raise ToolError("Skills must be a list of names and instructions.")
    out = {}
    for name, s in skills.items():
        if not NAME.fullmatch(name):
            raise ToolError(f"The skill name {name!r} must be lower-case letters, digits and dashes, up to 32.")
        s = s if isinstance(s, dict) else {}
        body = str(s.get("instructions") or "").strip()
        if not body:
            raise ToolError(f"The skill /{name} needs instructions.")
        if len(body) > MAX_CHARS:
            raise ToolError(f"The skill /{name} is too long: keep it under {MAX_CHARS} characters.")
        out[name] = {"description": str(s.get("description") or "").strip()[:200], "instructions": body}
    return out


def expand(text: str, skills: dict) -> tuple[str, str | None]:
    """What the model is asked, and the skill used. Text that names no skill is returned unchanged."""
    m = re.match(r"/([a-z0-9-]+)(?:\s+|$)", text)
    skill = skills.get(m.group(1)) if m else None
    if not skill:
        return text, None
    rest = text[m.end():].strip()
    return skill["instructions"] + (f"\n\n{rest}" if rest else ""), m.group(1)
