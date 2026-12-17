"""Natural-language command center.

The command text is mapped to ONE action from a fixed allow-list (Gemini classification with a
rule-based fallback). Actions only read local data or start the same jobs the UI can start.
Nothing here can run shell commands, change code, merge/close PRs or delete data.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .. import db
from ..analysis.schemas import CommandIntent
from . import intelligence, issue_manager, jobs
from .gemini import AIError, AIUnavailable, gemini

RULES: list[tuple[str, str]] = [
    (r"\b(sync|refresh|update data|fetch)\b", "sync_now"),
    (r"analy[sz]e (all|every)|analy[sz]e my repos|scan all", "analyze_all"),
    (r"security|vulnerab|secret|exposed", "find_security_problems"),
    (r"outdated|dependenc", "outdated_dependencies"),
    (r"attention|urgent|immediate", "needs_attention"),
    (r"compare|rank|technical quality", "compare_quality"),
    (r"documentation|readme|docs\b", "missing_documentation"),
    (r"unanswered|pr comments|review comments", "unanswered_pr_comments"),
    (r"roadmap|improvement plan|improve", "improvement_roadmap"),
    (r"open.?source|potential", "open_source_candidates"),
    (r"(issues? created by ai|ai.created|ai issues)", "ai_created_issues"),
    (r"report|weekly|activity|summary", "activity_report"),
    (r"health|scores?\b", "health_report"),
    (r"pull requests?|\bprs?\b", "list_pull_requests"),
    (r"\bissues?\b", "list_issues"),
    (r"analy[sz]e", "analyze_repo"),
    (r"repos|repositories|projects", "list_repos"),
]
BLOCKED = re.compile(r"\b(rm|del|delete|drop|shell|exec|execute|bash|powershell|cmd|sudo|merge|close|force.?push|"
                     r"chmod|curl|wget|install|uninstall)\b", re.I)


def _repo_names() -> list[str]:
    return [r["full_name"] for r in db.query("SELECT full_name FROM repos ORDER BY pushed_at DESC")]


def _resolve_repo(name: str, target: str) -> dict | None:
    if target == "most_popular":
        return db.one("SELECT * FROM repos ORDER BY stars DESC, forks DESC LIMIT 1")
    if target == "most_recent":
        return db.one("SELECT * FROM repos ORDER BY pushed_at DESC LIMIT 1")
    if target == "least_maintained":
        return db.one("SELECT * FROM repos WHERE archived=0 AND fork=0 ORDER BY pushed_at ASC LIMIT 1")
    if not name:
        return None
    name = name.strip().lower()
    return (db.one("SELECT * FROM repos WHERE lower(full_name)=?", (name,)) or
            db.one("SELECT * FROM repos WHERE lower(name)=?", (name.split("/")[-1],)) or
            db.one("SELECT * FROM repos WHERE lower(name) LIKE ? ORDER BY pushed_at DESC LIMIT 1",
                   (f"%{name.split('/')[-1]}%",)))


def _rule_parse(text: str) -> dict[str, Any]:
    t = text.lower()
    action = next((a for rx, a in RULES if re.search(rx, t)), "unsupported")
    repo = ""
    for name in _repo_names():
        short = name.split("/")[-1].lower()
        if re.search(rf"\b{re.escape(short)}\b", t):
            repo = name
            break
    target = "most_popular" if "popular" in t else "least_maintained" if "least maintained" in t else "none"
    if action == "open_source_candidates" and "popular" in t:
        target = "none"
    if action == "list_repos" and (repo or target != "none") and "analy" in t:
        action = "analyze_repo"
    m = re.search(r"(\d+)\s*days?", t)
    days = int(m.group(1)) if m else (7 if "week" in t else 30 if "month" in t else 0)
    return {"action": action, "repo": repo, "target": target, "days": days, "filter": "",
            "explanation": "Interpreted with keyword rules (Gemini not available)."}


async def parse(text: str) -> tuple[dict[str, Any], str]:
    if BLOCKED.search(text) and not re.search(r"\b(analy|show|find|list)\b", text, re.I):
        return {"action": "unsupported", "repo": "", "target": "none", "days": 0, "filter": "",
                "explanation": "This command center only reads data and runs analysis; it cannot run shell "
                               "commands or modify repositories."}, "rules"
    if gemini.configured:
        try:
            from ..analysis.prompts import command_prompt
            intent = await gemini.generate_json(purpose="command_parse", schema=CommandIntent,
                                                prompt=command_prompt(text, _repo_names()), max_output_tokens=1024)
            return intent.model_dump(), "gemini"
        except (AIError, AIUnavailable):
            pass
    return _rule_parse(text), "rules"


def _table(title: str, columns: list[tuple[str, str]], rows: list[dict], summary: str = "") -> dict:
    return {"kind": "table", "title": title, "summary": summary,
            "columns": [{"key": k, "label": l} for k, l in columns], "rows": rows}


async def execute(intent: dict[str, Any]) -> dict[str, Any]:
    from ..analysis import analyzer
    from . import sync

    a = intent["action"]
    days = intent.get("days") or 0
    flt = (intent.get("filter") or "").lower().strip()
    repo = _resolve_repo(intent.get("repo") or "", intent.get("target") or "none")

    if a == "unsupported":
        return {"kind": "message", "title": "Not supported",
                "summary": intent.get("explanation") or "That command is not supported. Try one of the examples."}

    if a == "sync_now":
        jid = jobs.start("sync", "Sync GitHub data", lambda job: sync.full_sync(job), exclusive_key="sync")
        return {"kind": "job", "title": "Synchronisation started", "job_id": jid,
                "summary": "Fetching repositories, issues and pull requests from GitHub."}

    if a == "analyze_all":
        ids = [r["id"] for r in sync.monitored_repos()]
        jid = jobs.start("analysis", f"Analyse {len(ids)} repositories",
                         lambda job: analyzer.analyze_many(ids, job), exclusive_key="analysis:all")
        return {"kind": "job", "title": f"Analysing {len(ids)} repositories", "job_id": jid,
                "summary": "Unchanged repositories are skipped; changed ones are analysed incrementally."}

    if a == "analyze_repo":
        if not repo:
            return {"kind": "message", "title": "Repository not found",
                    "summary": f"No repository matches '{intent.get('repo')}'."}
        rid = repo["id"]
        jid = jobs.start("analysis", f"Analyse {repo['full_name']}",
                         lambda job: analyzer.analyze_repo(rid, job, force=True), exclusive_key=f"analysis:{rid}")
        return {"kind": "job", "title": f"Analysing {repo['full_name']}", "job_id": jid, "repo_id": rid,
                "summary": "Results will appear on the repository page."}

    if a == "find_security_problems":
        rows = db.query(
            "SELECT r.full_name repo, f.severity, f.title, f.file, f.verified, f.repo_id FROM findings f "
            "JOIN repos r ON r.id=f.repo_id WHERE f.status='open' AND (f.category='security' OR f.title LIKE "
            "'Vulnerable dependency%') ORDER BY CASE f.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN "
            "'medium' THEN 2 ELSE 3 END LIMIT 200")
        repos = len({r["repo"] for r in rows})
        return _table("Security problems", [("repo", "Repository"), ("severity", "Severity"), ("title", "Problem"),
                                            ("file", "File"), ("verified", "Verified")], rows,
                      f"{len(rows)} open security findings across {repos} repositories." if rows else
                      "No open security findings in analysed repositories.")

    if a == "needs_attention":
        data = intelligence.attention_data()
        rows = [{"repo": c["repo"], "reason": f"{c['severity']}: {c['title']}", "type": "finding"}
                for c in data["critical_findings"]]
        rows += [{"repo": p["repo"], "reason": f"PR #{p['number']} {p['title']} — "
                  f"{p['review_status'] or ''} {'conflict' if p['mergeable_state'] == 'dirty' else ''}".strip(),
                  "type": "pull request"} for p in data["pull_requests"]]
        rows += [{"repo": m["repo"], "reason": f"Health {m['health_score']}, last push {(m['pushed_at'] or '')[:10]}",
                  "type": "maintenance"} for m in data["maintenance"]]
        return _table("Needs immediate attention", [("repo", "Repository"), ("type", "Type"), ("reason", "Reason")],
                      rows, f"{len(rows)} items need attention.")

    if a == "outdated_dependencies":
        rows = intelligence.attention_data()["outdated_dependencies"]
        all_rows = []
        for an in db.query("SELECT r.full_name, a.report FROM analyses a JOIN repos r ON r.id=a.repo_id WHERE a.id IN "
                           "(SELECT MAX(id) FROM analyses WHERE status IN ('completed','partial') GROUP BY repo_id)"):
            deps = (db.loads(an["report"], {}) or {}).get("dependencies") or {}
            for o in deps.get("outdated", []):
                all_rows.append({"repo": an["full_name"], "package": o["name"], "current": o["current"],
                                 "latest": o["latest"], "level": o["level"]})
            for v in deps.get("vulnerable", []):
                all_rows.append({"repo": an["full_name"], "package": v["name"], "current": v["version"],
                                 "latest": "", "level": f"vulnerable ({len(v['vulns'])})"})
        all_rows.sort(key=lambda r: (0 if r["level"].startswith("vuln") else 1 if r["level"] == "major" else 2))
        return _table("Outdated and vulnerable dependencies",
                      [("repo", "Repository"), ("package", "Package"), ("current", "Current"), ("latest", "Latest"),
                       ("level", "Status")], all_rows[:300],
                      f"{len(rows)} repositories have outdated or vulnerable dependencies. Nothing is upgraded "
                      "automatically.")

    if a in ("compare_quality", "health_report"):
        rows = []
        for an in db.query("SELECT r.full_name, r.id, a.scores, a.overall, a.production_readiness FROM analyses a JOIN "
                           "repos r ON r.id=a.repo_id WHERE a.id IN (SELECT MAX(id) FROM analyses WHERE status IN "
                           "('completed','partial') GROUP BY repo_id) ORDER BY a.overall DESC"):
            sc = db.loads(an["scores"], {}) or {}
            rows.append({"repo": an["full_name"], "overall": an["overall"], "code_quality": sc.get("code_quality"),
                         "security": sc.get("security"), "testing": sc.get("testing"),
                         "documentation": sc.get("documentation"), "architecture": sc.get("architecture"),
                         "readiness": an["production_readiness"]})
        return _table("Technical quality comparison" if a == "compare_quality" else "Repository health",
                      [("repo", "Repository"), ("overall", "Overall"), ("code_quality", "Code"),
                       ("security", "Security"), ("testing", "Tests"), ("documentation", "Docs"),
                       ("architecture", "Architecture"), ("readiness", "Prod. ready")], rows,
                      f"{len(rows)} analysed repositories, ranked by overall score." if rows else
                      "No repositories analysed yet. Try “Analyze all my repositories”.")

    if a == "missing_documentation":
        rows = []
        for an in db.query("SELECT r.full_name, a.scores, a.facts FROM analyses a JOIN repos r ON r.id=a.repo_id WHERE "
                           "a.id IN (SELECT MAX(id) FROM analyses WHERE status IN ('completed','partial') GROUP BY "
                           "repo_id)"):
            sc = db.loads(an["scores"], {}) or {}
            docs = (db.loads(an["facts"], {}) or {}).get("docs") or {}
            missing = [k for k in ("readme", "license", "contributing", "changelog", "env_example") if not docs.get(k)]
            if (sc.get("documentation") or 0) < 60 or "readme" in missing:
                rows.append({"repo": an["full_name"], "documentation": sc.get("documentation"),
                             "missing": ", ".join(missing) or "—"})
        rows.sort(key=lambda r: r["documentation"] or 0)
        return _table("Repositories without proper documentation",
                      [("repo", "Repository"), ("documentation", "Docs score"), ("missing", "Missing")], rows,
                      f"{len(rows)} repositories score below 60 on documentation.")

    if a == "unanswered_pr_comments":
        rows = []
        for p in db.query("SELECT repo_full_name, number, title, html_url, detail FROM pulls WHERE state='open' AND "
                          "json_extract(detail,'$.unanswered') > 0"):
            d = db.loads(p["detail"], {}) or {}
            for c in d.get("comments", []):
                if c.get("unanswered"):
                    rows.append({"repo": p["repo_full_name"], "pr": f"#{p['number']} {p['title']}",
                                 "author": c["author"], "comment": c["body"][:160], "url": c["url"]})
            for t in d.get("threads", []):
                if t.get("unanswered") and t["comments"]:
                    c = t["comments"][-1]
                    rows.append({"repo": p["repo_full_name"], "pr": f"#{p['number']} {p['title']}",
                                 "author": c["author"], "comment": f"[{t['path']}] {c['body'][:140]}", "url": c["url"]})
        return _table("Unanswered pull request comments", [("repo", "Repository"), ("pr", "Pull request"),
                                                           ("author", "Author"), ("comment", "Comment")], rows,
                      f"{len(rows)} comments are waiting for your reply.")

    if a == "improvement_roadmap":
        q = "SELECT r.full_name, a.report FROM analyses a JOIN repos r ON r.id=a.repo_id WHERE a.id IN (SELECT MAX(id) " \
            "FROM analyses WHERE status IN ('completed','partial') GROUP BY repo_id)"
        params: tuple = ()
        if repo:
            q += " AND r.id=?"
            params = (repo["id"],)
        rows = []
        for an in db.query(q, params):
            for item in (db.loads(an["report"], {}) or {}).get("roadmap") or []:
                rows.append({"repo": an["full_name"], "priority": item["priority"], "title": item["title"],
                             "affected": item["affected"], "complexity": item["complexity"], "term": item["term"]})
        rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        rows.sort(key=lambda r: (rank.get(r["priority"], 9), r["repo"]))
        return _table(f"Improvement roadmap{' — ' + repo['full_name'] if repo else ''}",
                      [("repo", "Repository"), ("priority", "Priority"), ("title", "Recommendation"),
                       ("affected", "Affected"), ("complexity", "Complexity"), ("term", "Term")], rows,
                      f"{len(rows)} recommendations." if rows else "No roadmap yet: analyse repositories first.")

    if a == "open_source_candidates":
        rows = []
        for an in db.query("SELECT r.full_name, r.private, r.stars, a.report, a.overall FROM analyses a JOIN repos r ON "
                           "r.id=a.repo_id WHERE a.id IN (SELECT MAX(id) FROM analyses WHERE status IN "
                           "('completed','partial') GROUP BY repo_id)"):
            m = (db.loads(an["report"], {}) or {}).get("market") or {}
            osp = next((s for s in m.get("value_scores", []) if s["dimension"] == "open_source_potential"), None)
            if osp:
                rows.append({"repo": an["full_name"], "open_source_potential": osp["score"],
                             "visibility": "private" if an["private"] else "public", "stars": an["stars"],
                             "quality": an["overall"], "rationale": osp["rationale"][:200]})
        rows.sort(key=lambda r: -r["open_source_potential"])
        return _table("Open-source candidates (AI estimate)",
                      [("repo", "Repository"), ("open_source_potential", "OSS potential"),
                       ("visibility", "Visibility"), ("quality", "Quality"), ("rationale", "Rationale")], rows,
                      "Scores are AI-generated estimates from market analysis." if rows else
                      "No market analyses yet. Enable the market category or run it from a repository page.")

    if a == "ai_created_issues":
        rows = issue_manager.history(300)
        return _table("Issues created by AI", [("repo_full_name", "Repository"), ("title", "Title"),
                                               ("severity", "Severity"), ("trigger", "Trigger"), ("status", "Status"),
                                               ("issue_url", "URL"), ("created_at", "Date")],
                      rows, f"{len([r for r in rows if r['status'] == 'created'])} issues created.")

    if a == "activity_report":
        days = days or 7
        since = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
        contrib = db.scalar("SELECT COALESCE(SUM(count),0) FROM contributions WHERE date >= ?", (since,))
        active_days = db.scalar("SELECT COUNT(*) FROM contributions WHERE date >= ? AND count > 0", (since,))
        opened = db.scalar("SELECT COUNT(*) FROM issues WHERE created_at >= ?", (since,))
        closed = db.scalar("SELECT COUNT(*) FROM issues WHERE closed_at >= ?", (since,))
        prs_opened = db.scalar("SELECT COUNT(*) FROM pulls WHERE created_at >= ?", (since,))
        prs_merged = db.scalar("SELECT COUNT(*) FROM pulls WHERE merged_at >= ?", (since,))
        pushed = db.query("SELECT full_name, pushed_at FROM repos WHERE pushed_at >= ? ORDER BY pushed_at DESC",
                          (since,))
        rows = [{"metric": "Contributions", "value": contrib}, {"metric": "Active days", "value": active_days},
                {"metric": "Issues opened", "value": opened}, {"metric": "Issues closed", "value": closed},
                {"metric": "Pull requests opened", "value": prs_opened},
                {"metric": "Pull requests merged", "value": prs_merged},
                {"metric": "Repositories pushed to", "value": len(pushed)}]
        if pushed:
            rows.append({"metric": "Repositories", "value": ", ".join(p["full_name"] for p in pushed[:15])})
        return _table(f"Activity report — last {days} days", [("metric", "Metric"), ("value", "Value")], rows,
                      f"From {since} to today, based on synced GitHub data.")

    if a == "list_repos":
        where, params = ["1=1"], []
        if flt in ("private", "public"):
            where.append("private=?")
            params.append(int(flt == "private"))
        elif flt in ("archived", "fork", "forked"):
            where.append("archived=1" if flt == "archived" else "fork=1")
        elif flt:
            where.append("lower(language)=?")
            params.append(flt)
        rows = db.query(f"SELECT full_name repo, language, stars, forks, open_issues, health_score, pushed_at FROM "
                        f"repos WHERE {' AND '.join(where)} ORDER BY pushed_at DESC", params)
        return _table("Repositories", [("repo", "Repository"), ("language", "Language"), ("stars", "Stars"),
                                       ("forks", "Forks"), ("open_issues", "Open issues"),
                                       ("health_score", "Health"), ("pushed_at", "Last push")], rows,
                      f"{len(rows)} repositories.")

    if a == "list_issues":
        where, params = ["1=1"], []
        if repo:
            where.append("repo_id=?")
            params.append(repo["id"])
        if flt in ("open", "closed"):
            where.append("state=?")
            params.append(flt)
        elif flt:
            where.append("lower(labels) LIKE ?")
            params.append(f"%{flt}%")
        rows = db.query(f"SELECT repo_full_name repo, number, title, state, priority, updated_at, html_url url FROM "
                        f"issues WHERE {' AND '.join(where)} ORDER BY updated_at DESC LIMIT 300", params)
        return _table("Issues", [("repo", "Repository"), ("number", "#"), ("title", "Title"), ("state", "State"),
                                 ("priority", "Priority"), ("updated_at", "Updated")], rows, f"{len(rows)} issues.")

    if a == "list_pull_requests":
        where, params = ["1=1"], []
        if repo:
            where.append("repo_full_name=?")
            params.append(repo["full_name"])
        if flt in ("open", "closed", "merged"):
            where.append("state=?")
            params.append(flt)
        elif flt == "draft":
            where.append("draft=1")
        rows = db.query(f"SELECT repo_full_name repo, number, title, author, state, review_status, updated_at, html_url "
                        f"url FROM pulls WHERE {' AND '.join(where)} ORDER BY updated_at DESC LIMIT 300", params)
        return _table("Pull requests", [("repo", "Repository"), ("number", "#"), ("title", "Title"),
                                        ("author", "Author"), ("state", "State"), ("review_status", "Review"),
                                        ("updated_at", "Updated")], rows, f"{len(rows)} pull requests.")

    return {"kind": "message", "title": "Not supported", "summary": "That command is not supported."}


async def run(text: str) -> dict[str, Any]:
    text = text.strip()
    if not text or len(text) > 2000:
        raise ValueError("Command must be 1-2000 characters")
    cur = db.execute("INSERT INTO commands (text, status, created_at) VALUES (?,?,?)", (text, "running", db.now_iso()))
    cid = cur.lastrowid
    try:
        intent, parser = await parse(text)
        db.execute("UPDATE commands SET action=?, params=? WHERE id=?",
                   (intent["action"], json.dumps({**intent, "parser": parser}), cid))
        result = await execute(intent)
        result["interpretation"] = intent.get("explanation")
        result["parser"] = parser
        status = "failed" if intent["action"] == "unsupported" else "completed"
        db.execute("UPDATE commands SET status=?, result=?, finished_at=? WHERE id=?",
                   (status, json.dumps(result, default=str), db.now_iso(), cid))
        return {"id": cid, "status": status, "action": intent["action"], "result": result}
    except Exception as e:
        db.execute("UPDATE commands SET status='failed', error=?, finished_at=? WHERE id=?",
                   (str(e)[:500], db.now_iso(), cid))
        raise
