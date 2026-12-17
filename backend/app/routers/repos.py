"""Projects: repository listing, details, analysis reports, findings and history."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import db, errors
from ..analysis import analyzer
from ..services import audit, issue_manager, jobs, sync
from ..services.github_client import GitHubError

router = APIRouter(prefix="/api/repos")

SORTS = {
    "updated": "pushed_at DESC", "stars": "stars DESC", "name": "lower(full_name) ASC",
    "health": "health_score IS NULL, health_score DESC", "health_asc": "health_score IS NULL, health_score ASC",
    "created": "created_at DESC", "issues": "open_issues DESC", "size": "size_kb DESC",
}


@router.get("")
def list_repos(
    q: str = "", visibility: Literal["", "public", "private"] = "", archived: bool | None = None,
    fork: bool | None = None, language: str = "", status: str = "", flag: str = "",
    sort: str = "updated", page: int = Query(1, ge=1), page_size: int = Query(24, ge=1, le=200),
) -> dict[str, Any]:
    where, params = ["1=1"], []
    if q:
        where.append("(lower(full_name) LIKE ? OR lower(description) LIKE ? OR lower(topics) LIKE ?)")
        params += [f"%{q.lower()}%"] * 3
    if visibility:
        where.append("private=?")
        params.append(int(visibility == "private"))
    if archived is not None:
        where.append("archived=?")
        params.append(int(archived))
    if fork is not None:
        where.append("fork=?")
        params.append(int(fork))
    if language:
        where.append("language=?")
        params.append(language)
    if status == "completed":
        where.append("analysis_status IN ('completed','partial')")
    elif status == "pending":
        where.append("(analysis_status IS NULL OR analysis_status IN ('pending','failed'))")
    elif status == "flagged":
        where.append("analysis_status='failed'")
    elif status in ("running", "failed", "partial"):
        where.append("analysis_status=?")
        params.append(status)
    if flag == "recent":
        where.append("pushed_at >= datetime('now','-30 days')")
    elif flag == "needs_improvement":
        where.append("health_score IS NOT NULL AND health_score < 60")
    elif flag == "critical":
        where.append("id IN (SELECT repo_id FROM findings WHERE status='open' AND severity='critical')")
    elif flag == "starred":
        where.append("stars > 0")
    w = " AND ".join(where)
    total = db.scalar(f"SELECT COUNT(*) FROM repos WHERE {w}", params)
    rows = db.query(
        f"SELECT r.*, (SELECT COUNT(*) FROM findings f WHERE f.repo_id=r.id AND f.status='open' AND "
        f"f.severity='critical') critical_count, (SELECT COUNT(*) FROM findings f WHERE f.repo_id=r.id AND "
        f"f.status='open') open_findings FROM repos r WHERE {w} ORDER BY {SORTS.get(sort, SORTS['updated'])} "
        f"LIMIT ? OFFSET ?", (*params, page_size, (page - 1) * page_size))
    for r in rows:
        db.decode(r, "languages", "topics")
        r["analysis_error_detail"] = errors.explain(r["analysis_error"]) if r["analysis_status"] == "failed" else None
    flagged = db.scalar("SELECT COUNT(*) FROM repos WHERE analysis_status='failed'")
    languages = [r["language"] for r in db.query("SELECT DISTINCT language FROM repos WHERE language IS NOT NULL "
                                                 "ORDER BY language")]
    return {"items": rows, "total": total, "page": page, "page_size": page_size, "languages": languages,
            "flagged": flagged}


def _repo(repo_id: int) -> dict:
    r = db.decode(db.one("SELECT * FROM repos WHERE id=?", (repo_id,)), "languages", "topics")
    if not r:
        raise HTTPException(404, "Repository not found")
    return r


@router.get("/{repo_id}")
def get_repo(repo_id: int) -> dict:
    repo = _repo(repo_id)
    analysis = db.decode(db.one("SELECT * FROM analyses WHERE repo_id=? AND status IN ('completed','partial') "
                                "ORDER BY id DESC LIMIT 1", (repo_id,)), "scores", "report", "facts")
    last = db.one("SELECT id, status, error, started_at, finished_at, mode FROM analyses WHERE repo_id=? "
                  "ORDER BY id DESC LIMIT 1", (repo_id,))
    if analysis and analysis.get("scores"):
        analysis["scores"] = {k: v for k, v in analysis["scores"].items() if not k.startswith("_")}
    counts = db.one("SELECT SUM(state='open') open_issues, SUM(state='closed') closed_issues FROM issues "
                    "WHERE repo_id=?", (repo_id,))
    pr_counts = db.one("SELECT SUM(state='open') open, SUM(state='merged') merged, COUNT(*) total FROM pulls "
                       "WHERE repo_id=?", (repo_id,))
    running = jobs.is_running(f"analysis:{repo_id}")
    repo["analysis_error_detail"] = errors.explain(repo["analysis_error"]) if repo["analysis_status"] == "failed" else None
    if last and last.get("status") == "failed":
        last["error_detail"] = errors.explain(last.get("error"))
    return {"repo": repo, "analysis": analysis, "last_attempt": last, "issue_counts": counts, "pr_counts": pr_counts,
            "analysis_running": running}


@router.get("/{repo_id}/findings")
def findings(repo_id: int, status: str = "open") -> list[dict]:
    _repo(repo_id)
    return db.query(
        "SELECT * FROM findings WHERE repo_id=? AND (?='all' OR status=?) ORDER BY status, CASE severity WHEN "
        "'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, confidence DESC",
        (repo_id, status, status))


@router.get("/{repo_id}/findings/summary")
def findings_summary(repo_id: int) -> dict:
    """Totals shown at the end of the analysis report."""
    _repo(repo_id)
    sev = {r["severity"]: r["n"] for r in db.query(
        "SELECT severity, COUNT(*) n FROM findings WHERE repo_id=? AND status='open' GROUP BY severity", (repo_id,))}
    issues = {r["s"]: r["n"] for r in db.query(
        "SELECT COALESCE(issue_status,'none') s, COUNT(*) n FROM findings WHERE repo_id=? AND status='open' "
        "GROUP BY s", (repo_id,))}
    auto = db.scalar("SELECT COUNT(*) FROM ai_issues WHERE repo_id=? AND status='created' AND trigger='automatic'",
                     (repo_id,))
    manual = db.scalar("SELECT COUNT(*) FROM ai_issues WHERE repo_id=? AND status='created' AND "
                       "COALESCE(trigger,'manual')='manual'", (repo_id,))
    total = sum(sev.values())
    return {
        "total": total,
        "critical": sev.get("critical", 0), "high": sev.get("high", 0),
        "medium": sev.get("medium", 0), "low": sev.get("low", 0),
        "issues_auto": auto, "issues_manual": manual,
        "linked_existing": issues.get("linked_existing", 0), "failed": issues.get("failed", 0),
        "recommendations": total - issues.get("created", 0) - issues.get("linked_existing", 0),
        "resolved": db.scalar("SELECT COUNT(*) FROM findings WHERE repo_id=? AND status='resolved'", (repo_id,)),
        "dismissed": db.scalar("SELECT COUNT(*) FROM findings WHERE repo_id=? AND status='dismissed'", (repo_id,)),
    }


@router.get("/{repo_id}/history")
def history(repo_id: int) -> dict:
    _repo(repo_id)
    points = db.query("SELECT recorded_at, overall, scores FROM health_history WHERE repo_id=? ORDER BY id",
                      (repo_id,))
    for p in points:
        db.decode(p, "scores")
    analyses = db.query("SELECT id, status, mode, started_at, finished_at, overall, production_readiness, error, "
                        "files_analyzed, tokens_used, new_findings, resolved_findings, issues_created, head_sha, model "
                        "FROM analyses WHERE repo_id=? ORDER BY id DESC LIMIT 50", (repo_id,))
    return {"points": points, "analyses": analyses}


@router.post("/{repo_id}/analyze")
def analyze(repo_id: int, force: bool = False, market: bool | None = None) -> dict:
    repo = _repo(repo_id)
    jid = jobs.start("analysis", f"Analyse {repo['full_name']}",
                     lambda job: analyzer.analyze_repo(repo_id, job, force=force, include_market=market),
                     exclusive_key=f"analysis:{repo_id}")
    return {"job_id": jid}


@router.post("/{repo_id}/market")
async def market(repo_id: int) -> dict:
    _repo(repo_id)
    try:
        return await analyzer.run_market_only(repo_id)
    except analyzer.AnalysisFailed as e:
        raise HTTPException(400, str(e))


@router.post("/{repo_id}/refresh")
async def refresh(repo_id: int) -> dict:
    repo = _repo(repo_id)
    await sync.sync_one_repo(repo["full_name"])
    return {"ok": True}


@router.post("/analyze-all")
def analyze_all(force: bool = False, only_pending: bool = False, only_flagged: bool = False) -> dict:
    """Analyse many repositories in one background job. A repository that fails is flagged
    (analysis_status='failed' with the reason) and the job continues with the next one."""
    repos = sync.monitored_repos()
    if only_flagged:
        # Flagged repositories are retried even if monitoring settings would skip them.
        repos = db.query("SELECT * FROM repos WHERE analysis_status='failed' ORDER BY pushed_at DESC")
        force = True
    elif only_pending:
        repos = [r for r in repos if r["analysis_status"] not in ("completed", "partial", "running")]
    ids = [r["id"] for r in repos]
    if not ids:
        raise HTTPException(400, "No flagged repositories to re-analyse." if only_flagged else
                            "No repositories waiting for analysis. Sync GitHub first or check monitoring settings."
                            if only_pending else "No repositories to analyse. Sync GitHub first or check monitoring settings.")
    what = "flagged " if only_flagged else "pending " if only_pending else ""
    jid = jobs.start("analysis", f"Analyse {len(ids)} {what}repositor{'y' if len(ids) == 1 else 'ies'}",
                     lambda job: analyzer.analyze_many(ids, job, force=force), exclusive_key="analysis:all")
    return {"job_id": jid, "count": len(ids)}


class IssueRequest(BaseModel):
    allow_unverified: bool = False


class PushAllRequest(BaseModel):
    allow_unverified: bool = False


@router.get("/findings/push-all")
def push_all_preview() -> dict:
    """Preview of "Push all": open critical or security findings that have no GitHub issue yet."""
    return issue_manager.push_preview()


@router.post("/findings/push-all")
def push_all(body: PushAllRequest) -> dict:
    """File issues for every open critical or security finding across all repositories, as one background job."""
    n = issue_manager.push_preview()["total"]
    if not n:
        raise HTTPException(400, "Nothing to push: every open critical or security finding already has an issue.")
    jid = jobs.start("issues", "Push critical & security findings to GitHub",
                     lambda job: issue_manager.push_all(allow_unverified=body.allow_unverified, job=job),
                     exclusive_key="issues:push-all")
    return {"job_id": jid, "count": n}


class BulkIssueRequest(BaseModel):
    finding_ids: list[int] = Field(min_length=1, max_length=issue_manager.BULK_LIMIT)
    allow_unverified: bool = False


@router.post("/{repo_id}/findings/issues")
def create_issues_bulk(repo_id: int, body: BulkIssueRequest) -> dict:
    """Raise GitHub issues for several selected findings of one repository as a background job."""
    repo = db.one("SELECT full_name FROM repos WHERE id=?", (repo_id,))
    if not repo:
        raise HTTPException(404, "Repository not found")
    n = len(set(body.finding_ids))
    jid = jobs.start("issues", f"Create {n} issue{'s' if n != 1 else ''} in {repo['full_name']}",
                     lambda job: issue_manager.create_bulk(repo_id, body.finding_ids,
                                                           allow_unverified=body.allow_unverified, job=job),
                     exclusive_key=f"issues:{repo_id}")
    return {"job_id": jid, "count": n}


@router.post("/findings/{finding_id}/issue")
async def create_issue(finding_id: int, body: IssueRequest | None = None) -> dict:
    """Create a GitHub issue for one finding (verification and duplicate checks happen in issue_manager)."""
    try:
        return await issue_manager.create_for_finding(
            finding_id, manual=True, allow_unverified=bool(body and body.allow_unverified))
    except issue_manager.IssueError as e:
        raise HTTPException(404, str(e))
    except GitHubError as e:
        raise HTTPException(502, f"GitHub error: {e.message}")


@router.post("/findings/{finding_id}/dismiss")
def dismiss(finding_id: int) -> dict:
    f = db.one("SELECT f.title, r.full_name FROM findings f JOIN repos r ON r.id=f.repo_id WHERE f.id=?", (finding_id,))
    if not f:
        raise HTTPException(404, "Finding not found")
    db.execute("UPDATE findings SET status='dismissed', resolved_at=? WHERE id=?", (db.now_iso(), finding_id))
    audit.record("finding.dismiss", repo=f["full_name"], detail=f["title"])
    return {"ok": True}


@router.post("/findings/{finding_id}/reopen")
def reopen(finding_id: int) -> dict:
    f = db.one("SELECT f.title, f.status, r.full_name FROM findings f JOIN repos r ON r.id=f.repo_id WHERE f.id=?",
               (finding_id,))
    if not f or f["status"] != "dismissed":
        raise HTTPException(404, "Dismissed finding not found")
    db.execute("UPDATE findings SET status='open', resolved_at=NULL WHERE id=?", (finding_id,))
    audit.record("finding.reopen", repo=f["full_name"], detail=f["title"])
    return {"ok": True}
