"""SQLite storage for conversations, messages and app data."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', project TEXT, model TEXT,
  created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, conversation TEXT NOT NULL, role TEXT NOT NULL,
  content TEXT NOT NULL DEFAULT '', data TEXT, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS messages_conv ON messages(conversation, id);
CREATE TABLE IF NOT EXISTS app_data (
  app TEXT NOT NULL, tbl TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, updated REAL NOT NULL,
  PRIMARY KEY (app, tbl, key));
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class DB:
    def __init__(self, path: Path | str):
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.lock = threading.Lock()
        self.conn.executescript(SCHEMA)

    def q(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def x(self, sql: str, args: tuple = ()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, args)
            return cur.lastrowid or cur.rowcount

    # conversations

    def create_conversation(self, title: str = "", project: str | None = None, model: str | None = None) -> dict:
        now = time.time()
        cid = new_id()
        self.x("INSERT INTO conversations VALUES (?,?,?,?,?,?)", (cid, title, project, model, now, now))
        return self.conversation(cid)

    def conversation(self, cid: str) -> dict | None:
        rows = self.q("SELECT * FROM conversations WHERE id=?", (cid,))
        return rows[0] if rows else None

    def conversations(self, project: str | None = None) -> list[dict]:
        return self.q("SELECT * FROM conversations ORDER BY updated DESC LIMIT 200")

    def update_conversation(self, cid: str, **fields) -> None:
        fields["updated"] = time.time()
        cols = ", ".join(f"{k}=?" for k in fields)
        self.x(f"UPDATE conversations SET {cols} WHERE id=?", (*fields.values(), cid))

    def delete_conversation(self, cid: str) -> None:
        self.x("DELETE FROM messages WHERE conversation=?", (cid,))
        self.x("DELETE FROM conversations WHERE id=?", (cid,))

    def add_message(self, cid: str, role: str, content: str = "", data: dict | None = None) -> int:
        mid = self.x("INSERT INTO messages (conversation, role, content, data, created) VALUES (?,?,?,?,?)",
                     (cid, role, content, json.dumps(data) if data else None, time.time()))
        self.x("UPDATE conversations SET updated=? WHERE id=?", (time.time(), cid))
        return mid

    def messages(self, cid: str) -> list[dict]:
        rows = self.q("SELECT * FROM messages WHERE conversation=? ORDER BY id", (cid,))
        for r in rows:
            r["data"] = json.loads(r["data"]) if r["data"] else None
        return rows

    # app tables (behind db.* core tools)

    def app_get(self, app: str, tbl: str, key: str):
        rows = self.q("SELECT value FROM app_data WHERE app=? AND tbl=? AND key=?", (app, tbl, key))
        return json.loads(rows[0]["value"]) if rows else None

    def app_put(self, app: str, tbl: str, key: str, value) -> None:
        self.x("INSERT OR REPLACE INTO app_data VALUES (?,?,?,?,?)", (app, tbl, key, json.dumps(value), time.time()))

    def app_delete(self, app: str, tbl: str, key: str) -> bool:
        return self.x("DELETE FROM app_data WHERE app=? AND tbl=? AND key=?", (app, tbl, key)) > 0

    def app_query(self, app: str, tbl: str) -> list[tuple[str, object]]:
        rows = self.q("SELECT key, value FROM app_data WHERE app=? AND tbl=? ORDER BY key", (app, tbl))
        return [(r["key"], json.loads(r["value"])) for r in rows]

    # small key-value store for core state (layouts, keys, pins)

    def kv_get(self, key: str, default=None):
        rows = self.q("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(rows[0]["value"]) if rows else default

    def kv_set(self, key: str, value) -> None:
        self.x("INSERT OR REPLACE INTO kv VALUES (?,?)", (key, json.dumps(value)))
