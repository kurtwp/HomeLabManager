"""Network map: what is plugged into what, and what a failure would take with it."""

from datetime import timezone

from nicegui import ui

from app.database.db import get_session
from app.models.ip_address import IPAddress
from app.models.uptime_monitor import MonitoredHost
from app.pages.components import view_toggle
from app.pages.job_status import job_status, start_job
from app.pages.layout import page_layout
from app.services import topology_service as topology
from app.services.address_service import local_day
from app.services.drift_service import normalize_mac
from app.services.permissions import admin_only, can_write
from app.services.unifi_service import is_configured

SHOWN = 8  # clients under one device before "more"
_KINDS = {"gateway": "Gateway", "switch": "Switch", "ap": "Access point", "client": "Device"}


def _where(node) -> str:
    """How a node hangs from its parent."""
    if node.link == "wireless":
        return "Wi-Fi"
    return f"port {node.port}" if node.port is not None else ""


def _plural(number: int, word: str, many: str = "") -> str:
    return f"{number} {word if number == 1 else many or word + 's'}"


def render_network_map():
    page_layout()
    state = {"selected": None, "expanded": set(), "view": "Map"}

    @admin_only
    def update():
        def work():
            with get_session() as session:
                count = topology.refresh(session)
            return (f"Map updated: {_plural(count, 'device')}" if count
                    else "UniFi returned no devices, so the last map was kept")

        start_job(status, "topology", "Asking UniFi what is connected", work)

    def select(mac: str):
        state["selected"] = mac
        content.refresh()

    def expand(mac: str):
        state["expanded"].symmetric_difference_update({mac})
        content.refresh()

    @ui.refreshable
    def content():
        with get_session() as session:
            network = topology.load(session)
            if not network.nodes:
                with ui.card().classes("w-full"):
                    ui.label("No map yet. It is drawn from UniFi at each sync."
                             if is_configured() else
                             "The map needs a UniFi controller. Add its address and API key to the settings file.") \
                        .classes("text-gray-500")
                return
            ids = {normalize_mac(mac): ip_id for ip_id, mac in
                   session.query(IPAddress.id, IPAddress.mac_address).filter(IPAddress.mac_address.isnot(None))}
            down = {ip for (ip,) in session.query(MonitoredHost.ip_address).filter(
                MonitoredHost.is_enabled == True, MonitoredHost.current_status == "down")}  # noqa: E712
            if state["selected"] not in network.nodes:
                # The busiest device below the gateway is the one worth asking about first
                infra = [n for n in network.nodes.values() if n.children and n.parent_mac]
                first = max(infra, key=lambda n: len(topology.below(n)), default=None)
                state["selected"] = first.mac if first else next(iter(network.nodes))
            impact = topology.impact(session, network, state["selected"])
        lost = {n.mac for n in impact.devices + impact.clients}

        when = network.seen_at
        ui.label(f"As UniFi reported it on {local_day(when).day} {local_day(when):%b}, "
                 f"{when.replace(tzinfo=timezone.utc).astimezone():%H:%M}.") \
            .classes("text-sm text-gray-500")

        if state["view"] == "Ports":
            _ports(network, ids)
            return

        def classes(node) -> str:
            extra = " map-infra" if node.kind != "client" else ""
            extra += " map-selected" if node.mac == state["selected"] else " map-lost" if node.mac in lost else ""
            extra += " map-down" if not node.online or node.ip in down else ""
            return "map-node" + extra

        def client(node):
            detail = " · ".join(x for x in (_where(node), node.ip, "DOWN" if node.ip in down else "") if x)
            target = f"/ips/{ids[node.mac]}" if node.mac in ids else None
            box = ui.link(target=target).classes(classes(node)) if target else ui.element("div").classes(classes(node))
            with box:
                ui.label(node.name)
                if detail:
                    ui.label(detail).classes("map-detail")

        def branch(node):
            clients = [c for c in node.children if not c.children and c.kind == "client"]
            with ui.element("li"):
                # A device and what is on it make one box, so the line below hangs from the box
                with ui.element("div").classes("map-group" if clients else "map-single"):
                    with ui.element("button").classes(classes(node)).on("click", lambda m=node.mac: select(m)) \
                            .props(f'aria-pressed={"true" if node.mac == state["selected"] else "false"}'):
                        ui.label(node.name).classes("font-semibold")
                        facts = [_KINDS[node.kind], _where(node), "" if node.online else "OFFLINE"]
                        ui.label(" · ".join(f for f in facts if f)).classes("map-detail")
                    if clients:
                        open_ = node.mac in state["expanded"]
                        with ui.element("div").classes("map-clients"):
                            for item in clients if open_ else clients[:SHOWN]:
                                client(item)
                            if len(clients) > SHOWN:
                                ui.button("Show fewer" if open_ else f"{len(clients) - SHOWN} more",
                                          on_click=lambda m=node.mac: expand(m)).props("flat dense no-caps")
                below = [c for c in node.children if c not in clients]
                if below:
                    with ui.element("ul"):
                        for item in below:
                            branch(item)

        with ui.element("div").classes("map-grid"):
            with ui.column().classes("w-full gap-4 min-w-0"):
                with ui.card().classes("w-full"):
                    with ui.element("div").classes("map-scroll"):
                        with ui.element("ul").classes("map-tree"):
                            for root in network.roots:
                                branch(root)
                if network.unplaced:
                    with ui.card().classes("w-full gap-1"):
                        ui.label("Connection not reported").classes("font-semibold")
                        ui.label("UniFi doesn't say what these are plugged into, so no failure counts them.") \
                            .classes("text-sm text-gray-500")
                        with ui.row().classes("gap-2"):
                            for node in network.unplaced:
                                client(node)
            _impact_card(impact, lost)

    with ui.column().classes("page-container w-full gap-3"):
        with ui.row().classes("w-full items-center justify-between gap-2"):
            ui.label("Network map").classes("text-3xl font-bold")
            with ui.row().classes("items-center gap-2"):
                def switch(name):
                    state["view"] = name
                    content.refresh()

                state["view"] = view_toggle("map_view", [("Map", "device_hub"), ("Ports", "settings_ethernet")],
                                            switch)
                if can_write() and is_configured():
                    ui.button("Update from UniFi", icon="sync", on_click=update).props("outline no-caps")
        status = job_status(["topology"], on_done=content.refresh)
        content()


def _impact_card(impact, lost):
    node = impact.node
    with ui.card().classes("w-full gap-2"):
        ui.label(f"If {node.name} fails").classes("text-lg font-semibold")
        if not lost:
            ui.label("Nothing UniFi can see is connected through it." if node.kind != "client"
                     else "Only this device.").classes("text-gray-500")
        else:
            parts = []
            if impact.devices:
                parts.append(_plural(len(impact.devices), "switch or access point", "switches and access points"))
            parts.append(_plural(len(impact.clients), "device"))
            if impact.services:
                parts.append(_plural(len(impact.services), "known service"))
            ui.label(f"You would lose {', '.join(parts[:-1])}{' and ' if len(parts) > 1 else ''}{parts[-1]}.")
        if node.kind == "gateway":
            ui.label("Routing between networks and the internet connection go too.").classes("text-sm text-orange")
        if any(c.link == "wireless" for c in impact.clients):
            ui.label("Wi-Fi devices may move to another access point in range.").classes("text-sm text-gray-500")
        for service in impact.services[:15]:
            with ui.row().classes("w-full items-center justify-between no-wrap").style(
                    "border-top:1px solid rgb(var(--line)); padding-top:.35rem"):
                ui.label(f"{service.label} on {service.where}")
                if service.down:
                    ui.label("Down now").classes("attention-badge text-red")
        for address, machine in impact.also:
            ui.label(f"{machine} also has {address}, which goes with it.").classes("text-sm text-gray-500")
        if len(impact.services) > 15:
            ui.label(f"and {len(impact.services) - 15} more").classes("text-sm text-gray-500")
        ui.label("Click a switch or access point to ask about it. Services are the ones found on the "
                 "address page or monitored.").classes("text-xs text-gray-500")


def _ports(network, ids):
    """Each switch and access point, with what is on every port."""
    devices = sorted((n for n in network.nodes.values() if n.kind != "client"), key=lambda n: n.name.lower())
    with ui.element("div").classes("card-grid"):
        for device in devices:
            with ui.card().classes("w-full gap-1"):
                ui.label(device.name).classes("font-semibold")
                total = f" of {device.port_count} ports" if device.port_count else ""
                wired = sum(c.port is not None for c in device.children)
                ui.label(f"{_KINDS[device.kind]}: {wired}{total} known" if device.kind != "ap"
                         else f"{_KINDS[device.kind]}: {_plural(len(device.children), 'device')}") \
                    .classes("text-xs text-gray-500")
                with ui.element("table").classes("data-table"):
                    for child in device.children:
                        with ui.element("tr"):
                            with ui.element("td").classes("whitespace-nowrap"):
                                ui.label(_where(child) or "not reported")
                            with ui.element("td"):
                                if child.mac in ids:
                                    ui.link(child.name, f"/ips/{ids[child.mac]}")
                                else:
                                    ui.label(child.name)
