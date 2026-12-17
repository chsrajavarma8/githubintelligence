"""Synchronises GitHub data into the local database and raises change notifications.

Everything shown on dashboards comes from here: nothing is estimated or generated.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .. import db
from .github_client import GitHubError, github
from .jobs import Job
from .notifications import notify
from . import ci, security_alerts, settings_store

log = logging.getLogger("ghi.sync")

PRIORITY_LABELS = [
    ("critical", re.compile(r"critical|blocker|p0|severity[:/ -]?(critical|1)|urgent|security", re.I)),
    ("high", re.compile(r"\bhigh\b|p1|priority[:/ -]?high|severity[:/ -]?(high|2)|important", re.I)),
    ("low", re.compile(r"\blow\b|p3|priority[:/ -]?low|nice.to.have|minor|good first issue", re.I)),
]


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def me() -> str | None:
    return db.scalar("SELECT login FROM account WHERE id=1")


def label_priority(labels: list[str]) -> str:
    for prio, rx in PRIORITY_LABELS:
        if any(rx.search(l) for l in labels):
            return prio
    if any(re.search(r"\bbug\b", l, re.I) for l in labels):
        return "high"
    return "medium"


# ---------------------------------------------------------------------------
# Account & contributions
# ---------------------------------------------------------------------------
async def sync_account() -> dict[str, Any]:
    u = await github.get("/user")
    login = u["login"]
    row = {
        "id": 1, "login": login, "name": u.get("name"), "avatar_url": u.get("avatar_url"),
        "html_url": u.get("html_url"), "bio": u.get("bio"),
        "public_repos": u.get("public_repos", 0),
        "private_repos": u.get("total_private_repos", u.get("owned_private_repos", 0)) or 0,
        "followers": u.get("followers", 0), "following": u.get("following", 0),
        "created_at": u.get("created_at"), "token_scopes": json.dumps(github.scopes),
        "synced_at": db.now_iso(),
    }
    db.upsert("account", row)

    stats: dict[str, Any] = {}
    for key, q in (
        ("prs_authored", f"is:pr author:{login}"),
        ("prs_merged", f"is:pr author:{login} is:merged"),
        ("prs_open", f"is:pr author:{login} is:open"),
        ("issues_authored", f"is:issue author:{login}"),
    ):
        try:
            stats[key] = await github.search_count(q)
        except GitHubError as e:
            log.warning("Search count %s failed: %s", key, e)
            stats[key] = None
    db.execute("UPDATE account SET stats=? WHERE id=1", (json.dumps(stats),))
    return row


CONTRIB_QUERY = """
query($from: DateTime!, $to: DateTime!) {
  viewer {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions totalIssueContributions totalPullRequestContributions
      totalPullRequestReviewContributions restrictedContributionsCount
      contributionCalendar { totalContributions weeks { contributionDays { date contributionCount } } }
    }
  }
}"""


async def sync_contributions(full: bool = False) -> None:
    data = await github.graphql("query { viewer { contributionsCollection { contributionYears } } }")
    years = data["viewer"]["contributionsCollection"]["contributionYears"] or []
    synced = {r["year"] for r in db.query("SELECT year FROM contribution_years")}
    current = datetime.now(timezone.utc).year
    for year in sorted(years):
        # Past years never change once synced; always refresh this year and last year (late private contribs).
        if not full and year in synced and year < current - 1:
            continue
        frm = f"{year}-01-01T00:00:00Z"
        to = f"{year}-12-31T23:59:59Z"
        c = (await github.graphql(CONTRIB_QUERY, {"from": frm, "to": to}))["viewer"]["contributionsCollection"]
        days = [(d["date"], d["contributionCount"]) for w in c["contributionCalendar"]["weeks"]
                for d in w["contributionDays"] if d["date"].startswith(str(year))]
        db.executemany("INSERT INTO contributions(date, count) VALUES (?,?) "
                       "ON CONFLICT(date) DO UPDATE SET count=excluded.count", days)
        db.upsert("contribution_years", {
            "year": year, "total": c["contributionCalendar"]["totalContributions"],
            "commits": c["totalCommitContributions"], "issues": c["totalIssueContributions"],
            "prs": c["totalPullRequestContributions"], "reviews": c["totalPullRequestReviewContributions"],
            "restricted": c["restrictedContributionsCount"], "synced_at": db.now_iso(),
        }, key="year")


# ---------------------------------------------------------------------------
# Repositories
# ---------------------------------------------------------------------------
REPO_DETAIL_FRAGMENT = """
  refs(refPrefix: "refs/heads/") { totalCount }
  languages(first: 8, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name } } }
  defaultBranchRef { name target { ... on Commit { oid committedDate history { totalCount } } } }
"""


async def _repo_details(repos: list[dict]) -> dict[str, dict]:
    """Fetch branch count, languages, head commit and commit count with batched GraphQL aliases."""
    out: dict[str, dict] = {}
    for i in range(0, len(repos), 20):
        batch = repos[i:i + 20]
        parts = [
            f'r{j}: repository(owner: {json.dumps(r["owner"]["login"])}, name: {json.dumps(r["name"])}) '
            f'{{ nameWithOwner {REPO_DETAIL_FRAGMENT} }}'
            for j, r in enumerate(batch)
        ]
        try:
            data = await github.graphql("query {" + "\n".join(parts) + "}")
        except GitHubError as e:
            log.warning("GraphQL repo detail batch failed: %s", e)
            continue
        for node in data.values():
            if node:
                out[node["nameWithOwner"].lower()] = node
    return out


def _repo_row(r: dict, d: dict, login: str | None) -> dict:
    head = ((d.get("defaultBranchRef") or {}).get("target")) or {}
    langs = {e["node"]["name"]: e["size"] for e in (d.get("languages") or {}).get("edges", [])}
    perms = r.get("permissions") or {}
    return {
        "id": r["id"], "full_name": r["full_name"], "owner": r["owner"]["login"], "name": r["name"],
        "description": r.get("description"), "html_url": r["html_url"],
        "private": int(r["private"]), "fork": int(r["fork"]), "archived": int(r.get("archived", False)),
        "is_owner": int(r["owner"]["login"].lower() == (login or "").lower()),
        "can_push": int(bool(perms.get("push") or perms.get("admin"))),
        "has_issues": int(r.get("has_issues", True)),
        "language": r.get("language"), "languages": json.dumps(langs), "topics": json.dumps(r.get("topics", [])),
        "stars": r.get("stargazers_count", 0), "forks": r.get("forks_count", 0),
        "watchers": r.get("subscribers_count", r.get("watchers_count", 0)),
        "open_issues": r.get("open_issues_count", 0), "size_kb": r.get("size", 0),
        "default_branch": r.get("default_branch"),
        "branch_count": (d.get("refs") or {}).get("totalCount"),
        "commit_count": (head.get("history") or {}).get("totalCount"),
        "head_sha": head.get("oid"), "last_commit_at": head.get("committedDate"),
        "created_at": r.get("created_at"), "updated_at": r.get("updated_at"), "pushed_at": r.get("pushed_at"),
        "license": (r.get("license") or {}).get("spdx_id"), "homepage": r.get("homepage"),
        "synced_at": db.now_iso(),
    }


async def sync_repos(job: Job | None = None) -> list[dict]:
    gh_cfg = settings_store.get("github")
    login = me()
    raw = await github.get_all("/user/repos", affiliation=",".join(gh_cfg["affiliation"]), sort="updated",
                               visibility="all")
    details = await _repo_details(raw)
    seen: list[int] = []
    for r in raw:
        db.upsert("repos", _repo_row(r, details.get(r["full_name"].lower(), {}), login))
        seen.append(r["id"])
    # Repositories that are no longer accessible are removed together with their local data.
    if seen:
        db.execute(f"DELETE FROM repos WHERE id NOT IN ({','.join('?' * len(seen))})", seen)
    if job:
        job.update(message=f"Synced {len(seen)} repositories")
    return raw


def monitored_repos(include_archived: bool = True) -> list[dict]:
    mon = settings_store.get("monitoring")
    gh_cfg = settings_store.get("github")
    rows = db.query("SELECT * FROM repos ORDER BY pushed_at DESC")
    sel = {s.lower() for s in mon["selected_repos"]}
    exc = {s.lower() for s in mon["excluded_repos"]}
    out = []
    for r in rows:
        name = r["full_name"].lower()
        if sel and name not in sel:
            continue
        if name in exc:
            continue
        if r["fork"] and not gh_cfg["include_forks"]:
            continue
        if r["archived"] and not (include_archived and gh_cfg["include_archived"]):
            continue
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# Issues
# ---------------------------------------------------------------------------
def store_issue(repo: dict, it: dict) -> None:
    """Save one GitHub issue (REST API shape) into the local issues table."""
    labels = [l["name"] if isinstance(l, dict) else str(l) for l in it.get("labels", [])]
    db.upsert("issues", {
        "id": it["id"], "repo_id": repo["id"], "repo_full_name": repo["full_name"], "number": it["number"],
        "title": it["title"], "body": (it.get("body") or "")[:20000], "html_url": it["html_url"],
        "state": it.get("state", "open"), "author": (it.get("user") or {}).get("login"),
        "assignees": json.dumps([a["login"] for a in it.get("assignees", []) or []]),
        "labels": json.dumps(labels), "comments": it.get("comments", 0),
        "created_at": it.get("created_at") or db.now_iso(), "updated_at": it.get("updated_at") or db.now_iso(),
        "closed_at": it.get("closed_at"), "priority": label_priority(labels),
    })


async def sync_issues(repo: dict) -> int:
    if not repo["has_issues"]:
        return 0
    since = repo.get("issues_synced_at")
    initial = since is None
    started = db.now_iso()
    params: dict[str, Any] = {"state": "all", "sort": "updated", "direction": "desc"}
    if since:
        params["since"] = since
    login = (me() or "").lower()
    count = 0
    async for it in github.paginate(f"/repos/{repo['full_name']}/issues", max_pages=10, **params):
        if "pull_request" in it:
            continue
        labels = [l["name"] for l in it.get("labels", [])]
        existed = db.scalar("SELECT 1 FROM issues WHERE id=?", (it["id"],))
        store_issue(repo, it)
        count += 1
        author = ((it.get("user") or {}).get("login") or "").lower()
        if not initial and not existed and author != login and it["state"] == "open":
            notify(title=f"New issue #{it['number']}: {it['title']}", event_type="new_issue",
                   link=f"/issues?focus={it['id']}", repo_id=repo["id"],
                   description=f"Opened by {author or 'unknown'}", repo=repo["full_name"],
                   priority="high" if label_priority(labels) in ("critical", "high") else "medium",
                   url=it["html_url"], dedupe_key=f"issue-new:{it['id']}")
    db.execute("UPDATE repos SET issues_synced_at=? WHERE id=?", (started, repo["id"]))
    return count


# ---------------------------------------------------------------------------
# Pull requests
# ---------------------------------------------------------------------------
THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100) {
        nodes { isResolved isOutdated path line
          comments(first: 50) { nodes { databaseId author { login } body createdAt url } } }
      }
    }
  }
}"""


def _pr_row(p: dict, repo_id: int | None, repo_full: str, login: str, external: bool) -> dict:
    merged = bool(p.get("merged_at"))
    return {
        "id": p["id"], "repo_id": repo_id, "repo_full_name": repo_full, "number": p["number"],
        "title": p["title"], "body": (p.get("body") or "")[:20000], "html_url": p["html_url"],
        "author": (p.get("user") or {}).get("login"), "state": "merged" if merged else p["state"],
        "draft": int(bool(p.get("draft"))), "merged": int(merged), "merged_at": p.get("merged_at"),
        "created_at": p["created_at"], "updated_at": p["updated_at"], "closed_at": p.get("closed_at"),
        "head_ref": (p.get("head") or {}).get("ref"), "base_ref": (p.get("base") or {}).get("ref"),
        "head_sha": (p.get("head") or {}).get("sha"),
        "requested_reviewers": json.dumps([r["login"] for r in p.get("requested_reviewers", [])] +
                                          [f"team:{t['slug']}" for t in p.get("requested_teams", [])]),
        "assignees": json.dumps([a["login"] for a in p.get("assignees", [])]),
        "labels": json.dumps([l["name"] for l in p.get("labels", [])]),
        "is_mine": int(((p.get("user") or {}).get("login") or "").lower() == login),
        "external": int(external),
    }


def _review_status(reviews: list[dict], requested: list[str]) -> str:
    latest: dict[str, str] = {}
    for r in sorted(reviews, key=lambda r: r.get("submitted_at") or ""):
        user = (r.get("user") or {}).get("login")
        state = r.get("state")
        if not user or state in ("PENDING",):
            continue
        if state == "COMMENTED" and user in latest:
            continue
        latest[user] = state
    states = set(latest.values())
    if "CHANGES_REQUESTED" in states:
        return "changes_requested"
    if "APPROVED" in states and not requested:
        return "approved"
    if requested or not latest:
        return "review_pending"
    if "APPROVED" in states:
        return "approved"
    return "commented"


async def sync_pr_detail(pr: dict, owner: str, name: str, initial: bool) -> None:
    login = (me() or "").lower()
    full = f"{owner}/{name}"
    prev = db.loads(db.scalar("SELECT detail FROM pulls WHERE id=?", (pr["id"],)), None)
    p, reviews, comments = await asyncio.gather(
        github.get(f"/repos/{full}/pulls/{pr['number']}"),
        github.get_all(f"/repos/{full}/pulls/{pr['number']}/reviews", max_pages=5),
        github.get_all(f"/repos/{full}/issues/{pr['number']}/comments", max_pages=5),
    )
    try:
        tdata = await github.graphql(THREADS_QUERY, {"owner": owner, "name": name, "number": pr["number"]})
        threads_raw = (((tdata.get("repository") or {}).get("pullRequest") or {}).get("reviewThreads") or {}).get(
            "nodes", [])
    except GitHubError:
        threads_raw = []

    requested = [r["login"] for r in p.get("requested_reviewers", [])]
    threads = []
    for t in threads_raw:
        cs = [{"id": c.get("databaseId"), "author": (c.get("author") or {}).get("login"), "body": c["body"][:4000],
               "created_at": c["createdAt"], "url": c["url"]} for c in t["comments"]["nodes"]]
        last = cs[-1]["author"] if cs else None
        threads.append({"resolved": t["isResolved"], "outdated": t["isOutdated"], "path": t["path"],
                        "line": t["line"], "comments": cs,
                        "unanswered": bool(cs) and not t["isResolved"] and (last or "").lower() != login})
    conv = [{"id": c["id"], "author": (c.get("user") or {}).get("login"), "body": (c.get("body") or "")[:4000],
             "created_at": c["created_at"], "url": c["html_url"],
             "bot": (c.get("user") or {}).get("type") == "Bot"} for c in comments]
    # Conversation comments from others after my last comment are unanswered.
    last_mine = max((i for i, c in enumerate(conv) if (c["author"] or "").lower() == login), default=-1)
    for i, c in enumerate(conv):
        c["unanswered"] = i > last_mine and (c["author"] or "").lower() != login and not c["bot"]
    revs = [{"id": r["id"], "author": (r.get("user") or {}).get("login"), "state": r["state"],
             "body": (r.get("body") or "")[:4000], "submitted_at": r.get("submitted_at"), "url": r.get("html_url")}
            for r in reviews]
    unanswered = sum(1 for c in conv if c["unanswered"]) + sum(1 for t in threads if t["unanswered"])
    detail = {"reviews": revs, "comments": conv, "threads": threads, "unanswered": unanswered,
              "requested_reviewers": requested,
              "requested_teams": [t["slug"] for t in p.get("requested_teams", [])]}
    mergeable = p.get("mergeable")
    review_status = _review_status(reviews, requested)
    db.execute(
        "UPDATE pulls SET mergeable=?, mergeable_state=?, review_status=?, comments=?, review_comments=?, "
        "changed_files=?, additions=?, deletions=?, detail=?, detail_synced_at=? WHERE id=?",
        (None if mergeable is None else int(mergeable), p.get("mergeable_state"), review_status,
         p.get("comments", 0), p.get("review_comments", 0), p.get("changed_files"), p.get("additions"),
         p.get("deletions"), json.dumps(detail), db.now_iso(), pr["id"]),
    )

    # ----- notifications ---------------------------------------------------
    is_mine = ((p.get("user") or {}).get("login") or "").lower() == login
    relevant = is_mine or (pr.get("repo_owner_is_me"))
    ref = f"{full}#{pr['number']}"
    url = p["html_url"]
    if login in [r.lower() for r in requested] and p["state"] == "open":
        notify(link=f"/pulls/{p['id']}", title=f"Review requested on {ref}", event_type="pr_review_request", repo=full, priority="high",
               description=p["title"], url=url, dedupe_key=f"rr:{p['id']}:{p['head']['sha']}")
    if p["state"] == "open" and (mergeable is False or p.get("mergeable_state") == "dirty") and relevant:
        notify(link=f"/pulls/{p['id']}", title=f"Merge conflict in {ref}", event_type="pr_conflict", repo=full, priority="high",
               description=p["title"], url=url, dedupe_key=f"conflict:{p['id']}:{p['head']['sha']}")
    if initial or prev is None or not relevant:
        return
    if p.get("merged_at") and is_mine:
        notify(link=f"/pulls/{p['id']}", title=f"PR merged: {ref}", event_type="pr_merged", repo=full, priority="medium",
               description=p["title"], url=url, dedupe_key=f"merged:{p['id']}")
    prev_reviews = {r["id"] for r in prev.get("reviews", [])}
    for r in revs:
        if r["id"] in prev_reviews or (r["author"] or "").lower() == login:
            continue
        etype, prio, verb = {
            "APPROVED": ("pr_approved", "medium", "approved"),
            "CHANGES_REQUESTED": ("pr_changes_requested", "high", "requested changes on"),
        }.get(r["state"], ("pr_review", "medium", "reviewed"))
        notify(link=f"/pulls/{p['id']}", title=f"{r['author']} {verb} {ref}", event_type=etype, repo=full, priority=prio,
               description=(r["body"] or p["title"])[:300], url=r["url"] or url, dedupe_key=f"review:{r['id']}")
    prev_comments = {c["id"] for c in prev.get("comments", [])} | {
        c["id"] for t in prev.get("threads", []) for c in t["comments"]}
    new_comments = [c for c in conv if c["id"] not in prev_comments] + [
        c for t in threads for c in t["comments"] if c["id"] not in prev_comments]
    for c in new_comments:
        if (c["author"] or "").lower() == login:
            continue
        notify(link=f"/pulls/{p['id']}", title=f"{c['author']} commented on {ref}", event_type="pr_comment", repo=full, priority="medium",
               description=c["body"][:300], url=c["url"], dedupe_key=f"comment:{c['id']}")


async def sync_pulls(repo: dict) -> int:
    since = _parse(repo.get("pulls_synced_at"))
    initial = since is None
    started = db.now_iso()
    login = (me() or "").lower()
    touched: list[dict] = []
    async for p in github.paginate(f"/repos/{repo['full_name']}/pulls", max_pages=10, state="all",
                                   sort="updated", direction="desc"):
        if since and _parse(p["updated_at"]) < since - timedelta(minutes=5):
            break
        db.upsert("pulls", _pr_row(p, repo["id"], repo["full_name"], login, external=False))
        touched.append(p)
    # Detail (reviews, comments, mergeability) for open PRs and recently changed ones.
    open_ids = {r["id"] for r in db.query("SELECT id FROM pulls WHERE repo_id=? AND state='open'", (repo["id"],))}
    targets = {p["id"]: p for p in touched if p["state"] == "open" or not initial}
    for row in db.query("SELECT id, number FROM pulls WHERE repo_id=? AND state='open' AND detail IS NULL",
                        (repo["id"],)):
        targets.setdefault(row["id"], row)
    for p in list(targets.values())[:40]:
        try:
            await sync_pr_detail({"id": p["id"], "number": p["number"], "repo_owner_is_me": bool(repo["is_owner"])},
                                 repo["owner"], repo["name"], initial=initial and p["id"] in open_ids)
        except GitHubError as e:
            log.warning("PR detail %s#%s failed: %s", repo["full_name"], p["number"], e)
    db.execute("UPDATE repos SET pulls_synced_at=? WHERE id=?", (started, repo["id"]))
    return len(touched)


async def sync_external_prs() -> int:
    """PRs I authored in repositories that are not in my synced repository list (open-source contributions)."""
    login = me()
    if not login or not settings_store.get("github")["track_external_prs"]:
        return 0
    since = (datetime.now(timezone.utc) - timedelta(days=120)).date().isoformat()
    items = await github.get_all("/search/issues", max_pages=3, q=f"is:pr author:{login} updated:>={since}")
    known = {r["full_name"].lower() for r in db.query("SELECT full_name FROM repos")}
    initial = not db.scalar("SELECT 1 FROM pulls WHERE external=1 LIMIT 1")
    n = 0
    for it in items:
        m = re.search(r"/repos/([^/]+)/([^/]+)$", it.get("repository_url", ""))
        if not m:
            continue
        owner, name = m.group(1), m.group(2)
        full = f"{owner}/{name}"
        if full.lower() in known:
            continue
        try:
            p = await github.get(f"/repos/{full}/pulls/{it['number']}")
        except GitHubError as e:
            log.warning("External PR %s#%s failed: %s", full, it["number"], e)
            continue
        existed = db.one("SELECT updated_at FROM pulls WHERE id=?", (p["id"],))
        db.upsert("pulls", _pr_row(p, None, full, login.lower(), external=True))
        if not existed or existed["updated_at"] != p["updated_at"] or p["state"] == "open":
            try:
                await sync_pr_detail({"id": p["id"], "number": p["number"], "repo_owner_is_me": False},
                                     owner, name, initial=initial)
            except GitHubError as e:
                log.warning("External PR detail failed: %s", e)
        n += 1
    return n


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
async def full_sync(job: Job | None = None, *, activity_only: bool = False) -> dict[str, Any]:
    """Sync profile, repositories, issues and pull requests. Per-repo failures do not abort the run."""
    errors: list[str] = []
    if job:
        job.update(message="Fetching account", progress=0.02)
    await sync_account()
    if not activity_only:
        try:
            if job:
                job.update(message="Fetching contribution calendar", progress=0.05)
            await sync_contributions()
        except GitHubError as e:
            errors.append(f"contributions: {e.message}")
        if job:
            job.update(message="Fetching repositories", progress=0.1)
        await sync_repos(job)
    repos = monitored_repos()
    if job:
        job.update(total=len(repos) + 1, done=0)
    for i, repo in enumerate(repos):
        if job:
            job.update(message=f"Issues & PRs: {repo['full_name']}", done=i)
        try:
            await sync_issues(repo)
        except GitHubError as e:
            errors.append(f"{repo['full_name']} issues: {e.message}")
        try:
            await sync_pulls(repo)
        except GitHubError as e:
            errors.append(f"{repo['full_name']} pulls: {e.message}")
        try:
            await ci.sync_runs(repo)
        except GitHubError as e:
            errors.append(f"{repo['full_name']} actions: {e.message}")
        if not activity_only:
            try:
                await security_alerts.sync_alerts(repo)
            except GitHubError as e:
                errors.append(f"{repo['full_name']} security alerts: {e.message}")
    try:
        if job:
            job.update(message="Fetching contributions to other repositories", done=len(repos))
        await sync_external_prs()
    except GitHubError as e:
        errors.append(f"external PRs: {e.message}")
    db.upsert("settings", {"key": "_last_sync", "value": json.dumps(
        {"at": db.now_iso(), "errors": errors[:50], "activity_only": activity_only})}, key="key")
    return {"repos": len(repos), "errors": errors}


async def refresh_repo_meta(full_name: str) -> dict:
    """Refresh one repository's metadata (head commit, branches, languages)."""
    raw = await github.get(f"/repos/{full_name}")
    details = await _repo_details([raw])
    db.upsert("repos", _repo_row(raw, details.get(raw["full_name"].lower(), {}), me()))
    return db.one("SELECT * FROM repos WHERE id=?", (raw["id"],))


async def sync_one_repo(full_name: str) -> None:
    """Targeted refresh used by webhooks and repository pages."""
    repo = await refresh_repo_meta(full_name)
    await sync_issues(repo)
    await sync_pulls(repo)
    await ci.sync_runs(repo)
    await security_alerts.sync_alerts(repo)
