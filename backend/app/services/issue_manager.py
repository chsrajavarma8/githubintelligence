"""GitHub issue creation for findings: manual (per finding) and automatic (during analysis).

Safeguards, in order:
1. Automatic creation follows Settings → AI Automation: by default verified Critical and High findings only,
   Medium on opt-in, Low never unless enabled. Confidence threshold, category filter and a per-run cap apply.
2. Evidence must be verified (static facts, or AI findings whose quoted evidence was found in the file).
   Before posting, the finding is re-checked against the repository's latest commit: the affected file must still
   exist and, for AI findings, the quoted evidence must still be present.
3. Repository must be writable, not archived and have issues enabled (and owned, for automatic creation).
4. Duplicate checks: local history by fingerprint, a hidden fingerprint marker searched on GitHub, and title
   similarity against open and recently closed issues. A duplicate is linked to the finding instead of re-created.
5. Issue text is scrubbed for secrets before posting. Every attempt is recorded in history and the audit log.
"""
from __future__ import annotations

import difflib
import logging
import re
from typing import Any

from .. import db, security
from . import audit, settings_store
from .github_client import GitHubError, github
from .notifications import notify

log = logging.getLogger("ghi.issues")

SEV_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}
LABEL_COLORS = {"ai-audit": "6f5849", "priority: critical": "b60205", "priority: high": "d93f0b",
                "priority: medium": "fbca04", "priority: low": "0e8a16"}
CATEGORY_NAMES = {"code_quality": "code quality", "production_readiness": "production readiness"}
MARKER = "github-intelligence:fp="


class IssueError(Exception):
    """A request that cannot be fulfilled (shown to the user as-is)."""


def _norm(t: str) -> str:
    t = re.sub(r"^\[ai audit\]\s*", "", t.lower())
    t = re.sub(r"^(critical|high|medium|low)\s*[:\-]\s*", "", t)
    return re.sub(r"[^a-z0-9 ]+", " ", t).strip()


def _cat(c: str) -> str:
    return CATEGORY_NAMES.get(c, c.replace("_", " "))


def labels_for(f: dict, cfg: dict) -> list[str]:
    labels = list(cfg["labels"]) + [f"priority: {f['severity']}"]
    if cfg.get("add_category_label", True):
        labels.append(f"area: {_cat(f['category'])}")
    return list(dict.fromkeys(labels))


def build_issue(repo: dict, f: dict, analysis_id: int | None) -> tuple[str, str]:
    title = f"[AI Audit] {f['title']}"[:240]
    loc = (f"`{f['file']}`" + (f" (line {f['line']})" if f.get("line") else "")) if f.get("file") else \
        "Repository-wide (no single file)"
    evidence = (f.get("evidence") or "").strip()
    if evidence and f.get("source") == "ai":
        evidence_block = "```\n" + evidence[:1500] + "\n```"
    else:
        evidence_block = evidence or "Detected from repository structure and metadata."
    verified = (f"Confirmed by GitHub ({(f.get('alert_kind') or 'security').replace('_', ' ')} alert"
                + (f": {f['external_url']}" if f.get("external_url") else "") + ")." if f.get("source") == "github"
                else "Verified — the evidence was located in the repository at the analysed commit and re-checked against "
                "the latest commit before this issue was opened." if f.get("verified")
                else "Not independently verified — review before acting.")
    sha = (repo.get("analyzed_sha") or repo.get("head_sha") or "")[:10]
    body = f"""## Problem summary
{f['problem']}

## Technical explanation
{f.get('why') or 'See the problem summary.'}

## Affected file
{loc}

## Evidence
{evidence_block}

{verified}

## Potential impact
{f.get('why') or 'See above.'}

| Severity | Category | Priority | Confidence |
|---|---|---|---|
| **{f['severity'].title()}** | {_cat(f['category']).title()} | {f['severity'].title()} | {round((f.get('confidence') or 0) * 100)}% |

## Recommended solution
{f.get('solution') or 'See the problem summary.'}

**Expected benefit:** {f.get('benefit') or '—'}
**Estimated complexity:** {f.get('complexity') or '—'}

## Details
- Detection date: {(f.get('first_seen') or db.now_iso())[:10]}
- Detection source: {'static analysis' if f.get('source') == 'static' else 'GitHub security alert' if f.get('source') == 'github' else 'AI code review (Gemini)'}
- Analysis reference: analysis #{analysis_id or f.get('analysis_id')} at commit `{sha}`

---
_Opened by GitHub Intelligence, a local repository analysis tool. Review before acting._
<!-- {MARKER}{f['fingerprint']} -->
"""
    return title, security.scrub(body)


async def find_duplicate(repo: dict, f: dict, title: str) -> tuple[str, str | None] | None:
    """Return (reason, issue_url) if a matching issue already exists."""
    prior = db.one("SELECT issue_url FROM ai_issues WHERE repo_id=? AND fingerprint=? AND status='created'",
                   (repo["id"], f["fingerprint"]))
    if prior:
        return f"An issue was already created for this finding: {prior['issue_url']}", prior["issue_url"]
    try:
        found = await github.get("/search/issues", q=f'repo:{repo["full_name"]} "{MARKER}{f["fingerprint"]}" in:body',
                                 per_page=1)
        if found.get("total_count"):
            url = found["items"][0]["html_url"]
            return f"An existing issue carries this finding's fingerprint: {url}", url
    except GitHubError as e:
        log.info("Fingerprint search failed: %s", e)
    try:
        live = await github.get_all(f"/repos/{repo['full_name']}/issues", max_pages=3, state="open")
    except GitHubError:
        live = []
    candidates = [(i["title"], i["html_url"]) for i in live if "pull_request" not in i]
    candidates += [(r["title"], r["html_url"]) for r in db.query(
        "SELECT title, html_url FROM issues WHERE repo_id=? AND (state='open' OR closed_at > datetime('now','-90 days'))",
        (repo["id"],))]
    nt = _norm(title)
    best = max(((difflib.SequenceMatcher(None, nt, _norm(t)).ratio(), url) for t, url in candidates), default=None)
    if best and best[0] >= 0.82:
        return f"A similar issue already exists ({round(best[0] * 100)}% title match): {best[1]}", best[1]
    return None


def eligible(repo: dict, f: dict, cfg: dict, *, manual: bool) -> str | None:
    """Return None if the finding may become an issue, otherwise the reason it may not."""
    if f.get("status") != "open":
        return "This finding is no longer open."
    if f.get("issue_url"):
        return f"An issue is already linked: {f['issue_url']}"
    if repo["archived"]:
        return "The repository is archived, so issues cannot be opened."
    if not repo["has_issues"]:
        return "Issues are disabled for this repository."
    if not repo["can_push"]:
        return "Your token does not have write access to this repository."
    if not manual and cfg["only_owned_repos"] and not repo["is_owner"]:
        return "Automatic creation is limited to repositories you own (Settings → AI Automation)."
    return None


def auto_rule(f: dict, cfg: dict) -> str | None:
    """Return None if the automation rules select this finding, otherwise why not."""
    security_rule = cfg.get("auto_security_all", True) and f["category"] == "security"
    if f["severity"] not in cfg["auto_severities"] and not security_rule:
        return f"{f['severity'].title()} findings are recommendations (Settings → AI Automation)."
    if f["category"] not in cfg["categories"]:
        return "Category not selected for automatic issues."
    if not f["verified"]:
        return "Evidence could not be verified in the repository."
    if (f["confidence"] or 0) < cfg["min_confidence"]:
        return f"Confidence {round((f['confidence'] or 0) * 100)}% is below the {round(cfg['min_confidence'] * 100)}% threshold."
    return None


async def reverify(repo: dict, f: dict) -> str | None:
    """Re-check the finding against the repository's default branch. Returns None if it still holds.

    Existence is checked from the git tree (paths only). File content is fetched only for verified AI findings, to
    confirm the quoted evidence is still there, and never for sensitive files."""
    if not f.get("file"):
        return None
    from ..analysis import collector

    tree, truncated = await collector.fetch_tree(repo["owner"], repo["name"], repo["default_branch"])
    if not truncated and f["file"] not in {x.path for x in tree}:
        return f"{f['file']} no longer exists on {repo['default_branch']}. Re-run the analysis."
    ev = re.sub(r"\s+", " ", (f.get("evidence") or "")).strip()
    sensitive = security.is_sensitive_path(f["file"], settings_store.get("privacy")["sensitive_patterns"])
    if f.get("source") == "ai" and f.get("verified") and not sensitive and len(ev) >= 6 and "[REDACTED" not in ev:
        content = await github.file_content(repo["owner"], repo["name"], f["file"], repo["default_branch"])
        if ev not in re.sub(r"\s+", " ", content.decode("utf-8", "replace")):
            return (f"The quoted evidence is no longer present in {f['file']} on {repo['default_branch']}; "
                    "the problem may already be fixed. Re-run the analysis.")
    return None


def _set_status(fid: int, status: str, *, url: str | None = None, number: int | None = None,
                error: str | None = None) -> None:
    db.execute("UPDATE findings SET issue_status=?, issue_error=?, issue_url=COALESCE(?, issue_url), "
               "issue_number=COALESCE(?, issue_number) WHERE id=?", (status, error, url, number, fid))


def _history(repo: dict, f: dict, title: str, status: str, trigger: str, *, reason: str | None = None,
             url: str | None = None, number: int | None = None) -> None:
    db.execute(
        "INSERT INTO ai_issues (repo_id, repo_full_name, finding_id, fingerprint, title, status, reason, issue_number, "
        "issue_url, created_at, severity, category, analysis_id, trigger) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (repo["id"], repo["full_name"], f["id"], f["fingerprint"], title, status, reason, number, url, db.now_iso(),
         f["severity"], f["category"], f.get("analysis_id"), trigger))


async def create_for_finding(finding_id: int, *, manual: bool = False,
                             allow_unverified: bool = False) -> dict[str, Any]:
    """Create a GitHub issue for one finding. Returns {status, reason?, url?, number?}.

    status: created | duplicate | skipped | failed."""
    f = db.one("SELECT * FROM findings WHERE id=?", (finding_id,))
    if not f:
        raise IssueError("Finding not found.")
    repo = db.one("SELECT * FROM repos WHERE id=?", (f["repo_id"],))
    if not repo:
        raise IssueError("The repository for this finding is no longer synced.")
    cfg = settings_store.get("automation")
    trigger = "manual" if manual else "automatic"
    actor = "user" if manual else "automation"

    reason = eligible(repo, f, cfg, manual=manual)
    if reason:
        return {"status": "skipped", "reason": reason}
    if not f["verified"] and not allow_unverified:
        return {"status": "skipped", "reason": "The evidence for this finding could not be verified in the repository.",
                "needs_confirmation": manual}

    title, body = build_issue(repo, f, f.get("analysis_id"))
    try:
        stale = await reverify(repo, f)
    except GitHubError as e:
        stale = None
        log.info("Re-verification skipped for finding %s: %s", f["id"], e)
    if stale:
        _set_status(f["id"], "unverified", error=stale)
        audit.record("issue.skip_stale", actor=actor, repo=repo["full_name"], detail=f"{f['title']}: {stale}",
                     status="skipped")
        return {"status": "skipped", "reason": stale}

    dup = await find_duplicate(repo, f, title)
    if dup:
        why, url = dup
        _history(repo, f, title, "skipped_duplicate", trigger, reason=why, url=url)
        if url:
            _set_status(f["id"], "linked_existing", url=url)
        audit.record("issue.duplicate", actor=actor, repo=repo["full_name"], detail=f"{f['title']}: {why}",
                     status="skipped", url=url)
        return {"status": "duplicate", "reason": why, "url": url}

    labels = labels_for(f, cfg)
    try:
        for lb in labels:
            await github.ensure_label(repo["owner"], repo["name"], lb, LABEL_COLORS.get(lb, "e5bf89"),
                                      "Created by GitHub Intelligence")
        issue = await github.create_issue(repo["owner"], repo["name"], title, body, labels)
    except (GitHubError, ValueError) as e:
        msg = security.scrub(getattr(e, "message", None) or str(e))[:500]
        _history(repo, f, title, "failed", trigger, reason=msg)
        _set_status(f["id"], "failed", error=msg)
        audit.record("issue.create", actor=actor, repo=repo["full_name"], detail=f"{f['title']}: {msg}",
                     status="failed")
        notify(title=f"Issue creation failed: {f['title']}", event_type="issue_failed", repo=repo["full_name"],
               repo_id=repo["id"], finding_id=f["id"], finding_title=f["title"],
               priority="high" if f["severity"] in ("critical", "high") else "medium",
               description=f"{msg} — open the finding to retry.",
               dedupe_key=f"issue-fail:{f['id']}:{db.now_iso()[:13]}")
        return {"status": "failed", "reason": msg}

    _history(repo, f, title, "created", trigger, url=issue["html_url"], number=issue["number"])
    # Show the new issue in the Issues page right away instead of waiting for the next sync.
    try:
        from .sync import store_issue
        store_issue(repo, {"title": title, "body": body, "labels": labels, "user": {"login": None}, **issue})
    except Exception as e:  # noqa: BLE001 - the issue exists on GitHub; the next sync will store it
        log.warning("Could not store new issue #%s locally: %s", issue.get("number"), e)
    _set_status(f["id"], "created", url=issue["html_url"], number=issue["number"])
    audit.record("issue.create", actor=actor, repo=repo["full_name"],
                 detail=f"#{issue['number']} {title} [{f['severity']}]", url=issue["html_url"])
    notify(title=f"Issue #{issue['number']} created: {f['title']}", event_type="ai_issue_created",
           repo=repo["full_name"], repo_id=repo["id"], finding_id=f["id"], finding_title=f["title"],
           priority=f["severity"] if f["severity"] in ("critical", "high") else "medium",
           description=f"{f['severity'].title()} · {_cat(f['category'])} · {'created automatically' if not manual else 'created by you'}",
           url=issue["html_url"], issue_url=issue["html_url"], dedupe_key=f"ai-issue:{issue['id']}")
    return {"status": "created", "url": issue["html_url"], "number": issue["number"], "title": title,
            "labels": labels}


async def auto_create(repo_id: int, analysis_id: int) -> dict[str, int]:
    """Create issues for findings selected by the automation rules. Returns counts per outcome."""
    counts = {"created": 0, "duplicate": 0, "failed": 0, "skipped": 0}
    cfg = settings_store.get("automation")
    if not cfg["auto_create_issues"]:
        return counts
    repo = db.one("SELECT * FROM repos WHERE id=?", (repo_id,))
    if not repo or eligible(repo, {"status": "open"}, cfg, manual=False):
        return counts
    rows = db.query("SELECT * FROM findings WHERE repo_id=? AND status='open' AND issue_url IS NULL "
                    "AND COALESCE(issue_status,'') NOT IN ('unverified')", (repo_id,))
    candidates = [f for f in rows if auto_rule(f, cfg) is None]
    candidates.sort(key=lambda f: (-SEV_RANK.get(f["severity"], 0), -(f["confidence"] or 0)))
    for f in candidates:
        if counts["created"] >= cfg["max_issues_per_run"]:
            break
        # Duplicates already identified are linked; do not search GitHub again on every run.
        if db.scalar("SELECT 1 FROM ai_issues WHERE repo_id=? AND fingerprint=? AND status IN "
                     "('created','skipped_duplicate')", (repo_id, f["fingerprint"])):
            continue
        try:
            res = await create_for_finding(f["id"])
        except IssueError:
            continue
        counts[res["status"] if res["status"] in counts else "skipped"] += 1
    if counts["created"] or counts["failed"]:
        audit.record("issue.auto_run", actor="automation", repo=repo["full_name"],
                     detail=f"analysis #{analysis_id}: {counts}", status="failed" if counts["failed"] else "ok")
    return counts


def history(limit: int = 100, status: str | None = None) -> list[dict]:
    where, params = ("WHERE a.status=?", [status]) if status else ("", [])
    return db.query(
        f"SELECT a.*, f.title AS finding_title, f.status AS finding_status FROM ai_issues a "
        f"LEFT JOIN findings f ON f.id = a.finding_id {where} ORDER BY a.id DESC LIMIT ?", (*params, limit))


def summary() -> dict[str, Any]:
    return {
        "created": db.scalar("SELECT COUNT(*) FROM ai_issues WHERE status='created'"),
        "automatic": db.scalar("SELECT COUNT(*) FROM ai_issues WHERE status='created' AND trigger='automatic'"),
        "duplicates": db.scalar("SELECT COUNT(*) FROM ai_issues WHERE status='skipped_duplicate'"),
        "failed_open": db.scalar("SELECT COUNT(*) FROM findings WHERE issue_status='failed' AND status='open'"),
    }


BULK_LIMIT = 50


async def create_bulk(repo_id: int, finding_ids: list[int], *, allow_unverified: bool = False, job=None) -> dict[str, Any]:
    """Create issues for several open findings of one repository, one at a time.

    Every finding goes through the same checks as a single manual creation (eligibility, verified evidence
    unless explicitly allowed, re-verification against the latest commit, duplicate detection)."""
    repo = db.one("SELECT * FROM repos WHERE id=?", (repo_id,))
    if not repo:
        raise IssueError("Repository not found.")
    ids = list(dict.fromkeys(int(i) for i in finding_ids))[:BULK_LIMIT]
    rows = {r["id"]: r for r in db.query(
        f"SELECT id, title, severity FROM findings WHERE repo_id=? AND id IN ({','.join('?' * len(ids))})",
        (repo_id, *ids))} if ids else {}
    results: list[dict[str, Any]] = []
    counts = {"created": 0, "duplicate": 0, "skipped": 0, "failed": 0}
    if job:
        job.update(total=len(ids), done=0, message="Verifying findings and checking for duplicates…")
    for n, fid in enumerate(ids, 1):
        f = rows.get(fid)
        if not f:
            r: dict[str, Any] = {"status": "skipped", "reason": "Finding does not belong to this repository."}
        else:
            try:
                r = await create_for_finding(fid, manual=True, allow_unverified=allow_unverified)
            except (IssueError, GitHubError) as e:
                r = {"status": "failed", "reason": getattr(e, "message", None) or str(e)}
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        results.append({"finding_id": fid, "title": f["title"] if f else None, "severity": f["severity"] if f else None,
                        **{k: r.get(k) for k in ("status", "reason", "url", "number", "needs_confirmation")}})
        if job:
            job.update(done=n, message=f"{n}/{len(ids)} · {counts['created']} created, {counts['duplicate']} existing, "
                                       f"{counts['skipped']} skipped, {counts['failed']} failed")
    audit.record("issue.bulk_create", repo=repo["full_name"],
                 detail=f"{len(ids)} selected: {counts['created']} created, {counts['duplicate']} linked to existing, "
                        f"{counts['skipped']} skipped, {counts['failed']} failed",
                 status="ok" if not counts["failed"] else "partial")
    errors = [f"{x['title']}: {x['reason']}" for x in results if x["status"] == "failed" and x["title"]]
    return {**counts, "selected": len(ids), "results": results, "errors": errors,
            "status": "partial" if counts["failed"] else "completed"}


# ---------------------------------------------------------------------------
# Push all critical and security findings across every repository
# ---------------------------------------------------------------------------
_PUSH_WHERE = ("f.status='open' AND (f.severity='critical' OR f.category='security') "
               "AND (f.issue_url IS NULL OR f.issue_url='')")
_SEV_ORDER = "CASE f.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END"


def push_preview() -> dict[str, Any]:
    """What "Push all" would file: open critical or security findings without an issue, per repository."""
    rows = db.query(
        f"SELECT f.id, f.repo_id, f.severity, f.category, f.verified, r.full_name, r.archived, r.has_issues, r.can_push "
        f"FROM findings f JOIN repos r ON r.id=f.repo_id WHERE {_PUSH_WHERE} ORDER BY {_SEV_ORDER}, f.id")
    ok = [r for r in rows if not r["archived"] and r["has_issues"] and r["can_push"]]
    blocked = [r for r in rows if r not in ok]
    by_repo: dict[int, dict[str, Any]] = {}
    for r in ok:
        e = by_repo.setdefault(r["repo_id"], {"repo_id": r["repo_id"], "full_name": r["full_name"], "count": 0,
                                              "unverified": 0, "critical": 0, "security": 0})
        e["count"] += 1
        e["unverified"] += 0 if r["verified"] else 1
        e["critical"] += r["severity"] == "critical"
        e["security"] += r["category"] == "security"
    return {
        "total": len(ok), "verified": sum(1 for r in ok if r["verified"]),
        "unverified": sum(1 for r in ok if not r["verified"]),
        "by_severity": {s: sum(1 for r in ok if r["severity"] == s) for s in ("critical", "high", "medium", "low")},
        "security": sum(1 for r in ok if r["category"] == "security"),
        "repos": sorted(by_repo.values(), key=lambda e: -e["count"]),
        "blocked": len(blocked),
        "blocked_repos": sorted({r["full_name"] for r in blocked}),
    }


async def push_all(*, allow_unverified: bool = False, job=None) -> dict[str, Any]:
    """File issues for every open critical or security finding without one, repository by repository.
    Each finding goes through the same checks as a manual issue (create_bulk → create_for_finding)."""
    rows = db.query(f"SELECT f.id, f.repo_id, f.verified FROM findings f JOIN repos r ON r.id=f.repo_id "
                    f"WHERE {_PUSH_WHERE} AND r.archived=0 AND r.has_issues=1 AND r.can_push=1 "
                    f"ORDER BY {_SEV_ORDER}, f.id")
    if not allow_unverified:
        rows = [r for r in rows if r["verified"]]
    groups: dict[int, list[int]] = {}
    for r in rows:
        groups.setdefault(r["repo_id"], []).append(r["id"])
    total = sum(len(v) for v in groups.values())
    agg: dict[str, Any] = {"created": 0, "duplicate": 0, "skipped": 0, "failed": 0, "selected": total,
                           "repos": [], "errors": []}
    if job:
        job.update(total=max(total, 1), done=0, message=f"{total} findings in {len(groups)} repositories")
    done = 0
    for repo_id, ids in groups.items():
        name = db.scalar("SELECT full_name FROM repos WHERE id=?", (repo_id,))
        for i in range(0, len(ids), BULK_LIMIT):
            chunk = ids[i:i + BULK_LIMIT]
            if job:
                job.update(message=f"{name}: filing {len(chunk)} issue(s) · {agg['created']} created so far")
            try:
                res = await create_bulk(repo_id, chunk, allow_unverified=allow_unverified)
            except (IssueError, GitHubError) as e:
                res = {"created": 0, "duplicate": 0, "skipped": 0, "failed": len(chunk), "errors": [str(e)]}
            for k in ("created", "duplicate", "skipped", "failed"):
                agg[k] += res.get(k, 0)
            agg["errors"] += [f"{name}: {x}" for x in res.get("errors", [])]
            agg["repos"].append({"full_name": name, **{k: res.get(k, 0) for k in ("created", "duplicate", "skipped", "failed")}})
            done += len(chunk)
            if job:
                job.update(done=done)
    if total:
        notify(title=f"Pushed critical & security findings: {agg['created']} issue(s) created",
               event_type="ai_issue_created" if agg["created"] else "issue_failed",
               priority="high" if agg["failed"] else "medium",
               description=f"{agg['created']} created, {agg['duplicate']} linked to existing, {agg['skipped']} skipped, "
                           f"{agg['failed']} failed across {len(groups)} repositories.",
               link="/issues?view=ai")
    audit.record("issue.push_all", detail=f"{total} findings in {len(groups)} repositories: {agg['created']} created, "
                                          f"{agg['duplicate']} linked, {agg['skipped']} skipped, {agg['failed']} failed",
                 status="partial" if agg["failed"] else "ok")
    agg["status"] = "partial" if agg["failed"] else "completed"
    return agg
