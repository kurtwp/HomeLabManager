"""The network map: what is plugged into what, and what a failure takes with it.

UniFi's controller says which switch port or access point each device is on.
That is saved at each UniFi sync; the map is drawn from the saved copy.
Anything UniFi doesn't place is listed as such, never guessed.
"""

import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.models.address_history import AddressService
from app.models.ip_address import IPAddress, IPStatus
from app.models.observation import Observation
from app.models.topology import TopologyNode
from app.models.uptime_monitor import MonitoredHost
from app.services.address_service import PORTS
from app.services.drift_service import CURRENT, normalize_mac
from config import UNIFI_API_KEY, UNIFI_BASE_URL

GATEWAYS = {"ugw", "udm", "uxg"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def fetch() -> tuple[list[dict], list[dict]]:
    """Devices and connected clients, with their connections, from the controller."""
    with httpx.Client(base_url=f"{UNIFI_BASE_URL}/proxy/network/api/s/default",
                      headers={"X-API-KEY": UNIFI_API_KEY, "Accept": "application/json"},
                      verify=False, timeout=20) as client:  # self-signed certificate on the console
        answers = []
        for path in ("/stat/device", "/stat/sta"):
            response = client.get(path)
            response.raise_for_status()
            answers.append(response.json().get("data", []))
    return answers[0], answers[1]


def _kind(device: dict) -> str:
    kind = (device.get("type") or "").lower()
    return "gateway" if kind in GATEWAYS else "ap" if kind == "uap" else "switch"


def _device_row(device: dict, mac: str) -> dict:
    kind = _kind(device)
    uplink = device.get("uplink") or {}
    # A gateway's "ip" is its internet address, and its uplink is the internet
    parent = None if kind == "gateway" else normalize_mac(uplink.get("uplink_mac"))
    return dict(
        mac_address=mac, name=device.get("name") or device.get("model") or mac, kind=kind,
        ip_address=device.get("lan_ip") if kind == "gateway" else device.get("ip"),
        parent_mac=parent,
        parent_port=uplink.get("uplink_remote_port") if parent else None,
        link=("wireless" if uplink.get("type") == "wireless" else "wired") if parent else None,
        port_count=len(device.get("port_table") or []) or None,
        online=device.get("state", 1) == 1)


def _client_row(client: dict, mac: str, records: dict) -> dict:
    wired = bool(client.get("is_wired"))
    parent = normalize_mac(client.get("sw_mac") if wired else client.get("ap_mac"))
    recorded_name, recorded_ip = records.get(mac, (None, None))
    return dict(
        mac_address=mac, name=client.get("name") or client.get("hostname") or recorded_name or mac,
        kind="client", ip_address=client.get("ip") or client.get("last_ip") or recorded_ip,
        parent_mac=parent, parent_port=client.get("sw_port") if wired and parent else None,
        link=("wired" if wired else "wireless") if parent else None, port_count=None, online=True)


def save(session: Session, devices: list[dict], clients: list[dict]) -> int:
    """Replace the saved map. An empty device list keeps the last one."""
    if not devices:
        return 0
    before = {n.mac_address: n for n in session.query(TopologyNode)}
    records = {}
    for row in session.query(IPAddress).filter(IPAddress.mac_address.isnot(None)):
        records[normalize_mac(row.mac_address)] = (row.hostname, row.address)

    rows: dict[str, dict] = {}
    for device in devices:
        mac = normalize_mac(device.get("mac"))
        if mac:
            rows[mac] = _device_row(device, mac)
            if rows[mac]["kind"] == "gateway" and not rows[mac]["ip_address"]:
                rows[mac]["ip_address"] = records.get(mac, (None, None))[1]
    device_macs = set(rows)
    for mac, row in rows.items():
        old = before.get(mac)
        # A switch that has dropped off no longer says where it was
        if not row["online"] and not row["parent_mac"] and row["kind"] != "gateway" and old:
            row.update(parent_mac=old.parent_mac, parent_port=old.parent_port, link=old.link)
    for client in clients:
        mac = normalize_mac(client.get("mac"))
        if mac and mac not in device_macs:
            rows[mac] = _client_row(client, mac, records)

    for row in rows.values():
        if row["parent_mac"] not in device_macs or row["parent_mac"] == row["mac_address"]:
            row.update(parent_mac=None, parent_port=None, link=None)

    now = utcnow()
    for mac, old in before.items():
        if mac not in rows:
            session.delete(old)
    for mac, row in rows.items():
        if mac in before:
            for key, value in row.items():
                setattr(before[mac], key, value)
            before[mac].seen_at = now
        else:
            session.add(TopologyNode(**row, seen_at=now))
    session.commit()
    return len(rows)


def refresh(session: Session) -> int:
    return save(session, *fetch())


# --- Reading the saved map ---

@dataclass
class Node:
    mac: str
    name: str
    kind: str
    ip: str | None
    parent_mac: str | None
    port: int | None
    link: str | None
    port_count: int | None
    online: bool
    children: list["Node"] = field(default_factory=list)


@dataclass
class Map:
    nodes: dict[str, Node]
    roots: list[Node]     # gateways, and switches UniFi places nowhere but has things below
    unplaced: list[Node]  # no connection reported
    seen_at: datetime | None


def _order(node: Node):
    return (node.kind == "client", node.port is None, node.port or 0, node.name.lower())


def load(session: Session) -> Map:
    rows = session.query(TopologyNode).all()
    nodes = {r.mac_address: Node(r.mac_address, r.name, r.kind, r.ip_address, r.parent_mac, r.parent_port,
                                 r.link, r.port_count, r.online) for r in rows}
    # Data that goes in a circle is cut where it closes
    for node in nodes.values():
        seen, step = {node.mac}, node
        while step.parent_mac in nodes:
            if step.parent_mac in seen:
                step.parent_mac = step.port = step.link = None
                break
            seen.add(step.parent_mac)
            step = nodes[step.parent_mac]
    for node in nodes.values():
        if node.parent_mac in nodes:
            nodes[node.parent_mac].children.append(node)
    for node in nodes.values():
        node.children.sort(key=_order)
    loose = sorted((n for n in nodes.values() if n.parent_mac not in nodes), key=_order)
    roots = [n for n in loose if n.kind == "gateway" or n.children]
    return Map(nodes, roots, [n for n in loose if n not in roots],
               max((r.seen_at for r in rows), default=None))


def below(node: Node) -> list[Node]:
    found = []
    for child in node.children:
        found.append(child)
        found += below(child)
    return found


# --- What a failure takes with it ---

def local_addresses() -> set[str]:
    """This server's own addresses. A scan sees no MAC for them."""
    try:
        result = subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"],
                                capture_output=True, text=True, timeout=5)
    except (subprocess.TimeoutExpired, OSError):
        return set()
    return set(re.findall(r"\binet (\d+\.\d+\.\d+\.\d+)/", result.stdout))


def _other_addresses(session: Session, network: Map, nodes: list[Node]) -> dict[str, str]:
    """Further addresses known to be on these machines: address -> machine name.

    Known means the same MAC, the same linked device, or both on this server.
    Names are not enough.
    """
    # An inactive record is likely an address the machine has since given up
    records = session.query(IPAddress.address, IPAddress.mac_address, IPAddress.device_id) \
        .filter(IPAddress.status != IPStatus.INACTIVE).all()
    macs = {address: normalize_mac(mac) for address, mac, _ in records}
    # What a recent check saw overrules an older record
    recent = session.query(Observation).filter(Observation.last_seen >= utcnow() - CURRENT,
                                               Observation.mac_address.isnot(None))
    for seen in recent.order_by(Observation.last_seen):
        macs[seen.address] = normalize_mac(seen.mac_address)
    devices = {address: device for address, _, device in records if device}
    local = local_addresses()
    mapped = {n.ip for n in network.nodes.values() if n.ip}

    extra: dict[str, str] = {}
    for node in nodes:
        same = {address for address, mac in macs.items() if mac == node.mac}
        if node.ip in devices:
            same |= {address for address, device in devices.items() if device == devices[node.ip]}
        if node.ip in local:
            same |= local
        for address in same - mapped:
            extra[address] = node.name
    return extra


@dataclass(frozen=True)
class Lost:
    name: str
    where: str
    ports: tuple[int, ...]
    down: bool  # already down now

    @property
    def label(self) -> str:
        if not self.ports:
            return self.name
        word = "port" if len(self.ports) == 1 else "ports"
        return f"{self.name} ({word} {', '.join(map(str, self.ports))})"


@dataclass
class Impact:
    node: Node
    devices: list[Node]  # UniFi switches and access points
    clients: list[Node]
    services: list[Lost]
    also: list[tuple[str, str]]  # second addresses: (address, machine)


def impact(session: Session, network: Map, mac: str) -> Impact:
    node = network.nodes[mac]
    lost = below(node)
    at = {n.ip: n.name for n in [node, *lost] if n.ip}
    extra = _other_addresses(session, network, [node, *lost])
    everywhere = {**extra, **at}

    # One entry per name on each machine, whatever found it and however often
    found: dict[tuple, dict] = {}

    def add(address: str, name: str | None, port: int | None, down: bool = False) -> None:
        machine = everywhere[address]
        # A port nobody has named stays its own entry
        key = (machine, name.lower()) if name else (machine, port)
        entry = found.setdefault(key, {"name": name or PORTS.get(port, "Service"), "where": machine,
                                       "ports": set(), "down": False})
        if port:
            entry["ports"].add(port)
        entry["down"] = entry["down"] or down

    used: set[str] = set()
    monitors = session.query(MonitoredHost).filter(MonitoredHost.ip_address.in_(everywhere),
                                                   MonitoredHost.is_enabled == True).all()  # noqa: E712
    named = {(m.ip_address, m.port): m.name for m in monitors if m.monitor_type == "port"}
    for row in session.query(AddressService).filter(AddressService.address.in_(everywhere)):
        if row.is_open:
            used.add(row.address)
            add(row.address, row.name or named.get((row.address, row.port)), row.port)
    for monitor in monitors:
        used.add(monitor.ip_address)
        port = monitor.port if monitor.monitor_type == "port" else None
        down = monitor.current_status == "down"
        if port is None and monitor.name.lower() == everywhere[monitor.ip_address].lower():
            continue  # it watches the machine itself, which is already counted
        add(monitor.ip_address, monitor.name, port, down)

    return Impact(
        node, [n for n in lost if n.kind != "client"], [n for n in lost if n.kind == "client"],
        sorted((Lost(e["name"], e["where"], tuple(sorted(e["ports"])), e["down"]) for e in found.values()),
               key=lambda s: (not s.down, s.where.lower(), s.name.lower(), s.ports)),
        sorted((address, name) for address, name in extra.items() if address in used))
