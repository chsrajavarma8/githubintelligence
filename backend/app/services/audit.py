"""Audit trail of automated and user-triggered operations (shown in Settings → Activity log).

Never records credential values or repository content: only what happened, where, and the outcome.
"""
from __future__ import annotations

from .. import db, security


def record(action: str, *, actor: str = "user", repo: str | None = None, detail: str = "", status: str = "ok",
           url: str | None = None) -> None:
    db.execute(
        "INSERT INTO audit_log (created_at, actor, action, repo_full_name, detail, status, url) VALUES (?,?,?,?,?,?,?)",
        (db.now_iso(), actor, action, repo, security.scrub(detail)[:1000], status, url),
    )


def recent(limit: int = 200, offset: int = 0, actor: str | None = None) -> dict:
    where, params = ("WHERE actor=?", [actor]) if actor else ("", [])
    return {
        "items": db.query(f"SELECT * FROM audit_log {where} ORDER BY id DESC LIMIT ? OFFSET ?", (*params, limit, offset)),
        "total": db.scalar(f"SELECT COUNT(*) FROM audit_log {where}", params),
    }
