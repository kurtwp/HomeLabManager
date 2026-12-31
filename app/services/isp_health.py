"""Turn UniFi's ISP metrics into something charts can draw. No UI and no network here."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from math import floor


@dataclass
class Point:
    time: datetime  # UTC
    latency: float | None
    max_latency: float | None
    loss: float | None  # percent
    downtime: float | None  # seconds
    uptime: float | None  # percent
    download_kbps: float | None
    upload_kbps: float | None

    @property
    def state(self) -> str:
        if self.downtime:
            return "down"
        if self.loss:
            return "loss"
        return "missing" if self.loss is None and self.downtime is None else "clear"


@dataclass
class Wan:
    key: str  # "wan", "wan2"
    label: str
    points: list[Point] = field(default_factory=list)
    isp: str = ""  # the label without "(WAN)"


@dataclass
class Console:
    host_id: str
    wans: list[Wan]


@dataclass
class Cell:
    start: datetime
    state: str  # clear, loss, down or missing
    loss: float
    downtime: float


def parse(payload: dict) -> list[Console]:
    """Read a /v1/isp-metrics answer. Points come out oldest first."""
    consoles = []
    for entry in payload.get("data") or []:
        wans: dict[str, Wan] = {}
        periods = [p for p in entry.get("periods") or [] if p.get("metricTime")]
        for period in sorted(periods, key=lambda p: p["metricTime"]):
            time = datetime.fromisoformat(period["metricTime"])
            for key, data in (period.get("data") or {}).items():
                data = data or {}
                wan = wans.setdefault(key, Wan(key, ""))
                wan.label = data.get("ispName") or wan.label or "Unknown ISP"
                wan.points.append(Point(
                    time, data.get("avgLatency"), data.get("maxLatency"), data.get("packetLoss"),
                    data.get("downtime"), data.get("uptime"), data.get("download_kbps"), data.get("upload_kbps"),
                ))
        found = [wans[key] for key in sorted(wans)]
        for wan in found:
            wan.isp = wan.label
        tell_apart(found)
        consoles.append(Console(entry.get("hostId") or "", found))
    return consoles


def tell_apart(wans: list[Wan]) -> None:
    """Name the port when two connections have the same ISP."""
    shared = {isp for isp, count in Counter(w.isp for w in wans).items() if count > 1}
    for wan in wans:
        wan.label = f"{wan.isp} ({wan.key.upper()})" if wan.isp in shared else wan.isp


def merge(saved: list[Console], live: list[Console]) -> list[Console]:
    """Saved and live readings together. Live ones win, and decide which connections there are."""
    if not live:
        consoles = []
        for console in saved:
            current: dict[str, Wan] = {}  # the ISP each port had last
            for wan in sorted(console.wans, key=lambda w: w.points[-1].time):
                current[wan.key] = Wan(wan.key, wan.isp, wan.points, wan.isp)
            wans = [current[key] for key in sorted(current)]
            tell_apart(wans)
            consoles.append(Console(console.host_id, wans))
        return consoles
    kept = {(c.host_id, w.key, w.isp): w.points for c in saved for w in c.wans}
    consoles = []
    for console in live:
        wans = []
        for wan in console.wans:
            points = {p.time: p for p in kept.get((console.host_id, wan.key, wan.isp), [])}
            points |= {p.time: p for p in wan.points}
            wans.append(Wan(wan.key, wan.label, [points[time] for time in sorted(points)], wan.isp))
        consoles.append(Console(console.host_id, wans))
    return consoles


def thin(points: list[Point], minutes: int) -> list[Point]:
    """One latency point per time span: the average, and the highest."""
    groups: dict[int, list[Point]] = {}
    for point in points:
        groups.setdefault(int(point.time.timestamp()) // (minutes * 60), []).append(point)
    result = []
    for index, group in groups.items():
        averages = [p.latency for p in group if p.latency is not None]
        highest = [p.max_latency for p in group if p.max_latency is not None]
        result.append(Point(
            datetime.fromtimestamp(index * minutes * 60, timezone.utc),
            round(sum(averages) / len(averages), 1) if averages else None, max(highest, default=None),
            None, None, None, None, None))
    return result


def within(points: list[Point], hours: float, now: datetime) -> list[Point]:
    start = now - timedelta(hours=hours)
    return [p for p in points if p.time >= start]


def strip(points: list[Point], hours: float, cell_minutes: int, now: datetime) -> list[Cell]:
    """Equal cells up to ``now``, each showing the worst reading in it."""
    size = cell_minutes * 60
    end = -(-int(now.timestamp()) // size)  # round up, so the newest readings have a cell
    first = end - int(hours * 3600 // size)
    groups: dict[int, list[Point]] = {}
    for point in points:
        groups.setdefault(int(point.time.timestamp()) // size, []).append(point)
    cells = []
    for index in range(first, end):
        group = groups.get(index, [])
        states = {p.state for p in group}
        cells.append(Cell(
            datetime.fromtimestamp(index * size, timezone.utc),
            next((s for s in ("down", "loss", "clear") if s in states), "missing"),
            max((p.loss or 0 for p in group), default=0),
            sum(p.downtime or 0 for p in group),
        ))
    return cells


def trouble_by_hour(points: list[Point]) -> dict[tuple[int, int], Counter]:
    """How many readings were "loss" and "down", by (weekday, hour) in the server's time zone."""
    found: dict[tuple[int, int], Counter] = {}
    for point in points:
        if point.state in ("loss", "down"):
            local = point.time.astimezone()
            found.setdefault((local.weekday(), local.hour), Counter())[point.state] += 1
    return found


def describe_time(time: datetime) -> str:
    return time.astimezone().strftime("%a %b %d, %H:%M")


def describe_span(start: datetime, end: datetime) -> str:
    start, end = start.astimezone(), end.astimezone()
    if start.date() == end.date():
        return f"{describe_time(start)}–{end:%H:%M}"
    return f"{describe_time(start)} – {describe_time(end)}"


def format_seconds(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    minutes, rest = divmod(int(seconds), 60)
    if not minutes:
        return f"{rest} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min {rest} s"


# --- Scorecard ---

@dataclass
class Reading:
    """A point and the length of time it covers."""
    point: Point
    minutes: int

    @property
    def end(self) -> datetime:
        return self.point.time + timedelta(minutes=self.minutes)


@dataclass
class Incident:
    start: datetime  # start of the first reading with trouble
    end: datetime  # end of the last one
    downtime: float  # seconds
    loss: float  # percent, the worst reading

    @property
    def state(self) -> str:
        return "down" if self.downtime else "loss"


@dataclass
class Score:
    uptime: float | None  # percent, None without readings
    outages: list[Incident]
    downtime: float  # seconds
    missing: float  # seconds without readings

    @property
    def longest(self) -> float:
        return max((o.downtime for o in self.outages), default=0)


def combine(hourly: list[Point], five: list[Point]) -> list[Reading]:
    """Hourly readings, then 5-minute ones for the hours that aren't published yet."""
    readings = [Reading(p, 60) for p in hourly]
    published = readings[-1].end if readings else None
    return readings + [Reading(p, 5) for p in five if not published or p.time >= published]


def log_readings(hourly: list[Point], five: list[Point]) -> list[Reading]:
    """Like combine, but the 5-minute readings only add outages.

    They catch short packet loss that hourly ones average away, so the last hours would look worse.
    """
    return [r for r in combine(hourly, five) if r.minutes == 60 or r.point.downtime]


def find_incidents(readings: list[Reading], states: tuple[str, ...] = ("loss", "down")) -> list[Incident]:
    """Back-to-back readings in one of these states count as one incident."""
    found: list[Incident] = []
    for reading in readings:
        point = reading.point
        if point.state not in states:
            continue
        if found and found[-1].end == point.time:
            last = found[-1]
            last.end = reading.end
            last.downtime += point.downtime or 0
            last.loss = max(last.loss, point.loss or 0)
        else:
            found.append(Incident(point.time, reading.end, point.downtime or 0, point.loss or 0))
    return found


def find_outages(readings: list[Reading]) -> list[Incident]:
    return find_incidents(readings, ("down",))


def score(readings: list[Reading], hours: float, now: datetime) -> Score:
    start = now - timedelta(hours=hours)
    known = [r for r in readings if r.point.time >= start and r.point.downtime is not None]
    covered = sum(r.minutes * 60 for r in known)
    downtime = sum(r.point.downtime for r in known)
    uptime = None
    if covered:
        # Rounded down, so any downtime keeps it below 100
        uptime = max(0, floor((1 - downtime / covered) * 10000) / 100)
    # Count from the first whole reading: the one the range starts in the middle of isn't missing.
    size = known[0].minutes * 60 if known else 1
    first = -(-start.timestamp() // size) * size
    return Score(uptime, find_outages(known), downtime, max(0, now.timestamp() - first - covered))


def down_together(connections: list[list[Reading]]) -> int:
    """How many readings had every connection down."""
    down = [{r.point.time for r in readings if r.point.downtime} for readings in connections]
    return len(set.intersection(*down)) if down else 0
