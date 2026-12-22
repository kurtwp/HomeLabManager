"""The network map, built from what UniFi's controller reports."""

import pytest

from app.models.address_history import AddressService
from app.models.device import Device
from app.models.ip_address import IPAddress, IPStatus
from app.models.network import Network
from app.models.uptime_monitor import MonitoredHost
from app.services import topology_service as topology
from app.services.drift_service import record_observations

GW, SW, AP, NAS, PHONE, LOST = (f"AA:00:00:00:00:{n:02d}" for n in range(1, 7))


@pytest.fixture(autouse=True)
def no_local_addresses(monkeypatch):
    monkeypatch.setattr(topology, "local_addresses", lambda: set())


def dev(mac, name, kind, parent=None, port=None, state=1, uplink_type="wire", **extra):
    uplink = {"uplink_mac": parent.lower(), "uplink_remote_port": port, "type": uplink_type} if parent else {}
    return {"mac": mac.lower(), "name": name, "type": kind, "state": state, "uplink": uplink, **extra}


DEVICES = [
    dev(GW, "gateway", "udm", ip="203.0.113.7", lan_ip="10.0.0.1"),
    dev(SW, "rack", "usw", GW, 1, ip="10.0.0.2", port_table=[{}] * 24),
    dev(AP, "hall", "uap", SW, 3, ip="10.0.0.3"),
]
CLIENTS = [
    {"mac": NAS.lower(), "name": "nas", "ip": "10.0.0.20", "is_wired": True, "sw_mac": SW.lower(), "sw_port": 7},
    {"mac": PHONE.lower(), "hostname": "phone", "ip": "10.0.0.30", "is_wired": False, "ap_mac": AP.lower()},
    {"mac": LOST.lower(), "ip": "10.0.0.40", "is_wired": True},
]


def stored(session, devices=DEVICES, clients=CLIENTS):
    topology.save(session, devices, clients)
    return topology.load(session)


def test_each_device_hangs_from_what_it_is_plugged_into(db_session):
    net = stored(db_session)
    assert {n.name: (n.parent_mac, n.port, n.link) for n in net.nodes.values() if n.parent_mac} == {
        "rack": (GW, 1, "wired"), "hall": (SW, 3, "wired"),
        "nas": (SW, 7, "wired"), "phone": (AP, None, "wireless")}
    assert [n.name for n in net.roots] == ["gateway"]
    assert net.nodes[SW].port_count == 24


def test_what_unifi_does_not_report_is_listed_not_guessed(db_session):
    net = stored(db_session)
    assert [n.ip for n in net.unplaced] == ["10.0.0.40"]


def test_the_gateways_public_address_is_not_kept(db_session):
    assert stored(db_session).nodes[GW].ip == "10.0.0.1"


def test_a_failed_switch_takes_everything_below_it(db_session):
    db_session.add(AddressService(address="10.0.0.20", port=445, name="Files", is_open=True,
                                  checked_at=topology.utcnow()))
    db_session.add(MonitoredHost(name="Photos", ip_address="10.0.0.20", monitor_type="port", port=2283,
                                 current_status="down"))
    db_session.commit()
    net = stored(db_session)
    impact = topology.impact(db_session, net, SW)
    assert sorted(n.name for n in impact.devices) == ["hall"]
    assert sorted(n.name for n in impact.clients) == ["nas", "phone"]
    assert [(s.label, s.where, s.down) for s in impact.services] == [
        ("Photos (port 2283)", "nas", True), ("Files (port 445)", "nas", False)]


def test_an_offline_switch_keeps_its_last_known_place(db_session):
    stored(db_session)
    offline = [DEVICES[0], dev(SW, "rack", "usw", state=0), DEVICES[2]]
    node = stored(db_session, offline, [])
    assert (node.nodes[SW].parent_mac, node.nodes[SW].online) == (GW, False)


def test_a_loop_in_the_data_does_not_hang(db_session):
    loop = [dev(SW, "a", "usw", AP, 1), dev(AP, "b", "usw", SW, 1)]
    net = stored(db_session, loop, [])
    assert len(net.roots) == 1
    assert len(topology.impact(db_session, net, net.roots[0].mac).devices) == 1


def test_an_empty_answer_keeps_the_last_map(db_session):
    stored(db_session)
    assert len(stored(db_session, [], []).nodes) == 6


def watch(session, name, address, port=None, status="up"):
    session.add(MonitoredHost(name=name, ip_address=address, port=port, current_status=status,
                              monitor_type="port" if port else "ping"))
    session.commit()


def found(session, address, port, name=None):
    session.add(AddressService(address=address, port=port, name=name, is_open=True,
                               checked_at=topology.utcnow()))
    session.commit()


def services(session, mac=SW):
    return [(s.label, s.where) for s in topology.impact(session, stored(session), mac).services]


def test_each_service_is_listed_once_with_its_ports(db_session):
    watch(db_session, "Shop app", "10.0.0.20")
    watch(db_session, "Shop app", "10.0.0.20", 80)
    watch(db_session, "shop app", "10.0.0.20", 443)
    watch(db_session, "nas", "10.0.0.20")            # watching the machine itself
    assert services(db_session) == [("Shop app (ports 80, 443)", "nas")]


def test_unnamed_ports_stay_separate(db_session):
    found(db_session, "10.0.0.20", 8000)
    found(db_session, "10.0.0.20", 8080)
    assert [label for label, _ in services(db_session)] == ["Web app (port 8000)", "Web app (port 8080)"]


def address(session, ip, **fields):
    if not session.query(Network).first():
        session.add(Network(id=1, name="LAN", cidr="10.0.0.0/24"))
    session.add(IPAddress(address=ip, network_id=1, **fields))
    session.commit()


def second_address_services(session):
    watch(session, "Shop app", "10.0.0.21", 80)
    result = topology.impact(session, stored(session), SW)
    return [(s.where, s.label) for s in result.services], result.also


COUNTED = ([("nas", "Shop app (port 80)")], [("10.0.0.21", "nas")])


def test_a_second_address_is_known_by_its_mac(db_session):
    address(db_session, "10.0.0.21", mac_address=NAS)
    assert second_address_services(db_session) == COUNTED


def test_a_second_address_is_known_by_what_a_scan_saw(db_session):
    record_observations(db_session, [{"address": "10.0.0.21", "mac": NAS, "hostname": None}], "scan")
    assert second_address_services(db_session) == COUNTED


def test_a_second_address_is_known_by_its_device(db_session):
    db_session.add(Device(id=1, name="nas"))
    address(db_session, "10.0.0.20", device_id=1)
    address(db_session, "10.0.0.21", device_id=1)
    assert second_address_services(db_session) == COUNTED


def test_the_apps_own_server_knows_its_addresses(db_session, monkeypatch):
    monkeypatch.setattr(topology, "local_addresses", lambda: {"10.0.0.20", "10.0.0.21"})
    assert second_address_services(db_session) == COUNTED


def test_an_unrelated_address_is_not_guessed(db_session, monkeypatch):
    monkeypatch.setattr(topology, "local_addresses", lambda: {"10.0.0.99"})
    address(db_session, "10.0.0.21", hostname="nas")
    assert second_address_services(db_session) == ([], [])


def test_a_newer_scan_overrules_an_old_record(db_session):
    address(db_session, "10.0.0.21", mac_address=NAS)
    record_observations(db_session, [{"address": "10.0.0.21", "mac": LOST, "hostname": None}], "scan")
    assert second_address_services(db_session)[1] == []


def test_local_addresses_are_read_from_ip(monkeypatch):
    monkeypatch.undo()
    output = ("2: eth0    inet 10.0.0.1/24 brd 10.0.0.255 scope global eth0\n"
              "2: eth0    inet 10.0.0.14/24 scope global secondary eth0\n")
    monkeypatch.setattr(topology.subprocess, "run",
                        lambda *a, **k: type("Done", (), {"stdout": output})())
    assert topology.local_addresses() == {"10.0.0.1", "10.0.0.14"}


def test_an_address_the_machine_has_left_is_not_counted(db_session):
    address(db_session, "10.0.0.21", mac_address=NAS, status=IPStatus.INACTIVE)
    assert second_address_services(db_session) == ([], [])


def test_second_addresses_with_nothing_on_them_are_not_listed(db_session):
    address(db_session, "10.0.0.21", mac_address=NAS)
    assert topology.impact(db_session, stored(db_session), SW).also == []
