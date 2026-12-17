"""Suggested fixes as unified diffs. Read-only: the patch is shown and downloaded, never committed or pushed.

Gemini proposes find/replace edits; they are applied here to the real file content, so a patch only contains edits
whose `find` text exists exactly once in the file. The result applies cleanly with `git apply`.
"""
from __future__ import annotations

import difflib
import json
from typing import Any

from .. import db, security
from ..analysis import prompts
from ..analysis.schemas import FixPatch
from .gemini import AIUnavailable, gemini
from .github_client import github
from . import audit, settings_store

MAX_FILE = 120_000


class FixError(Exception):
    pass


def apply_edits(content: str, edits: list[dict]) -> tuple[str, list[str]]:
    """Apply find/replace edits in order. Returns (new_content, problems) and skips edits that are not unique."""
    problems: list[str] = []
    for i, e in enumerate(edits, 1):
        find, repl = e.get("find") or "", e.get("replace") or ""
        if not find.strip():
            problems.append(f"Edit {i} was empty and was skipped.")
            continue
        n = content.count(find)
        if n != 1:
            problems.append(f"Edit {i} was skipped: its original text was {'not found' if n == 0 else 'found more than once'}.")
            continue
        content = content.replace(find, repl, 1)
    return content, problems


def unified_diff(path: str, before: str, after: str) -> str:
    diff = difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                fromfile=f"a/{path}", tofile=f"b/{path}")
    text = "".join(d if d.endswith("\n") else d + "\n\\ No newline at end of file\n" for d in diff)
    return f"diff --git a/{path} b/{path}\n{text}" if text else ""


async def suggest(finding_id: int) -> dict[str, Any]:
    f = db.one("SELECT * FROM findings WHERE id=?", (finding_id,))
    if not f:
        raise FixError("Finding not found.")
    repo = db.one("SELECT * FROM repos WHERE id=?", (f["repo_id"],))
    if not repo:
        raise FixError("The repository for this finding is no longer synced.")
    path = f.get("file")
    if not path:
        raise FixError("This finding is not tied to one file, so there is no patch to write. Follow its solution steps.")
    privacy = settings_store.get("privacy")
    if security.is_sensitive_path(path, privacy["sensitive_patterns"]) or security.is_excluded_path(path, privacy["excluded_paths"]):
        raise FixError(f"{path} is a protected or excluded file, so it is never read or sent to Gemini.")
    if not privacy["send_source_code"]:
        raise AIUnavailable("Sending source code to Gemini is switched off in Settings → Privacy.")
    if repo["private"] and not privacy["include_private_repos_in_ai"]:
        raise AIUnavailable("Private repositories are excluded from AI analysis in privacy settings.")
    ref = repo.get("default_branch") or repo.get("head_sha")
    raw = await github.file_content(repo["owner"], repo["name"], path, ref)
    if len(raw) > MAX_FILE:
        raise FixError(f"{path} is larger than {MAX_FILE // 1000} KB; patches are only suggested for smaller files.")
    content = raw.decode("utf-8", "replace")
    if security.find_secrets(content):
        # Never send secret values: the model sees a redacted copy, and edits touching redacted text cannot apply.
        sent, _ = security.redact_secrets(content)
    else:
        sent = content
    res = await gemini.generate_json(purpose="fix_patch", repo=repo["full_name"], schema=FixPatch,
                                     prompt=prompts.fix_prompt(f, path, sent), max_output_tokens=8192)
    out = res.model_dump()
    after, problems = apply_edits(content, out["edits"])
    diff = unified_diff(path, content, after)
    result = {
        "finding_id": finding_id, "file": path, "ref": ref, "explanation": out["explanation"], "notes": out["notes"],
        "problems": problems, "confidence": out["confidence"], "diff": diff, "applied_edits": len(out["edits"]) - len(problems),
        "created_at": db.now_iso(),
        "apply_hint": f"Save as fix-{finding_id}.patch in your clone of {repo['full_name']}, then run: "
                      f"git apply --check fix-{finding_id}.patch && git apply fix-{finding_id}.patch",
    }
    db.execute("UPDATE findings SET patch=? WHERE id=?", (json.dumps(result), finding_id))
    audit.record("finding.suggest_fix", repo=repo["full_name"], detail=f"{f['title']} ({result['applied_edits']} edit(s))")
    return result


def stored(finding_id: int) -> dict | None:
    return db.loads(db.scalar("SELECT patch FROM findings WHERE id=?", (finding_id,)), None)
