"""Repository analysis pipeline.

  collect (tree, facts, files; local secret scan + redaction)
    → dependency analysis (manifests, OSV, registries)
    → static findings (deterministic, verified)
    → AI pass 1: understanding + architecture         (skipped if unchanged in incremental mode)
    → AI pass 2: chunked code review                   (only changed files in incremental mode)
    → evidence verification of AI findings against the fetched code
    → scoring (deterministic where possible, AI where judgement is needed)
    → AI pass 3: synthesis, production readiness, roadmap
    → optional market analysis
    → persistence, history, notifications, automatic issues
"""
from __future__ import annotations

import difflib
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .. import db, security
from ..config import ANALYZER_VERSION
from ..services import audit, issue_manager, settings_store
from ..services.gemini import AIError, AIUnavailable, gemini
from ..services.github_client import GitHubError, github
from ..services.jobs import Job
from ..services.notifications import notify
from . import collector, dependencies, prompts
from .schemas import ChunkReview, MarketAnalysis, OverviewResponse, Synthesis

log = logging.getLogger("ghi.analyzer")

SEV_PENALTY = {"critical": 35, "high": 18, "medium": 7, "low": 2}
WEIGHTS = {"code_quality": 15, "security": 20, "documentation": 10, "dependencies": 10, "testing": 15,
           "maintenance": 10, "architecture": 10, "activity": 5, "performance": 5}
CHUNK_CHARS = 60000
ENV_RX = re.compile(r"process\.env|os\.environ|os\.getenv|getenv\(|import\.meta\.env|ENV\[")


class AnalysisFailed(Exception):
    pass


def _fp(category: str, file: str | None, title: str) -> str:
    words = sorted(set(re.findall(r"[a-z0-9]{3,}", title.lower())))[:8]
    return hashlib.sha1(f"{category}|{file or ''}|{' '.join(words)}".encode()).hexdigest()[:16]


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _age_days(ts: str | None) -> float | None:
    if not ts:
        return None
    return (datetime.now(timezone.utc) - datetime.fromisoformat(ts.replace("Z", "+00:00"))).total_seconds() / 86400


# ---------------------------------------------------------------------------
# Static findings
# ---------------------------------------------------------------------------
def static_findings(repo: dict, c: collector.Collected, deps: dict, env_used: bool) -> list[dict]:
    out: list[dict] = []
    facts = c.facts

    def add(category, severity, title, problem, why, file, line, solution, benefit, complexity, evidence=""):
        out.append({"category": category, "severity": severity, "title": title, "problem": problem, "why": why,
                    "file": file, "line": line, "solution": solution, "benefit": benefit, "complexity": complexity,
                    "confidence": 1.0, "source": "static", "verified": 1, "evidence": evidence})

    for h in c.secret_hits:
        add("security", "critical", f"Hardcoded {h['kind']} in {h['file']}",
            f"A value matching the pattern of a {h['kind']} is committed in {h['file']} at line {h['line']}. "
            "The value is not shown here.",
            "Anyone with read access to the repository or its history can use the credential.",
            h["file"], h["line"],
            "Revoke and rotate the credential, move it to an environment variable or secret manager, and purge it "
            "from git history (git filter-repo or BFG).",
            "Removes a direct path to account or infrastructure compromise.", "low",
            f"Secret scanner matched the {h['kind']} pattern at {h['file']}:{h['line']}. The value is withheld.")
    for p in facts["sensitive_files"][:10]:
        add("security", "high" if repo["private"] else "critical", f"Sensitive file committed: {p}",
            f"The file {p} matches a pattern for credentials or private data and is tracked in git. "
            "Its content was not read.",
            "Credential and environment files in version control are a common source of leaked secrets.",
            p, 0, f"Remove {p} from the repository, add it to .gitignore, rotate anything it contained, and commit a "
                  "template such as .env.example instead.",
            "Prevents accidental credential exposure.", "low",
            f"{p} is present in the repository tree at the analysed commit (content not read).")
    for d in deps.get("vulnerable", []):
        worst = max((v.get("severity", "high") for v in d["vulns"]), key=lambda s: SEV_PENALTY.get(s, 0))
        ids = ", ".join(v["id"] for v in d["vulns"][:4])
        fixed = sorted({x for v in d["vulns"] for x in v.get("fixed_in", [])})
        add("dependencies", worst if worst in SEV_PENALTY else "high",
            f"Vulnerable dependency: {d['name']} {d.get('version') or ''}".strip(),
            f"{d['name']} {d.get('version')} ({d['ecosystem']}) has {len(d['vulns'])} known vulnerabilit"
            f"{'y' if len(d['vulns']) == 1 else 'ies'}: {ids}.",
            "Known vulnerabilities in dependencies are routinely exploited by automated scanners.",
            d["manifest"], 0,
            f"Upgrade {d['name']}" + (f" to a fixed version ({', '.join(fixed[:3])})" if fixed else "") +
            " after checking the changelog and running the test suite.",
            "Closes publicly known security holes.", "low",
            f"{d['manifest']} declares {d['name']} {d.get('version') or ''}; OSV.dev advisories: {ids}.")
    for d in deps.get("deprecated", [])[:10]:
        add("dependencies", "medium", f"Deprecated dependency: {d['name']}",
            f"{d['name']} is deprecated: {d['reason']}", "Deprecated packages stop receiving security fixes.",
            d["manifest"], 0, f"Replace {d['name']} with its maintained successor.",
            "Keeps the dependency tree supported.", "medium",
            f"{d['manifest']} declares {d['name']}. Registry/deprecation note: {d['reason']}")
    major = [o for o in deps.get("outdated", []) if o["level"] == "major"]
    if len(major) >= 3:
        add("dependencies", "low", f"{len(major)} dependencies are a major version behind",
            "Outdated: " + ", ".join(f"{o['name']} {o['current']}→{o['latest']}" for o in major[:12]),
            "Large version gaps make future upgrades and security patches harder.",
            major[0]["manifest"], 0, "Plan incremental upgrades, one major version at a time, with tests.",
            "Lower upgrade risk and access to fixes.", "medium",
            "Latest registry versions: " + ", ".join(f"{o['name']} {o['current']}→{o['latest']}" for o in major[:12]))

    docs = facts["docs"]
    if not docs["readme"]:
        add("documentation", "high", "Missing README", "The repository has no README file.",
            "Without a README nobody can tell what the project does or how to run it.", None, 0,
            "Add a README with purpose, installation, configuration, usage and license sections.",
            "Makes the project usable and discoverable.", "low",
            "No README.* file exists at the repository root or in docs/.")
    if not docs["license"] and not repo["private"] and not repo["fork"]:
        add("documentation", "medium", "Missing LICENSE", "The public repository has no license file.",
            "Without a license others have no legal right to use or contribute to the code.", None, 0,
            "Choose a license (for example MIT or Apache-2.0) and add a LICENSE file.",
            "Enables legal reuse and contributions.", "trivial",
            "No LICENSE/COPYING file in the repository tree, and the repository is public.")
    if facts["source_files"] >= 5 and facts["testing"]["test_files"] == 0:
        add("testing", "medium", "No automated tests",
            f"No test files were found among {facts['source_files']} source files.",
            "Changes cannot be verified automatically, so regressions reach users.", None, 0,
            "Add a test framework and start with tests for the core modules and API endpoints.",
            "Catches regressions before release.", "medium",
            f"{facts['source_files']} source files; 0 files match test naming conventions (test_*, *.test.*, *_test.*, tests/).")
    if facts["source_files"] >= 5 and not facts["ci"]["workflows"] and not facts["ci"]["other"]:
        add("testing", "low", "No CI configuration", "No continuous integration configuration was found.",
            "Builds and tests are not verified on every change.", None, 0,
            "Add a GitHub Actions workflow that installs dependencies, builds and runs the tests.",
            "Automatic verification of every push and pull request.", "low",
            "No .github/workflows/*.yml and no other CI configuration file in the repository tree.")
    if env_used and not docs["env_example"]:
        add("documentation", "low", "Environment variables are undocumented",
            "The code reads environment variables but there is no .env.example or equivalent template.",
            "New contributors and deployments cannot know which configuration is required.", None, 0,
            "Commit a .env.example listing every variable with a placeholder value and a comment.",
            "Faster setup and fewer misconfigured deployments.", "trivial",
            "Source files read environment variables (os.environ / process.env / getenv); no .env.example found.")
    for lf in facts["large_files"][:5]:
        if lf["size"] > 5_000_000:
            add("performance", "low", f"Large file in repository: {lf['path']}",
                f"{lf['path']} is {lf['size'] / 1_000_000:.1f} MB.",
                "Large binaries bloat clones and CI times.", lf["path"], 0,
                "Move large assets to Git LFS, a release artifact or external storage.",
                "Faster clones and builds.", "low", f"{lf['path']}: {lf['size']:,} bytes in the git tree.")
    return out


# ---------------------------------------------------------------------------
# AI finding verification
# ---------------------------------------------------------------------------
def verify_ai_findings(raw: list[dict], c: collector.Collected, tree_paths: set[str]) -> list[dict]:
    out = []
    for f in raw:
        path = (f.get("file") or "").strip().lstrip("./")
        if path and path not in tree_paths:
            continue  # refers to a file that does not exist: hallucination, dropped
        text = c.raw_text.get(path, "")
        ev = _norm_ws(f.get("evidence") or "")
        verified = False
        line = f.get("line") or 0
        if ev and text and len(ev) >= 6:
            # Evidence may legitimately contain the redaction marker; compare against redacted text too.
            red = c.review_files.get(path) or c.overview_files.get(path) or ""
            for candidate in (text, red):
                lines = candidate.splitlines()
                for i, l in enumerate(lines, 1):
                    if ev in _norm_ws(l) or (len(ev) > 30 and _norm_ws(l) and _norm_ws(l) in ev):
                        verified, line = True, i
                        break
                if not verified and ev in _norm_ws(candidate):
                    verified = True
                if verified:
                    break
        conf = float(f.get("confidence") or 0)
        if not verified:
            conf = min(conf, 0.6)
        out.append({"category": f["category"], "severity": f["severity"],
                    "title": security.scrub(f["title"])[:200], "problem": security.scrub(f["problem"]),
                    "why": security.scrub(f.get("why_it_matters", "")), "file": path or None, "line": line,
                    "solution": security.scrub(f.get("solution", "")), "benefit": f.get("expected_benefit", ""),
                    "complexity": f.get("complexity"), "confidence": round(conf, 2), "source": "ai",
                    "verified": int(verified), "evidence": security.redact_secrets(f.get("evidence") or "")[0][:1500]})
    return out


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def doc_score(facts: dict, readme: str | None) -> int:
    d = facts["docs"]
    r = (readme or "").lower()
    s = 0
    s += 25 if d["readme"] else 0
    s += 10 if len(r) > 1500 else (5 if len(r) > 400 else 0)
    s += 10 if re.search(r"install|getting started|setup|quick ?start", r) else 0
    s += 5 if re.search(r"usage|example|how to", r) else 0
    s += 10 if d["env_example"] or re.search(r"environment variable|\.env", r) else 0
    s += 10 if d["license"] else 0
    s += 7 if d["contributing"] else 0
    s += 5 if d["changelog"] else 0
    s += 8 if d["api_spec"] or d["docs_dir"] or re.search(r"\bapi\b.*(reference|endpoint|docs)", r) else 0
    s += 10 if re.search(r"deploy|docker|production", r) else 0
    return min(100, s)


def test_score(facts: dict, workflows: dict[str, str]) -> int:
    t = facts["testing"]
    if facts["source_files"] == 0:
        return 0
    s = 40 if t["test_files"] else 0
    s += min(25, int(t["test_ratio"] * 50))
    s += 20 if (facts["ci"]["workflows"] or facts["ci"]["other"]) else 0
    if any(re.search(r"\b(test|pytest|jest|vitest|mocha|go test|cargo test|mvn|gradle)\b", w, re.I)
           for w in workflows.values()):
        s += 15
    return min(100, s)


def dep_score(deps: dict) -> int | None:
    if not deps.get("total"):
        return None
    s = 100.0
    for v in deps["vulnerable"]:
        worst = max((x.get("severity", "high") for x in v["vulns"]), key=lambda x: SEV_PENALTY.get(x, 0))
        s -= {"critical": 25, "high": 15, "medium": 8, "low": 3}.get(worst, 10)
    s -= min(30, 3 * len([o for o in deps["outdated"] if o["level"] == "major"]))
    s -= min(10, 1 * len([o for o in deps["outdated"] if o["level"] == "minor"]))
    s -= min(15, 5 * len(deps["deprecated"]))
    s -= min(10, 5 * len(deps["conflicts"]))
    return max(0, round(s))


def maintenance_score(repo: dict, open_issue_ages: list[float]) -> int:
    age = _age_days(repo.get("last_commit_at") or repo.get("pushed_at"))
    if age is None:
        base = 20
    else:
        base = 100 if age <= 30 else 85 if age <= 90 else 70 if age <= 180 else 50 if age <= 365 else 25
    if open_issue_ages:
        stale = len([a for a in open_issue_ages if a > 90]) / len(open_issue_ages)
        base -= round(stale * 20)
    if repo["archived"]:
        base = min(base, 40)
    return max(0, base)


def security_score(findings: list[dict], ai_score: float | None) -> int:
    s = 100.0
    for f in findings:
        if f["category"] == "security" or (f["category"] == "dependencies" and f["title"].startswith("Vulnerable")):
            weight = 1.0 if f["verified"] else 0.4
            s -= SEV_PENALTY.get(f["severity"], 0) * weight
    s = max(0.0, s)
    if ai_score is not None:
        s = 0.65 * s + 0.35 * ai_score
    return round(s)


def overall(scores: dict[str, int | None]) -> float:
    num = sum(WEIGHTS[k] * v for k, v in scores.items() if k in WEIGHTS and v is not None)
    den = sum(WEIGHTS[k] for k, v in scores.items() if k in WEIGHTS and v is not None)
    return round(num / den, 1) if den else 0.0


def readiness_score(items: list[dict], scores: dict) -> int:
    val = {"ready": 1.0, "partial": 0.5, "missing": 0.0, "unknown": 0.25}
    a = (sum(val[i["status"]] for i in items) / len(items) * 100) if items else None
    support = [scores.get(k) for k in ("security", "testing", "documentation") if scores.get(k) is not None]
    b = sum(support) / len(support) if support else None
    parts = [x for x in (a, b) if x is not None]
    return round(sum(parts) / len(parts)) if parts else 0


def static_readiness(facts: dict, scores: dict) -> list[dict]:
    d = facts["deployment"]

    def st(cond_ready, cond_partial=False):
        return "ready" if cond_ready else "partial" if cond_partial else "missing"

    return [
        {"area": "environment_configuration", "status": st(bool(facts["docs"]["env_example"])), "note": "Based on presence of an environment template."},
        {"area": "error_handling", "status": "unknown", "note": "Requires AI code review."},
        {"area": "security", "status": st((scores.get("security") or 0) >= 80, (scores.get("security") or 0) >= 50), "note": "From security score."},
        {"area": "logging", "status": "unknown", "note": "Requires AI code review."},
        {"area": "monitoring", "status": "unknown", "note": "Requires AI code review."},
        {"area": "scalability", "status": "unknown", "note": "Requires AI code review."},
        {"area": "testing", "status": st((scores.get("testing") or 0) >= 70, (scores.get("testing") or 0) >= 30), "note": "From test files and CI."},
        {"area": "deployment", "status": st(bool(d["dockerfile"] or d["platform"] or d["k8s"])), "note": "Dockerfile / platform config."},
        {"area": "documentation", "status": st((scores.get("documentation") or 0) >= 70, (scores.get("documentation") or 0) >= 35), "note": "From documentation checklist."},
        {"area": "maintenance", "status": st((scores.get("maintenance") or 0) >= 70, (scores.get("maintenance") or 0) >= 40), "note": "From commit recency and issue staleness."},
    ]


def static_roadmap(findings: list[dict]) -> list[dict]:
    rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    items = sorted(findings, key=lambda f: (rank.get(f["severity"], 9), -(f.get("confidence") or 0)))[:15]
    return [{"title": f["title"], "priority": f["severity"], "category": f["category"], "problem": f["problem"],
             "why_it_matters": f.get("why", ""), "affected": f.get("file") or "Repository",
             "solution": f.get("solution", ""), "expected_benefit": f.get("benefit", ""),
             "complexity": f.get("complexity") or "medium",
             "term": "short" if f["severity"] in ("critical", "high") or f.get("complexity") in ("trivial", "low")
             else "long"} for f in items]


# ---------------------------------------------------------------------------
# Persistence of findings
# ---------------------------------------------------------------------------
def persist_findings(repo_id: int, analysis_id: int, findings: list[dict], *, ai_scope: set[str],
                     read_scope: set[str], tree_paths: set[str]) -> tuple[list[dict], list[dict]]:
    """Upsert findings and resolve the ones that disappeared. Returns (new_rows, resolved_rows).

    A previously open finding is only resolved if this run could have seen it again: AI findings in files that still
    exist but were not reviewed this run (incremental mode, failed chunk, outside budget) and secret findings in files
    that were not read are carried over unchanged."""
    now = db.now_iso()
    # GitHub security alerts (source='github') follow GitHub's alert state and are never resolved by an analysis.
    existing = db.query("SELECT * FROM findings WHERE repo_id=? AND status='open' AND COALESCE(source,'')!='github'",
                        (repo_id,))
    by_fp = {e["fingerprint"]: e for e in existing}
    seen: set[str] = set()
    new_rows: list[dict] = []
    for f in findings:
        fp = _fp(f["category"], f.get("file"), f["title"])
        if fp not in by_fp:  # AI wording drifts between runs: match by similarity within the same file/category
            for e in existing:
                if e["category"] == f["category"] and e["file"] == f.get("file") and e["fingerprint"] not in seen and \
                        difflib.SequenceMatcher(None, e["title"].lower(), f["title"].lower()).ratio() >= 0.72:
                    fp = e["fingerprint"]
                    break
        f["fingerprint"] = fp
        if fp in seen:
            continue
        seen.add(fp)
        prior = db.one("SELECT id, status FROM findings WHERE repo_id=? AND fingerprint=?", (repo_id, fp))
        if prior and prior["status"] == "dismissed":
            continue  # the user dismissed this finding; keep it dismissed
        if prior:
            db.execute(
                "UPDATE findings SET category=?, severity=?, title=?, problem=?, why=?, file=?, line=?, solution=?, "
                "benefit=?, complexity=?, confidence=?, source=?, verified=?, status='open', last_seen=?, "
                "resolved_at=NULL, analysis_id=?, evidence=? WHERE id=?",
                (f["category"], f["severity"], f["title"], f["problem"], f.get("why"), f.get("file"), f.get("line"),
                 f.get("solution"), f.get("benefit"), f.get("complexity"), f.get("confidence"), f["source"],
                 f["verified"], now, analysis_id, f.get("evidence"), prior["id"]))
            if prior["status"] != "open":
                new_rows.append({**f, "id": prior["id"]})
        else:
            cur = db.execute(
                "INSERT INTO findings (repo_id, fingerprint, category, severity, title, problem, why, file, line, "
                "solution, benefit, complexity, confidence, source, verified, status, first_seen, last_seen, "
                "analysis_id, evidence) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'open',?,?,?,?)",
                (repo_id, fp, f["category"], f["severity"], f["title"], f["problem"], f.get("why"), f.get("file"),
                 f.get("line"), f.get("solution"), f.get("benefit"), f.get("complexity"), f.get("confidence"),
                 f["source"], f["verified"], now, now, analysis_id, f.get("evidence")))
            new_rows.append({**f, "id": cur.lastrowid})
    resolved_rows: list[dict] = []
    for e in existing:
        if e["fingerprint"] in seen:
            continue
        still_exists = bool(e["file"]) and e["file"] in tree_paths
        unseen_ai = e["source"] == "ai" and still_exists and e["file"] not in ai_scope
        unseen_secret = e["title"].startswith("Hardcoded ") and still_exists and e["file"] not in read_scope
        if unseen_ai or unseen_secret:
            db.execute("UPDATE findings SET last_seen=? WHERE id=?", (now, e["id"]))  # carried over
            continue
        db.execute("UPDATE findings SET status='resolved', resolved_at=? WHERE id=?", (now, e["id"]))
        resolved_rows.append(e)
    return new_rows, resolved_rows


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
async def _changed_files(repo: dict, base: str, head: str) -> tuple[set[str], set[str]] | None:
    try:
        cmp = await github.get(f"/repos/{repo['full_name']}/compare/{base}...{head}")
    except GitHubError:
        return None
    files = cmp.get("files") or []
    if len(files) >= 300:  # GitHub truncates at 300; fall back to full analysis
        return None
    changed = {f["filename"] for f in files if f["status"] != "removed"}
    removed = {f["filename"] for f in files if f["status"] == "removed"}
    removed |= {f["previous_filename"] for f in files if f.get("previous_filename")}
    return changed, removed


async def analyze_repo(repo_id: int, job: Job | None = None, *, force: bool = False,
                       include_market: bool | None = None) -> dict[str, Any]:
    from ..services import sync

    repo = db.one("SELECT * FROM repos WHERE id=?", (repo_id,))
    if not repo:
        raise AnalysisFailed("Repository not found")
    name = repo["full_name"]

    def step(msg: str, p: float | None = None) -> None:
        if job:
            job.update(message=f"{name}: {msg}", progress=p)

    step("refreshing metadata", 0.02)
    meta_error: GitHubError | None = None
    try:
        await sync.refresh_repo_meta(name)
        repo = db.one("SELECT * FROM repos WHERE id=?", (repo_id,))
    except GitHubError as e:
        meta_error = e
        log.warning("Metadata refresh failed for %s: %s", name, e)

    prev = db.decode(db.one("SELECT * FROM analyses WHERE repo_id=? AND status IN ('completed','partial') "
                            "ORDER BY id DESC LIMIT 1", (repo_id,)), "report", "scores", "facts")
    head = repo["head_sha"]
    if not force and prev and head and prev["head_sha"] == head and prev["analyzer_version"] == ANALYZER_VERSION:
        db.execute("UPDATE repos SET analysis_status=? WHERE id=?", (prev["status"], repo_id))
        return {"status": "up_to_date", "analysis_id": prev["id"]}

    privacy = settings_store.get("privacy")
    categories = set(settings_store.get("analysis")["categories"])
    ai_ok, ai_reason = True, ""
    if not privacy["ai_enabled"]:
        ai_ok, ai_reason = False, "AI analysis disabled in privacy settings"
    elif not gemini.configured:
        ai_ok, ai_reason = False, "Gemini API key not configured"
    elif repo["private"] and not privacy["include_private_repos_in_ai"]:
        ai_ok, ai_reason = False, "Private repositories are excluded from AI analysis"
    model = settings_store.get("gemini")["model"]

    cur = db.execute("INSERT INTO analyses (repo_id, status, head_sha, analyzer_version, model, started_at) "
                     "VALUES (?,?,?,?,?,?)", (repo_id, "running", head, ANALYZER_VERSION, model if ai_ok else None,
                                                db.now_iso()))
    analysis_id = cur.lastrowid
    db.execute("UPDATE repos SET analysis_status='running', analysis_error=NULL WHERE id=?", (repo_id,))
    tokens_before = db.scalar("SELECT COALESCE(SUM(total_tokens),0) FROM ai_usage")
    errors: list[str] = []

    try:
        if not head and meta_error is not None:
            # Without metadata we cannot tell an empty repository from an unreadable one: fail (and flag) honestly.
            raise meta_error
        if not head:
            report = {"empty": True, "note": "The repository has no commits on its default branch.", "errors": []}
            scores = {"maintenance": 0, "activity": 0}
            _finish(repo, analysis_id, "completed", "metadata", scores, 0.0, 0, report, {}, 0, 0, 0, 0)
            return {"status": "completed", "analysis_id": analysis_id, "empty": True}

        # ---- incremental detection -------------------------------------------------
        mode, only, changed, removed = "full", None, None, set()
        if prev and not force and prev["head_sha"] and prev["analyzer_version"] == ANALYZER_VERSION:
            diff = await _changed_files(repo, prev["head_sha"], head)
            if diff is not None:
                changed, removed = diff
                mode, only = "incremental", changed

        step("reading repository", 0.08)
        c = await collector.collect(repo["owner"], repo["name"], head, privacy, only=only)
        tree_paths = {f.path for f in c.tree}
        facts = c.facts
        facts["redactions"] = c.redactions
        facts["sensitive_files_skipped"] = len(c.skipped_sensitive)
        if mode == "incremental":
            facts["changed_files"] = sorted(changed)[:200] if changed else []
            facts["removed_files"] = sorted(removed)[:200]

        # Lockfile versions (local parsing only).
        lock_versions: dict[str, str] = {}
        pkg_lock = next((f for f in c.tree if f.path == "package-lock.json" and f.size < 4_000_000), None)
        if pkg_lock and privacy["external_dependency_lookups"]:
            lock_text = (await collector.fetch_files(repo["owner"], repo["name"], head, [pkg_lock.path])).get(
                pkg_lock.path, "")
            lock_versions = dependencies.lock_versions_from_package_lock(lock_text)

        step("checking dependencies", 0.15)
        manifest_texts = {p: t for p, t in c.raw_text.items() if p in facts["manifests"]}
        deps = await dependencies.analyze(
            dependencies.parse_manifests(manifest_texts, lock_versions),
            external=privacy["external_dependency_lookups"] and "dependencies" in categories,
            source_texts={p: c.raw_text[p] for p in c.review_files}, coverage=facts["coverage"])

        env_used = any(ENV_RX.search(t) for t in c.raw_text.values())
        if mode == "incremental" and not env_used:  # unchanged source files were not re-read this run
            env_used = bool(((prev or {}).get("facts") or {}).get("env_vars_used"))
        facts["env_vars_used"] = env_used
        static = static_findings(repo, c, deps, env_used)
        readme_text = c.raw_text.get(facts["docs"]["readme"] or "", None)

        # ---- AI pass 1: overview -----------------------------------------------------
        overview: dict | None = None
        overview_inputs_changed = mode == "full" or bool(changed and (set(c.overview_files) & changed))
        if ai_ok and ({"understanding", "architecture"} & categories):
            if not overview_inputs_changed and prev and (prev["report"] or {}).get("overview"):
                overview = prev["report"]["overview"]
            else:
                step("understanding the project (Gemini)", 0.22)
                try:
                    ov = await gemini.generate_json(
                        purpose="repository_understanding", repo=name, schema=OverviewResponse,
                        prompt=prompts.overview_prompt(repo, facts, collector.tree_listing(c.tree), c.overview_files))
                    overview = ov.model_dump()
                except (AIError, AIUnavailable) as e:
                    errors.append(f"Project understanding: {e}")
                    if prev and (prev["report"] or {}).get("overview"):
                        overview = prev["report"]["overview"]

        # ---- AI pass 2: chunked code review ------------------------------------------
        ai_raw: list[dict] = []
        notes: dict[str, list[str]] = {"code_quality": [], "security": [], "performance": []}
        chunk_scores: dict[str, list[int]] = {"code_quality": [], "security": [], "performance": []}
        reviewed: set[str] = set()
        review_cats = {"code_quality", "security", "performance"} & categories
        if ai_ok and privacy["send_source_code"] and c.review_files and review_cats:
            chunks = collector.chunk_files(c.review_files, CHUNK_CHARS)
            for i, ch in enumerate(chunks):
                step(f"reviewing code part {i + 1}/{len(chunks)} (Gemini)", 0.3 + 0.4 * i / max(1, len(chunks)))
                try:
                    r = await gemini.generate_json(
                        purpose="code_review", repo=name, schema=ChunkReview,
                        prompt=prompts.review_prompt(repo, ch, i, len(chunks), list(c.review_files)))
                except (AIError, AIUnavailable) as e:
                    errors.append(f"Code review part {i + 1}: {e}")
                    continue
                reviewed |= set(ch)
                ai_raw += [f.model_dump() for f in r.findings]
                notes["code_quality"] += r.code_quality_notes
                notes["security"] += r.security_notes
                notes["performance"] += r.performance_notes
                chunk_scores["code_quality"].append(r.code_quality_score)
                chunk_scores["security"].append(r.security_score)
                chunk_scores["performance"].append(r.performance_score)

        ai_findings = [f for f in verify_ai_findings(ai_raw, c, tree_paths) if f["category"] in categories]
        findings = static + ai_findings

        # ---- scoring ---------------------------------------------------------------
        step("scoring", 0.74)
        open_ages = [a for a in (_age_days(r["created_at"]) for r in db.query(
            "SELECT created_at FROM issues WHERE repo_id=? AND state='open'", (repo_id,))) if a is not None]
        try:
            since = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
            commits_90 = await github.count(f"/repos/{name}/commits", sha=repo["default_branch"], since=since)
        except GitHubError:
            commits_90 = 0
        facts["commits_last_90_days"] = commits_90
        recency = maintenance_score({**repo, "archived": 0}, [])

        def avg(xs: list[int]) -> int | None:
            return round(sum(xs) / len(xs)) if xs else None

        prev_scores = (prev or {}).get("scores") or {}
        incremental_reuse = mode == "incremental"
        # In incremental mode untouched files keep their previous judgement: blend previous and new AI scores.
        def blended(key: str) -> int | None:
            new = avg(chunk_scores[key])
            old = prev_scores.get(f"_ai_{key}")
            if new is None:
                return old if incremental_reuse else None
            return round((new + old) / 2) if (incremental_reuse and old is not None) else new

        ai_cq, ai_sec, ai_perf = blended("code_quality"), blended("security"), blended("performance")
        # Carry over still-open AI findings in files not re-reviewed (incremental) for scoring.
        carried = []
        if mode == "incremental":
            carried = [f for f in db.query("SELECT * FROM findings WHERE repo_id=? AND status='open' AND source='ai'",
                                           (repo_id,))
                       if f["file"] in tree_paths and f["file"] not in reviewed]
        all_for_score = findings + carried
        workflows = {p: t for p, t in c.raw_text.items() if p in facts["ci"]["workflows"]}
        scores: dict[str, Any] = {
            "code_quality": ai_cq,
            "security": security_score(all_for_score, ai_sec),
            "documentation": doc_score(facts, readme_text),
            "dependencies": dep_score(deps),
            "testing": test_score(facts, workflows),
            "maintenance": maintenance_score(repo, open_ages),
            "architecture": (overview or {}).get("architecture", {}).get("score") if overview else None,
            "activity": min(100, round(0.5 * recency + 0.5 * min(100, commits_90 * 4))),
            "performance": ai_perf,
            "_ai_code_quality": ai_cq, "_ai_security": ai_sec, "_ai_performance": ai_perf,
        }

        # ---- AI pass 3: synthesis -----------------------------------------------------
        synthesis: dict | None = None
        if ai_ok:
            step("writing assessment and roadmap (Gemini)", 0.8)
            try:
                syn = await gemini.generate_json(
                    purpose="synthesis_roadmap", repo=name, schema=Synthesis,
                    prompt=prompts.synthesis_prompt(repo, facts, deps, all_for_score, notes, overview,
                                                    {k: v for k, v in scores.items() if not k.startswith("_")}))
                synthesis = syn.model_dump()
                if scores["code_quality"] is None and c.review_files and privacy["send_source_code"]:
                    scores["code_quality"] = synthesis["code_quality_score"]
            except (AIError, AIUnavailable) as e:
                errors.append(f"Assessment and roadmap: {e}")

        readiness = (synthesis or {}).get("production_readiness") or static_readiness(facts, scores)
        roadmap = (synthesis or {}).get("roadmap") or static_roadmap(all_for_score)
        scores["production_readiness"] = readiness_score(readiness, scores)
        public_scores = {k: v for k, v in scores.items() if not k.startswith("_")}
        total = overall(public_scores)

        # ---- market analysis ------------------------------------------------------------
        market = (prev or {}).get("report", {}).get("market") if prev else None
        want_market = include_market if include_market is not None else ("market" in categories)
        if ai_ok and want_market and (market is None or mode == "full"):
            step("evaluating market potential (Gemini)", 0.9)
            try:
                market = (await gemini.generate_json(
                    purpose="market_analysis", repo=name, schema=MarketAnalysis,
                    prompt=prompts.market_prompt(repo, overview, readme_text, public_scores))).model_dump()
                market["generated_at"] = db.now_iso()
            except (AIError, AIUnavailable) as e:
                errors.append(f"Market analysis: {e}")

        # ---- persist ------------------------------------------------------------------
        step("saving results", 0.95)
        new_rows, resolved_rows = persist_findings(
            repo_id, analysis_id, findings, ai_scope=reviewed, read_scope=set(c.raw_text), tree_paths=tree_paths)
        new_count, resolved_count = len(new_rows), len(resolved_rows)
        status = "partial" if errors else "completed"
        report = {
            "overview": overview,
            "synthesis": synthesis,
            "readiness": readiness,
            "roadmap": roadmap,
            "market": market,
            "dependencies": deps,
            "notes": notes,
            "errors": errors,
            "ai": {"enabled": ai_ok, "reason": ai_reason, "model": model if ai_ok else None,
                   "source_code_sent": bool(ai_ok and privacy["send_source_code"] and reviewed),
                   "files_sent": len(reviewed) + (len(c.overview_files) if ai_ok else 0)},
            "mode": mode,
        }
        tokens = (db.scalar("SELECT COALESCE(SUM(total_tokens),0) FROM ai_usage") or 0) - (tokens_before or 0)
        _finish(repo, analysis_id, status, mode if ai_ok else "static", scores, total, scores["production_readiness"],
                report, facts, len(c.raw_text), tokens, new_count, resolved_count)

        # ---- automatic issues (before notifications so they can reference the issue) -----------------
        issue_counts = {"created": 0, "duplicate": 0, "failed": 0, "skipped": 0}
        step("creating GitHub issues for verified critical/high findings", 0.97)
        try:
            issue_counts = await issue_manager.auto_create(repo_id, analysis_id)
        except GitHubError as e:
            log.warning("Automatic issue creation failed for %s: %s", name, e)
            errors.append(f"Automatic issue creation: {e.message}")
        created = issue_counts["created"]
        if created:
            db.execute("UPDATE analyses SET issues_created=? WHERE id=?", (created, analysis_id))

        # ---- notifications ------------------------------------------------------------
        ncfg = settings_store.get("notifications")
        prev_overall = prev["overall"] if prev else None
        if prev_overall is not None and abs(total - prev_overall) >= ncfg["health_change_threshold"]:
            worse = total < prev_overall
            notify(title=f"Health {'dropped' if worse else 'improved'} in {name}: {prev_overall:.0f} → {total:.0f}",
                   event_type="health_drop" if worse else "health_change", repo=name, repo_id=repo_id,
                   priority="high" if worse else "low", url=repo["html_url"],
                   dedupe_key=f"health:{repo_id}:{analysis_id}")
        for f in new_rows:
            row = db.one("SELECT id, issue_url FROM findings WHERE id=?", (f["id"],)) or {}
            etype = "security" if f["category"] in ("security", "dependencies") else "ai_problem"
            notify(title=f"{f['severity'].title()}: {f['title']}", event_type=etype, repo=name, repo_id=repo_id,
                   finding_id=f["id"], finding_title=f["title"], priority=f["severity"],
                   description=f["problem"][:300], url=row.get("issue_url") or repo["html_url"],
                   issue_url=row.get("issue_url"), dedupe_key=f"finding:{repo_id}:{f['fingerprint']}")
        if resolved_rows:
            top = sorted(resolved_rows, key=lambda r: -issue_manager.SEV_RANK.get(r["severity"], 0))[0]
            notify(title=f"{len(resolved_rows)} finding{'s' if len(resolved_rows) != 1 else ''} resolved in {name}",
                   event_type="finding_resolved", repo=name, repo_id=repo_id, finding_id=top["id"],
                   finding_title=top["title"], priority="low", issue_url=top.get("issue_url"),
                   description=", ".join(r["title"] for r in resolved_rows[:5]),
                   link=f"/projects/{repo_id}?tab=findings&status=resolved",
                   dedupe_key=f"resolved:{analysis_id}")
        vulns = len(deps.get("vulnerable", []))
        if vulns:
            notify(title=f"{vulns} vulnerable dependenc{'y' if vulns == 1 else 'ies'} in {name}",
                   event_type="dependency", repo=name, repo_id=repo_id, priority="high", url=repo["html_url"],
                   description=", ".join(v["name"] for v in deps["vulnerable"][:8]),
                   link=f"/projects/{repo_id}?tab=dependencies",
                   dedupe_key=f"vulns:{repo_id}:{hashlib.sha1(str(sorted(v['name'] for v in deps['vulnerable'])).encode()).hexdigest()[:10]}")
        crit = sum(1 for f in findings if f["severity"] == "critical")
        if errors:
            notify(title=f"Analysis partially failed for {name}", event_type="analysis_failed", repo=name,
                   repo_id=repo_id, priority="medium", description="; ".join(errors)[:500],
                   dedupe_key=f"partial:{analysis_id}")
        else:
            notify(title=f"Analysis completed for {name}: health {total:.0f}", event_type="analysis_completed",
                   repo=name, repo_id=repo_id, priority="low",
                   description=f"{new_count} new, {resolved_count} resolved, {crit} critical, {created} issue(s) created",
                   dedupe_key=f"done:{analysis_id}")
        if errors and status == "completed":
            status = "partial"
        if errors:
            report["errors"] = errors
            db.execute("UPDATE analyses SET status=?, report=? WHERE id=?", (status, db.dumps(report), analysis_id))
            db.execute("UPDATE repos SET analysis_status=? WHERE id=?", (status, repo_id))
        audit.record("analysis.run", actor="user" if job else "scheduler", repo=name,
                     detail=f"{mode}, health {total:.0f}, {new_count} new / {resolved_count} resolved, "
                            f"issues {issue_counts}", status=status)
        return {"status": status, "analysis_id": analysis_id, "overall": total, "mode": mode,
                "new_findings": new_count, "resolved_findings": resolved_count, "issues_created": created,
                "issue_outcomes": issue_counts,
                "errors": errors}
    except Exception as e:
        msg = security.scrub(getattr(e, "message", None) or str(e) or type(e).__name__)[:500]
        db.execute("UPDATE analyses SET status='failed', error=?, finished_at=? WHERE id=?",
                   (msg, db.now_iso(), analysis_id))
        db.execute("UPDATE repos SET analysis_status='failed', analysis_error=? WHERE id=?", (msg, repo_id))
        audit.record("analysis.run", actor="user" if job else "scheduler", repo=name, detail=msg, status="failed")
        notify(title=f"Analysis failed for {name}", event_type="analysis_failed", repo=name, priority="high",
               description=msg, url=repo["html_url"], dedupe_key=f"failed:{analysis_id}")
        raise AnalysisFailed(msg) from e


def _finish(repo: dict, analysis_id: int, status: str, mode: str, scores: dict, total: float, readiness: int,
            report: dict, facts: dict, files: int, tokens: int, new: int, resolved: int) -> None:
    now = db.now_iso()
    db.execute(
        "UPDATE analyses SET status=?, mode=?, finished_at=?, scores=?, overall=?, production_readiness=?, report=?, "
        "facts=?, files_analyzed=?, tokens_used=?, new_findings=?, resolved_findings=? WHERE id=?",
        (status, mode, now, db.dumps(scores), total, readiness, db.dumps(report), db.dumps(facts), files, tokens,
         new, resolved, analysis_id))
    db.execute("INSERT INTO health_history (repo_id, analysis_id, recorded_at, overall, scores) VALUES (?,?,?,?,?)",
               (repo["id"], analysis_id, now, total,
                db.dumps({k: v for k, v in scores.items() if not k.startswith("_")})))
    db.execute("UPDATE repos SET health_score=?, analysis_status=?, analysis_error=?, last_analyzed_at=?, "
               "analyzed_sha=? WHERE id=?",
               (total, status, "; ".join(report.get("errors") or [])[:500] or None, now, repo["head_sha"],
                repo["id"]))


async def run_market_only(repo_id: int) -> dict:
    a = db.decode(db.one("SELECT * FROM analyses WHERE repo_id=? AND status IN ('completed','partial') "
                         "ORDER BY id DESC LIMIT 1", (repo_id,)), "report", "scores", "facts")
    if not a:
        raise AnalysisFailed("Run a repository analysis first.")
    repo = db.one("SELECT * FROM repos WHERE id=?", (repo_id,))
    if repo["private"] and not settings_store.get("privacy")["include_private_repos_in_ai"]:
        raise AnalysisFailed("Private repositories are excluded from AI analysis in privacy settings.")
    readme = None
    readme_path = (a["facts"] or {}).get("docs", {}).get("readme")
    if readme_path and repo["head_sha"]:
        try:
            readme = (await github.file_content(repo["owner"], repo["name"], readme_path, repo["head_sha"])).decode(
                "utf-8", "replace")
            readme = security.redact_secrets(readme)[0]
        except GitHubError:
            pass
    market = (await gemini.generate_json(
        purpose="market_analysis", repo=repo["full_name"], schema=MarketAnalysis,
        prompt=prompts.market_prompt(repo, (a["report"] or {}).get("overview"), readme,
                                     {k: v for k, v in (a["scores"] or {}).items() if not k.startswith("_")}))
              ).model_dump()
    market["generated_at"] = db.now_iso()
    report = a["report"] or {}
    report["market"] = market
    db.execute("UPDATE analyses SET report=? WHERE id=?", (db.dumps(report), a["id"]))
    return market


async def analyze_many(repo_ids: list[int], job: Job, *, force: bool = False) -> dict:
    """Analyse repositories one after another. A failure flags that repository (analysis_status='failed' with the
    reason, plus a notification) and the run continues with the next one; nothing is retried silently."""
    results: dict[str, Any] = {"completed": 0, "partial": 0, "up_to_date": 0, "failed": 0, "errors": [], "flagged": []}
    job.update(total=len(repo_ids), done=0)
    blocked: str | None = None  # set when Gemini cannot be used at all, so the rest fail fast with the same reason
    for i, rid in enumerate(repo_ids):
        name = db.scalar("SELECT full_name FROM repos WHERE id=?", (rid,)) or f"repository {rid}"
        job.update(message=f"Analysing {name} ({i + 1}/{len(repo_ids)}) · {results['failed']} flagged so far", done=i)
        try:
            if blocked:
                raise AnalysisFailed(f"Skipped: {blocked}")
            r = await analyze_repo(rid, job=None, force=force)
            results[r["status"] if r["status"] in results else "completed"] += 1
        except Exception as e:  # noqa: BLE001 - one repository must never stop the batch
            msg = security.scrub(getattr(e, "message", None) or str(e) or type(e).__name__)[:500]
            # Always leave the repository flagged with the reason, wherever the failure happened.
            db.execute("UPDATE repos SET analysis_status='failed', analysis_error=? WHERE id=?", (msg, rid))
            results["failed"] += 1
            results["flagged"].append({"repo_id": rid, "full_name": name, "error": msg})
            results["errors"].append(f"{name}: {msg}")
            cause = e.__cause__ if isinstance(e, AnalysisFailed) else e
            if isinstance(cause, AIUnavailable) and not blocked:
                blocked = str(cause)
        job.update(done=i + 1)
    if results["failed"]:
        notify(title=f"{results['failed']} of {len(repo_ids)} repositories flagged: analysis failed",
               event_type="analysis_failed", priority="high",
               description="; ".join(results["errors"][:5])[:500] + " · Use “Re-analyse flagged” on Projects once fixed.",
               link="/projects?status=flagged")
    return results
