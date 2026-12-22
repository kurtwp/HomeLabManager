"""The home page's list of things that need you."""

from datetime import datetime, timedelta

from app.models.changelog import ActionType, Changelog, EntityType
from app.models.device import Device
from app.models.ip_address import AssignmentType, IPAddress, IPStatus
from app.models.network import Network
from app.models.scan_log import ScanLog
from app.models.ssl_certificate import SSLCertificate
from app.models.uptime_monitor import MonitoredHost
from app.services import attention_service as attention
from app.services.domain_service import TrackedDomain
from app.services.drift_service import record_observations
from app.services.mac_watchlist_service import KnownMAC

NOW = datetime(2026, 12, 22, 18, 0)
OLD = datetime(2026, 1, 5)


def lan(s):
    net = Network(name="LAN", cidr="10.0.0.0/24", dhcp_start="10.0.0.100", dhcp_end="10.0.0.200")
    s.add(net)
    s.commit()
    return net


def address(s, net, host, **fields):
    fields.setdefault("status", IPStatus.ACTIVE)
    fields.setdefault("assignment_type", AssignmentType.STATIC)
    fields.setdefault("source", "manual")
    fields.setdefault("last_seen", OLD)
    fields.setdefault("created_at", OLD)
    row = IPAddress(address=f"10.0.0.{host}", network_id=net.id, **fields)
    s.add(row)
    s.commit()
    return row


def checked(s, *seen, when=NOW):
    record_observations(s, [{"address": f"10.0.0.{h}", "mac": m, "hostname": None} for h, m in seen],
                        "nmap", when)
    s.commit()


def items(s, kind=None):
    return [i for i in attention.needs_attention(s, NOW) if kind in (None, i.kind)]


def test_an_empty_app_needs_nothing(db_session):
    assert items(db_session) == []


def test_down_monitor_says_how_long(db_session):
    db_session.add(MonitoredHost(name="nas", ip_address="10.0.0.5", current_status="down",
                                 last_seen_up=NOW - timedelta(minutes=14)))
    db_session.add(MonitoredHost(name="off", ip_address="10.0.0.6", current_status="down", is_enabled=False))
    db_session.commit()
    [item] = items(db_session)
    assert item.title == "nas has not answered for 14 minutes"


def test_down_monitor_with_a_known_mac_can_be_woken(db_session):
    address(db_session, lan(db_session), 5, mac_address="AA:BB:CC:00:00:05")
    db_session.add(MonitoredHost(name="nas", ip_address="10.0.0.5", current_status="down"))
    db_session.commit()
    [item] = items(db_session, "down")
    assert item.wake_mac == "AA:BB:CC:00:00:05"


def test_certificates_and_domains_use_their_dates_not_the_saved_count(db_session):
    db_session.add(SSLCertificate(name="files", host="files.lab", not_after=NOW + timedelta(days=12),
                                  days_remaining=200))
    db_session.add(SSLCertificate(name="fine", host="ok.lab", not_after=NOW + timedelta(days=200)))
    db_session.add(TrackedDomain(domain="old.example", expiry_date=NOW - timedelta(days=2)))
    db_session.commit()
    assert [(i.label, i.title) for i in items(db_session)] == [
        ("Expired", "Domain old.example expired 20 Dec"),
        ("12 days", "Certificate for files.lab expires 3 Jan"),
    ]


def test_warranty_within_a_month(db_session):
    db_session.add(Device(name="ups", warranty_expiry=NOW + timedelta(days=5)))
    db_session.commit()
    assert [i.title for i in items(db_session)] == ["Warranty for ups ends 27 Dec"]


def test_static_address_in_the_dhcp_range(db_session):
    net = lan(db_session)
    address(db_session, net, 120, hostname="printer")
    checked(db_session, (120, None))
    [item] = items(db_session, "pool")
    assert item.title == "printer is static at 10.0.0.120, inside the DHCP range"


def test_many_quiet_addresses_become_one_row(db_session):
    net = lan(db_session)
    for host in range(10, 15):
        address(db_session, net, host)
    checked(db_session, (50, None))
    [item] = items(db_session, "quiet")
    assert item.title == "5 static addresses have not been seen for 30 days"


def test_only_three_of_a_kind_are_listed(db_session):
    net = lan(db_session)
    for host in range(110, 116):
        address(db_session, net, host, last_seen=NOW)
    checked(db_session, *[(h, None) for h in range(110, 116)])
    rows = items(db_session, "pool")
    assert len(rows) == 4
    assert rows[-1].title == "3 more static addresses inside the DHCP range"


def test_unknown_macs_need_a_watchlist(db_session):
    address(db_session, lan(db_session), 30, mac_address="AA:BB:CC:00:00:30", last_seen=NOW)
    assert items(db_session, "unknown") == []
    db_session.add(KnownMAC(mac_address="11:22:33:44:55:66", name="mine"))
    db_session.commit()
    [item] = items(db_session, "unknown")
    assert item.mac == "AA:BB:CC:00:00:30"


def test_says_when_nothing_has_been_checked_lately(db_session):
    net = lan(db_session)
    address(db_session, net, 10)
    checked(db_session, (10, None), when=NOW - timedelta(days=20))
    assert [i.kind for i in items(db_session)] == ["unchecked"]


def test_changes_since_yesterday(db_session):
    net = lan(db_session)
    db_session.add(Changelog(entity_type=EntityType.IP_ADDRESS, entity_id=7, entity_name="10.0.0.7",
                             action=ActionType.CREATED, comment="Auto-discovered during network scan",
                             timestamp=NOW - timedelta(hours=2)))
    db_session.add(Changelog(entity_type=EntityType.DEVICE, entity_id=1, entity_name="old",
                             action=ActionType.UPDATED, timestamp=NOW - timedelta(days=3)))
    db_session.add(ScanLog(network_id=net.id, started_at=NOW - timedelta(hours=1), details=(
        '{"changes": [{"ip_id": 7, "address": "10.0.0.7", "what": "New address"},'
        ' {"ip_id": 9, "address": "10.0.0.9", "what": "Marked inactive"}]}')))
    db_session.commit()
    assert [c.text for c in attention.recent_changes(db_session, NOW)] == [
        "10.0.0.9: marked inactive",
        "New address 10.0.0.7",
    ]


def test_last_check_is_the_newest_scan_or_sync(db_session):
    assert attention.last_check(db_session) is None
    checked(db_session, (1, None), when=NOW - timedelta(minutes=6))
    assert attention.ago(attention.last_check(db_session), NOW) == "6 minutes ago"
