"""AI analysis of issues and pull requests, and account-wide insights."""
from __future__ import annotations

import json
from typing import Any

from .. import db, security
from ..analysis import prompts
from ..analysis.schemas import IssueAnalysis, IssueBatchAnalysis, Insights, PRAnalysis
from .gemini import AIUnavailable, gemini
from .github_client import GitHubError, github
from . import settings_store


def _ai_allowed_for(repo_full: str) -> None:
    repo = db.one("SELECT private FROM repos WHERE full_name=?", (repo_full,))
    if repo and repo["private"] and not settings_store.get("privacy")["include_private_repos_in_ai"]:
        raise AIUnavailable("Private repositories are excluded from AI analysis in privacy settings.")


async def _repo_paths(repo_full: str) -> list[str]:
    repo = db.one("SELECT owner, name, head_sha FROM repos WHERE full_name=?", (repo_full,))
    if not repo or not repo["head_sha"]:
        return []
    try:
        data = await github.get(f"/repos/{repo_full}/git/trees/{repo['head_sha']}", recursive="1")
    except GitHubError:
        return []
    return [t["path"] for t in data.get("tree", []) if t["type"] == "blob" and not security.is_skipped_path(t["path"])
            and not security.is_sensitive_path(t["path"])]


async def analyze_issue(issue_id: int) -> dict[str, Any]:
    issue = db.one("SELECT * FROM issues WHERE id=?", (issue_id,))
    if not issue:
        raise ValueError("Issue not found")
    _ai_allowed_for(issue["repo_full_name"])
    issue["labels"] = db.loads(issue["labels"], [])
    comments = []
    if issue["comments"]:
        try:
            raw = await github.get_all(f"/repos/{issue['repo_full_name']}/issues/{issue['number']}/comments", max_pages=2)
            comments = [{"author": (c.get("user") or {}).get("login"), "body": c.get("body") or ""} for c in raw]
        except GitHubError:
            pass
    paths = await _repo_paths(issue["repo_full_name"])
    res = await gemini.generate_json(purpose="issue_analysis", repo=issue["repo_full_name"], schema=IssueAnalysis,
                                     prompt=prompts.issue_prompt(issue, paths, comments))
    ai = res.model_dump()
    ai["relevant_files"] = [p for p in ai["relevant_files"] if p in set(paths)]  # drop invented paths
    prev = db.loads(issue["ai"], {}) or {}
    ai = {**prev, **ai, "analyzed_at": db.now_iso()}
    db.execute("UPDATE issues SET ai=?, ai_updated_at=? WHERE id=?", (json.dumps(ai), db.now_iso(), issue_id))
    return ai


async def triage_repo(repo_full: str) -> dict[str, Any]:
    """Batch triage of a repository's open issues: summaries, kinds, duplicates/similar groups."""
    _ai_allowed_for(repo_full)
    issues = db.query("SELECT id, number, title, body, labels, state FROM issues WHERE repo_full_name=? AND "
                      "state='open' ORDER BY updated_at DESC LIMIT 60", (repo_full,))
    if not issues:
        return {"items": [], "groups": [], "unresolved_themes": []}
    res = await gemini.generate_json(purpose="issue_triage", repo=repo_full, schema=IssueBatchAnalysis,
                                     prompt=prompts.issue_batch_prompt(repo_full, issues))
    by_num = {i["number"]: i for i in issues}
    for item in res.items:
        row = by_num.get(item.number)
        if not row:
            continue
        related = [
            {"relation": g.relation, "numbers": [n for n in g.issue_numbers if n != item.number and n in by_num],
             "reason": g.reason}
            for g in res.groups if item.number in g.issue_numbers]
        prev = db.loads(db.scalar("SELECT ai FROM issues WHERE id=?", (row["id"],)), {}) or {}
        ai = {**prev, "summary": prev.get("summary") or item.summary, "triage_summary": item.summary,
              "kind": item.kind, "recommended_priority": item.recommended_priority, "critical": item.critical,
              "missing_information": item.missing_information or prev.get("missing_information", []),
              "related": [r for r in related if r["numbers"]], "triaged_at": db.now_iso()}
        db.execute("UPDATE issues SET ai=?, ai_updated_at=? WHERE id=?", (json.dumps(ai), db.now_iso(), row["id"]))
    out = res.model_dump()
    out["groups"] = [g for g in out["groups"] if len([n for n in g["issue_numbers"] if n in by_num]) > 1]
    db.upsert("settings", {"key": f"_triage:{repo_full}", "value": json.dumps({**out, "at": db.now_iso()})}, key="key")
    return out


async def analyze_pr(pr_id: int) -> dict[str, Any]:
    pr = db.one("SELECT * FROM pulls WHERE id=?", (pr_id,))
    if not pr:
        raise ValueError("Pull request not found")
    _ai_allowed_for(pr["repo_full_name"])
    files = await github.get_all(f"/repos/{pr['repo_full_name']}/pulls/{pr['number']}/files", max_pages=3)
    # Never send diffs of sensitive files.
    safe = []
    for f in files:
        if security.is_sensitive_path(f["filename"], settings_store.get("privacy")["sensitive_patterns"]):
            safe.append({**f, "patch": "[sensitive file: diff withheld]"})
        else:
            safe.append({**f, "patch": security.redact_secrets(f.get("patch") or "")[0]})
    detail = db.loads(pr["detail"], {}) or {}
    res = await gemini.generate_json(purpose="pr_analysis", repo=pr["repo_full_name"], schema=PRAnalysis,
                                     prompt=prompts.pr_prompt(pr, safe, detail))
    ai = {**res.model_dump(), "analyzed_at": db.now_iso(), "head_sha": pr["head_sha"],
          "files": [{"filename": f["filename"], "status": f["status"], "additions": f["additions"],
                     "deletions": f["deletions"]} for f in files]}
    db.execute("UPDATE pulls SET ai=?, ai_updated_at=? WHERE id=?", (json.dumps(ai), db.now_iso(), pr_id))
    return ai


# ---------------------------------------------------------------------------
# Account-wide insights
# ---------------------------------------------------------------------------
def attention_data() -> dict[str, Any]:
    """Deterministic 'needs attention' data. Shown even without AI."""
    critical = db.query(
        "SELECT f.id, f.title, f.severity, f.category, f.file, r.full_name repo FROM findings f JOIN repos r ON "
        "r.id=f.repo_id WHERE f.status='open' AND f.severity IN ('critical','high') ORDER BY "
        "CASE f.severity WHEN 'critical' THEN 0 ELSE 1 END, f.last_seen DESC LIMIT 25")
    security_items = [c for c in critical if c["category"] in ("security", "dependencies")]
    latest = db.query(
        "SELECT a.repo_id, r.full_name, a.report, a.scores FROM analyses a JOIN repos r ON r.id=a.repo_id WHERE a.id IN "
        "(SELECT MAX(id) FROM analyses WHERE status IN ('completed','partial') GROUP BY repo_id)")
    outdated, missing_docs = [], []
    for a in latest:
        rep = db.loads(a["report"], {}) or {}
        sc = db.loads(a["scores"], {}) or {}
        deps = rep.get("dependencies") or {}
        n_out = len(deps.get("outdated", []))
        n_vul = len(deps.get("vulnerable", []))
        if n_out or n_vul:
            outdated.append({"repo": a["full_name"], "outdated": n_out, "vulnerable": n_vul,
                             "major": len([o for o in deps.get("outdated", []) if o["level"] == "major"])})
        if sc.get("documentation") is not None and sc["documentation"] < 50:
            missing_docs.append({"repo": a["full_name"], "documentation": sc["documentation"]})
    unresolved = db.query(
        "SELECT repo_full_name repo, COUNT(*) open, SUM(CASE WHEN created_at < datetime('now','-90 days') THEN 1 ELSE 0 "
        "END) stale FROM issues WHERE state='open' GROUP BY repo_full_name ORDER BY open DESC LIMIT 10")
    prs = db.query(
        "SELECT id, repo_full_name repo, number, title, html_url, review_status, mergeable_state, "
        "json_extract(detail,'$.unanswered') unanswered, is_mine FROM pulls WHERE state='open' AND (review_status="
        "'changes_requested' OR mergeable_state='dirty' OR mergeable=0 OR json_extract(detail,'$.unanswered') > 0 OR "
        "(is_mine=0 AND external=0 AND review_status='review_pending')) ORDER BY updated_at DESC LIMIT 20")
    maintenance = db.query(
        "SELECT full_name repo, pushed_at, health_score FROM repos WHERE archived=0 AND fork=0 AND "
        "(pushed_at < datetime('now','-180 days') OR health_score < 50) ORDER BY health_score ASC LIMIT 10")
    return {"critical_findings": critical, "security": security_items,
            "outdated_dependencies": sorted(outdated, key=lambda x: -(x["vulnerable"] * 10 + x["major"]))[:10],
            "missing_documentation": sorted(missing_docs, key=lambda x: x["documentation"])[:10],
            "unresolved_issues": unresolved, "pull_requests": prs, "maintenance": maintenance}


async def generate_insights(trigger: str = "manual") -> dict[str, Any]:
    data = attention_data()
    repos = db.query("SELECT full_name, language, stars, health_score, pushed_at, archived, private, open_issues, "
                     "analysis_status FROM repos ORDER BY health_score IS NULL, health_score ASC LIMIT 80")
    payload = {"repositories": repos, **data}
    res = await gemini.generate_json(purpose="insights", schema=Insights, prompt=prompts.insights_prompt(payload))
    content = {**res.model_dump(), "generated_at": db.now_iso(), "trigger": trigger}
    db.execute("INSERT INTO insights (created_at, trigger, content) VALUES (?,?,?)",
               (db.now_iso(), trigger, json.dumps(content)))
    return content


def latest_insights() -> dict | None:
    row = db.one("SELECT content FROM insights ORDER BY id DESC LIMIT 1")
    return db.loads(row["content"]) if row else None
