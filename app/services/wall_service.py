"""What the monitoring wall shows. Reads the database, and UniFi through a small shared cache."""

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from threading import Lock

from sqlalchemy import Integer, cast, func
from sqlalchemy.orm import Session

from app.database.db import get_session
from app.models.changelog import Changelog
from app.models.ip_address import IPAddress, IPStatus
from app.models.scan_log import ScanLog
from app.models.ssl_certificate import SSLCertificate
from app.models.uptime_monitor import MonitoredHost, PingResult, UptimeEvent
from app.services import attention_service, site_manager_service, unifi_device_stats, unifi_service
from app.services.domain_service import TrackedDomain
from app.services.isp_health import Point, Reading, parse, score, within
from app.services.network_service import get_all_networks, get_network_utilization

logger = logging.getLogger(__name__)

HOURS = 24
BAR_SECONDS = 1800  # one ping bar
BARS = HOURS * 3600 // BAR_SECONDS
RINGS = 6  # networks on the map
GATEWAYS = ("ugw", "udm", "uxg", "ucg")
STALE = timedelta(minutes=30)


@dataclass
class Host:
    """An address on the map."""
    state: str  # up, quiet or down
    name: str = ""  # of the monitor when it is down
    address: str = ""
    label: str = ""
    seen: datetime | None = None
    id: int = 0


@dataclass
class Net:
    id: int
    name: str
    cidr: str
    used: int
    free: int
    percent: float
    hosts: list[Host] = field(default_factory=list)


@dataclass
class Expiry:
    name: str
    kind: str
    days: int
    notice: int
    link: str


@dataclass
class Mark:
    """Something that happened, as a share of the last 24 hours (0 to 1)."""
    start: float
    end: float
    text: str


@dataclass
class Local:
    now: datetime  # UTC
    total: int = 0
    up: int = 0
    down: list[str] = field(default_factory=list)
    checked: datetime | None = None
    items: list[attention_service.Item] = field(default_factory=list)
    changes: list[attention_service.Change] = field(default_factory=list)
    networks: list[Net] = field(default_factory=list)
    expiring: list[Expiry] = field(default_factory=list)
    pings: list[float | None] = field(default_factory=list)  # oldest first
    outages: list[Mark] = field(default_factory=list)
    scans: list[Mark] = field(default_factory=list)
    edits: list[Mark] = field(default_factory=list)


@dataclass
class Line:
    """One internet connection over the last 24 hours."""
    name: str
    points: list[Point]
    latency: float | None
    uptime: float | None
    lossy: int  # readings with packet loss
    down: bool
    stale: datetime | None  # time of the newest reading, if it is old


@dataclass
class Gateway:
    name: str
    cpu: float | None
    memory: float | None
    temperature: float | None
    days: int
    update: bool


@dataclass
class Remote:
    lines: list[Line] = field(default_factory=list)
    isp_error: str = ""
    gateway: Gateway | None = None


# --- From the database ---

def _marks(spans: list[tuple[datetime, datetime, str]], now: datetime) -> list[Mark]:
    start = now - timedelta(hours=HOURS)

    def share(moment: datetime) -> float:
        return min(max((moment.replace(tzinfo=None) - start) / timedelta(hours=HOURS), 0), 1)

    return [Mark(share(a), share(b), text) for a, b, text in spans]


def _outages(session: Session, hosts: dict[int, str], now: datetime) -> list[tuple[datetime, datetime, str]]:
    """Each time a monitor was down in the last 24 hours. One without an end is still going."""
    start = now - timedelta(hours=HOURS)
    rows = session.query(UptimeEvent).filter(UptimeEvent.timestamp >= start, UptimeEvent.host_id.in_(hosts)) \
        .order_by(UptimeEvent.timestamp).all()
    # A monitor that is down, or came back first, may have gone down before the 24 hours began
    down_now = {i for (i,) in session.query(MonitoredHost.id).filter(
        MonitoredHost.id.in_(hosts), MonitoredHost.current_status == "down")}
    opened: dict[int, datetime] = {}
    seen: set[int] = set()
    spans = []
    for row in rows:
        when = row.timestamp.replace(tzinfo=None)
        if row.event_type == "down":
            opened.setdefault(row.host_id, when)
        elif row.host_id in opened or row.host_id not in seen:
            spans.append((opened.pop(row.host_id, start), when, hosts[row.host_id]))
        seen.add(row.host_id)
    spans += [(opened.get(i, start), now, hosts[i]) for i in down_now if i in opened or i not in seen]
    return spans


def _pings(session: Session, now: datetime) -> list[float | None]:
    """Average answer time for each half hour. None where nothing answered."""
    seconds = int(now.replace(tzinfo=timezone.utc).timestamp())
    last = seconds // BAR_SECONDS
    first = last - BARS + 1
    since = datetime.fromtimestamp(first * BAR_SECONDS, timezone.utc).replace(tzinfo=None)
    # Not "/": SQLAlchemy makes that a division with decimals
    slot = cast(func.strftime("%s", PingResult.timestamp), Integer).op("/")(BAR_SECONDS)
    found = dict(session.query(slot, func.avg(PingResult.latency_ms)).filter(
        PingResult.timestamp >= since, PingResult.latency_ms.isnot(None)).group_by(slot).all())
    return [found.get(index) for index in range(first, last + 1)] if found else []


def _networks(session: Session, down: dict[str, str]) -> list[Net]:
    nets = []
    for network in get_all_networks(session):
        use = get_network_utilization(session, network.id)
        rows = session.query(IPAddress.id, IPAddress.address, IPAddress.hostname, IPAddress.status, IPAddress.last_seen) \
            .filter(IPAddress.network_id == network.id).order_by(IPAddress.id)
        hosts = [Host("down" if r.address in down else "quiet" if r.status == IPStatus.INACTIVE else "up",
                      down.get(r.address, ""), r.address, r.hostname or "", r.last_seen, r.id) for r in rows]
        nets.append(Net(network.id, network.name, network.cidr, use.get("used", 0), max(use.get("free", 0), 0),
                        min(use.get("utilization_percent", 0), 100), hosts))
    return nets


def _expiring(session: Session, now: datetime) -> list[Expiry]:
    rows = [(c.host, "Certificate", c.not_after, c.alert_days, "/ssl-tracker") for c in session.query(SSLCertificate)]
    rows += [(d.domain, "Domain", d.expiry_date, d.alert_days, "/domain-tracker") for d in session.query(TrackedDomain)]
    found = [Expiry(name, kind, (end.date() - now.date()).days, notice or attention_service.SOON, link)
             for name, kind, end, notice, link in rows if end]
    return sorted(found, key=lambda e: e.days)


def read_local(session: Session, now: datetime | None = None) -> Local:
    now = now or attention_service.utcnow()
    start = now - timedelta(hours=HOURS)
    monitors = session.query(MonitoredHost).filter(MonitoredHost.is_enabled.is_(True)).order_by(MonitoredHost.name).all()
    down = [m for m in monitors if m.current_status == "down"]
    scans = [(s.started_at, s.completed_at or s.started_at, s.scan_type)
             for s in session.query(ScanLog).filter(ScanLog.started_at >= start)]
    edits = [(when, when, name or "") for when, name in session.query(
        Changelog.timestamp, Changelog.entity_name).filter(Changelog.timestamp >= start).limit(500)]
    return Local(
        now=now, total=len(monitors), up=sum(m.current_status == "up" for m in monitors),
        down=[m.name for m in down], checked=attention_service.last_check(session),
        items=attention_service.needs_attention(session, now),
        changes=attention_service.recent_changes(session, now),
        networks=_networks(session, {m.ip_address: m.name for m in down if m.monitor_type != "port"}),
        expiring=_expiring(session, now), pings=_pings(session, now),
        outages=_marks(_outages(session, {m.id: m.name for m in monitors}, now), now),
        scans=_marks(scans, now), edits=_marks(edits, now))


# --- From UniFi ---

def read_lines(payload: dict, names: dict[str, str], now: datetime) -> list[Line]:
    """The connections in a 5-minute ISP metrics answer. ``now`` has a time zone."""
    lines = []
    consoles = parse(payload)
    for console in consoles:
        for wan in console.wans:
            points = within(wan.points, HOURS, now)
            if not points:
                continue
            values = [p.latency for p in points if p.latency is not None]
            name = names.get(console.host_id)
            newest = points[-1]
            lines.append(Line(
                f"{wan.label} at {name}" if len(consoles) > 1 and name else wan.label, points,
                sum(values) / len(values) if values else None,
                score([Reading(p, 5) for p in points], HOURS, now).uptime,
                sum(bool(p.loss) for p in points), bool(newest.downtime),
                newest.time if now - newest.time > STALE else None))
    return lines


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def read_gateway(devices: list[dict]) -> Gateway | None:
    device = next((d for d in devices if d.get("type") in GATEWAYS), None)
    if device is None:
        return None
    stats = device.get("system-stats") or {}
    heat = [v for t in device.get("temperatures") or [] if (v := _number(t.get("value"))) is not None]
    return Gateway(device.get("name") or "Gateway", _number(stats.get("cpu")), _number(stats.get("mem")),
                   max(heat, default=_number(device.get("general_temperature"))),
                   int(_number(device.get("uptime")) or 0) // 86400, bool(device.get("upgradable")))


def _fetch_isp() -> tuple[dict, str]:
    if not site_manager_service.is_configured():
        return {}, ""
    payload = site_manager_service.fetch_isp_metrics("5m")
    return payload, payload.get("error", "")


def _fetch_names() -> tuple[dict, str]:
    return (site_manager_service.host_names() if site_manager_service.is_configured() else {}), ""


def _fetch_devices() -> tuple[list, str]:
    return (unifi_device_stats.fetch_device_stats() if unifi_service.is_configured() else []), ""


class Cache:
    """The last good answer of a slow call, so several screens share one request."""

    def __init__(self, fetch, seconds: int, empty):
        self.fetch, self.seconds = fetch, seconds
        self.value, self.error, self.tried = empty, "", None
        self.lock = Lock()

    def get(self):
        with self.lock:
            if self.tried is None or time.monotonic() - self.tried >= self.seconds:
                try:
                    value, self.error = self.fetch()
                    if not self.error:
                        self.value = value
                except Exception as error:  # the wall keeps showing what it has
                    logger.warning("Monitoring wall: %s", error)
                    self.error = "UniFi did not answer"
                self.tried = time.monotonic()
            return self.value


_isp = Cache(_fetch_isp, 300, {})
_names = Cache(_fetch_names, 3600, {})
_devices = Cache(_fetch_devices, 60, [])


def fetch_remote() -> Remote:
    """Waits on UniFi, so call it off the event loop."""
    lines = read_lines(_isp.get(), _names.get(), datetime.now(timezone.utc))
    return Remote(lines, _isp.error, read_gateway(_devices.get()))


def fetch_local() -> Local:
    with get_session() as session:
        return read_local(session)
