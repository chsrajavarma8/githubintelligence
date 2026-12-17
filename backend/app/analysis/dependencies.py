"""Dependency analysis: manifest parsing, vulnerability lookup (OSV.dev) and latest-version checks.

Only package names and versions are sent to OSV / npm / PyPI, and only when
privacy.external_dependency_lookups is enabled. Nothing is ever upgraded automatically.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import tomllib
from typing import Any

import httpx

log = logging.getLogger("ghi.deps")

VERSION_RX = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?")
PEP508_RX = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$")
DEPRECATED_PY = {"nose", "pycrypto", "distribute", "sklearn", "pep8"}


def _version(spec: str | None) -> str | None:
    if not spec:
        return None
    m = VERSION_RX.search(spec)
    if not m:
        return None
    return ".".join(g or "0" for g in m.groups())


def _vtuple(v: str | None) -> tuple[int, int, int] | None:
    if not v:
        return None
    m = VERSION_RX.search(v)
    if not m:
        return None
    return tuple(int(g or 0) for g in m.groups())  # type: ignore[return-value]


def parse_manifests(files: dict[str, str], lock_versions: dict[str, str] | None = None) -> list[dict[str, Any]]:
    deps: list[dict[str, Any]] = []
    lock_versions = lock_versions or {}
    for path, text in files.items():
        name = path.rsplit("/", 1)[-1]
        try:
            if name == "package.json":
                pj = json.loads(text)
                for section, dev in (("dependencies", False), ("devDependencies", True), ("peerDependencies", False)):
                    for pkg, spec in (pj.get(section) or {}).items():
                        if not isinstance(spec, str) or spec.startswith(("file:", "link:", "workspace:", "git", "http")):
                            continue
                        deps.append({"name": pkg, "spec": spec, "ecosystem": "npm", "dev": dev, "manifest": path,
                                     "version": lock_versions.get(f"npm:{pkg}") or _version(spec),
                                     "resolved_from_lock": f"npm:{pkg}" in lock_versions})
            elif re.match(r"requirements.*\.txt$", name):
                for line in text.splitlines():
                    line = line.split("#", 1)[0].strip()
                    if not line or line.startswith(("-", "git+", "http")):
                        continue
                    m = PEP508_RX.match(line)
                    if m:
                        deps.append({"name": m.group(1), "spec": m.group(3).strip() or "*", "ecosystem": "PyPI",
                                     "dev": "dev" in name, "manifest": path,
                                     "version": _version(m.group(3)) if "==" in m.group(3) or ">=" in m.group(3) else None})
            elif name == "pyproject.toml":
                t = tomllib.loads(text)
                for d in (t.get("project") or {}).get("dependencies", []) or []:
                    m = PEP508_RX.match(d)
                    if m:
                        deps.append({"name": m.group(1), "spec": m.group(3).split(";")[0].strip() or "*",
                                     "ecosystem": "PyPI", "dev": False, "manifest": path,
                                     "version": _version(m.group(3))})
                for grp, items in ((t.get("project") or {}).get("optional-dependencies") or {}).items():
                    for d in items:
                        m = PEP508_RX.match(d)
                        if m:
                            deps.append({"name": m.group(1), "spec": m.group(3).strip() or "*", "ecosystem": "PyPI",
                                         "dev": grp in ("dev", "test", "tests", "lint"), "manifest": path,
                                         "version": _version(m.group(3))})
                poetry = ((t.get("tool") or {}).get("poetry") or {})
                for section, dev in (("dependencies", False), ("dev-dependencies", True)):
                    for pkg, spec in (poetry.get(section) or {}).items():
                        if pkg.lower() == "python":
                            continue
                        s = spec if isinstance(spec, str) else (spec.get("version", "*") if isinstance(spec, dict) else "*")
                        deps.append({"name": pkg, "spec": s, "ecosystem": "PyPI", "dev": dev, "manifest": path,
                                     "version": _version(s)})
            elif name == "go.mod":
                for m in re.finditer(r"^\s*(?:require\s+)?([\w./-]+\.[\w./-]+)\s+(v[\d.]+[\w.+-]*)", text, re.M):
                    deps.append({"name": m.group(1), "spec": m.group(2), "ecosystem": "Go", "dev": False,
                                 "manifest": path, "version": m.group(2).lstrip("v")})
            elif name == "Cargo.toml":
                t = tomllib.loads(text)
                for section, dev in (("dependencies", False), ("dev-dependencies", True)):
                    for pkg, spec in (t.get(section) or {}).items():
                        s = spec if isinstance(spec, str) else (spec.get("version", "*") if isinstance(spec, dict) else "*")
                        deps.append({"name": pkg, "spec": s, "ecosystem": "crates.io", "dev": dev, "manifest": path,
                                     "version": _version(s)})
        except (ValueError, tomllib.TOMLDecodeError, AttributeError) as e:
            log.info("Could not parse %s: %s", path, type(e).__name__)
    return deps


def lock_versions_from_package_lock(text: str) -> dict[str, str]:
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    out: dict[str, str] = {}
    for key, meta in (data.get("packages") or {}).items():
        if key.startswith("node_modules/") and key.count("node_modules/") == 1 and isinstance(meta, dict):
            if meta.get("version"):
                out[f"npm:{key[len('node_modules/'):]}"] = meta["version"]
    for pkg, meta in (data.get("dependencies") or {}).items():  # lockfile v1
        if isinstance(meta, dict) and meta.get("version"):
            out.setdefault(f"npm:{pkg}", meta["version"])
    return out


async def _osv(client: httpx.AsyncClient, deps: list[dict]) -> None:
    queryable = [d for d in deps if d.get("version")][:300]
    if not queryable:
        return
    resp = await client.post("https://api.osv.dev/v1/querybatch", json={"queries": [
        {"package": {"name": d["name"], "ecosystem": d["ecosystem"]}, "version": d["version"]} for d in queryable]})
    resp.raise_for_status()
    results = resp.json().get("results", [])
    ids: set[str] = set()
    for d, r in zip(queryable, results):
        d["vulns"] = [{"id": v["id"]} for v in (r.get("vulns") or [])]
        ids.update(v["id"] for v in d["vulns"])
    details: dict[str, dict] = {}
    sem = asyncio.Semaphore(6)

    async def get(vid: str) -> None:
        async with sem:
            try:
                rr = await client.get(f"https://api.osv.dev/v1/vulns/{vid}")
                if rr.status_code == 200:
                    v = rr.json()
                    sev = ((v.get("database_specific") or {}).get("severity") or "").lower()
                    sev = {"moderate": "medium"}.get(sev, sev) or "high"
                    fixed = [e.get("fixed") for a in v.get("affected", []) for rg in a.get("ranges", [])
                             for e in rg.get("events", []) if e.get("fixed")]
                    details[vid] = {"summary": (v.get("summary") or v.get("details") or "")[:300], "severity": sev,
                                    "aliases": v.get("aliases", [])[:3], "fixed_in": fixed[:3],
                                    "url": f"https://osv.dev/vulnerability/{vid}"}
            except httpx.HTTPError:
                pass

    await asyncio.gather(*(get(i) for i in list(ids)[:60]))
    for d in queryable:
        d["vulns"] = [{**v, **details.get(v["id"], {"severity": "high", "summary": "", "url":
                       f"https://osv.dev/vulnerability/{v['id']}"})} for v in d.get("vulns", [])]


async def _latest(client: httpx.AsyncClient, deps: list[dict]) -> None:
    sem = asyncio.Semaphore(8)
    targets = [d for d in deps if d["ecosystem"] in ("npm", "PyPI")][:80]

    async def one(d: dict) -> None:
        async with sem:
            try:
                if d["ecosystem"] == "npm":
                    name = d["name"].replace("/", "%2F")
                    r = await client.get(f"https://registry.npmjs.org/{name}/latest")
                    if r.status_code == 200:
                        j = r.json()
                        d["latest"] = j.get("version")
                        if j.get("deprecated"):
                            d["deprecated"] = str(j["deprecated"])[:200]
                else:
                    r = await client.get(f"https://pypi.org/pypi/{d['name']}/json")
                    if r.status_code == 200:
                        info = r.json().get("info", {})
                        d["latest"] = info.get("version")
                        classifiers = info.get("classifiers") or []
                        if any("Inactive" in c for c in classifiers):
                            d["deprecated"] = "Marked inactive on PyPI"
            except httpx.HTTPError:
                pass

    await asyncio.gather(*(one(d) for d in targets))


def _outdated(d: dict) -> str | None:
    cur, lat = _vtuple(d.get("version")), _vtuple(d.get("latest"))
    if not cur or not lat or cur >= lat:
        return None
    if lat[0] > cur[0]:
        return "major"
    if lat[1] > cur[1]:
        return "minor"
    return "patch"


def find_unused(deps: list[dict], source_texts: dict[str, str], coverage: float) -> list[str]:
    """Packages never referenced in any reviewed source file. Only meaningful with high coverage."""
    if coverage < 0.8 or not source_texts:
        return []
    blob = "\n".join(source_texts.values())
    unused = []
    for d in deps:
        if d["dev"] or d["ecosystem"] not in ("npm", "PyPI"):
            continue
        n = d["name"]
        if n.startswith("@types/"):
            continue
        candidates = {n, n.replace("-", "_"), n.split("/")[-1]}
        if d["ecosystem"] == "PyPI":
            candidates |= {n.lower().replace("-", "_"), n.lower().replace("python-", "").replace("-", "_"),
                           n.lower().replace("py", "", 1)}
        if not any(c and c in blob for c in candidates):
            unused.append(n)
    return unused


def conflicts(deps: list[dict]) -> list[dict]:
    by: dict[tuple[str, str], set[str]] = {}
    for d in deps:
        by.setdefault((d["ecosystem"], d["name"].lower()), set()).add(d["spec"])
    return [{"name": k[1], "ecosystem": k[0], "specs": sorted(v)} for k, v in by.items() if len(v) > 1]


async def analyze(deps: list[dict], *, external: bool, source_texts: dict[str, str], coverage: float
                  ) -> dict[str, Any]:
    looked_up = False
    if external and deps:
        try:
            async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "github-intelligence-local"}) as client:
                await asyncio.gather(_osv(client, deps), _latest(client, deps), return_exceptions=False)
            looked_up = True
        except httpx.HTTPError as e:
            log.warning("Dependency lookups failed: %s", type(e).__name__)
    for d in deps:
        d["outdated"] = _outdated(d)
        if d["ecosystem"] == "PyPI" and d["name"].lower() in DEPRECATED_PY:
            d.setdefault("deprecated", "Package is deprecated/unmaintained")
    vulnerable = [d for d in deps if d.get("vulns")]
    return {
        "total": len(deps),
        "ecosystems": sorted({d["ecosystem"] for d in deps}),
        "external_lookups": looked_up,
        "packages": deps[:400],
        "vulnerable": [{"name": d["name"], "version": d.get("version"), "ecosystem": d["ecosystem"],
                        "manifest": d["manifest"], "vulns": d["vulns"]} for d in vulnerable],
        "outdated": [{"name": d["name"], "current": d.get("version"), "latest": d.get("latest"),
                      "level": d["outdated"], "manifest": d["manifest"]} for d in deps if d.get("outdated")],
        "deprecated": [{"name": d["name"], "reason": d["deprecated"], "manifest": d["manifest"]}
                       for d in deps if d.get("deprecated")],
        "possibly_unused": find_unused(deps, source_texts, coverage),
        "unused_check_possible": coverage >= 0.8,
        "conflicts": conflicts(deps),
    }
