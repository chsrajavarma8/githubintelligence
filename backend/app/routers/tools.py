"""CI monitoring, GitHub security alerts, report export, suggested fixes, cleanup and desktop notifications."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, Response

from .. import db
from ..config import APP_VERSION
from ..services import ci, cleanup, desktop, fixes, reports, security_alerts

router = APIRouter(prefix="/api")


@router.get("/version")
def version() -> dict:
    return {"version": APP_VERSION}


# --- CI / GitHub Actions ---------------------------------------------------------
@router.get("/ci/summary")
def ci_summary(days: int = Query(30, ge=1, le=90)) -> dict:
    return {**ci.summary(days), "workflows": ci.workflow_stats(None, days), "days": days}


@router.get("/ci/runs")
def ci_runs(repo_id: int | None = None, conclusion: str = "", branch: str = "", workflow: str = "",
            page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200)) -> dict:
    return ci.list_runs(repo_id=repo_id, conclusion=conclusion, branch=branch, workflow=workflow, limit=page_size,
                        offset=(page - 1) * page_size)


@router.get("/ci/runs/{run_id}")
def ci_run(run_id: int) -> dict:
    r = db.decode(db.one("SELECT * FROM workflow_runs WHERE id=?", (run_id,)), "ai")
    if not r:
        raise HTTPException(404, "Workflow run not found")
    return r


@router.post("/ci/runs/{run_id}/explain")
async def ci_explain(run_id: int) -> dict:
    try:
        return await ci.explain_failure(run_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/ci/repos/{repo_id}/refresh")
async def ci_refresh(repo_id: int) -> dict:
    repo = db.one("SELECT * FROM repos WHERE id=?", (repo_id,))
    if not repo:
        raise HTTPException(404, "Repository not found")
    return {"runs": await ci.sync_runs(repo)}


# --- GitHub security alerts --------------------------------------------------------
@router.get("/security-alerts")
def alerts_overview() -> dict:
    return security_alerts.overview()


@router.post("/repos/{repo_id}/security-alerts/refresh")
async def alerts_refresh(repo_id: int) -> dict:
    repo = db.one("SELECT * FROM repos WHERE id=?", (repo_id,))
    if not repo:
        raise HTTPException(404, "Repository not found")
    return await security_alerts.sync_alerts(repo)


# --- Reports ---------------------------------------------------------------------
@router.get("/repos/{repo_id}/report.md")
def report_md(repo_id: int) -> Response:
    try:
        name, md = reports.build_markdown(repo_id)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return Response(md, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/repos/{repo_id}/report.html")
def report_html(repo_id: int) -> HTMLResponse:
    try:
        name, md = reports.build_markdown(repo_id)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return HTMLResponse(reports.markdown_to_html(md, name.removesuffix(".md")),
                        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                                                            "script-src 'unsafe-inline'; img-src data:"})


# --- Suggested fixes ---------------------------------------------------------------
@router.post("/findings/{finding_id}/fix")
async def suggest_fix(finding_id: int) -> dict:
    try:
        return await fixes.suggest(finding_id)
    except fixes.FixError as e:
        raise HTTPException(400, str(e))


@router.get("/findings/{finding_id}/fix")
def get_fix(finding_id: int) -> dict[str, Any]:
    return {"fix": fixes.stored(finding_id)}


# --- Cleanup ---------------------------------------------------------------------
@router.get("/cleanup")
def cleanup_overview(inactive_days: int = Query(365, ge=30, le=3650)) -> dict:
    return cleanup.repo_overview(inactive_days)


@router.get("/cleanup/repos/{repo_id}/branches")
async def cleanup_branches(repo_id: int, stale_days: int = Query(90, ge=7, le=3650)) -> dict:
    try:
        return await cleanup.branches(repo_id, stale_days)
    except ValueError as e:
        raise HTTPException(404, str(e))


# --- Desktop notifications ----------------------------------------------------------
@router.get("/desktop-notifications")
def desktop_status() -> dict:
    return desktop.supported()


@router.post("/desktop-notifications/test")
def desktop_test() -> dict:
    info = desktop.supported()
    if not info["supported"]:
        raise HTTPException(400, str(info.get("hint") or "Desktop notifications are not supported here."))
    desktop.send("GitHub Intelligence", "Desktop notifications are working.", wait=True)
    return {"ok": True, **info}
