"""One network: its addresses, subnet map, tags, DHCP range and notes.

Shown as the right-hand panel of the Networks page.
"""

import ipaddress

from nicegui import run, ui

from app.database.db import get_session
from app.pages.address_cards import get_address_dialog
from app.models.ip_address import AssignmentType, IPStatus
from app.models.tag import Tag, network_tags
from app.pages.custom_fields import render_custom_fields_for_entity
from app.pages.components import bar, tag_chip, view_toggle
from app.pages.subnet_grid import render_subnet_grid
from app.services.ip_service import create_ip, delete_ip, get_ip_by_address, get_ips_for_network
from app.services.network_service import get_all_networks, get_network_by_id, get_network_utilization, update_network
from app.services.permissions import admin_only, can_write
from app.services.scanner import resolve_hostname
from app.utils.validators import is_valid_mac

_STATUS = {
    IPStatus.ACTIVE: ("Active", "check_circle", "text-green"),
    IPStatus.INACTIVE: ("Inactive", "cancel", "text-red"),
    IPStatus.UNKNOWN: ("Unknown", "help", "text-grey"),
}


def render_detail_panel(network_id: int, run_scan, confirm_delete):
    """Render one network. ``run_scan`` and ``confirm_delete`` belong to the list page."""
    with get_session() as session:
        network = get_network_by_id(session, network_id)
        if not network:
            ui.label("Network not found").classes("text-xl text-red")
            return

        util = get_network_utilization(session, network_id)
        ips = get_ips_for_network(session, network_id)
        all_tags = session.query(Tag).order_by(Tag.name).all()
        current_tag_ids = {t.id for t in network.tags}
        net_id, cidr = network.id, network.cidr
        choices = [(n.id, f"{n.name} ({n.cidr})") for n in get_all_networks(session)]

        with ui.column().classes("w-full gap-4"):
            with ui.card().classes("w-full"):
                with ui.row().classes("w-full items-center justify-between gap-2"):
                    with ui.row().classes("items-center gap-3"):
                        ui.label(network.name).classes("text-2xl font-bold")
                        ui.label(cidr).classes("text-lg font-mono text-gray-500")
                        if network.vlan_id:
                            ui.badge(f"VLAN {network.vlan_id}").props("color=blue outline")
                    with ui.row().classes("gap-1"):
                        if can_write():
                            ui.button("Get an address", icon="add_location_alt",
                                      on_click=lambda: get_address_dialog(choices, net_id)) \
                                .props("flat dense no-caps")
                        ui.button("Scan", icon="radar", on_click=lambda: run_scan(net_id)) \
                            .props("flat dense no-caps")
                        ui.button("Delete", icon="delete", on_click=lambda: confirm_delete(network)) \
                            .props("flat dense no-caps color=red")
                details = [
                    f"Gateway {network.gateway}" if network.gateway else None,
                    f"DNS {network.dns_servers}" if network.dns_servers else None,
                ]
                if any(details):
                    ui.label(" · ".join(d for d in details if d)).classes("font-mono text-sm text-gray-500")
                if network.description:
                    ui.label(network.description).classes("text-sm text-gray-500")
                percent = util.get("utilization_percent", 0)
                bar(percent, f"{network.name} utilization")
                ui.label(
                    f'{util.get("used", 0)} used / {util.get("free", 0)} free / '
                    f'{util.get("total", 0)} total — {percent}%'
                ).classes("text-sm text-gray-500")

            _addresses(net_id, cidr, ips)

            # Tags + DHCP Range (side by side)
            with ui.row().classes("w-full gap-4 mt-4 flex-wrap"):
                # Tags (left half)
                with ui.card().classes("flex-1 min-w-[300px]"):
                    ui.label("Tags").classes("text-lg font-semibold mb-2")
                    # Inline tag assignment (from the reusable component logic)

                    tags_display = ui.row().classes("flex-wrap gap-1 mb-3")

                    def refresh_tag_display():
                        tags_display.clear()
                        with tags_display:
                            if not network.tags:
                                ui.label("No tags").classes("text-sm text-gray-400 italic")
                            else:
                                for tag in network.tags:
                                    with ui.row().classes("items-center gap-0"):
                                        tag_chip(tag)
                                        def remove_net_tag(t=tag):
                                            with get_session() as s:
                                                s.execute(
                                                    network_tags.delete().where(
                                                        network_tags.c.network_id == network_id,
                                                        network_tags.c.tag_id == t.id,
                                                    )
                                                )
                                                s.commit()
                                            ui.navigate.to(f"/networks/{network_id}")

                                        ui.button(
                                            icon="close",
                                            on_click=remove_net_tag,
                                        ).props("flat round size=xs").classes("ml-0")

                    refresh_tag_display()

                    available_tags = {t.id: t.name for t in all_tags if t.id not in current_tag_ids}
                    if available_tags:
                        with ui.row().classes("items-center gap-2"):
                            tag_select = ui.select(available_tags, label="Add tag", with_input=True).classes("w-36")

                            def add_net_tag():
                                if tag_select.value:
                                    with get_session() as s:
                                        net = get_network_by_id(s, network_id)
                                        tag = s.get(Tag, tag_select.value)
                                        if tag and tag not in net.tags:
                                            net.tags.append(tag)
                                            s.commit()
                                    ui.navigate.to(f"/networks/{network_id}")

                            ui.button("Add", on_click=add_net_tag).props("flat color=primary size=sm")

                # DHCP Range (right half)
                with ui.card().classes("flex-1 min-w-[300px]"):
                    ui.label("DHCP Range").classes("text-lg font-semibold mb-2")
                    ui.label(
                        "IPs within this range → DHCP. Outside → Static."
                    ).classes("text-xs text-gray-500 mb-2")

                    with ui.row().classes("gap-2 items-end"):
                        dhcp_start_edit = ui.input(
                            "Start", value=network.dhcp_start or "", placeholder="e.g. 192.168.2.100"
                        ).classes("w-40")
                        dhcp_end_edit = ui.input(
                            "End", value=network.dhcp_end or "", placeholder="e.g. 192.168.2.245"
                        ).classes("w-40")

                        def save_dhcp_range():
                            with get_session() as s:
                                update_network(
                                    s, network.id,
                                    dhcp_start=dhcp_start_edit.value or None,
                                    dhcp_end=dhcp_end_edit.value or None,
                                )
                            ui.notify("DHCP range saved!", type="positive")

                        ui.button("Save", on_click=save_dhcp_range).props("color=primary size=sm")

            render_custom_fields_for_entity(session, "network", net_id)

            # Notes editor
            with ui.card().classes("w-full mt-4"):
                ui.label("Network Notes").classes("text-lg font-semibold mb-2")

                with ui.tabs().classes("w-full") as tabs:
                    edit_tab = ui.tab("Edit")
                    preview_tab = ui.tab("Preview")

                with ui.tab_panels(tabs, value=preview_tab).classes("w-full"):
                    with ui.tab_panel(edit_tab):
                        notes_editor = ui.textarea(
                            value=network.notes or ""
                        ).classes("w-full").props('rows="8"')

                        def save_network_notes():
                            with get_session() as s:
                                update_network(s, network.id, notes=notes_editor.value)
                            ui.notify("Notes saved!", type="positive")

                        ui.button("Save Notes", on_click=save_network_notes).props(
                            "color=primary"
                        )

                    with ui.tab_panel(preview_tab):
                        ui.markdown(network.notes or "*No notes yet*").classes("w-full")


def _addresses(network_id: int, cidr: str, ips: list):
    """The address table and subnet map, with adding, deleting and hostname refresh."""

    @admin_only
    async def refresh_hostnames():
        ui.notify("Looking up hostnames...", type="info")
        with get_session() as s:
            addresses = [ip.address for ip in get_ips_for_network(s, network_id)]
        names = await run.io_bound(lambda: {a: resolve_hostname(a) for a in addresses})
        with get_session() as s:
            updated = 0
            for ip in get_ips_for_network(s, network_id):
                new_hostname = names.get(ip.address)
                if new_hostname and new_hostname != ip.hostname:
                    ip.hostname = new_hostname
                    updated += 1
            s.commit()
        ui.notify(f"Refreshed hostnames: {updated} updated", type="positive")
        ui.navigate.to(f"/networks/{network_id}")

    with ui.dialog() as add_dialog, ui.card().classes("w-96"):
        ui.label("Add IP Address").classes("text-xl font-bold")
        address = ui.input("IP Address").classes("w-full font-mono")
        hostname = ui.input("Hostname (optional)").classes("w-full")
        mac = ui.input("MAC Address (optional)").classes("w-full font-mono")
        kind = ui.select({t.value: t.value.upper() for t in AssignmentType}, value="static", label="Type") \
            .classes("w-full")

        def save():
            value = (address.value or "").strip()
            try:
                if ipaddress.ip_address(value) not in ipaddress.ip_network(cidr, strict=False):
                    ui.notify(f"{value} is not in {cidr}", type="negative")
                    return
            except ValueError:
                ui.notify("Enter a valid IP address", type="negative")
                return
            if mac.value and not is_valid_mac(mac.value):
                ui.notify("Invalid MAC address format", type="negative")
                return
            with get_session() as s:
                if get_ip_by_address(s, value):
                    ui.notify(f"{value} is already tracked", type="warning")
                    return
                create_ip(s, address=value, network_id=network_id, hostname=hostname.value or None,
                          mac_address=mac.value or None, assignment_type=AssignmentType(kind.value))
            ui.navigate.to(f"/networks/{network_id}")

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancel", on_click=add_dialog.close).props("flat")
            ui.button("Save", on_click=save).props("color=primary")

    def add(value: str = ""):
        address.value = value
        add_dialog.open()

    def confirm_delete_ip(ip_id: int, value: str):
        with ui.dialog() as dialog, ui.card():
            ui.label(f"Delete {value}?").classes("text-lg font-semibold")
            ui.label("A device with no other address is removed too.").classes("text-sm text-gray-500")

            def delete():
                with get_session() as s:
                    delete_ip(s, ip_id)
                ui.navigate.to(f"/networks/{network_id}")

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dialog.close).props("flat")
                ui.button("Delete", on_click=delete).props("color=red")
        dialog.on("hide", dialog.delete)
        dialog.open()

    # Read what the table needs while the session that loaded the addresses is open
    rows = [
        {
            "id": ip.id,
            "address": ip.address,
            "hostname": ip.hostname or "",
            "mac": ip.mac_address or "",
            "status": ip.status,
            "type": ip.assignment_type.value.upper(),
            "device": (ip.device_id, ip.device.name) if ip.device else None,
            "tags": list(ip.tags),
            "notes": ip.notes or "",
        }
        for ip in ips
    ]

    with ui.card().classes("w-full"):
        with ui.row().classes("w-full items-center justify-between gap-2"):
            ui.label("IP Addresses").classes("text-lg font-semibold")
            with ui.row().classes("items-center gap-2"):
                view = view_toggle("network_view", [("Table", "table_rows"), ("Map", "grid_view")],
                                   lambda name: content.refresh(name))
                ui.button("Refresh Hostnames", icon="dns", on_click=refresh_hostnames).props("flat dense no-caps")
                ui.button("Add IP", icon="add", on_click=lambda: add()).props("color=primary dense no-caps")

        @ui.refreshable
        def content(name: str):
            if name == "Map":
                render_subnet_grid(cidr, ips, on_free=add)
                return
            if not rows:
                ui.label("No IPs tracked in this network yet.").classes("text-gray-500")
                return

            needle = ui.input(placeholder="Filter addresses").props('dense outlined clearable') \
                .classes("w-full max-w-sm")

            @ui.refreshable
            def table():
                text = (needle.value or "").lower()
                shown = [
                    r for r in rows
                    if text in " ".join([r["address"], r["hostname"], r["mac"], r["type"], r["notes"],
                                         r["device"][1] if r["device"] else ""]).lower()
                ]
                if not shown:
                    ui.label("No addresses match.").classes("text-gray-500")
                    return
                with ui.element("div").classes("w-full overflow-x-auto"):
                    with ui.element("table").classes("data-table"):
                        with ui.element("tr"):
                            for heading in ("Address", "Status", "Hostname", "MAC", "Type", "Device", "Notes", ""):
                                with ui.element("th"):
                                    ui.label(heading)
                        for r in shown:
                            _row(r, confirm_delete_ip)

            needle.on_value_change(table.refresh)
            table()

        content(view)


def _row(r: dict, confirm_delete_ip):
    label, icon, colour = _STATUS[r["status"]]
    with ui.element("tr"):
        with ui.element("td"):
            ui.link(r["address"], f"/ips/{r['id']}").classes("font-mono whitespace-nowrap")
        with ui.element("td"):
            with ui.row().classes(f"items-center gap-1 no-wrap {colour}"):
                ui.icon(icon)
                ui.label(label).classes("text-xs font-semibold")
        with ui.element("td"):
            ui.label(r["hostname"] or "—")
            if r["tags"]:
                with ui.row().classes("gap-1"):
                    for tag in r["tags"]:
                        tag_chip(tag)
        with ui.element("td"):
            ui.label(r["mac"] or "—").classes("font-mono text-xs whitespace-nowrap")
        with ui.element("td"):
            ui.badge(r["type"]).props("color=grey outline")
        with ui.element("td"):
            if r["device"]:
                ui.link(r["device"][1], f"/devices/{r['device'][0]}")
            else:
                ui.label("—")
        with ui.element("td").classes("text-gray-500"):
            if r["notes"]:
                ui.markdown(r["notes"], extras=["break-on-newline", "tables", "fenced-code-blocks"]) \
                    .classes("cell-notes")
            else:
                ui.label("—")
        with ui.element("td").classes("whitespace-nowrap"):
            ui.button(icon="edit", on_click=lambda i=r["id"]: ui.navigate.to(f"/ips/{i}")) \
                .props('flat round dense aria-label="Edit"')
            ui.button(icon="delete", on_click=lambda i=r["id"], a=r["address"]: confirm_delete_ip(i, a)) \
                .props('flat round dense color=red aria-label="Delete"')
