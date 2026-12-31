"""How long ping results are kept, and the nightly job that deletes older ones."""

import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.database import db
from app.models.app_setting import AppSetting
from app.models.uptime_monitor import PingResult

logger = logging.getLogger(__name__)

KEEP_OPTIONS = {30: "30 days", 90: "90 days", 180: "180 days", 365: "1 year", 0: "Everything"}
_KEY = "ping_keep_days"
BATCH = 5000
PAUSE = 0.2  # seconds between batches, so that checks can be saved


def get_keep_days(session: Session) -> int:
    """0 means everything is kept, which is also what an unreadable setting means."""
    value = session.scalar(select(AppSetting.value).where(AppSetting.key == _KEY))
    days = int(value) if value and value.isdigit() else 0
    return days if days in KEEP_OPTIONS else 0


def set_keep_days(session: Session, days: int) -> None:
    if days not in KEEP_OPTIONS:
        raise ValueError(f"Not a choice: {days}")
    session.merge(AppSetting(key=_KEY, value=str(days)))
    session.commit()


def _older_than(days: int):
    return PingResult.timestamp < datetime.now(timezone.utc) - timedelta(days=days)


def count_older(days: int) -> int:
    if not days:
        return 0
    with db.get_session() as session:
        return session.scalar(select(func.count()).select_from(PingResult).where(_older_than(days)))


def delete_old_pings() -> int:
    """Called by the scheduler every night. Returns how many results were deleted."""
    deleted = 0
    while True:
        with db.get_session() as session:
            days = get_keep_days(session)  # read every time: choosing "Everything" stops it
            if not days:
                break
            batch = select(PingResult.id).where(_older_than(days)).limit(BATCH)
            count = session.execute(delete(PingResult).where(PingResult.id.in_(batch)),
                                    execution_options={"synchronize_session": False}).rowcount
            session.commit()
        deleted += count
        if count < BATCH:
            break
        time.sleep(PAUSE)
    if deleted:
        logger.info("Deleted %d old ping results", deleted)
    return deleted
