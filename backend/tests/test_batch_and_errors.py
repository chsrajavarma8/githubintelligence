"""Batch analysis flags failures and continues; jobs start from sync endpoints; errors come with fix-it help."""
import asyncio

from fastapi.testclient import TestClient

from app import db, errors
from app.analysis import analyzer
from app.services import jobs
from app.services.gemini import AIUnavailable


def _repo(i, status="pending"):
    db.execute("INSERT INTO repos (id, full_name, owner, name, html_url, default_branch, analysis_status) "
               "VALUES (?,?,?,?,?,?,?)", (i, f"me/r{i}", "me", f"r{i}", f"https://github.com/me/r{i}", "main", status))


class _Job:
    def update(self, **_):
        pass


def test_failed_repo_is_flagged_and_batch_continues(monkeypatch):
    for i in (1, 2, 3):
        _repo(i)
    seen = []

    async def fake(rid, job=None, force=False):
        seen.append(rid)
        if rid == 2:
            raise RuntimeError("ConnectError: connection refused")
        return {"status": "completed"}

    monkeypatch.setattr(analyzer, "analyze_repo", fake)
    res = asyncio.run(analyzer.analyze_many([1, 2, 3], _Job()))
    assert seen == [1, 2, 3] and res["completed"] == 2 and res["failed"] == 1
    row = db.one("SELECT analysis_status, analysis_error FROM repos WHERE id=2")
    assert row["analysis_status"] == "failed" and "connection refused" in row["analysis_error"]
    assert db.one("SELECT * FROM notifications WHERE link='/projects?status=flagged'")


def test_gemini_unavailable_flags_the_rest_without_calling(monkeypatch):
    for i in (1, 2, 3):
        _repo(i)
    calls = []

    async def fake(rid, job=None, force=False):
        calls.append(rid)
        raise analyzer.AnalysisFailed("Gemini API key is not configured.") from AIUnavailable("Gemini API key is not configured.")

    monkeypatch.setattr(analyzer, "analyze_repo", fake)
    res = asyncio.run(analyzer.analyze_many([1, 2, 3], _Job()))
    assert calls == [1] and res["failed"] == 3
    assert db.scalar("SELECT COUNT(*) FROM repos WHERE analysis_status='failed'") == 3
    assert errors.explain(db.scalar("SELECT analysis_error FROM repos WHERE id=3"))["code"] == "gemini_not_configured"


def test_reanalyse_flagged_endpoint_starts_job_from_sync_route(monkeypatch):
    from app.main import app
    _repo(1, "failed")
    _repo(2, "completed")
    started = []

    async def fake_many(ids, job, force=False):
        started.append((ids, force))
        return {}

    monkeypatch.setattr(analyzer, "analyze_many", fake_many)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        r = c.post("/api/repos/analyze-all?only_flagged=true")
        assert r.status_code == 200, r.text
        jid = r.json()["job_id"]
        for _ in range(50):
            if (jobs.get(jid) or {}).get("status") != "running":
                break
            asyncio.run(asyncio.sleep(0.02))
        assert started == [([1], True)]
        lst = c.get("/api/repos?status=flagged").json()
        assert lst["flagged"] == 1 and [r["id"] for r in lst["items"]] == [1]


def test_error_explanations_have_steps_and_examples():
    e = errors.explain("Gemini rejected the API key (400).")
    assert e["code"] == "gemini_key_rejected" and e["steps"] and e["example"] and e["link"]["url"].startswith("https://")
    assert errors.explain("GitHub API 401: Bad credentials")["code"] == "github_unauthorized"
    assert errors.explain("httpx.ConnectError: [Errno 11001] getaddrinfo failed")["code"] == "network"
    assert errors.explain("weird")["code"] == "unexpected"


def test_unreadable_repo_is_flagged_not_reported_empty(monkeypatch):
    from app.services import sync
    from app.services.github_client import GitHubError
    _repo(1)

    async def boom(name):
        raise GitHubError(401, "Bad credentials")

    monkeypatch.setattr(sync, "refresh_repo_meta", boom)
    try:
        asyncio.run(analyzer.analyze_repo(1, force=True))
        raise AssertionError("expected failure")
    except analyzer.AnalysisFailed as e:
        assert "Bad credentials" in str(e)
    row = db.one("SELECT analysis_status, analysis_error FROM repos WHERE id=1")
    assert row["analysis_status"] == "failed" and errors.explain(row["analysis_error"])["code"] == "github_unauthorized"


def test_issue_tabs_split_by_origin():
    from app.main import app
    from app.services import issue_manager
    _repo(1)
    ins = ("INSERT INTO issues (id, repo_id, repo_full_name, number, title, body, html_url, state, author, assignees, labels, "
           "comments, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    db.execute(ins, (1, 1, "me/r1", 1, "Login bug", "steps...", "https://github.com/me/r1/issues/1", "open", "alice", "[]", "[]", 0,
                     "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"))
    db.execute(ins, (2, 1, "me/r1", 2, "SQL injection", f"x <!-- {issue_manager.MARKER}abc -->", "https://github.com/me/r1/issues/2",
                     "open", "me", "[]", '["ai-audit"]', 0, "2026-01-02T00:00:00Z", "2026-01-02T00:00:00Z"))
    db.execute(ins, (3, 1, "me/r1", 3, "Missing license", "no marker", "https://github.com/me/r1/issues/3", "open", "me", "[]", "[]", 0,
                     "2026-01-03T00:00:00Z", "2026-01-03T00:00:00Z"))
    db.execute("INSERT INTO ai_issues (repo_id, repo_full_name, finding_id, title, status, issue_number, issue_url, created_at) "
               "VALUES (1,'me/r1',7,'Missing license','created',3,'https://github.com/me/r1/issues/3','2026-01-03T00:00:00Z')")
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        all_ = c.get("/api/issues").json()
        assert all_["origin_counts"] == {"all": 3, "ai": 2, "human": 1}
        assert {i["number"]: i["ai_created"] for i in all_["items"]} == {1: False, 2: True, 3: True}
        assert [i["number"] for i in c.get("/api/issues?origin=human").json()["items"]] == [1]
        ai = c.get("/api/issues?origin=ai").json()["items"]
        assert sorted(i["number"] for i in ai) == [2, 3] and next(i for i in ai if i["number"] == 3)["finding_id"] == 7


def test_health_overview_per_repository():
    from app.services import stats
    for i, (score, sec) in enumerate([(80.0, 90), (40.0, 20)], 1):
        _repo(i, "completed")
        db.execute("INSERT INTO analyses (repo_id, status, overall, production_readiness, scores, finished_at) VALUES "
                   "(?,?,?,?,?,?)", (i, "completed", score, 50, db.dumps({"security": sec}), "2026-01-01T00:00:00Z"))
        db.execute("INSERT INTO health_history (repo_id, recorded_at, overall) VALUES (?,?,?)", (i, "2026-01-01T00:00:00Z", score))
    all_ = stats.health_overview()
    assert all_["overall"] == 60.0 and all_["categories"]["security"] == 55.0
    assert [r["full_name"] for r in all_["repos"]] == ["me/r2", "me/r1"]  # least healthy first
    one = stats.health_overview(2)
    assert one["repo"]["full_name"] == "me/r2" and one["overall"] == 40.0 and one["categories"]["security"] == 20
    assert one["history"] == [{"day": "2026-01-01", "overall": 40.0}]
    assert stats.health_overview(999)["repo"] is None
