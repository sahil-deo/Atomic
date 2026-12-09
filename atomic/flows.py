"""Flows: an agent whose steps are written out, not left to the model.

  when:  a new GitHub issue or pull request, email, Slack or Telegram message, or a new file in a folder
  steps: notify, run a script, wait for a file, post to Slack or Telegram, add to a note
Every new item at the trigger starts its own run. A run goes through the steps in order and can wait for a file for
hours; it is kept in the database, so it survives restarts. Text in a step may hold {name}: a field of the item or what
an earlier step produced. A script gets the same as environment variables (ATOMIC_NAME) and never has them pasted into
its command, so what others write cannot become code.
"""
from __future__ import annotations

import asyncio
import glob
import hashlib
import json
import os
import re
import time
from pathlib import Path

from . import watching
from .agent.run import Cancelled, Run
from .core.errors import Denied, ToolError
from .core.notify import notify_owner
from .core.shell import SECRET_PATHS, argv, classify, default_shell
from .watching import headline, item_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS flow_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, agent TEXT NOT NULL, run INTEGER NOT NULL, started REAL NOT NULL,
  status TEXT NOT NULL, step INTEGER NOT NULL DEFAULT 0, vars TEXT NOT NULL, flow TEXT NOT NULL, wait TEXT);
CREATE TABLE IF NOT EXISTS flow_seen (agent TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY (agent, key));
"""
OWNER = "agent"        # the scheduler's owner name for agents, which also keeps this flow's timer (atomic/agents.py)
KEEP_RUNS = 100        # runs listed per agent, as in atomic/agents.py
WHEN = ("github_pr", "github_issue", "email", "slack_message", "telegram_message", "file")
STEPS = ("notify", "script", "wait_file", "slack", "telegram", "note")
VARS = {   # what the item gives to {name}
    "github_pr": ("number", "title", "author", "branch", "repo", "url"),
    "github_issue": ("number", "title", "author", "state", "labels", "repo", "url"),
    "email": ("subject", "from", "date", "id", "account"),
    "slack_message": ("from", "text", "ts", "channel"),
    "telegram_message": ("from", "text", "id", "channel"),
    "file": ("file", "name", "folder", "content"),
}
LABEL = {"github_pr": "New pull request", "github_issue": "New issue", "email": "New email", "slack_message": "New Slack message",
         "telegram_message": "New Telegram message", "file": "New file"}
APP = {"github_pr": "github", "github_issue": "github", "email": "gmail", "slack_message": "slack", "telegram_message": "telegram",
       "slack": "slack", "telegram": "telegram", "note": "notes"}
CHECK_MINUTES = 1       # waits and folders
POLL_MINUTES = 5        # GitHub, mail and chats
MAX_NEW_ITEMS = 10      # per look; the rest are picked up by the next one
MAX_STEPS = 12
MAX_FILE = 100_000      # characters of a file that are read
SETTLE = 1.0            # seconds a file must stay unchanged before it counts as written
PARTIAL = (".tmp", ".part", ".crdownload", ".swp")
TEMPLATE = re.compile(r"\{([A-Za-z_]\w*)\}")
NAME = re.compile(r"[a-z_][a-z0-9_]*$")


def render(template: str, values: dict) -> str:
    return TEMPLATE.sub(lambda m: values.get(m.group(1), ""), template)


def text_of(value) -> str:
    if value is None:
        return ""
    return ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)


def file_item(path: Path, content: bool = False) -> dict:
    item = {"file": str(path), "name": path.name, "folder": str(path.parent)}
    if content:
        item["content"] = path.read_text(encoding="utf-8", errors="replace")[:MAX_FILE]
    return item


def item_vars(when: dict, item: dict) -> dict[str, str]:
    kind, known = when["type"], dict(item)
    if kind.startswith("github"):
        known["repo"] = when["repo"]
        known["url"] = f"https://github.com/{when['repo']}/{'pull' if kind == 'github_pr' else 'issues'}/{item.get('number')}"
    elif kind.endswith("_message"):
        known["channel"] = when["channel"]
    return {k: text_of(known.get(k)) for k in VARS[kind]}


def where(when: dict) -> str:
    kind = when["type"]
    if kind.startswith("github"):
        return f"a new {'pull request' if kind == 'github_pr' else 'issue'} arrives in {when['repo']}"
    if kind == "email":
        return "a new email arrives" + (f" from {when['from']}" if when["from"] else "")
    if kind == "file":
        return f"a new file {when['match']} appears in {when['folder']}"
    return f"a new {'Slack' if kind == 'slack_message' else 'Telegram'} message arrives in {when['channel']}"


def does(step: dict) -> str:
    kind = step["type"]
    return {"notify": "notify me", "script": "run a script", "wait_file": f"wait for {step.get('match')} in {step.get('folder')}",
            "slack": f"post to Slack {step.get('channel')}", "telegram": f"send to {step.get('channel')} on Telegram",
            "note": f"add to {step.get('page')}"}[kind]


def describe(flow: dict) -> str:
    return f"When {where(flow['when'])}: " + ", then ".join(does(s) for s in flow["steps"]) + "."


def apps_used(flow: dict) -> list[str]:
    names = [APP.get(flow["when"]["type"]), *(APP.get(s["type"]) for s in flow["steps"])]
    return list(dict.fromkeys(n for n in names if n))


def _folder(path: str) -> str:
    if not path:
        raise ToolError("Which folder?")
    if SECRET_PATHS.search(path):
        raise ToolError("It cannot watch a folder of keys or credentials.")
    return path


def _pattern(match: str) -> str:
    if re.search(r"[\\/]|\.\.", match):
        raise ToolError("A file name pattern is one name, like report-{number}.md, with no folders in it.")
    return match


class Flows:
    def __init__(self, srv):
        self.srv = srv
        self.db = srv.db
        self.db.conn.executescript(SCHEMA)
        self.db.x("UPDATE flow_runs SET status='interrupted' WHERE status='running'")
        self.busy: set[int] = set()
        self.polling: set[str] = set()
        self.live: dict[int, tuple[str, Run]] = {}   # run -> (agent, the Run of its current step)
        self.tasks: dict[int, asyncio.Task] = {}
        self.polled: dict[str, float] = {}
        self.later: set[asyncio.Task] = set()

    # definition

    def clean(self, raw: dict) -> dict:
        """A flow as it will be saved, or a ToolError saying what to change."""
        w, steps = raw.get("when") or {}, raw.get("steps") or []
        kind = w.get("type")
        if kind not in WHEN:
            raise ToolError("Say what starts it: a new pull request, issue, email, Slack or Telegram message, or file.")
        text = lambda d, k: str(d.get(k) or "").strip()
        when = {"type": kind}
        if kind.startswith("github"):
            when["repo"] = text(w, "repo").removeprefix("https://github.com/").strip("/")
            if when["repo"].count("/") != 1:
                raise ToolError("Which repository? Write it as owner/name.")
        elif kind == "email":
            when.update({"from": text(w, "from"), "account": text(w, "account")})
        elif kind == "file":
            when.update({"folder": _folder(text(w, "folder")), "match": _pattern(text(w, "match") or "*")})
        else:
            when["channel"] = text(w, "channel")
            if not when["channel"]:
                raise ToolError(f"Which {'Slack channel' if kind == 'slack_message' else 'Telegram chat'} should it watch?")
        if not steps:
            raise ToolError("Add at least one step.")
        if len(steps) > MAX_STEPS:
            raise ToolError(f"A flow can have {MAX_STEPS} steps at most.")
        known = list(VARS[kind])
        out = [self._step(s, n, known) for n, s in enumerate(steps, 1)]
        # What it posts in the chat it watches would start it again.
        own = {"slack_message": "slack", "telegram_message": "telegram"}.get(kind)
        if own and any(s["type"] == own and s["channel"].lower() == when["channel"].lower() for s in out):
            raise ToolError("A step posts where it is watching, so it would start itself. Choose another place.")
        return {"when": when, "steps": out}

    def _step(self, raw: dict, n: int, known: list[str]) -> dict:
        """One step as it will be saved. `known` grows by what the step produces."""
        kind = str(raw.get("type") or "")
        fail = lambda why: ToolError(f"Step {n}: {why}")
        if kind not in STEPS:
            raise fail("choose what it does.")
        text = lambda k: str(raw.get(k) or "").strip()
        step = {"type": kind}

        def need(key: str, ask: str, template: bool = False) -> None:
            step[key] = text(key)
            if not step[key]:
                raise fail(ask)
            for name in TEMPLATE.findall(step[key]) if template else ():
                if name not in known:
                    raise fail("{" + name + "} is not available here. You can use: " + " ".join("{" + k + "}" for k in known))

        def number(key: str, default: float, low: float, high: float) -> float:
            try:
                return min(max(float(raw.get(key) or default), low), high)
            except (TypeError, ValueError):
                raise fail(f"{key} must be a number.")

        def produces(default: str) -> None:
            name = text("as") or default
            if not NAME.match(name) or name in known or f"{name}_file" in known:
                raise fail(f"{name!r} cannot be used as a name here: use lower-case letters, digits and _, and not one already in use.")
            step["as"] = name

        if kind == "script":
            need("command", "which command should it run?")
            for m in re.finditer(r"(?<!\$)\{([A-Za-z_]\w*)\}", step["command"]):   # ${HOME} is the shell's own
                if m.group(1) in known:
                    raise fail("{" + m.group(1) + "} is not filled into a command, so what others write cannot become code. "
                               f"Write $ATOMIC_{m.group(1).upper()} instead.")
            refused = classify(step["command"])
            if refused["class"] == "refuse":
                raise fail(refused["reason"])
            step["timeout"] = number("timeout", 10, 0.5, 240)
            produces("output")
            known.append(step["as"])
        elif kind == "wait_file":
            need("folder", "which folder will the file appear in?")
            _folder(step["folder"])
            step["match"] = _pattern(text("match") or "*")
            for name in TEMPLATE.findall(step["match"]):
                if name not in known:
                    raise fail("{" + name + "} is not available here. You can use: " + " ".join("{" + k + "}" for k in known))
            step["hours"] = number("hours", 24, 0.1, 24 * 30)
            produces("report")
            known += [step["as"], f"{step['as']}_file"]
        else:
            if kind in ("slack", "telegram"):
                need("channel", f"which {'Slack channel' if kind == 'slack' else 'Telegram chat'}?")
            if kind == "note":
                need("page", "which note?")
            need("text", "write the message.", template=True)
        return step

    def arm(self, a: dict) -> None:
        """Check every minute while it is on. The first look only remembers what is already there."""
        self.srv.core.timers.set(OWNER, f"{a['id']}:flow", {"every_minutes": CHECK_MINUTES, "skip_missed": True}, {}, a["project"])
        self.polled.pop(a["id"], None)
        task = asyncio.ensure_future(self.tick(a, force=True))
        self.later.add(task)
        task.add_done_callback(self.later.discard)

    def forget(self, aid: str) -> None:
        self.stop(aid)
        self.db.x("DELETE FROM flow_runs WHERE agent=?", (aid,))
        self.db.x("DELETE FROM flow_seen WHERE agent=?", (aid,))

    def state(self, aid: str) -> dict:
        n = self.db.q("SELECT COUNT(*) AS n FROM flow_runs WHERE agent=? AND status IN ('running','waiting')", (aid,))[0]["n"]
        return {"open": n, "approve": any(r.waiting for who, r in self.live.values() if who == aid)}

    # the trigger

    def _new_run(self, a: dict, row: dict | None = None) -> Run:
        run = Run(f"{OWNER}:{a['id']}", self.srv.bus, dict(self.srv.settings.get("budgets")), a["project"])
        run.origin = "job"   # an approval card also sends a system notification
        if row:
            self.live[row["id"]] = (a["id"], run)
        return run

    @staticmethod
    def _files(folder: str, match: str, since: float = 0.0) -> list[Path]:
        """Whole files in a folder that match, written since a time, oldest first."""
        base, found = Path(folder).expanduser(), []
        if base.is_dir():
            for p in base.glob(match):
                try:
                    if p.is_file() and not p.name.startswith(".") and not p.name.endswith(PARTIAL) and (m := p.stat().st_mtime) >= since:
                        found.append((m, p))
                except OSError:
                    continue
        return [p for _, p in sorted(found)]

    @staticmethod
    async def _settled(path: Path) -> bool:
        """A file still being written is not ready."""
        try:
            before = path.stat()
            await asyncio.sleep(SETTLE)
            after = path.stat()
        except OSError:
            return False
        return (before.st_size, before.st_mtime) == (after.st_size, after.st_mtime)

    async def _look(self, a: dict) -> dict[str, dict]:
        """{key: item} at the trigger now, oldest first."""
        when = a["flow"]["when"]
        if when["type"] == "file":
            if not Path(when["folder"]).expanduser().is_dir():
                raise ToolError(f"There is no folder {when['folder']}.")
            return {str(p): file_item(p) for p in self._files(when["folder"], when["match"])}
        items = await watching.look(self.srv, when, lambda: self._new_run(a))
        return {item_key(when, i): i for i in reversed(items)}

    def _mark(self, when: dict) -> str:
        """Remembered with the seen items, so that changing what is watched starts afresh."""
        accounts = watching.accounts(self.srv, when) if when["type"] == "email" else []
        return "source:" + hashlib.sha256(json.dumps([when, sorted(accounts)], sort_keys=True).encode()).hexdigest()[:12]

    def _error(self, a: dict, message: str | None) -> None:
        if a.get("check_error") != message:   # said once, and shown on the agent
            self.srv.agents.update(a["id"], check_error=message)
            if message:
                self.srv.agents.log(a["id"], "error", f"Could not check: {message}")

    async def poll(self, a: dict, force: bool = False) -> int:
        """Look at the trigger and start a run for each new item. Returns how many started."""
        aid, when = a["id"], a["flow"]["when"]
        if aid in self.polling or not (force or when["type"] == "file" or time.monotonic() - self.polled.get(aid, -1e9) >= POLL_MINUTES * 60):
            return 0
        self.polling.add(aid)
        try:
            self.polled[aid] = time.monotonic()
            try:
                found = await self._look(a)
            except (ToolError, Denied) as e:
                self._error(a, str(e)[:300])
                return 0
            self._error(a, None)
            seen = {r["key"] for r in self.db.q("SELECT key FROM flow_seen WHERE agent=?", (aid,))}
            mark = self._mark(when)
            first = mark not in seen
            if first:
                self.db.x("DELETE FROM flow_seen WHERE agent=?", (aid,))
                self.db.x("INSERT INTO flow_seen VALUES (?,?)", (aid, mark))
                seen = set()
            fresh = [(k, i) for k, i in found.items() if k not in seen]
            if not first:
                fresh = fresh[:MAX_NEW_ITEMS]
                if when["type"] == "file":
                    fresh = [(k, i) for k, i in fresh if await self._settled(Path(i["file"]))]
            for key, _ in fresh:
                self.db.x("INSERT OR IGNORE INTO flow_seen VALUES (?,?)", (aid, key))
            if not first:
                for _, item in fresh:
                    self._start(a, item)
            return 0 if first else len(fresh)
        finally:
            self.polling.discard(aid)

    async def tick(self, a: dict, force: bool = False) -> int:
        """Once a minute: look at the trigger, and look again for the file every waiting run needs."""
        a = self.srv.agents.get(a["id"])
        if not a or not a["enabled"] or not a.get("flow"):
            return 0
        started = await self.poll(a, force)
        for r in self.db.q("SELECT id FROM flow_runs WHERE agent=? AND status='waiting'", (a["id"],)):
            self._spawn(a["id"], r["id"])
        return started

    # one run

    def _start(self, a: dict, item: dict) -> None:
        aid, flow = a["id"], a["flow"]
        when = flow["when"]
        values = item_vars(when, file_item(Path(item["file"]), True) if when["type"] == "file" else item)
        about = item["name"] if when["type"] == "file" else headline(when, item)
        cause = f"{LABEL[when['type']]}: {about}"[:150]
        run = self.db.x("INSERT INTO agent_runs (agent, started, cause, status) VALUES (?,?,?,?)",
                        (aid, self.srv.core.now().timestamp(), cause, "running"))
        self.db.x("DELETE FROM agent_runs WHERE agent=? AND id NOT IN (SELECT id FROM agent_runs WHERE agent=? ORDER BY id DESC LIMIT ?)",
                  (aid, aid, KEEP_RUNS))
        self.db.x("DELETE FROM flow_runs WHERE agent=? AND run NOT IN (SELECT id FROM agent_runs WHERE agent=?)", (aid, aid))
        fid = self.db.x("INSERT INTO flow_runs (agent, run, started, status, vars, flow) VALUES (?,?,?,?,?,?)",
                        (aid, run, time.time(), "running", json.dumps(values), json.dumps(flow)))
        self.srv.agents.log(aid, "note", cause, run=run)
        self._spawn(aid, fid)

    def _spawn(self, aid: str, fid: int) -> None:
        if fid in self.busy or (fid in self.tasks and not self.tasks[fid].done()):
            return
        task = self.tasks[fid] = asyncio.ensure_future(self._drive(aid, fid))
        task.add_done_callback(lambda t: self.tasks.pop(fid, None) if self.tasks.get(fid) is t else None)

    async def idle(self) -> None:
        while pending := [t for t in (*self.tasks.values(), *self.later) if not t.done()]:
            await asyncio.gather(*pending, return_exceptions=True)

    def _row(self, fid: int) -> dict | None:
        rows = self.db.q("SELECT * FROM flow_runs WHERE id=?", (fid,))
        if not rows:
            return None
        r = rows[0]
        return {**r, "vars": json.loads(r["vars"]), "flow": json.loads(r["flow"]), "wait": json.loads(r["wait"]) if r["wait"] else None}

    def _save(self, row: dict) -> None:
        self.db.x("UPDATE flow_runs SET status=?, step=?, vars=?, wait=? WHERE id=?",
                  (row["status"], row["step"], json.dumps(row["vars"]), json.dumps(row["wait"]) if row["wait"] else None, row["id"]))
        self.db.x("UPDATE agent_runs SET status=? WHERE id=?",
                  ("waiting for a file" if row["status"] == "waiting" else row["status"], row["run"]))
        self.srv.agents.changed()

    def _finish(self, row: dict, status: str, error: str | None = None) -> None:
        row["status"], row["wait"] = status, None
        self._save(row)
        self.db.x("UPDATE agent_runs SET finished=? WHERE id=?", (self.srv.core.now().timestamp(), row["run"]))
        if error:
            self.srv.agents.log(row["agent"], "error", error, run=row["run"])

    def stop(self, aid: str) -> bool:
        """End every run of an agent that is going or waiting."""
        rows = self.db.q("SELECT id FROM flow_runs WHERE agent=? AND status IN ('running','waiting')", (aid,))
        for r in rows:
            self._finish(self._row(r["id"]), "stopped")
            if r["id"] in self.live:
                self.live[r["id"]][1].cancelled.set()
            if task := self.tasks.get(r["id"]):
                task.cancel()
        return bool(rows)

    async def _drive(self, aid: str, fid: int) -> None:
        if fid in self.busy:
            return
        self.busy.add(fid)
        try:
            await self._go(fid)
        finally:
            self.busy.discard(fid)
            self.live.pop(fid, None)
            self.srv.agents.changed()

    async def _go(self, fid: int) -> None:
        """Carry a run on from where it is until it finishes, waits or fails."""
        row = self._row(fid)
        a = self.srv.agents.get(row["agent"]) if row else None
        if not a or row["status"] not in ("running", "waiting"):
            return
        steps = row["flow"]["steps"]
        try:
            if row["wait"]:
                if not await self._arrived(row):
                    return
                row["step"] += 1
            while row["step"] < len(steps):
                row["status"] = "running"
                self._save(row)
                if await self._do(a, steps[row["step"]], row):
                    return
                row["step"] += 1
            self._finish(row, "done")
            self.srv.agents.log(a["id"], "note", "Finished.", run=row["run"])
        except Denied as e:
            self._finish(row, "denied", str(e))
        except Cancelled:
            self._finish(row, "stopped")
        except Exception as e:
            self._finish(row, "failed", str(e) if isinstance(e, ToolError) else f"{type(e).__name__}: {e}")

    async def _do(self, a: dict, step: dict, row: dict) -> bool:
        """One step. True if the run now has to wait."""
        aid, values, kind, log = a["id"], row["vars"], step["type"], self.srv.agents.log
        if kind == "wait_file":
            row["wait"] = {"until": time.time() + step["hours"] * 3600}
            if await self._arrived(row):
                return False
            row["status"] = "waiting"
            self._save(row)
            log(aid, "note", f"Waiting for {render(step['match'], values)} in {step['folder']}, up to {step['hours']:g} hours.", run=row["run"])
            return True
        if kind == "notify":
            text = render(step["text"], values)
            log(aid, "told", text, run=row["run"])
            self.srv.bus.publish("notification", title=a["name"], text=text[:500], app="automations")
            await notify_owner(self.srv.bus, a["name"], text[:500], app="automations")
        elif kind == "script":
            out = await self._script(a, step, values)
            values[step["as"]] = out[-MAX_FILE:]
            log(aid, "tool", f"script {step['command']} -> {out[:400]}",
                {"tool": "script", "args": {"command": step["command"]}, "result": out[-8000:], "ok": True}, run=row["run"])
        else:
            text = render(step["text"], values)
            tool, args = {"slack": ("slack_send_message", {"channel": step.get("channel"), "text": text[:39000]}),
                          "telegram": ("telegram_send_message", {"chat": step.get("channel"), "text": text[:4000]}),
                          "note": ("notes_add_block", {"page": step.get("page"), "kind": "text", "text": text})}[kind]
            run = self._new_run(a, row)
            run.granted = kind == "note" or tool in a["allow"]   # a note stays inside Atomic; sending asks unless allowed
            await watching.call(self.srv, tool, args, run)
            log(aid, "tool", f"{tool} {json.dumps(args, ensure_ascii=False)} -> done",
                {"tool": tool, "args": args, "result": "Done.", "ok": True}, run=row["run"])
        return False

    async def _arrived(self, row: dict) -> bool:
        """Whether the file this run waits for is there. It is then read into the run. Raises when time is up."""
        step = row["flow"]["steps"][row["step"]]
        match = TEMPLATE.sub(lambda m: glob.escape(re.sub(r"[\\/]", "_", row["vars"].get(m.group(1), ""))), step["match"])
        for path in self._files(step["folder"], match, row["started"] - 2):   # file times can be coarse
            if await self._settled(path):
                body = path.read_text(encoding="utf-8", errors="replace")[:MAX_FILE]
                row["vars"][step["as"]], row["vars"][f"{step['as']}_file"], row["wait"] = body, str(path), None
                self.srv.agents.log(row["agent"], "tool", f"wait_file {path}",
                                    {"tool": "wait_file", "args": {"folder": step["folder"], "match": match}, "result": body[:8000], "ok": True},
                                    run=row["run"])
                return True
        if row["wait"] and time.time() > row["wait"]["until"]:
            raise ToolError(f"No file {match} arrived in {step['folder']} within {step['hours']:g} hours.")
        return False

    async def _script(self, a: dict, step: dict, values: dict) -> str:
        """Run the owner's command with the run's values as environment variables. Returns what it printed."""
        kind, path = default_shell()
        folders = self.srv.core.projects.folders(a["project"])
        env = {**os.environ, **{f"ATOMIC_{k.upper()}": v[:30000] for k, v in values.items()}}
        proc = await asyncio.create_subprocess_exec(*argv(step["command"], kind, path), cwd=str(folders[0]) if folders else None, env=env,
                                                    stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), step["timeout"] * 60)
        except asyncio.TimeoutError:
            proc.kill()
            raise ToolError(f"The script ran longer than {step['timeout']:g} minutes and was stopped.")
        except BaseException:   # stopped, or Atomic is closing
            proc.kill()
            raise
        text = out.decode("utf-8", "replace")
        if proc.returncode:
            raise ToolError(f"The script exited with code {proc.returncode}: {text.strip()[-300:]}")
        return text


def setup(srv) -> None:
    srv.flows = Flows(srv)
