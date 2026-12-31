"""Zipped copies of old ping results, one file per UTC day: archive/2026/pings_2026-07-11.zip"""

import csv
import io
import os
import zipfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.uptime_monitor import MonitoredHost, PingResult

FOLDER = Path("archive")
BUNDLE = "ping_archive.zip"  # everything in one file, for downloading
HEADER = ["time_utc", "monitor_id", "monitor", "address", "result", "latency_ms"]

Row = tuple[datetime, int, bool, float | None]  # time (UTC, no zone), monitor, answered, latency


def day_file(day: date) -> Path:
    return FOLDER / str(day.year) / f"pings_{day}.zip"


def day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time())
    return start, start + timedelta(days=1)


def read_file(path: Path) -> set[Row]:
    with zipfile.ZipFile(path) as archive, archive.open(archive.namelist()[0]) as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, "utf-8", newline=""))
        return {(
            datetime.fromisoformat(line["time_utc"]), int(line["monitor_id"]), line["result"] == "up",
            float(line["latency_ms"]) if line["latency_ms"] else None,
        ) for line in reader}


def _stored(session: Session, start: datetime, end: datetime, host_id: int | None = None) -> set[Row]:
    query = select(PingResult.timestamp, PingResult.host_id, PingResult.is_up, PingResult.latency_ms).where(
        PingResult.timestamp >= start, PingResult.timestamp < end)
    if host_id is not None:
        query = query.where(PingResult.host_id == host_id)
    return {tuple(row) for row in session.execute(query)}


def archive_day(session: Session, day: date) -> int:
    """Write the day's results to its file and read them back. Raises if anything is missing.

    A file that is already there is added to, so a run that was cut short can simply be repeated.
    """
    path = day_file(day)
    rows = _stored(session, *day_bounds(day))
    if not rows:
        return 0
    everything = rows | read_file(path) if path.exists() else rows
    names = {h.id: (h.name, h.ip_address) for h in session.query(MonitoredHost)}
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(HEADER)
    for when, host_id, is_up, latency in sorted(everything, key=lambda r: r[:2]):
        writer.writerow([when.isoformat(" "), host_id, *names.get(host_id, ("", "")),
                         "up" if is_up else "down", "" if latency is None else repr(latency)])
    path.parent.mkdir(parents=True, exist_ok=True)
    unchecked = path.with_suffix(".part")
    with open(unchecked, "wb") as file:
        with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(f"pings_{day}.csv", text.getvalue())
        file.flush()
        os.fsync(file.fileno())
    if read_file(unchecked) != everything:
        raise RuntimeError(f"the archive for {day} did not read back correctly")
    os.replace(unchecked, path)
    return len(rows)


def files() -> list[Path]:
    return sorted(FOLDER.glob("[0-9]*/pings_*.zip"))


def results_on(session: Session, host: MonitoredHost, day: date) -> list[Row]:
    """A monitor's results for one day in the server's time zone, from the database and the archive."""
    start, end = (datetime.combine(d, time()).astimezone(timezone.utc).replace(tzinfo=None)
                  for d in (day, day + timedelta(days=1)))
    rows = _stored(session, start, end, host.id)
    for utc_day in {start.date(), (end - timedelta(microseconds=1)).date()}:
        path = day_file(utc_day)
        if path.exists():
            rows |= {r for r in read_file(path) if r[1] == host.id and start <= r[0] < end}
    # A new monitor can get the number of a deleted one, so leave out results from before it existed
    return sorted((r for r in rows if r[0] >= host.created_at.replace(tzinfo=None)), key=lambda r: r[0])


def first_day(session: Session, host: MonitoredHost) -> date:
    """The earliest day worth offering for this monitor, in the server's time zone."""
    times = [session.scalar(select(func.min(PingResult.timestamp)))]
    if kept := files():
        times.append(datetime.fromisoformat(kept[0].stem.removeprefix("pings_")))
    first = max(min((t for t in times if t), default=host.created_at), host.created_at.replace(tzinfo=None))
    return first.replace(tzinfo=timezone.utc).astimezone().date()


def bundle() -> Path:
    """Put every archive file into one zip. They are already compressed, so they are only stored."""
    kept = files()
    if not kept:
        raise RuntimeError("Nothing has been archived yet")
    target, unfinished = FOLDER / BUNDLE, FOLDER / f"{BUNDLE}.part"
    with zipfile.ZipFile(unfinished, "w", zipfile.ZIP_STORED) as out:
        for path in kept:
            out.write(path, path.relative_to(FOLDER))
    os.replace(unfinished, target)
    return target
