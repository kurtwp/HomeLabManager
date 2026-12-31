"""Weekly and monthly summaries of each internet connection, from the saved hourly readings."""

import csv
import io
import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import db
from app.models.app_setting import AppSetting
from app.services import isp_history, notification_service, site_manager_service
from app.services.isp_health import (
    Console, Reading, Score, describe_span, format_seconds, score, tell_apart,
)

logger = logging.getLogger(__name__)

SCHEDULES = {"never": "Never", "weekly": "Weekly", "monthly": "Monthly", "both": "Weekly and monthly"}
KINDS = ("weekly", "monthly")
READY = timedelta(hours=8)  # after a period ends, so UniFi has published its last hours
TOO_LATE = timedelta(days=3)
_SCHEDULE = "isp_report_schedule"


@dataclass(frozen=True)
class Period:
    kind: str  # weekly or monthly
    first: date
    after: date  # the day after the last one

    @property
    def name(self) -> str:
        if self.kind == "monthly":
            return f"{self.first:%B %Y}"
        last = self.after - timedelta(days=1)
        return f"{self.first:%b %d} – {last:%b %d, %Y}"

    @property
    def bounds(self) -> tuple[datetime, datetime]:
        """In UTC, from midnight to midnight in the server's time zone."""
        start, end = (datetime.combine(day, time()).astimezone(timezone.utc) for day in (self.first, self.after))
        return start, end

    @property
    def before(self) -> "Period":
        return period_ending(self.kind, self.first)


def period_ending(kind: str, after: date) -> Period:
    if kind == "weekly":
        return Period(kind, after - timedelta(days=7), after)
    return Period(kind, (after - timedelta(days=1)).replace(day=1), after)


def latest(kind: str, today: date) -> Period:
    """The last whole week or month."""
    after = today - timedelta(days=today.weekday()) if kind == "weekly" else today.replace(day=1)
    return period_ending(kind, after)


def recent(kind: str, today: date, count: int = 12) -> list[Period]:
    periods = [latest(kind, today)]
    while len(periods) < count:
        periods.append(periods[-1].before)
    return periods


@dataclass
class Line:
    """One connection in a report."""
    host_id: str
    isp: str
    score: Score
    before: float | None  # uptime in the period before
    latency: float | None
    loss_hours: int


def _score(readings: list[Reading], period: Period) -> Score:
    start, end = period.bounds
    kept = [r for r in readings if start <= r.point.time < end]
    return score(kept, (end - start).total_seconds() / 3600, end)


def build(session: Session, period: Period) -> list[Line]:
    start, end = period.bounds
    lines = []
    for console in isp_history.load(session, period.before.bounds[0], end):
        wans = sorted((w for w in console.wans if w.points[-1].time >= start), key=lambda w: w.key)
        tell_apart(wans)
        for wan in wans:
            readings = [Reading(p, 60) for p in wan.points]
            points = [p for p in wan.points if p.time >= start]
            times = [p.latency for p in points if p.latency is not None]
            lines.append(Line(
                console.host_id, wan.label, _score(readings, period), _score(readings, period.before).uptime,
                sum(times) / len(times) if times else None, sum(bool(p.loss) for p in points)))
    return lines


def percent(uptime: float | None) -> str:
    return "—" if uptime is None else f"{uptime:g}%"


def as_text(lines: list[Line], names: dict[str, str]) -> str:
    text, console = [], None
    for line in lines:
        if line.host_id != console:
            console = line.host_id
            text += [""] * bool(text) + [names.get(console) or f"{console[:12]}…"]
        result, count = line.score, len(line.score.outages)
        down = f"{count} outage{'s' if count > 1 else ''}, {format_seconds(result.downtime)} down" if count else "no outages"
        parts = [f"{percent(result.uptime)} uptime", down]
        if line.latency is not None:
            parts.append(f"{line.latency:.1f} ms average latency")
        parts.append(f"packet loss in {line.loss_hours} hour{'' if line.loss_hours == 1 else 's'}")
        text.append(f"- {line.isp}: {', '.join(parts)}. Period before: {percent(line.before)}.")
        text += [f"    {describe_span(o.start, o.end)}: down for {format_seconds(o.downtime)}" for o in result.outages[:10]]
        if count > 10:
            text.append(f"    and {count - 10} more")
        if result.missing >= 2 * 3600:
            text.append(f"    No data for {int(result.missing // 3600)} hours.")
    return "\n".join(text)


def send(session: Session, period: Period) -> bool | None:
    """True if delivered or nobody wants it, False if every channel failed, None without readings."""
    lines = build(session, period)
    if not lines:
        return None
    word = "week" if period.kind == "weekly" else "month"
    results = notification_service.send_notification(
        f"📊 ISP report for the {word}: {period.name}", as_text(lines, site_manager_service.host_names()),
        priority="low", event_type="isp_report")
    return not results or any(r["success"] for r in results)


# --- Sending automatically ---

def get_schedule(session: Session) -> str:
    value = session.scalar(select(AppSetting.value).where(AppSetting.key == _SCHEDULE))
    return value if value in SCHEDULES else "never"


def _mark_sent(session: Session, period: Period) -> None:
    session.merge(AppSetting(key=f"isp_report_sent_{period.kind}", value=str(period.after)))


def _was_sent(session: Session, period: Period) -> bool:
    value = session.scalar(select(AppSetting.value).where(AppSetting.key == f"isp_report_sent_{period.kind}"))
    return bool(value) and value >= str(period.after)


def _wanted(schedule: str) -> list[str]:
    return [kind for kind in KINDS if schedule in (kind, "both")]


def set_schedule(session: Session, schedule: str, today: date) -> None:
    if schedule not in SCHEDULES:
        raise ValueError(f"Not a choice: {schedule}")
    for kind in set(_wanted(schedule)) - set(_wanted(get_schedule(session))):
        _mark_sent(session, latest(kind, today))  # start with the period that is running now
    session.merge(AppSetting(key=_SCHEDULE, value=schedule))
    session.commit()


def send_due_reports(now: datetime | None = None) -> None:
    """Called by the scheduler every hour."""
    now = now or datetime.now(timezone.utc)
    with db.get_session() as session:
        for kind in _wanted(get_schedule(session)):
            period = latest(kind, now.astimezone().date())
            waited = now - period.bounds[1]
            if waited < READY or _was_sent(session, period):
                continue
            if waited <= TOO_LATE and send(session, period) is False:
                logger.warning("ISP report not delivered, trying again in an hour")
                continue
            _mark_sent(session, period)
            session.commit()


# --- CSV ---

COLUMNS = ["time", "console", "isp", "latency_ms", "highest_latency_ms", "packet_loss_percent",
           "downtime_seconds", "uptime_percent", "plan_download_kbps", "plan_upload_kbps"]


def _plain(text: str) -> str:
    """A name a spreadsheet can't take for a formula."""
    return f"'{text}" if text[:1] in ("=", "+", "-", "@") else text


def as_csv(consoles: list[Console], names: dict[str, str], since: datetime) -> str:
    """Every reading since then, oldest first. Times carry the server's offset from UTC."""
    rows = [(p, _plain(names.get(c.host_id) or c.host_id), _plain(w.label))
            for c in consoles for w in c.wans for p in w.points if p.time >= since]
    rows.sort(key=lambda row: (row[0].time, row[1], row[2]))
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(COLUMNS)
    for p, console, isp in rows:
        writer.writerow([p.time.astimezone().isoformat(sep=" "), console, isp, p.latency, p.max_latency, p.loss,
                         p.downtime, p.uptime, p.download_kbps, p.upload_kbps])
    return text.getvalue()
