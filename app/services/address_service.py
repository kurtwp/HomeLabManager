"""One address: who has had it, what runs on it, and finding a free one."""

import errno
import ipaddress
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.address_history import AddressService, AddressSighting
from app.models.ip_address import AssignmentType, IPAddress, IPStatus
from app.models.network import Network
from app.models.observation import Observation
from app.models.uptime_monitor import MonitoredHost, UptimeEvent
from app.services.ip_service import create_ip

DAYS = 30
TRIES = 10  # addresses tried before giving up

PORTS = {
    21: "FTP", 22: "SSH", 23: "Telnet", 53: "DNS", 80: "Web", 139: "File sharing", 443: "Web (secure)",
    445: "File sharing", 548: "Apple file sharing", 631: "Printing", 1883: "MQTT", 2283: "Immich",
    3000: "Web app", 3389: "Remote desktop", 5000: "Web app", 5001: "Web app (secure)", 5432: "PostgreSQL",
    5900: "Screen sharing", 8000: "Web app", 8006: "Proxmox", 8080: "Web app", 8096: "Jellyfin",
    8123: "Home Assistant", 8200: "Web app", 8443: "Web app (secure)", 9000: "Web app", 9100: "Printer",
    32400: "Plex", 62078: "iPhone or iPad sync",
}
SECURE_PORTS = {443, 5001, 8006, 8443}
WEB_PORTS = SECURE_PORTS | {80, 2283, 3000, 5000, 8000, 8080, 8096, 8123, 8200, 9000, 32400}


def local_day(moment: datetime) -> date:
    """The server's local date for a stored UTC time."""
    return moment.replace(tzinfo=timezone.utc).astimezone().date()


# --- History ---

@dataclass(frozen=True)
class Day:
    day: date
    state: str  # seen, down, unseen


@dataclass
class Period:
    first: date
    last: date
    mac: str
    name: str


@dataclass
class History:
    days: list[Day]
    periods: list[Period]  # newest first
    since: date | None     # first day anything was recorded here


def history(session: Session, address: str, now: datetime) -> History:
    rows = session.query(AddressSighting).filter(AddressSighting.address == address) \
        .order_by(AddressSighting.day, AddressSighting.last_seen).all()
    holder: dict[date, AddressSighting] = {}
    for row in rows:
        kept = holder.get(row.day)
        if kept is None or row.mac_address or not kept.mac_address:
            holder[row.day] = row

    periods: list[Period] = []
    for day, row in sorted(holder.items()):
        last = periods[-1] if periods else None
        same = last and (not row.mac_address or not last.mac or row.mac_address == last.mac)
        if same:
            last.last = day
            last.mac = last.mac or row.mac_address
            last.name = row.hostname or last.name
        else:
            periods.append(Period(day, day, row.mac_address, row.hostname or ""))

    monitors = session.query(MonitoredHost.id).filter(MonitoredHost.ip_address == address,
                                                      MonitoredHost.monitor_type != "port")
    today = local_day(now)
    start = today - timedelta(days=DAYS - 1)
    down = {local_day(e.timestamp) for e in session.query(UptimeEvent).filter(
        UptimeEvent.host_id.in_(monitors), UptimeEvent.event_type == "down")}
    if session.query(MonitoredHost.id).filter(
            MonitoredHost.ip_address == address, MonitoredHost.monitor_type != "port",
            MonitoredHost.is_enabled == True,  # noqa: E712
            MonitoredHost.current_status == "down").first():
        down.add(today)
    days = []
    for offset in range(DAYS):
        day = start + timedelta(days=offset)
        days.append(Day(day, "down" if day in down else "seen" if day in holder else "unseen"))
    return History(days, periods[::-1], min(holder, default=None))


# --- Services ---

@dataclass(frozen=True)
class Service:
    port: int
    name: str
    state: str                # up, down (monitored); open, closed (last search)
    monitored: bool
    checked_at: datetime | None

    def url(self, address: str) -> str:
        if self.port not in WEB_PORTS:
            return ""
        scheme = "https" if self.port in SECURE_PORTS else "http"
        return f"{scheme}://{address}:{self.port}"


def services(session: Session, address: str) -> list[Service]:
    """Ports found by searching, merged with the port monitors you set up."""
    found = {row.port: row for row in
             session.query(AddressService).filter(AddressService.address == address)}
    monitored = {m.port: m for m in session.query(MonitoredHost).filter(
        MonitoredHost.ip_address == address, MonitoredHost.monitor_type == "port",
        MonitoredHost.port.isnot(None))}
    result = []
    for port in sorted(found.keys() | monitored.keys()):
        row, monitor = found.get(port), monitored.get(port)
        name = (row and row.name) or (monitor and monitor.name) or PORTS.get(port, f"Port {port}")
        if monitor and monitor.current_status in ("up", "down"):
            state = monitor.current_status
        else:
            state = "open" if row and row.is_open else "closed" if row else "unknown"
        result.append(Service(port, name, state, monitor is not None, row.checked_at if row else None))
    return result


def open_ports(address: str, ports=tuple(PORTS), timeout: float = 1.0) -> list[int]:
    """Which of these TCP ports accept a connection."""
    return sorted(port for port, answer in _connect_all(address, ports, timeout).items() if answer == 0)


def save_services(session: Session, address: str, ports: list[int], now: datetime) -> None:
    rows = {row.port: row for row in
            session.query(AddressService).filter(AddressService.address == address)}
    for port in ports:
        if port not in rows:
            rows[port] = AddressService(address=address, port=port, checked_at=now)
            session.add(rows[port])
    for port, row in rows.items():
        row.is_open = port in ports
        row.checked_at = now
    session.commit()


def rename_service(session: Session, address: str, port: int, name: str) -> None:
    row = session.query(AddressService).filter_by(address=address, port=port).first()
    if row is None:
        row = AddressService(address=address, port=port, is_open=False,
                             checked_at=datetime.now(timezone.utc).replace(tzinfo=None))
        session.add(row)
    row.name = name.strip() or None
    session.commit()


def forget_service(session: Session, address: str, port: int) -> None:
    row = session.query(AddressService).filter_by(address=address, port=port).first()
    if row:
        session.delete(row)
        session.commit()


# --- Finding a free address ---

@dataclass(frozen=True)
class Probe:
    """What answered at an address just now. None means it could not be checked."""
    ping: bool | None
    ports: list[int]          # ports that answered, even by refusing
    arp: str | None           # MAC address that answered
    routed: bool | None       # behind a router, so ARP can't be asked


@dataclass(frozen=True)
class Check:
    state: str  # passed, unchecked
    text: str


@dataclass
class Offer:
    address: str | None
    checks: list[Check] = field(default_factory=list)
    in_use: list[str] = field(default_factory=list)  # unrecorded, but something answered


def _connect_all(address: str, ports, timeout: float) -> dict[int, int]:
    def connect(port):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            try:
                return port, sock.connect_ex((address, port))
            except OSError:
                return port, -1

    with ThreadPoolExecutor(max_workers=len(ports)) as pool:
        return dict(pool.map(connect, ports))


def _run(command: list[str]) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=5)
    except (subprocess.TimeoutExpired, OSError):
        return None


def probe_address(address: str) -> Probe:
    """Ping, try common ports, then ask which hardware address answered."""
    ping = _run(["ping", "-c", "2", "-W", "1", address])
    # A refused connection is an answer too: something is there to refuse it
    answers = _connect_all(address, tuple(PORTS), 1.0)
    ports = sorted(p for p, answer in answers.items() if answer in (0, errno.ECONNREFUSED))
    route = _run(["ip", "-4", "route", "get", address])
    routed = None
    if route and route.returncode == 0:
        routed = " via " in route.stdout
    arp = None
    neighbor = _run(["ip", "-4", "neigh", "show", address])
    if neighbor and neighbor.returncode == 0:
        match = re.search(r"lladdr ([0-9a-fA-F:]{17})", neighbor.stdout)
        arp = match.group(1).upper() if match else None
    elif not routed:
        routed = None
    if route and route.stdout.startswith("local "):
        arp = arp or "this server"
    return Probe(None if ping is None else ping.returncode == 0, ports, arp, routed)


def _spoken_for(session: Session, now: datetime) -> set[str]:
    """Addresses that are recorded, monitored, or were used in the last 30 days."""
    since = now - timedelta(days=DAYS)
    taken = {a for (a,) in session.query(IPAddress.address)}
    taken |= {a for (a,) in session.query(MonitoredHost.ip_address)}
    taken |= {a for (a,) in session.query(Observation.address).filter(Observation.last_seen >= since)}
    taken |= {a for (a,) in session.query(AddressSighting.address)
              .filter(AddressSighting.day >= local_day(since))}
    return taken


def _checked_lately(session: Session, subnet, now: datetime) -> bool:
    since = now - timedelta(days=DAYS)
    return any(ipaddress.ip_address(a) in subnet for (a,) in
               session.query(Observation.address).filter(Observation.last_seen >= since))


def find_free(session: Session, network_id: int, skip=frozenset(), probe=probe_address,
              now: datetime | None = None) -> Offer:
    """The lowest address nothing has a claim on and nothing answers at."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    network = session.get(Network, network_id)
    subnet = ipaddress.ip_network(network.cidr, strict=False)
    try:
        pool = (ipaddress.ip_address(network.dhcp_start), ipaddress.ip_address(network.dhcp_end))
    except ValueError:
        pool = None
    taken = _spoken_for(session, now) | {network.gateway} | set(skip)
    recorded_use = _checked_lately(session, subnet, now)

    in_use: list[str] = []
    for host in subnet.hosts():
        address = str(host)
        if address in taken or (pool and pool[0] <= host <= pool[1]):
            continue
        answer = probe(address)
        if answer.ping or answer.ports or answer.arp:
            in_use.append(address)
            if len(in_use) >= TRIES:
                break
            continue
        checks = [Check("passed", "Not recorded or monitored")]
        checks.append(Check("passed", "No reply to ping") if answer.ping is False
                      else Check("unchecked", "Ping could not be run on this server"))
        checks.append(Check("passed", "Nothing answered on common ports"))
        if answer.routed is False:
            checks.append(Check("passed", "No answer to ARP"))
        else:
            why = "this network is behind the router" if answer.routed else "this server can't tell"
            checks.append(Check("unchecked", f"ARP not checked ({why}), so a silent device would be missed"))
        checks.append(Check("passed", "Outside the DHCP range") if pool else
                      Check("unchecked", "No DHCP range is set for this network"))
        checks.append(Check("passed", "Not seen in use in the last 30 days") if recorded_use else
                      Check("unchecked", "No scan or sync of this network in the last 30 days"))
        return Offer(address, checks, in_use)
    return Offer(None, [], in_use)


def reserve(session: Session, network_id: int, address: str, name: str = "") -> IPAddress:
    """Record an offered address as yours."""
    if session.query(IPAddress.id).filter(IPAddress.address == address).first():
        raise ValueError(f"{address} has been recorded since it was offered")
    row = create_ip(session, address=address, network_id=network_id, hostname=name.strip() or None,
                    assignment_type=AssignmentType.RESERVED, status=IPStatus.UNKNOWN, source="manual")
    row.last_seen = None  # nothing has been seen there yet
    session.commit()
    return row
