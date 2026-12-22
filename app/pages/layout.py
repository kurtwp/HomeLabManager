"""Shared page layout with navigation."""

from nicegui import ui

from app.services.permissions import can_write


def is_admin() -> bool:
    """Check if the current user has admin role."""
    from nicegui import app
    return app.storage.user.get("role") == "admin"


def page_layout(title: str = "Home Lab Manager"):
    """Create the shared navigation layout. Call at the top of each page function."""
    from nicegui import app
    from app.services.auth_service import is_auth_enabled

    # Auth check — redirect to login if auth is enabled and user not authenticated
    if is_auth_enabled() and not app.storage.user.get("authenticated"):
        ui.navigate.to("/login")
        return

    admin = can_write()  # viewers don't see links to admin-only pages

    # Persist dark mode preference per user using NiceGUI's storage
    is_dark = app.storage.user.get("dark_mode", True)
    dark = ui.dark_mode(is_dark)

    # Prevent white flash in Firefox — set background on <html> before page renders
    bg_color = "#1a1a2e" if is_dark else "#f5f5f5"
    ui.add_head_html(f'<style>html{{background:{bg_color};transition:none}}</style>')

    ui.add_css("""
        .nav-link { color: white !important; text-decoration: none; font-size: 1.1rem; font-weight: 400; }
        .nav-link:hover { opacity: 0.8; }
        .page-container { padding: 24px; max-width: 1400px; margin: 0 auto; animation: fadeIn 0.15s ease-in; }
        body.body--dark .q-card { background: #1e1e1e; }
        body.body--dark .q-table { background: #1e1e1e; }
        body.body--dark { background: #1a1a2e; }
        body.body--light { background: #f5f5f5; }
        .q-btn--flat.nav-btn { font-size: 1.1rem !important; font-weight: 400 !important; text-transform: none !important; }
        @keyframes fadeIn { from { opacity: 0; } to { opacity: 1; } }
    """)

    with ui.header().classes("bg-primary items-center justify-between px-6 py-3"):
        with ui.row().classes("items-center gap-4"):
            ui.icon("lan").classes("text-3xl")
            ui.link("Home Lab Manager", "/").classes("nav-link text-2xl font-bold")

        with ui.row().classes("items-center gap-4"):
            ui.link("Dashboard", "/").classes("nav-link")
            ui.link("Networks", "/networks").classes("nav-link")

            # Discovery dropdown (UniFi, SNMP, Nmap, Ping, Scheduler)
            with ui.button("Discovery").props("flat color=white no-caps").classes("nav-btn"):
                with ui.menu():
                    if admin:
                        ui.menu_item("UniFi Sync (Local)", lambda: ui.navigate.to("/unifi"))
                    ui.menu_item("Site Manager (Cloud)", lambda: ui.navigate.to("/site-manager"))
                    ui.separator()
                    ui.menu_item("Firewall Rules", lambda: ui.navigate.to("/firewall"))
                    ui.menu_item("DHCP Leases", lambda: ui.navigate.to("/dhcp-leases"))
                    ui.separator()
                    if admin:
                        ui.menu_item("SNMP Discovery", lambda: ui.navigate.to("/snmp"))
                    if admin:
                        ui.menu_item("Nmap Scanner", lambda: ui.navigate.to("/nmap"))
                    if admin:
                        ui.menu_item("Ping Scan", lambda: ui.navigate.to("/ping-scan"))
                    ui.separator()
                    ui.menu_item("Scheduled Scans", lambda: ui.navigate.to("/scheduler"))

            # Monitor dropdown
            with ui.button("Monitor").props("flat color=white no-caps").classes("nav-btn"):
                with ui.menu():
                    ui.menu_item("Uptime Monitor", lambda: ui.navigate.to("/uptime"))
                    ui.menu_item("Port Monitor", lambda: ui.navigate.to("/port-monitor"))
                    ui.menu_item("SSL Certificates", lambda: ui.navigate.to("/ssl-tracker"))
                    ui.menu_item("Domain Tracker", lambda: ui.navigate.to("/domain-tracker"))
                    ui.menu_item("Firmware Tracker", lambda: ui.navigate.to("/firmware"))

            # Devices dropdown — dynamically shows types that have devices
            with ui.button("Devices").props("flat color=white no-caps").classes("nav-btn"):
                with ui.menu():
                    ui.menu_item("All Devices", lambda: ui.navigate.to("/devices"))
                    ui.separator()

                    from app.database.db import get_session
                    from app.services.device_service import get_device_type_counts
                    with get_session() as _s:
                        _types_with_counts, _untyped = get_device_type_counts(_s)
                        for dt, count in _types_with_counts:
                            ui.menu_item(
                                f"{dt.name} ({count})",
                                lambda d=dt: ui.navigate.to(f"/devices?category=type_{d.id}"),
                            )
                        if _untyped:
                            ui.menu_item(f"Unclassified ({_untyped})", lambda: ui.navigate.to("/devices?category=unclassified"))

                    ui.separator()
                    ui.menu_item("Manage Device Types", lambda: ui.navigate.to("/device-types"))

            ui.link("IPs", "/ips").classes("nav-link")
            ui.link("Docs", "/docs").classes("nav-link")

            # Telephony dropdown
            with ui.button("Telephony").props("flat color=white no-caps").classes("nav-btn"):
                with ui.menu():
                    ui.menu_item("Dashboard", lambda: ui.navigate.to("/pstn"))
                    ui.menu_item("Number Ranges", lambda: ui.navigate.to("/pstn/ranges"))
                    ui.menu_item("Phone Numbers", lambda: ui.navigate.to("/pstn/numbers"))
                    ui.menu_item("Customers", lambda: ui.navigate.to("/pstn/customers"))
                    ui.separator()
                    if admin:
                        ui.menu_item("Bulk Import", lambda: ui.navigate.to("/pstn/import"))
                    ui.menu_item("Export", lambda: ui.navigate.to("/pstn/export"))
                    ui.separator()
                    ui.menu_item("Audit Trail", lambda: ui.navigate.to("/pstn/audit"))

            ui.link("Import/Export", "/import-export").classes("nav-link")
            ui.link("History", "/history").classes("nav-link")
            ui.link("Help", "/help").classes("nav-link")

        with ui.row().classes("items-center gap-2"):
            # Tools menu
            with ui.button(icon="build").props("flat round color=white size=sm"):
                with ui.menu():
                    ui.menu_item("Tags", lambda: ui.navigate.to("/tags"))
                    ui.menu_item("Calculator", lambda: ui.navigate.to("/calculator"))
                    ui.menu_item("Reports", lambda: ui.navigate.to("/reports"))
                    ui.menu_item("Locations", lambda: ui.navigate.to("/locations"))
                    ui.menu_item("Custom Fields", lambda: ui.navigate.to("/custom-fields"))
                    ui.menu_item("MAC Watchlist", lambda: ui.navigate.to("/mac-watchlist"))
                    ui.menu_item("Inventory Export", lambda: ui.navigate.to("/inventory-export"))
                    ui.menu_item("Archived Notes", lambda: ui.navigate.to("/archived-notes"))
                    ui.separator()
                    ui.menu_item("Notifications", lambda: ui.navigate.to("/notifications"))
                    if admin:
                        ui.menu_item("Webhook Triggers", lambda: ui.navigate.to("/webhook-triggers"))
                    if admin:
                        ui.menu_item("Users", lambda: ui.navigate.to("/users"))
                    ui.menu_item("Settings", lambda: ui.navigate.to("/settings"))
                    if admin:
                        ui.menu_item("Backup & Restore", lambda: ui.navigate.to("/backup"))

            search_input = ui.input(placeholder="Search...").props(
                'dense outlined dark color="white"'
            ).classes("w-64")
            search_input.on(
                "keydown.enter",
                lambda e: ui.navigate.to(f"/search?q={search_input.value}"),
            )

            # Dark/Light mode toggle
            def toggle_dark():
                dark.toggle()
                app.storage.user["dark_mode"] = dark.value

            ui.button(
                icon="dark_mode",
                on_click=toggle_dark,
            ).props("flat round color=white size=sm").tooltip("Toggle dark/light mode")

            # Logout button (only shown when auth is enabled)
            if is_auth_enabled():
                def do_logout():
                    app.storage.user["authenticated"] = False
                    app.storage.user["username"] = ""
                    app.storage.user["role"] = ""
                    ui.navigate.to("/login")

                ui.button(
                    icon="logout",
                    on_click=do_logout,
                ).props("flat round color=white size=sm").tooltip(
                    f"Logout ({app.storage.user.get('username', '')})"
                )
