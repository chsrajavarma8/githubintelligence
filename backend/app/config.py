"""Process-level configuration loaded from environment variables / backend/.env.

User-tunable behaviour lives in the database (see services/settings_store.py);
this module only holds things needed before the database is available.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

DATA_DIR = Path(os.getenv("GHI_DATA_DIR", BACKEND_DIR / "data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "github_intelligence.db"

HOST = os.getenv("GHI_HOST", "127.0.0.1")
PORT = int(os.getenv("GHI_PORT", "8765"))

# Origins allowed to call the API (the Vite dev server and the built UI served by FastAPI).
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "GHI_ALLOWED_ORIGINS",
        f"http://localhost:5173,http://127.0.0.1:5173,http://localhost:{PORT},http://127.0.0.1:{PORT}",
    ).split(",")
    if o.strip()
]

# Optional secret used to verify GitHub webhook signatures (X-Hub-Signature-256).
WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "")

GITHUB_API = os.getenv("GITHUB_API_URL", "https://api.github.com")

FRONTEND_DIST = BACKEND_DIR.parent / "frontend" / "dist"

APP_VERSION = "1.0.1"

# Bumped whenever the analysis pipeline changes in a way that invalidates cached results.
ANALYZER_VERSION = "1.0.0"
