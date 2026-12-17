#!/usr/bin/env python3
"""Pre-publish safety scan for GitHub Intelligence.

Checks, without ever printing a secret value:
  1. Files that must never be published (.env, databases, keys, logs) present in the tree / staged / tracked.
  2. Secret patterns (tokens, API keys, private keys, passwords) in source, config, logs and build artifacts.
  3. Your *actual* configured GitHub token and Gemini key (read from the environment / OS credential store)
     appearing anywhere — matched by hash only.
  4. Private repository names and your account login/email from the local database appearing in files that
     would be published (personal / private information).
  5. Git history (all commits on all branches), if this folder is a git repository.

Usage:
  python scripts/scan_secrets.py            # full scan (working tree + history + build artifacts)
  python scripts/scan_secrets.py --staged   # only files staged for commit (used by the pre-commit hook)

Exit code 1 if anything is found.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from app import security  # noqa: E402  (reuses the analyzer's secret patterns)

# Never scanned (local-only, already git-ignored) — but they are *reported* if tracked or staged.
LOCAL_ONLY_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache"}
FORBIDDEN = [".env", ".env.*", "*.env", "*.db", "*.db-wal", "*.db-shm", "*.sqlite", "*.sqlite3", "*.pem", "*.key",
             "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "*.log", "credentials*.json", "service-account*.json",
             ".netrc", ".npmrc", ".pypirc", "settings.local.json"]
ALLOWED = {".env.example", "env.example"}
TEXT_LIMIT = 2_000_000
# Files that intentionally contain example/test secret *patterns* (fakes used to test the scanner itself).
PATTERN_FIXTURES = {"backend/tests/test_security.py", "backend/tests/test_pipeline.py", "backend/tests/test_publish_scan.py",
                    "backend/tests/test_tools.py", "backend/tests/test_credentials_file.py", "backend/app/security.py"}


def is_forbidden(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    if name in ALLOWED:
        return False
    return any(fnmatch.fnmatch(name, p) for p in FORBIDDEN)


ENV_ASSIGN = re.compile(
    r"^[ \t]*(?:export[ \t]+)?([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|APIKEY|PRIVATE_KEY|ACCESS_KEY|CLIENT_SECRET))"
    r"[ \t]*[:=][ \t]*['\"]?([^\s'\"#]{8,})", re.M)
PLACEHOLDER = re.compile(r"^(?:<.*>|\$\{?[A-Z_]+\}?|x{4,}|your[_-].*|changeme|example.*|placeholder|\*+|\.\.\.|"
                         r"\$\{\{\s*secrets\..*)$", re.I)


def gitignore_rules() -> list[tuple[str, bool]]:
    f = ROOT / ".gitignore"
    rules = []
    if f.exists():
        for line in f.read_text("utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                rules.append((line[1:], False) if line.startswith("!") else (line, True))
    return rules


def ignored_by_rules(rel: str, rules: list[tuple[str, bool]]) -> bool:
    """Minimal .gitignore matcher (used when the folder is not a git repository yet)."""
    result = False
    parts = rel.split("/")
    for pat, ignore in rules:
        p = pat.rstrip("/")
        hit = (fnmatch.fnmatch(parts[-1], p) or fnmatch.fnmatch(rel, p) or rel.startswith(p + "/")
               or any(fnmatch.fnmatch(x, p) for x in parts[:-1]))
        if hit:
            result = ignore
    return result


def git(*args: str) -> str | None:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def configured_secret_hashes() -> dict[str, str]:
    """SHA-256 of the real credentials (never kept in plain text here)."""
    out = {}
    for name in ("github_token", "gemini_api_key"):
        v = security.get_credential(name)
        if v and len(v) >= 12:
            out[hashlib.sha256(v.encode()).hexdigest()] = name
    return out


def private_identifiers() -> dict[str, str]:
    """Private repo names and account identifiers from the local database (case-insensitive substrings)."""
    db = Path(os.environ.get("GHI_DATA_DIR", ROOT / "backend" / "data")) / "github_intelligence.db"
    ids: dict[str, str] = {}
    if not db.exists():
        return ids
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for (full,) in con.execute("SELECT full_name FROM repos WHERE private=1"):
            ids[full.lower()] = "private repository name"
        row = con.execute("SELECT login, email FROM account LIMIT 1").fetchone()
        if row:
            if row[0] and len(row[0]) >= 3:
                ids[f"github.com/{row[0].lower()}/"] = "your GitHub account URL"
            if row[1]:
                ids[row[1].lower()] = "your email address"
        con.close()
    except sqlite3.Error:
        pass
    return ids


def scan_text(rel: str, text: str, hashes: dict[str, str], ids: dict[str, str], problems: list[str],
              path: str | None = None) -> None:
    """`path` is the repository file the text came from (history scans), used for the fixture exemption.
    Fixture files are still checked for your real credentials and private identifiers."""
    if (path or rel).replace("\\", "/") not in PATTERN_FIXTURES:
        for hit in security.find_secrets(text):
            problems.append(f"{rel}:{hit.line}: possible {hit.kind} (value not shown)")
        for m in ENV_ASSIGN.finditer(text):
            val = m.group(2)
            if not PLACEHOLDER.match(val) and not re.search(r"[()\[\]{}]|^(?:os|process|settings|config|env|import)\.", val):
                line = text[: m.start()].count("\n") + 1
                problems.append(f"{rel}:{line}: {m.group(1)} has a value (value not shown); use an empty placeholder")
    if hashes:
        for tok in set(re.findall(r"[A-Za-z0-9_.\-]{20,}", text)):
            h = hashlib.sha256(tok.encode()).hexdigest()
            if h in hashes:
                problems.append(f"{rel}: contains your configured {hashes[h]} (value not shown)")
    low = text.lower()
    for ident, kind in ids.items():
        if ident in low:
            line = low[: low.index(ident)].count("\n") + 1
            problems.append(f"{rel}:{line}: contains {kind}")


def walk(paths: list[Path]) -> list[Path]:
    files = []
    for base in paths:
        if base.is_file():
            files.append(base)
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in LOCAL_ONLY_DIRS and not (Path(dirpath) / d == ROOT / "backend" / "data")]
            files += [Path(dirpath) / f for f in filenames]
    return files


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", action="store_true", help="scan only files staged for commit")
    ap.add_argument("--no-history", action="store_true")
    args = ap.parse_args()
    problems: list[str] = []
    hashes, ids = configured_secret_hashes(), private_identifiers()
    in_git = git("rev-parse", "--is-inside-work-tree") is not None

    if args.staged:
        names = (git("diff", "--cached", "--name-only", "--diff-filter=ACMR") or "").split()
        for rel in names:
            if is_forbidden(rel):
                problems.append(f"{rel}: this file type must never be committed")
            blob = git("show", f":{rel}")
            if blob is not None:
                scan_text(rel, blob[:TEXT_LIMIT], hashes, ids, problems)
    else:
        if in_git:
            for rel in (git("ls-files") or "").splitlines():
                if is_forbidden(rel):
                    problems.append(f"{rel}: tracked by git but must never be published")
        # Working tree (what you would publish) including build artifacts and logs.
        rules = gitignore_rules()
        local_only: list[str] = []
        for f in walk([ROOT]):
            rel = f.relative_to(ROOT).as_posix()
            ignored = (git("check-ignore", "-q", rel) is not None) if in_git else ignored_by_rules(rel, rules)
            if is_forbidden(rel):
                if ignored:
                    local_only.append(rel)  # stays on this machine
                else:
                    problems.append(f"{rel}: not git-ignored and must never be published")
                continue
            if ignored and not rel.startswith("frontend/dist/"):
                continue  # not published (build output is still checked: it is what users would ship)
            if f.suffix.lower() in security.BINARY_EXT or f.stat().st_size > TEXT_LIMIT:
                continue
            try:
                text = f.read_text("utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            scan_text(rel, text, hashes, ids, problems)
        if in_git and not args.no_history:
            history = git("log", "--all", "-p", "--no-color", "--unified=0") or ""
            commit, path = "history", ""
            buf: list[str] = []

            def flush() -> None:
                if buf:
                    scan_text(f"{commit}:{path}", "\n".join(buf), hashes, ids, problems, path=path)
                buf.clear()

            for line in history.splitlines():
                if line.startswith("commit "):
                    flush()
                    commit = f"history@{line.split()[1][:10]}"
                elif line.startswith("+++ "):
                    flush()
                    path = line[6:] if line.startswith("+++ b/") else line[4:]
                elif line.startswith("+"):
                    buf.append(line[1:])
            flush()

    if problems:
        print("Secret / privacy scan FAILED:\n  " + "\n  ".join(sorted(set(problems))))
        print("\nFix these before committing or publishing. Rotate any credential that was ever committed.")
        return 1
    scope = "staged files" if args.staged else ("working tree, build artifacts and git history" if in_git else "working tree and build artifacts (not a git repository yet)")
    if not args.staged and local_only:
        print(f"Local-only files (git-ignored, never published): {', '.join(sorted(local_only)[:8])}"
              f"{' …' if len(local_only) > 8 else ''}")
    print(f"Secret / privacy scan passed: {scope}. "
          f"Checked {len(hashes)} configured credential(s) and {len(ids)} private identifier(s) by value.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
