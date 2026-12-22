"""IP address listing and detail pages."""

from datetime import datetime, timezone

from nicegui import run, ui

from app.database.db import get_session as get_fresh_session, get_session_direct as get_session
from app.models.ip_address import IPAddress, AssignmentType, IPStatus
from app.models.network import Network
from app.models.tag import Tag, ip_tags
from app.services.ip_service import create_ip, get_ips_for_network, get_ip_by_id, update_ip, delete_ip
from app.services.network_service import get_all_networks
from app.utils.formatters import format_timestamp
from app.models.uptime_monitor import MonitoredHost
from app.pages.address_cards import free_address, history_card, services_card
from app.pages.layout import page_layout
from app.services import address_service as addresses
from app.services.drift_service import normalize_mac
from app.services.permissions import admin_only, can_write
from app.services.wol_service import send_wol
from app.pages.components import delete_all_menu


def render_ips():
    """Render the IP address list page."""
    page_layout()

    session = get_session()

    from app.services.unifi_service import fetch_dhcp_leases_or_none
    live_ips: set[str] | None = None  # unknown until UniFi answers
    live_marks = []  # (badge, address) for each active address on screen

    with ui.column().classes("page-container w-full"):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label("IP Addresses").classes("text-3xl font-bold")
            with ui.row().classes("gap-2"):
                ui.button("Add IP", on_click=lambda: add_dialog.open()).props(
                    "color=primary icon=add"
                )
                delete_all_menu("Delete all IP addresses…", lambda: confirm_delete_all())

        ui.separator().classes("my-4")

        live_status = ui.label("Checking who is on the network...").classes("text-xs text-gray-500 mb-2")

        # Filter controls
        networks = get_all_networks(session)
        network_options = {0: "All Networks"}
        network_options.update({n.id: f"{n.name} ({n.cidr})" for n in networks})

        all_tags = session.query(Tag).order_by(Tag.name).all()
        tag_options = {0: "All Tags"}
        tag_options.update({t.id: t.name for t in all_tags})

        with ui.row().classes("w-full gap-2 items-center flex-wrap"):
            network_filter = ui.select(
                network_options, value=0, label="Network"
            ).classes("w-56")
            status_filter = ui.select(
                {"all": "All", "active": "Active", "inactive": "Inactive"},
                value="all",
                label="Status",
            ).classes("w-36")
            tag_filter = ui.select(
                tag_options, value=0, label="Tag"
            ).classes("w-44")

            # Auto-refresh on any filter change
            network_filter.on("update:model-value", lambda: refresh_ips())
            status_filter.on("update:model-value", lambda: refresh_ips())
            tag_filter.on("update:model-value", lambda: refresh_ips())

        # IP list
        ip_container = ui.column().classes("w-full mt-4 gap-1")

        def refresh_ips():
            ip_container.clear()
            live_marks.clear()
            with ip_container:
                query = session.query(IPAddress)
                if network_filter.value and network_filter.value != 0:
                    query = query.filter(IPAddress.network_id == network_filter.value)
                if status_filter.value != "all":
                    query = query.filter(
                        IPAddress.status == IPStatus(status_filter.value)
                    )
                if tag_filter.value and tag_filter.value != 0:
                    query = query.filter(
                        IPAddress.tags.any(Tag.id == tag_filter.value)
                    )
                ips = query.order_by(IPAddress.address).all()

                # Sort numerically by IP
                import ipaddress as _ipa
                ips.sort(key=lambda ip: _ipa.ip_address(ip.address))

                if not ips:
                    ui.label("No IP addresses found.").classes("text-gray-500")
                    return

                ui.label(f"{len(ips)} IPs").classes("text-sm text-gray-400 mb-1")

                for ip in ips:
                    with ui.card().classes("w-full"):
                        with ui.row().classes("w-full items-center justify-between"):
                            with ui.row().classes("items-center gap-3 cursor-pointer flex-1").on(
                                "click", lambda i=ip: ui.navigate.to(f"/ips/{i.id}")
                            ):
                                status_icon = "🟢" if ip.status == IPStatus.ACTIVE else "🔴" if ip.status == IPStatus.INACTIVE else "⚪"
                                ui.label(status_icon)
                                ui.label(ip.address).classes("font-mono font-semibold")
                                ui.label(ip.hostname or "—").classes("text-gray-500")
                                ui.badge(ip.assignment_type.value.upper()).props(
                                    f'color={"blue" if ip.assignment_type == AssignmentType.STATIC else "orange"} outline'
                                ).classes("text-xs")
                                # Source indicator
                                if ip.source:
                                    source_colors = {"unifi_client": "teal", "unifi_device": "purple", "nmap_scan": "green", "manual": "gray"}
                                    source_labels = {"unifi_client": "UniFi", "unifi_device": "Infra", "nmap_scan": "Nmap", "manual": "Manual"}
                                    ui.badge(source_labels.get(ip.source, ip.source)).props(
                                        f'color={source_colors.get(ip.source, "gray")} outline'
                                    ).classes("text-xs")
                                # Live/stale indicator for active IPs
                                if ip.status == IPStatus.ACTIVE:
                                    live_marks.append((ui.badge("").classes("text-xs"), ip.address))
                                for tag in ip.tags:
                                    ui.html(
                                        f'<span style="font-size:0.65rem; padding:1px 8px; '
                                        f'border-radius:10px; background:{tag.color}20; '
                                        f'color:{tag.color}; border:1px solid {tag.color}40; '
                                        f'font-weight:500;">{tag.name}</span>'
                                    )

                            with ui.row().classes("items-center gap-2"):
                                ui.label(ip.network.name if ip.network else "").classes(
                                    "text-sm text-gray-400"
                                )
                                ui.label(format_timestamp(ip.last_seen)).classes(
                                    "text-xs text-gray-400"
                                )
                                ui.button(
                                    icon="delete",
                                    on_click=lambda i=ip: confirm_delete_ip(i),
                                ).props("flat round size=sm color=red")
            show_live()

        def confirm_delete_ip(ip):
            with ui.dialog() as dlg, ui.card():
                ui.label(f"Delete IP {ip.address}?").classes("text-lg font-semibold")
                if ip.hostname:
                    ui.label(f"Hostname: {ip.hostname}").classes("text-sm text-gray-500")
                with ui.row().classes("justify-end gap-2 mt-3"):
                    ui.button("Cancel", on_click=dlg.close).props("flat")
                    ui.button("Delete", on_click=lambda: (
                        delete_ip(session, ip.id),
                        dlg.close(),
                        refresh_ips(),
                        ui.notify(f"Deleted {ip.address}", type="warning"),
                    )).props("color=red")
            dlg.open()

        def confirm_delete_all():
            with ui.dialog() as dlg, ui.card():
                total = session.query(IPAddress).count()
                ui.label(f"Delete ALL {total} IP addresses?").classes("text-lg font-semibold")
                ui.label("This cannot be undone. Changelog history will be preserved.").classes(
                    "text-sm text-red"
                )
                with ui.row().classes("justify-end gap-2 mt-3"):
                    ui.button("Cancel", on_click=dlg.close).props("flat")
                    ui.button("Delete All", on_click=lambda: (
                        _delete_all_ips(),
                        dlg.close(),
                    )).props("color=red")
            dlg.open()

        def _delete_all_ips():
            count = session.query(IPAddress).count()
            session.query(IPAddress).delete()
            session.commit()
            refresh_ips()
            ui.notify(f"Deleted {count} IP addresses", type="warning")

        def show_live():
            for badge, address in live_marks:
                badge.visible = live_ips is not None
                if badge.visible:
                    live = address in live_ips
                    badge.set_text("LIVE" if live else "STALE")
                    badge.props(f'color={"green" if live else "orange"} outline')

        async def check_live():
            nonlocal live_ips
            leases = await run.io_bound(fetch_dhcp_leases_or_none)
            if leases is None:
                live_status.set_text("UniFi controller unavailable — live/stale status hidden.")
                live_status.classes(replace="text-xs text-orange mb-2")
                return
            live_ips = {l["ip"] for l in leases}
            live_status.set_text(f"Live status from UniFi: {len(live_ips)} client(s) currently on the network.")
            show_live()

        refresh_ips()
        ui.timer(0, check_live, once=True)

    # Add IP dialog
    with ui.dialog() as add_dialog, ui.card().classes("w-96"):
        ui.label("Add IP Address").classes("text-xl font-bold mb-2")

        net_options = {n.id: f"{n.name} ({n.cidr})" for n in networks}
        addr_input = ui.input("IP Address *", placeholder="e.g. 192.168.1.100").classes("w-full")
        net_select = ui.select(net_options, label="Network *").classes("w-full")
        host_input = ui.input("Hostname", placeholder="e.g. my-server").classes("w-full")
        mac_input = ui.input("MAC Address", placeholder="AA:BB:CC:DD:EE:FF").classes("w-full")
        type_select = ui.select(
            {t.value: t.value.upper() for t in AssignmentType},
            value=AssignmentType.STATIC.value,
            label="Assignment Type",
        ).classes("w-full")
        notes_input = ui.textarea("Notes (markdown)").classes("w-full")

        def save_ip():
            if not addr_input.value or not net_select.value:
                ui.notify("IP address and network are required", type="warning")
                return
            try:
                create_ip(
                    session,
                    address=addr_input.value,
                    network_id=net_select.value,
                    hostname=host_input.value or None,
                    mac_address=mac_input.value or None,
                    assignment_type=AssignmentType(type_select.value),
                    notes=notes_input.value or None,
                )
                ui.notify("IP added!", type="positive")
                add_dialog.close()
                refresh_ips()
            except Exception as e:
                ui.notify(f"Error: {e}", type="negative")

        with ui.row().classes("justify-end gap-2 mt-2"):
            ui.button("Cancel", on_click=add_dialog.close).props("flat")
            ui.button("Save", on_click=save_ip).props("color=primary")

    session.close()


def render_ip_detail(ip_id: int):
    """Render a single IP's detail page with notes editor."""
    page_layout()

    session = get_session()
    ip = get_ip_by_id(session, ip_id)

    if not ip:
        with ui.column().classes("page-container"):
            ui.label("IP not found").classes("text-xl text-red")
        session.close()
        return

    from app.pages.tag_assignment import render_tag_assignment
    from app.services.oui_service import lookup_manufacturer

    writer = can_write()
    networks = [(n.id, f"{n.name} ({n.cidr})") for n in get_all_networks(session)]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    same_mac = []
    if ip.mac_address:
        same_mac = session.query(IPAddress).filter(
            IPAddress.mac_address == ip.mac_address, IPAddress.id != ip.id).all()
    monitor = session.query(MonitoredHost).filter(
        MonitoredHost.ip_address == ip.address, MonitoredHost.monitor_type != "port").first()

    @admin_only
    def wake():
        sent = send_wol(ip.mac_address)
        ui.notify("Wake-on-LAN packet sent" if sent else "The wake packet could not be sent",
                  type="positive" if sent else "negative")

    @admin_only
    def do_delete():
        address = ip.address
        delete_ip(session, ip.id)
        ui.notify(f"Deleted {address}", type="warning")
        ui.navigate.to("/ips")

    @admin_only
    def edit():
        with ui.dialog() as dialog, ui.card().classes("w-80"):
            ui.label("Edit address").classes("text-lg font-semibold")
            hostname = ui.input("Hostname", value=ip.hostname or "").classes("w-full")
            mac = ui.input("MAC address", value=ip.mac_address or "").classes("w-full")
            kind = ui.select({t.value: t.value.upper() for t in AssignmentType},
                             value=ip.assignment_type.value, label="Type").classes("w-full")

            @admin_only
            def save():
                if mac.value and not normalize_mac(mac.value):
                    ui.notify("That is not a MAC address", type="warning")
                    return
                with get_fresh_session() as fresh:
                    update_ip(fresh, ip_id, hostname=(hostname.value or "").strip() or None,
                              mac_address=normalize_mac(mac.value),
                              assignment_type=AssignmentType(kind.value))
                ui.navigate.to(f"/ips/{ip_id}")

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dialog.close).props("flat no-caps")
                ui.button("Save", on_click=save).props("color=primary no-caps")
        dialog.open()

    with ui.column().classes("page-container w-full"):
        # Header
        with ui.row().classes("w-full items-center justify-between gap-2"):
            with ui.row().classes("items-center gap-3"):
                ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/ips")).props(
                    'flat round aria-label="All addresses"'
                )
                with ui.column().classes("gap-0"):
                    with ui.row().classes("items-center gap-3"):
                        ui.label(ip.address).classes("text-3xl font-bold font-mono")
                        if ip.hostname:
                            ui.label(ip.hostname).classes("text-2xl font-bold")
                        status_color = {IPStatus.ACTIVE: "green", IPStatus.INACTIVE: "red"}.get(ip.status, "grey")
                        ui.badge(ip.status.value.upper()).props(f"color={status_color}")
                    if ip.network:
                        vlan = f", VLAN {ip.network.vlan_id}" if ip.network.vlan_id else ""
                        ui.link(f"{ip.network.name}{vlan}", f"/networks/{ip.network_id}").classes("text-sm")
            if writer:
                with ui.row().classes("gap-2"):
                    if normalize_mac(ip.mac_address):
                        ui.button("Wake", on_click=wake).props("outline no-caps")
                    ui.button("Edit", icon="edit", on_click=edit).props("color=primary no-caps")
                    ui.button("Delete", icon="delete", on_click=do_delete).props("color=red outline no-caps")

        side = None
        with ui.element("div").classes("address-grid"):
            with ui.column().classes("w-full gap-4 min-w-0"):
                history_card(addresses.history(session, ip.address, now), addresses.local_day(now))
                services_card(ip.address)
                from app.pages.notes_component import render_notes
                render_notes(session, "ip", ip.id)
            side = ui.column().classes("w-full gap-4 min-w-0")

        with side:
            from app.pages.custom_fields import render_custom_fields_for_entity
            with ui.card().classes("w-full"):
                ui.label("Record").classes("text-lg font-semibold mb-2")

                # MAC with manufacturer lookup
                mac_str = ip.mac_address or ""
                try:
                    manufacturer = lookup_manufacturer(mac_str) if mac_str else None
                except Exception:
                    manufacturer = None
                mac_display = f"{mac_str} ({manufacturer})" if manufacturer else (mac_str or "—")
                ui.label(f"MAC: {mac_display}")
                if same_mac:
                    with ui.row().classes("items-center gap-1"):
                        ui.label("Same MAC is also on")
                        for other in same_mac:
                            ui.link(other.address, f"/ips/{other.id}").classes("font-mono")
                ui.label(f"Type: {ip.assignment_type.value.capitalize()}")
                ui.label(f"Last Seen: {format_timestamp(ip.last_seen)}")
                ui.label(f"Created: {format_timestamp(ip.created_at)}")
                if ip.device:
                    ui.link(f"Device: {ip.device.name}", f"/devices/{ip.device_id}")
                if monitor and monitor.total_checks:
                    ui.label(f"Uptime: {monitor.uptime_percent}% of checks")

                # Device type selector
                ui.separator().classes("my-2")
                ui.label("Device Type").classes("text-sm font-semibold")

                from app.models.device import Device, DeviceType
                from app.services.device_service import get_all_device_types

                all_types = get_all_device_types(session)
                type_options = {0: "— Not Set —"}
                type_options.update({dt.id: dt.name for dt in all_types})

                # Get current type from linked device, or None
                current_type_id = 0
                if ip.device and ip.device.device_type_id:
                    current_type_id = ip.device.device_type_id

                device_type_select = ui.select(
                    type_options, value=current_type_id, label="Type"
                ).classes("w-full")

                def save_device_type():
                    # Use a fresh session for the save operation
                    from app.database.db import get_session_direct
                    save_session = get_session_direct()

                    new_type_id = device_type_select.value if device_type_select.value != 0 else None

                    # Re-fetch the IP in this session
                    save_ip = save_session.query(IPAddress).filter(IPAddress.id == ip.id).first()
                    if not save_ip:
                        ui.notify("IP not found", type="negative")
                        save_session.close()
                        return

                    if save_ip.device_id:
                        # Update existing device's type
                        dev = save_session.query(Device).filter(Device.id == save_ip.device_id).first()
                        if dev:
                            dev.device_type_id = new_type_id
                    else:
                        # Check if a device with this MAC or hostname already exists
                        existing_dev = None
                        if save_ip.mac_address:
                            mac_norm = save_ip.mac_address.replace(":", "").replace("-", "").upper()
                            for d in save_session.query(Device).all():
                                if d.mac_address:
                                    d_mac = d.mac_address.replace(":", "").replace("-", "").upper()
                                    if d_mac == mac_norm:
                                        existing_dev = d
                                        break
                        if not existing_dev and save_ip.hostname:
                            existing_dev = save_session.query(Device).filter(
                                Device.name == save_ip.hostname
                            ).first()

                        if existing_dev:
                            existing_dev.device_type_id = new_type_id
                            save_ip.device_id = existing_dev.id
                        else:
                            new_dev = Device(
                                name=save_ip.hostname or save_ip.address,
                                device_type_id=new_type_id,
                                mac_address=save_ip.mac_address,
                            )
                            save_session.add(new_dev)
                            save_session.flush()
                            save_ip.device_id = new_dev.id

                    save_session.commit()
                    save_session.close()
                    ui.notify("Device type saved!", type="positive")

                ui.button("Save Type", on_click=save_device_type).props(
                    "color=primary size=sm"
                ).classes("mt-1")

            with ui.card().classes("w-full"):
                ui.label("Get an address").classes("text-lg font-semibold")
                if writer and networks:
                    free_address(networks, ip.network_id)
                else:
                    ui.label("Only admins can look for one.").classes("text-gray-500")

            render_custom_fields_for_entity(session, "ip", ip.id)

            render_tag_assignment(session, ip)

    session.close()
