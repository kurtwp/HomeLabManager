"""Pages that wait on UniFi must not hold up the rest of the app."""

import asyncio

import pytest
from nicegui import ui
from nicegui.testing.user_simulation import user_simulation

from app.database import db
from app.pages import dhcp_leases, firewall, ips, site_manager
from app.services import unifi_service


class Fetch:
    """Stands in for a UniFi call and notes whether it blocked the event loop."""

    def __init__(self, result):
        self.result, self.blocked = result, []

    def __call__(self, *args, **kwargs):
        try:
            asyncio.get_running_loop()
            self.blocked.append(True)
        except RuntimeError:
            self.blocked.append(False)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    db.init_db()
    for page in (dhcp_leases, firewall, ips, site_manager):
        monkeypatch.setattr(page, "page_layout", lambda: None)
    for page in (dhcp_leases, firewall, site_manager):
        monkeypatch.setattr(page, "is_configured", lambda: True)


def visit(render, steps):
    async def run():
        async with user_simulation(render) as user:
            await user.open("/")
            await steps(user)

    asyncio.run(run())


def test_firewall_rules_are_fetched_in_the_background(monkeypatch):
    fetch = Fetch({"policies": [], "zones": []})
    monkeypatch.setattr(firewall, "fetch_firewall_policies", fetch)

    async def steps(user):
        await user.should_see("No firewall rules found.")

    visit(firewall.render_firewall, steps)
    assert fetch.blocked == [False]


def test_firewall_errors_still_show(monkeypatch):
    monkeypatch.setattr(firewall, "fetch_firewall_policies", Fetch(RuntimeError("console is off")))

    async def steps(user):
        await user.should_see("Error: console is off")

    visit(firewall.render_firewall, steps)


def test_dhcp_leases_are_fetched_in_the_background(monkeypatch):
    fetch = Fetch([])
    monkeypatch.setattr(dhcp_leases, "fetch_dhcp_leases", fetch)

    async def steps(user):
        await user.should_see("No active clients found.")

    visit(dhcp_leases.render_dhcp_leases, steps)
    assert fetch.blocked == [False]


def test_the_address_list_checks_who_is_live_in_the_background(monkeypatch):
    fetch = Fetch([])
    monkeypatch.setattr(unifi_service, "fetch_dhcp_leases_or_none", fetch)

    async def steps(user):
        await user.should_see("IP Addresses")
        for _ in range(50):
            if fetch.blocked:
                break
            await asyncio.sleep(0.05)

    visit(ips.render_ips, steps)
    assert fetch.blocked == [False]


@pytest.mark.parametrize("tab, button, name, result, shown", [
    (None, "Test Connection", "test_connection", {"success": True, "hosts": 2}, "2 host(s) found"),
    ("Hosts", "Load Hosts", "fetch_hosts", [], "No hosts found."),
    ("Sites", "Load Sites", "fetch_sites", [], "No sites found."),
    ("Devices", "Load Devices", "fetch_devices", ([], []), "No devices found."),
    ("ISP Metrics", "Load ISP Metrics", "fetch_isp_metrics", {}, "No ISP metrics available."),
])
def test_site_manager_loads_in_the_background(monkeypatch, tab, button, name, result, shown):
    fetch = Fetch(result)
    monkeypatch.setattr(site_manager, name, fetch)

    async def steps(user):
        if tab:
            user.find(kind=ui.tab, content=tab).click()
        user.find(kind=ui.button, content=button).click()
        await user.should_see(shown)

    visit(site_manager.render_site_manager, steps)
    assert fetch.blocked == [False]


def lease(ip, host):
    return {"ip": ip, "hostname": host, "mac": "AA:BB:CC:00:00:01", "vendor": "", "network": "LAN",
            "vlan": None, "is_static": True, "lease_expires": None, "lease_seconds_left": None, "uptime_sec": 0}


def test_dhcp_filter_and_refresh_keep_one_table(monkeypatch):
    fetch = Fetch([lease("10.0.0.5", "nas"), lease("10.0.0.6", "printer")])
    monkeypatch.setattr(dhcp_leases, "fetch_dhcp_leases", fetch)

    def table(user):
        [found] = user.find(kind=ui.table).elements
        return found

    async def steps(user):
        await user.should_see("Untracked in IP DB")
        user.find(kind=ui.input, marker=None, content="Filter by IP").type("print")
        await asyncio.sleep(0.1)
        assert [r["hostname"] for r in table(user).rows] == ["printer"]
        user.find(kind=ui.button, content="Refresh").click()
        await asyncio.sleep(0.3)
        table(user)  # fails if the old table is still there

    visit(dhcp_leases.render_dhcp_leases, steps)
    assert fetch.blocked == [False, False]
