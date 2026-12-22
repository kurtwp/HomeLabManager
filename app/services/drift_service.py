"""Records vs. network: compare what you wrote down with what checks find.

Scans and UniFi syncs save what they saw as observations. A record created by a
check follows the network; anything you wrote yourself stays as it is, and the
difference is listed here until you fix or ignore it.
"""

import ipaddress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.address_history import AddressSighting
from app.models.custom_field import CustomFieldValue
from app.models.documentation import Documentation
from app.models.ip_address import AssignmentType, IPAddress, IPStatus
from app.models.network import Network
from app.models.note import Note
from app.models.observation import DriftIgnore, Observation
from app.services.ip_service import delete_ip, update_ip

# Records with these sources were created by a check rather than typed in
AUTOMATIC_SOURCES = {"nmap_scan", "ping_scan", "snmp_discovery", "unifi_client", "unifi_device"}

CURRENT = timedelta(days=7)    # observations older than this are not compared
QUIET = timedelta(days=30)     # static address not seen for this long
ARRIVAL = timedelta(days=7)    # how long a new arrival stays listed


class FixError(Exception):
    """A fix could not be applied; the message says why."""


@dataclass(frozen=True)
class Finding:
    kind: str       # mac, moved, name, pool, quiet, new
    ip_id: int
    address: str
    record: str     # what the record says
    network: str    # what the network says
    value: str      # what a fix would write, and what an ignore remembers


def follows_network(record: IPAddress) -> bool:
    """A lease found by a check: its MAC changes with whoever holds it."""
    return record.source in AUTOMATIC_SOURCES and record.assignment_type == AssignmentType.DHCP


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _naive(moment: datetime | None) -> datetime | None:
    return moment.replace(tzinfo=None) if moment else None


def normalize_mac(mac: str | None) -> str | None:
    digits = "".join(c for c in (mac or "") if c.isalnum()).upper()
    if len(digits) != 12:
        return None
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2))


def _short_name(name: str) -> str:
    return name.strip().split(".")[0].lower()


def record_observations(session: Session, seen: list[dict], source: str,
                        when: datetime | None = None) -> None:
    """Save what a check saw. ``seen`` holds address, mac and hostname. Does not commit."""
    when = _naive(when) or _utcnow()
    existing = {o.address: o for o in session.query(Observation).filter(Observation.source == source)}
    for item in seen:
        row = existing.get(item["address"])
        if row is None:
            row = existing[item["address"]] = Observation(
                address=item["address"], source=source, first_seen=when)
            session.add(row)
        mac = normalize_mac(item.get("mac"))
        # A different device at this address brings its own name, or none
        if mac and row.mac_address and mac != row.mac_address:
            row.hostname = None
        row.mac_address = mac or row.mac_address
        row.hostname = item.get("hostname") or row.hostname
        row.last_seen = when
        _record_sighting(session, item["address"], mac, item.get("hostname"), when)
    session.flush()


def _record_sighting(session: Session, address: str, mac: str | None, hostname: str | None,
                     when: datetime) -> None:
    """One row per device per address per day: the history on the address page."""
    day = when.replace(tzinfo=timezone.utc).astimezone().date()
    row = session.query(AddressSighting).filter_by(address=address, day=day, mac_address=mac or "").first()
    if row is None:
        row = AddressSighting(address=address, day=day, mac_address=mac or "", last_seen=when)
        session.add(row)
        session.flush()
    row.hostname = hostname or row.hostname
    row.last_seen = max(row.last_seen, when)


def _network_checks(networks: list[Network], observations: list[Observation]) -> dict[int, datetime]:
    """When each network was last checked."""
    parsed = []
    for net in networks:
        try:
            parsed.append((net.id, ipaddress.ip_network(net.cidr, strict=False)))
        except ValueError:
            continue
    checked: dict[int, datetime] = {}
    for obs in observations:
        try:
            address = ipaddress.ip_address(obs.address)
        except ValueError:
            continue
        for net_id, net in parsed:
            if address in net and obs.last_seen > checked.get(net_id, datetime.min):
                checked[net_id] = obs.last_seen
    return checked


def _in_range(address: str, start: str | None, end: str | None) -> bool:
    try:
        return ipaddress.ip_address(start) <= ipaddress.ip_address(address) <= ipaddress.ip_address(end)
    except (ValueError, TypeError):
        return False


def _compare(record: IPAddress, here: list[Observation], by_mac: dict, checked: datetime | None,
             baseline: datetime | None, now: datetime):
    """Yield (kind, record says, network says, value) for one record."""
    current = sorted((o for o in here if now - o.last_seen <= CURRENT),
                     key=lambda o: o.last_seen, reverse=True)
    mac = normalize_mac(record.mac_address)
    wrong_mac = moved = False

    if mac and not follows_network(record):
        at_record = max((o.last_seen for o in here if o.mac_address == mac), default=None)
        elsewhere = [o for o in by_mac.get(mac, [])
                     if o.address != record.address and now - o.last_seen <= CURRENT]
        latest = max(elsewhere, key=lambda o: o.last_seen, default=None)
        # Moved: seen elsewhere since a check of this network last found it here.
        # A device with two addresses is found at both, so it isn't listed.
        if latest and checked and (at_record is None or (
                latest.last_seen > at_record and checked - at_record > timedelta(hours=1))):
            moved = True
            yield ("moved", f"{record.hostname or 'MAC ' + mac} is at {record.address}",
                   f"The same MAC is now at {latest.address}", latest.address)

        holder = next((o.mac_address for o in current if o.mac_address), None)
        if not moved and holder and holder != mac:
            wrong_mac = True
            yield ("mac", f"MAC {mac}", f"MAC {holder} is using it", holder)

    names = [o.hostname for o in current if o.hostname]
    if (record.hostname and names and not moved and not wrong_mac
            and _short_name(record.hostname) not in {_short_name(n) for n in names}):
        yield ("name", record.hostname, f"Calls itself {names[0]}", names[0])

    if record.assignment_type == AssignmentType.STATIC and record.status != IPStatus.INACTIVE and not moved:
        last = max([o.last_seen for o in here] + [_naive(record.last_seen) or _naive(record.created_at)])
        if checked and now - checked <= CURRENT and now - last > QUIET:
            yield ("quiet", f"{record.hostname or 'A device'}, static",
                   f"Not seen since {last:%d %b %Y}", f"{last:%Y-%m-%d}")

    net = record.network
    if (record.assignment_type == AssignmentType.STATIC
            and not (record.source or "").startswith("unifi")  # a router reservation is safe
            and _in_range(record.address, net.dhcp_start, net.dhcp_end)):
        yield ("pool", f"{record.hostname or 'A device'}, static",
               "The router may hand this address to something else",
               f"{net.dhcp_start}-{net.dhcp_end}")

    created = _naive(record.created_at)
    if (record.source in AUTOMATIC_SOURCES and baseline and created
            and created - baseline > timedelta(days=1) and now - created <= ARRIVAL):
        yield ("new", "Added by a check, not reviewed",
               f"First appeared {created:%d %b}" + (f", calls itself {names[0]}" if names else ""), "")


def find_drift(session: Session, now: datetime | None = None) -> dict:
    """Every difference between records and observations that isn't ignored.

    Returns findings, how many records could be compared (``checked``), how many
    of those have nothing to sort out (``matched``) and whether any check has run.
    """
    now = _naive(now) or _utcnow()
    observations = session.query(Observation).all()
    records = session.query(IPAddress).all()
    checks = _network_checks(session.query(Network).all(), observations)
    baseline = min((o.first_seen for o in observations), default=None)
    ignored = {(i.address, i.kind, i.value) for i in session.query(DriftIgnore)}
    by_address: dict[str, list] = {}
    by_mac: dict[str, list] = {}
    for obs in observations:
        by_address.setdefault(obs.address, []).append(obs)
        if obs.mac_address:
            by_mac.setdefault(obs.mac_address, []).append(obs)

    findings, checked, matched = [], 0, 0
    for record in records:
        here = by_address.get(record.address, [])
        last_check = checks.get(record.network_id)
        mine = [
            Finding(kind, record.id, record.address, says, network, value)
            for kind, says, network, value in _compare(record, here, by_mac, last_check, baseline, now)
            if (record.address, kind, value) not in ignored
        ]
        findings += mine
        if last_check and now - last_check <= CURRENT:
            checked += 1
            matched += all(f.kind == "new" for f in mine)

    order = ["mac", "moved", "pool", "quiet", "name", "new"]
    findings.sort(key=lambda f: (order.index(f.kind), ipaddress.ip_address(f.address)))
    return {"findings": findings, "checked": checked, "matched": matched,
            "has_observations": bool(observations)}


def _is_bare(session: Session, record: IPAddress) -> bool:
    """A record a check made that holds nothing you added, so it can be replaced."""
    if record.source not in AUTOMATIC_SOURCES or record.device_id or record.notes or record.tags:
        return False
    return not (
        session.query(Note.id).filter(Note.entity_type == "ip", Note.entity_id == record.id).first()
        or session.query(Documentation.id).filter(Documentation.linked_ip_id == record.id).first()
        or session.query(CustomFieldValue.id).filter(
            CustomFieldValue.entity_type == "ip", CustomFieldValue.entity_id == record.id).first()
    )


def _move(session: Session, ip_id: int, address: str) -> None:
    target = ipaddress.ip_address(address)
    network = next((n for n in session.query(Network)
                    if target in ipaddress.ip_network(n.cidr, strict=False)), None)
    if network is None:
        raise FixError(f"No network you've added contains {address}")
    others = session.query(IPAddress).filter(IPAddress.address == address, IPAddress.id != ip_id).all()
    if not all(_is_bare(session, other) for other in others):
        raise FixError(f"{address} already has a record with details of its own. Sort that one out first.")
    for other in others:
        delete_ip(session, other.id)
    update_ip(session, ip_id, address=address, network_id=network.id, status=IPStatus.ACTIVE)


def apply_fix(session: Session, finding: Finding, now: datetime | None = None) -> None:
    """Change the record to match the network, if the difference is still there."""
    if finding not in find_drift(session, now)["findings"]:
        raise FixError("That has changed since the page was loaded")
    if finding.kind == "mac":
        update_ip(session, finding.ip_id, mac_address=finding.value)
    elif finding.kind == "name":
        update_ip(session, finding.ip_id, hostname=finding.value)
    elif finding.kind == "moved":
        _move(session, finding.ip_id, finding.value)
    elif finding.kind == "quiet":
        update_ip(session, finding.ip_id, status=IPStatus.INACTIVE)
    else:
        raise FixError("There is nothing to change automatically")


def ignore(session: Session, finding: Finding) -> None:
    """Stop listing this difference until what the network says changes."""
    key = dict(address=finding.address, kind=finding.kind, value=finding.value)
    if not session.query(DriftIgnore).filter_by(**key).first():
        session.add(DriftIgnore(**key))
        session.commit()
