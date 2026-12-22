"""Devices management page."""

from nicegui import ui

from app.database.db import get_session_direct as get_session
from app.models.device import Device, DeviceType
from app.models.tag import Tag
from app.models.ip_address import IPAddress, IPStatus
from app.models.network import Network
from app.models.uptime_monitor import MonitoredHost
from app.services.device_service import (
    create_device,
    get_all_devices,
    get_all_device_types,
    delete_device,
)
from app.utils.validators import is_valid_mac
from app.utils.formatters import format_mac
from app.pages.components import tag_chip, view_toggle
from app.pages.layout import page_layout


def render_devices(category: str = ""):
    """Render the devices management page, optionally filtered by category."""
    page_layout()

    session = get_session()

    # Category to device type mapping
    CATEGORY_MAP = {
        "ubiquiti": {"manufacturer": "Ubiquiti"},
        "unclassified": {"untyped": True},
    }

    category_label = "All Devices"
    if category:
        if category.startswith("type_"):
            # Direct type ID filter
            try:
                type_id = int(category.replace("type_", ""))
                from app.models.device import DeviceType as DT
                dt = session.query(DT).filter(DT.id == type_id).first()
                if dt:
                    category_label = dt.name
            except ValueError:
                pass
        elif category == "unclassified":
            category_label = "Unclassified Devices"
        elif category in CATEGORY_MAP:
            category_label = category.title()

    with ui.column().classes("page-container w-full"):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label(category_label).classes("text-3xl font-bold")
            with ui.row().classes("gap-2"):
                ui.button("Add Device", on_click=lambda: add_dialog.open()).props(
                    "color=primary icon=add"
                )
                ui.button("Delete All", on_click=lambda: confirm_delete_all_devices()).props(
                    "color=red icon=delete_sweep outline"
                )

        ui.separator().classes("my-4")

        # Filter controls
        device_types = get_all_device_types(session)
        type_options = {0: "All Types"}
        type_options.update({dt.id: dt.name for dt in device_types})

        all_tags = session.query(Tag).order_by(Tag.name).all()
        tag_options = {0: "All Tags"}
        tag_options.update({t.id: t.name for t in all_tags})

        networks = session.query(Network).order_by(Network.vlan_id, Network.name).all()
        network_options = {0: "All VLANs"}
        network_options.update({
            n.id: f"VLAN {n.vlan_id} - {n.name}" if n.vlan_id else n.name for n in networks
        })

        with ui.card().classes("w-full"):
            with ui.row().classes("w-full gap-3 items-center flex-wrap"):
                type_filter = ui.select(type_options, value=0, label="Device Type",
                                        on_change=lambda: refresh_devices()).props("dense outlined").classes("w-44")
                network_filter = ui.select(network_options, value=0, label="VLAN",
                                           on_change=lambda: refresh_devices()).props("dense outlined").classes("w-52")
                status_filter = ui.select(["Any status", "Online", "Offline"], value="Any status", label="Status",
                                          on_change=lambda: refresh_devices()).props("dense outlined").classes("w-36")
                tag_filter = ui.select(tag_options, value=0, label="Tag",
                                       on_change=lambda: refresh_devices()).props("dense outlined").classes("w-44")
                ui.space()
                view = view_toggle("device_view", [("Cards", "grid_view"), ("Table", "table_rows")],
                                   lambda name: (state.update(view=name), refresh_devices()))
        state = {"view": view}

        # Devices list
        devices_container = ui.column().classes("w-full gap-3")

        def refresh_devices():
            devices_container.clear()
            with devices_container:
                query = session.query(Device)

                # Apply category filter from URL
                if category:
                    if category.startswith("type_"):
                        try:
                            type_id = int(category.replace("type_", ""))
                            query = query.filter(Device.device_type_id == type_id)
                        except ValueError:
                            pass
                    elif category == "unclassified":
                        query = query.filter(Device.device_type_id.is_(None))
                    elif category in CATEGORY_MAP:
                        cat_config = CATEGORY_MAP[category]
                        if "manufacturer" in cat_config:
                            query = query.filter(Device.manufacturer.ilike(f"%{cat_config['manufacturer']}%"))
                        elif "untyped" in cat_config:
                            query = query.filter(Device.device_type_id.is_(None))

                # Apply UI filters
                if type_filter.value and type_filter.value != 0:
                    query = query.filter(Device.device_type_id == type_filter.value)
                if network_filter.value and network_filter.value != 0:
                    query = query.filter(Device.ip_addresses.any(IPAddress.network_id == network_filter.value))
                if tag_filter.value and tag_filter.value != 0:
                    query = query.filter(
                        Device.tags.any(Tag.id == tag_filter.value)
                    )
                devices = query.order_by(Device.name).all()
                if status_filter.value != "Any status":
                    devices = [d for d in devices if _status(d) == status_filter.value]

                ui.label(f"{len(devices)} device(s)").classes("text-sm text-gray-500")
                if not devices:
                    ui.label("No devices found.").classes("text-gray-500")
                    return

                services = _services(session)
                if state["view"] == "Table":
                    _device_table(devices, services, confirm_delete_device)
                    return
                with ui.element("div").classes("card-grid"):
                    for d in devices:
                        _device_card(d, services, confirm_delete_device)

        def confirm_delete_device(dev):
            with ui.dialog() as dlg, ui.card():
                ui.label(f"Delete device '{dev.name}'?").classes("text-lg font-semibold")
                with ui.row().classes("justify-end gap-2 mt-3"):
                    ui.button("Cancel", on_click=dlg.close).props("flat")
                    ui.button("Delete", on_click=lambda: (
                        delete_device(session, dev.id),
                        dlg.close(),
                        refresh_devices(),
                        ui.notify(f"Deleted {dev.name}", type="warning"),
                    )).props("color=red")
            dlg.open()

        def confirm_delete_all_devices():
            with ui.dialog() as dlg, ui.card():
                total = session.query(Device).count()
                ui.label(f"Delete ALL {total} devices?").classes("text-lg font-semibold")
                ui.label("This cannot be undone.").classes("text-sm text-red")
                with ui.row().classes("justify-end gap-2 mt-3"):
                    ui.button("Cancel", on_click=dlg.close).props("flat")
                    ui.button("Delete All", on_click=lambda: (
                        _delete_all_devices(),
                        dlg.close(),
                    )).props("color=red")
            dlg.open()

        def _delete_all_devices():
            count = session.query(Device).count()
            session.query(Device).delete()
            session.commit()
            refresh_devices()
            ui.notify(f"Deleted {count} devices", type="warning")

        refresh_devices()

    # Add device dialog
    with ui.dialog() as add_dialog, ui.card().classes("w-96"):
        ui.label("Add Device").classes("text-xl font-bold mb-2")

        dt_options = {dt.id: dt.name for dt in device_types}

        name_input = ui.input("Name *", placeholder="e.g. Office Printer").classes("w-full")
        type_select = ui.select(
            dt_options, label="Device Type"
        ).classes("w-full")
        manufacturer_input = ui.input("Manufacturer", placeholder="e.g. HP").classes("w-full")
        model_input = ui.input("Model", placeholder="e.g. LaserJet Pro").classes("w-full")
        serial_input = ui.input("Serial Number").classes("w-full")
        mac_input = ui.input("MAC Address", placeholder="AA:BB:CC:DD:EE:FF").classes("w-full")
        notes_input = ui.textarea("Notes").classes("w-full")

        def save_device():
            if not name_input.value:
                ui.notify("Name is required", type="warning")
                return
            if mac_input.value and not is_valid_mac(mac_input.value):
                ui.notify("Invalid MAC address format", type="negative")
                return

            try:
                create_device(
                    session,
                    name=name_input.value,
                    device_type_id=type_select.value,
                    manufacturer=manufacturer_input.value or None,
                    model=model_input.value or None,
                    serial_number=serial_input.value or None,
                    mac_address=mac_input.value or None,
                    notes=notes_input.value or None,
                )
                ui.notify("Device added!", type="positive")
                add_dialog.close()
                refresh_devices()
            except Exception as e:
                ui.notify(f"Error: {e}", type="negative")

        with ui.row().classes("justify-end gap-2 mt-2"):
            ui.button("Cancel", on_click=add_dialog.close).props("flat")
            ui.button("Save", on_click=save_device).props("color=primary")

    session.close()


def _status(device) -> str | None:
    """Online if any of its addresses is active, Offline if it only has inactive ones."""
    statuses = {ip.status for ip in device.ip_addresses}
    if IPStatus.ACTIVE in statuses:
        return "Online"
    if IPStatus.INACTIVE in statuses:
        return "Offline"
    return None


def _services(session) -> dict[str, list]:
    """Services known from the port monitor, by host address."""
    monitors = session.query(MonitoredHost).filter(
        MonitoredHost.monitor_type == "port", MonitoredHost.port.isnot(None)
    ).order_by(MonitoredHost.port).all()
    services: dict[str, list] = {}
    for m in monitors:
        services.setdefault(m.ip_address, []).append((m.name, m.ip_address, m.port))
    return services


def _device_services(device, services) -> list:
    return [s for ip in device.ip_addresses for s in services.get(ip.address, [])]


def _service_link(name: str, address: str, port: int):
    scheme = "https" if port in (443, 5001, 8006, 8443, 9443) else "http"
    host = f"[{address}]" if ":" in address else address
    with ui.link(target=f"{scheme}://{host}:{port}", new_tab=True).classes("font-mono text-sm") \
            .props('rel="noopener noreferrer"'):
        ui.label(f"{address}:{port}")


def _status_label(device):
    state = _status(device)
    if not state:
        return
    colour, icon = ("text-green", "check_circle") if state == "Online" else ("text-red", "cancel")
    with ui.row().classes(f"items-center gap-1 no-wrap {colour}"):
        ui.icon(icon)
        ui.label(state).classes("text-xs font-semibold")


def _icon(device) -> str:
    return device.device_type.icon if device.device_type and device.device_type.icon else "devices_other"


def _device_card(d, services, on_delete):
    with ui.card().classes("w-full min-w-0"):
        with ui.row().classes("w-full items-start justify-between no-wrap"):
            with ui.row().classes("items-center gap-2 no-wrap min-w-0"):
                ui.icon(_icon(d)).classes("text-2xl text-gray-500")
                ui.link(d.name, f"/devices/{d.id}").classes("font-semibold truncate")
            _status_label(d)
        with ui.row().classes("gap-1 items-center"):
            if d.device_type:
                ui.badge(d.device_type.name).props("color=grey outline")
            for vlan in sorted({ip.network.vlan_id for ip in d.ip_addresses if ip.network and ip.network.vlan_id}):
                ui.badge(f"VLAN {vlan}").props("color=blue outline")
            for tag in d.tags:
                tag_chip(tag)
        for ip in d.ip_addresses[:3]:
            ui.label(ip.address).classes("font-mono text-sm text-gray-500")
        if len(d.ip_addresses) > 3:
            ui.label(f"+{len(d.ip_addresses) - 3} more").classes("text-xs text-gray-500")
        info = " · ".join(x for x in (d.manufacturer, d.model) if x)
        if info:
            ui.label(info).classes("text-sm text-gray-500")
        for name, address, port in _device_services(d, services):
            with ui.row().classes("w-full justify-between items-center border-t pt-1"):
                ui.label(name).classes("text-sm")
                _service_link(name, address, port)
        with ui.row().classes("w-full justify-end mt-auto"):
            ui.button(icon="delete", on_click=lambda dev=d: on_delete(dev)) \
                .props('flat round dense color=red aria-label="Delete"')


def _device_table(devices, services, on_delete):
    with ui.card().classes("w-full"):
        with ui.element("div").classes("w-full overflow-x-auto"):
            with ui.element("table").classes("data-table"):
                with ui.element("tr"):
                    for heading in ("Device", "Status", "Type", "IP addresses", "Make and model", "Services", ""):
                        with ui.element("th"):
                            ui.label(heading)
                for d in devices:
                    with ui.element("tr"):
                        with ui.element("td"):
                            ui.link(d.name, f"/devices/{d.id}").classes("font-semibold")
                            if d.tags:
                                with ui.row().classes("gap-1"):
                                    for tag in d.tags:
                                        tag_chip(tag)
                        with ui.element("td"):
                            _status_label(d)
                        with ui.element("td"):
                            ui.label(d.device_type.name if d.device_type else "—")
                        with ui.element("td"):
                            for ip in d.ip_addresses:
                                ui.label(ip.address).classes("font-mono whitespace-nowrap")
                        with ui.element("td"):
                            ui.label(" · ".join(x for x in (d.manufacturer, d.model) if x) or "—")
                        with ui.element("td"):
                            for name, address, port in _device_services(d, services):
                                with ui.row().classes("items-center gap-2 no-wrap"):
                                    ui.label(name)
                                    _service_link(name, address, port)
                        with ui.element("td"):
                            ui.button(icon="delete", on_click=lambda dev=d: on_delete(dev)) \
                                .props('flat round dense color=red aria-label="Delete"')
