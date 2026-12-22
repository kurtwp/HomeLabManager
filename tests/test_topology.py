"""The network map, built from what UniFi's controller reports."""

from app.models.address_history import AddressService
from app.models.uptime_monitor import MonitoredHost
from app.services import topology_service as topology

GW, SW, AP, NAS, PHONE, LOST = (f"AA:00:00:00:00:{n:02d}" for n in range(1, 7))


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
    assert [(s.name, s.where, s.down) for s in impact.services] == [
        ("Photos", "nas", True), ("Files", "nas", False)]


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
