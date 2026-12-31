"""Tell people when an internet connection goes down, comes back, or loses a lot of packets."""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import db
from app.models.app_setting import AppSetting
from app.models.isp_alert import IspAlert
from app.services import notification_service, site_manager_service
from app.services.isp_health import Console, Point, parse

logger = logging.getLogger(__name__)

STEP = timedelta(minutes=5)  # length of a reading
WINDOW = timedelta(hours=24)  # how far back to look, and how long to keep trying to send
QUIET = timedelta(minutes=30)
HEAVY_LOSS = 5  # percent
HEAVY_READINGS = 3  # in a row
CLEAN_READINGS = 2  # in a row, before it counts as over
_SINCE = "isp_alerts_since"


@dataclass
class Trouble:
    start: datetime
    end: datetime | None = None  # None while it lasts
    downtime: float = 0
    loss: float = 0
    readings: int = 0


def _naive(time: datetime) -> datetime:
    return time.astimezone(timezone.utc).replace(tzinfo=None)


def find_trouble(points: list[Point], is_bad) -> list[Trouble]:
    """Spells of bad readings. One ends after CLEAN_READINGS good ones, at the end of its last bad reading."""
    found: list[Trouble] = []
    current, last_bad, clean = None, None, 0
    for point in points:
        if is_bad(point):
            if current is None:
                current = Trouble(point.time)
                found.append(current)
            current.downtime += point.downtime or 0
            current.loss = max(current.loss, point.loss or 0)
            current.readings += 1
            last_bad, clean = point.time, 0
        elif current and point.state != "missing":
            clean += 1
            if clean == CLEAN_READINGS:
                current.end = last_bad + STEP
                current = None
    return found


def outages(points: list[Point]) -> list[Trouble]:
    return find_trouble(points, lambda p: bool(p.downtime))


def heavy_loss(points: list[Point]) -> list[Trouble]:
    return [t for t in find_trouble(points, lambda p: not p.downtime and (p.loss or 0) >= HEAVY_LOSS)
            if t.readings >= HEAVY_READINGS]


def _record(session: Session, host_id: str, wan: str, isp: str, kind: str, found: list[Trouble],
            points: list[Point], since: datetime) -> None:
    """Add new trouble and update what is already stored."""
    rows = session.scalars(select(IspAlert).where(
        IspAlert.host_id == host_id, IspAlert.wan == wan, IspAlert.kind == kind)
        .order_by(IspAlert.started_at.desc()).limit(50)).all()
    seen = set()
    for trouble in found:
        start, end = _naive(trouble.start), trouble.end and _naive(trouble.end)
        row = next((r for r in rows if (r.ended_at is None or r.ended_at > start)
                    and (end is None or r.started_at < end)), None)
        if row is None:
            if end and end <= since:
                continue  # over before alerts were switched on
            row = IspAlert(host_id=host_id, wan=wan, isp=isp, kind=kind, started_at=start,
                           start_sent=False, end_sent=False)
            session.add(row)
        seen.add(row)
        if row.end_sent:
            continue
        row.started_at = min(row.started_at, start)
        row.ended_at = end
        row.loss = max(row.loss or 0, trouble.loss)
        # When its beginning is no longer in the readings, go by the clock
        row.downtime = ((end - row.started_at).total_seconds() if end else None) \
            if row.started_at < start else trouble.downtime
    if len(points) >= CLEAN_READINGS:
        for row in rows:
            if row.ended_at is None and row not in seen:  # it ended while the app was off
                row.ended_at, row.downtime = max(row.started_at, _naive(points[0].time)), None


def _record_quiet(session: Session, consoles: list[Console], now: datetime) -> None:
    newest = {c.host_id: max(w.points[-1].time for w in c.wans if w.points) for c in consoles
              if any(w.points for w in c.wans)}
    someone_reports = any(now - time <= QUIET for time in newest.values())
    for host_id, time in newest.items():
        row = session.scalar(select(IspAlert).where(
            IspAlert.host_id == host_id, IspAlert.kind == "quiet", IspAlert.ended_at.is_(None)))
        if now - time > QUIET:
            if row is None and someone_reports:
                session.add(IspAlert(host_id=host_id, wan="", isp="", kind="quiet", started_at=_naive(time + STEP),
                                     start_sent=False, end_sent=False))
        elif row:
            row.ended_at = _naive(time)


def record(session: Session, consoles: list[Console], now: datetime) -> None:
    setting = session.get(AppSetting, _SINCE)
    if setting is None:
        setting = AppSetting(key=_SINCE, value=_naive(now).isoformat())
        session.add(setting)
    since = datetime.fromisoformat(setting.value)
    for console in consoles:
        for wan in console.wans:
            points = [p for p in wan.points if p.time >= now - WINDOW]
            _record(session, console.host_id, wan.key, wan.label, "down", outages(points), points, since)
            _record(session, console.host_id, wan.key, wan.label, "loss", heavy_loss(points), points, since)
    _record_quiet(session, consoles, now)
    session.commit()


def _delivered(results: list[dict]) -> bool:
    """No results means nobody wants this alert, so there is nothing to try again."""
    return not results or any(r["success"] for r in results)


def _explained(session: Session, row: IspAlert) -> bool:
    """An outage message already covers the time this console was quiet."""
    return session.scalar(select(IspAlert.id).where(
        IspAlert.host_id == row.host_id, IspAlert.kind == "down",
        IspAlert.started_at <= row.ended_at,
        (IspAlert.ended_at.is_(None)) | (IspAlert.ended_at >= row.started_at - STEP)).limit(1)) is not None


def send_due(session: Session, now: datetime, names) -> None:
    """Send what hasn't been delivered. ``names`` returns console names by ID, and is only called if needed."""
    rows = session.scalars(select(IspAlert).where(IspAlert.end_sent.is_(False)).order_by(IspAlert.started_at)).all()
    known: dict[str, str] | None = None
    for row in rows:
        over = row.ended_at is not None
        if over and _naive(now) - row.ended_at > WINDOW:
            row.start_sent = row.end_sent = True  # too old to be news
        elif over and row.start_sent and (row.kind == "loss" or row.kind == "quiet" and _explained(session, row)):
            row.end_sent = True
        elif over and row.kind == "quiet" and not row.start_sent:
            row.start_sent = row.end_sent = True  # its readings tell the story now
        elif over or not row.start_sent:
            if known is None:
                known = names()
            console = known.get(row.host_id) or f"{row.host_id[:12]}…"
            if _delivered(notification_service.notify_isp(row, console)):
                row.start_sent, row.end_sent = True, over
        session.commit()


def _host_names() -> dict[str, str]:
    try:
        hosts = site_manager_service.fetch_hosts()
    except Exception:
        return {}  # an alert with an ID is better than none
    return {h.get("id"): (h.get("reportedState") or {}).get("hostname") for h in hosts}


def check_isps() -> None:
    """Called by the scheduler every 5 minutes."""
    if not site_manager_service.is_configured():
        return
    now = datetime.now(timezone.utc)
    payload = site_manager_service.fetch_isp_metrics("5m")
    with db.get_session() as session:
        if "error" in payload:
            logger.warning("ISP check skipped: %s", payload["error"])
        else:
            record(session, parse(payload), now)
        send_due(session, now, _host_names)
