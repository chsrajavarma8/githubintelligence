"""Issues, pull requests, commands and notifications."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import db
from ..services import commands, intelligence, issue_manager, notifications, sync

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------------
# Issues
# ---------------------------------------------------------------------------
# An issue is AI-created if this app recorded creating it, or its body carries the app's fingerprint marker.
AI_ORIGIN = ("(issues.html_url IN (SELECT issue_url FROM ai_issues WHERE issue_url IS NOT NULL AND status='created') "
             f"OR issues.body LIKE '%{issue_manager.MARKER}%')")


@router.get("/issues")
def list_issues(
    state: str = "open", q: str = "", repo: str = "", label: str = "", priority: str = "", assignee: str = "",
    ai_kind: str = "", origin: Literal["", "human", "ai"] = "", sort: str = "updated", page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    where, params = ["1=1"], []
    if state in ("open", "closed"):
        where.append("state=?")
        params.append(state)
    if q:
        where.append("(lower(title) LIKE ? OR CAST(number AS TEXT)=?)")
        params += [f"%{q.lower()}%", q.lstrip("#")]
    if repo:
        where.append("repo_full_name=?")
        params.append(repo)
    if label:
        where.append("EXISTS (SELECT 1 FROM json_each(issues.labels) WHERE value=?)")
        params.append(label)
    if priority in ("critical", "high", "medium", "low"):
        where.append("(priority=? OR json_extract(ai,'$.recommended_priority')=?)")
        params += [priority, priority]
    if assignee == "me":
        where.append("EXISTS (SELECT 1 FROM json_each(issues.assignees) WHERE lower(value)=lower(?))")
        params.append(sync.me() or "")
    elif assignee == "unassigned":
        where.append("(assignees IS NULL OR assignees='[]')")
    if ai_kind:
        where.append("json_extract(ai,'$.kind')=?")
        params.append(ai_kind)
    # Tab counts use every filter except the origin itself.
    base_w, base_params = " AND ".join(where), list(params)
    if origin == "ai":
        where.append(AI_ORIGIN)
    elif origin == "human":
        where.append(f"NOT {AI_ORIGIN}")
    order = {"updated": "updated_at DESC", "created": "created_at DESC", "comments": "comments DESC",
             "oldest": "created_at ASC"}.get(sort, "updated_at DESC")
    w = " AND ".join(where)
    total = db.scalar(f"SELECT COUNT(*) FROM issues WHERE {w}", params)
    rows = db.query(f"SELECT id, repo_id, repo_full_name, number, title, html_url, state, author, assignees, labels, "
                    f"comments, created_at, updated_at, closed_at, priority, ai, CASE WHEN {AI_ORIGIN} THEN 1 ELSE 0 END "
                    f"ai_created, (SELECT finding_id FROM ai_issues a WHERE a.issue_url=issues.html_url "
                    f"AND a.status='created' ORDER BY a.id DESC LIMIT 1) finding_id FROM issues WHERE {w} "
                    f"ORDER BY {order} LIMIT ? OFFSET ?", (*params, page_size, (page - 1) * page_size))
    for r in rows:
        db.decode(r, "assignees", "labels", "ai")
        r["ai_created"] = bool(r["ai_created"])
    ai_n = db.scalar(f"SELECT COUNT(*) FROM issues WHERE {base_w} AND {AI_ORIGIN}", base_params)
    all_n = db.scalar(f"SELECT COUNT(*) FROM issues WHERE {base_w}", base_params)
    origin_counts = {"all": all_n, "ai": ai_n, "human": all_n - ai_n}
    labels = [r["value"] for r in db.query("SELECT DISTINCT value FROM issues, json_each(issues.labels) ORDER BY value")]
    repos = [r["repo_full_name"] for r in db.query("SELECT DISTINCT repo_full_name FROM issues ORDER BY 1")]
    counts = db.one("SELECT SUM(state='open') open, SUM(state='closed') closed FROM issues")
    return {"items": rows, "total": total, "labels": labels, "repos": repos, "counts": counts,
            "origin_counts": origin_counts}


@router.get("/issues/ai-created")
def ai_created(status: str = "") -> dict:
    """History of every issue-creation attempt: created, linked to an existing issue, or failed."""
    return {"items": issue_manager.history(300, status or None), "summary": issue_manager.summary()}


@router.get("/issues/triage")
def triage_results() -> list[dict]:
    rows = db.query("SELECT key, value FROM settings WHERE key LIKE '\\_triage:%' ESCAPE '\\'")
    return [{"repo": r["key"].split(":", 1)[1], **(db.loads(r["value"], {}) or {})} for r in rows]


@router.get("/issues/{issue_id}")
def get_issue(issue_id: int) -> dict:
    r = db.decode(db.one("SELECT * FROM issues WHERE id=?", (issue_id,)), "assignees", "labels", "ai")
    if not r:
        raise HTTPException(404, "Issue not found")
    return r


@router.post("/issues/{issue_id}/analyze")
async def analyze_issue(issue_id: int) -> dict:
    try:
        return await intelligence.analyze_issue(issue_id)
    except ValueError as e:
        raise HTTPException(404, str(e))


class TriageIn(BaseModel):
    repo: str


@router.post("/issues/triage")
async def triage(body: TriageIn) -> dict:
    if not db.scalar("SELECT 1 FROM repos WHERE full_name=?", (body.repo,)):
        raise HTTPException(404, "Repository not found")
    return await intelligence.triage_repo(body.repo)


# ---------------------------------------------------------------------------
# Pull requests
# ---------------------------------------------------------------------------
PR_STATUS = {
    "open": "state='open'", "closed": "state='closed'", "merged": "state='merged'", "draft": "draft=1 AND state='open'",
    "approved": "review_status='approved' AND state='open'",
    "changes_requested": "review_status='changes_requested' AND state='open'",
    "review_pending": "review_status='review_pending' AND state='open'",
    "conflicts": "state='open' AND (mergeable=0 OR mergeable_state='dirty')",
    "unanswered": "state='open' AND json_extract(detail,'$.unanswered') > 0",
}


@router.get("/pulls")
def list_pulls(
    status: str = "open", q: str = "", repo: str = "", scope: str = "", page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    where, params = ["1=1"], []
    if status in PR_STATUS:
        where.append(PR_STATUS[status])
    if q:
        where.append("(lower(title) LIKE ? OR CAST(number AS TEXT)=?)")
        params += [f"%{q.lower()}%", q.lstrip("#")]
    if repo:
        where.append("repo_full_name=?")
        params.append(repo)
    if scope == "mine":
        where.append("is_mine=1")
    elif scope == "external":
        where.append("external=1")
    elif scope == "review_requested":
        where.append("EXISTS (SELECT 1 FROM json_each(pulls.requested_reviewers) WHERE lower(value)=lower(?))")
        params.append(sync.me() or "")
    w = " AND ".join(where)
    total = db.scalar(f"SELECT COUNT(*) FROM pulls WHERE {w}", params)
    rows = db.query(
        f"SELECT id, repo_id, repo_full_name, number, title, html_url, author, state, draft, merged, merged_at, "
        f"created_at, updated_at, closed_at, head_ref, base_ref, mergeable, mergeable_state, review_status, comments, "
        f"review_comments, requested_reviewers, assignees, labels, changed_files, additions, deletions, is_mine, "
        f"external, json_extract(detail,'$.unanswered') unanswered, ai IS NOT NULL has_ai FROM pulls WHERE {w} "
        f"ORDER BY updated_at DESC LIMIT ? OFFSET ?", (*params, page_size, (page - 1) * page_size))
    for r in rows:
        db.decode(r, "requested_reviewers", "assignees", "labels")
    counts = {k: db.scalar(f"SELECT COUNT(*) FROM pulls WHERE {v}") for k, v in PR_STATUS.items()}
    repos = [r["repo_full_name"] for r in db.query("SELECT DISTINCT repo_full_name FROM pulls ORDER BY 1")]
    return {"items": rows, "total": total, "counts": counts, "repos": repos}


@router.get("/pulls/{pr_id}")
def get_pull(pr_id: int) -> dict:
    r = db.decode(db.one("SELECT * FROM pulls WHERE id=?", (pr_id,)), "requested_reviewers", "assignees", "labels",
                  "detail", "ai")
    if not r:
        raise HTTPException(404, "Pull request not found")
    return r


@router.post("/pulls/{pr_id}/refresh")
async def refresh_pull(pr_id: int) -> dict:
    pr = db.one("SELECT id, number, repo_full_name, repo_id FROM pulls WHERE id=?", (pr_id,))
    if not pr:
        raise HTTPException(404, "Pull request not found")
    owner, name = pr["repo_full_name"].split("/", 1)
    from ..services.github_client import github
    p = await github.get(f"/repos/{pr['repo_full_name']}/pulls/{pr['number']}")
    repo = db.one("SELECT is_owner FROM repos WHERE id=?", (pr["repo_id"],)) if pr["repo_id"] else None
    db.upsert("pulls", sync._pr_row(p, pr["repo_id"], pr["repo_full_name"], (sync.me() or "").lower(),
                                    external=pr["repo_id"] is None))
    await sync.sync_pr_detail({"id": pr_id, "number": pr["number"], "repo_owner_is_me": bool(repo and repo["is_owner"])},
                              owner, name, initial=False)
    return get_pull(pr_id)


@router.post("/pulls/{pr_id}/analyze")
async def analyze_pull(pr_id: int) -> dict:
    try:
        return await intelligence.analyze_pr(pr_id)
    except ValueError as e:
        raise HTTPException(404, str(e))


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
class CommandIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/commands")
async def run_command(body: CommandIn) -> dict:
    try:
        return await commands.run(body.text)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/commands")
def command_history(limit: int = Query(50, le=200)) -> list[dict]:
    rows = db.query("SELECT * FROM commands ORDER BY id DESC LIMIT ?", (limit,))
    for r in rows:
        db.decode(r, "params", "result")
    return rows


@router.delete("/commands/{command_id}")
def delete_command(command_id: int) -> dict:
    db.execute("DELETE FROM commands WHERE id=?", (command_id,))
    return {"ok": True}


@router.get("/commands/saved")
def saved() -> list[dict]:
    return db.query("SELECT * FROM saved_commands ORDER BY id DESC")


@router.post("/commands/saved")
def save(body: CommandIn) -> dict:
    db.execute("INSERT OR IGNORE INTO saved_commands (text, created_at) VALUES (?,?)", (body.text.strip(), db.now_iso()))
    return {"ok": True}


@router.delete("/commands/saved/{saved_id}")
def unsave(saved_id: int) -> dict:
    db.execute("DELETE FROM saved_commands WHERE id=?", (saved_id,))
    return {"ok": True}


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------
@router.get("/notifications")
def list_notifications(unread: bool | None = None, event_type: str = "", priority: str = "", repo: str = "",
                       page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)) -> dict:
    res = notifications.list_notifications(unread=unread, event_type=event_type or None, priority=priority or None,
                                           repo=repo or None, limit=page_size, offset=(page - 1) * page_size)
    res["event_types"] = notifications.EVENT_TYPES
    return res


class MarkIn(BaseModel):
    ids: list[int] | None = None
    read: bool = True


@router.post("/notifications/mark")
def mark(body: MarkIn) -> dict:
    notifications.mark_read(body.ids, body.read)
    return {"ok": True}
