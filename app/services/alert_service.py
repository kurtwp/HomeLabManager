"""Alerts that come out of a scan or a UniFi sync: new devices and full networks.

Both compare with what was known before the check, so nothing that already
existed is reported, and a condition that has not changed is not reported again.
"""

import logging
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.ip_address import IPAddress
from app.models.network import Network
from app.models.observation import Observation
from app.models.address_history import AddressSighting
from app.services import notification_service as notifications
from app.services.drift_service import normalize_mac
from app.services.mac_watchlist_service import KnownMAC

logger = logging.getLogger(__name__)

CAPACITY = 80  # percent of a network's addresses with a record


@dataclass(frozen=True)
class Snapshot:
    macs: frozenset[str]
    used: dict[int, int]  # network id -> recorded addresses


def _used(session: Session) -> dict[int, int]:
    return dict(session.query(IPAddress.network_id, func.count(IPAddress.id)).group_by(IPAddress.network_id))


def snapshot(session: Session) -> Snapshot:
    """What is known now. Take it before a check writes anything."""
    macs = set()
    for column in (Observation.mac_address, AddressSighting.mac_address, IPAddress.mac_address,
                   Device.mac_address, KnownMAC.mac_address):
        macs |= {normalize_mac(value) for (value,) in session.query(column).distinct()}
    macs.discard(None)
    return Snapshot(frozenset(macs), _used(session))


def new_devices(before: Snapshot, seen: list[dict]) -> list[dict]:
    """Entries of ``seen`` whose MAC address was not known before, one per MAC.

    With no MAC known at all there is nothing to compare with, so nothing is new.
    """
    if not before.macs:
        return []
    found = {}
    for item in seen:
        mac = normalize_mac(item.get("mac"))
        if mac and mac not in before.macs:
            found.setdefault(mac, {**item, "mac": mac})
    return list(found.values())


def send_alerts(session: Session, before: Snapshot, new: list[dict],
                skip_webhook_urls: frozenset[str] = frozenset()) -> set[str]:
    """Send the new device and capacity alerts. Call after the check is saved.

    Returns the channels that were told about new devices.
    """
    told: set[str] = set()
    try:
        if new:
            results = notifications.notify_new_devices(new, skip_webhook_urls=skip_webhook_urls)
            told = {result["channel"] for result in results}
        used = _used(session)
        for network in session.query(Network).all():
            try:
                total = notifications.host_count(network.cidr)
            except ValueError:
                continue
            was, now = before.used.get(network.id, 0), used.get(network.id, 0)
            if total > 0 and was * 100 < CAPACITY * total <= now * 100:
                notifications.notify_capacity_warning(network.name, now, total)
    except Exception as error:  # an alert must never fail the check
        logger.warning("Sending alerts failed: %s", error)
    return told
