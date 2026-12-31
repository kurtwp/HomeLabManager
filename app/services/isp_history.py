"""Keep UniFi's hourly ISP readings, which it drops after about 30 days."""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database.db import get_session
from app.models.isp_reading import IspReading
from app.services import site_manager_service
from app.services.isp_health import Console, Point, Wan, parse

logger = logging.getLogger(__name__)

KEEP = timedelta(days=730)
VALUES = ("latency", "max_latency", "loss", "downtime", "uptime", "download_kbps", "upload_kbps")


def _naive(time: datetime) -> datetime:
    """SQLite has no time zones, so times are stored as UTC without one."""
    return time.astimezone(timezone.utc).replace(tzinfo=None)


def save(session: Session, consoles: list[Console], now: datetime) -> int:
    """Store new and changed readings and drop those past KEEP. Returns how many were stored."""
    oldest = _naive(now - KEEP)
    stored = 0
    for console in consoles:
        for wan in console.wans:
            points = {time: p for p in wan.points if (time := _naive(p.time)) >= oldest}
            if not points:
                continue
            known = {row.time: row for row in session.scalars(select(IspReading).where(
                IspReading.host_id == console.host_id, IspReading.wan == wan.key, IspReading.time >= min(points)))}
            for time, point in points.items():
                values = {name: getattr(point, name) for name in VALUES}
                row = known.get(time)
                if row is None:
                    session.add(IspReading(host_id=console.host_id, wan=wan.key, time=time, isp=wan.isp, **values))
                elif any(getattr(row, name) != value for name, value in values.items()):
                    for name, value in values.items():
                        setattr(row, name, value)
                else:
                    continue
                stored += 1
    session.execute(delete(IspReading).where(IspReading.time < oldest))
    session.commit()
    return stored


def load(session: Session, since: datetime, until: datetime | None = None) -> list[Console]:
    """Saved readings, oldest first, with a separate Wan for each ISP a port has had."""
    found: dict[str, dict[tuple[str, str], Wan]] = {}
    query = select(
        IspReading.host_id, IspReading.wan, IspReading.isp, IspReading.time,
        *(getattr(IspReading, name) for name in VALUES),
    ).where(IspReading.time >= _naive(since)).order_by(IspReading.time)
    if until:
        query = query.where(IspReading.time < _naive(until))
    for host_id, key, isp, time, *values in session.execute(query):
        wan = found.setdefault(host_id, {}).setdefault((key, isp), Wan(key, isp, isp=isp))
        wan.points.append(Point(time.replace(tzinfo=timezone.utc), *values))
    return [Console(host_id, list(wans.values())) for host_id, wans in found.items()]


def saved_consoles(days: int = 365) -> list[Console]:
    with get_session() as session:
        return load(session, datetime.now(timezone.utc) - timedelta(days=days))


def save_history() -> int:
    """Called by the scheduler every hour."""
    if not site_manager_service.is_configured():
        return 0
    payload = site_manager_service.fetch_isp_metrics("1h")
    if "error" in payload:
        logger.warning("ISP history not saved: %s", payload["error"])
        return 0
    with get_session() as session:
        stored = save(session, parse(payload), datetime.now(timezone.utc))
    logger.info("ISP history: %d readings saved", stored)
    return stored
