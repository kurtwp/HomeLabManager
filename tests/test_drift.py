"""Records vs. network: what was written down compared with what checks find."""

from datetime import datetime, timedelta

import pytest

from app.models.changelog import Changelog
from app.models.ip_address import AssignmentType, IPAddress, IPStatus
from app.models.network import Network
from app.models.note import Note
from app.services import drift_service as drift
from app.services import scanner, unifi_service

NOW = datetime(2030, 3, 15, 12, 0)
MAC_A = "AA:BB:CC:00:00:01"
MAC_B = "AA:BB:CC:00:00:02"


@pytest.fixture
def lan(db_session):
    net = Network(name="LAN", cidr="10.0.0.0/24", dhcp_start="10.0.0.100", dhcp_end="10.0.0.199")
    db_session.add(net)
    db_session.commit()
    return net


def record(session, net, host, **kwargs):
    values = dict(assignment_type=AssignmentType.STATIC, status=IPStatus.ACTIVE,
                  last_seen=NOW, created_at=NOW - timedelta(days=90))
    values.update(kwargs)
    ip = IPAddress(address=f"10.0.0.{host}", network_id=net.id, **values)
    session.add(ip)
    session.commit()
    return ip


def seen(session, host, mac=None, hostname=None, when=NOW, source="scan"):
    drift.record_observations(
        session, [{"address": f"10.0.0.{host}", "mac": mac, "hostname": hostname}], source, when)
    session.commit()


def kinds(session):
    return [(f.kind, f.address) for f in drift.find_drift(session, NOW)["findings"]]


def only(session, kind):
    return next(f for f in drift.find_drift(session, NOW)["findings"] if f.kind == kind)


# --- comparing ---

def test_matching_record_has_no_findings(db_session, lan):
    record(db_session, lan, 10, mac_address=MAC_A, hostname="nas")
    seen(db_session, 10, mac="aa-bb-cc-00-00-01", hostname="NAS.home.lan")
    report = drift.find_drift(db_session, NOW)
    assert report["findings"] == []
    assert (report["checked"], report["matched"]) == (1, 1)


def test_different_mac_at_a_recorded_address(db_session, lan):
    record(db_session, lan, 10, mac_address=MAC_A)
    seen(db_session, 10, mac=MAC_B)
    assert kinds(db_session) == [("mac", "10.0.0.10")]


def test_device_that_moved_is_reported_once(db_session, lan):
    record(db_session, lan, 10, mac_address=MAC_A)
    seen(db_session, 10, mac=MAC_A, when=NOW - timedelta(days=2))
    seen(db_session, 20, mac=MAC_A)
    finding = only(db_session, "moved")
    assert (finding.address, finding.value) == ("10.0.0.10", "10.0.0.20")
    assert kinds(db_session) == [("moved", "10.0.0.10")]


def test_device_with_two_addresses_has_not_moved(db_session, lan):
    record(db_session, lan, 10, mac_address=MAC_A)
    seen(db_session, 10, mac=MAC_A)
    seen(db_session, 20, mac=MAC_A)
    assert kinds(db_session) == []


def test_name_differs_only_when_no_recent_source_agrees(db_session, lan):
    record(db_session, lan, 10, hostname="nas")
    seen(db_session, 10, hostname="storage-box.home.lan")
    assert kinds(db_session) == [("name", "10.0.0.10")]
    seen(db_session, 10, hostname="nas", source="unifi")
    assert kinds(db_session) == []


def test_old_observations_are_not_compared(db_session, lan):
    record(db_session, lan, 10, mac_address=MAC_A)
    seen(db_session, 10, mac=MAC_B, when=NOW - timedelta(days=8))
    assert kinds(db_session) == []


def test_static_address_not_seen_for_thirty_days(db_session, lan):
    record(db_session, lan, 10, last_seen=NOW - timedelta(days=31))
    record(db_session, lan, 11, last_seen=NOW - timedelta(days=29))
    record(db_session, lan, 12, last_seen=NOW - timedelta(days=60),
           assignment_type=AssignmentType.RESERVED)
    seen(db_session, 50)
    assert kinds(db_session) == [("quiet", "10.0.0.10")]


def test_nothing_is_quiet_when_the_network_has_not_been_checked(db_session, lan):
    record(db_session, lan, 10, last_seen=NOW - timedelta(days=31))
    assert kinds(db_session) == []


def test_own_static_address_inside_dhcp_range(db_session, lan):
    record(db_session, lan, 120)
    record(db_session, lan, 121, source="unifi_client")  # a router reservation is safe
    assert kinds(db_session) == [("pool", "10.0.0.120")]


def test_new_arrivals_are_listed_but_the_first_import_is_not(db_session, lan):
    seen(db_session, 1, when=NOW - timedelta(days=20))
    record(db_session, lan, 10, source="nmap_scan", created_at=NOW - timedelta(days=20),
           assignment_type=AssignmentType.DHCP)
    record(db_session, lan, 11, source="nmap_scan", created_at=NOW - timedelta(days=1),
           assignment_type=AssignmentType.DHCP)
    record(db_session, lan, 12, created_at=NOW - timedelta(days=1))  # typed in by hand
    assert kinds(db_session) == [("new", "10.0.0.11")]


# --- fixing and ignoring ---

def test_fixes_update_the_record_and_write_history(db_session, lan):
    ip = record(db_session, lan, 10, mac_address=MAC_A, hostname="nas")
    seen(db_session, 10, mac=MAC_B)
    drift.apply_fix(db_session, only(db_session, "mac"), NOW)
    assert ip.mac_address == MAC_B
    seen(db_session, 10, mac=MAC_B, hostname="storage-box")
    drift.apply_fix(db_session, only(db_session, "name"), NOW)
    assert ip.hostname == "storage-box"
    assert db_session.query(Changelog).count() == 2


def test_follow_replaces_the_automatic_record_at_the_new_address(db_session, lan):
    ip = record(db_session, lan, 10, mac_address=MAC_A, hostname="nas")
    record(db_session, lan, 20, mac_address=MAC_A, source="nmap_scan",
           assignment_type=AssignmentType.DHCP)
    seen(db_session, 20, mac=MAC_A)
    drift.apply_fix(db_session, only(db_session, "moved"), NOW)
    assert [(r.id, r.address) for r in db_session.query(IPAddress)] == [(ip.id, "10.0.0.20")]


def test_follow_refuses_to_delete_a_record_with_notes(db_session, lan):
    record(db_session, lan, 10, mac_address=MAC_A)
    other = record(db_session, lan, 20, source="nmap_scan")
    db_session.add(Note(title="keep me", entity_type="ip", entity_id=other.id))
    db_session.commit()
    seen(db_session, 20, mac=MAC_A)
    with pytest.raises(drift.FixError):
        drift.apply_fix(db_session, only(db_session, "moved"), NOW)
    assert db_session.query(IPAddress).count() == 2


def test_quiet_address_can_be_marked_inactive(db_session, lan):
    ip = record(db_session, lan, 10, last_seen=NOW - timedelta(days=31))
    seen(db_session, 50)
    drift.apply_fix(db_session, only(db_session, "quiet"), NOW)
    assert ip.status == IPStatus.INACTIVE
    assert kinds(db_session) == []


def test_a_fix_that_no_longer_applies_is_refused(db_session, lan):
    record(db_session, lan, 10, mac_address=MAC_A)
    seen(db_session, 10, mac=MAC_B)
    finding = only(db_session, "mac")
    seen(db_session, 10, mac=MAC_A)
    with pytest.raises(drift.FixError):
        drift.apply_fix(db_session, finding, NOW)


def test_ignore_lasts_until_the_difference_changes(db_session, lan):
    record(db_session, lan, 10, mac_address=MAC_A)
    seen(db_session, 10, mac=MAC_B)
    drift.ignore(db_session, only(db_session, "mac"))
    assert kinds(db_session) == []
    seen(db_session, 10, mac="AA:BB:CC:00:00:03")
    assert kinds(db_session) == [("mac", "10.0.0.10")]


# --- what the checks record ---

def test_neighbor_table_parsing():
    output = ("10.0.0.5 dev eth0 lladdr aa:bb:cc:00:00:01 REACHABLE\n"
              "10.0.0.6 dev eth0  FAILED\n"
              "fe80::1 dev eth0 lladdr aa:bb:cc:00:00:09 STALE\n")
    assert scanner.parse_neighbors(output) == {"10.0.0.5": MAC_A}


def test_scan_records_macs_but_keeps_the_mac_on_a_static_record(db_session, lan, monkeypatch):
    static = record(db_session, lan, 10, mac_address=MAC_A)
    lease = record(db_session, lan, 150, mac_address=MAC_A, source="nmap_scan",
                   assignment_type=AssignmentType.DHCP)
    monkeypatch.setattr(scanner, "discover_hosts",
                        lambda cidr: {"10.0.0.10": MAC_B, "10.0.0.150": MAC_B, "10.0.0.30": MAC_A})
    monkeypatch.setattr(scanner, "resolve_hostname", lambda address: None)
    scanner.scan_network(db_session, lan.id)
    by_address = {r.address: r.mac_address for r in db_session.query(IPAddress)}
    assert by_address == {"10.0.0.10": MAC_A, "10.0.0.150": MAC_B, "10.0.0.30": MAC_A}
    assert static.id != lease.id
    observed = {(o.address, o.mac_address) for o in db_session.query(drift.Observation)}
    assert observed == {("10.0.0.10", MAC_B), ("10.0.0.150", MAC_B), ("10.0.0.30", MAC_A)}


def test_unifi_sync_does_not_overwrite_what_you_wrote(db_session, lan, monkeypatch):
    mine = record(db_session, lan, 10, mac_address=MAC_A, hostname="nas")
    theirs = record(db_session, lan, 150, mac_address=MAC_A, hostname="old", source="unifi_client",
                    assignment_type=AssignmentType.DHCP)
    clients = [{"ipAddress": f"10.0.0.{h}", "macAddress": MAC_B, "name": "new"} for h in (10, 150)]
    monkeypatch.setattr(unifi_service, "fetch_clients_from_unifi", lambda: clients)
    monkeypatch.setattr(unifi_service, "fetch_networks_from_unifi", lambda: [])
    unifi_service.sync_clients(db_session)
    assert (mine.mac_address, mine.hostname, mine.assignment_type) == (MAC_A, "nas", AssignmentType.STATIC)
    assert (theirs.mac_address, theirs.hostname) == (MAC_B, "new")
    assert db_session.query(drift.Observation).filter_by(source="unifi").count() == 2


def test_scan_copes_with_a_known_address_that_does_not_answer(db_session, lan, monkeypatch):
    silent = record(db_session, lan, 150, assignment_type=AssignmentType.DHCP, source="nmap_scan",
                    last_seen=datetime(2020, 1, 1))
    monkeypatch.setattr(scanner, "discover_hosts", lambda cidr: {})
    result = scanner.scan_network(db_session, lan.id)
    assert (result.hosts_removed, silent.status) == (1, IPStatus.INACTIVE)


def test_scan_of_existing_records_like_a_long_unscanned_network(db_session, lan, monkeypatch):
    old = datetime(2020, 7, 25, 9, 0)
    silent_lease = record(db_session, lan, 150, assignment_type=AssignmentType.DHCP, last_seen=old,
                          source="unifi_client")
    never_seen = record(db_session, lan, 151, assignment_type=AssignmentType.DHCP, last_seen=None)
    silent_static = record(db_session, lan, 10, last_seen=old)
    back = record(db_session, lan, 152, status=IPStatus.INACTIVE, last_seen=old)
    monkeypatch.setattr(scanner, "discover_hosts", lambda cidr: {"10.0.0.152": None})
    monkeypatch.setattr(scanner, "resolve_hostname", lambda address: None)
    result = scanner.scan_network(db_session, lan.id)
    db_session.expire_all()
    assert (result.hosts_found, result.hosts_removed) == (1, 2)
    assert [r.status for r in (silent_lease, never_seen, silent_static, back)] == [
        IPStatus.INACTIVE, IPStatus.INACTIVE, IPStatus.ACTIVE, IPStatus.ACTIVE]


@pytest.fixture
def alerts(monkeypatch):
    sent = []
    monkeypatch.setattr("app.services.webhook_trigger_service.fire_event",
                        lambda event, payload: sent.append(event))
    monkeypatch.setattr(scanner, "discover_hosts", lambda cidr: {"10.0.0.30": None})
    monkeypatch.setattr(scanner, "resolve_hostname", lambda address: None)
    return sent


def test_no_alerts_for_a_scan_that_was_not_saved(db_session, lan, alerts, monkeypatch):
    record(db_session, lan, 150, assignment_type=AssignmentType.DHCP, last_seen=datetime(2020, 1, 1))

    def fail():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(db_session, "commit", fail)
    with pytest.raises(RuntimeError):
        scanner.scan_network(db_session, lan.id)
    assert alerts == []


def test_alerts_follow_a_saved_scan(db_session, lan, alerts):
    record(db_session, lan, 150, assignment_type=AssignmentType.DHCP, last_seen=datetime(2020, 1, 1))
    scanner.scan_network(db_session, lan.id)
    assert alerts == ["ip_active", "ip_inactive", "scan_complete"]


def test_scan_saves_what_it_changed(db_session, lan, monkeypatch):
    record(db_session, lan, 150, assignment_type=AssignmentType.DHCP, last_seen=datetime(2020, 1, 1))
    record(db_session, lan, 151, status=IPStatus.INACTIVE, hostname="printer")
    record(db_session, lan, 152, mac_address=MAC_A, source="nmap_scan",
           assignment_type=AssignmentType.DHCP, hostname="tv")
    monkeypatch.setattr(scanner, "discover_hosts",
                        lambda cidr: {"10.0.0.30": None, "10.0.0.151": None, "10.0.0.152": MAC_B})
    monkeypatch.setattr(scanner, "resolve_hostname",
                        lambda address: "new-box" if address == "10.0.0.30" else None)
    result = scanner.scan_network(db_session, lan.id)
    changes = {c["address"]: c["what"] for c in scanner.scan_changes(result)}
    assert changes == {
        "10.0.0.30": "New address: new-box",
        "10.0.0.150": "Marked inactive",
        "10.0.0.151": "Back online: printer",
        "10.0.0.152": f"MAC changed from {MAC_A} to {MAC_B}",
    }
    assert all(c["ip_id"] for c in scanner.scan_changes(result))
