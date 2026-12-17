"""GitHub Intelligence — local FastAPI backend.

Run:  python -m app.main     (from the backend directory)
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db, errors, security
from .analysis.analyzer import AnalysisFailed
from .config import ALLOWED_ORIGINS, APP_VERSION, FRONTEND_DIST, HOST, PORT
from .routers import activity, dashboard, repos, system, tools
from .services import jobs, scheduler
from .services.gemini import AIError, AIUnavailable
from .services.github_client import GitHubError, NotConfigured

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
for h in logging.getLogger().handlers:
    h.addFilter(security.RedactingFilter())
logging.getLogger("httpx").setLevel(logging.WARNING)  # request URLs are not needed in logs
log = logging.getLogger("ghi")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    jobs.bind_loop(asyncio.get_running_loop())
    for name in security.CREDENTIALS:
        security.register_secret(security.get_credential(name))
    scheduler.start()
    log.info("GitHub Intelligence v%s ready on http://%s:%s", APP_VERSION, HOST, PORT)
    yield
    if scheduler.scheduler.running:
        scheduler.scheduler.shutdown(wait=False)


app = FastAPI(title="GitHub Intelligence", version=APP_VERSION, lifespan=lifespan, docs_url="/api/docs",
              openapi_url="/api/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_credentials=False,
                   allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type"])

ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


@app.middleware("http")
async def local_only(request: Request, call_next):
    """Defend the local API against DNS rebinding and cross-site requests from other web pages."""
    host = (request.headers.get("host") or "").rsplit(":", 1)[0]
    if host not in ALLOWED_HOSTS:
        return JSONResponse({"detail": "Host not allowed"}, status_code=403)
    origin = request.headers.get("origin")
    is_webhook = request.url.path == "/api/webhooks/github"
    if origin and origin not in ALLOWED_ORIGINS and not is_webhook:
        return JSONResponse({"detail": "Origin not allowed"}, status_code=403)
    if request.method in ("POST", "PUT", "DELETE") and not is_webhook and request.url.path.startswith("/api/"):
        # Browsers always send Origin on cross-site state-changing requests; require same-site JSON.
        ctype = request.headers.get("content-type", "")
        if request.headers.get("content-length", "0") not in ("0", "") and "application/json" not in ctype:
            return JSONResponse({"detail": "JSON required"}, status_code=415)
        if origin is None:
            ref = request.headers.get("referer")
            if ref and f"{urlparse(ref).scheme}://{urlparse(ref).netloc}" not in ALLOWED_ORIGINS:
                return JSONResponse({"detail": "Origin not allowed"}, status_code=403)
    return await call_next(request)


@app.exception_handler(NotConfigured)
async def not_configured(_: Request, e: NotConfigured):
    return JSONResponse({"detail": e.message, "code": "github_not_configured",
                         "help": errors.explain(e.message, "github_not_configured")}, status_code=400)


@app.exception_handler(GitHubError)
async def github_error(_: Request, e: GitHubError):
    status = 401 if e.status == 401 else 404 if e.status == 404 else 429 if e.status == 429 else 502
    return JSONResponse({"detail": f"GitHub: {e.message}", "code": "github_error",
                         "help": errors.explain(str(e))}, status_code=status)


@app.exception_handler(AIUnavailable)
async def ai_unavailable(_: Request, e: AIUnavailable):
    return JSONResponse({"detail": str(e), "code": "ai_unavailable", "help": errors.explain(str(e))}, status_code=400)


@app.exception_handler(AIError)
async def ai_error(_: Request, e: AIError):
    return JSONResponse({"detail": str(e), "code": "ai_error", "help": errors.explain(str(e))}, status_code=502)


@app.exception_handler(AnalysisFailed)
async def analysis_failed(_: Request, e: AnalysisFailed):
    return JSONResponse({"detail": str(e), "code": "analysis_failed", "help": errors.explain(str(e))}, status_code=500)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, e: Exception):
    """Last resort: answer with a readable JSON explanation instead of a bare "Internal Server Error"."""
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    msg = security.scrub(f"{type(e).__name__}: {e}")[:500]
    return JSONResponse({"detail": msg, "code": "internal_error", "help": errors.explain(msg)}, status_code=500)


for r in (system.router, dashboard.router, repos.router, activity.router, tools.router):
    app.include_router(r)

# Serve the built frontend (npm run build) from the same origin when present.
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        f = (FRONTEND_DIST / path).resolve()
        if path and f.is_file() and FRONTEND_DIST.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(FRONTEND_DIST / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host=HOST, port=PORT, reload=False)
