"""Cards for one address: its history, its services, and finding a free one."""

from datetime import datetime, timezone

from nicegui import run, ui

from app.database.db import get_session
from app.services import address_service as addresses
from app.services.permissions import admin_only, can_write
from app.services.uptime_service import add_monitor


def _date(day) -> str:
    return f"{day.day} {day:%b}"


def history_card(history, today):
    """Thirty days at a glance, then who held the address and when."""
    with ui.card().classes("w-full gap-2"):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label("Who has had this address").classes("text-lg font-semibold")
            ui.label(f"Last {addresses.DAYS} days").classes("text-sm text-gray-500")
        counts = {state: sum(d.state == state for d in history.days) for state in ("seen", "down", "unseen")}
        with ui.element("div").classes("day-strip") as strip:
            for day in history.days:
                word = {"seen": "seen", "down": "down", "unseen": "not seen"}[day.state]
                ui.element("div").classes(f"day-cell day-{day.state}").props(f'title="{_date(day.day)}: {word}"')
        strip.props(f'role=img aria-label="Seen on {counts["seen"]} days, down on {counts["down"]}, '
                    f'not seen on {counts["unseen"]}"')
        with ui.row().classes("w-full items-center justify-between text-xs text-gray-500"):
            ui.label(_date(history.days[0].day))
            ui.label("Today")
        ui.label("Green: seen. Red: monitor down. Grey: not seen.").classes("text-xs text-gray-500")
        if not history.periods:
            ui.label("No scan or sync has seen this address yet. History builds up from each one.") \
                .classes("text-gray-500")
            return
        with ui.element("table").classes("data-table"):
            for period in history.periods[:10]:
                until = "today" if period.last == today else _date(period.last)
                span = until if period.first == period.last else f"{_date(period.first)} to {until}"
                holder = period.name or "Unnamed device"
                if period.mac:
                    holder += f", MAC ending {period.mac[-5:]}"
                with ui.element("tr"):
                    with ui.element("td").classes("whitespace-nowrap"):
                        ui.label(span[0].upper() + span[1:])
                    with ui.element("td"):
                        ui.label(holder)
        ui.label(f"History starts {_date(history.since)}.").classes("text-xs text-gray-500")


_STATES = {"up": ("Up", "text-green"), "down": ("Down", "text-red"), "open": ("Open", "text-green"),
           "closed": ("Closed", "text-orange"), "unknown": ("Not checked", "text-gray-500")}


def services_card(address: str):
    writer = can_write()
    searching = {"on": False}
    dialogs = None

    @admin_only
    async def find():
        searching["on"] = True
        listing.refresh()
        try:
            ports = await run.io_bound(addresses.open_ports, address)
            with get_session() as session:
                addresses.save_services(session, address, ports, datetime.now(timezone.utc).replace(tzinfo=None))
        finally:
            searching["on"] = False
            listing.refresh()

    @admin_only
    def watch(service):
        with get_session() as session:
            add_monitor(session, address, service.name, monitor_type="port", port=service.port)
        ui.notify(f"Now monitoring {service.name}", type="positive")
        listing.refresh()

    @admin_only
    def forget(port):
        with get_session() as session:
            addresses.forget_service(session, address, port)
        listing.refresh()

    @admin_only
    def rename(service):
        with dialogs, ui.dialog() as dialog, ui.card().classes("w-80"):
            ui.label(f"Name the service on port {service.port}").classes("font-semibold")
            name = ui.input("Name", value=service.name).classes("w-full")

            @admin_only
            def save():
                with get_session() as session:
                    addresses.rename_service(session, address, service.port, name.value or "")
                dialog.close()
                listing.refresh()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dialog.close).props("flat no-caps")
                ui.button("Save", on_click=save).props("color=primary no-caps")
        dialog.open()

    @ui.refreshable
    def listing():
        with get_session() as session:
            found = addresses.services(session, address)
        if searching["on"]:
            with ui.row().classes("items-center gap-2"):
                ui.spinner()
                ui.label("Trying common ports")
        elif not found:
            ui.label("None recorded. Find services tries the common ports.").classes("text-gray-500")
        for service in found:
            label, colour = _STATES[service.state]
            url = service.url(address)
            with ui.element("div").classes("service-row"):
                ui.label(service.name).classes("font-semibold")
                if url:
                    ui.link(url, url, new_tab=True).classes("font-mono text-sm")
                else:
                    ui.label(f"Port {service.port}").classes("font-mono text-sm")
                ui.label(label).classes(f"attention-badge {colour}")
                with ui.row().classes("gap-1 justify-end no-wrap"):
                    if not writer:
                        continue
                    ui.button(icon="edit", on_click=lambda s=service: rename(s)) \
                        .props('flat round dense aria-label="Rename"')
                    if not service.monitored:
                        ui.button(icon="monitor_heart", on_click=lambda s=service: watch(s)) \
                            .props('flat round dense aria-label="Monitor"').tooltip("Monitor this port")
                        ui.button(icon="close", on_click=lambda p=service.port: forget(p)) \
                            .props('flat round dense aria-label="Remove"')
        checked = max((s.checked_at for s in found if s.checked_at), default=None)
        if checked:
            ui.label(f"Ports last tried {addresses.local_day(checked):%d %b}.").classes("text-xs text-gray-500")

    with ui.card().classes("w-full gap-2"):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label("Services on this address").classes("text-lg font-semibold")
            if writer:
                ui.button("Find services", icon="search", on_click=find).props("flat dense no-caps")
        listing()
        dialogs = ui.column()


def free_address(networks: list[tuple[int, str]], network_id: int, start: bool = False):
    """Offer a free address on a network, showing what was checked."""
    state = {"network": network_id, "offer": None, "busy": False, "skip": set()}

    @admin_only
    async def look():
        if state["busy"]:
            return
        state["busy"] = True
        body.refresh()
        wanted, skip = state["network"], set(state["skip"])

        def work():
            with get_session() as session:
                return addresses.find_free(session, wanted, skip=skip)

        try:
            offer = await run.io_bound(work)
            if state["network"] == wanted:
                state["offer"] = offer
        except Exception as error:  # a bad network range, for instance
            ui.notify(f"Could not check: {error}", type="negative")
        finally:
            state["busy"] = False
            body.refresh()

    async def another():
        if state["offer"] and state["offer"].address:
            state["skip"].add(state["offer"].address)
        state["offer"] = None
        await look()

    def pick(event):
        state.update(network=event.value, offer=None, skip=set())
        body.refresh()

    @admin_only
    def take(name: str):
        offered = state["offer"].address
        try:
            with get_session() as session:
                row = addresses.reserve(session, state["network"], offered, name)
                target = f"/ips/{row.id}"
        except ValueError as error:
            ui.notify(str(error), type="warning")
            return
        ui.notify(f"Reserved {offered}", type="positive")
        ui.navigate.to(target)

    @ui.refreshable
    def body():
        offer = state["offer"]
        if state["busy"]:
            with ui.row().classes("items-center gap-2"):
                ui.spinner()
                ui.label("Checking that nothing answers")
            return
        if offer is None:
            ui.button("Find a free address", icon="add_location_alt", on_click=look).props("outline no-caps")
            return
        if offer.in_use:
            ui.label(f"Not recorded, but something answered: {', '.join(offer.in_use[:5])}") \
                .classes("text-sm text-orange")
        if offer.address is None:
            ui.label("No free address found.").classes("text-gray-500")
            return
        ui.label(offer.address).classes("text-3xl font-bold font-mono select-all")
        for check in offer.checks:
            passed = check.state == "passed"
            ui.label(f"{'Passed' if passed else 'Not checked'}: {check.text}") \
                .classes(f"text-sm {'text-green' if passed else 'text-orange'}")
        name = ui.input("Name (optional)").classes("w-full")
        with ui.row().classes("gap-2"):
            ui.button("Reserve it", on_click=lambda: take(name.value or "")).props("color=primary no-caps")
            ui.button("Another one", on_click=another).props("outline no-caps")

    ui.select(dict(networks), value=network_id, label="Network", on_change=pick).classes("w-full")
    body()
    if start:
        ui.timer(0.1, look, once=True)


def get_address_dialog(networks: list[tuple[int, str]], network_id: int):
    """The same finder as a dialog, for pages that aren't about one address."""
    with ui.dialog() as dialog, ui.card().classes("w-96 max-w-full"):
        ui.label("Get an address").classes("text-lg font-semibold")
        free_address(networks, network_id, start=True)
        ui.button("Close", on_click=dialog.close).props("flat no-caps").classes("self-end")
    dialog.open()
