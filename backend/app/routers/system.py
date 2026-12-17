"""Status, settings, credentials, jobs, search and webhook endpoints."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import db, security
from ..config import DB_PATH, WEBHOOK_SECRET
from ..services import audit, jobs, scheduler, settings_store, sync
from ..services.gemini import gemini, usage_summary
from ..services.github_client import GitHubError, github

router = APIRouter(prefix="/api")


@router.get("/status")
def status() -> dict[str, Any]:
    acc = db.one("SELECT login, avatar_url, html_url, synced_at, token_scopes FROM account WHERE id=1")
    last_sync = db.loads(db.scalar("SELECT value FROM settings WHERE key='_last_sync'"), None)
    analyzed = db.scalar("SELECT COUNT(*) FROM repos WHERE analysis_status IN ('completed','partial')")
    return {
        "github": {"configured": github.configured, "source": security.credential_source("github_token"),
                   "account": acc, "rate": github.rate, "scopes": db.loads((acc or {}).get("token_scopes"), [])},
        "gemini": {"configured": gemini.configured, "source": security.credential_source("gemini_api_key"),
                   "model": settings_store.get("gemini")["model"],
                   "ai_enabled": settings_store.get("privacy")["ai_enabled"]},
        "last_sync": last_sync,
        "repos": db.scalar("SELECT COUNT(*) FROM repos"),
        "analyzed": analyzed,
        "jobs": jobs.active(),
        "unread_notifications": db.scalar("SELECT COUNT(*) FROM notifications WHERE read=0"),
        "schedule": scheduler.status(),
    }


# --- credentials -------------------------------------------------------------------
class CredentialIn(BaseModel):
    value: str = Field(min_length=10, max_length=500)


@router.put("/credentials/{name}")
async def set_credential(name: str, body: CredentialIn) -> dict:
    if name not in security.CREDENTIALS:
        raise HTTPException(404, "Unknown credential")
    if security.credential_source(name) == "environment":
        raise HTTPException(409, f"{security.CREDENTIALS[name]} is set in the environment and takes precedence. "
                                 "Remove it from backend/.env to manage the credential here.")
    value = body.value.strip()
    if name == "github_token" and not (value.startswith(("ghp_", "github_pat_", "gho_", "ghu_"))
                                       or re.fullmatch(r"[0-9a-f]{40}", value)):
        raise HTTPException(400, "This does not look like a GitHub token.")
    try:
        security.set_credential(name, value)
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    if name == "github_token":
        github.reset()
        try:
            user = await github.get("/user")
        except GitHubError as e:
            security.delete_credential(name)
            github.reset()
            raise HTTPException(400, f"GitHub rejected the token: {e.message}")
        scheduler.start()
        audit.record("credential.set", detail=f"GitHub token saved to the OS credential store (account {user['login']})")
        return {"ok": True, "login": user["login"], "scopes": github.scopes}
    gemini.reset()
    audit.record("credential.set", detail="Gemini API key saved to the OS credential store")
    return {"ok": True}


@router.delete("/credentials/{name}")
def delete_credential(name: str) -> dict:
    if name not in security.CREDENTIALS:
        raise HTTPException(404, "Unknown credential")
    security.delete_credential(name)
    github.reset() if name == "github_token" else gemini.reset()
    audit.record("credential.delete", detail=f"{name} removed from the OS credential store")
    return {"ok": True, "source": security.credential_source(name)}


@router.get("/credentials")
def credentials() -> dict:
    return {n: {"configured": bool(security.get_credential(n)), "source": security.credential_source(n),
                "masked": security.mask(security.get_credential(n))} for n in security.CREDENTIALS}


# --- settings ---------------------------------------------------------------------
@router.get("/settings")
def get_settings() -> dict:
    return settings_store.get_all()


@router.put("/settings/{section}")
def put_settings(section: str, body: dict[str, Any]) -> dict:
    try:
        value = settings_store.update(section, body)
    except KeyError:
        raise HTTPException(404, "Unknown settings section")
    except ValueError as e:
        raise HTTPException(400, str(e))
    if section in ("monitoring", "github"):
        scheduler.configure()
    audit.record("settings.update", detail=f"{section}: " + ", ".join(f"{k}={body[k]!r}" for k in list(body)[:12]))
    return value


@router.post("/gemini/test")
async def gemini_test() -> dict:
    return await gemini.test()


@router.get("/gemini/models")
async def gemini_models() -> list[dict]:
    return await gemini.list_models()


@router.get("/gemini/usage")
def gemini_usage() -> dict:
    return usage_summary()


@router.get("/storage")
def storage() -> dict:
    counts = {t: db.scalar(f"SELECT COUNT(*) FROM {t}") for t in
              ("repos", "analyses", "findings", "issues", "pulls", "notifications", "commands", "ai_usage", "jobs",
               "ai_issues", "audit_log")}
    return {"path": str(DB_PATH), "size_bytes": DB_PATH.stat().st_size if DB_PATH.exists() else 0, "counts": counts}


class ClearIn(BaseModel):
    scope: str  # analyses | notifications | commands | all


@router.post("/storage/clear")
def clear_storage(body: ClearIn) -> dict:
    tables = {
        "analyses": ["analyses", "findings", "health_history"],
        "notifications": ["notifications"],
        "commands": ["commands"],
        "audit": ["audit_log"],
        "all": ["audit_log", "analyses", "findings", "health_history", "notifications", "commands", "issues", "pulls", "ai_usage",
                "insights", "jobs", "ai_issues", "contributions", "contribution_years", "repos", "account"],
    }.get(body.scope)
    if tables is None:
        raise HTTPException(400, "Unknown scope")
    for t in tables:
        db.execute(f"DELETE FROM {t}")
    if body.scope in ("analyses", "all"):
        db.execute("UPDATE repos SET health_score=NULL, analysis_status='pending', analyzed_sha=NULL, "
                   "last_analyzed_at=NULL, analysis_error=NULL")
    if body.scope == "all":
        db.execute("DELETE FROM settings WHERE key LIKE '\\_%' ESCAPE '\\'")
    db.execute("VACUUM")
    if body.scope != "audit":
        audit.record("storage.clear", detail=f"Cleared local data: {body.scope}")
    return {"ok": True}


@router.get("/privacy/protection")
def privacy_protection() -> dict:
    """Built-in file protection rules, shown in Settings so it is clear what is never read or sent."""
    return {
        "sensitive_patterns": security.DEFAULT_SENSITIVE_PATTERNS,
        "allowed_templates": sorted(security.ENV_TEMPLATE_NAMES),
        "skipped_dirs": sorted(security.SKIP_DIRS),
        "skipped_extensions": sorted(security.BINARY_EXT),
        "lockfiles": sorted(security.LOCKFILES),
    }


@router.get("/audit")
def audit_log(limit: int = Query(100, le=500), offset: int = 0, actor: str = "") -> dict:
    """Record of automated and user-triggered operations (analysis runs, issue creation, settings changes)."""
    return audit.recent(limit, offset, actor or None)


# --- jobs -------------------------------------------------------------------------
@router.post("/sync")
def start_sync() -> dict:
    if not github.configured:
        raise HTTPException(400, "Connect GitHub first.")
    return {"job_id": jobs.start("sync", "Sync GitHub data", lambda job: sync.full_sync(job), exclusive_key="sync")}


@router.post("/monitor/run")
def run_monitor() -> dict:
    if not github.configured:
        raise HTTPException(400, "Connect GitHub first.")
    return {"job_id": jobs.start("monitor", "Monitoring run", scheduler.monitor_run, exclusive_key="monitor")}


@router.get("/jobs")
def list_jobs() -> list[dict]:
    return jobs.recent(30)


@router.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(404, "Job not found")
    return j


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict:
    return {"cancelled": jobs.cancel(job_id)}


# --- global search --------------------------------------------------------------------
@router.get("/search")
def search(q: str) -> dict:
    q = q.strip()
    if len(q) < 2:
        return {"repos": [], "issues": [], "pulls": []}
    like = f"%{q.lower()}%"
    return {
        "repos": db.query("SELECT id, full_name, description, language FROM repos WHERE lower(full_name) LIKE ? OR "
                          "lower(description) LIKE ? ORDER BY pushed_at DESC LIMIT 8", (like, like)),
        "issues": db.query("SELECT id, repo_full_name, number, title, state FROM issues WHERE lower(title) LIKE ? "
                           "ORDER BY updated_at DESC LIMIT 8", (like,)),
        "pulls": db.query("SELECT id, repo_full_name, number, title, state FROM pulls WHERE lower(title) LIKE ? "
                          "ORDER BY updated_at DESC LIMIT 8", (like,)),
    }


# --- webhooks ---------------------------------------------------------------------
@router.post("/webhooks/github")
async def github_webhook(request: Request) -> dict:
    """Optional: works only when GitHub can reach this machine (e.g. through a tunnel) and a secret is configured."""
    if not WEBHOOK_SECRET:
        raise HTTPException(404, "Webhooks are not enabled (set GITHUB_WEBHOOK_SECRET).")
    body = await request.body()
    sig = request.headers.get("X-Hub-Signature-256", "")
    expected = "sha256=" + hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(401, "Invalid signature")
    event = request.headers.get("X-GitHub-Event", "")
    payload = json.loads(body or b"{}")
    full = (payload.get("repository") or {}).get("full_name")
    if not full or not db.scalar("SELECT 1 FROM repos WHERE full_name=?", (full,)):
        return {"ignored": True}
    if event in ("push", "issues", "issue_comment", "pull_request", "pull_request_review",
                 "pull_request_review_comment"):
        jobs.start("sync", f"Webhook {event}: {full}", lambda job: sync.sync_one_repo(full),
                   exclusive_key=f"webhook:{full}")
    return {"accepted": True, "event": event}
