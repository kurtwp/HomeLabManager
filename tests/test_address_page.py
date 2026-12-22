"""Who has had an address, the services on it, and finding a free one."""

from datetime import datetime, timedelta

from app.models.ip_address import AssignmentType, IPAddress, IPStatus
from app.models.network import Network
from app.models.uptime_monitor import MonitoredHost, UptimeEvent
from app.services import address_service as addresses
from app.services import attention_service as attention
from app.services.drift_service import record_observations

NOW = datetime(2026, 12, 22, 18, 0)
OLD = datetime(2026, 1, 5)
A, B = "AA:BB:CC:00:00:0A", "AA:BB:CC:00:00:0B"


def lan(s, **fields):
    fields.setdefault("dhcp_start", "10.0.0.100")
    fields.setdefault("dhcp_end", "10.0.0.200")
    net = Network(name="LAN", cidr="10.0.0.0/24", gateway="10.0.0.1", **fields)
    s.add(net)
    s.commit()
    return net


def record(s, net, host, **fields):
    fields.setdefault("status", IPStatus.ACTIVE)
    fields.setdefault("assignment_type", AssignmentType.STATIC)
    fields.setdefault("last_seen", OLD)
    row = IPAddress(address=f"10.0.0.{host}", network_id=net.id, **fields)
    s.add(row)
    s.commit()
    return row


def see(s, host, mac, days_ago, name=None, source="scan"):
    record_observations(s, [{"address": f"10.0.0.{host}", "mac": mac, "hostname": name}], source,
                        NOW - timedelta(days=days_ago))
    s.commit()


def quiet(address):
    return addresses.Probe(ping=False, ports=[], arp=None, routed=False)


def test_history_lists_who_held_an_address(db_session):
    for day in (12, 11, 10):
        see(db_session, 5, A, day, "old-nas")
    for day in (3, 2, 1, 0):
        see(db_session, 5, B, day, "nas")
    history = addresses.history(db_session, "10.0.0.5", NOW)
    assert [(p.name, p.mac, p.first.day, p.last.day) for p in history.periods] == [
        ("nas", B, 19, 22), ("old-nas", A, 10, 12)]
    assert len(history.days) == 30
    assert [d.state for d in history.days[-5:]] == ["unseen", "seen", "seen", "seen", "seen"]


def test_a_sighting_without_a_mac_does_not_split_a_day(db_session):
    see(db_session, 5, A, 0, "nas", source="unifi")
    see(db_session, 5, None, 0)
    [period] = addresses.history(db_session, "10.0.0.5", NOW).periods
    assert period.mac == A


def test_days_a_monitor_was_down_are_marked(db_session):
    see(db_session, 5, A, 2)
    host = MonitoredHost(name="nas", ip_address="10.0.0.5")
    db_session.add(host)
    db_session.commit()
    db_session.add(UptimeEvent(host_id=host.id, event_type="down", timestamp=NOW - timedelta(days=2)))
    db_session.commit()
    assert addresses.history(db_session, "10.0.0.5", NOW).days[-3].state == "down"


def test_free_address_skips_everything_already_spoken_for(db_session):
    net = lan(db_session)
    record(db_session, net, 2)
    see(db_session, 3, A, 5)                        # used lately
    db_session.add(MonitoredHost(name="x", ip_address="10.0.0.4"))
    db_session.commit()
    offer = addresses.find_free(db_session, net.id, probe=quiet, now=NOW)
    assert offer.address == "10.0.0.5"
    assert all(check.state == "passed" for check in offer.checks)


def test_free_address_does_not_rest_on_ping(db_session):
    net = lan(db_session)
    answers = {
        "10.0.0.2": addresses.Probe(ping=False, ports=[], arp=A, routed=False),    # ignores ping
        "10.0.0.3": addresses.Probe(ping=False, ports=[443], arp=None, routed=True),
    }
    offer = addresses.find_free(db_session, net.id, probe=lambda a: answers.get(a, quiet(a)), now=NOW)
    assert offer.address == "10.0.0.4"
    assert offer.in_use == ["10.0.0.2", "10.0.0.3"]


def test_free_address_stays_out_of_the_dhcp_range(db_session):
    net = lan(db_session, dhcp_start="10.0.0.2", dhcp_end="10.0.0.50")
    assert addresses.find_free(db_session, net.id, probe=quiet, now=NOW).address == "10.0.0.51"


def test_free_address_says_what_it_could_not_check(db_session):
    net = lan(db_session, dhcp_start=None, dhcp_end=None)
    offer = addresses.find_free(
        db_session, net.id, now=NOW,
        probe=lambda a: addresses.Probe(ping=False, ports=[], arp=None, routed=True))
    unchecked = " ".join(c.text for c in offer.checks if c.state == "unchecked")
    assert "DHCP range" in unchecked and "ARP" in unchecked and "30 days" in unchecked


def test_another_one_skips_what_was_offered(db_session):
    net = lan(db_session)
    offer = addresses.find_free(db_session, net.id, skip={"10.0.0.2"}, probe=quiet, now=NOW)
    assert offer.address == "10.0.0.3"


def test_reserving_records_it_without_claiming_it_was_seen(db_session):
    net = lan(db_session)
    row = addresses.reserve(db_session, net.id, "10.0.0.9", "printer")
    assert (row.hostname, row.assignment_type, row.last_seen) == ("printer", AssignmentType.RESERVED, None)
    assert addresses.find_free(db_session, net.id, probe=quiet, now=NOW).address == "10.0.0.2"


def test_services_are_found_and_named(db_session):
    addresses.save_services(db_session, "10.0.0.5", [22, 8200], NOW)
    addresses.rename_service(db_session, "10.0.0.5", 8200, "Backups")
    addresses.save_services(db_session, "10.0.0.5", [22], NOW)
    assert [(s.name, s.port, s.state) for s in addresses.services(db_session, "10.0.0.5")] == [
        ("SSH", 22, "open"), ("Backups", 8200, "closed")]


def test_a_port_monitor_gives_a_service_its_name_and_state(db_session):
    db_session.add(MonitoredHost(name="Photos", ip_address="10.0.0.5", monitor_type="port", port=2283,
                                 current_status="down"))
    db_session.commit()
    [service] = addresses.services(db_session, "10.0.0.5")
    assert (service.name, service.port, service.state) == ("Photos", 2283, "down")


def test_one_machine_with_two_addresses_can_be_accepted(db_session):
    net = lan(db_session)
    record(db_session, net, 2, mac_address=A, last_seen=NOW)
    record(db_session, net, 14, mac_address=A, last_seen=NOW)
    see(db_session, 2, A, 0)
    [item] = [i for i in attention.needs_attention(db_session, NOW) if i.kind == "conflict"]
    attention.accept_shared_mac(db_session, item.shared)
    assert [i for i in attention.needs_attention(db_session, NOW) if i.kind == "conflict"] == []
