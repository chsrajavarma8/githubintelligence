"""Background monitoring with APScheduler.

* monitor  — full sync + analysis of repositories whose head commit changed (configurable frequency)
* activity — lightweight issue/PR refresh for notifications (every N minutes)
* insights — daily AI briefing
"""
from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from .. import db
from . import jobs, settings_store
from .gemini import AIError, AIUnavailable, gemini
from .github_client import github

log = logging.getLogger("ghi.scheduler")

FREQ_HOURS = {"6h": 6, "12h": 12, "24h": 24, "weekly": 168}
scheduler = AsyncIOScheduler()


async def monitor_run(job=None) -> dict:
    from ..analysis import analyzer
    from . import sync

    if not github.configured:
        return {"skipped": "GitHub not configured"}
    result = await sync.full_sync(job)
    mon = settings_store.get("monitoring")
    if mon["auto_analyze_changed"]:
        changed = [r["id"] for r in sync.monitored_repos(include_archived=False)
                   if r["head_sha"] and r["head_sha"] != r["analyzed_sha"]]
        if changed and job:
            result["analysis"] = await analyzer.analyze_many(changed, job)
        elif changed:
            jobs.start("analysis", f"Analyse {len(changed)} changed repositories",
                       lambda j: analyzer.analyze_many(changed, j), exclusive_key="analysis:all")
    return result


def _start_monitor() -> None:
    if not jobs.is_running("sync") and not jobs.is_running("monitor"):
        jobs.start("monitor", "Scheduled monitoring", monitor_run, exclusive_key="monitor")


def _start_activity() -> None:
    from . import sync

    if github.configured and not jobs.is_running("sync") and not jobs.is_running("monitor"):
        jobs.start("sync", "Activity refresh", lambda j: sync.full_sync(j, activity_only=True), exclusive_key="sync")


async def _insights() -> None:
    from . import intelligence

    if not settings_store.get("monitoring")["daily_insights"] or not gemini.configured:
        return
    try:
        await intelligence.generate_insights("scheduled")
    except (AIError, AIUnavailable) as e:
        log.warning("Daily insights failed: %s", e)


def configure() -> None:
    mon = settings_store.get("monitoring")
    gh = settings_store.get("github")
    for jid in ("monitor", "activity", "insights"):
        if scheduler.get_job(jid):
            scheduler.remove_job(jid)
    if mon["enabled"] and mon["frequency"] in FREQ_HOURS:
        scheduler.add_job(_start_monitor, IntervalTrigger(hours=FREQ_HOURS[mon["frequency"]]), id="monitor",
                          coalesce=True, max_instances=1)
    if mon["enabled"]:
        scheduler.add_job(_start_activity, IntervalTrigger(minutes=gh["activity_poll_minutes"]), id="activity",
                          coalesce=True, max_instances=1)
    scheduler.add_job(_insights, CronTrigger(hour=8, minute=0), id="insights", coalesce=True, max_instances=1)


def start() -> None:
    configure()
    if not scheduler.running:
        scheduler.start()
    # First run after connecting: if nothing was ever synced, do an initial scan.
    if github.configured and not db.scalar("SELECT 1 FROM account WHERE id=1"):
        _start_monitor()


def status() -> list[dict]:
    return [{"id": j.id, "next_run": j.next_run_time.isoformat() if j.next_run_time else None}
            for j in scheduler.get_jobs()]
