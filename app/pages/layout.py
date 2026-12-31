"""Shared page layout: header, quick search, theme switcher and side navigation."""

from urllib.parse import quote

from nicegui import context, ui

from app.pages.about import menu_version
from app.pages.theme import apply_theme, theme_switcher
from app.services.permissions import ADMIN_ONLY_PATHS, can_write


def is_admin() -> bool:
    """Check if the current user has admin role."""
    from nicegui import app
    return app.storage.user.get("role") == "admin"


DASHBOARD = ("/", "dashboard", "Dashboard")

# (group, icon, [(path, icon, label), ...])
NAVIGATION = [
    ("IPAM", "account_tree", [
        ("/networks", "lan", "Networks"),
        ("/map", "device_hub", "Network Map"),
        ("/ips", "tag", "IP Addresses"),
        ("/records-check", "rule", "Records vs. Network"),
        ("/dhcp-leases", "schedule", "DHCP Leases"),
        ("/calculator", "calculate", "Calculator"),
    ]),
    ("Devices", "dns", [
        ("/devices", "devices", "All Devices"),
        ("/device-types", "category", "Device Types"),
        ("/locations", "place", "Locations"),
        ("/tags", "sell", "Tags"),
        ("/custom-fields", "tune", "Custom Fields"),
        ("/mac-watchlist", "visibility", "MAC Watchlist"),
        ("/firmware", "system_update", "Firmware Tracker"),
    ]),
    ("Discovery", "radar", [
        ("/unifi", "sync", "UniFi Sync (Local)"),
        ("/site-manager", "cloud", "Site Manager (Cloud)"),
        ("/firewall", "security", "Firewall Rules"),
        ("/snmp", "settings_ethernet", "SNMP Discovery"),
        ("/nmap", "travel_explore", "Nmap Scanner"),
        ("/ping-scan", "network_ping", "Ping Scan"),
        ("/scheduler", "event_repeat", "Scheduled Scans"),
    ]),
    ("Monitoring", "monitor_heart", [
        ("/uptime", "timeline", "Uptime Monitor"),
        ("/wall", "tv", "Monitoring Wall"),
        ("/port-monitor", "cable", "Port Monitor"),
        ("/ssl-tracker", "verified_user", "SSL Certificates"),
        ("/domain-tracker", "public", "Domain Tracker"),
    ]),
    ("Notes & Docs", "description", [
        ("/docs", "article", "Docs"),
        ("/archived-notes", "inventory_2", "Archived Notes"),
        ("/help", "help", "Help"),
    ]),
    ("Telephony", "call", [
        ("/pstn", "space_dashboard", "Telephony Dashboard"),
        ("/pstn/ranges", "dialpad", "Number Ranges"),
        ("/pstn/numbers", "phone", "Phone Numbers"),
        ("/pstn/customers", "people", "Customers"),
        ("/pstn/import", "upload", "Bulk Import"),
        ("/pstn/export", "download", "Export"),
        ("/pstn/audit", "fact_check", "Audit Trail"),
    ]),
    ("Data", "folder", [
        ("/reports", "bar_chart", "Reports"),
        ("/import-export", "import_export", "Import/Export"),
        ("/inventory-export", "table_view", "Inventory Export"),
        ("/history", "history", "History"),
    ]),
    ("Admin", "admin_panel_settings", [
        ("/users", "manage_accounts", "Users"),
        ("/notifications", "notifications", "Notifications"),
        ("/webhook-triggers", "webhook", "Webhook Triggers"),
        ("/settings", "settings", "Settings"),
        ("/backup", "backup", "Backup & Restore"),
    ]),
]


def visible_navigation(admin: bool):
    """The menu for this visitor: viewers don't see links to admin-only pages."""
    return [
        (group, icon, [item for item in items if admin or item[0] not in ADMIN_ONLY_PATHS])
        for group, icon, items in NAVIGATION
    ]


def active_path(path: str) -> str:
    """The menu entry to highlight: the longest one the current path sits under."""
    matches = [
        item[0] for _, _, items in NAVIGATION for item in items
        if path == item[0] or path.startswith(item[0] + "/")
    ]
    return max(matches, key=len, default="/" if path == "/" else "")


def _section(path: str, admin: bool) -> list:
    """The pages of the section this path belongs to."""
    active = active_path(path)
    for _, _, items in visible_navigation(admin):
        if any(item[0] == active for item in items):
            return items
    return []


def menu_entries(path: str, admin: bool) -> list[tuple[str, str, str, bool]]:
    """(label, icon, path, is current) for the side menu: one line per section."""
    active = active_path(path)
    entries = [(DASHBOARD[2], DASHBOARD[1], DASHBOARD[0], active == DASHBOARD[0])]
    for group, icon, items in visible_navigation(admin):
        current = any(item[0] == active for item in items)
        entries.append((group, icon, items[0][0], current))
    return entries


def section_tabs(path: str, admin: bool) -> list[tuple[str, str, str]]:
    """(path, icon, label) of the tabs above a page; none if it has no siblings."""
    items = _section(path, admin)
    return items if len(items) > 1 else []


def _current_path() -> str:
    try:
        return context.client.request.url.path
    except (AttributeError, RuntimeError):
        return ""


def _nav_link(path: str, icon: str, label: str, current: str = ""):
    """A menu line or tab. ``current`` is its aria-current value, if it is the one."""
    with ui.link(target=path).classes("nav-item") as link:
        ui.icon(icon).classes("text-lg")
        ui.label(label)
    if current:
        link.props(f"aria-current={current}")


def _device_type_links():
    """Shortcuts to the device types that have devices."""
    from app.database.db import get_session
    from app.services.device_service import get_device_type_counts

    with get_session() as session:
        types, untyped = get_device_type_counts(session)
        entries = [(f"type_{dt.id}", f"{dt.name} ({count})") for dt, count in types]
    if untyped:
        entries.append(("unclassified", f"Unclassified ({untyped})"))
    for category, label in entries:
        with ui.link(target=f"/devices?category={category}").classes("nav-item nav-sub"):
            ui.label(label)


def _drawer(admin: bool):
    path = _current_path()
    with ui.left_drawer(value=None, bordered=True).props("width=220 breakpoint=1000") \
            .classes("p-2 gap-1") as drawer:
        for label, icon, target, current in menu_entries(path, admin):
            _nav_link(target, icon, label, "true" if current else "")
            if target == "/devices" and current:
                _device_type_links()
        menu_version(admin)
    return drawer


def _tabs(admin: bool):
    path = _current_path()
    pages = section_tabs(path, admin)
    if not pages:
        return
    active = active_path(path)
    with ui.element("nav").classes("section-tabs").props('aria-label="Pages in this section"'):
        for target, icon, label in pages:
            _nav_link(target, icon, label, "page" if target == active else "")


def _search_results(query: str) -> list[tuple[str, str, str]]:
    """(title, detail, url) for the quick-search dropdown."""
    from app.database.db import get_session
    from app.services.search_service import global_search

    with get_session() as session:
        found = global_search(session, query)
        hits = [(n.name, n.cidr, f"/networks/{n.id}") for n in found["networks"][:3]]
        hits += [(i.hostname or i.address, i.address, f"/ips/{i.id}") for i in found["ip_addresses"][:5]]
        hits += [(d.name, d.mac_address or "Device", f"/devices/{d.id}") for d in found["devices"][:4]]
        hits += [(d.title, "Doc", f"/docs/{d.id}") for d in found["documentation"][:3]]
    return hits


def _quick_search():
    with ui.element("div").classes("quick-search flex-[4] max-w-xl min-w-0"):
        box = ui.input(placeholder="Search IP, hostname or MAC") \
            .props('outlined dense clearable debounce=250 aria-label="Quick search"').classes("w-full")
        with box.add_slot("prepend"):
            ui.icon("search")
        with box.add_slot("append"):
            ui.label("Ctrl K").classes("max-md:!hidden font-mono text-[11px]")
        menu = ui.menu().props("no-focus no-parent-event no-refocus fit").classes("max-h-96")

    def all_results():
        query = (box.value or "").strip()
        if query:
            ui.navigate.to(f"/search?q={quote(query)}")

    def update():
        menu.clear()
        query = (box.value or "").strip()
        if len(query) < 2:
            menu.close()
            return
        with menu:
            for title, detail, url in _search_results(query):
                with ui.menu_item(on_click=lambda u=url: ui.navigate.to(u)):
                    with ui.column().classes("gap-0"):
                        ui.label(title).classes("text-sm font-medium")
                        ui.label(detail).classes("font-mono text-xs text-gray-500")
            ui.menu_item("All results", all_results)
        menu.open()

    box.on_value_change(update)
    box.on("keydown.enter", all_results)


def _monitor_status():
    """A header badge for enabled monitors that are down."""
    from app.database.db import get_session
    from app.models.uptime_monitor import MonitoredHost

    with get_session() as session:
        monitors = session.query(MonitoredHost.current_status) \
            .filter(MonitoredHost.is_enabled == True).all()  # noqa: E712
    if not monitors:
        return
    down = sum(status == "down" for (status,) in monitors)
    colour = "text-red" if down else "text-green"
    text = f"{down} down" if down else "All up"
    with ui.link(target="/uptime").classes("no-underline").props(f'aria-label="Monitors: {text}"'):
        with ui.row().classes(f"items-center gap-1 no-wrap {colour}"):
            ui.icon("error" if down else "check_circle").classes("text-lg")
            ui.label(text).classes("max-sm:!hidden text-xs font-semibold whitespace-nowrap")


def page_layout(title: str = "Home Lab Manager"):
    """Create the shared navigation layout. Call at the top of each page function."""
    from nicegui import app
    from app.services.auth_service import is_auth_enabled

    # Auth check — redirect to login if auth is enabled and user not authenticated
    if is_auth_enabled() and not app.storage.user.get("authenticated"):
        ui.navigate.to("/login")
        return

    dark = apply_theme()
    drawer = _drawer(can_write())

    with ui.header(elevated=False).classes("items-center gap-3 px-3 py-2 no-wrap border-b"):
        ui.button(icon="menu", color=None, on_click=drawer.toggle) \
            .props('flat round dense aria-label="Show or hide navigation"')
        with ui.link(target="/").classes("no-underline"):
            with ui.row().classes("items-center gap-2 no-wrap"):
                ui.icon("lan").classes("text-2xl")
                ui.label("Home Lab Manager").classes("max-lg:!hidden text-base font-bold whitespace-nowrap")
        ui.space().classes("max-md:!hidden")
        _quick_search()
        ui.space().classes("max-md:!hidden")
        theme_switcher(dark)
        _monitor_status()

        # Logout button (only shown when auth is enabled)
        if is_auth_enabled():
            def do_logout():
                app.storage.user["authenticated"] = False
                app.storage.user["username"] = ""
                app.storage.user["role"] = ""
                ui.navigate.to("/login")

            ui.button(icon="logout", color=None, on_click=do_logout) \
                .props('flat round dense aria-label="Log out"') \
                .tooltip(f"Logout ({app.storage.user.get('username', '')})")

    _tabs(can_write())
