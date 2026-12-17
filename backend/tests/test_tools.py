"""CI monitoring, GitHub security alerts, suggested fixes, reports, cleanup and desktop notifications."""
import asyncio
import json

import pytest

from app import db
from app.analysis import analyzer
from app.services import ci, cleanup, desktop, fixes, notifications, reports, security_alerts, settings_store
from app.services.github_client import GitHubError


def run(c):
    return asyncio.run(c)


def add_repo(**kw):
    row = {"id": 1, "full_name": "me/demo", "owner": "me", "name": "demo", "private": 0, "fork": 0, "archived": 0,
           "is_owner": 1, "can_push": 1, "has_issues": 1, "default_branch": "main", "html_url": "https://github.com/me/demo",
           "pushed_at": "2026-12-01T00:00:00Z", "size_kb": 10, "description": "Demo", "license": "MIT"}
    row.update(kw)
    db.upsert("repos", row)
    return db.one("SELECT * FROM repos WHERE id=?", (row["id"],))


def gh_run(i, conclusion, sha="s1", branch="main", attempt=1):
    return {"id": i, "workflow_id": 7, "name": "CI", "run_number": i, "run_attempt": attempt, "event": "push",
            "head_branch": branch, "head_sha": sha, "status": "completed", "conclusion": conclusion,
            "html_url": f"https://github.com/me/demo/actions/runs/{i}", "actor": {"login": "me"},
            "created_at": "2099-01-01T00:00:0%dZ" % i, "updated_at": "2099-01-01T00:01:0%dZ" % i}


class FakeGH:
    def __init__(self, runs=None, alerts=None, errors=None):
        self.runs, self.alerts, self.errors = runs or [], alerts or {}, errors or {}

    async def get(self, url, **p):
        if url.endswith("/actions/runs"):
            return {"workflow_runs": self.runs}
        raise GitHubError(404, "nf", url)

    async def get_all(self, url, **p):
        for kind, ep in security_alerts.ENDPOINT.items():
            if url.endswith(ep):
                if kind in self.errors:
                    raise GitHubError(self.errors[kind], "x", url)
                return self.alerts.get(kind, [])
        return []


def test_ci_sync_stats_flaky_and_failure_notification(monkeypatch):
    repo = add_repo()
    gh = FakeGH(runs=[gh_run(1, "success", "a")])
    monkeypatch.setattr(ci, "github", gh)
    run(ci.sync_runs(repo))  # first sync: no notifications for history
    repo = db.one("SELECT * FROM repos WHERE id=1")
    gh.runs = [gh_run(3, "success", "b", attempt=2), gh_run(2, "failure", "b"), gh_run(1, "success", "a")]
    run(ci.sync_runs(repo))
    w = ci.workflow_stats(1, 36500)[0]
    assert w["runs"] == 3 and w["failed"] == 1 and w["success_rate"] == pytest.approx(66.7)
    assert w["flaky"] and w["flaky_commits"] == 1
    n = db.query("SELECT * FROM notifications WHERE event_type='ci_failed'")
    assert len(n) == 1 and n[0]["link"] == "/ci?run=2"
    run(ci.sync_runs(repo))  # same failure again: announced once
    assert db.scalar("SELECT COUNT(*) FROM notifications WHERE event_type='ci_failed'") == 1


def test_ci_actions_disabled_is_not_an_error(monkeypatch):
    repo = add_repo()

    class Off(FakeGH):
        async def get(self, url, **p):
            raise GitHubError(403, "Actions disabled", url)
    monkeypatch.setattr(ci, "github", Off())
    assert run(ci.sync_runs(repo)) == 0


SECRET_VALUE = "ghp_" + "x" * 36


def alerts():
    return {
        "dependabot": [{"number": 1, "state": "open", "html_url": "https://github.com/me/demo/security/dependabot/1",
                        "dependency": {"package": {"name": "lodash"}, "manifest_path": "package.json"},
                        "security_advisory": {"severity": "high", "summary": "Prototype pollution",
                                              "identifiers": [{"value": "CVE-2020-1"}]},
                        "security_vulnerability": {"vulnerable_version_range": "< 4.17.21",
                                                   "first_patched_version": {"identifier": "4.17.21"}}}],
        "secret_scanning": [{"number": 2, "state": "open", "secret": SECRET_VALUE,
                             "secret_type_display_name": "GitHub Personal Access Token",
                             "html_url": "https://github.com/me/demo/security/secret-scanning/2"}],
    }


def test_security_alerts_become_findings_without_secret_values(monkeypatch):
    repo = add_repo()
    monkeypatch.setattr(security_alerts, "github", FakeGH(alerts=alerts(), errors={"code_scanning": 403}))
    res = run(security_alerts.sync_alerts(repo))
    assert res["status"] == {"dependabot": "ok", "code_scanning": "no_access", "secret_scanning": "ok"}
    rows = db.query("SELECT * FROM findings WHERE source='github' ORDER BY id")
    assert [r["alert_kind"] for r in rows] == ["dependabot", "secret_scanning"]
    assert rows[0]["severity"] == "high" and "4.17.21" in rows[0]["solution"] and rows[0]["verified"] == 1
    assert rows[1]["severity"] == "critical"
    assert SECRET_VALUE not in json.dumps(db.query("SELECT * FROM findings"))


def test_alerts_resolve_when_closed_on_github_and_survive_analysis(monkeypatch):
    repo = add_repo()
    gh = FakeGH(alerts=alerts())
    monkeypatch.setattr(security_alerts, "github", gh)
    run(security_alerts.sync_alerts(repo))
    # An analysis that does not see these findings must not resolve them.
    analyzer.persist_findings(1, 1, [], ai_scope=set(), read_scope=set(), tree_paths=set())
    assert db.scalar("SELECT COUNT(*) FROM findings WHERE status='open'") == 2
    gh.alerts = {"dependabot": [{**alerts()["dependabot"][0], "state": "fixed"}], "secret_scanning": []}
    run(security_alerts.sync_alerts(db.one("SELECT * FROM repos WHERE id=1")))
    assert db.scalar("SELECT COUNT(*) FROM findings WHERE status='open'") == 0


def test_apply_edits_and_diff():
    src = "a = 1\nquery = 'SELECT ' + uid\nb = 2\n"
    out, problems = fixes.apply_edits(src, [{"find": "query = 'SELECT ' + uid\n", "replace": "query = ('SELECT ?', uid)\n"},
                                            {"find": "missing", "replace": "x"}, {"find": "= ", "replace": "x"}])
    assert "('SELECT ?', uid)" in out and len(problems) == 2
    d = fixes.unified_diff("src/app.py", src, out)
    assert d.startswith("diff --git a/src/app.py b/src/app.py") and "+query = ('SELECT ?', uid)" in d
    assert fixes.unified_diff("x", src, src) == ""


def test_fix_refuses_sensitive_files():
    add_repo()
    db.execute("INSERT INTO findings (id, repo_id, fingerprint, category, severity, title, file, status) VALUES "
               "(9, 1, 'f', 'security', 'high', 't', '.env', 'open')")
    with pytest.raises(fixes.FixError):
        run(fixes.suggest(9))


def test_report_markdown_and_html_escape():
    add_repo(description="<script>alert(1)</script>")
    db.execute("INSERT INTO findings (repo_id, fingerprint, category, severity, title, problem, file, line, status, "
               "source, verified, confidence) VALUES (1,'f','security','critical','SQL | injection <b>','p','a.py',3,"
               "'open','ai',1,0.9)")
    name, md = reports.build_markdown(1)
    assert name == "me-demo-report.md" and "SQL \\| injection" in md and "`a.py`:3" in md
    page = reports.markdown_to_html(md, "r")
    assert "<script>alert" not in page and "&lt;script&gt;" in page and "<td>SQL | injection &lt;b&gt;</td>" in page


def test_cleanup_flags_and_safe_delete_commands(monkeypatch):
    add_repo(pushed_at="2020-01-01T00:00:00Z", license=None, description="")

    class G:
        async def graphql(self, q, v):
            def node(name, date, merged=False, open_=0):
                return {"name": name, "target": {"committedDate": date, "author": {"name": "x", "user": None}},
                        "merged": {"nodes": [{"number": 1, "url": "u", "mergedAt": date}] if merged else []},
                        "open": {"totalCount": open_}, "branchProtectionRule": None}
            return {"repository": {"defaultBranchRef": {"name": "main"}, "refs": {"pageInfo": {"hasNextPage": False},
                    "nodes": [node("main", "2020-01-01T00:00:00Z"), node("feat/done", "2099-01-01T00:00:00Z", True),
                              node("old;rm -rf ~", "2020-01-01T00:00:00Z"), node("wip", "2020-01-01T00:00:00Z", open_=1)]}}}
    monkeypatch.setattr(cleanup, "github", G())
    ov = cleanup.repo_overview(365)
    assert [r["full_name"] for r in ov["inactive"]] == ["me/demo"] and ov["no_license"] and ov["no_description"]
    b = {x["name"]: x for x in run(cleanup.branches(1, 90))["branches"]}
    assert b["main"]["reasons"] == [] and b["feat/done"]["reasons"] == ["merged"]
    assert b["feat/done"]["delete_command"] == "git push origin --delete feat/done"
    assert b["old;rm -rf ~"]["reasons"] == ["stale"] and b["old;rm -rf ~"]["delete_command"] is None
    assert b["wip"]["reasons"] == []  # has an open PR


def test_desktop_notifications_follow_settings(monkeypatch):
    sent = []
    monkeypatch.setattr(desktop, "send", lambda t, b="", wait=False: sent.append(t))
    notifications.notify(title="low thing", event_type="system", priority="low", dedupe_key="a")
    notifications.notify(title="high thing", event_type="system", priority="high", dedupe_key="b")
    notifications.notify(title="high thing", event_type="system", priority="high", dedupe_key="b")  # duplicate
    assert sent == ["high thing"]
    settings_store.update("notifications", {"desktop_enabled": False})
    notifications.notify(title="critical", event_type="system", priority="critical", dedupe_key="c")
    assert sent == ["high thing"]


def test_desktop_text_is_passed_by_environment(monkeypatch):
    calls = []
    monkeypatch.setattr(desktop.subprocess, "run", lambda args, **kw: calls.append((args, kw["env"])))
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    evil = "$(Remove-Item C:\\ -Recurse)'; calc"
    desktop._run(evil, "body")
    args, env = calls[0]
    assert evil not in " ".join(args) and env["GHI_TOAST_TITLE"] == evil
