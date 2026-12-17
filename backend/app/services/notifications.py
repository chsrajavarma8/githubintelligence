"""Notification center storage.

* `dedupe_key` guarantees an event is only announced once.
* `link` is an in-app route (e.g. the repository finding) so clicking a notification opens the right page.
* Which events are recorded is controlled by Settings → Notifications.
"""
from __future__ import annotations

from typing import Any

from .. import db

EVENT_TYPES = {
    "new_issue": "New issue",
    "ai_problem": "AI-detected problem",
    "security": "Security problem",
    "ai_issue_created": "Issue created",
    "issue_failed": "Issue creation failed",
    "finding_resolved": "Findings resolved",
    "analysis_completed": "Analysis completed",
    "analysis_failed": "Analysis failed",
    "health_change": "Health change",
    "health_drop": "Health deterioration",
    "dependency": "Dependency alert",
    "pr_comment": "New PR comment",
    "pr_review_request": "Review requested",
    "pr_review": "PR reviewed",
    "pr_changes_requested": "Changes requested",
    "pr_approved": "PR approved",
    "pr_merged": "PR merged",
    "pr_conflict": "Merge conflict",
    "ci_failed": "CI failed",
    "system": "System",
}
PRIORITIES = ("critical", "high", "medium", "low")
SEV_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}

# event type -> Settings → Notifications toggle
_TOGGLES = {
    "analysis_completed": "analysis_completed", "analysis_failed": "analysis_failed",
    "ai_issue_created": "issue_created", "issue_failed": "issue_failed", "finding_resolved": "finding_resolved",
    "health_change": "health_change", "health_drop": "health_change", "new_issue": "new_issues",
    "dependency": "dependency_alerts", "pr_comment": "pr_activity", "pr_review_request": "pr_activity",
    "pr_review": "pr_activity", "pr_changes_requested": "pr_activity", "pr_approved": "pr_activity",
    "pr_merged": "pr_activity", "pr_conflict": "pr_activity", "ci_failed": "ci_failures",
}


def _enabled(event_type: str, priority: str) -> bool:
    from . import settings_store

    cfg = settings_store.get("notifications")
    if event_type in ("ai_problem", "security"):
        return SEV_RANK.get(priority, 0) >= SEV_RANK[cfg["min_finding_severity"]]
    key = _TOGGLES.get(event_type)
    return bool(cfg.get(key, True)) if key else True


def notify(*, title: str, event_type: str, description: str = "", repo: str | None = None,
           priority: str = "medium", url: str | None = None, dedupe_key: str | None = None,
           repo_id: int | None = None, finding_id: int | None = None, finding_title: str | None = None,
           issue_url: str | None = None, link: str | None = None) -> bool:
    """Create a notification. Returns False if disabled in settings or already announced (same dedupe key)."""
    if priority not in PRIORITIES:
        priority = "medium"
    if not _enabled(event_type, priority):
        return False
    if repo and repo_id is None:
        repo_id = db.scalar("SELECT id FROM repos WHERE full_name=?", (repo,))
    if link is None and repo_id:
        link = f"/projects/{repo_id}" + (f"?tab=findings&finding={finding_id}" if finding_id else "")
    cur = db.execute(
        "INSERT OR IGNORE INTO notifications (title, description, repo_full_name, event_type, priority, url, "
        "dedupe_key, read, created_at, repo_id, finding_id, finding_title, issue_url, link) "
        "VALUES (?,?,?,?,?,?,?,0,?,?,?,?,?,?)",
        (title[:300], description[:2000], repo, event_type, priority, url, dedupe_key, db.now_iso(), repo_id,
         finding_id, finding_title, issue_url, link),
    )
    if cur.rowcount > 0:
        _desktop(title, description, repo, priority)
    return cur.rowcount > 0


def _desktop(title: str, description: str, repo: str | None, priority: str) -> None:
    from . import desktop, settings_store

    cfg = settings_store.get("notifications")
    if cfg["desktop_enabled"] and SEV_RANK.get(priority, 0) >= SEV_RANK[cfg["desktop_min_priority"]]:
        desktop.send(title, " · ".join(x for x in (repo, description) if x))


def list_notifications(*, unread: bool | None = None, event_type: str | None = None, priority: str | None = None,
                       repo: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    where, params = ["1=1"], []
    if unread is not None:
        where.append("n.read=?")
        params.append(0 if unread else 1)
    for col, v in (("n.event_type", event_type), ("n.priority", priority), ("n.repo_full_name", repo)):
        if v:
            where.append(f"{col}=?")
            params.append(v)
    w = " AND ".join(where)
    total = db.scalar(f"SELECT COUNT(*) FROM notifications n WHERE {w}", params)
    # Older notifications have no stored link: derive one from the repository.
    items = db.query(
        f"SELECT n.*, COALESCE(n.link, CASE WHEN r.id IS NOT NULL THEN '/projects/' || r.id END) AS link "
        f"FROM notifications n LEFT JOIN repos r ON r.full_name = n.repo_full_name WHERE {w} "
        f"ORDER BY n.id DESC LIMIT ? OFFSET ?", (*params, limit, offset))
    unread_count = db.scalar("SELECT COUNT(*) FROM notifications WHERE read=0")
    return {"items": items, "total": total, "unread": unread_count}


def mark_read(ids: list[int] | None, read: bool = True) -> None:
    if ids is None:
        db.execute("UPDATE notifications SET read=?", (int(read),))
    elif ids:
        db.execute(f"UPDATE notifications SET read=? WHERE id IN ({','.join('?' * len(ids))})", (int(read), *ids))
