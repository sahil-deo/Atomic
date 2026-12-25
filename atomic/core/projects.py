"""Projects: a project is a folder, opened in Code and shared with Atomic.

The open project is where Code and its tools start (Core.ctx keeps it from every other app). It does not narrow anything:
the owner's shared folders and the other projects stay within reach.
"""
from __future__ import annotations

import re
from pathlib import Path

from .errors import Denied, ToolError

# Files and folders that mark the root of a code project, for the folder browser.
MARKS = (".git", "package.json", "pyproject.toml", "Cargo.toml", "go.mod", "pom.xml", "build.gradle", "Gemfile", "composer.json",
         "CMakeLists.txt", "Makefile", "requirements.txt")


class Projects:
    def __init__(self, core):
        self.core = core

    def all(self) -> dict[str, dict]:
        """id -> {name, path}. A project from before they were folders keeps its first folder, and is left out without one."""
        saved = self.core.db.kv_get("projects", {})
        return {pid: {"name": p.get("name") or pid, "path": path} for pid, p in saved.items()
                if (path := p.get("path") or next(iter(p.get("folders") or []), None))}

    def get(self, pid: str | None) -> dict | None:
        p = self.all().get(pid) if pid else None
        return {"id": pid, **p, "missing": not Path(p["path"]).is_dir()} if p else None

    def list(self) -> list[dict]:
        return [self.get(pid) for pid in self.all()]

    def add(self, path: str) -> dict:
        """The project in this folder, made if it is new."""
        if not str(path or "").strip():
            raise ToolError("Choose a folder.")
        p = Path(path).expanduser().resolve()
        if not p.is_dir():
            raise ToolError(f"{p} is not a folder.")
        if p == Path(p.anchor) or p == Path.home().resolve():
            raise ToolError("That would share everything on this computer. Choose a folder inside it.")
        every = self.all()
        for pid, old in every.items():
            if Path(old["path"]).expanduser().resolve() == p:
                return self.get(pid)
        base = re.sub(r"[^a-z0-9]+", "-", p.name.lower()).strip("-")[:30] or "project"
        pid, n = base, 2
        while pid in every:
            pid, n = f"{base}-{n}", n + 1
        self._save({**every, pid: {"name": p.name, "path": str(p)}})
        return self.get(pid)

    def remove(self, pid: str) -> None:
        """Forget the project. Its files stay."""
        self._save({k: v for k, v in self.all().items() if k != pid})

    def _save(self, every: dict) -> None:
        self.core.db.kv_set("projects", every)
        self.core.bus.publish("projects")

    def holding(self, path: str | Path) -> dict | None:
        """The project a file is in: the innermost, if one is inside another."""
        p = Path(path).expanduser().resolve()
        inside = [(root, pid) for pid, x in self.all().items() if (root := Path(x["path"]).expanduser().resolve()) == p or root in p.parents]
        return self.get(max(inside, key=lambda x: len(x[0].parts))[1]) if inside else None

    def browse(self, path: str | None) -> dict:
        """The folders inside a folder, for choosing a project."""
        p = Path(path or Path.home()).expanduser().resolve()
        if not p.is_dir():
            raise ToolError(f"{p} is not a folder.")
        found = []
        try:
            for c in p.iterdir():
                try:
                    if not c.name.startswith(".") and c.is_dir():
                        found.append({"name": c.name, "path": str(c), "project": any((c / m).exists() for m in MARKS)})
                except OSError:
                    continue
        except OSError:
            raise ToolError(f"Atomic may not look inside {p}.")
        found.sort(key=lambda x: x["name"].lower())
        return {"path": str(p), "name": p.name or str(p), "parent": str(p.parent) if p.parent != p else None, "folders": found[:1000]}

    # what may be reached

    def folders(self, pid: str | None) -> list[Path]:
        """The open project first, then the shared folders, then the other projects."""
        every = self.all()
        shared = self.core.settings.get("folders")
        if not shared:
            docs = Path.home() / "Documents"
            shared = [str(docs if docs.is_dir() else Path.home())]
        paths = [*([every[pid]["path"]] if pid in every else []), *shared, *(p["path"] for p in every.values())]
        return [Path(f).expanduser() for f in dict.fromkeys(paths)]

    def check_path(self, pid: str | None, path: str) -> Path:
        """Resolve a path and refuse it unless it is inside a project or a shared folder."""
        roots = [r.resolve() for r in self.folders(pid)]
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = roots[0] / p
        p = p.resolve()
        if any(p == r or r in p.parents for r in roots):
            return p
        raise Denied(f"{p} is outside your projects and shared folders. Allowed folders: {', '.join(str(r) for r in roots)}.")

    def about(self, pid: str | None) -> str:
        """For the model: which project is open in Code."""
        p = self.get(pid)
        return f"The project open in Code is {p['name']}, in {p['path']}. Only the Code tools start there; other tools need the full path." if p else ""
