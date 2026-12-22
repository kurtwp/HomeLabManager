"""Networks management page."""

from nicegui import ui

from app.database.db import get_session_direct as get_session
from app.models.tag import Tag
from app.models.network import Network
from app.services.network_service import (
    create_network,
    get_all_networks,
    delete_network,
    get_network_utilization,
)
from app.services.scanner import scan_changes, scan_network
from app.pages.job_status import job_status, start_job
from app.database.db import get_session as session_scope
from app.utils.validators import is_valid_cidr, is_valid_vlan_id
from app.pages.components import bar, tag_chip
from app.pages.layout import page_layout
from app.pages.network_detail import render_detail_panel
from app.services.permissions import admin_only


def scan_work(network_id: int, name: str):
    """The background job that scans one network and reports what changed."""
    def work():
        with session_scope() as s:
            result = scan_network(s, network_id)
            message = (f"Scan of {name} complete: {result.hosts_found} hosts found, "
                       f"{result.hosts_added} added, {result.hosts_removed} marked inactive")
            return message, [], scan_changes(result)

    return work


def render_networks(selected_id: int | None = None):
    """Render the networks workspace: the list beside the selected network."""
    page_layout()

    session = get_session()

    with ui.column().classes("page-container w-full"):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label("Networks & VLANs").classes("text-3xl font-bold")
            with ui.row().classes("gap-2"):
                ui.button("Add Network", on_click=lambda: add_dialog.open()).props(
                    "color=primary icon=add"
                )
                ui.button("Delete All", on_click=lambda: confirm_delete_all_networks()).props(
                    "color=red icon=delete_sweep outline"
                )

        all_tags = session.query(Tag).order_by(Tag.name).all()
        tag_options = {0: "All Tags"}
        tag_options.update({t.id: t.name for t in all_tags})

        if selected_id is None:
            first = get_all_networks(session)
            selected_id = first[0].id if first else None

        # The list on the left is safe to redraw; the detail panel may hold unsaved text
        status = job_status([f"scan:{n.id}" for n in get_all_networks(session)],
                            on_done=lambda: (session.rollback(), session.expire_all(), refresh_networks()))

        with ui.element("div").classes("split"):
            with ui.column().classes("w-full gap-2 min-w-0"):
                text_filter = ui.input(placeholder="Filter subnets", on_change=lambda: refresh_networks()) \
                    .props('dense outlined clearable aria-label="Filter subnets"').classes("w-full")
                tag_filter = ui.select(tag_options, value=0, label="Filter by Tag",
                                       on_change=lambda: refresh_networks()) \
                    .props("dense outlined").classes("w-full")
                networks_container = ui.column().classes("w-full gap-2")
            detail = ui.column().classes("w-full min-w-0")

        def refresh_networks():
            networks_container.clear()
            networks = get_all_networks(session)
            # Apply tag and text filters
            if tag_filter.value and tag_filter.value != 0:
                networks = [n for n in networks if any(t.id == tag_filter.value for t in n.tags)]
            needle = (text_filter.value or "").lower()
            if needle:
                networks = [
                    n for n in networks
                    if needle in f"{n.name} {n.cidr} vlan {n.vlan_id} {n.gateway} {n.description}".lower()
                ]
            with networks_container:
                if not networks:
                    ui.label("No networks found.").classes("text-gray-500")
                    return

                for net in networks:
                    util = get_network_utilization(session, net.id)
                    percent = util.get("utilization_percent", 0)
                    with ui.link(target=f"/networks/{net.id}").classes("subnet-card") as card:
                        with ui.row().classes("w-full justify-between items-center no-wrap"):
                            ui.label(net.cidr).classes("font-mono text-sm font-semibold")
                            if net.vlan_id:
                                ui.badge(f"VLAN {net.vlan_id}").props("color=blue outline")
                        ui.label(net.name).classes("text-sm font-medium")
                        if net.description:
                            ui.label(net.description).classes("text-xs text-gray-500")
                        if net.tags:
                            with ui.row().classes("gap-1"):
                                for tag in net.tags:
                                    tag_chip(tag)
                        with ui.row().classes("w-full justify-between text-xs text-gray-500"):
                            ui.label(f"gw {net.gateway}" if net.gateway else "").classes("font-mono")
                            ui.label(f"{util.get('used', 0)}/{util.get('total', 0)} · {percent}%")
                        bar(percent, f"{net.name} utilization")
                    if net.id == selected_id:
                        card.props("aria-current=page")

        def refresh_all():
            ui.navigate.to(f"/networks/{selected_id}" if selected_id else "/networks")

        @admin_only
        def run_scan(network_id: int):
            name = session.get(Network, network_id).name

            start_job(status, f"scan:{network_id}", f"Scanning {name}", scan_work(network_id, name))

        def confirm_delete(net):
            with ui.dialog() as confirm, ui.card():
                ui.label(f"Delete network '{net.name}' ({net.cidr})?").classes("text-lg")
                ui.label(
                    "This will also remove all associated IP addresses."
                ).classes("text-red text-sm")
                with ui.row().classes("justify-end gap-2 mt-2"):
                    ui.button("Cancel", on_click=confirm.close).props("flat")
                    ui.button(
                        "Delete",
                        on_click=lambda: (
                            delete_network(session, net.id),
                            confirm.close(),
                            ui.navigate.to("/networks"),
                        ),
                    ).props("color=red")
            confirm.open()

        def confirm_delete_all_networks():
            with ui.dialog() as dlg, ui.card():
                total = session.query(Network).count()
                ui.label(f"Delete ALL {total} networks?").classes("text-lg font-semibold")
                ui.label(
                    "This will delete all networks and their associated IP addresses. "
                    "This cannot be undone."
                ).classes("text-sm text-red")
                with ui.row().classes("justify-end gap-2 mt-3"):
                    ui.button("Cancel", on_click=dlg.close).props("flat")
                    ui.button("Delete All", on_click=lambda: (
                        _delete_all_networks(),
                        dlg.close(),
                    )).props("color=red")
            dlg.open()

        def _delete_all_networks():
            from app.models.ip_address import IPAddress
            count = session.query(Network).count()
            session.query(IPAddress).delete()
            session.query(Network).delete()
            session.commit()
            ui.notify(f"Deleted {count} networks and all IPs", type="warning")
            ui.navigate.to("/networks")

        refresh_networks()
        with detail:
            if selected_id is None:
                ui.label("Add a network to see its addresses here.").classes("text-gray-500")
            else:
                render_detail_panel(selected_id, run_scan, confirm_delete)

    # Add network dialog
    with ui.dialog() as add_dialog, ui.card().classes("w-96"):
        ui.label("Add Network").classes("text-xl font-bold mb-2")
        name_input = ui.input("Name", placeholder="e.g. Main LAN").classes("w-full")
        cidr_input = ui.input("CIDR", placeholder="e.g. 192.168.1.0/24").classes("w-full")
        vlan_input = ui.input("VLAN ID (optional)", placeholder="e.g. 10").classes("w-full")
        gateway_input = ui.input("Gateway (optional)", placeholder="e.g. 192.168.1.1").classes(
            "w-full"
        )
        dns_input = ui.input("DNS Servers (optional)", placeholder="e.g. 1.1.1.1, 8.8.8.8").classes(
            "w-full"
        )
        desc_input = ui.textarea("Description (optional)").classes("w-full")

        ui.label("DHCP Range (optional)").classes("text-sm font-semibold mt-2 text-gray-400")
        ui.label("Used to classify discovered IPs as Static or DHCP.").classes("text-xs text-gray-500")
        with ui.row().classes("gap-2 w-full"):
            dhcp_start_input = ui.input("DHCP Start", placeholder="e.g. 192.168.1.100").classes("flex-1")
            dhcp_end_input = ui.input("DHCP End", placeholder="e.g. 192.168.1.254").classes("flex-1")

        def save_network():
            if not name_input.value or not cidr_input.value:
                ui.notify("Name and CIDR are required", type="warning")
                return
            if not is_valid_cidr(cidr_input.value):
                ui.notify("Invalid CIDR format", type="negative")
                return
            vlan_id = None
            if vlan_input.value:
                try:
                    vlan_id = int(vlan_input.value)
                    if not is_valid_vlan_id(vlan_id):
                        ui.notify("VLAN ID must be 1-4094", type="negative")
                        return
                except ValueError:
                    ui.notify("VLAN ID must be a number", type="negative")
                    return

            try:
                create_network(
                    session,
                    name=name_input.value,
                    cidr=cidr_input.value,
                    vlan_id=vlan_id,
                    gateway=gateway_input.value or None,
                    dns_servers=dns_input.value or None,
                    description=desc_input.value or None,
                    dhcp_start=dhcp_start_input.value or None,
                    dhcp_end=dhcp_end_input.value or None,
                )
                ui.notify("Network created!", type="positive")
                add_dialog.close()
                refresh_all()
            except Exception as e:
                ui.notify(f"Error: {e}", type="negative")

        with ui.row().classes("justify-end gap-2 mt-2"):
            ui.button("Cancel", on_click=add_dialog.close).props("flat")
            ui.button("Save", on_click=save_network).props("color=primary")

    session.close()
