"""Collects repository structure and file contents for analysis.

Responsibilities:
* read the git tree at the analysed commit,
* compute deterministic facts (docs present, tests, CI, manifests, large assets, sensitive files),
* choose which files are worth reading, within the privacy/size budget,
* fetch them, scan them for secrets locally, and redact secrets before any AI use.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from .. import security
from ..services.github_client import GitHubError, github

SOURCE_EXT = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rs", ".java", ".kt", ".kts", ".rb", ".php", ".cs",
    ".cpp", ".cc", ".c", ".h", ".hpp", ".swift", ".scala", ".vue", ".svelte", ".dart", ".sh", ".ps1", ".sql",
    ".lua", ".ex", ".exs", ".clj", ".r", ".jl", ".m", ".pl", ".astro", ".sol",
}
CONFIG_EXT = {".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".json", ".xml", ".gradle", ".tf"}
MANIFESTS = {
    "package.json", "requirements.txt", "requirements-dev.txt", "pyproject.toml", "setup.py", "setup.cfg", "Pipfile",
    "go.mod", "Cargo.toml", "pom.xml", "build.gradle", "build.gradle.kts", "composer.json", "Gemfile",
    "pubspec.yaml", "mix.exs", "Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yaml",
    "Makefile", "tsconfig.json", "vite.config.ts", "next.config.js", "angular.json", "app.json", "serverless.yml",
}
IMPORTANT_NAMES = re.compile(
    r"(^|/)(main|app|index|server|api|routes?|router|urls|auth\w*|security|config|settings|db|database|models?|"
    r"schema|controllers?|middleware|handlers?|views?|services?|store|client|cli|wsgi|asgi|manage|__init__)\.",
    re.I,
)
TEST_RX = re.compile(r"(^|/)(tests?|__tests__|spec|e2e|cypress|playwright)(/|$)|(_test|\.test|\.spec|test_)[^/]*$",
                     re.I)
E2E_RX = re.compile(r"(^|/)(e2e|cypress|playwright)(/|$)|\.e2e\.", re.I)
INTEGRATION_RX = re.compile(r"(^|/)integration(/|$)|integration[_.-]?test", re.I)


@dataclass
class RepoFile:
    path: str
    size: int
    sha: str


@dataclass
class Collected:
    head_sha: str
    tree: list[RepoFile]
    truncated: bool
    facts: dict[str, Any]
    overview_files: dict[str, str] = field(default_factory=dict)   # path -> redacted text
    review_files: dict[str, str] = field(default_factory=dict)     # path -> redacted text
    raw_text: dict[str, str] = field(default_factory=dict)         # path -> original text (local only, never sent)
    secret_hits: list[dict[str, Any]] = field(default_factory=list)
    redactions: int = 0
    skipped_sensitive: list[str] = field(default_factory=list)


def _ext(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""


def _name(path: str) -> str:
    return path.rsplit("/", 1)[-1]


async def fetch_tree(owner: str, name: str, sha: str) -> tuple[list[RepoFile], bool]:
    data = await github.get(f"/repos/{owner}/{name}/git/trees/{sha}", recursive="1")
    files = [RepoFile(t["path"], t.get("size", 0), t["sha"]) for t in data.get("tree", []) if t["type"] == "blob"]
    return files, bool(data.get("truncated"))


def compute_facts(tree: list[RepoFile], truncated: bool, extra_sensitive: list[str]) -> dict[str, Any]:
    paths = [f.path for f in tree]
    lower = [p.lower() for p in paths]
    top = {p.lower() for p in paths if "/" not in p}

    def has(rx: str) -> list[str]:
        r = re.compile(rx, re.I)
        return [p for p in paths if r.search(p)]

    readme = [p for p in paths if re.match(r"(?i)^(docs/)?readme(\.\w+)?$", p)]
    source = [p for p in paths if _ext(p) in SOURCE_EXT and not security.is_skipped_path(p)]
    tests = [p for p in source if TEST_RX.search(p)]
    workflows = has(r"^\.github/workflows/.+\.ya?ml$")
    ci_other = has(r"^(\.gitlab-ci\.yml|\.travis\.yml|azure-pipelines\.yml|\.circleci/config\.yml|Jenkinsfile|"
                   r"bitbucket-pipelines\.yml)$")
    sensitive = [p for p in paths if security.is_sensitive_path(p, extra_sensitive)]
    large = sorted([{"path": f.path, "size": f.size} for f in tree if f.size > 1_000_000],
                   key=lambda x: -x["size"])[:20]
    lang_counts: dict[str, int] = {}
    for p in source:
        lang_counts[_ext(p)] = lang_counts.get(_ext(p), 0) + 1
    return {
        "file_count": len(paths),
        "tree_truncated": truncated,
        "total_bytes": sum(f.size for f in tree),
        "source_files": len(source),
        "source_by_ext": dict(sorted(lang_counts.items(), key=lambda kv: -kv[1])[:12]),
        "top_level": sorted({p.split("/")[0] + ("/" if "/" in p else "") for p in paths})[:60],
        "docs": {
            "readme": readme[0] if readme else None,
            "license": next((p for p in paths if re.match(r"(?i)^(license|licence|copying)(\.\w+)?$", p)), None),
            "contributing": next((p for p in paths if re.search(r"(?i)(^|/)contributing(\.\w+)?$", p)), None),
            "changelog": next((p for p in paths if re.search(r"(?i)(^|/)(changelog|changes|history)(\.\w+)?$", p)), None),
            "code_of_conduct": next((p for p in paths if re.search(r"(?i)code_of_conduct", p)), None),
            "security_policy": next((p for p in paths if re.search(r"(?i)(^|/)security\.md$", p)), None),
            "env_example": next((p for p in paths if _name(p).lower() in security.ENV_TEMPLATE_NAMES), None),
            "docs_dir": any(l.startswith("docs/") or l.startswith("doc/") for l in lower),
            "api_spec": next((p for p in paths if re.search(r"(?i)(openapi|swagger)\.(ya?ml|json)$", p)), None),
            "architecture_doc": next((p for p in paths if re.search(r"(?i)architecture|design\.md|adr/", p)), None),
        },
        "testing": {
            "test_files": len(tests),
            "test_ratio": round(len(tests) / max(1, len(source) - len(tests)), 3),
            "e2e": len([p for p in tests if E2E_RX.search(p)]) + len(has(r"(cypress|playwright)\.config\.")),
            "integration": len([p for p in tests if INTEGRATION_RX.search(p)]),
            "sample": tests[:15],
            "configs": has(r"(^|/)(jest|vitest|karma|playwright|cypress)\.config\.|(^|/)(pytest\.ini|tox\.ini|"
                           r"conftest\.py|phpunit\.xml|\.mocharc[\w.]*)$")[:10],
        },
        "ci": {"workflows": workflows[:20], "other": ci_other},
        "deployment": {
            "dockerfile": has(r"(^|/)Dockerfile(\.\w+)?$")[:5],
            "compose": has(r"(^|/)(docker-)?compose\.ya?ml$")[:5],
            "k8s": has(r"(^|/)(k8s|kubernetes|helm|charts)/")[:5],
            "platform": has(r"^(vercel\.json|netlify\.toml|fly\.toml|render\.yaml|Procfile|app\.yaml|"
                            r"serverless\.yml|railway\.json)$"),
        },
        "manifests": [p for p in paths if _name(p) in MANIFESTS and not security.is_skipped_path(p)][:40],
        "lockfiles": [p for p in paths if _name(p) in security.LOCKFILES and not
                      any(s in p.split("/") for s in security.SKIP_DIRS)][:20],
        "sensitive_files": sensitive[:50],
        "large_files": large,
        "has_gitignore": ".gitignore" in top,
        "has_linter": bool(has(r"(^|/)(\.eslintrc[\w.]*|eslint\.config\.\w+|\.flake8|ruff\.toml|\.pylintrc|"
                               r"\.prettierrc[\w.]*|biome\.json|\.golangci\.ya?ml|\.rubocop\.yml)$")),
        "has_typecheck": bool(has(r"(^|/)(tsconfig\.json|mypy\.ini|pyrightconfig\.json)$")),
    }


def _priority(path: str) -> float:
    depth = path.count("/")
    score = 10.0 - min(depth, 6) * 1.2
    if IMPORTANT_NAMES.search(path):
        score += 5
    if re.search(r"(?i)(^|/)(src|app|lib|server|api|backend|core|pkg|cmd|internal)/", path):
        score += 2
    if TEST_RX.search(path):
        score -= 6
    if re.search(r"(?i)(^|/)(examples?|samples?|demo|fixtures?|mocks?|migrations|generated|locales?|i18n)/", path):
        score -= 5
    if _ext(path) in CONFIG_EXT:
        score -= 3
    return score


def select_files(tree: list[RepoFile], facts: dict[str, Any], *, max_file_bytes: int, budget_chars: int,
                 extra_sensitive: list[str], send_source: bool, only: set[str] | None = None
                 ) -> tuple[list[str], list[str], list[str]]:
    """Return (overview_paths, review_paths, skipped_sensitive)."""
    skipped_sensitive: list[str] = []
    eligible: list[RepoFile] = []
    for f in tree:
        if security.is_sensitive_path(f.path, extra_sensitive):
            skipped_sensitive.append(f.path)
            continue
        if security.is_skipped_path(f.path) or f.size == 0 or f.size > max_file_bytes:
            continue
        eligible.append(f)

    overview: list[str] = []
    if facts["docs"]["readme"]:
        overview.append(facts["docs"]["readme"])
    if facts["docs"]["env_example"]:
        overview.append(facts["docs"]["env_example"])
    elig_paths = {f.path for f in eligible}
    overview += [m for m in facts["manifests"] if m in elig_paths][:15]
    overview += [w for w in facts["ci"]["workflows"] if w in elig_paths][:4]
    for key in ("contributing", "changelog"):
        p = facts["docs"][key]
        if p and p in elig_paths:
            overview.append(p)
    overview = list(dict.fromkeys(overview))

    review: list[str] = []
    if send_source:
        candidates = [f for f in eligible if (_ext(f.path) in SOURCE_EXT or _name(f.path) in ("Dockerfile",))
                      and f.path not in overview and (only is None or f.path in only)]
        candidates.sort(key=lambda f: (-_priority(f.path), f.size))
        used = 0
        for f in candidates:
            if used + f.size > budget_chars:
                continue
            review.append(f.path)
            used += f.size
    return overview, review, skipped_sensitive


async def fetch_files(owner: str, name: str, sha: str, paths: list[str]) -> dict[str, str]:
    sem = asyncio.Semaphore(8)
    out: dict[str, str] = {}

    async def one(p: str) -> None:
        async with sem:
            try:
                raw = await github.file_content(owner, name, p, sha)
            except GitHubError:
                return
            if b"\x00" in raw[:4096]:
                return  # binary
            out[p] = raw.decode("utf-8", errors="replace")

    await asyncio.gather(*(one(p) for p in paths))
    return out


async def collect(owner: str, name: str, sha: str, privacy: dict[str, Any], *, only: set[str] | None = None
                  ) -> Collected:
    tree, truncated = await fetch_tree(owner, name, sha)
    excluded = privacy.get("excluded_paths", [])
    if excluded:  # excluded from analysis entirely: not read, not counted, not sent anywhere
        tree = [f for f in tree if not security.is_excluded_path(f.path, excluded)]
    extra = privacy.get("sensitive_patterns", [])
    facts = compute_facts(tree, truncated, extra)
    overview_paths, review_paths, skipped = select_files(
        tree, facts, max_file_bytes=privacy["max_file_bytes"], budget_chars=privacy["max_context_chars"],
        extra_sensitive=extra, send_source=privacy["send_source_code"], only=only)
    contents = await fetch_files(owner, name, sha, overview_paths + review_paths)
    c = Collected(head_sha=sha, tree=tree, truncated=truncated, facts=facts, skipped_sensitive=skipped)
    for p, text in contents.items():
        c.raw_text[p] = text
        for hit in security.find_secrets(text):
            c.secret_hits.append({"file": p, "line": hit.line, "kind": hit.kind})
        red, n = security.redact_secrets(text)
        c.redactions += n
        (c.overview_files if p in overview_paths else c.review_files)[p] = red
    facts["files_read"] = len(contents)
    facts["review_files"] = len(c.review_files)
    facts["coverage"] = round(len(c.review_files) / max(1, facts["source_files"]), 3)
    return c


def numbered(text: str) -> str:
    return "\n".join(f"{i}| {line}" for i, line in enumerate(text.splitlines(), 1))


def chunk_files(files: dict[str, str], chunk_chars: int) -> list[dict[str, str]]:
    chunks: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    size = 0
    for p, t in files.items():
        if cur and size + len(t) > chunk_chars:
            chunks.append(cur)
            cur, size = {}, 0
        cur[p] = t
        size += len(t)
    if cur:
        chunks.append(cur)
    return chunks


def tree_listing(tree: list[RepoFile], limit: int = 400) -> str:
    paths = [f.path for f in tree if not security.is_skipped_path(f.path)]
    shown = paths[:limit]
    more = f"\n… and {len(paths) - limit} more files" if len(paths) > limit else ""
    return "\n".join(shown) + more


def module_name(path: str) -> str:
    return PurePosixPath(path).stem
