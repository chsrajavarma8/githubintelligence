"""SQLite persistence layer.

A single connection guarded by a lock is used: SQLite handles the small write
volume of a local single-user app comfortably, and this keeps async handlers
simple. JSON columns are stored as TEXT and decoded by helpers.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Iterable

from .config import DB_PATH

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS account (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    login TEXT, name TEXT, avatar_url TEXT, html_url TEXT, bio TEXT,
    public_repos INTEGER, private_repos INTEGER, followers INTEGER, following INTEGER,
    created_at TEXT, token_scopes TEXT, stats TEXT, synced_at TEXT
);

CREATE TABLE IF NOT EXISTS contributions (
    date TEXT PRIMARY KEY,
    count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS contribution_years (
    year INTEGER PRIMARY KEY,
    total INTEGER, commits INTEGER, issues INTEGER, prs INTEGER, reviews INTEGER,
    restricted INTEGER, synced_at TEXT
);

CREATE TABLE IF NOT EXISTS repos (
    id INTEGER PRIMARY KEY,
    full_name TEXT UNIQUE NOT NULL,
    owner TEXT NOT NULL, name TEXT NOT NULL,
    description TEXT, html_url TEXT,
    private INTEGER, fork INTEGER, archived INTEGER, is_owner INTEGER,
    can_push INTEGER, has_issues INTEGER,
    language TEXT, languages TEXT, topics TEXT,
    stars INTEGER, forks INTEGER, watchers INTEGER, open_issues INTEGER,
    size_kb INTEGER, default_branch TEXT, branch_count INTEGER, commit_count INTEGER,
    head_sha TEXT, last_commit_at TEXT,
    created_at TEXT, updated_at TEXT, pushed_at TEXT,
    license TEXT, homepage TEXT,
    health_score REAL, analysis_status TEXT DEFAULT 'pending', analysis_error TEXT,
    last_analyzed_at TEXT, analyzed_sha TEXT,
    issues_synced_at TEXT, pulls_synced_at TEXT,
    monitored INTEGER DEFAULT 1,
    synced_at TEXT
);

CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
    status TEXT NOT NULL,            -- running | completed | failed
    mode TEXT,                       -- full | incremental | metadata
    head_sha TEXT, analyzer_version TEXT, model TEXT,
    started_at TEXT, finished_at TEXT, error TEXT,
    scores TEXT, overall REAL, production_readiness REAL,
    report TEXT,                     -- full structured report JSON
    facts TEXT,                      -- deterministic facts JSON
    files_analyzed INTEGER, tokens_used INTEGER,
    new_findings INTEGER, resolved_findings INTEGER, issues_created INTEGER
);
CREATE INDEX IF NOT EXISTS idx_analyses_repo ON analyses(repo_id, id DESC);

CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    category TEXT, severity TEXT, title TEXT,
    problem TEXT, why TEXT, file TEXT, line INTEGER,
    solution TEXT, benefit TEXT, complexity TEXT, confidence REAL,
    source TEXT,                     -- static | ai
    verified INTEGER DEFAULT 0,      -- evidence confirmed against fetched code
    status TEXT DEFAULT 'open',      -- open | resolved
    first_seen TEXT, last_seen TEXT, resolved_at TEXT,
    analysis_id INTEGER,
    issue_url TEXT,
    UNIQUE(repo_id, fingerprint)
);

CREATE TABLE IF NOT EXISTS health_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
    analysis_id INTEGER,
    recorded_at TEXT, overall REAL, scores TEXT
);

CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY,
    repo_id INTEGER REFERENCES repos(id) ON DELETE CASCADE,
    repo_full_name TEXT, number INTEGER, title TEXT, body TEXT, html_url TEXT,
    state TEXT, author TEXT, assignees TEXT, labels TEXT, comments INTEGER,
    created_at TEXT, updated_at TEXT, closed_at TEXT,
    priority TEXT, ai TEXT, ai_updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_issues_repo ON issues(repo_id);

CREATE TABLE IF NOT EXISTS pulls (
    id INTEGER PRIMARY KEY,
    repo_id INTEGER,
    repo_full_name TEXT, number INTEGER, title TEXT, body TEXT, html_url TEXT,
    author TEXT, state TEXT, draft INTEGER, merged INTEGER, merged_at TEXT,
    created_at TEXT, updated_at TEXT, closed_at TEXT,
    head_ref TEXT, base_ref TEXT, head_sha TEXT,
    mergeable INTEGER, mergeable_state TEXT,
    review_status TEXT, comments INTEGER, review_comments INTEGER,
    requested_reviewers TEXT, assignees TEXT, labels TEXT,
    changed_files INTEGER, additions INTEGER, deletions INTEGER,
    is_mine INTEGER, external INTEGER,
    detail TEXT, detail_synced_at TEXT,
    ai TEXT, ai_updated_at TEXT
);

CREATE TABLE IF NOT EXISTS ai_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER, repo_full_name TEXT, finding_id INTEGER,
    fingerprint TEXT, title TEXT, status TEXT,    -- created | skipped_duplicate | failed | dry_run
    issue_number INTEGER, issue_url TEXT, reason TEXT, created_at TEXT
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT, description TEXT, repo_full_name TEXT,
    event_type TEXT, priority TEXT, url TEXT,
    dedupe_key TEXT UNIQUE,
    read INTEGER DEFAULT 0, created_at TEXT
);

CREATE TABLE IF NOT EXISTS commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT, action TEXT, params TEXT, status TEXT,
    result TEXT, error TEXT, created_at TEXT, finished_at TEXT
);

CREATE TABLE IF NOT EXISTS saved_commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT UNIQUE, created_at TEXT
);

CREATE TABLE IF NOT EXISTS ai_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purpose TEXT, model TEXT, prompt_tokens INTEGER, output_tokens INTEGER,
    total_tokens INTEGER, ok INTEGER, error TEXT, created_at TEXT, repo_full_name TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT, label TEXT, status TEXT, progress REAL, message TEXT,
    total INTEGER, done INTEGER, error TEXT, result TEXT,
    started_at TEXT, finished_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT, actor TEXT,        -- user | automation | scheduler
    action TEXT, repo_full_name TEXT, detail TEXT, status TEXT, url TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(id DESC);

CREATE TABLE IF NOT EXISTS workflow_runs (
    id INTEGER PRIMARY KEY,
    repo_id INTEGER REFERENCES repos(id) ON DELETE CASCADE,
    repo_full_name TEXT, workflow_id INTEGER, workflow_name TEXT, run_number INTEGER, run_attempt INTEGER,
    event TEXT, branch TEXT, head_sha TEXT, status TEXT, conclusion TEXT, html_url TEXT, actor TEXT,
    created_at TEXT, updated_at TEXT, duration_s INTEGER,
    ai TEXT, ai_updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_repo ON workflow_runs(repo_id, created_at DESC);

CREATE TABLE IF NOT EXISTS insights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT, trigger TEXT, content TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# Columns added after the first release. Applied in place so existing local databases keep their data.
MIGRATIONS: list[tuple[str, str, str]] = [
    ("findings", "evidence", "TEXT"),
    ("findings", "issue_status", "TEXT"),      # created | linked_existing | failed | unverified | skipped
    ("findings", "issue_error", "TEXT"),
    ("findings", "issue_number", "INTEGER"),
    ("ai_issues", "severity", "TEXT"),
    ("ai_issues", "category", "TEXT"),
    ("ai_issues", "analysis_id", "INTEGER"),
    ("ai_issues", "trigger", "TEXT"),          # manual | automatic
    ("notifications", "repo_id", "INTEGER"),
    ("notifications", "finding_id", "INTEGER"),
    ("notifications", "finding_title", "TEXT"),
    ("notifications", "issue_url", "TEXT"),
    ("notifications", "link", "TEXT"),         # in-app route
    ("findings", "patch", "TEXT"),             # suggested fix (JSON: explanation, diff, ...)
    ("findings", "external_url", "TEXT"),      # GitHub security alert page for source='github'
    ("findings", "alert_kind", "TEXT"),        # dependabot | code_scanning | secret_scanning
    ("repos", "ci_synced_at", "TEXT"),
    ("repos", "alerts_synced_at", "TEXT"),
    ("repos", "alerts_status", "TEXT"),        # JSON: per alert kind -> ok | disabled | no_access
]


def _migrate(c: sqlite3.Connection) -> None:
    for table, col, typ in MIGRATIONS:
        cols = {r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
        if col not in cols:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    # Backfill issue status for findings that already had an issue linked.
    c.execute("UPDATE findings SET issue_status='created' WHERE issue_url IS NOT NULL AND issue_status IS NULL")


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
        _migrate(_conn)
    return _conn


def init() -> None:
    with _lock:
        conn()
        # Jobs that were running when the process stopped can never finish.
        conn().execute(
            "UPDATE jobs SET status='failed', error='Interrupted by application restart', finished_at=? "
            "WHERE status IN ('queued','running')",
            (now_iso(),),
        )
        conn().execute(
            "UPDATE analyses SET status='failed', error='Interrupted by application restart', finished_at=? "
            "WHERE status='running'",
            (now_iso(),),
        )
        conn().execute("UPDATE repos SET analysis_status='failed', analysis_error='Interrupted by restart' "
                       "WHERE analysis_status='running'")


def execute(sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
    with _lock:
        return conn().execute(sql, tuple(params))


def executemany(sql: str, rows: Iterable[Iterable[Any]]) -> None:
    with _lock:
        c = conn()
        c.execute("BEGIN")
        try:
            c.executemany(sql, [tuple(r) for r in rows])
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise


def query(sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
    with _lock:
        return [dict(r) for r in conn().execute(sql, tuple(params)).fetchall()]


def one(sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
    with _lock:
        r = conn().execute(sql, tuple(params)).fetchone()
        return dict(r) if r else None


def scalar(sql: str, params: Iterable[Any] = ()) -> Any:
    with _lock:
        r = conn().execute(sql, tuple(params)).fetchone()
        return r[0] if r else None


def upsert(table: str, row: dict[str, Any], key: str | tuple[str, ...] = "id") -> None:
    """INSERT ... ON CONFLICT DO UPDATE for the given columns only (other columns keep their value)."""
    keys = (key,) if isinstance(key, str) else key
    cols = list(row)
    placeholders = ",".join("?" for _ in cols)
    updates = ",".join(f"{c}=excluded.{c}" for c in cols if c not in keys)
    sql = f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders}) ON CONFLICT({','.join(keys)}) DO "
    sql += f"UPDATE SET {updates}" if updates else "NOTHING"
    execute(sql, [row[c] for c in cols])


def dumps(v: Any) -> str:
    return json.dumps(v, default=str, ensure_ascii=False)


def loads(v: str | None, default: Any = None) -> Any:
    if v is None or v == "":
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def decode(row: dict[str, Any] | None, *json_cols: str) -> dict[str, Any] | None:
    if row is None:
        return None
    for c in json_cols:
        if c in row:
            row[c] = loads(row[c], None)
    return row
