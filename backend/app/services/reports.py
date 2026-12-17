"""Shareable repository reports: Markdown, and a print-ready HTML page (the browser's Print → Save as PDF).

Built only from stored data: the latest analysis, open findings and history. Nothing is generated here.
"""
from __future__ import annotations

import html
import re
from typing import Any

from .. import db
from ..config import APP_VERSION

SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
SECTIONS = ["security", "code_quality", "maintainability", "performance", "testing", "documentation", "dependencies",
            "configuration"]


def _t(s: Any) -> str:
    """One-line table cell text."""
    return re.sub(r"\s+", " ", str(s if s is not None else "—")).replace("|", "\\|").strip()


def _label(s: str) -> str:
    return s.replace("_", " ").capitalize()


def build_markdown(repo_id: int) -> tuple[str, str]:
    """Return (filename, markdown)."""
    repo = db.one("SELECT * FROM repos WHERE id=?", (repo_id,))
    if not repo:
        raise ValueError("Repository not found")
    a = db.decode(db.one("SELECT * FROM analyses WHERE repo_id=? AND status IN ('completed','partial') ORDER BY id "
                         "DESC LIMIT 1", (repo_id,)), "scores", "report") or {}
    report, scores = a.get("report") or {}, {k: v for k, v in (a.get("scores") or {}).items() if not k.startswith("_")}
    syn = report.get("synthesis") or {}
    ov = (report.get("overview") or {}).get("understanding") or {}
    findings = db.query("SELECT * FROM findings WHERE repo_id=? AND status='open'", (repo_id,))
    findings.sort(key=lambda f: (SEV_ORDER.get(f["severity"], 9), -(f["confidence"] or 0)))
    L: list[str] = [f"# {repo['full_name']}: repository report", ""]
    L.append(f"Generated {db.now_iso()} by GitHub Intelligence v{APP_VERSION}. "
             f"Analysed commit `{(repo.get('analyzed_sha') or '')[:10] or 'not analysed'}` on `{repo.get('default_branch')}`"
             f"{', analysis finished ' + a['finished_at'] if a.get('finished_at') else ''}.")
    L.append("")
    if repo.get("description"):
        L += [f"> {_t(repo['description'])}", ""]
    L += ["## At a glance", "", "| Metric | Value |", "|---|---|",
          f"| Overall health | {round(a['overall']) if a.get('overall') is not None else '—'} / 100 |",
          f"| Production readiness | {round(a['production_readiness']) if a.get('production_readiness') is not None else '—'} / 100 |",
          f"| Open findings | {len(findings)} |",
          f"| Language | {_t(repo.get('language'))} |", f"| Stars / forks | {repo.get('stars') or 0} / {repo.get('forks') or 0} |",
          f"| Visibility | {'private' if repo.get('private') else 'public'} |", f"| Licence | {_t(repo.get('license'))} |", ""]
    if scores:
        L += ["## Scores", "", "| Category | Score |", "|---|---|"]
        L += [f"| {_label(k)} | {round(v) if isinstance(v, (int, float)) else _t(v)} |" for k, v in scores.items()]
        L.append("")
    es = syn.get("executive_summary") or {}
    if es or ov:
        L += ["## Executive summary", ""]
        if es.get("overview") or ov.get("purpose"):
            L += [es.get("overview") or ov.get("purpose"), ""]
        if es.get("current_condition"):
            L += [f"**Current condition.** {es['current_condition']}", ""]
        for title, key in (("Major problems", "major_problems"), ("Improvement opportunities", "improvement_opportunities")):
            if es.get(key):
                L += [f"### {title}", ""] + [f"- {x}" for x in es[key]] + [""]
    for sec in SECTIONS:
        s = syn.get(sec)
        if isinstance(s, dict) and s.get("summary"):
            L += [f"## {_label(sec)}", "", s["summary"], ""]
            if s.get("strengths"):
                L += ["**Strengths**", ""] + [f"- {x}" for x in s["strengths"]] + [""]
            if s.get("weaknesses"):
                L += ["**Weaknesses**", ""] + [f"- {x}" for x in s["weaknesses"]] + [""]
    if findings:
        counts = {s: sum(f["severity"] == s for f in findings) for s in SEV_ORDER}
        L += ["## Findings", "", " · ".join(f"{n} {s}" for s, n in counts.items() if n), "",
              "| # | Severity | Category | Finding | Location | Source | Issue |", "|---|---|---|---|---|---|---|"]
        for i, f in enumerate(findings, 1):
            loc = f"`{f['file']}`" + (f":{f['line']}" if f.get("line") else "") if f.get("file") else "repository"
            src = {"github": "GitHub alert", "static": "static"}.get(f.get("source"), "AI" + ("" if f.get("verified") else ", unverified"))
            L.append(f"| {i} | {f['severity']} | {_label(f['category'] or '')} | {_t(f['title'])} | {loc} | {src} | "
                     f"{f['issue_url'] or '—'} |")
        L.append("")
        L += ["### Details", ""]
        for i, f in enumerate(findings, 1):
            L += [f"#### {i}. {f['title']}", "", f"*{f['severity']} · {_label(f['category'] or '')}*", ""]
            for lbl, key in (("Problem", "problem"), ("Why it matters", "why"), ("Solution", "solution")):
                if f.get(key):
                    L += [f"**{lbl}.** {f[key]}", ""]
            if f.get("evidence") and f.get("source") != "github":
                L += ["```", f["evidence"][:600], "```", ""]
    readiness = report.get("readiness") or syn.get("production_readiness") or []
    if readiness:
        L += ["## Production readiness", "", "| Area | Status | Note |", "|---|---|---|"]
        L += [f"| {_label(r.get('area', ''))} | {r.get('status')} | {_t(r.get('note'))} |" for r in readiness if isinstance(r, dict)]
        L.append("")
    roadmap = report.get("roadmap") or []
    for term, title in (("short", "Roadmap: short term"), ("long", "Roadmap: long term")):
        items = [r for r in roadmap if isinstance(r, dict) and r.get("term") == term]
        if items:
            L += [f"## {title}", ""]
            L += [f"{i}. **{r['title']}** ({r.get('priority')}, {r.get('complexity')} effort): {r.get('solution')}"
                  for i, r in enumerate(items, 1)]
            L.append("")
    hist = db.query("SELECT recorded_at, overall FROM health_history WHERE repo_id=? ORDER BY id DESC LIMIT 10", (repo_id,))
    if hist:
        L += ["## Health history", "", "| Date | Overall |", "|---|---|"]
        L += [f"| {h['recorded_at'][:10]} | {round(h['overall']) if h['overall'] is not None else '—'} |" for h in hist]
        L.append("")
    L += ["---", "", "AI-written sections are estimates: check findings marked *unverified* before acting on them."]
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", repo["full_name"]) + "-report.md"
    return name, "\n".join(L) + "\n"


def _inline(s: str) -> str:
    s = html.escape(s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![*\w])\*([^*]+)\*(?!\w)", r"<em>\1</em>", s)
    return re.sub(r"(https://[^\s<|]+)", r'<a href="\1">\1</a>', s)


def markdown_to_html(md: str, title: str) -> str:
    """Render the subset of Markdown that build_markdown writes."""
    out, lines, i = [], md.splitlines(), 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append("<pre>" + html.escape("\n".join(lines[i + 1:j])) + "</pre>")
            i = j + 1
            continue
        m = re.match(r"^(#{1,4}) (.*)", ln)
        if m:
            n = len(m.group(1))
            out.append(f"<h{n}>{_inline(m.group(2))}</h{n}>")
        elif ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i])
                i += 1
            cells = [[c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", r)[1:-1]] for r in rows]
            head, body = cells[0], [c for c in cells[2:]]
            out.append("<table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in body)
                       + "</tbody></table>")
            continue
        elif re.match(r"^(- |\d+\. )", ln):
            tag = "ul" if ln.startswith("- ") else "ol"
            items = []
            while i < len(lines) and re.match(r"^(- |\d+\. )", lines[i]):
                items.append(re.sub(r"^(- |\d+\. )", "", lines[i]))
                i += 1
            out.append(f"<{tag}>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + f"</{tag}>")
            continue
        elif ln.startswith("> "):
            out.append(f"<blockquote>{_inline(ln[2:])}</blockquote>")
        elif ln.strip() == "---":
            out.append("<hr>")
        elif ln.strip():
            out.append(f"<p>{_inline(ln)}</p>")
        i += 1
    css = """body{font-family:'Times New Roman',Times,serif;color:#2f241d;max-width:900px;margin:32px auto;padding:0 24px;
line-height:1.5}h1{color:#6F5849;border-bottom:3px solid #E5BF89;padding-bottom:8px}h2{color:#6F5849;margin-top:32px;
border-bottom:1px solid #E5BF89}table{border-collapse:collapse;width:100%;margin:12px 0;font-size:14px}
th,td{border:1px solid #d9c7a8;padding:6px 8px;text-align:left;vertical-align:top}th{background:#F6EBCE}
pre{background:#F6EBCE;padding:10px;white-space:pre-wrap;border-radius:6px;font-size:13px}code{background:#F6EBCE;
padding:0 3px;border-radius:3px}blockquote{border-left:4px solid #A78B71;margin:0;padding:4px 12px;color:#6F5849}
.bar{position:sticky;top:0;background:#fff;padding:8px 0;text-align:right}.bar button{font:inherit;padding:6px 14px;
background:#6F5849;color:#F6EBCE;border:0;border-radius:6px;cursor:pointer}@media print{.bar{display:none}
body{margin:0}h2{page-break-after:avoid}tr{page-break-inside:avoid}}"""
    return (f"<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title>"
            f"<style>{css}</style></head><body><div class=\"bar\"><button onclick=\"window.print()\">Print / Save as PDF"
            f"</button></div>{''.join(out)}</body></html>")
