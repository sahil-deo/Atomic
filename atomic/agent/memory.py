"""Facts the owner asked the agent to remember. Each records its source and, if relevant, its project or app."""
from __future__ import annotations

import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory (
  id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, source TEXT NOT NULL DEFAULT '',
  project TEXT, app TEXT, created REAL NOT NULL);
"""


class Memory:
    def __init__(self, db):
        self.db = db
        db.conn.executescript(SCHEMA)

    def add(self, text: str, source: str = "", project: str | None = None, app: str | None = None) -> int:
        return self.db.x("INSERT INTO memory (text, source, project, app, created) VALUES (?,?,?,?,?)",
                         (text.strip(), source, project, app, time.time()))

    def all(self, project: str | None = None, everything: bool = False) -> list[dict]:
        if everything:
            return self.db.q("SELECT * FROM memory ORDER BY id")
        # Facts from a project stay in it; global facts apply everywhere.
        return self.db.q("SELECT * FROM memory WHERE project IS NULL OR project=? ORDER BY id", (project,))

    def update(self, mid: int, text: str) -> None:
        self.db.x("UPDATE memory SET text=? WHERE id=?", (text.strip(), mid))

    def delete(self, mid: int) -> dict | None:
        rows = self.db.q("SELECT * FROM memory WHERE id=?", (mid,))
        self.db.x("DELETE FROM memory WHERE id=?", (mid,))
        return rows[0] if rows else None

    def restore(self, row: dict) -> None:
        self.db.x("INSERT INTO memory (id, text, source, project, app, created) VALUES (?,?,?,?,?,?)",
                  (row["id"], row["text"], row["source"], row["project"], row["app"], row["created"]))

    def block(self, project: str | None) -> str:
        facts = self.all(project)
        if not facts:
            return ""
        return "Things the owner asked you to remember:\n" + "\n".join(f"- {f['text']}" for f in facts[-40:])
