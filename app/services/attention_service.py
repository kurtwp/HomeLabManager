"""What the home page shows: things that need you, and what changed.

Everything here reads the database only, so the page never waits on a scan,
UniFi or any other device.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.changelog import ActionType, Changelog, EntityType
from app.models.device import Device
from app.models.ip_address import IPAddress
from app.models.network import Network
from app.models.observation import DriftIgnore, Observation
from app.models.scan_log import ScanLog
from app.models.ssl_certificate import SSLCertificate
from app.models.uptime_monitor import MonitoredHost
from app.services.conflict_service import detect_all_conflicts
from app.services.domain_service import TrackedDomain
from app.services.drift_service import CURRENT, Finding, find_drift, normalize_mac
from app.services.mac_watchlist_service import KnownMAC, detect_unknown_macs
from app.services.oui_service import lookup_manufacturer
from app.services.scanner import scan_changes

LISTED = 3  # rows of one kind before the rest are summed up
SOON = 30   # days of notice for warranties


@dataclass(frozen=True)
class Item:
    kind: str
    label: str      # the badge
    colour: str
    title: str
    detail: str = ""
    link: str = ""
    link_label: str = "Open"
    wake_mac: str | None = None
    mac: str | None = None              # an unknown device that can be trusted
    finding: Finding | None = None      # a record difference that can be ignored
    shared: tuple[str, str] | None = None   # MAC and its addresses, if that is fine


@dataclass(frozen=True)
class Change:
    when: datetime
    text: str
    link: str = ""


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _plural(number: int, word: str) -> str:
    return f"{number} {word}{'' if number == 1 else 's'}"


def _duration(span: timedelta) -> str:
    seconds = max(int(span.total_seconds()), 0)
    if seconds < 3600:
        return _plural(max(seconds // 60, 1), "minute")
    if seconds < 2 * 86400:
        return _plural(seconds // 3600, "hour")
    return _plural(seconds // 86400, "day")


def ago(moment: datetime, now: datetime | None = None) -> str:
    return f"{_duration((now or utcnow()) - moment.replace(tzinfo=None))} ago"


def _date(moment: datetime) -> str:
    return f"{moment.day} {moment:%b}"


def last_check(session: Session) -> datetime | None:
    """When a scan or a UniFi sync last saw the network."""
    seen = session.query(func.max(Observation.last_seen)).scalar()
    scanned = session.query(func.max(ScanLog.started_at)).filter(ScanLog.error.is_(None)).scalar()
    times = [t.replace(tzinfo=None) for t in (seen, scanned) if t]
    return max(times, default=None)


def _down(session: Session, now: datetime) -> list[Item]:
    items = []
    monitors = session.query(MonitoredHost).filter(
        MonitoredHost.is_enabled == True,  # noqa: E712
        MonitoredHost.current_status == "down").order_by(MonitoredHost.name)
    for host in monitors:
        port = host.monitor_type == "port" and host.port
        since = host.last_seen_up
        how_long = f"for {_duration(now - since.replace(tzinfo=None))}" if since else "since it was added"
        record = session.query(IPAddress).filter(
            IPAddress.address == host.ip_address, IPAddress.mac_address.isnot(None)).first()
        items.append(Item(
            "down", "Down", "text-red", f"{host.name} has not answered {how_long}",
            f"{host.ip_address}, port {port}" if port else host.ip_address,
            "/port-monitor" if port else "/uptime",
            wake_mac=None if port or not record else normalize_mac(record.mac_address)))
    return items


def _expiring(session: Session, now: datetime) -> list[Item]:
    things = [(f"Certificate for {c.host}", c.not_after, c.alert_days, "/ssl-tracker")
              for c in session.query(SSLCertificate)]
    things += [(f"Domain {d.domain}", d.expiry_date, d.alert_days, "/domain-tracker")
               for d in session.query(TrackedDomain)]
    things += [(f"Warranty for {d.name}", d.warranty_expiry, SOON, f"/devices/{d.id}")
               for d in session.query(Device).filter(Device.warranty_expiry.isnot(None))]
    found = []
    for name, expiry, notice, link in things:
        if not expiry:
            continue
        expiry = expiry.replace(tzinfo=None)
        days = (expiry.date() - now.date()).days
        if days > (notice or SOON):
            continue
        ends = name.startswith("Warranty")
        if expiry <= now:
            title, label, colour = f"{name} {'ended' if ends else 'expired'} {_date(expiry)}", "Expired", "text-red"
        else:
            title = f"{name} {'ends' if ends else 'expires'} {_date(expiry)}"
            label, colour = _plural(days, "day") if days else "Today", "text-orange"
        found.append((expiry, Item("expiry", label, colour, title, link=link, link_label="View")))
    return [item for _, item in sorted(found, key=lambda pair: pair[0])]


def _summed(items: list[Item], rest: str, link: str) -> list[Item]:
    """The first few rows, then one row for the others."""
    if len(items) <= LISTED:
        return items
    first = items[0]
    more = len(items) - LISTED
    return items[:LISTED] + [Item(first.kind, first.label, first.colour, rest.format(more),
                                  link=link, link_label="Review")]


def accept_shared_mac(session: Session, shared: tuple[str, str]) -> None:
    """One machine may hold two addresses. Stop listing these until they change."""
    key = dict(address=shared[0], kind="samemac", value=shared[1])
    if not session.query(DriftIgnore).filter_by(**key).first():
        session.add(DriftIgnore(**key))
        session.commit()


def _conflicts(session: Session) -> list[Item]:
    conflicts = detect_all_conflicts(session)
    items = [Item("conflict", "Conflict", "text-red",
                  f"{c['address']} is recorded {c['count']} times", link=f"/ips/{c['entries'][0]['id']}")
             for c in conflicts["ip_conflicts"]]
    accepted = {(i.address, i.value) for i in session.query(DriftIgnore).filter_by(kind="samemac")}
    for c in conflicts["mac_conflicts"]:
        addresses = sorted(e["address"] for e in c["entries"])
        shared = (c["mac_address"], ",".join(addresses)[:255])
        devices = {d for (d,) in session.query(IPAddress.device_id)
                   .filter(IPAddress.id.in_([e["id"] for e in c["entries"]]))}
        if shared in accepted or (len(devices) == 1 and None not in devices):
            continue  # recorded as one device
        items.append(Item("conflict", "Same MAC", "text-orange",
                          f"MAC {c['mac_address']} is on {c['count']} addresses",
                          ", ".join(addresses[:4]), f"/ips/{c['entries'][0]['id']}", shared=shared))
    return _summed(items, "{} more conflicts", "/records-check")


def _unknown(session: Session) -> tuple[list[Item], set[int]]:
    if session.query(KnownMAC.id).first() is None:
        return [], set()  # nothing has been marked as yours yet
    items, ids = [], set()
    for device in detect_unknown_macs(session):
        ids.add(device["ip_id"])
        maker = lookup_manufacturer(device["mac"])
        name = "" if device["hostname"] == "—" else f", calls itself {device['hostname']}"
        items.append(Item(
            "unknown", "Unknown device", "text-orange",
            f"Unknown device at {device['address']} on {device['network']}",
            f"MAC {device['mac']}{f', made by {maker}' if maker else ''}{name}",
            f"/ips/{device['ip_id']}", mac=device["mac"]))
    return _summed(items, "{} more unknown devices", "/mac-watchlist"), ids


def _differences(findings: list[Finding], names: dict[int, str], skip_new: set[int]) -> list[Item]:
    by_kind: dict[str, list[Finding]] = {}
    for finding in findings:
        if not (finding.kind == "new" and finding.ip_id in skip_new):
            by_kind.setdefault(finding.kind, []).append(finding)

    def row(f: Finding) -> Item:
        name = names.get(f.ip_id) or f.address
        label, colour, title, detail = {
            "mac": ("Different device", "text-red", f"Another device is using {name}'s address {f.address}", ""),
            "moved": ("Moved", "text-purple", f"{name} has moved from {f.address} to {f.value}", ""),
            "pool": ("Clash risk", "text-orange",
                     f"{name} is static at {f.address}, inside the DHCP range",
                     "Another device could be handed the same address"),
            "quiet": ("Stale", "text-purple", f"{name} has not been seen for 30 days", f.address),
            "name": ("Name differs", "text-purple", f"{f.address}: your record says {f.record}", f.network),
            "new": ("New device", "text-blue", f"New address {f.address}", f.network),
        }[f.kind]
        return Item(f.kind, label, colour, title, detail or f"{f.record}. {f.network}",
                    "/records-check", "Review", finding=f)

    items: list[Item] = []
    for kind, rest in (("mac", "{} more addresses used by a different device"),
                       ("moved", "{} more devices have moved"),
                       ("pool", "{} more static addresses inside the DHCP range"),
                       ("new", "{} more new addresses")):
        items += _summed([row(f) for f in by_kind.get(kind, [])], rest, "/records-check")
    for kind, label, many in (("quiet", "Stale", "{} static addresses have not been seen for 30 days"),
                              ("name", "Name differs", "{} devices call themselves something else")):
        found = by_kind.get(kind, [])
        if len(found) == 1:
            items.append(row(found[0]))
        elif found:
            items.append(Item(kind, label, "text-purple", many.format(len(found)),
                              link="/records-check", link_label="Review"))
    return items


def needs_attention(session: Session, now: datetime | None = None) -> list[Item]:
    """Everything that wants a decision, most urgent first."""
    now = now or utcnow()
    unknown, unknown_ids = _unknown(session)
    findings = find_drift(session, now)["findings"]
    ids = {f.ip_id for f in findings}
    names = dict(session.query(IPAddress.id, IPAddress.hostname).filter(IPAddress.id.in_(ids))) if ids else {}
    items = _down(session, now) + _conflicts(session) + unknown
    items += _differences(findings, names, unknown_ids) + _expiring(session, now)

    seen = last_check(session)
    if session.query(Network.id).first() and (seen is None or now - seen > CURRENT):
        items.append(Item(
            "unchecked", "Not checked", "text-orange",
            "No scan or UniFi sync in the last 7 days" if seen else "No network has been scanned yet",
            "New, moved and missing devices can't be spotted until one runs", "/networks"))
    return items


def recent_changes(session: Session, now: datetime | None = None, limit: int = 8) -> list[Change]:
    """What changed in the last 24 hours, newest first."""
    now = now or utcnow()
    since = now - timedelta(days=1)
    words = {EntityType.IP_ADDRESS: ("address", "/ips/"), EntityType.DEVICE: ("device", "/devices/"),
             EntityType.NETWORK: ("network", "/networks/")}
    changes = []
    entries = session.query(Changelog).filter(Changelog.timestamp >= since) \
        .order_by(Changelog.timestamp.desc()).limit(limit)
    for entry in entries:
        word, path = words.get(entry.entity_type, (entry.entity_type.value, ""))
        name = entry.entity_name or f"#{entry.entity_id}"
        if entry.action == ActionType.CREATED:
            text = f"New {word} {name}"
        else:
            text = f"{word.capitalize()} {name} {entry.action.value}"
        gone = entry.action == ActionType.DELETED or not path
        changes.append(Change(entry.timestamp.replace(tzinfo=None), text,
                              "" if gone else f"{path}{entry.entity_id}"))
    logs = session.query(ScanLog).filter(ScanLog.started_at >= since) \
        .order_by(ScanLog.started_at.desc())
    for log in logs:
        for change in scan_changes(log):
            if not change["what"].startswith("New address"):  # the history has these
                what = change["what"]
                changes.append(Change(log.started_at.replace(tzinfo=None),
                                      f"{change['address']}: {what[0].lower()}{what[1:]}",
                                      f"/ips/{change['ip_id']}"))
    changes.sort(key=lambda c: c.when, reverse=True)
    return changes[:limit]
