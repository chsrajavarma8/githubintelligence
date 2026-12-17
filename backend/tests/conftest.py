import os
import sys
import tempfile
from pathlib import Path

# Isolated database and no real credentials for every test run.
_tmp = tempfile.mkdtemp(prefix="ghi-test-")
os.environ["GHI_DATA_DIR"] = _tmp
os.environ["GITHUB_TOKEN"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["GHI_DISABLE_DESKTOP"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from app import db  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    db.init()
    for t in ("settings", "account", "repos", "analyses", "findings", "health_history", "issues", "pulls", "ai_issues",
              "notifications", "commands", "ai_usage", "jobs", "insights", "workflow_runs"):
        db.execute(f"DELETE FROM {t}")
    yield
