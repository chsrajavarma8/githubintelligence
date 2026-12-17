"""GitHub Actions monitoring: workflow runs, success rates, flaky workflows and AI explanations of failures.

Read-only. Runs are fetched during sync (latest page per repository) and kept for 90 days.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime
from typing import Any

from .. import db, security
from ..analysis import prompts
from ..analysis.schemas import CIFailureExplanation
from .gemini import AIUnavailable, gemini
from .github_client import GitHubError, github
from .notifications import notify
from . import settings_store

FAILED = ("failure", "timed_out", "startup_failure")
LOG_LINES = 300


def _dt(ts: str | None) -> datetime | None:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None


def _run_row(repo: dict, r: dict) -> dict:
    start, end = _dt(r.get("run_started_at") or r.get("created_at")), _dt(r.get("updated_at"))
    duration = int((end - start).total_seconds()) if start and end and r.get("status") == "completed" else None
    return {
        "id": r["id"], "repo_id": repo["id"], "repo_full_name": repo["full_name"],
        "workflow_id": r.get("workflow_id"), "workflow_name": r.get("name") or r.get("display_title") or "workflow",
        "run_number": r.get("run_number"), "run_attempt": r.get("run_attempt") or 1, "event": r.get("event"),
        "branch": r.get("head_branch"), "head_sha": r.get("head_sha"), "status": r.get("status"),
        "conclusion": r.get("conclusion"), "html_url": r.get("html_url"),
        "actor": (r.get("actor") or {}).get("login"), "created_at": r.get("created_at"),
        "updated_at": r.get("updated_at"), "duration_s": duration,
    }


async def sync_runs(repo: dict) -> int:
    """Store the most recent workflow runs of one repository and announce new failures on the default branch."""
    if not settings_store.get("github")["sync_actions"]:
        return 0
    initial = repo.get("ci_synced_at") is None
    try:
        data = await github.get(f"/repos/{repo['full_name']}/actions/runs", per_page=50)
    except GitHubError as e:
        if e.status in (403, 404):  # Actions disabled or token without Actions: read
            db.execute("UPDATE repos SET ci_synced_at=? WHERE id=?", (db.now_iso(), repo["id"]))
            return 0
        raise
    runs = (data or {}).get("workflow_runs", [])
    for r in runs:
        known = db.one("SELECT conclusion FROM workflow_runs WHERE id=?", (r["id"],))
        db.upsert("workflow_runs", _run_row(repo, r))
        just_failed = r.get("conclusion") in FAILED and (not known or known["conclusion"] not in FAILED)
        if just_failed and not initial and r.get("head_branch") == repo.get("default_branch"):
            notify(title=f"CI failed: {r.get('name')} on {repo['full_name']}", event_type="ci_failed",
                   repo=repo["full_name"], repo_id=repo["id"], priority="high", url=r.get("html_url"),
                   description=f"Run #{r.get('run_number')} on {r.get('head_branch')} ({r.get('event')}) "
                               f"ended with '{r.get('conclusion')}'.",
                   link=f"/ci?run={r['id']}", dedupe_key=f"ci-failed:{r['id']}:{r.get('run_attempt') or 1}")
    db.execute("DELETE FROM workflow_runs WHERE repo_id=? AND created_at < datetime('now','-90 days')", (repo["id"],))
    db.execute("UPDATE repos SET ci_synced_at=? WHERE id=?", (db.now_iso(), repo["id"]))
    return len(runs)


def workflow_stats(repo_id: int | None = None, days: int = 30) -> list[dict[str, Any]]:
    """Per-workflow success rate, average duration, last result and flakiness over the last `days` days.

    A workflow counts as flaky when the same commit both failed and succeeded (a re-run fixed it)."""
    where, params = ["created_at >= datetime('now', ?)", "status='completed'"], [f"-{days} days"]
    if repo_id:
        where.append("repo_id=?")
        params.append(repo_id)
    rows = db.query(f"SELECT * FROM workflow_runs WHERE {' AND '.join(where)} ORDER BY created_at DESC", params)
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["repo_id"], r["repo_full_name"], r["workflow_id"], r["workflow_name"])].append(r)
    out = []
    for (rid, full, wid, name), runs in groups.items():
        decided = [r for r in runs if r["conclusion"] in ("success", *FAILED)]
        ok = sum(r["conclusion"] == "success" for r in decided)
        by_sha: dict[str, set] = defaultdict(set)
        for r in decided:
            by_sha[r["head_sha"]].add("ok" if r["conclusion"] == "success" else "fail")
        flaky_commits = sum(1 for v in by_sha.values() if v == {"ok", "fail"})
        durations = [r["duration_s"] for r in runs if r["duration_s"]]
        last = runs[0]
        out.append({
            "repo_id": rid, "repo_full_name": full, "workflow_id": wid, "workflow_name": name,
            "runs": len(runs), "success": ok, "failed": len(decided) - ok,
            "success_rate": round(100 * ok / len(decided), 1) if decided else None,
            "avg_duration_s": round(sum(durations) / len(durations)) if durations else None,
            "flaky_commits": flaky_commits, "flaky": flaky_commits > 0,
            "last_conclusion": last["conclusion"], "last_run_at": last["created_at"], "last_run_url": last["html_url"],
            "last_run_id": last["id"], "last_branch": last["branch"],
        })
    out.sort(key=lambda w: (w["last_conclusion"] == "success", w["success_rate"] or 0))
    return out


def summary(days: int = 30) -> dict[str, Any]:
    s = db.one("SELECT COUNT(*) total, SUM(conclusion='success') ok, "
               f"SUM(conclusion IN ({','.join('?' * len(FAILED))})) failed, COUNT(DISTINCT repo_id) repos "
               "FROM workflow_runs WHERE status='completed' AND created_at >= datetime('now', ?)",
               (*FAILED, f"-{days} days")) or {}
    stats = workflow_stats(None, days)
    decided = (s.get("ok") or 0) + (s.get("failed") or 0)
    return {
        "runs": s.get("total") or 0, "success": s.get("ok") or 0, "failed": s.get("failed") or 0,
        "repos": s.get("repos") or 0, "success_rate": round(100 * (s.get("ok") or 0) / decided, 1) if decided else None,
        "failing_now": sum(1 for w in stats if w["last_conclusion"] in FAILED),
        "flaky": sum(1 for w in stats if w["flaky"]), "workflow_count": len(stats),
        "in_progress": db.scalar("SELECT COUNT(*) FROM workflow_runs WHERE status IN ('queued','in_progress')") or 0,
    }


def _tail(log: str, n: int = LOG_LINES) -> str:
    # Strip GitHub's ISO timestamps to save context; keep the last n lines, where failures are reported.
    lines = [re.sub(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ", "", ln) for ln in log.splitlines()]
    return "\n".join(lines[-n:])


async def explain_failure(run_id: int) -> dict[str, Any]:
    """Ask Gemini why a run failed, using the job list and the tail of the first failed job's log."""
    run = db.one("SELECT * FROM workflow_runs WHERE id=?", (run_id,))
    if not run:
        raise ValueError("Workflow run not found. Sync GitHub first.")
    if run["conclusion"] not in FAILED:
        raise ValueError("Only failed runs can be explained.")
    repo = db.one("SELECT private FROM repos WHERE id=?", (run["repo_id"],))
    if repo and repo["private"] and not settings_store.get("privacy")["include_private_repos_in_ai"]:
        raise AIUnavailable("Private repositories are excluded from AI analysis in privacy settings.")
    data = await github.get(f"/repos/{run['repo_full_name']}/actions/runs/{run_id}/jobs", per_page=50)
    jobs = data.get("jobs", []) if data else []
    brief = [{"name": j.get("name"), "conclusion": j.get("conclusion"),
              "steps": [{"name": s.get("name"), "conclusion": s.get("conclusion")} for s in j.get("steps") or []]}
             for j in jobs]
    failed = next((j for j in jobs if j.get("conclusion") in FAILED), None)
    log = ""
    if failed:
        try:
            log = _tail(await github.job_log(run["repo_full_name"], failed["id"]))
        except GitHubError:
            log = "(log not available: it may have expired)"
    log, _ = security.redact_secrets(security.scrub(log))
    res = await gemini.generate_json(purpose="ci_failure", repo=run["repo_full_name"], schema=CIFailureExplanation,
                                     prompt=prompts.ci_failure_prompt(run["repo_full_name"], run, brief, log or "(empty)"),
                                     max_output_tokens=4096)
    ai = res.model_dump()
    ai["likely_files"] = [p for p in ai["likely_files"] if p and p in log]  # only paths the log actually mentions
    ai.update(job=failed.get("name") if failed else None, job_url=failed.get("html_url") if failed else None,
              analyzed_at=db.now_iso())
    db.execute("UPDATE workflow_runs SET ai=?, ai_updated_at=? WHERE id=?", (json.dumps(ai), db.now_iso(), run_id))
    return ai


def list_runs(*, repo_id: int | None = None, conclusion: str = "", branch: str = "", workflow: str = "",
              limit: int = 50, offset: int = 0) -> dict[str, Any]:
    where, params = ["1=1"], []
    if repo_id:
        where.append("repo_id=?")
        params.append(repo_id)
    if conclusion == "failed":
        where.append(f"conclusion IN ({','.join('?' * len(FAILED))})")
        params += FAILED
    elif conclusion == "running":
        where.append("status IN ('queued','in_progress','waiting','requested','pending')")
    elif conclusion:
        where.append("conclusion=?")
        params.append(conclusion)
    if branch:
        where.append("branch=?")
        params.append(branch)
    if workflow:
        where.append("workflow_name=?")
        params.append(workflow)
    w = " AND ".join(where)
    items = db.query(f"SELECT * FROM workflow_runs WHERE {w} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                     (*params, limit, offset))
    for r in items:
        db.decode(r, "ai")
    return {"items": items, "total": db.scalar(f"SELECT COUNT(*) FROM workflow_runs WHERE {w}", params)}
