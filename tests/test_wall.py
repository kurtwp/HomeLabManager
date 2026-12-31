"""The monitoring wall: what it reads, and what the three views show."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from nicegui import ui
from nicegui.elements.query import QueryElement as Query

from app.models.ip_address import IPAddress, IPStatus
from app.models.network import Network
from app.models.ssl_certificate import SSLCertificate
from app.models.uptime_monitor import MonitoredHost, PingResult, UptimeEvent
from app.pages import wall
from app.services import wall_service as service
from tests.test_isp_health import payload, reading
from tests.test_slow_pages import visit

NOW = datetime(2026, 12, 31, 13, 10)
AWARE = NOW.replace(tzinfo=timezone.utc)


def ago(**span):
    return NOW - timedelta(**span)


def add_monitor(session, name, status="up", **values):
    host = MonitoredHost(name=name, ip_address=values.pop("ip_address", "10.0.0.9"), current_status=status, **values)
    session.add(host)
    session.commit()
    return host


def add_network(session, name="LAN", cidr="10.0.0.0/24", hosts=0, **values):
    network = Network(name=name, cidr=cidr)
    session.add(network)
    session.commit()
    prefix = cidr.rsplit(".", 1)[0]
    session.add_all(IPAddress(address=f"{prefix}.{i + 1}", network_id=network.id, **values) for i in range(hosts))
    session.commit()
    return network


# --- From the database ---

def test_an_empty_install_has_nothing_to_show_and_does_not_fail(db_session):
    data = service.read_local(db_session, NOW)
    assert (data.total, data.networks, data.pings, data.expiring) == (0, [], [], [])
    for draw in wall.DRAW.values():
        page = draw(data, service.Remote())
        assert "Nothing needs you" in page
        assert "monitors up" not in page and "Internet" not in page
    assert "Add the first one" in wall.mix(data, service.Remote())


def test_paused_monitors_are_not_counted(db_session):
    add_monitor(db_session, "a")
    add_monitor(db_session, "b", "down")
    add_monitor(db_session, "c", "unknown")
    add_monitor(db_session, "paused", "down", is_enabled=False)
    data = service.read_local(db_session, NOW)
    assert (data.total, data.up, data.down) == (3, 1, ["b"])


def test_ping_bars_are_half_hours_with_gaps_and_end_now(db_session):
    host = add_monitor(db_session, "a")
    db_session.add_all([
        PingResult(host_id=host.id, is_up=True, latency_ms=4, timestamp=ago(minutes=1)),
        PingResult(host_id=host.id, is_up=True, latency_ms=8, timestamp=ago(minutes=2)),
        PingResult(host_id=host.id, is_up=False, latency_ms=None, timestamp=ago(minutes=45)),
        PingResult(host_id=host.id, is_up=True, latency_ms=30, timestamp=ago(hours=2)),
        PingResult(host_id=host.id, is_up=True, latency_ms=99, timestamp=ago(hours=30)),
    ])
    db_session.commit()
    pings = service.read_local(db_session, NOW).pings
    assert len(pings) == 48
    assert (pings[-1], pings[-2], pings[-5]) == (6, None, 30)
    assert 99 not in pings


def test_outages_that_began_earlier_or_are_not_over_are_drawn_to_the_edge(db_session):
    came_back, still_down, both, long_down = (
        add_monitor(db_session, "came back"), add_monitor(db_session, "still down", "down"),
        add_monitor(db_session, "both"), add_monitor(db_session, "down for days", "down"))
    db_session.add_all([
        UptimeEvent(host_id=came_back.id, event_type="recovered", timestamp=ago(hours=12)),
        UptimeEvent(host_id=still_down.id, event_type="down", timestamp=ago(hours=6)),
        UptimeEvent(host_id=both.id, event_type="down", timestamp=ago(hours=18)),
        UptimeEvent(host_id=both.id, event_type="recovered", timestamp=ago(hours=12)),
        UptimeEvent(host_id=long_down.id, event_type="down", timestamp=ago(days=3)),
    ])
    db_session.commit()
    marks = {m.text: (m.start, m.end) for m in service.read_local(db_session, NOW).outages}
    assert marks == {"came back": (0, .5), "still down": (.75, 1), "both": (.25, .5), "down for days": (0, 1)}


def test_a_down_monitor_marks_its_address_but_a_closed_port_does_not(db_session):
    add_network(db_session, hosts=3)
    db_session.query(IPAddress).filter_by(address="10.0.0.3").update({"status": IPStatus.INACTIVE})
    add_monitor(db_session, "nas", "down", ip_address="10.0.0.1")
    add_monitor(db_session, "web", "down", ip_address="10.0.0.2", monitor_type="port", port=80)
    [net] = service.read_local(db_session, NOW).networks
    assert [(h.state, h.name) for h in net.hosts] == [("down", "nas"), ("up", ""), ("quiet", "")]


def test_what_expires_first_is_first_and_unknown_dates_are_left_out(db_session):
    db_session.add_all([
        SSLCertificate(name="late", host="late.lab", not_after=NOW + timedelta(days=80)),
        SSLCertificate(name="gone", host="gone.lab", not_after=ago(days=2)),
        SSLCertificate(name="unknown", host="unknown.lab"),
    ])
    db_session.commit()
    data = service.read_local(db_session, NOW)
    assert [(e.name, e.days) for e in data.expiring] == [("gone.lab", -2), ("late.lab", 80)]
    assert "Expired" in wall._expiring(data, 4)


# --- From UniFi ---

def test_connections_are_named_after_their_console_when_there_are_two():
    answer = payload(reading(10, now=AWARE), reading(5, now=AWARE, packetLoss=1))
    [line] = service.read_lines(answer, {"host-1": "Home"}, AWARE)
    assert (line.name, line.lossy, line.uptime, line.down, line.stale) == ("Google Fiber", 1, 100, False, None)
    answer["data"] += payload(reading(5, now=AWARE, downtime=300), host="host-2")["data"]
    first, second = service.read_lines(answer, {"host-1": "Home", "host-2": "Cabin"}, AWARE)
    assert (first.name, second.name, second.down) == ("Google Fiber at Home", "Google Fiber at Cabin", True)


def test_a_connection_that_went_quiet_says_since_when():
    [line] = service.read_lines(payload(reading(90, now=AWARE)), {}, AWARE)
    assert line.stale == AWARE - timedelta(minutes=90)
    assert "No readings since" in wall._state(line)


def test_the_gateway_is_found_among_the_devices():
    devices = [{"type": "usw", "system-stats": {"cpu": "90"}},
               {"type": "udm", "name": "Router", "uptime": 90000, "system-stats": {"cpu": " 6.9", "mem": "64.7"},
                "temperatures": [{"value": 43.0}, {"value": 71}]}]
    gateway = service.read_gateway(devices)
    assert (gateway.name, gateway.cpu, gateway.memory, gateway.temperature, gateway.days) == ("Router", 6.9, 64.7, 71, 1)
    assert service.read_gateway([]) is None
    assert service.read_gateway([{"type": "udm"}]).cpu is None


def test_one_request_serves_everyone_and_a_failure_keeps_the_last_answer():
    answers = [({"a": 1}, ""), ({}, "slow down"), RuntimeError("off")]

    def fetch():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    cache = service.Cache(fetch, 300, {})
    assert cache.get() == cache.get() == {"a": 1}
    assert len(answers) == 2
    cache.tried -= 301
    assert (cache.get(), cache.error) == ({"a": 1}, "slow down")
    cache.tried -= 301
    assert (cache.get(), cache.error) == ({"a": 1}, "UniFi did not answer")


# --- Drawing ---

def test_names_from_the_network_cannot_add_markup(db_session):
    bad = "<script>x</script>"
    add_network(db_session, name=bad, hosts=1, hostname=bad)
    add_monitor(db_session, bad, "down", ip_address="10.0.0.1")
    db_session.add(SSLCertificate(name=bad, host=bad, not_after=NOW + timedelta(days=5)))
    db_session.commit()
    data = service.read_local(db_session, NOW)
    lines = service.read_lines(payload(reading(5, now=AWARE, isp=bad)), {}, AWARE)
    remote = service.Remote(lines, bad, service.Gateway(bad, 5, 5, 5, 1, False))
    for draw in wall.DRAW.values():
        page = draw(data, remote)
        assert "<script" not in page
        assert "&lt;script&gt;" in page


def test_the_map_keeps_the_biggest_networks_and_puts_them_outside():
    nets = [service.Net(i, f"n{i}", "", used, 0, 0, [service.Host("up")] * used) for i, used in enumerate([9, 1, 8, 2, 7, 3, 400])]
    shown = [net.name for net, _ in wall.on_map(nets)]
    assert shown == ["n0", "n2", "n3", "n4", "n5", "n6"]  # n1 is the smallest
    data = service.Local(NOW, networks=nets)
    assert "or a few where a ring is full" in wall._map(data)
    assert "and 1 more" in wall._usage(data, "Networks")


def test_a_ring_shows_every_down_device_even_when_dots_are_shared():
    hosts = [service.Host("up")] * 200 + [service.Host("down", "nas")]
    dots, each = wall._dots(service.Net(1, "n", "", 201, 0, 0, hosts), 118)
    assert each > 1
    assert [name for state, name, _ in dots if state == "down"] == ["nas"]


def test_a_dot_says_what_it_is_and_opens_its_address(db_session):
    network = add_network(db_session, hosts=1, hostname="nas", last_seen=ago(hours=2))
    data = service.read_local(db_session, NOW)
    [host] = data.networks[0].hosts
    page = wall._map(data)
    assert 'data-tip="nas\n10.0.0.1 on LAN\nActive, last seen 2 hours ago"' in page
    assert f'href="/ips/{host.id}"' in page
    assert wall._about(data.networks[0], [service.Host("quiet", address="10.0.0.9")], NOW) == "No name recorded\n10.0.0.9 on LAN\nInactive"
    several = [service.Host("up", address=f"10.0.0.{i}", label="x") for i in range(9)] + [service.Host("down", "nas", "10.0.0.9")]
    assert wall._about(data.networks[0], several, NOW).splitlines()[::9] == ["10 addresses on LAN", "and 2 more"]
    assert f'href="/networks/{network.id}"' in wall._spot(data.networks[0], several, 1, 1, NOW)


@pytest.mark.parametrize("total", [1, 24, 60, 61, 200])
def test_the_monitor_ring_adds_up(total):
    page = wall._dial(service.Local(NOW, total=total, up=total - 1, down=["x"]))
    assert f"{total - 1}</strong>of {total} up" in page


def test_a_gap_in_the_readings_is_a_gap_in_the_line():
    [line] = service.read_lines(payload(*(reading(m, now=AWARE) for m in (120, 115, 10, 5))), {}, AWARE)
    path, _ = wall._path(line.points, 30, NOW)
    assert path.count("M") == 2


# --- The page ---

def open_wall(monkeypatch, steps, view="", size="", local=None, remote=None):
    monkeypatch.setattr(wall, "fetch_local", local or (lambda: service.Local(NOW)))
    monkeypatch.setattr(wall, "fetch_remote", remote or service.Remote)
    visit(lambda: wall.render_wall(view, size), steps)


def shown(user) -> str:
    [content] = [e for e in user.find(kind=ui.html).elements if "content" in e.classes]
    return content.content


def test_the_views_can_be_switched(monkeypatch):
    async def steps(user):
        await user.should_see("Updated")
        assert 'class="map' in shown(user) and "timeline" not in shown(user)
        user.find(marker="orbit").click()
        await asyncio.sleep(0.1)
        assert "timeline" in shown(user)
        user.find(marker="neon").click()
        await asyncio.sleep(0.1)
        assert 'class="map' not in shown(user)

    open_wall(monkeypatch, steps)


def test_the_address_picks_the_view_and_a_wrong_one_is_ignored(monkeypatch):
    async def orbit(user):
        await user.should_see("Updated")
        assert "timeline" in shown(user)

    async def fallback(user):
        await user.should_see("Updated")
        assert 'class="map' in shown(user)

    open_wall(monkeypatch, orbit, view="orbit")
    open_wall(monkeypatch, fallback, view="nonsense")


def is_tv(user) -> bool:
    [root] = [e for e in user.find(kind=Query).elements if e.props["selector"] == "html"]
    return "tv" in root.props["classes"]


def test_tv_size_can_be_switched_and_keeps_the_view(monkeypatch):
    async def steps(user):
        await user.should_see("Updated")
        assert not is_tv(user) and "timeline" in shown(user)
        user.find(marker="size").click()
        await asyncio.sleep(0.1)
        assert is_tv(user) and "timeline" in shown(user)
        user.find(marker="neon").click()
        await asyncio.sleep(0.1)
        assert is_tv(user) and "timeline" not in shown(user)
        user.find(marker="size").click()
        await asyncio.sleep(0.1)
        assert not is_tv(user)

    open_wall(monkeypatch, steps, view="orbit")


def test_the_address_picks_the_size_and_a_wrong_one_is_ignored(monkeypatch):
    async def tv(user):
        await user.should_see("Updated")
        assert is_tv(user)

    async def normal(user):
        await user.should_see("Updated")
        assert not is_tv(user)

    open_wall(monkeypatch, tv, size="tv")
    open_wall(monkeypatch, normal, size="nonsense")


def test_tv_size_leaves_panels_out_but_never_what_needs_you(db_session):
    add_network(db_session, hosts=2)
    add_monitor(db_session, "nas", "down")
    host = add_monitor(db_session, "web")
    db_session.add(PingResult(host_id=host.id, is_up=True, latency_ms=4, timestamp=ago(minutes=1)))
    db_session.commit()
    data = service.read_local(db_session, NOW)
    assert "Average ping" in wall.mix(data, service.Remote())
    for draw in wall.DRAW.values():
        page = draw(data, service.Remote(), tv=True)
        assert "nas" in page and "Average ping" not in page and "Changed in" not in page


def test_a_failed_refresh_says_so_and_keeps_the_page(monkeypatch):
    def broken():
        raise RuntimeError("database is locked")

    async def steps(user):
        await user.should_see("Not updated at")
        await user.should_see("database is locked")

    open_wall(monkeypatch, steps, local=broken)
