"""User-configurable settings persisted in SQLite with typed defaults."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from .. import db

ANALYSIS_CATEGORIES = [
    "understanding", "architecture", "code_quality", "security", "documentation",
    "testing", "performance", "dependencies", "production_readiness", "market",
]

FINDING_CATEGORIES = ["security", "code_quality", "architecture", "performance", "dependencies", "documentation",
                      "testing", "configuration", "production_readiness", "maintainability"]
SEVERITIES = ["critical", "high", "medium", "low"]

DEFAULTS: dict[str, Any] = {
    "github": {
        "include_forks": True,
        "include_archived": True,
        "affiliation": ["owner", "collaborator", "organization_member"],
        "activity_poll_minutes": 30,       # issues / PRs / notifications refresh
        "track_external_prs": True,        # PRs I authored in repositories I don't own
        "sync_actions": True,              # GitHub Actions workflow runs (CI page)
        "sync_security_alerts": True,      # Dependabot, code scanning and secret scanning alerts → Findings
    },
    "gemini": {
        "model": "gemini-flash-latest",
        "temperature": 0.2,
        "max_requests_per_minute": 10,
        "monthly_token_budget": 0,          # 0 = unlimited
    },
    "monitoring": {
        "enabled": True,
        "frequency": "24h",                 # 6h | 12h | 24h | weekly | manual
        "auto_analyze_changed": True,
        "selected_repos": [],               # empty = all repositories
        "excluded_repos": [],
        "daily_insights": True,
    },
    "automation": {
        # Critical and High findings become GitHub issues automatically once verified; Medium is opt-in and
        # Low findings stay recommendations unless explicitly enabled.
        "auto_create_issues": True,
        "auto_severities": ["critical", "high"],
        # Security findings are filed whatever their severity (still verified, confidence-checked and owned-only).
        "auto_security_all": True,
        "min_confidence": 0.85,
        "only_owned_repos": True,
        "categories": FINDING_CATEGORIES,
        "labels": ["ai-audit"],
        "add_category_label": True,
        "max_issues_per_run": 5,
    },
    "notifications": {
        "min_finding_severity": "high",       # notify about new findings at or above this severity
        "analysis_completed": True,
        "analysis_failed": True,
        "issue_created": True,
        "issue_failed": True,
        "finding_resolved": True,
        "health_change": True,
        "health_change_threshold": 10,
        "new_issues": True,
        "pr_activity": True,
        "dependency_alerts": True,
        "ci_failures": True,
        "desktop_enabled": True,              # Windows toast / Linux notify-send
        "desktop_min_priority": "high",       # only notifications at or above this priority pop up
    },
    "privacy": {
        "ai_enabled": True,                  # master switch for sending content to Gemini
        "send_source_code": True,            # if false only metadata/structure/README are sent
        "include_private_repos_in_ai": True,
        "external_dependency_lookups": True, # query OSV / npm / PyPI with package names only
        "sensitive_patterns": [],            # extra glob patterns never read (treated as secrets)
        "excluded_paths": [],                # glob patterns excluded from analysis entirely
        "max_file_bytes": 60000,
        "max_context_chars": 160000,         # per repository analysis pass
    },
    "analysis": {
        "categories": ANALYSIS_CATEGORIES,
    },
}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for k, v in (override or {}).items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _merge(out[k], v)
        elif k in out:
            out[k] = v
    return out


def get_all() -> dict[str, Any]:
    stored = {r["key"]: db.loads(r["value"], {}) for r in db.query("SELECT key, value FROM settings")}
    return {section: _merge(defaults, stored.get(section, {})) for section, defaults in DEFAULTS.items()}


def get(section: str) -> dict[str, Any]:
    return get_all()[section]


def update(section: str, values: dict[str, Any]) -> dict[str, Any]:
    if section not in DEFAULTS:
        raise KeyError(section)
    current = get(section)
    for k, v in values.items():
        if k not in DEFAULTS[section]:
            raise ValueError(f"Unknown setting {section}.{k}")
        expected = type(DEFAULTS[section][k])
        if expected is float and isinstance(v, int):
            v = float(v)
        if not isinstance(v, expected) or (expected is int and isinstance(v, bool)):
            raise ValueError(f"Setting {section}.{k} must be {expected.__name__}")
        current[k] = v
    _validate(section, current)
    db.upsert("settings", {"key": section, "value": db.dumps(current)}, key="key")
    return current


def _validate(section: str, s: dict[str, Any]) -> None:
    if section == "monitoring" and s["frequency"] not in ("6h", "12h", "24h", "weekly", "manual"):
        raise ValueError("monitoring.frequency must be one of 6h, 12h, 24h, weekly, manual")
    if section == "automation":
        if not 0.5 <= s["min_confidence"] <= 1:
            raise ValueError("automation.min_confidence must be between 0.5 and 1")
        if any(x not in SEVERITIES for x in s["auto_severities"]):
            raise ValueError("automation.auto_severities contains an unknown severity")
        if any(x not in FINDING_CATEGORIES for x in s["categories"]):
            raise ValueError("automation.categories contains an unknown category")
        if any(not isinstance(l, str) or not 0 < len(l) <= 50 for l in s["labels"]):
            raise ValueError("automation.labels must be 1-50 characters each")
        if not 1 <= s["max_issues_per_run"] <= 25:
            raise ValueError("automation.max_issues_per_run must be between 1 and 25")
    if section == "notifications":
        if s["min_finding_severity"] not in SEVERITIES:
            raise ValueError("notifications.min_finding_severity is invalid")
        if s["desktop_min_priority"] not in SEVERITIES:
            raise ValueError("notifications.desktop_min_priority is invalid")
        if not 1 <= s["health_change_threshold"] <= 50:
            raise ValueError("notifications.health_change_threshold must be between 1 and 50")
    if section == "github" and not 5 <= s["activity_poll_minutes"] <= 1440:
        raise ValueError("github.activity_poll_minutes must be between 5 and 1440")
    if section == "gemini":
        if not 0 <= s["temperature"] <= 1:
            raise ValueError("gemini.temperature must be between 0 and 1")
        if not 1 <= s["max_requests_per_minute"] <= 1000:
            raise ValueError("gemini.max_requests_per_minute must be between 1 and 1000")
    if section == "privacy":
        if not 2000 <= s["max_file_bytes"] <= 500000:
            raise ValueError("privacy.max_file_bytes must be between 2000 and 500000")
        if not 20000 <= s["max_context_chars"] <= 1500000:
            raise ValueError("privacy.max_context_chars must be between 20000 and 1500000")
