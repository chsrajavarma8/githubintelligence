"""GitHub's own security alerts (Dependabot, code scanning, secret scanning) merged into Findings.

Alerts are stored as findings with source='github' and verified=1: GitHub already confirmed them, so they skip
AI evidence verification. The analysis pipeline never resolves them; their state follows GitHub's alert state.
Secret values returned by the secret scanning API are never stored or shown.
"""
from __future__ import annotations

import json
from typing import Any

from .. import db
from .github_client import GitHubError, github
from .notifications import notify
from . import settings_store

KINDS = ("dependabot", "code_scanning", "secret_scanning")
ENDPOINT = {"dependabot": "dependabot/alerts", "code_scanning": "code-scanning/alerts",
            "secret_scanning": "secret-scanning/alerts"}
OPEN_STATES = {"open"}


def _sev(v: str | None) -> str:
    v = (v or "").lower()
    return {"critical": "critical", "high": "high", "error": "high", "moderate": "medium", "medium": "medium",
            "warning": "medium", "low": "low", "note": "low"}.get(v, "medium")


def _dependabot(a: dict) -> dict:
    adv, vuln, dep = a.get("security_advisory") or {}, a.get("security_vulnerability") or {}, a.get("dependency") or {}
    pkg = (vuln.get("package") or dep.get("package") or {}).get("name", "package")
    patched = (vuln.get("first_patched_version") or {}).get("identifier")
    ids = ", ".join(i.get("value", "") for i in adv.get("identifiers", [])[:3])
    return {
        "category": "dependencies", "severity": _sev(adv.get("severity") or vuln.get("severity")),
        "title": f"Vulnerable dependency {pkg}: {adv.get('summary') or 'security advisory'}"[:250],
        "problem": (adv.get("description") or adv.get("summary") or "")[:4000],
        "why": f"Dependabot alert ({ids}). Affected versions: {vuln.get('vulnerable_version_range') or 'see advisory'}.",
        "file": dep.get("manifest_path"), "line": None,
        "solution": f"Upgrade {pkg} to {patched} or later." if patched else
                    f"No patched version of {pkg} is published yet: follow the advisory's workaround or replace it.",
        "evidence": f"{pkg} {vuln.get('vulnerable_version_range') or ''}".strip(),
    }


def _code_scanning(a: dict) -> dict:
    rule, inst = a.get("rule") or {}, a.get("most_recent_instance") or {}
    loc = inst.get("location") or {}
    tool = (a.get("tool") or {}).get("name", "code scanning")
    return {
        "category": "security", "severity": _sev(rule.get("security_severity_level") or rule.get("severity")),
        "title": f"{rule.get('description') or rule.get('name') or 'Code scanning alert'}"[:250],
        "problem": ((inst.get("message") or {}).get("text") or rule.get("full_description") or "")[:4000],
        "why": f"Reported by {tool} (rule {rule.get('id') or rule.get('name')}).",
        "file": loc.get("path"), "line": loc.get("start_line"),
        "solution": (rule.get("help") or "See the alert on GitHub for the recommended fix.")[:4000],
        "evidence": f"{loc.get('path')}:{loc.get('start_line')}" if loc.get("path") else "",
    }


def _secret_scanning(a: dict) -> dict:
    kind = a.get("secret_type_display_name") or a.get("secret_type") or "secret"
    return {  # a["secret"] holds the value: deliberately ignored
        "category": "security", "severity": "critical",
        "title": f"Exposed {kind} detected by GitHub secret scanning"[:250],
        "problem": f"GitHub found a {kind} committed to this repository.",
        "why": "Anyone with read access to the repository or its history can use the credential.",
        "file": None, "line": None,
        "solution": "Revoke and rotate the credential at its provider first, then remove it from the code and history, "
                    "and close the alert on GitHub.",
        "evidence": f"{kind} (value hidden)",
    }


MAP = {"dependabot": _dependabot, "code_scanning": _code_scanning, "secret_scanning": _secret_scanning}


async def sync_alerts(repo: dict) -> dict[str, Any]:
    """Fetch the three alert types for one repository. Missing access or a disabled feature is recorded, not raised."""
    if not settings_store.get("github")["sync_security_alerts"]:
        return {}
    initial = repo.get("alerts_synced_at") is None
    status: dict[str, str] = {}
    now = db.now_iso()
    added = 0
    for kind in KINDS:
        try:
            alerts = await github.get_all(f"/repos/{repo['full_name']}/{ENDPOINT[kind]}", max_pages=5,
                                          **({"state": "open"} if kind != "dependabot" else {}))
        except GitHubError as e:
            status[kind] = "disabled" if e.status == 404 else "no_access" if e.status in (401, 403) else "error"
            continue
        status[kind] = "ok"
        seen = set()
        for a in alerts:
            fp = f"gh:{kind}:{a['number']}"
            seen.add(fp)
            f = MAP[kind](a)
            state = "open" if a.get("state") in OPEN_STATES else "resolved"
            prior = db.one("SELECT id, status FROM findings WHERE repo_id=? AND fingerprint=?", (repo["id"], fp))
            if prior:
                if prior["status"] == "dismissed":
                    continue
                db.execute("UPDATE findings SET severity=?, title=?, problem=?, why=?, file=?, line=?, solution=?, "
                           "evidence=?, status=?, last_seen=?, resolved_at=CASE WHEN ?='resolved' THEN "
                           "COALESCE(resolved_at, ?) ELSE NULL END WHERE id=?",
                           (f["severity"], f["title"], f["problem"], f["why"], f["file"], f["line"], f["solution"],
                            f["evidence"], state, now, state, now, prior["id"]))
                continue
            cur = db.execute(
                "INSERT INTO findings (repo_id, fingerprint, category, severity, title, problem, why, file, line, "
                "solution, benefit, complexity, confidence, source, verified, status, first_seen, last_seen, evidence, "
                "external_url, alert_kind, resolved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1.0,'github',1,?,?,?,?,?,?,?)",
                (repo["id"], fp, f["category"], f["severity"], f["title"], f["problem"], f["why"], f["file"], f["line"],
                 f["solution"], "Closes a vulnerability that GitHub has confirmed.", "low", state, now, now,
                 f["evidence"], a.get("html_url"), kind, now if state == "resolved" else None))
            if state == "open":
                added += 1
                if not initial:
                    notify(title=f"GitHub alert: {f['title']}", event_type="security", repo=repo["full_name"],
                           repo_id=repo["id"], finding_id=cur.lastrowid, finding_title=f["title"],
                           priority=f["severity"], url=a.get("html_url"), dedupe_key=f"gh-alert:{repo['id']}:{fp}")
        # Open alerts that GitHub no longer lists as open were fixed or dismissed there.
        if kind != "dependabot":  # dependabot returns every state, handled above
            keep = f" AND fingerprint NOT IN ({','.join('?' * len(seen))})" if seen else ""
            db.execute("UPDATE findings SET status='resolved', resolved_at=? WHERE repo_id=? AND alert_kind=? AND "
                       f"status='open'{keep}", (now, repo["id"], kind, *seen))
    db.execute("UPDATE repos SET alerts_synced_at=?, alerts_status=? WHERE id=?", (now, json.dumps(status), repo["id"]))
    return {"status": status, "new": added}


def overview() -> dict[str, Any]:
    rows = db.query("SELECT alert_kind, severity, COUNT(*) n FROM findings WHERE source='github' AND status='open' "
                    "GROUP BY alert_kind, severity")
    by_kind: dict[str, dict[str, int]] = {k: {} for k in KINDS}
    for r in rows:
        by_kind.setdefault(r["alert_kind"], {})[r["severity"]] = r["n"]
    access = {k: {"ok": 0, "disabled": 0, "no_access": 0} for k in KINDS}
    for r in db.query("SELECT alerts_status FROM repos WHERE alerts_status IS NOT NULL"):
        for k, v in (db.loads(r["alerts_status"], {}) or {}).items():
            if k in access and v in access[k]:
                access[k][v] += 1
    return {"open": sum(r["n"] for r in rows), "by_kind": by_kind, "access": access}
