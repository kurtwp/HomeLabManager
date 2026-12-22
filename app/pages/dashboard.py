"""Home page: what needs you, how full each network is, and what changed."""

from datetime import timezone

from nicegui import ui

from app.database.db import get_session
from app.models.ip_address import AssignmentType, IPAddress
from app.models.device import Device
from app.models.uptime_monitor import MonitoredHost
from app.pages.address_cards import get_address_dialog
from app.pages.components import bar
from app.pages.job_status import job_status, start_job
from app.pages.layout import page_layout
from app.pages.networks import scan_work
from app.services import attention_service as attention
from app.services import drift_service as drift
from app.services.device_service import create_device, get_all_device_types
from app.services.ip_service import create_ip
from app.services.mac_watchlist_service import add_known_mac
from app.services.network_service import get_all_networks, get_network_utilization
from app.services.permissions import admin_only, can_write
from app.services.wol_service import send_wol

SHOWN = 12  # rows before "show all"


def render_dashboard():
    """Render the home page. Reads the database only."""
    page_layout()
    writer = can_write()
    show_all = {"on": False}

    with get_session() as session:
        networks = [(n.id, n.name, n.cidr) for n in get_all_networks(session)]
        device_types = {dt.id: dt.name for dt in get_all_device_types(session)}

    @admin_only
    def scan_all():
        for network_id, name, _ in networks:
            start_job(status, f"scan:{network_id}", f"Scanning {name}", scan_work(network_id, name))

    @admin_only
    def wake(mac: str):
        sent = send_wol(mac)
        ui.notify("Wake-on-LAN packet sent" if sent else "The wake packet could not be sent",
                  type="positive" if sent else "negative")

    @admin_only
    def ignore(finding):
        with get_session() as session:
            drift.ignore(session, finding)
        content.refresh()

    @admin_only
    def same_machine(shared):
        with get_session() as session:
            attention.accept_shared_mac(session, shared)
        content.refresh()

    @admin_only
    def trust(mac: str):
        with ui.dialog() as dialog, ui.card().classes("w-80"):
            ui.label("Name and trust this device").classes("text-lg font-semibold")
            ui.label(mac).classes("font-mono text-sm")
            name = ui.input("Name").classes("w-full")

            @admin_only
            def save():
                if not (name.value or "").strip():
                    ui.notify("Give it a name", type="warning")
                    return
                with get_session() as session:
                    add_known_mac(session, mac, name.value.strip())
                dialog.close()
                content.refresh()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dialog.close).props("flat no-caps")
                ui.button("Trust", on_click=save).props("color=primary no-caps")
        dialog.open()

    def get_address():
        with dialogs:  # outside the list, which redraws itself
            get_address_dialog([(i, f"{name} ({cidr})") for i, name, cidr in networks], networks[0][0])

    def toggle_all():
        show_all["on"] = not show_all["on"]
        content.refresh()

    with ui.column().classes("page-container w-full gap-4"):
        status_area = ui.column().classes("w-full gap-2")

        @ui.refreshable
        def content():
            now = attention.utcnow()
            with get_session() as session:
                items = attention.needs_attention(session, now)
                changes = attention.recent_changes(session, now)
                checked = attention.last_check(session)
                usage = [(network_id, name, cidr, get_network_utilization(session, network_id))
                         for network_id, name, cidr in networks]
                addresses = session.query(IPAddress).count()
                devices = session.query(Device).count()
                monitors = session.query(MonitoredHost).filter(MonitoredHost.is_enabled == True)  # noqa: E712
                up = monitors.filter(MonitoredHost.current_status == "up").count()
                watched = monitors.count()

            with ui.row().classes("w-full items-center justify-between gap-2"):
                with ui.column().classes("gap-0"):
                    count = len(items)
                    headline = "Nothing needs you" if not count else \
                        f"{count} {'thing needs' if count == 1 else 'things need'} you"
                    ui.label(headline).classes("text-3xl font-bold")
                    ui.label(f"Network last checked {attention.ago(checked, now)}." if checked
                             else "The network has not been checked yet.").classes("text-sm text-gray-500")
                if writer and networks:
                    with ui.row().classes("gap-2"):
                        ui.button("Scan now", icon="radar", on_click=scan_all).props("outline no-caps")
                        ui.button("Get an address", on_click=get_address).props("color=primary no-caps")

            with ui.card().classes("w-full gap-0"):
                ui.label("Needs attention").classes("text-lg font-semibold mb-2")
                if not items:
                    ui.label("Nothing from monitors, scans, certificates or records.").classes("text-gray-500")
                for item in items if show_all["on"] else items[:SHOWN]:
                    _item(item)
                if len(items) > SHOWN:
                    ui.button("Show fewer" if show_all["on"] else f"Show all {len(items)}",
                              on_click=toggle_all).props("flat dense no-caps")

            if usage:
                with ui.element("div").classes("card-grid"):
                    for network_id, name, cidr, util in usage:
                        with ui.link(target=f"/networks/{network_id}").classes("subnet-card"):
                            with ui.row().classes("w-full items-center justify-between no-wrap"):
                                ui.label(name).classes("font-semibold")
                                ui.label(cidr).classes("font-mono text-xs")
                            bar(util.get("utilization_percent", 0), f"{name} utilization")
                            ui.label(f"{util.get('used', 0)} used, {util.get('free', 0)} free") \
                                .classes("text-xs text-gray-500")

            with ui.card().classes("w-full gap-1"):
                ui.label("Changed in the last 24 hours").classes("text-lg font-semibold")
                if not changes:
                    ui.label("No changes recorded.").classes("text-gray-500")
                for change in changes:
                    with ui.row().classes("w-full items-center gap-3 no-wrap"):
                        ui.label(_clock(change.when, now)).classes("font-mono text-xs w-24")
                        if change.link:
                            ui.link(change.text, change.link)
                        else:
                            ui.label(change.text)
                ui.link("All history", "/history").classes("text-sm")

            with ui.row().classes("w-full gap-4 text-sm"):
                ui.link(f"Networks: {len(networks)}", "/networks")
                ui.link(f"Addresses: {addresses}", "/ips")
                ui.link(f"Devices: {devices}", "/devices")
                ui.link(f"Monitors up: {up} of {watched}", "/uptime")

        def _item(item):
            with ui.element("div").classes("attention-row"):
                ui.label(item.label).classes(f"attention-badge {item.colour}")
                with ui.column().classes("gap-0 min-w-0"):
                    ui.label(item.title)
                    if item.detail:
                        ui.label(item.detail).classes("text-xs text-gray-500")
                with ui.row().classes("gap-1 justify-end no-wrap"):
                    if writer and item.wake_mac:
                        ui.button("Wake", on_click=lambda m=item.wake_mac: wake(m)).props("flat dense no-caps")
                    if writer and item.finding and item.kind == "new":
                        ui.button("Keep", on_click=lambda f=item.finding: ignore(f)).props("flat dense no-caps")
                    if writer and item.shared:
                        ui.button("That's one machine", on_click=lambda s=item.shared: same_machine(s)) \
                            .props("flat dense no-caps")
                    if writer and item.mac:
                        ui.button("Name and trust", on_click=lambda m=item.mac: _open_trust(m)) \
                            .props("flat dense no-caps")
                    ui.button(item.link_label, on_click=lambda to=item.link: ui.navigate.to(to)) \
                        .props("outline dense no-caps").classes("px-3")

        def _open_trust(mac):
            with dialogs:  # outside the list, which redraws itself
                trust(mac)

        with status_area:
            status = job_status([f"scan:{network_id}" for network_id, _, _ in networks],
                                on_done=content.refresh)
        content()
        ui.timer(60, content.refresh)

        if writer:
            with ui.expansion("Quick add", icon="add").classes("w-full"):
                net_options = {network_id: f"{name} ({cidr})" for network_id, name, cidr in networks}
                dt_options = device_types

                with ui.row().classes("w-full gap-4 flex-wrap"):
                    # Quick-add IP
                    with ui.card().classes("flex-1 min-w-[350px]"):
                        ui.label("Add IP Address").classes("text-md font-semibold mb-2")
                        qa_ip_addr = ui.input("IP Address", placeholder="192.168.1.100").classes("w-full")
                        qa_ip_net = ui.select(net_options, label="Network").classes("w-full")
                        qa_ip_host = ui.input("Hostname (optional)").classes("w-full")
                        qa_ip_type = ui.select(
                            {t.value: t.value.upper() for t in AssignmentType},
                            value="static", label="Type"
                        ).classes("w-full")

                        @admin_only
                        def quick_add_ip():
                            if not qa_ip_addr.value or not qa_ip_net.value:
                                ui.notify("IP and network required", type="warning")
                                return
                            try:
                                with get_session() as s:
                                    create_ip(
                                        s,
                                        address=qa_ip_addr.value,
                                        network_id=qa_ip_net.value,
                                        hostname=qa_ip_host.value or None,
                                        assignment_type=AssignmentType(qa_ip_type.value),
                                    )
                                ui.notify(f"Added {qa_ip_addr.value}", type="positive")
                                qa_ip_addr.value = ""
                                qa_ip_host.value = ""
                                content.refresh()
                            except Exception as e:
                                ui.notify(f"Error: {e}", type="negative")

                        ui.button("Add IP", on_click=quick_add_ip).props("color=primary dense")

                    # Quick-add Device
                    with ui.card().classes("flex-1 min-w-[350px]"):
                        ui.label("Add Device").classes("text-md font-semibold mb-2")
                        qa_dev_name = ui.input("Device Name", placeholder="My Server").classes("w-full")
                        qa_dev_type = ui.select(dt_options, label="Type").classes("w-full")
                        qa_dev_mac = ui.input("MAC Address (optional)", placeholder="AA:BB:CC:DD:EE:FF").classes("w-full")

                        @admin_only
                        def quick_add_device():
                            if not qa_dev_name.value:
                                ui.notify("Name is required", type="warning")
                                return
                            try:
                                with get_session() as s:
                                    create_device(
                                        s,
                                        name=qa_dev_name.value,
                                        device_type_id=qa_dev_type.value,
                                        mac_address=qa_dev_mac.value or None,
                                    )
                                ui.notify(f"Added {qa_dev_name.value}", type="positive")
                                qa_dev_name.value = ""
                                qa_dev_mac.value = ""
                                content.refresh()
                            except Exception as e:
                                ui.notify(f"Error: {e}", type="negative")

                        ui.button("Add Device", on_click=quick_add_device).props("color=primary dense")


        dialogs = ui.column()  # last, so it adds no space above the headline


def _clock(moment, now) -> str:
    """A stored UTC time as the server's local clock shows it."""
    local = moment.replace(tzinfo=timezone.utc).astimezone()
    today = now.replace(tzinfo=timezone.utc).astimezone().date()
    return f"{local:%H:%M}" if local.date() == today else f"Yesterday {local:%H:%M}"
