"""How long ping results stay in the database, and the nightly job that archives older ones."""

import logging
import time
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.database import db
from app.models.app_setting import AppSetting
from app.models.uptime_monitor import PingResult
from app.services import ping_archive

logger = logging.getLogger(__name__)

KEEP_OPTIONS = {30: "30 days", 90: "90 days", 180: "180 days", 365: "1 year", 0: "Everything"}
_KEY = "ping_keep_days"
_RESULT_KEY = "ping_archive_result"
BATCH = 5000
PAUSE = 0.2  # seconds between batches, so that checks can be saved


def _get(session: Session, key: str) -> str:
    return session.scalar(select(AppSetting.value).where(AppSetting.key == key)) or ""


def _set(session: Session, key: str, value: str) -> None:
    session.merge(AppSetting(key=key, value=value[:500]))
    session.commit()


def get_keep_days(session: Session) -> int:
    """0 means everything is kept, which is also what an unreadable setting means."""
    value = _get(session, _KEY)
    days = int(value) if value.isdigit() else 0
    return days if days in KEEP_OPTIONS else 0


def set_keep_days(session: Session, days: int) -> None:
    if days not in KEEP_OPTIONS:
        raise ValueError(f"Not a choice: {days}")
    _set(session, _KEY, str(days))


def last_result(session: Session) -> str:
    return _get(session, _RESULT_KEY)


def _cutoff(days: int) -> datetime:
    """Midnight UTC, because whole days are archived."""
    return ping_archive.day_bounds((datetime.now(timezone.utc) - timedelta(days=days)).date())[0]


def count_older(days: int) -> int:
    if not days:
        return 0
    with db.get_session() as session:
        return session.scalar(
            select(func.count()).select_from(PingResult).where(PingResult.timestamp < _cutoff(days)))


def _next_day() -> date | None:
    """The oldest day that is due. The setting is read every time: choosing "Everything" stops the job."""
    with db.get_session() as session:
        days = get_keep_days(session)
        oldest = session.scalar(select(func.min(PingResult.timestamp))) if days else None
    return oldest.date() if oldest and oldest < _cutoff(days) else None


def _delete_day(day: date) -> int:
    start, end = ping_archive.day_bounds(day)
    batch = select(PingResult.id).where(PingResult.timestamp >= start, PingResult.timestamp < end).limit(BATCH)
    deleted = 0
    while True:
        with db.get_session() as session:
            count = session.execute(delete(PingResult).where(PingResult.id.in_(batch)),
                                    execution_options={"synchronize_session": False}).rowcount
            session.commit()
        deleted += count
        time.sleep(PAUSE)
        if count < BATCH:
            return deleted


def archive_old_pings() -> int:
    """Called by the scheduler every night. A day is deleted only after its archive has been checked."""
    moved = 0
    try:
        while day := _next_day():
            with db.get_session() as session:
                ping_archive.archive_day(session, day)
            moved += _delete_day(day)
        message = f"moved {moved:,} results to the archive"
    except Exception as error:
        logger.exception("Archiving ping results failed")
        message = f"stopped after {moved:,} results: {error}. Nothing is deleted without a checked archive."
    with db.get_session() as session:
        _set(session, _RESULT_KEY, f"Last run {datetime.now():%b %d, %H:%M}: {message}")
    logger.info("Ping archive: %s", message)
    return moved
