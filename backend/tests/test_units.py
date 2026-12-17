import asyncio

from app import db
from app.analysis import analyzer, dependencies
from app.services import commands, settings_store, stats, sync


def test_review_status():
    rv = lambda u, s, t: {"user": {"login": u}, "state": s, "submitted_at": t}
    assert sync._review_status([], []) == "review_pending"
    assert sync._review_status([rv("a", "APPROVED", "1")], []) == "approved"
    assert sync._review_status([rv("a", "CHANGES_REQUESTED", "1"), rv("a", "APPROVED", "2")], []) == "approved"
    assert sync._review_status([rv("a", "APPROVED", "1"), rv("b", "CHANGES_REQUESTED", "2")], []) == "changes_requested"
    assert sync._review_status([rv("a", "APPROVED", "1"), rv("a", "COMMENTED", "2")], []) == "approved"
    assert sync._review_status([rv("a", "APPROVED", "1")], ["b"]) == "review_pending"


def test_label_priority():
    assert sync.label_priority(["security"]) == "critical"
    assert sync.label_priority(["priority: high"]) == "high"
    assert sync.label_priority(["bug"]) == "high"
    assert sync.label_priority(["good first issue"]) == "low"
    assert sync.label_priority([]) == "medium"


def test_manifest_parsing():
    deps = dependencies.parse_manifests({
        "package.json": '{"dependencies": {"react": "^18.2.0", "local": "file:../x"}, "devDependencies": {"vite": "~5.0.1"}}',
        "requirements.txt": "fastapi>=0.110\nrequests==2.31.0  # http\n-e .\n",
        "pyproject.toml": '[project]\ndependencies = ["httpx>=0.27", "pydantic[email]>=2"]\n',
    })
    names = {d["name"]: d for d in deps}
    assert "local" not in names
    assert names["react"]["version"] == "18.2.0" and names["vite"]["dev"]
    assert names["requests"]["version"] == "2.31.0"
    assert names["pydantic"]["ecosystem"] == "PyPI"


def test_outdated_levels():
    assert dependencies._outdated({"version": "1.2.3", "latest": "2.0.0"}) == "major"
    assert dependencies._outdated({"version": "1.2.3", "latest": "1.3.0"}) == "minor"
    assert dependencies._outdated({"version": "1.2.3", "latest": "1.2.3"}) is None


def test_overall_ignores_missing_categories():
    assert analyzer.overall({"security": 80, "testing": None}) == 80.0
    assert analyzer.overall({}) == 0.0


def test_fingerprint_stable_across_word_order():
    assert analyzer._fp("security", "a.py", "SQL injection in login") == analyzer._fp("security", "a.py",
                                                                                     "login: SQL injection in")


def test_settings_validation():
    import pytest
    with pytest.raises(ValueError):
        settings_store.update("monitoring", {"frequency": "hourly"})
    with pytest.raises(ValueError):
        settings_store.update("automation", {"min_confidence": 2.0})
    with pytest.raises(ValueError):
        settings_store.update("automation", {"nope": 1})
    assert settings_store.update("monitoring", {"frequency": "6h"})["frequency"] == "6h"


def test_rule_parser_and_blocking():
    intent, parser = asyncio.run(commands.parse("Find all repositories with outdated dependencies"))
    assert parser == "rules" and intent["action"] == "outdated_dependencies"
    intent, _ = asyncio.run(commands.parse("Show all unanswered pull request comments"))
    assert intent["action"] == "unanswered_pr_comments"
    intent, _ = asyncio.run(commands.parse("Give me a weekly GitHub activity report"))
    assert intent["action"] == "activity_report" and intent["days"] == 7
    intent, _ = asyncio.run(commands.parse("execute rm -rf in powershell"))
    assert intent["action"] == "unsupported"


def test_contribution_streaks():
    from datetime import date, timedelta
    today = date.today()
    rows = [((today - timedelta(days=i)).isoformat(), 1) for i in range(1, 4)]  # yesterday and 2 days before
    rows += [((today - timedelta(days=i)).isoformat(), 2) for i in range(10, 16)]  # 6-day streak
    db.executemany("INSERT INTO contributions(date, count) VALUES (?,?)", rows)
    db.upsert("contribution_years", {"year": today.year, "total": 15}, key="year")
    c = stats.contributions(None)
    assert c["current_streak"] == 3 and c["longest_streak"] == 6
