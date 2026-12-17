"""The pre-publish scanner must catch real values and never flag empty placeholders."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("scan", Path(__file__).resolve().parents[2] / "scripts" / "scan_secrets.py")
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)


def _scan(rel, text, hashes=None, ids=None):
    out = []
    scan.scan_text(rel, text, hashes or {}, ids or {}, out)
    return out


def test_env_values_flagged_placeholders_allowed():
    assert _scan(".env.example", "GEMINI_API_KEY=AQ.realvalue123456789\n")
    assert not _scan(".env.example", "GITHUB_TOKEN=\nGEMINI_API_KEY=\nX_SECRET=${X_SECRET}\nAPI_TOKEN=<your-token>\n")
    assert not _scan("config.py", 'WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "")\n')


def test_configured_credential_detected_by_hash_without_plaintext():
    import hashlib
    secret = "AQ.Ab8RN6abcdefghijklmnopqrstuvwxyz"
    found = _scan("notes.md", f"key: {secret}\n", hashes={hashlib.sha256(secret.encode()).hexdigest(): "gemini_api_key"})
    assert found and secret not in " ".join(found)


def test_private_repo_names_flagged():
    assert _scan("README.md", "See me/secret-project for details", ids={"me/secret-project": "private repository name"})


def test_forbidden_files_and_gitignore_rules():
    assert scan.is_forbidden("backend/.env") and scan.is_forbidden("backend/data/github_intelligence.db")
    assert not scan.is_forbidden("backend/.env.example")
    rules = [(".env", True), (".env.*", True), ("!.env.example", False), ("backend/data/", True)]
    rules = [(p.lstrip("!"), not p.startswith("!") and ign) for p, ign in rules]
    assert scan.ignored_by_rules("backend/.env", rules)
    assert not scan.ignored_by_rules("backend/.env.example", rules)
    assert scan.ignored_by_rules("backend/data/x.db", rules)
