"""Aggregations for the Home dashboard. Every number is derived from synced GitHub data."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from .. import db

CATEGORIES = ["code_quality", "security", "documentation", "dependencies", "testing", "maintenance", "architecture",
              "activity", "performance", "production_readiness"]


def overview() -> dict[str, Any]:
    acc = db.decode(db.one("SELECT * FROM account WHERE id=1"), "stats", "token_scopes")
    if not acc:
        return {"account": None}
    repos = db.query("SELECT * FROM repos")
    owned = [r for r in repos if r["is_owner"]]
    years = db.query("SELECT * FROM contribution_years ORDER BY year")
    issue_counts = db.one("SELECT SUM(state='open') open, SUM(state='closed') closed, COUNT(*) total FROM issues") or {}
    pr_counts = db.one("SELECT COUNT(*) total, SUM(state='open') open, SUM(merged=1) merged FROM pulls "
                       "WHERE external=0") or {}
    stats = acc.get("stats") or {}
    last_sync = db.loads(db.scalar("SELECT value FROM settings WHERE key='_last_sync'"), None)
    return {
        "account": {k: acc[k] for k in ("login", "name", "avatar_url", "html_url", "bio", "followers", "following",
                                        "created_at", "synced_at")},
        "totals": {
            "repos_accessible": len(repos),
            "repos_owned": len(owned),
            "public": sum(1 for r in repos if not r["private"]),
            "private": sum(1 for r in repos if r["private"]),
            "forks_owned": sum(1 for r in owned if r["fork"]),
            "archived": sum(1 for r in repos if r["archived"]),
            "stars_received": sum(r["stars"] or 0 for r in owned),
            "forks_received": sum(r["forks"] or 0 for r in owned),
            "followers": acc["followers"], "following": acc["following"],
            "commit_contributions": sum(y["commits"] or 0 for y in years),
            "commits_default_branches": sum(r["commit_count"] or 0 for r in owned),
            "issues_open": issue_counts.get("open") or 0,
            "issues_closed": issue_counts.get("closed") or 0,
            "prs_in_my_repos": pr_counts.get("total") or 0,
            "prs_merged_in_my_repos": pr_counts.get("merged") or 0,
            "prs_authored": stats.get("prs_authored"),
            "prs_authored_merged": stats.get("prs_merged"),
            "prs_authored_open": stats.get("prs_open"),
            "issues_authored": stats.get("issues_authored"),
        },
        "last_sync": last_sync,
    }


def repo_overview() -> dict[str, Any]:
    repos = db.query("SELECT id, full_name, name, description, language, languages, stars, forks, open_issues, "
                     "pushed_at, created_at, updated_at, health_score, archived, fork, private, html_url, "
                     "analysis_status, commit_count FROM repos")
    langs: dict[str, int] = {}
    for r in repos:
        for k, v in (db.loads(r["languages"], {}) or {}).items():
            langs[k] = langs.get(k, 0) + v
    total_bytes = sum(langs.values()) or 1
    languages = [{"name": k, "bytes": v, "share": round(v / total_bytes, 4)}
                 for k, v in sorted(langs.items(), key=lambda kv: -kv[1])[:12]]
    primary: dict[str, int] = {}
    for r in repos:
        if r["language"]:
            primary[r["language"]] = primary.get(r["language"], 0) + 1

    def slim(r: dict) -> dict:
        return {k: r[k] for k in ("id", "full_name", "name", "language", "stars", "forks", "pushed_at", "created_at",
                                  "health_score", "html_url", "open_issues", "private")}

    active_ids = {row["repo_id"]: row["commits"] for row in db.query(
        "SELECT repo_id, json_extract(facts,'$.commits_last_90_days') commits FROM analyses WHERE id IN "
        "(SELECT MAX(id) FROM analyses WHERE status IN ('completed','partial') GROUP BY repo_id)")}
    live = [r for r in repos if not r["archived"]]
    attention_counts = {row["repo_id"]: row["n"] for row in db.query(
        "SELECT repo_id, COUNT(*) n FROM findings WHERE status='open' AND severity IN ('critical','high') "
        "GROUP BY repo_id")}
    needing = sorted(
        [r for r in live if attention_counts.get(r["id"]) or (r["health_score"] is not None and r["health_score"] < 50)],
        key=lambda r: (-(attention_counts.get(r["id"]) or 0), r["health_score"] or 0))
    return {
        "count": len(repos),
        "languages": languages,
        "primary_languages": sorted(({"name": k, "repos": v} for k, v in primary.items()), key=lambda x: -x["repos"]),
        "most_popular": [slim(r) for r in sorted(repos, key=lambda r: (-(r["stars"] or 0), -(r["forks"] or 0)))[:6]],
        "most_active": [
            {**slim(r), "commits_90d": active_ids.get(r["id"])}
            for r in sorted(live, key=lambda r: (-(active_ids.get(r["id"]) or 0), r["pushed_at"] or ""),
                            reverse=False)[:6]
        ] if active_ids else [slim(r) for r in sorted(live, key=lambda r: r["pushed_at"] or "", reverse=True)[:6]],
        "least_maintained": [slim(r) for r in sorted([r for r in live if not r["fork"]],
                                                     key=lambda r: r["pushed_at"] or "")[:6]],
        "needs_attention": [{**slim(r), "high_findings": attention_counts.get(r["id"], 0)} for r in needing[:6]],
        "recently_created": [slim(r) for r in sorted(repos, key=lambda r: r["created_at"] or "", reverse=True)[:6]],
        "recently_updated": [slim(r) for r in sorted(repos, key=lambda r: r["pushed_at"] or "", reverse=True)[:6]],
        "activity_source": "analysis" if active_ids else "pushed_at",
    }


def health_overview(repo_id: int | None = None) -> dict[str, Any]:
    """Average health across analysed repositories, or one repository's health when repo_id is given.
    Always includes `repos`: every analysed repository with its latest scores, for the selector and "View all"."""
    rows = db.query(
        "SELECT a.repo_id, a.scores, a.overall, a.production_readiness, a.finished_at, a.status, r.full_name, "
        "r.analysis_status, r.private FROM analyses a JOIN repos r ON r.id=a.repo_id WHERE a.id IN "
        "(SELECT MAX(id) FROM analyses WHERE status IN ('completed','partial') GROUP BY repo_id) "
        # Empty repositories (metadata-only runs) have no code to score, so they do not count toward health.
        "AND COALESCE(a.mode,'') != 'metadata' ORDER BY a.overall ASC")
    open_counts = {r["repo_id"]: r for r in db.query(
        "SELECT repo_id, SUM(severity='critical') critical, SUM(severity='high') high, SUM(severity='medium') medium, "
        "SUM(severity='low') low FROM findings WHERE status='open' GROUP BY repo_id")}
    repos = []
    for r in rows:
        sc = db.loads(r["scores"], {}) or {}
        oc = open_counts.get(r["repo_id"]) or {}
        repos.append({"id": r["repo_id"], "full_name": r["full_name"], "private": bool(r["private"]),
                      "overall": r["overall"], "production_readiness": r["production_readiness"],
                      "analyzed_at": r["finished_at"], "status": r["status"], "flagged": r["analysis_status"] == "failed",
                      "scores": {c: sc.get(c) for c in CATEGORIES},
                      "open_findings": {k: int(oc.get(k) or 0) for k in ("critical", "high", "medium", "low")}})
    total_repos = db.scalar("SELECT COUNT(*) FROM repos")
    base = {"analyzed": len(rows), "total": total_repos, "repos": repos}

    if repo_id is not None:
        one = next((x for x in repos if x["id"] == repo_id), None)
        if one is None:
            return {**base, "repo": None}
        history = db.query("SELECT substr(recorded_at,1,10) day, ROUND(MAX(overall),1) overall FROM health_history "
                           "WHERE repo_id=? GROUP BY day ORDER BY day DESC LIMIT 60", (repo_id,))
        return {**base, "repo": one, "overall": one["overall"], "categories": one["scores"],
                "history": list(reversed(history))}

    cats: dict[str, list[float]] = {c: [] for c in CATEGORIES}
    overall = [x["overall"] for x in repos if x["overall"] is not None]
    for x in repos:
        for c in CATEGORIES:
            if x["scores"].get(c) is not None:
                cats[c].append(x["scores"][c])
    history = db.query("SELECT substr(recorded_at,1,10) day, ROUND(AVG(overall),1) overall FROM health_history "
                       "GROUP BY day ORDER BY day DESC LIMIT 60")
    return {
        **base, "repo": None,
        "overall": round(sum(overall) / len(overall), 1) if overall else None,
        "categories": {c: (round(sum(v) / len(v), 1) if v else None) for c, v in cats.items()},
        "history": list(reversed(history)),
    }


def contributions(year: int | None) -> dict[str, Any]:
    years = [r["year"] for r in db.query("SELECT year FROM contribution_years ORDER BY year DESC")]
    if not years:
        return {"years": [], "days": []}
    year = year or years[0]
    days = db.query("SELECT date, count FROM contributions WHERE date LIKE ? ORDER BY date", (f"{year}-%",))
    yr = db.one("SELECT * FROM contribution_years WHERE year=?", (year,))
    all_days = {r["date"]: r["count"] for r in db.query("SELECT date, count FROM contributions ORDER BY date")}

    # Streaks are computed over the whole history.
    longest = cur = 0
    longest_range: tuple[str, str] | None = None
    start = None
    d0 = min(all_days) if all_days else None
    today = date.today()
    if d0:
        d = date.fromisoformat(d0)
        while d <= today:
            k = d.isoformat()
            if all_days.get(k, 0) > 0:
                cur += 1
                start = start or k
                if cur > longest:
                    longest, longest_range = cur, (start, k)
            else:
                cur, start = 0, None
            d += timedelta(days=1)
    # Current streak: allow today to be empty (the day is not over yet).
    current = 0
    d = today if all_days.get(today.isoformat(), 0) > 0 else today - timedelta(days=1)
    while all_days.get(d.isoformat(), 0) > 0:
        current += 1
        d -= timedelta(days=1)

    weekday = [0] * 7
    monthly = [0] * 12
    for r in days:
        dd = date.fromisoformat(r["date"])
        weekday[dd.weekday()] += r["count"]
        monthly[dd.month - 1] += r["count"]
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    top_days = sorted(days, key=lambda r: -r["count"])[:5]
    weekly: list[dict[str, Any]] = []
    for r in days:
        dd = date.fromisoformat(r["date"])
        wk = (dd - timedelta(days=dd.weekday())).isoformat()
        if not weekly or weekly[-1]["week"] != wk:
            weekly.append({"week": wk, "count": 0})
        weekly[-1]["count"] += r["count"]
    return {
        "years": years, "year": year, "days": days,
        "summary": yr,
        "yearly": db.query("SELECT year, total, commits, prs, issues, reviews FROM contribution_years ORDER BY year"),
        "monthly": [{"month": i + 1, "count": c} for i, c in enumerate(monthly)],
        "weekly": weekly,
        "weekday": [{"day": names[i], "count": c} for i, c in enumerate(weekday)],
        "most_active_weekday": names[weekday.index(max(weekday))] if any(weekday) else None,
        "top_days": top_days,
        "longest_streak": longest, "longest_streak_range": longest_range,
        "current_streak": current,
    }
