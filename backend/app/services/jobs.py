"""Background job runner with persisted progress so the UI can show analysis progress."""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any, Awaitable, Callable

from .. import db, security

log = logging.getLogger("ghi.jobs")

_tasks: dict[str, Any] = {}  # asyncio.Task, or concurrent.futures.Future when started from a worker thread
_exclusive: dict[str, str] = {}  # exclusivity key -> job id
_loop: asyncio.AbstractEventLoop | None = None


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    """Remember the server's event loop so jobs can be started from worker threads too
    (synchronous FastAPI endpoints and APScheduler callbacks run outside the loop)."""
    global _loop
    _loop = loop


def _schedule(coro: Awaitable[Any]) -> Any:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None:
        if _loop is None:
            bind_loop(loop)
        return loop.create_task(coro)  # type: ignore[arg-type]
    if _loop is None or _loop.is_closed() or not _loop.is_running():
        coro.close()  # type: ignore[attr-defined]
        raise RuntimeError("The background job runner is not available because the server event loop is not running.")
    return asyncio.run_coroutine_threadsafe(coro, _loop)  # type: ignore[arg-type]


class Job:
    def __init__(self, job_id: str):
        self.id = job_id

    def update(self, *, progress: float | None = None, message: str | None = None,
               done: int | None = None, total: int | None = None) -> None:
        sets, vals = [], []
        for col, v in (("progress", progress), ("message", message), ("done", done), ("total", total)):
            if v is not None:
                sets.append(f"{col}=?")
                vals.append(v)
        if total is not None or done is not None:
            row = db.one("SELECT done, total FROM jobs WHERE id=?", (self.id,)) or {}
            d = done if done is not None else row.get("done") or 0
            t = total if total is not None else row.get("total") or 0
            if t:
                sets.append("progress=?")
                vals.append(round(min(1.0, d / t), 4))
        if sets:
            db.execute(f"UPDATE jobs SET {','.join(sets)} WHERE id=?", (*vals, self.id))


def start(kind: str, label: str, fn: Callable[[Job], Awaitable[Any]], *, exclusive_key: str | None = None) -> str:
    """Start `fn` as a background task. If a job with the same exclusive key is running, return its id."""
    if exclusive_key and exclusive_key in _exclusive:
        existing = _exclusive[exclusive_key]
        t = _tasks.get(existing)
        if t and not t.done():
            return existing
    job_id = uuid.uuid4().hex[:12]
    db.execute("INSERT INTO jobs (id, kind, label, status, progress, done, total, started_at) "
               "VALUES (?,?,?,?,?,?,?,?)", (job_id, kind, label, "running", 0, 0, 0, db.now_iso()))
    job = Job(job_id)

    async def runner() -> None:
        try:
            result = await fn(job)
            db.execute("UPDATE jobs SET status='completed', progress=1, finished_at=?, result=? WHERE id=?",
                       (db.now_iso(), db.dumps(result) if result is not None else None, job_id))
        except asyncio.CancelledError:
            db.execute("UPDATE jobs SET status='cancelled', finished_at=? WHERE id=?", (db.now_iso(), job_id))
            raise
        except Exception as e:
            log.exception("Job %s (%s) failed", job_id, kind)
            db.execute("UPDATE jobs SET status='failed', error=?, finished_at=? WHERE id=?",
                       (security.scrub(str(e))[:1000], db.now_iso(), job_id))
        finally:
            _tasks.pop(job_id, None)
            if exclusive_key and _exclusive.get(exclusive_key) == job_id:
                _exclusive.pop(exclusive_key, None)

    try:
        _tasks[job_id] = _schedule(runner())
    except RuntimeError as e:
        db.execute("UPDATE jobs SET status='failed', error=?, finished_at=? WHERE id=?", (str(e), db.now_iso(), job_id))
        raise
    if exclusive_key:
        _exclusive[exclusive_key] = job_id
    return job_id


def is_running(exclusive_key: str) -> bool:
    jid = _exclusive.get(exclusive_key)
    return bool(jid and jid in _tasks and not _tasks[jid].done())


def cancel(job_id: str) -> bool:
    t = _tasks.get(job_id)
    if t and not t.done():
        t.cancel()
        return True
    return False


def get(job_id: str) -> dict | None:
    return db.decode(db.one("SELECT * FROM jobs WHERE id=?", (job_id,)), "result")


def active() -> list[dict]:
    return db.query("SELECT * FROM jobs WHERE status='running' ORDER BY started_at DESC")


def recent(limit: int = 20) -> list[dict]:
    return db.query("SELECT id, kind, label, status, progress, message, done, total, error, started_at, finished_at "
                    "FROM jobs ORDER BY started_at DESC LIMIT ?", (limit,))
