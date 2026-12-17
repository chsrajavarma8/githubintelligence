"""Repository and branch hygiene. Read-only: it lists what could be cleaned up and the command to do it yourself.

* Inactive repositories: not archived, no push for N days.
* Repositories missing basics: no description, no licence, empty.
* Branches: merged-but-not-deleted (a merged PR came from it) and stale (no commit for N days).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from .. import db
from .github_client import github

SAFE_NAME = re.compile(r"[A-Za-z0-9._/-]+")

BRANCHES_QUERY = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef { name }
    refs(refPrefix: "refs/heads/", first: 100, after: $cursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        target { ... on Commit { committedDate author { name user { login } } } }
        merged: associatedPullRequests(states: MERGED, first: 1) { nodes { number url mergedAt } }
        open: associatedPullRequests(states: OPEN, first: 1) { totalCount }
        branchProtectionRule { id }
      }
    }
  }
}"""


def _days(ts: str | None) -> int | None:
    if not ts:
        return None
    return (datetime.now(timezone.utc) - datetime.fromisoformat(ts.replace("Z", "+00:00"))).days


def repo_overview(inactive_days: int = 365) -> dict[str, Any]:
    rows = db.query("SELECT id, full_name, html_url, private, fork, archived, is_owner, pushed_at, description, "
                    "license, size_kb, stars, open_issues, branch_count FROM repos ORDER BY pushed_at ASC")
    inactive, no_desc, no_license, empty = [], [], [], []
    for r in rows:
        if r["archived"]:
            continue
        d = _days(r["pushed_at"])
        r["days_since_push"] = d
        if d is not None and d >= inactive_days:
            inactive.append(r)
        if not (r["description"] or "").strip():
            no_desc.append(r)
        if not r["license"] and not r["private"] and not r["fork"]:
            no_license.append(r)
        if not r["size_kb"]:
            empty.append(r)
    return {"inactive_days": inactive_days, "inactive": inactive, "no_description": no_desc,
            "no_license": no_license, "empty": empty,
            "many_branches": [r for r in rows if (r["branch_count"] or 0) >= 15 and not r["archived"]]}


async def branches(repo_id: int, stale_days: int = 90) -> dict[str, Any]:
    repo = db.one("SELECT id, full_name, owner, name, default_branch, html_url FROM repos WHERE id=?", (repo_id,))
    if not repo:
        raise ValueError("Repository not found")
    out: list[dict] = []
    cursor, default = None, repo["default_branch"]
    for _ in range(5):  # up to 500 branches
        data = await github.graphql(BRANCHES_QUERY, {"owner": repo["owner"], "name": repo["name"], "cursor": cursor})
        r = data.get("repository") or {}
        default = ((r.get("defaultBranchRef") or {}).get("name")) or default
        refs = r.get("refs") or {}
        for n in refs.get("nodes") or []:
            t = n.get("target") or {}
            merged = ((n.get("merged") or {}).get("nodes") or [None])[0]
            age = _days(t.get("committedDate"))
            is_default = n["name"] == default
            open_prs = (n.get("open") or {}).get("totalCount", 0)
            reasons = []
            if not is_default and merged and not open_prs:
                reasons.append("merged")
            if not is_default and age is not None and age >= stale_days and not open_prs:
                reasons.append("stale")
            out.append({
                "name": n["name"], "default": is_default, "last_commit_at": t.get("committedDate"), "age_days": age,
                "author": ((t.get("author") or {}).get("user") or {}).get("login") or (t.get("author") or {}).get("name"),
                "merged_pr": merged, "open_prs": open_prs, "protected": bool(n.get("branchProtectionRule")),
                "reasons": reasons, # Only plain names get a copyable command: git allows $, ;, & and backticks, which a shell would run.
                "delete_command": f"git push origin --delete {n['name']}"
                if reasons and SAFE_NAME.fullmatch(n["name"]) else None,
                "url": f"{repo['html_url']}/tree/{n['name']}",
            })
        page = refs.get("pageInfo") or {}
        if not page.get("hasNextPage"):
            break
        cursor = page.get("endCursor")
    out.sort(key=lambda b: (not b["default"], not b["reasons"], -(b["age_days"] or 0)))
    return {"repo": repo, "default_branch": default, "stale_days": stale_days, "branches": out,
            "merged": sum("merged" in b["reasons"] for b in out), "stale": sum("stale" in b["reasons"] for b in out)}
