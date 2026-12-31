"""Turn UniFi's ISP metrics into something charts can draw. No UI and no network here."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone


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
        shared = {name for name, count in Counter(w.label for w in found).items() if count > 1}
        for wan in found:
            if wan.label in shared:
                wan.label = f"{wan.label} ({wan.key.upper()})"
        consoles.append(Console(entry.get("hostId") or "", found))
    return consoles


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


def format_seconds(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    minutes, rest = divmod(int(seconds), 60)
    if not minutes:
        return f"{rest} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min {rest} s"
