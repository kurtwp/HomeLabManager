"""Network scanning service using nmap for host discovery."""

import ipaddress
import json
import logging
import re
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

from sqlalchemy.orm import Session

from app.models.ip_address import IPAddress, AssignmentType, IPStatus
from app.models.network import Network
from app.models.scan_log import ScanLog
from app.models.changelog import EntityType, ActionType
from app.services import alert_service, notification_service
from app.services.changelog_service import log_change
from app.services.drift_service import follows_network, record_observations
from app.services.jobs import one_at_a_time
from app.services.mac_watchlist_service import KnownMAC


def scan_changes(log: ScanLog) -> list[dict]:
    """What a scan did, as {"ip_id", "address", "what"} in address order."""
    return json.loads(log.details)["changes"] if log.details else []


def _assignment(network: Network, address: str) -> AssignmentType:
    """Static when the network has a DHCP range and the address is outside it, else DHCP."""
    try:
        start, end = (ipaddress.ip_address(v) for v in (network.dhcp_start, network.dhcp_end))
        inside = start <= ipaddress.ip_address(address) <= end
    except (ValueError, TypeError):
        return AssignmentType.DHCP
    return AssignmentType.DHCP if inside else AssignmentType.STATIC


def resolve_hostname(ip: str) -> str | None:
    """Attempt reverse DNS lookup for an IP address."""
    try:
        hostname, _, _ = socket.gethostbyaddr(ip)
        return hostname
    except (socket.herror, socket.gaierror, OSError):
        return None


def parse_neighbors(output: str) -> dict[str, str]:
    """IPv4 address to MAC address, from the output of ``ip neigh show``."""
    found = {}
    for line in output.splitlines():
        match = re.match(r"(\d+\.\d+\.\d+\.\d+) .*?lladdr ([0-9a-fA-F:]{17})", line)
        if match:
            found[match.group(1)] = match.group(2).upper()
    return found


def _neighbor_macs() -> dict[str, str]:
    """MAC addresses the server has just talked to. Only covers its own subnets."""
    try:
        result = subprocess.run(["ip", "-4", "neigh", "show"], capture_output=True, text=True, timeout=10)
    except (subprocess.TimeoutExpired, OSError):
        return {}
    return parse_neighbors(result.stdout)


def discover_hosts(cidr: str) -> dict[str, str | None]:
    """Addresses that answer on a network, each with its MAC address if known."""
    hosts: dict[str, str | None] = {}

    # nmap -sn uses ARP on local subnets. As root it also prints MAC addresses.
    try:
        result = subprocess.run(["nmap", "-sn", cidr], capture_output=True, text=True, timeout=120)
        if result.returncode == 0:
            address = None
            for line in result.stdout.split("\n"):
                # "Nmap scan report for 192.168.2.5" or "... for name (192.168.2.5)"
                report = re.search(r"Nmap scan report for (?:.*?\()?(\d+\.\d+\.\d+\.\d+)\)?", line)
                if report:
                    address = report.group(1)
                    hosts[address] = None
                mac = re.match(r"MAC Address: ([0-9A-Fa-f:]{17})", line)
                if mac and address:
                    hosts[address] = mac.group(1).upper()
    except (subprocess.TimeoutExpired, OSError):
        # Fallback to parallel ping if nmap is not available
        net = ipaddress.ip_network(cidr, strict=False)
        all_host_ips = [str(ip) for ip in list(net.hosts())[:254]]

        def ping_host(host_str: str) -> str | None:
            try:
                res = subprocess.run(["ping", "-c", "1", "-W", "1", host_str], capture_output=True, timeout=3)
                if res.returncode == 0:
                    return host_str
            except (subprocess.TimeoutExpired, OSError):
                pass
            return None

        with ThreadPoolExecutor(max_workers=50) as executor:
            hosts = {host: None for host in executor.map(ping_host, all_host_ips) if host}

    neighbors = _neighbor_macs()
    return {address: mac or neighbors.get(address) for address, mac in hosts.items()}


@one_at_a_time
def scan_network(session: Session, network_id: int, scheduled: bool = False) -> ScanLog:
    """
    Scan a network for active hosts using nmap ping scan.

    - Adds newly discovered IPs to the database
    - Marks missing IPs as inactive
    - Resolves hostnames via reverse DNS
    - Logs the scan event
    - Sends alerts; ``scheduled`` scans also report what they changed
    """
    network = session.query(Network).filter(Network.id == network_id).first()
    if not network:
        raise ValueError(f"Network with id {network_id} not found")

    scan_log = ScanLog(
        network_id=network_id,
        scan_type="ping",
        started_at=datetime.now(timezone.utc),
    )
    session.add(scan_log)

    start_time = time.time()
    discovered_hosts: set[str] = set()

    discovered = discover_hosts(network.cidr)
    discovered_hosts = set(discovered)
    with ThreadPoolExecutor(max_workers=20) as executor:
        names = dict(zip(discovered, executor.map(resolve_hostname, discovered)))
    before = alert_service.snapshot(session)
    seen = [{"address": a, "mac": discovered[a], "hostname": names[a]} for a in discovered]
    record_observations(session, seen, "scan")

    # Get existing IPs for this network
    existing_ips = (
        session.query(IPAddress).filter(IPAddress.network_id == network_id).all()
    )
    existing_addresses = {ip.address for ip in existing_ips}

    hosts_added = 0
    hosts_removed = 0
    changes = []

    def changed(record: IPAddress, what: str) -> None:
        changes.append({"ip_id": record.id, "address": record.address, "what": what})

    events = []  # sent once the scan is saved, so a failed scan alerts nobody

    # Add newly discovered hosts
    for host_addr in discovered_hosts:
        if host_addr not in existing_addresses:
            hostname = names[host_addr]
            new_ip = IPAddress(
                address=host_addr,
                network_id=network_id,
                hostname=hostname,
                mac_address=discovered[host_addr],
                assignment_type=_assignment(network, host_addr),
                status=IPStatus.ACTIVE,
                last_seen=datetime.now(timezone.utc),
                source="nmap_scan",
            )
            session.add(new_ip)
            session.flush()

            log_change(
                session,
                entity_type=EntityType.IP_ADDRESS,
                entity_id=new_ip.id,
                action=ActionType.CREATED,
                entity_name=host_addr,
                new_values={"address": host_addr, "hostname": hostname, "source": "scan"},
                comment="Auto-discovered during network scan",
            )
            hosts_added += 1
            changed(new_ip, f"New address: {hostname}" if hostname else "New address")

            events.append(("ip_active", {
                "address": host_addr,
                "hostname": hostname or "",
                "network": network.name,
                "source": "nmap_scan",
            }))
        else:
            ip_entry = next(ip for ip in existing_ips if ip.address == host_addr)
            ip_entry.last_seen = datetime.now(timezone.utc)
            if ip_entry.status == IPStatus.INACTIVE:
                changed(ip_entry, f"Back online: {ip_entry.hostname}" if ip_entry.hostname else "Back online")
            ip_entry.status = IPStatus.ACTIVE
            # Update hostname if it wasn't set
            if not ip_entry.hostname and names[host_addr]:
                ip_entry.hostname = names[host_addr]
                changed(ip_entry, f"Name found: {ip_entry.hostname}")
            # A lease can pass to another device; a MAC on a record you fixed stays
            mac = discovered[host_addr]
            if mac and (not ip_entry.mac_address or follows_network(ip_entry)):
                if ip_entry.mac_address and ip_entry.mac_address != mac:
                    changed(ip_entry, f"MAC changed from {ip_entry.mac_address} to {mac}")
                ip_entry.mac_address = mac

    # Mark IPs not found as inactive — but only if they haven't been seen recently
    # by another source (like UniFi sync). Protect IPs seen within the last hour.
    # Naive, like the times SQLite returns
    recent_threshold = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)

    for ip_entry in existing_ips:
        if ip_entry.address not in discovered_hosts:
            if ip_entry.status == IPStatus.ACTIVE:
                # Don't mark as inactive if recently seen by another source (e.g. UniFi sync)
                if ip_entry.last_seen:
                    # Handle both naive and aware datetimes from DB
                    last_seen = ip_entry.last_seen.replace(tzinfo=None) if ip_entry.last_seen.tzinfo else ip_entry.last_seen
                    if last_seen > recent_threshold:
                        continue
                # Don't mark static IPs as inactive — they're manually configured
                if ip_entry.assignment_type == AssignmentType.STATIC:
                    continue
                ip_entry.status = IPStatus.INACTIVE
                hosts_removed += 1
                changed(ip_entry, "Marked inactive")

                events.append(("ip_inactive", {
                    "address": ip_entry.address,
                    "hostname": ip_entry.hostname or "",
                    "network": network.name,
                }))
    end_time = time.time()
    scan_log.hosts_found = len(discovered_hosts)
    scan_log.hosts_added = hosts_added
    scan_log.hosts_removed = hosts_removed
    changes.sort(key=lambda c: ipaddress.ip_address(c["address"]))
    scan_log.details = json.dumps({"changes": changes})
    scan_log.duration_seconds = round(end_time - start_time, 2)
    scan_log.completed_at = datetime.now(timezone.utc)

    session.commit()

    for event, payload in events:
        try:
            from app.services.webhook_trigger_service import fire_event
            fire_event(event, payload)
        except Exception as e:
            logger.debug("Webhook fire_event %s failed: %s", event, e)

    # Fire webhook triggers, then the notifications that go with them
    new = alert_service.new_devices(before, seen)
    scan_urls: frozenset[str] = frozenset()
    unknown_urls: frozenset[str] = frozenset()
    try:
        from app.services.webhook_trigger_service import delivered_urls, fire_event
        scan_urls = delivered_urls(fire_event("scan_complete", {
            "network": network.name,
            "cidr": network.cidr,
            "hosts_found": scan_log.hosts_found,
            "hosts_added": hosts_added,
            "hosts_removed": hosts_removed,
            "duration_seconds": scan_log.duration_seconds,
        }))

        # unknown_mac: only devices seen for the first time, once a watchlist exists
        if new and session.query(KnownMAC).count():
            results = []
            for device in new[:5]:  # Limit to avoid spamming
                results += fire_event("unknown_mac", {
                    "mac": device["mac"],
                    "address": device["address"],
                    "hostname": device["hostname"] or "",
                    "network": network.name,
                })
            if len(new) <= 5:  # otherwise the notification still has to name the rest
                unknown_urls = delivered_urls(results)
    except Exception as e:
        logger.debug("Webhook fire_event scan_complete failed: %s", e)

    told = alert_service.send_alerts(session, before, new, skip_webhook_urls=unknown_urls)
    if scheduled and changes:
        try:
            notification_service.notify_scan_complete(
                network.name, [f"{c['address']}: {c['what']}" for c in changes],
                skip_webhook_urls=scan_urls, exclude_channels=frozenset(told))
        except Exception as e:
            logger.warning("Scan notification failed: %s", e)

    return scan_log
