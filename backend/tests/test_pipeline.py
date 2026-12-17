"""End-to-end analysis pipeline against a fake GitHub API and a fake Gemini."""
import asyncio
import json

import pytest

from app import db
from app.analysis import analyzer, schemas
from app.services import issue_manager, settings_store, sync
from app.services.gemini import GeminiService, gemini
from app.services.github_client import GitHubError, github

SECRET = "sk_live_" + "abcdefghijklmnopqrstuvwx1234"
FILES = {
    "README.md": "# Demo API\n\n## Installation\n\nnpm install\n\n## Usage\n\nnode src/server.js\n",
    "package.json": json.dumps({"name": "demo", "dependencies": {"express": "^4.18.2"},
                                "devDependencies": {"jest": "^29.0.0"}}),
    "src/server.js": (
        "const express = require('express');\n"
        f"const STRIPE_KEY = \"{SECRET}\";\n"
        "const app = express();\n"
        "app.get('/users/:id', (req, res) => {\n"
        "  db.query(\"SELECT * FROM users WHERE id=\" + req.params.id);\n"
        "});\n"
        "if (process.env.PORT) app.listen(process.env.PORT);\n"
    ),
    "tests/server.test.js": "test('x', () => expect(1).toBe(1));\n",
    ".env": "REAL_SECRET=should-never-be-read\n",
    ".github/workflows/ci.yml": "jobs:\n  t:\n    steps:\n      - run: npm test\n",
}


class FakeGitHub:
    def __init__(self):
        self.head = "a" * 40
        self.read_paths: list[str] = []
        self.created_issues: list[dict] = []
        self.compare_files: list[dict] = []

    def raw_repo(self):
        return {"id": 1, "full_name": "me/demo", "name": "demo", "owner": {"login": "me"},
                "html_url": "https://github.com/me/demo", "private": False, "fork": False, "archived": False,
                "permissions": {"push": True}, "has_issues": True, "language": "JavaScript", "topics": [],
                "stargazers_count": 3, "forks_count": 1, "open_issues_count": 0, "size": 10,
                "default_branch": "main", "created_at": "2025-01-01T00:00:00Z", "updated_at": "2026-12-01T00:00:00Z",
                "pushed_at": "2026-12-10T00:00:00Z", "license": None}

    async def get(self, url, **params):
        if url == "/repos/me/demo":
            return self.raw_repo()
        if url.startswith("/repos/me/demo/git/trees/"):
            return {"truncated": False, "tree": [{"path": p, "type": "blob", "size": len(c), "sha": "x"}
                                                 for p, c in FILES.items()]}
        if url.startswith("/repos/me/demo/compare/"):
            return {"files": self.compare_files}
        if url == "/search/issues":
            return {"total_count": 0, "items": []}
        raise GitHubError(404, "not found", url)

    async def graphql(self, query, variables=None):
        return {"r0": {"nameWithOwner": "me/demo", "refs": {"totalCount": 2},
                       "languages": {"edges": [{"size": 500, "node": {"name": "JavaScript"}}]},
                       "defaultBranchRef": {"name": "main", "target": {
                           "oid": self.head, "committedDate": "2026-12-10T00:00:00Z", "history": {"totalCount": 42}}}}}

    async def file_content(self, owner, name, path, ref):
        self.read_paths.append(path)
        return FILES[path].encode()

    async def count(self, url, **params):
        return 12

    async def get_all(self, url, **params):
        return []

    async def ensure_label(self, *a):
        return None

    async def create_issue(self, owner, repo, title, body, labels):
        self.created_issues.append({"title": title, "body": body, "labels": labels})
        n = len(self.created_issues)
        return {"id": 1000 + n, "number": n, "html_url": f"https://github.com/me/demo/issues/{n}"}


class FakeGemini:
    def __init__(self):
        self.prompts: list[tuple[str, str]] = []

    async def generate_json(self, *, purpose, prompt, schema, repo=None, model=None, max_output_tokens=8192):
        self.prompts.append((purpose, prompt))
        if schema is schemas.OverviewResponse:
            return schema.model_validate({
                "understanding": {"description_paragraph_1": "A demo API.", "description_paragraph_2": "Useful.",
                                  "purpose": "demo", "main_functionality": ["users"], "target_audience": "devs",
                                  "category": "API", "tech_stack": ["Node", "Express"], "main_features": ["users"],
                                  "maturity": "prototype", "maturity_reason": "small"},
                "architecture": {"summary": "s", "folder_structure": "f", "code_organization": "c", "patterns": [],
                                 "frontend": "Not applicable", "backend": "Express", "api": "REST",
                                 "database": "SQL", "reusability": "r", "scalability": "s", "score": 55},
                "documentation_observations": [], "readme_quality": "minimal"})
        if schema is schemas.ChunkReview:
            base = {"category": "security", "severity": "high", "why_it_matters": "w", "solution": "Use parameters",
                    "expected_benefit": "b", "complexity": "low"}
            return schema.model_validate({
                "findings": [
                    {**base, "title": "SQL injection in user lookup", "problem": "String concatenation in SQL",
                     "file": "src/server.js", "line": 99,
                     "evidence": 'db.query("SELECT * FROM users WHERE id=" + req.params.id);', "confidence": 0.92},
                    {**base, "title": "Invented problem", "problem": "x", "file": "src/does_not_exist.js", "line": 1,
                     "evidence": "nothing", "confidence": 0.99},
                    {**base, "category": "code_quality", "severity": "medium", "title": "Missing error handler",
                     "problem": "x", "file": "src/server.js", "line": 3, "evidence": "app.use(errorHandler)",
                     "confidence": 0.95},
                ],
                "code_quality_notes": ["small"], "security_notes": ["sql"], "performance_notes": [],
                "code_quality_score": 60, "security_score": 40, "performance_score": 80})
        if schema is schemas.Synthesis:
            sec = {"summary": "s", "strengths": [], "weaknesses": []}
            return schema.model_validate({
                "executive_summary": {"overview": "A small Express API.", "current_condition": "Fair.",
                                      "major_problems": ["SQL injection"], "improvement_opportunities": ["Tests"]},
                "configuration": sec, "maintainability": sec,
                "code_quality": sec, "security": sec, "documentation": sec, "testing": sec, "performance": sec,
                "dependencies": sec, "production_readiness": [{"area": "testing", "status": "partial", "note": "n"}],
                "production_readiness_summary": "s", "code_quality_score": 62, "performance_score": 78,
                "roadmap": [{"title": "Fix SQL injection", "priority": "critical", "category": "security",
                             "problem": "p", "why_it_matters": "w", "affected": "src/server.js", "solution": "s",
                             "expected_benefit": "b", "complexity": "low", "term": "short"}]})
        if schema is schemas.MarketAnalysis:
            dims = ["technical_quality", "innovation", "market_potential", "practical_usefulness",
                    "open_source_potential", "scalability", "commercial_potential"]
            return schema.model_validate({
                "category": "Developer API", "problem_solved": "User lookup", "target_users": ["developers"],
                "potential_customers": ["small teams"],
                "competitors": [{"name": "Express starter kits", "description": "Templates",
                                 "verification": "unverified_suggestion"}],
                "market_gaps": [], "competitive_advantages": ["simple"], "weaknesses": ["insecure"],
                "unique_selling_proposition": "Minimal", "demand_assessment": "Low, it is a demo.",
                "value_scores": [{"dimension": d, "score": 40 + i * 5, "rationale": "r"} for i, d in enumerate(dims)],
                "competitor_features_missing": ["auth"], "possible_integrations": [], "monetization_models": [],
                "productization_opportunities": [], "caveats": "Small codebase."})
        raise AssertionError(f"unexpected schema {schema}")


@pytest.fixture
def env(monkeypatch):
    fake_gh, fake_ai = FakeGitHub(), FakeGemini()
    for name in ("get", "graphql", "file_content", "count", "get_all", "ensure_label", "create_issue"):
        monkeypatch.setattr(github, name, getattr(fake_gh, name))
    monkeypatch.setattr(gemini, "generate_json", fake_ai.generate_json)
    monkeypatch.setattr(GeminiService, "configured", property(lambda self: True))
    settings_store.update("privacy", {"external_dependency_lookups": False})
    settings_store.update("analysis", {"categories": [c for c in settings_store.ANALYSIS_CATEGORIES if c != "market"]})
    db.upsert("account", {"id": 1, "login": "me"})
    asyncio.run(sync.refresh_repo_meta("me/demo"))
    return fake_gh, fake_ai


def test_full_analysis(env):
    fake_gh, fake_ai = env
    res = asyncio.run(analyzer.analyze_repo(1, force=True))
    assert res["status"] == "completed", res

    # Sensitive files are never read, secrets never leave the machine.
    assert ".env" not in fake_gh.read_paths
    all_prompts = "\n".join(p for _, p in fake_ai.prompts)
    assert SECRET not in all_prompts and "should-never-be-read" not in all_prompts
    assert "[REDACTED_SECRET]" in all_prompts

    findings = {f["title"]: f for f in db.query("SELECT * FROM findings WHERE repo_id=1")}
    sql = findings["SQL injection in user lookup"]
    assert sql["verified"] == 1 and sql["line"] == 5          # evidence located, line corrected
    assert "Invented problem" not in findings                  # nonexistent file dropped
    assert findings["Missing error handler"]["verified"] == 0  # evidence not in file
    assert findings["Missing error handler"]["confidence"] <= 0.6
    assert any(t.startswith("Hardcoded Stripe secret key") for t in findings)
    assert any(t.startswith("Sensitive file committed: .env") for t in findings)
    assert all(SECRET not in (f["problem"] or "") for f in findings.values())

    a = db.decode(db.one("SELECT * FROM analyses WHERE id=?", (res["analysis_id"],)), "scores", "report")
    s = a["scores"]
    assert s["testing"] >= 75 and s["architecture"] == 55 and s["code_quality"] == 60
    assert s["security"] < 50
    assert a["report"]["overview"]["understanding"]["description_paragraph_1"] == "A demo API."
    assert a["report"]["roadmap"][0]["title"] == "Fix SQL injection"
    assert db.scalar("SELECT analysis_status FROM repos WHERE id=1") == "completed"

    # Unchanged head: nothing re-analysed.
    assert asyncio.run(analyzer.analyze_repo(1))["status"] == "up_to_date"


def test_incremental_analysis_carries_findings(env):
    fake_gh, fake_ai = env
    asyncio.run(analyzer.analyze_repo(1, force=True))
    open_before = db.scalar("SELECT COUNT(*) FROM findings WHERE status='open'")
    fake_gh.head = "b" * 40
    fake_gh.compare_files = [{"filename": "README.md", "status": "modified"}]
    fake_ai.prompts.clear()
    res = asyncio.run(analyzer.analyze_repo(1))
    assert res["mode"] == "incremental"
    purposes = [p for p, _ in fake_ai.prompts]
    assert "code_review" not in purposes          # no source file changed
    assert "repository_understanding" in purposes  # README changed
    assert db.scalar("SELECT COUNT(*) FROM findings WHERE status='open'") == open_before
    assert res["resolved_findings"] == 0


def test_partial_failure_is_reported_not_hidden(env, monkeypatch):
    from app.services.gemini import AIError
    fake_gh, fake_ai = env
    orig = fake_ai.generate_json

    async def flaky(**kw):
        if kw["purpose"] == "code_review":
            raise AIError("Gemini error 503: overloaded")
        return await orig(**kw)

    monkeypatch.setattr(gemini, "generate_json", flaky)
    res = asyncio.run(analyzer.analyze_repo(1, force=True))
    assert res["status"] == "partial" and any("Code review" in e for e in res["errors"])
    assert db.scalar("SELECT analysis_status FROM repos WHERE id=1") == "partial"


def test_automatic_issue_creation_and_dedup(env):
    """Defaults: verified critical + high findings become issues; medium/low stay recommendations."""
    fake_gh, _ = env
    res = asyncio.run(analyzer.analyze_repo(1, force=True))
    titles = [i["title"] for i in fake_gh.created_issues]
    assert res["issues_created"] == len(titles) >= 2
    assert any("SQL injection" in t for t in titles)
    assert any("Hardcoded" in t for t in titles)  # critical static secret finding
    assert not any("Missing error handler" in t for t in titles)  # medium + unverified
    assert not any("Invented problem" in t for t in titles)       # nonexistent file, dropped
    for i in fake_gh.created_issues:
        assert SECRET not in i["body"] and "ai-audit" in i["labels"]
        assert issue_manager.MARKER in i["body"]
        assert "## Evidence" in i["body"] and "## Recommended solution" in i["body"]
        assert any(l.startswith("priority: ") for l in i["labels"]) and any(l.startswith("area: ") for l in i["labels"])
    # Finding issue status is tracked and an "issue created" notification links to the finding.
    row = db.one("SELECT * FROM findings WHERE title LIKE 'SQL injection%'")
    assert row["issue_status"] == "created" and row["issue_url"].startswith("https://github.com/me/demo/issues/")
    n = db.one("SELECT * FROM notifications WHERE event_type='ai_issue_created' AND finding_id=?", (row["id"],))
    assert n and n["issue_url"] == row["issue_url"] and n["link"] == f"/projects/1?tab=findings&finding={row['id']}"
    hist = db.one("SELECT * FROM ai_issues WHERE finding_id=?", (row["id"],))
    assert hist["trigger"] == "automatic" and hist["severity"] == "high" and hist["analysis_id"]
    # Re-running never duplicates.
    count = len(fake_gh.created_issues)
    asyncio.run(analyzer.analyze_repo(1, force=True))
    asyncio.run(issue_manager.auto_create(1, 0))
    assert len(fake_gh.created_issues) == count


def test_medium_findings_follow_settings(env):
    fake_gh, _ = env
    settings_store.update("automation", {"auto_severities": ["critical", "high", "medium"]})
    asyncio.run(analyzer.analyze_repo(1, force=True))
    # The medium finding is unverified (evidence not in file), so it is still never filed automatically.
    assert not any("Missing error handler" in i["title"] for i in fake_gh.created_issues)
    settings_store.update("automation", {"auto_create_issues": False})
    db.execute("UPDATE findings SET issue_url=NULL, issue_status=NULL")
    db.execute("DELETE FROM ai_issues")
    fake_gh.created_issues.clear()
    asyncio.run(analyzer.analyze_repo(1, force=True))
    assert fake_gh.created_issues == []


def test_existing_issue_is_linked_not_duplicated(env, monkeypatch):
    fake_gh, _ = env
    settings_store.update("automation", {"auto_create_issues": False})
    asyncio.run(analyzer.analyze_repo(1, force=True))
    f = db.one("SELECT * FROM findings WHERE title LIKE 'SQL injection%'")

    async def live_issues(url, **params):
        return [{"title": "SQL injection in user lookup", "html_url": "https://github.com/me/demo/issues/77"}]
    monkeypatch.setattr(github, "get_all", live_issues)
    res = asyncio.run(issue_manager.create_for_finding(f["id"], manual=True))
    assert res["status"] == "duplicate" and res["url"].endswith("/77")
    assert fake_gh.created_issues == []
    row = db.one("SELECT * FROM findings WHERE id=?", (f["id"],))
    assert row["issue_status"] == "linked_existing" and row["issue_url"].endswith("/77")


def test_issue_failure_is_recorded_and_retry_works(env, monkeypatch):
    fake_gh, _ = env
    settings_store.update("automation", {"auto_create_issues": False})
    asyncio.run(analyzer.analyze_repo(1, force=True))
    f = db.one("SELECT * FROM findings WHERE title LIKE 'SQL injection%'")
    orig = fake_gh.create_issue

    async def boom(*a, **k):
        raise GitHubError(403, "Resource not accessible by personal access token")
    monkeypatch.setattr(github, "create_issue", boom)
    res = asyncio.run(issue_manager.create_for_finding(f["id"], manual=True))
    assert res["status"] == "failed"
    row = db.one("SELECT * FROM findings WHERE id=?", (f["id"],))
    assert row["issue_status"] == "failed" and "not accessible" in row["issue_error"]
    assert db.one("SELECT * FROM notifications WHERE event_type='issue_failed' AND finding_id=?", (f["id"],))
    monkeypatch.setattr(github, "create_issue", orig)
    res = asyncio.run(issue_manager.create_for_finding(f["id"], manual=True))
    assert res["status"] == "created"
    assert db.scalar("SELECT issue_status FROM findings WHERE id=?", (f["id"],)) == "created"


def test_stale_finding_is_not_filed(env, monkeypatch):
    fake_gh, _ = env
    settings_store.update("automation", {"auto_create_issues": False})
    asyncio.run(analyzer.analyze_repo(1, force=True))
    f = db.one("SELECT * FROM findings WHERE title LIKE 'SQL injection%'")
    monkeypatch.setitem(FILES, "src/server.js", "// fixed: uses parameterised queries\n")
    res = asyncio.run(issue_manager.create_for_finding(f["id"], manual=True))
    assert res["status"] == "skipped" and "no longer present" in res["reason"]
    assert fake_gh.created_issues == []


def test_unverified_manual_issue_requires_confirmation(env):
    fake_gh, _ = env
    settings_store.update("automation", {"auto_create_issues": False})
    asyncio.run(analyzer.analyze_repo(1, force=True))
    f = db.one("SELECT * FROM findings WHERE title='Missing error handler'")
    res = asyncio.run(issue_manager.create_for_finding(f["id"], manual=True))
    assert res["status"] == "skipped" and res["needs_confirmation"]
    res = asyncio.run(issue_manager.create_for_finding(f["id"], manual=True, allow_unverified=True))
    assert res["status"] == "created" and "Not independently verified" in fake_gh.created_issues[-1]["body"]


def test_analysis_notifications_link_to_findings(env):
    settings_store.update("automation", {"auto_create_issues": False})
    res = asyncio.run(analyzer.analyze_repo(1, force=True))
    crit = db.one("SELECT * FROM notifications WHERE priority='critical' AND finding_id IS NOT NULL")
    assert crit and crit["repo_full_name"] == "me/demo" and crit["finding_title"]
    assert crit["link"].startswith("/projects/1?tab=findings&finding=")
    assert db.one("SELECT * FROM notifications WHERE event_type='analysis_completed'")
    # Low-severity findings do not notify by default.
    assert not db.one("SELECT * FROM notifications WHERE priority='low' AND finding_id IS NOT NULL "
                      "AND event_type IN ('ai_problem','security')")
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='analysis.run'") >= 1
    ex = db.one("SELECT * FROM analyses WHERE id=?", (res["analysis_id"],))
    assert db.loads(ex["report"])["synthesis"]["executive_summary"]["major_problems"]


def test_issue_creation_refused_without_write_access(env):
    db.execute("UPDATE repos SET can_push=0")
    fid = db.execute("INSERT INTO findings (repo_id, fingerprint, category, severity, title, problem, status, verified, "
                     "confidence, source) VALUES (1,'fp','security','high','t','p','open',1,1,'static')").lastrowid
    res = asyncio.run(issue_manager.create_for_finding(fid, manual=True))
    assert res["status"] == "skipped" and "write access" in res["reason"]


def test_market_analysis_included_when_enabled(env):
    settings_store.update("analysis", {"categories": settings_store.ANALYSIS_CATEGORIES})
    res = asyncio.run(analyzer.analyze_repo(1, force=True))
    rep = db.loads(db.scalar("SELECT report FROM analyses WHERE id=?", (res["analysis_id"],)))
    assert len(rep["market"]["value_scores"]) == 7 and rep["market"]["generated_at"]


def test_bulk_issue_creation_for_previous_findings(env):
    fake_gh, _ = env
    settings_store.update("automation", {"auto_create_issues": False})
    asyncio.run(analyzer.analyze_repo(1, force=True))
    open_ids = [r["id"] for r in db.query("SELECT id FROM findings WHERE repo_id=1 AND status='open'")]
    db.execute("INSERT INTO repos (id, full_name, owner, name, html_url, default_branch) "
               "VALUES (2,'me/other','me','other','https://github.com/me/other','main')")
    other = db.execute("INSERT INTO findings (repo_id, fingerprint, category, severity, title, problem, status, verified, "
                       "confidence, source) VALUES (2,'x','security','high','other repo','p','open',1,1,'static')").lastrowid
    before = len(fake_gh.created_issues)
    res = asyncio.run(issue_manager.create_bulk(1, open_ids + [other, open_ids[0]]))
    assert res["selected"] == len(open_ids) + 1          # de-duplicated ids
    assert res["created"] >= 1 and len(fake_gh.created_issues) - before == res["created"]
    unverified = [x for x in res["results"] if x["needs_confirmation"]]
    assert unverified and all(x["status"] == "skipped" for x in unverified)   # never filed without consent
    assert next(x for x in res["results"] if x["finding_id"] == other)["reason"].startswith("Finding does not belong")
    # Running it again creates nothing new: everything is already filed or linked.
    again = asyncio.run(issue_manager.create_bulk(1, open_ids))
    assert again["created"] == 0 and len(fake_gh.created_issues) - before == res["created"]
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='issue.bulk_create'") == 2


def test_created_issue_appears_in_ai_tab_without_waiting_for_sync(env):
    from fastapi.testclient import TestClient
    from app.main import app
    settings_store.update("automation", {"auto_create_issues": False})
    asyncio.run(analyzer.analyze_repo(1, force=True))
    f = db.one("SELECT * FROM findings WHERE verified=1 AND status='open' ORDER BY id LIMIT 1")
    res = asyncio.run(issue_manager.create_for_finding(f["id"], manual=True))
    assert res["status"] == "created"
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        ai = c.get("/api/issues?origin=ai").json()
        human = c.get("/api/issues?origin=human").json()
    assert [i["html_url"] for i in ai["items"]] == [res["url"]] and ai["items"][0]["finding_id"] == f["id"]
    assert res["url"] not in [i["html_url"] for i in human["items"]]


def test_push_all_critical_and_security(env):
    fake_gh, _ = env
    settings_store.update("automation", {"auto_create_issues": False})
    asyncio.run(analyzer.analyze_repo(1, force=True))
    # A medium security finding is included; a medium non-security finding is not.
    sec = db.execute("INSERT INTO findings (repo_id, fingerprint, category, severity, title, problem, status, verified, "
                     "confidence, source) VALUES (1,'sec-m','security','medium','Weak CORS policy','p','open',1,1,'static')").lastrowid
    prev = issue_manager.push_preview()
    titles = {r["title"] for r in db.query("SELECT title FROM findings WHERE status='open' AND (severity='critical' "
                                            "OR category='security') AND issue_url IS NULL")}
    assert prev["total"] == len(titles) and prev["security"] >= 1 and prev["repos"][0]["full_name"] == "me/demo"
    before = len(fake_gh.created_issues)
    res = asyncio.run(issue_manager.push_all())
    assert res["created"] >= 2 and len(fake_gh.created_issues) - before == res["created"]
    assert db.scalar("SELECT issue_status FROM findings WHERE id=?", (sec,)) == "created"
    assert not db.one("SELECT 1 FROM findings WHERE title='Missing error handler' AND issue_url IS NOT NULL")
    # Second push: nothing left that is verified, so nothing new is filed.
    assert asyncio.run(issue_manager.push_all())["created"] == 0


def test_security_findings_of_any_severity_are_filed_automatically(env):
    cfg = settings_store.get("automation")
    f = {"severity": "low", "category": "security", "verified": 1, "confidence": 0.95}
    assert issue_manager.auto_rule(f, cfg) is None
    assert issue_manager.auto_rule({**f, "category": "documentation"}, cfg)
    assert issue_manager.auto_rule(f, {**cfg, "auto_security_all": False})
