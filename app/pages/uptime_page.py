"""Uptime Monitoring page — manage monitored hosts and view status."""

from nicegui import run, ui

from app.database.db import get_session_direct as get_session
from app.services.uptime_service import (
    add_monitor,
    remove_monitor,
    update_monitor,
    get_all_monitors,
    check_host,
)
from app.services.oui_service import lookup_manufacturer
from app.pages.layout import page_layout
from app.services.permissions import admin_only, can_write
from app.services.retention_service import KEEP_OPTIONS, count_older, get_keep_days, last_result, set_keep_days
from app.utils.formatters import format_timestamp


def _retention(session) -> None:
    """How long ping results stay in the database. Archiving happens at night, not here."""
    saved = {"days": get_keep_days(session)}

    def explain() -> str:
        if not saved["days"]:
            return "Nothing is archived."
        return f"Results older than {KEEP_OPTIONS[saved['days']]} move to the archive every night at 03:30."

    @admin_only
    def save(days: int) -> None:
        with get_session() as own:
            set_keep_days(own, days)
        saved["days"] = days
        note.set_text(explain())
        ui.notify("Saved", type="positive")

    async def changed() -> None:
        days = choice.value
        if days == saved["days"]:
            return
        if not can_write():
            choice.value = saved["days"]
            return
        old = await run.io_bound(count_older, days)
        if old:
            with ui.dialog() as dialog, ui.card():
                ui.label(f"Keep {KEEP_OPTIONS[days]} in the database?").classes("text-lg font-semibold")
                ui.label(f"{old:,} older results will move from the database to zipped files in the archive folder "
                         "tonight at 03:30, and older ones every night after that. They can't be moved back.").classes("text-sm")
                ui.label("You can still see them under History on each monitor's page.").classes("text-sm")
                with ui.row().classes("justify-end gap-2 mt-3"):
                    ui.button("Not now", on_click=lambda: dialog.submit(False)).props("flat")
                    ui.button("Archive older results", on_click=lambda: dialog.submit(True)).props("color=primary")
            agreed = await dialog
            dialog.delete()
            if not agreed:
                choice.value = saved["days"]
                return
        save(days)

    with ui.card().classes("w-full mt-6"):
        with ui.row().classes("items-center gap-4"):
            choice = ui.select(KEEP_OPTIONS, value=saved["days"], label="Keep in the database for",
                               on_change=changed).classes("w-48")
            choice.set_enabled(can_write())
            note = ui.label(explain()).classes("text-sm text-gray-500")
        ui.label("Ping and port monitor results. Archived ones stay visible under History on each monitor's page.").classes(
            "text-xs text-gray-500")
        if result := last_result(session):
            ui.label(result).classes(f"text-xs {'text-red' if 'stopped after' in result else 'text-gray-500'}")


def render_uptime():
    """Render the uptime monitoring page."""
    page_layout()

    session = get_session()

    with ui.column().classes("page-container w-full"):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label("Uptime Monitoring").classes("text-3xl font-bold")
            ui.button("Add Host", icon="add", on_click=lambda: add_dialog.open()).props(
                "color=primary"
            )

        ui.label("Monitor critical hosts — get alerted when they go down.").classes(
            "text-gray-500 mb-4"
        )

        ui.separator()

        # Status overview
        monitors_container = ui.column().classes("w-full mt-4 gap-3")

        # Filter state: None = show all, "up" = only up, "down" = only down
        active_filter = {"status": None}

        def set_filter(status: str | None):
            """Toggle filter — clicking the same badge again clears it."""
            if active_filter["status"] == status:
                active_filter["status"] = None
            else:
                active_filter["status"] = status
            refresh_monitors()

        def refresh_monitors():
            monitors_container.clear()
            all_monitors = get_all_monitors(session)
            # Only show ping monitors on this page
            monitors = [m for m in all_monitors if (getattr(m, 'monitor_type', 'ping') or 'ping') == 'ping']
            with monitors_container:
                if not monitors:
                    ui.label("No hosts being monitored. Click 'Add Host' to start.").classes(
                        "text-gray-500 italic"
                    )
                    return

                # Summary
                up_count = sum(1 for m in monitors if m.current_status == "up")
                down_count = sum(1 for m in monitors if m.current_status == "down")
                unknown_count = sum(1 for m in monitors if m.current_status == "unknown")

                with ui.row().classes("gap-4 mb-4 items-center"):
                    # Up badge — clickable filter
                    up_badge = ui.badge(f"🟢 {up_count} Up").props("color=green")
                    up_badge.classes("cursor-pointer")
                    if active_filter["status"] == "up":
                        up_badge.props("outline")
                    up_badge.on("click", lambda: set_filter("up"))
                    up_badge.tooltip("Click to filter — show only UP hosts")

                    # Down badge — clickable filter
                    if down_count:
                        down_badge = ui.badge(f"🔴 {down_count} Down").props("color=red")
                        down_badge.classes("cursor-pointer")
                        if active_filter["status"] == "down":
                            down_badge.props("outline")
                        down_badge.on("click", lambda: set_filter("down"))
                        down_badge.tooltip("Click to filter — show only DOWN hosts")

                    if unknown_count:
                        ui.badge(f"⚪ {unknown_count} Unknown").props("color=gray")

                    # Show active filter indicator
                    if active_filter["status"]:
                        ui.label(
                            f"Showing: {active_filter['status'].upper()} only"
                        ).classes("text-sm text-gray-500 italic ml-2")
                        ui.button(
                            "Show All", on_click=lambda: set_filter(None)
                        ).props("flat dense size=sm color=primary")

                # Apply filter
                filtered = monitors
                if active_filter["status"]:
                    filtered = [m for m in monitors if m.current_status == active_filter["status"]]

                if not filtered:
                    ui.label(
                        f"No hosts with status '{active_filter['status'].upper()}'."
                    ).classes("text-gray-500 italic")
                    return

                # Host cards
                for host in filtered:
                    status_color = {"up": "green", "down": "red", "unknown": "gray"}.get(
                        host.current_status, "gray"
                    )
                    status_icon = {"up": "check_circle", "down": "cancel", "unknown": "help"}.get(
                        host.current_status, "help"
                    )

                    with ui.card().classes("w-full"):
                        with ui.row().classes("w-full items-center justify-between"):
                            with ui.row().classes("items-center gap-3 cursor-pointer").on(
                                "click", lambda h=host: ui.navigate.to(f"/uptime/{h.id}")
                            ):
                                ui.icon(status_icon).classes(f"text-2xl text-{status_color}")
                                with ui.column().classes("gap-0"):
                                    ui.label(host.name).classes("font-semibold text-lg")
                                    ui.label(host.ip_address).classes("text-sm font-mono text-gray-500")
                                ui.badge(host.current_status.upper()).props(f"color={status_color}")
                                ui.badge(f"{host.uptime_percent}% uptime").props("color=blue outline")

                            with ui.row().classes("items-center gap-4"):
                                ui.label(f"Checks: {host.total_checks}").classes("text-xs text-gray-400")
                                ui.label(
                                    f"Last: {format_timestamp(host.last_check, '%H:%M:%S') if host.last_check else 'Never'}"
                                ).classes("text-xs text-gray-400")
                                monitor_type = getattr(host, 'monitor_type', 'ping') or 'ping'
                                if monitor_type == "port" and getattr(host, 'port', None):
                                    ui.badge(f":{host.port}").props("color=teal outline").classes("text-xs")
                                ui.label(f"Every {host.check_interval}s").classes("text-xs text-gray-400")

                                # Quick check button
                                @admin_only
                                def do_quick_check(h=host):
                                    is_up, latency = check_host(h.ip_address)
                                    status = "UP" if is_up else "DOWN"
                                    lat_str = f" ({latency:.1f}ms)" if latency else ""
                                    ui.notify(f"{h.name}: {status}{lat_str}", type="positive" if is_up else "negative")

                                ui.button(icon="refresh", on_click=do_quick_check).props(
                                    "flat round size=sm"
                                ).tooltip("Quick check now")

                                ui.button(
                                    icon="edit",
                                    on_click=lambda h=host: open_edit_dialog(h),
                                ).props("flat round size=sm color=blue").tooltip("Edit monitor")

                                ui.button(
                                    icon="delete",
                                    on_click=lambda h=host: confirm_remove(h),
                                ).props("flat round size=sm color=red")

        def open_edit_dialog(host):
            with ui.dialog() as edit_dlg, ui.card().classes("w-[450px]"):
                ui.label(f"Edit Monitor: {host.name}").classes("text-xl font-bold mb-2")
                edit_name = ui.input("Name *", value=host.name).classes("w-full")
                edit_ip = ui.input("IP Address *", value=host.ip_address).classes("w-full")
                edit_interval = ui.select(
                    {20: "20 seconds", 30: "30 seconds", 60: "60 seconds", 120: "2 minutes", 300: "5 minutes", 600: "10 minutes"},
                    value=host.check_interval, label="Heartbeat Interval",
                ).classes("w-full")
                edit_retries = ui.select(
                    {1: "1 retry", 2: "2 retries", 3: "3 retries", 4: "4 retries", 5: "5 retries"},
                    value=getattr(host, 'max_retries', 3) or 3, label="Retries before Alert",
                ).classes("w-full")
                edit_retry_interval = ui.select(
                    {5: "5 seconds", 10: "10 seconds", 20: "20 seconds", 30: "30 seconds", 60: "60 seconds"},
                    value=getattr(host, 'retry_interval', 30) or 30, label="Retry Interval",
                ).classes("w-full")
                edit_enabled = ui.switch("Enabled", value=host.is_enabled)

                def save_edit():
                    if not edit_name.value or not edit_ip.value:
                        ui.notify("Name and IP are required", type="warning")
                        return
                    update_monitor(
                        session,
                        host.id,
                        name=edit_name.value.strip(),
                        ip_address=edit_ip.value.strip(),
                        check_interval=edit_interval.value,
                        is_enabled=edit_enabled.value,
                        max_retries=edit_retries.value,
                        retry_interval=edit_retry_interval.value,
                    )
                    ui.notify(f"Updated '{edit_name.value}'", type="positive")
                    edit_dlg.close()
                    refresh_monitors()

                with ui.row().classes("justify-end gap-2 mt-2"):
                    ui.button("Cancel", on_click=edit_dlg.close).props("flat")
                    ui.button("Save", on_click=save_edit).props("color=primary")
            edit_dlg.open()

        def confirm_remove(host):
            with ui.dialog() as dlg, ui.card():
                ui.label(f"Stop monitoring '{host.name}' ({host.ip_address})?").classes("text-lg")
                with ui.row().classes("justify-end gap-2 mt-2"):
                    ui.button("Cancel", on_click=dlg.close).props("flat")
                    ui.button("Remove", on_click=lambda: (
                        remove_monitor(session, host.id),
                        dlg.close(),
                        refresh_monitors(),
                        ui.notify("Monitor removed", type="warning"),
                    )).props("color=red")
            dlg.open()

        refresh_monitors()
        _retention(session)

    # Add host dialog (ping only)
    with ui.dialog() as add_dialog, ui.card().classes("w-[450px]"):
        ui.label("Add Monitored Host (Ping)").classes("text-xl font-bold mb-2")
        add_name = ui.input("Name *", placeholder="e.g. Main Server").classes("w-full")
        add_ip = ui.input("IP Address *", placeholder="192.168.2.5").classes("w-full")

        # Preset selector
        ui.label("Monitoring Profile").classes("text-sm font-semibold mt-2")
        PRESETS = {
            "standard": {"label": "Standard / Internal Devices", "interval": 60, "retries": 3, "retry_interval": 30},
            "critical": {"label": "Critical Infrastructure", "interval": 30, "retries": 2, "retry_interval": 10},
            "iot": {"label": "Non-Critical / IoT Devices", "interval": 300, "retries": 3, "retry_interval": 60},
            "custom": {"label": "Custom", "interval": 60, "retries": 3, "retry_interval": 30},
        }
        preset_options = {k: v["label"] for k, v in PRESETS.items()}
        add_preset = ui.select(preset_options, value="standard", label="Profile").classes("w-full")

        # Custom fields (shown/hidden based on preset)
        with ui.column().classes("w-full gap-2") as custom_fields_add:
            add_interval = ui.select(
                {20: "20 seconds", 30: "30 seconds", 60: "60 seconds", 120: "2 minutes", 300: "5 minutes", 600: "10 minutes"},
                value=60, label="Heartbeat Interval",
            ).classes("w-full")
            add_retries = ui.select(
                {1: "1 retry", 2: "2 retries", 3: "3 retries", 4: "4 retries", 5: "5 retries"},
                value=3, label="Retries before Alert",
            ).classes("w-full")
            add_retry_interval = ui.select(
                {5: "5 seconds", 10: "10 seconds", 20: "20 seconds", 30: "30 seconds", 60: "60 seconds"},
                value=30, label="Retry Interval",
            ).classes("w-full")

        def on_preset_change():
            preset = PRESETS.get(add_preset.value, PRESETS["standard"])
            if add_preset.value != "custom":
                add_interval.value = preset["interval"]
                add_retries.value = preset["retries"]
                add_retry_interval.value = preset["retry_interval"]
            custom_fields_add.visible = (add_preset.value == "custom")

        add_preset.on("update:model-value", lambda: on_preset_change())
        custom_fields_add.visible = False

        # Info label
        with ui.row().classes("w-full mt-2 gap-2"):
            ui.icon("info").classes("text-blue text-sm")
            add_info_label = ui.label("").classes("text-xs text-gray-500")

        def update_info_label():
            preset = PRESETS.get(add_preset.value, PRESETS["standard"])
            if add_preset.value == "custom":
                interval = add_interval.value
                retries = add_retries.value
                retry_int = add_retry_interval.value
            else:
                interval = preset["interval"]
                retries = preset["retries"]
                retry_int = preset["retry_interval"]
            time_to_alert = retries * retry_int
            add_info_label.text = f"Ping · Every {interval}s · {retries} retries @ {retry_int}s · ~{time_to_alert}s to alert"

        add_preset.on("update:model-value", lambda: update_info_label())
        add_interval.on("update:model-value", lambda: update_info_label())
        add_retries.on("update:model-value", lambda: update_info_label())
        add_retry_interval.on("update:model-value", lambda: update_info_label())
        update_info_label()

        def save_new_monitor():
            if not add_name.value or not add_ip.value:
                ui.notify("Name and IP are required", type="warning")
                return
            # Check for duplicate ping monitor on same IP
            from app.models.uptime_monitor import MonitoredHost as MH
            existing = session.query(MH).filter_by(
                ip_address=add_ip.value.strip(), monitor_type="ping"
            ).first()
            if existing:
                ui.notify("This IP already has a ping monitor", type="negative")
                return

            preset = PRESETS.get(add_preset.value, PRESETS["standard"])
            if add_preset.value == "custom":
                interval = add_interval.value
                retries = add_retries.value
                retry_int = add_retry_interval.value
            else:
                interval = preset["interval"]
                retries = preset["retries"]
                retry_int = preset["retry_interval"]

            add_monitor(session, add_ip.value.strip(), add_name.value.strip(),
                       check_interval=interval, max_retries=retries, retry_interval=retry_int,
                       monitor_type="ping", port=None)
            ui.notify("Monitor added!", type="positive")
            add_dialog.close()
            refresh_monitors()

        with ui.row().classes("justify-end gap-2 mt-2"):
            ui.button("Cancel", on_click=add_dialog.close).props("flat")
            ui.button("Save", on_click=save_new_monitor).props("color=primary")

    session.close()
