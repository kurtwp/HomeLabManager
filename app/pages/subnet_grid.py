"""Visual subnet grid component — shows IP allocation as a color-coded grid."""

import html
import ipaddress
from nicegui import ui

from app.models.ip_address import IPAddress, AssignmentType, IPStatus


def render_subnet_grid(network_cidr: str, ip_addresses: list[IPAddress]):
    """
    Render a visual grid showing all IPs in a subnet.
    Each cell is color-coded by assignment type and status.
    """
    net = ipaddress.ip_network(network_cidr, strict=False)
    all_hosts = list(net.hosts())

    # Build lookup of tracked IPs
    ip_lookup: dict[str, IPAddress] = {ip.address: ip for ip in ip_addresses}

    total = len(all_hosts)
    # For large subnets, only show the first 256 hosts
    all_hosts = all_hosts[:256]

    with ui.row().classes("gap-4 mb-3 flex-wrap"):
        for kind, label in _LEGEND:
            with ui.row().classes("items-center gap-1 no-wrap"):
                ui.element("span").classes(f"ip-key ip-{kind}")
                ui.label(label).classes("text-xs")

    if total > 256:
        ui.label(
            f"Showing first 256 of {total} hosts. Use the table below for full list."
        ).classes("text-xs text-gray-500 mb-2")

    ui.html(_build_grid_html(all_hosts, ip_lookup)).classes("w-full")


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


def _build_grid_html(
    hosts: list[ipaddress.IPv4Address | ipaddress.IPv6Address],
    ip_lookup: dict[str, IPAddress],
) -> str:
    """Build the HTML for the subnet grid. The colours come from the theme."""
    cells = []
    for host in hosts:
        host_str = str(host)
        entry = ip_lookup.get(host_str)
        if entry:
            tooltip = host_str
            if entry.hostname:
                tooltip += f" ({entry.hostname})"
            tooltip += f" [{entry.assignment_type.value}]"
        else:
            tooltip = f"{host_str} (free)"
        # Hostnames come from scans and UniFi, so escape them
        tooltip = html.escape(tooltip)
        last_octet = host_str.split(".")[-1] if "." in host_str else host_str[-4:]
        cells.append(f'<div class="ip-cell ip-{_kind(entry)}" title="{tooltip}">{last_octet}</div>')

    return f'<div class="ip-grid">{"".join(cells)}</div>'
