"""Async GitHub REST + GraphQL client.

* Token comes from env/keyring (never logged).
* Primary and secondary rate limits are respected (waits up to a cap, then fails loudly).
* Conditional requests with ETags: 304 responses do not consume rate limit.
* Only GET/POST/PATCH to an allow-listed set of write endpoints are exposed.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any, AsyncIterator
from urllib.parse import quote

import httpx

from .. import security
from ..config import GITHUB_API

log = logging.getLogger("ghi.github")

MAX_RATE_WAIT = 90  # seconds we are willing to sleep for a rate-limit reset inside one request


class GitHubError(Exception):
    def __init__(self, status: int, message: str, url: str = ""):
        super().__init__(f"GitHub API {status}: {message}")
        self.status = status
        self.message = message
        self.url = url


class NotConfigured(GitHubError):
    def __init__(self) -> None:
        super().__init__(401, "GitHub token is not configured. Add one in Settings.")


class GitHubClient:
    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._token: str | None = None
        self._etags: dict[str, tuple[str, Any, dict[str, str]]] = {}
        self.rate: dict[str, Any] = {}
        self.scopes: list[str] = []
        self._lock = asyncio.Lock()

    # -- lifecycle ---------------------------------------------------------
    def _ensure(self) -> httpx.AsyncClient:
        token = security.get_credential("github_token")
        if not token:
            raise NotConfigured()
        if self._client is None or token != self._token:
            security.register_secret(token)
            self._token = token
            self._etags.clear()
            self._client = httpx.AsyncClient(
                base_url=GITHUB_API,
                timeout=httpx.Timeout(30.0, connect=10.0),
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "github-intelligence-local",
                },
            )
        return self._client

    def reset(self) -> None:
        self._token = None
        self._client = None
        self._etags.clear()

    @property
    def configured(self) -> bool:
        return bool(security.get_credential("github_token"))

    # -- core request --------------------------------------------------------
    async def _request(self, method: str, url: str, *, params: dict | None = None, json: Any = None,
                       headers: dict | None = None, raw: bool = False) -> tuple[Any, httpx.Headers]:
        client = self._ensure()
        cache_key = f"{url}?{sorted((params or {}).items())}" if method == "GET" and not raw else None
        hdrs = dict(headers or {})
        if cache_key and cache_key in self._etags:
            hdrs["If-None-Match"] = self._etags[cache_key][0]

        for attempt in range(5):
            try:
                resp = await client.request(method, url, params=params, json=json, headers=hdrs)
            except httpx.TransportError as e:
                if attempt == 4:
                    raise GitHubError(0, f"Network error contacting GitHub ({type(e).__name__})", url) from e
                await asyncio.sleep(2 ** attempt)
                continue

            self._track_rate(resp)
            if resp.status_code == 304 and cache_key in self._etags:
                _, data, saved_headers = self._etags[cache_key]
                return data, httpx.Headers(saved_headers)

            if resp.status_code in (403, 429) and self._is_rate_limited(resp):
                wait = self._rate_wait(resp, attempt)
                if wait > MAX_RATE_WAIT:
                    raise GitHubError(429, f"Rate limit exceeded; resets in {int(wait)}s", url)
                log.warning("GitHub rate limited; waiting %.0fs", wait)
                await asyncio.sleep(wait)
                continue
            if resp.status_code in (500, 502, 503, 504) and attempt < 4:
                await asyncio.sleep(2 ** attempt)
                continue
            if resp.status_code == 202 and method == "GET" and attempt < 4:
                # Statistics endpoints compute asynchronously.
                await asyncio.sleep(2)
                continue
            if resp.status_code >= 400:
                msg = ""
                try:
                    body = resp.json()
                    msg = body.get("message", "")
                    if body.get("errors"):
                        msg += f" ({body['errors']})"
                except ValueError:
                    msg = resp.text[:200]
                raise GitHubError(resp.status_code, security.scrub(msg) or resp.reason_phrase, url)

            if raw:
                return resp.content, resp.headers
            data = resp.json() if resp.content else None
            if cache_key and resp.headers.get("ETag"):
                if len(self._etags) > 4000:
                    self._etags.clear()
                link = resp.headers.get("Link", "")
                self._etags[cache_key] = (resp.headers["ETag"], data, {"Link": link} if link else {})
            return data, resp.headers
        raise GitHubError(0, "GitHub request failed after retries", url)

    def _track_rate(self, resp: httpx.Response) -> None:
        h = resp.headers
        if "X-RateLimit-Remaining" in h:
            res = h.get("X-RateLimit-Resource", "core")
            self.rate[res] = {
                "limit": int(h.get("X-RateLimit-Limit", 0)),
                "remaining": int(h.get("X-RateLimit-Remaining", 0)),
                "reset": int(h.get("X-RateLimit-Reset", 0)),
            }
        if "X-OAuth-Scopes" in h:
            self.scopes = [s.strip() for s in h["X-OAuth-Scopes"].split(",") if s.strip()]

    @staticmethod
    def _is_rate_limited(resp: httpx.Response) -> bool:
        if resp.headers.get("X-RateLimit-Remaining") == "0" or "Retry-After" in resp.headers:
            return True
        try:
            return "rate limit" in resp.json().get("message", "").lower()
        except ValueError:
            return False

    @staticmethod
    def _rate_wait(resp: httpx.Response, attempt: int) -> float:
        if "Retry-After" in resp.headers:
            return float(resp.headers["Retry-After"])
        reset = resp.headers.get("X-RateLimit-Reset")
        if reset and resp.headers.get("X-RateLimit-Remaining") == "0":
            return max(1.0, int(reset) - time.time() + 1)
        return 60.0 * (attempt + 1)  # secondary limit without hints

    # -- helpers -------------------------------------------------------------
    async def get(self, url: str, **params: Any) -> Any:
        data, _ = await self._request("GET", url, params=params or None)
        return data

    async def paginate(self, url: str, *, max_pages: int = 50, **params: Any) -> AsyncIterator[Any]:
        params.setdefault("per_page", 100)
        next_url: str | None = url
        page = 0
        while next_url and page < max_pages:
            data, headers = await self._request("GET", next_url, params=params if page == 0 else None)
            page += 1
            items = data.get("items", []) if isinstance(data, dict) else (data or [])
            for item in items:
                yield item
            m = re.search(r'<([^>]+)>;\s*rel="next"', headers.get("Link", ""))
            next_url = m.group(1) if m else None

    async def get_all(self, url: str, *, max_pages: int = 50, **params: Any) -> list[Any]:
        return [i async for i in self.paginate(url, max_pages=max_pages, **params)]

    async def count(self, url: str, **params: Any) -> int:
        """Count items of a list endpoint with one request using per_page=1 and the Link header."""
        data, headers = await self._request("GET", url, params={**params, "per_page": 1})
        m = re.search(r'[?&]page=(\d+)>;\s*rel="last"', headers.get("Link", ""))
        if m:
            return int(m.group(1))
        return len(data or [])

    async def search_count(self, q: str, kind: str = "issues") -> int:
        data, _ = await self._request("GET", f"/search/{kind}", params={"q": q, "per_page": 1})
        return int(data.get("total_count", 0))

    async def graphql(self, query: str, variables: dict | None = None) -> dict[str, Any]:
        data, _ = await self._request("POST", "/graphql", json={"query": query, "variables": variables or {}})
        if data.get("errors") and not data.get("data"):
            raise GitHubError(400, "; ".join(e.get("message", "") for e in data["errors"])[:300], "/graphql")
        return data.get("data") or {}

    async def file_content(self, owner: str, repo: str, path: str, ref: str) -> bytes:
        content, _ = await self._request(
            "GET", f"/repos/{owner}/{repo}/contents/{quote(path)}",
            headers={"Accept": "application/vnd.github.raw+json"}, raw=True,
            params={"ref": ref},
        )
        return content

    async def job_log(self, full_name: str, job_id: int, max_bytes: int = 400_000) -> str:
        """Plain-text log of one Actions job. GitHub answers with a redirect to short-lived storage; httpx drops the
        Authorization header when the redirect leaves api.github.com, so the token is never sent there."""
        client = self._ensure()
        try:
            resp = await client.get(f"/repos/{full_name}/actions/jobs/{job_id}/logs", follow_redirects=True)
        except httpx.TransportError as e:
            raise GitHubError(0, f"Network error fetching job log ({type(e).__name__})") from e
        self._track_rate(resp)
        if resp.status_code >= 400:
            raise GitHubError(resp.status_code, "Job log is not available (expired, or the token lacks Actions: read)")
        return resp.content[-max_bytes:].decode("utf-8", "replace")

    # -- validated write operations -------------------------------------------
    async def create_issue(self, owner: str, repo: str, title: str, body: str, labels: list[str]) -> dict:
        if not title.strip() or len(title) > 256:
            raise ValueError("Issue title must be 1-256 characters")
        if len(body) > 60000:
            raise ValueError("Issue body too long")
        data, _ = await self._request("POST", f"/repos/{owner}/{repo}/issues",
                                      json={"title": title, "body": body, "labels": labels})
        return data

    async def ensure_label(self, owner: str, repo: str, name: str, color: str, description: str) -> None:
        try:
            await self._request("GET", f"/repos/{owner}/{repo}/labels/{quote(name)}")
        except GitHubError as e:
            if e.status != 404:
                raise
            try:
                await self._request("POST", f"/repos/{owner}/{repo}/labels",
                                    json={"name": name, "color": color, "description": description[:100]})
            except GitHubError as e2:
                if e2.status != 422:  # already exists (race)
                    raise


github = GitHubClient()
