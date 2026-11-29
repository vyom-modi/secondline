"""SQLite persistence for runs and reviews. One connection, every access under a lock (jobs run in threads)."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from .config import settings
from .models import Event, Review, Run

_SCHEMA = """
create table if not exists runs (id text primary key, created_at text, status text, body text);
create table if not exists reviews (run_id text, alert_id text, body text, primary key (run_id, alert_id));
create table if not exists events (seq integer primary key autoincrement, run_id text, at text, message text);
create table if not exists calls (seq integer primary key autoincrement, run_id text, alert_id text, at text, provider text,
    model text, input_tokens integer, output_tokens integer, ms integer, kind text);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


class Store:
    def __init__(self, path: Path | None = None):
        self.path = path or settings.app_db
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.execute("pragma journal_mode=wal")
        with self._lock:
            self._conn.executescript(_SCHEMA)

    # runs ---------------------------------------------------------------------------------------
    def save_run(self, run: Run) -> None:
        body = run.model_dump(mode="json", exclude={"reviews", "events"})
        with self._lock:
            self._conn.execute(
                "insert into runs (id, created_at, status, body) values (?, ?, ?, ?) on conflict(id) do update set status=excluded.status, body=excluded.body",
                (run.id, run.created_at.isoformat(), run.status, json.dumps(body)),
            )
            self._conn.commit()

    def get_run(self, run_id: str) -> Run | None:
        with self._lock:
            row = self._conn.execute("select body from runs where id=?", (run_id,)).fetchone()
            if not row:
                return None
            run = Run.model_validate(json.loads(row[0]))
            run.reviews = {
                r[0]: Review.model_validate(json.loads(r[1]))
                for r in self._conn.execute("select alert_id, body from reviews where run_id=?", (run_id,))
            }
            run.events = [
                Event(at=datetime.fromisoformat(r[0]), message=r[1])
                for r in self._conn.execute("select at, message from events where run_id=? order by seq", (run_id,))
            ]
            return run

    def list_runs(self) -> list[Run]:
        with self._lock:
            rows = self._conn.execute("select id from runs order by created_at desc").fetchall()
        return [r for r in (self.get_run(row[0]) for row in rows) if r]

    def delete_run(self, run_id: str) -> None:
        with self._lock:
            for table in ("reviews", "events", "calls"):
                self._conn.execute(f"delete from {table} where run_id=?", (run_id,))
            self._conn.execute("delete from runs where id=?", (run_id,))
            self._conn.commit()

    # reviews / events / calls ----------------------------------------------------------------------------
    def save_review(self, run_id: str, review: Review) -> None:
        with self._lock:
            self._conn.execute(
                "insert into reviews (run_id, alert_id, body) values (?, ?, ?) on conflict(run_id, alert_id) do update set body=excluded.body",
                (run_id, review.alert_id, review.model_dump_json()),
            )
            self._conn.commit()

    def add_event(self, run_id: str, message: str) -> None:
        with self._lock:
            self._conn.execute("insert into events (run_id, at, message) values (?, ?, ?)", (run_id, utcnow().isoformat(), message))
            self._conn.commit()

    def record_call(self, run_id: str, alert_id: str, provider: str, model: str, input_tokens: int, output_tokens: int, ms: int, kind: str) -> None:
        with self._lock:
            self._conn.execute(
                "insert into calls (run_id, alert_id, at, provider, model, input_tokens, output_tokens, ms, kind) values (?,?,?,?,?,?,?,?,?)",
                (run_id, alert_id, utcnow().isoformat(), provider, model, input_tokens, output_tokens, ms, kind),
            )
            self._conn.commit()

    def call_stats(self) -> list[dict]:
        """Per model: calls, tokens, latency. The 'monitoring' table the dashboard reads."""
        with self._lock:
            rows = self._conn.execute(
                "select provider, model, count(*), sum(input_tokens), sum(output_tokens), avg(ms), max(ms) from calls group by provider, model"
            ).fetchall()
        return [dict(provider=r[0], model=r[1], calls=r[2], input_tokens=r[3] or 0, output_tokens=r[4] or 0, avg_ms=int(r[5] or 0), max_ms=r[6] or 0) for r in rows]


_store: Store | None = None
_store_lock = threading.Lock()


def get_store() -> Store:
    global _store
    with _store_lock:
        if _store is None:
            _store = Store()
        return _store
