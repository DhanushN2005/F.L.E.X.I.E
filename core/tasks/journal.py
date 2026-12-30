"""What a task has done so far, on disk after every step, so a yes, a stop or a crash never loses or repeats work."""
from __future__ import annotations

import json
import sqlite3
import threading
import time

from core.tasks.plan import Plan
from core.tasks.tools import Out

KEEP_DAYS, KEEP = 7, 60
OPEN = ("running", "waiting", "stopped", "failed")
_lock = threading.Lock()


class Journal:
    def __init__(self, path: str | None = None):
        from utils.paths import data_file
        self.path = path or data_file("flexie_tasks.db")
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, goal TEXT, plan TEXT, status TEXT, "
                       "token TEXT DEFAULT '', approved TEXT DEFAULT '[]', updated REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS steps(task INTEGER, step TEXT, status TEXT, out TEXT, PRIMARY KEY(task, step))")

    def _db(self):
        class _Conn:
            def __enter__(s):
                _lock.acquire()
                try:
                    s.c = sqlite3.connect(self.path, timeout=10)
                except BaseException:
                    _lock.release()
                    raise
                return s.c

            def __exit__(s, kind, *_a):
                try:
                    s.c.rollback() if kind else s.c.commit()
                finally:
                    s.c.close()
                    _lock.release()
        return _Conn()

    def start(self, plan: Plan) -> int:
        with self._db() as db:
            old = [r[0] for r in db.execute("SELECT id FROM tasks WHERE updated < ? OR id <= (SELECT COALESCE(MAX(id), 0) FROM tasks) - ?",
                                            (time.time() - KEEP_DAYS * 86400, KEEP))]
            for t in old:
                db.execute("DELETE FROM steps WHERE task=?", (t,))
                db.execute("DELETE FROM tasks WHERE id=?", (t,))
            return int(db.execute("INSERT INTO tasks(goal, plan, status, updated) VALUES(?,?,?,?)",
                                  (plan.goal, plan.dump(), "running", time.time())).lastrowid)

    def step(self, task: int, step: str, status: str, out: Out | None = None) -> None:
        if out is not None and out.data.get("secret"):
            return                                      # a password is never written here; a resumed job makes a new one
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO steps VALUES(?,?,?,?)", (task, step, status, json.dumps(vars(out)) if out else ""))
            db.execute("UPDATE tasks SET updated=? WHERE id=?", (time.time(), task))

    def status(self, task: int, status: str, token: str = "", approved: list | None = None) -> None:
        with self._db() as db:
            db.execute("UPDATE tasks SET status=?, token=?, updated=? WHERE id=?", (status, token, time.time(), task))
            if approved is not None:
                db.execute("UPDATE tasks SET approved=? WHERE id=?", (json.dumps(approved), task))

    def last_done(self) -> Plan | None:
        with self._db() as db:
            row = db.execute("SELECT plan FROM tasks WHERE status='done' ORDER BY updated DESC, id DESC LIMIT 1").fetchone()
        return Plan.load(row[0]) if row else None

    def load(self, task: int | None = None) -> dict | None:
        """One task with its finished steps; without an id the newest unfinished one."""
        with self._db() as db:
            q = "SELECT id, goal, plan, status, token, approved FROM tasks WHERE "
            row = db.execute(q + "id=?", (task,)).fetchone() if task is not None else db.execute(
                q + f"status IN ({','.join('?' * len(OPEN))}) ORDER BY updated DESC, id DESC LIMIT 1", OPEN).fetchone()
            if row is None:
                return None
            steps = {s: (st, Out(**json.loads(o)) if o else None)
                     for s, st, o in db.execute("SELECT step, status, out FROM steps WHERE task=?", (row[0],))}
        return {"id": row[0], "goal": row[1], "plan": Plan.load(row[2]), "status": row[3], "token": row[4], "approved": json.loads(row[5]),
                "steps": steps}
