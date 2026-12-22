"""UniFi Integration page — sync devices, clients, networks from UDM."""

from nicegui import run, ui

from app.database.db import get_session
from app.pages.job_status import job_status, start_job
from app.services.unifi_service import (
    is_configured,
    test_connection,
    sync_networks,
    sync_devices,
    sync_clients,
)
from app.pages.layout import page_layout
from config import UNIFI_BASE_URL, UNIFI_SITE_ID
from app.services.permissions import admin_only


def render_unifi():
    """Render the UniFi integration page."""
    page_layout()

    with ui.column().classes("page-container w-full"):
        ui.label("UniFi Integration").classes("text-3xl font-bold")
        ui.label(
            "Sync networks, devices, and clients from your UniFi controller."
        ).classes("text-gray-500 mb-4")

        ui.separator()

        # Connection status
        with ui.card().classes("w-full mt-4"):
            ui.label("Connection Status").classes("text-lg font-semibold mb-2")

            if not is_configured():
                ui.label(
                    "⚠️ UniFi integration not configured. Set UNIFI_API_KEY, "
                    "UNIFI_BASE_URL, and UNIFI_SITE_ID in your .env file."
                ).classes("text-orange")
                with ui.row().classes("gap-4 mt-2"):
                    ui.label(f"Base URL: {UNIFI_BASE_URL or '(not set)'}").classes("text-sm")
                    ui.label(f"Site ID: {UNIFI_SITE_ID or '(not set)'}").classes("text-sm")
            else:
                with ui.row().classes("gap-4 items-center"):
                    ui.label(f"Controller: {UNIFI_BASE_URL}").classes("text-sm")
                    ui.label(f"Site: {UNIFI_SITE_ID}").classes("text-sm font-mono")

                connection_status = ui.label("").classes("mt-2")

                @admin_only
                async def check_connection():
                    connection_status.text = "Testing connection..."
                    result = await run.io_bound(test_connection)
                    if result["success"]:
                        connection_status.text = (
                            f"✅ Connected! Found {result['sites']} site(s): "
                            f"{', '.join(result['site_names'])}"
                        )
                        connection_status.classes(remove="text-red", add="text-green")
                    else:
                        connection_status.text = f"❌ {result['error']}"
                        connection_status.classes(remove="text-green", add="text-red")

                ui.button("Test Connection", icon="wifi_find", on_click=check_connection).props(
                    "color=primary outline"
                )

        if not is_configured():
            return

        # Sync actions
        ui.separator().classes("my-4")
        ui.label("Sync Operations").classes("text-xl font-semibold mb-2")

        status = job_status(["unifi"])

        def networks_task():
            with get_session() as s:
                result = sync_networks(s)
            return f"Networks: {result['created']} created, {result['updated']} updated", result.get("errors", [])

        def devices_task():
            with get_session() as s:
                result = sync_devices(s)
            return f"Devices: {result['created']} created, {result['updated']} updated", result.get("errors", [])

        def clients_task():
            with get_session() as s:
                result = sync_clients(s)
            _announce({
                "scan_type": "unifi_client_sync",
                "hosts_found": result["created"] + result["updated"],
                "hosts_added": result["created"],
                "hosts_removed": result.get("marked_inactive", 0),
            })
            return (f"Clients: {result['created']} created, {result['updated']} updated, "
                    f"{result.get('marked_inactive', 0)} marked inactive, {result['skipped']} skipped",
                    result.get("errors", []))

        def everything_task():
            with get_session() as s:
                nets, devices, clients = sync_networks(s), sync_devices(s), sync_clients(s)
            _announce({
                "scan_type": "unifi_full_sync",
                "networks_created": nets["created"],
                "devices_created": devices["created"],
                "clients_created": clients["created"],
                "clients_inactive": clients.get("marked_inactive", 0),
            })
            errors = [e for r in (nets, devices, clients) for e in r.get("errors", [])]
            return (f"Full sync complete. Created {nets['created']} networks, {devices['created']} devices "
                    f"and {clients['created']} clients", errors)

        def sync_button(text, icon, label, task, props="color=primary"):
            @admin_only
            def click():
                start_job(status, "unifi", label, task)

            ui.button(text, icon=icon, on_click=click).props(props)

        with ui.row().classes("w-full gap-4 flex-wrap"):
            for title, help_text, text, icon, label, task in (
                ("Networks / VLANs", "Pull VLAN configurations and subnets from UniFi.",
                 "Sync Networks", "lan", "Syncing networks", networks_task),
                ("Network Devices", "Pull APs, switches, and gateways from UniFi.",
                 "Sync Devices", "router", "Syncing devices", devices_task),
                ("Active Clients", "Pull connected clients and their IPs from UniFi.",
                 "Sync Clients", "people", "Syncing clients", clients_task),
            ):
                with ui.card().classes("flex-1 min-w-[300px]"):
                    ui.label(title).classes("text-lg font-semibold")
                    ui.label(help_text).classes("text-sm text-gray-500 mb-2")
                    sync_button(text, icon, label, task)

        # Sync All button
        ui.separator().classes("my-4")
        sync_button("Sync Everything", "sync", "Running a full sync", everything_task, "color=primary size=lg")

        # Debug section — raw API data inspection
        ui.separator().classes("my-4")
        with ui.expansion("Debug: Raw API Data", icon="bug_report").classes("w-full"):
            debug_output = ui.column().classes("w-full")

            @admin_only
            async def show_raw_networks():
                from app.services.unifi_service import fetch_raw_networks
                debug_output.clear()
                with debug_output:
                    try:
                        raw = await run.io_bound(fetch_raw_networks)
                        ui.label(f"Got {len(raw)} networks from UniFi").classes("font-semibold")
                        for i, net in enumerate(raw[:5]):
                            ui.label(f"Network {i+1}: {net.get('name', '?')}").classes("font-semibold mt-2")
                            ui.code(str(net), language="json").classes("w-full text-xs")
                    except Exception as e:
                        ui.label(f"Error: {e}").classes("text-red")

            @admin_only
            async def show_raw_clients():
                from app.services.unifi_service import fetch_raw_clients
                debug_output.clear()
                with debug_output:
                    try:
                        raw = await run.io_bound(fetch_raw_clients)
                        ui.label(f"Got {len(raw)} clients from UniFi").classes("font-semibold")
                        for i, client in enumerate(raw[:5]):
                            ui.label(f"Client {i+1}: {client.get('name', client.get('hostname', client.get('mac', '?')))}").classes("font-semibold mt-2")
                            ui.code(str(client), language="json").classes("w-full text-xs")
                    except Exception as e:
                        ui.label(f"Error: {e}").classes("text-red")

            with ui.row().classes("gap-2"):
                ui.button("Show Raw Networks", on_click=show_raw_networks).props("flat size=sm")
                ui.button("Show Raw Clients", on_click=show_raw_clients).props("flat size=sm")


def _announce(payload: dict) -> None:
    """Fire the scan_complete webhooks; a failing webhook doesn't fail the sync."""
    try:
        from app.services.webhook_trigger_service import fire_event
        fire_event("scan_complete", payload)
    except Exception:
        pass
