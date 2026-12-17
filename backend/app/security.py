"""Credential storage, secret detection/redaction and sensitive-file filtering.

Rules enforced here:
* Credentials live in the OS credential store (Windows Credential Manager, Linux Secret
  Service / KWallet) via `keyring`, or in environment variables. On Linux machines without
  a keyring (servers, WSL) they fall back to backend/data/.credentials.json, readable only by
  the owner (chmod 600) and git-ignored. They are never written to the database and never
  returned to the frontend.
* Any text that leaves the machine for Gemini passes through `redact_secrets`.
* Detected secrets are reported by type + location only, never by value.
"""
from __future__ import annotations

import fnmatch
import logging
import math
import os
import re
from dataclasses import dataclass

log = logging.getLogger("ghi.security")

KEYRING_SERVICE = "github-intelligence"
CREDENTIALS = {"github_token": "GITHUB_TOKEN", "gemini_api_key": "GEMINI_API_KEY"}

try:  # keyring is optional at runtime: fall back to env-only if no backend exists.
    import keyring
    from keyring.errors import KeyringError
except Exception:  # pragma: no cover
    keyring = None  # type: ignore[assignment]
    KeyringError = Exception  # type: ignore[misc,assignment]


def _keyring_usable() -> bool:
    if keyring is None:
        return False
    try:
        return keyring.get_keyring().priority > 0  # the "fail"/"null" backends have priority <= 0
    except Exception:  # pragma: no cover
        return False


def _file() -> "Path":
    from pathlib import Path

    from .config import DATA_DIR
    return Path(DATA_DIR) / ".credentials.json"


def _file_read() -> dict[str, str]:
    import json

    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _file_write(data: dict[str, str]) -> None:
    import json

    f = _file()
    if not data:
        f.unlink(missing_ok=True)
        return
    # Create with owner-only permissions before writing any secret into it.
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    try:
        os.chmod(f, 0o600)
    except OSError:  # pragma: no cover
        pass


def get_credential(name: str) -> str | None:
    """Environment variable wins (explicit operator choice), then the OS keyring, then the local fallback file."""
    env = os.getenv(CREDENTIALS[name], "").strip()
    if env:
        return env
    if _keyring_usable():
        try:
            v = keyring.get_password(KEYRING_SERVICE, name)
            if v:
                return v.strip()
        except KeyringError as e:  # pragma: no cover
            log.warning("Credential store unavailable: %s", type(e).__name__)
    return (_file_read().get(name) or "").strip() or None


def credential_source(name: str) -> str | None:
    if os.getenv(CREDENTIALS[name], "").strip():
        return "environment"
    if _keyring_usable():
        try:
            if keyring.get_password(KEYRING_SERVICE, name):
                return "keyring"
        except KeyringError:
            pass
    return "file" if _file_read().get(name) else None


def set_credential(name: str, value: str) -> None:
    value = value.strip()
    if _keyring_usable():
        try:
            keyring.set_password(KEYRING_SERVICE, name, value)
            register_secret(value)
            return
        except KeyringError as e:  # e.g. a locked or missing Secret Service on Linux
            log.warning("OS credential store refused the value (%s); using the local credentials file", type(e).__name__)
    data = _file_read()
    data[name] = value
    _file_write(data)
    register_secret(value)


def delete_credential(name: str) -> None:
    if keyring is not None:
        try:
            keyring.delete_password(KEYRING_SERVICE, name)
        except Exception:
            pass
    data = _file_read()
    if data.pop(name, None) is not None:
        _file_write(data)


def mask(value: str | None) -> str | None:
    if not value:
        return None
    return f"{value[:4]}…{value[-4:]}" if len(value) > 12 else "••••"


# ---------------------------------------------------------------------------
# Log redaction: known credentials are scrubbed from every log record.
# ---------------------------------------------------------------------------
_known_secrets: set[str] = set()


def register_secret(value: str | None) -> None:
    if value and len(value) >= 8:
        _known_secrets.add(value)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        clean = scrub(msg)
        if clean != msg:
            record.msg, record.args = clean, ()
        return True


def scrub(text: str) -> str:
    for s in _known_secrets:
        if s in text:
            text = text.replace(s, "[REDACTED]")
    return redact_secrets(text)[0]


# ---------------------------------------------------------------------------
# Secret detection
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SecretPattern:
    kind: str
    regex: re.Pattern[str]
    group: int = 0


SECRET_PATTERNS: list[SecretPattern] = [
    SecretPattern("AWS access key ID", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    SecretPattern("GitHub token", re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    SecretPattern("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}\b")),
    SecretPattern("Google API key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    SecretPattern("OpenAI API key", re.compile(r"\bsk-(proj-)?[A-Za-z0-9_\-]{32,}\b")),
    SecretPattern("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{32,}\b")),
    SecretPattern("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    SecretPattern("Stripe secret key", re.compile(r"\b(sk|rk)_live_[0-9a-zA-Z]{20,}\b")),
    SecretPattern("Twilio API key", re.compile(r"\bSK[0-9a-fA-F]{32}\b")),
    SecretPattern("SendGrid API key", re.compile(r"\bSG\.[A-Za-z0-9_\-]{22}\.[A-Za-z0-9_\-]{43}\b")),
    SecretPattern("Private key block", re.compile(r"-----BEGIN (RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY( BLOCK)?-----")),
    SecretPattern("JSON Web Token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    SecretPattern(
        "Credentials in connection string",
        re.compile(r"\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@'\"]{1,64}:([^\s@/'\"]{3,128})@[^\s'\"]+", re.I),
        1,
    ),
    SecretPattern(
        "Hardcoded credential assignment",
        re.compile(
            r"""(?ix)\b([a-z0-9_.-]*(?:password|passwd|pwd|secret|api[_-]?key|apikey|access[_-]?token|auth[_-]?token|client[_-]?secret|private[_-]?key)[a-z0-9_.-]*)
                \s*[:=]\s*(?:f|b|r)?["']([^"'\s]{8,200})["']"""
        ),
        2,
    ),
]

_PLACEHOLDER = re.compile(
    r"(?i)^(x+|\*+|\.+|<.*>|\$\{.*\}|\{\{.*\}\}|%\(.*\)s|your[_-].*|changeme|example.*|dummy.*|test.*|sample.*|"
    r"placeholder.*|replace.*|xxx.*|todo|none|null|undefined|process\.env.*|os\.environ.*|env\(.*)$"
)


def _entropy(s: str) -> float:
    if not s:
        return 0.0
    freq = {c: s.count(c) for c in set(s)}
    return -sum((n / len(s)) * math.log2(n / len(s)) for n in freq.values())


@dataclass
class SecretHit:
    kind: str
    line: int


def find_secrets(text: str) -> list[SecretHit]:
    hits: list[SecretHit] = []
    seen: set[tuple[str, int]] = set()
    for pat in SECRET_PATTERNS:
        for m in pat.regex.finditer(text):
            value = m.group(pat.group) if pat.group else m.group(0)
            if pat.kind in ("Hardcoded credential assignment", "Credentials in connection string"):
                if _PLACEHOLDER.match(value) or _entropy(value) < 2.5:
                    continue
            line = text.count("\n", 0, m.start()) + 1
            if (pat.kind, line) not in seen:
                seen.add((pat.kind, line))
                hits.append(SecretHit(pat.kind, line))
    return hits


def redact_secrets(text: str) -> tuple[str, int]:
    """Replace detected secret values with a marker. Returns (text, number_of_redactions)."""
    count = 0

    def _sub(pat: SecretPattern):
        def repl(m: re.Match[str]) -> str:
            nonlocal count
            value = m.group(pat.group) if pat.group else m.group(0)
            if pat.group and (_PLACEHOLDER.match(value) or _entropy(value) < 2.5):
                return m.group(0)
            count += 1
            if pat.group:
                s, e = m.span(pat.group)
                base = m.start()
                full = m.group(0)
                return full[: s - base] + "[REDACTED_SECRET]" + full[e - base:]
            return "[REDACTED_SECRET]"
        return repl

    for pat in SECRET_PATTERNS:
        text = pat.regex.sub(_sub(pat), text)
    return text, count


# ---------------------------------------------------------------------------
# Sensitive / irrelevant file filtering
# ---------------------------------------------------------------------------
DEFAULT_SENSITIVE_PATTERNS = [
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "*.kdbx", ".npmrc", ".pypirc", ".netrc",
    "credentials*", "*secret*", "*.tfstate", "*.tfstate.*", "service-account*.json",
    "*.sqlite", "*.sqlite3", "*.db", ".htpasswd", "*.ovpn", "wp-config.php",
]
ENV_TEMPLATE_NAMES = {".env.example", ".env.sample", ".env.template", ".env.dist", "env.example"}

SKIP_DIRS = {
    "node_modules", ".git", "dist", "build", "out", "target", "vendor", "__pycache__", ".venv", "venv",
    "env", ".next", ".nuxt", ".cache", "coverage", ".idea", ".vscode", "bower_components", ".gradle",
    "Pods", "DerivedData", ".terraform", "site-packages", ".pytest_cache", ".mypy_cache", "bin", "obj",
}
BINARY_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".svg", ".pdf", ".zip", ".tar", ".gz", ".tgz",
    ".rar", ".7z", ".jar", ".war", ".class", ".exe", ".dll", ".so", ".dylib", ".bin", ".o", ".a", ".lib",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".wav", ".ogg", ".mov", ".avi", ".webm",
    ".psd", ".ai", ".sketch", ".fig", ".pyc", ".pyo", ".whl", ".egg", ".npy", ".npz", ".pkl", ".pt", ".pth",
    ".h5", ".onnx", ".parquet", ".avro", ".xlsx", ".xls", ".docx", ".doc", ".pptx", ".ppt", ".ipynb_checkpoints",
}
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Pipfile.lock", "Cargo.lock",
             "composer.lock", "Gemfile.lock", "go.sum", "bun.lockb", "uv.lock"}


def is_sensitive_path(path: str, extra_patterns: list[str] | None = None) -> bool:
    name = path.rsplit("/", 1)[-1]
    if name.lower() in ENV_TEMPLATE_NAMES:
        return False
    for pat in DEFAULT_SENSITIVE_PATTERNS + (extra_patterns or []):
        if fnmatch.fnmatch(name.lower(), pat.lower()) or fnmatch.fnmatch(path.lower(), pat.lower()):
            return True
    return False


def is_excluded_path(path: str, patterns: list[str] | None) -> bool:
    """User-configured exclusions (Settings → Privacy). `dir/` or `dir/**` excludes a folder; globs match the path
    or the file name."""
    p = path.lower()
    for pat in patterns or []:
        pat = pat.strip().lower()
        if not pat:
            continue
        if pat.endswith("/**"):
            pat = pat[:-3] + "/"
        if pat.endswith("/") and (p.startswith(pat) or f"/{pat}" in f"/{p}"):
            return True
        if fnmatch.fnmatch(p, pat) or fnmatch.fnmatch(p.rsplit("/", 1)[-1], pat):
            return True
    return False


def is_skipped_path(path: str) -> bool:
    parts = path.split("/")
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return True
    name = parts[-1]
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext in BINARY_EXT or name in LOCKFILES:
        return True
    return name.endswith((".min.js", ".min.css", ".map", ".bundle.js", ".chunk.js"))


# ---------------------------------------------------------------------------
# Prompt-injection hardening for untrusted repository content
# ---------------------------------------------------------------------------
UNTRUSTED_OPEN = "<<<UNTRUSTED_REPOSITORY_CONTENT"
UNTRUSTED_CLOSE = "UNTRUSTED_REPOSITORY_CONTENT>>>"


def fence_untrusted(label: str, content: str) -> str:
    """Wrap untrusted content in delimiters the content itself cannot forge."""
    content = content.replace(UNTRUSTED_OPEN, "[delimiter removed]").replace(UNTRUSTED_CLOSE, "[delimiter removed]")
    safe_label = re.sub(r"[^\w./@#: -]", "_", label)[:300]
    return f"{UNTRUSTED_OPEN} source=\"{safe_label}\"\n{content}\n{UNTRUSTED_CLOSE}"
