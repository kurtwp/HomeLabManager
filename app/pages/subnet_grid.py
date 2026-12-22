"""Visual subnet grid component — shows IP allocation as a color-coded grid."""

import ipaddress
import itertools

from nicegui import ui

from app.models.ip_address import IPAddress, AssignmentType, IPStatus

_LEGEND = [
    ("free", "Free"),
    ("static", "Static"),
    ("dhcp", "DHCP"),
    ("reserved", "Reserved"),
    ("inactive", "Inactive"),
]


def _kind(entry: IPAddress | None) -> str:
    if entry is None:
        return "free"
    if entry.status == IPStatus.INACTIVE:
        return "inactive"
    if entry.assignment_type == AssignmentType.STATIC:
        return "static"
    if entry.assignment_type == AssignmentType.RESERVED:
        return "reserved"
    return "dhcp"


def render_subnet_grid(network_cidr: str, ip_addresses: list[IPAddress], on_free=None):
    """
    Render a clickable grid of the addresses in a subnet.

    A tracked address opens its page. A free one calls ``on_free(address)``.
    """
    net = ipaddress.ip_network(network_cidr, strict=False)
    total = net.num_addresses - 2 if net.num_addresses > 2 else net.num_addresses
    # For large subnets, only show the first 256 hosts
    hosts = [str(host) for host in itertools.islice(net.hosts(), 256)]
    lookup = {ip.address: ip for ip in ip_addresses}

    with ui.row().classes("gap-4 mb-3 flex-wrap"):
        for kind, label in _LEGEND:
            count = sum(_kind(lookup.get(host)) == kind for host in hosts)
            with ui.row().classes("items-center gap-1 no-wrap"):
                ui.element("span").classes(f"ip-key ip-{kind}")
                ui.label(f"{label} ({count})").classes("text-xs")

    if total > 256:
        ui.label(
            f"Showing first 256 of {total} hosts. Use the table view for the full list."
        ).classes("text-xs text-gray-500 mb-2")

    with ui.element("div").classes("ip-grid"):
        for host in hosts:
            entry = lookup.get(host)
            if entry:
                title = host + (f" ({entry.hostname})" if entry.hostname else "")
                title += f" [{entry.assignment_type.value}]"
            else:
                title = f"{host} (free)"
            last = host.split(".")[-1] if "." in host else host[-4:]
            cell = ui.element("button").classes(f"ip-cell ip-{_kind(entry)}")
            cell.props("type=button")
            # Set directly: hostnames come from scans and may contain quotes.
            cell._props["title"] = cell._props["aria-label"] = title
            with cell:
                ui.label(last)
            if entry:
                cell.on("click", lambda i=entry.id: ui.navigate.to(f"/ips/{i}"))
            elif on_free:
                cell.on("click", lambda h=host: on_free(h))
