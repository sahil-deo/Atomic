"""Projects: workspaces that only narrow what is available. The core checks them on every call."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .errors import Denied, ToolError

FIELDS = {"name": "", "instructions": "", "folders": [], "apps": None, "tools_off": [], "mcp": [], "mcp_global": None,
          "model": None, "layout": None, "local_only": False, "atomic_md_hash": None}


class Projects:
    def __init__(self, core):
        self.core = core

    def all(self) -> dict[str, dict]:
        return self.core.db.kv_get("projects", {})

    def get(self, pid: str | None) -> dict | None:
        if not pid:
            return None
        p = self.all().get(pid)
        return {**FIELDS, **p, "id": pid} if p else None

    def save(self, pid: str | None, data: dict) -> dict:
        allp = self.all()
        if not pid:
            pid = re.sub(r"[^a-z0-9]+", "-", (data.get("name") or "project").lower()).strip("-")[:30] or "project"
            base, n = pid, 2
            while pid in allp:
                pid, n = f"{base}-{n}", n + 1
        cur = {**FIELDS, **allp.get(pid, {})}
        for k, v in data.items():
            if k in FIELDS:
                cur[k] = v
        if not cur["name"]:
            raise ToolError("A project needs a name.")
        cur["folders"] = [str(Path(f).expanduser()) for f in cur["folders"]]
        allp[pid] = cur
        self.core.db.kv_set("projects", allp)
        self.core.bus.publish("projects")
        return {**cur, "id": pid}

    def delete(self, pid: str) -> None:
        allp = self.all()
        allp.pop(pid, None)
        self.core.db.kv_set("projects", allp)
        self.core.bus.publish("projects")

    # limits

    def folders(self, pid: str | None) -> list[Path]:
        p = self.get(pid)
        if p is not None:
            return [Path(f).expanduser() for f in p["folders"]]
        shared = self.core.settings.get("folders")
        if not shared:
            docs = Path.home() / "Documents"
            shared = [str(docs if docs.is_dir() else Path.home())]
        return [Path(f).expanduser() for f in shared]

    def check_path(self, pid: str | None, path: str) -> Path:
        """Resolve a path and refuse it unless it is inside one of the allowed folders."""
        roots = [r.resolve() for r in self.folders(pid)]
        if not roots:
            raise Denied("No folders are shared here. Add one in settings or in the project.")
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = roots[0] / p
        p = p.resolve()
        for r in roots:
            if p == r or r in p.parents:
                return p
        where = f"the {self.get(pid)['name']} project" if pid and self.get(pid) else "your shared folders"
        raise Denied(f"{p} is outside {where}. Allowed folders: {', '.join(str(r) for r in roots)}.")

    def check_app(self, pid: str | None, app_id: str) -> None:
        p = self.get(pid)
        if p and p["apps"] is not None and app_id not in p["apps"]:
            raise Denied(f"The {app_id} app is turned off in the {p['name']} project.")

    def check_tool(self, pid: str | None, full_name: str) -> None:
        p = self.get(pid)
        if p and full_name in p["tools_off"]:
            raise Denied(f"{full_name} is turned off in the {p['name']} project.")

    def app_on(self, pid: str | None, app_id: str) -> bool:
        p = self.get(pid)
        return not (p and p["apps"] is not None and app_id not in p["apps"])

    def tool_on(self, pid: str | None, full_name: str) -> bool:
        p = self.get(pid)
        return not (p and full_name in p["tools_off"])

    def mcp_on(self, pid: str | None, server: dict) -> bool:
        """Global servers apply unless the project limits them; project-only servers apply only in their projects."""
        p = self.get(pid)
        if server.get("projects"):
            return bool(p) and p["id"] in server["projects"]
        if p and p["mcp_global"] is not None:
            return server["id"] in p["mcp_global"]
        return True

    # instructions

    def atomic_md(self, pid: str | None) -> tuple[str | None, str | None]:
        """(text, hash) of ATOMIC.md in the project's first folder."""
        p = self.get(pid)
        if not p or not p["folders"]:
            return None, None
        f = Path(p["folders"][0]).expanduser() / "ATOMIC.md"
        try:
            text = f.read_text("utf-8")[:6000]
        except OSError:
            return None, None
        return text, hashlib.sha256(text.encode()).hexdigest()

    def instructions(self, pid: str | None) -> str:
        p = self.get(pid)
        if not p:
            return ""
        parts = [f"Project: {p['name']}."]
        if p["instructions"]:
            parts.append(p["instructions"].strip())
        text, h = self.atomic_md(pid)
        if text and h and h == p["atomic_md_hash"]:
            parts.append(text.strip())
        return "\n".join(parts)
