"""Scheduled network scanning using APScheduler."""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger

from app.database.db import get_session
from app.services.scanner import scan_network
from app.models.network import Network
from app.models.scan_log import ScanLog
from app.models.scan_schedule import ScanSchedule
from app.services.permissions import admin_only

logger = logging.getLogger(__name__)

_SCAN_PREFIX = "scan_network_"

# Global scheduler instance
scheduler = BackgroundScheduler()


def start_scheduler() -> None:
    """Start the background scheduler if not already running."""
    if not scheduler.running:
        scheduler.start()


def stop_scheduler() -> None:
    """Shutdown the scheduler gracefully."""
    if scheduler.running:
        scheduler.shutdown(wait=False)


def get_scheduled_jobs() -> list[dict]:
    """The scheduled network scans (not the app's own background checks)."""
    return [
        {
            "id": job.id,
            "name": job.name,
            "next_run": str(job.next_run_time) if job.next_run_time else "Paused",
            "trigger": str(job.trigger),
        }
        for job in scheduler.get_jobs()
        if job.id.startswith(_SCAN_PREFIX)
    ]


def _schedule(network_id: int, name: str, interval_minutes: int, **job_options) -> str:
    job_id = f"{_SCAN_PREFIX}{network_id}"
    scheduler.add_job(
        _run_scan,
        trigger=IntervalTrigger(minutes=interval_minutes),
        id=job_id,
        name=f"Scan: {name}",
        args=[network_id],
        replace_existing=True,
        coalesce=True,
        misfire_grace_time=None,  # a late scan still runs
        **job_options,
    )
    return job_id


def add_scan_job(network_id: int, interval_minutes: int = 60) -> str:
    """Save and start a recurring scan of a network. Returns the job ID."""
    with get_session() as session:
        network = session.get(Network, network_id)
        name = network.name if network else f"Network {network_id}"
        session.merge(ScanSchedule(network_id=network_id, interval_minutes=interval_minutes))
        session.commit()
    return _schedule(network_id, name, interval_minutes)


def load_scan_schedules() -> None:
    """Start the saved schedules. A scan that fell due while the app was down runs in a minute."""
    now = datetime.now(timezone.utc)
    with get_session() as session:
        rows = session.query(ScanSchedule, Network.name).join(Network, Network.id == ScanSchedule.network_id)
        for row, name in rows.all():
            last = session.query(func.max(ScanLog.started_at)) \
                .filter(ScanLog.network_id == row.network_id).scalar()
            due = now
            if last:
                due = last.replace(tzinfo=timezone.utc) + timedelta(minutes=row.interval_minutes)
            _schedule(row.network_id, name, row.interval_minutes,
                      next_run_time=max(due, now + timedelta(minutes=1)))


def _drop_job(network_id: int) -> bool:
    job_id = f"{_SCAN_PREFIX}{network_id}"
    if not scheduler.get_job(job_id):
        return False
    scheduler.remove_job(job_id)
    return True


@admin_only
def remove_scan_job(network_id: int) -> bool:
    """Remove a scheduled scan for a network."""
    with get_session() as session:
        saved = session.query(ScanSchedule).filter(ScanSchedule.network_id == network_id).delete()
        session.commit()
    return _drop_job(network_id) or bool(saved)


def _run_scan(network_id: int):
    """Execute a network scan (called by scheduler)."""
    with get_session() as session:
        if session.get(ScanSchedule, network_id) is None:
            _drop_job(network_id)  # its network was deleted
            return
        try:
            scan_network(session, network_id, scheduled=True)
        except Exception as e:
            logger.error("Scheduled scan failed for network %s: %s", network_id, e)
