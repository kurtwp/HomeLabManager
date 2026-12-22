"""IPv4/IPv6 subnet calculator page."""

import ipaddress
import itertools

from nicegui import ui

from app.pages.layout import page_layout


def host_range(network):
    """(first host, last host, usable count), without listing every address."""
    first, last, total = network.network_address, network.broadcast_address, network.num_addresses
    if total <= 2:  # point-to-point link or single host: nothing to set aside
        return first, last, total
    if network.version == 6:  # IPv6 has no broadcast address; only the first is reserved
        return first + 1, last, total - 1
    return first + 1, last - 1, total - 2


def describe(network) -> list[tuple[str, str]]:
    """The calculator's readout for a network."""
    is_v6 = network.version == 6
    first, last, usable = host_range(network)
    if is_v6:
        broadcast = "N/A (IPv6)"
    elif network.prefixlen >= 31:
        broadcast = "None (point-to-point or host)"
    else:
        broadcast = str(network.broadcast_address)
    data = [
        ("Network Address", f"{network.network_address}/{network.prefixlen}"),
        ("Broadcast Address", broadcast),
        ("Subnet Mask", str(network.netmask)),
        ("Wildcard Mask", str(network.hostmask)),
        ("Usable Host Range", str(first) if first == last else f"{first} – {last}"),
        ("Usable Hosts", f"{usable:,}"),
        ("Total Addresses", f"{network.num_addresses:,}"),
    ]
    if not is_v6:
        first_octet = int(str(network.network_address).split(".")[0])
        if first_octet < 128:
            net_class = "A"
        elif first_octet < 192:
            net_class = "B"
        elif first_octet < 224:
            net_class = "C"
        elif first_octet < 240:
            net_class = "D (Multicast)"
        else:
            net_class = "E (Reserved)"
        data.append(("Network Class", net_class))
        data.append(("Private", "Yes" if network.is_private else "No"))
    return data


def _subnet_calculator():
    """Results that follow the address and prefix as they change."""
    with ui.card().classes("w-full"):
        ui.label("Subnet Calculator").classes("text-xl font-semibold")
        with ui.row().classes("w-full items-center gap-4"):
            cidr_input = ui.input("CIDR Notation", value="192.168.1.0/24",
                                  placeholder="e.g. 192.168.1.0/24 or 2001:db8::/32") \
                .props("outlined dense").classes("w-80 font-mono")
            slider = ui.slider(min=0, max=32, value=24).props('label snap aria-label="CIDR prefix"') \
                .classes("flex-1 min-w-[200px]")
            prefix_label = ui.label("/24").classes("font-mono text-lg w-12")

    def parsed():
        try:
            return ipaddress.ip_network((cidr_input.value or "").strip(), strict=False)
        except ValueError:
            return None

    @ui.refreshable
    def results():
        network = parsed()
        if network is None:
            ui.label("Enter an address with a prefix, such as 192.168.1.0/24.").classes("text-red")
            return
        with ui.element("div").classes("card-grid"):
            for title, value in describe(network):
                with ui.card().classes("min-w-0 gap-1"):
                    with ui.row().classes("w-full justify-between items-center no-wrap"):
                        ui.label(title).classes("text-sm text-gray-500")
                        ui.button(icon="content_copy", on_click=lambda v=value: ui.clipboard.write(v)) \
                            .props(f'flat round dense size=sm aria-label="Copy {title}"')
                    ui.label(value).classes("font-mono text-lg font-semibold break-all")
        if network.version == 4:
            _bits(cidr_input.value.strip().split("/")[0], network.prefixlen)

    def from_text():
        network = parsed()
        if network is not None:
            slider.props(f"max={network.max_prefixlen}")
            slider.value = network.prefixlen
            prefix_label.text = f"/{network.prefixlen}"
        results.refresh()

    def from_slider():
        address = (cidr_input.value or "").strip().split("/")[0]
        if parsed() is not None and slider.value != parsed().prefixlen:
            cidr_input.value = f"{address}/{int(slider.value)}"

    cidr_input.on_value_change(from_text)
    slider.on_value_change(from_slider)
    results()


def _bits(address: str, prefix: int):
    """The address in binary, with network and host bits marked."""
    octets = str(ipaddress.ip_address(address)).split(".")
    with ui.card().classes("w-full"):
        ui.label("Binary breakdown").classes("text-lg font-semibold")
        ui.label(f"{prefix} network bits (solid) · {32 - prefix} host bits (dashed)") \
            .classes("text-xs text-gray-500")
        with ui.element("div").classes("w-full grid grid-cols-2 lg:grid-cols-4 gap-3"):
            for i, octet in enumerate(octets):
                with ui.column().classes("items-center gap-1 min-w-0"):
                    with ui.element("div").classes("w-full grid grid-cols-8 gap-0.5"):
                        for j, bit in enumerate(f"{int(octet):08b}"):
                            with ui.element("div").classes("bit bit-net" if i * 8 + j < prefix else "bit"):
                                ui.label(bit)
                    ui.label(octet).classes("font-mono text-xs text-gray-500")


def render_calculator():
    """Render the subnet calculator page."""
    page_layout()

    with ui.column().classes("page-container w-full"):
        ui.label("IP Calculator").classes("text-3xl font-bold")
        ui.separator().classes("my-4")

        with ui.tabs().classes("w-full") as tabs:
            calc_tab = ui.tab("Subnet Calculator")
            split_tab = ui.tab("Subnet Splitter")
            check_tab = ui.tab("IP-in-Subnet Check")

        with ui.tab_panels(tabs, value=calc_tab).classes("w-full"):
            # --- Subnet Calculator ---
            with ui.tab_panel(calc_tab):
                _subnet_calculator()

            # --- Subnet Splitter ---
            with ui.tab_panel(split_tab):
                with ui.card().classes("w-full"):
                    ui.label("Subnet Splitter").classes("text-xl font-semibold mb-2")
                    ui.label(
                        "Split a network into smaller subnets by specifying the new prefix length."
                    ).classes("text-sm text-gray-500 mb-4")

                    with ui.row().classes("gap-4 items-end"):
                        split_cidr_input = ui.input(
                            "Network CIDR",
                            placeholder="e.g. 192.168.1.0/24",
                        ).classes("w-64")
                        split_prefix_input = ui.number(
                            "New Prefix Length",
                            value=26,
                            min=1,
                            max=128,
                        ).classes("w-48")

                    split_results = ui.column().classes("w-full mt-4")

                    def split_subnet():
                        split_results.clear()
                        with split_results:
                            try:
                                network = ipaddress.ip_network(split_cidr_input.value, strict=False)
                            except (ValueError, TypeError) as e:
                                ui.label(f"Invalid CIDR: {e}").classes("text-red")
                                return

                            new_prefix = int(split_prefix_input.value)
                            if new_prefix <= network.prefixlen:
                                ui.label(
                                    f"New prefix (/{new_prefix}) must be larger than current (/{network.prefixlen})"
                                ).classes("text-red")
                                return

                            if new_prefix > network.max_prefixlen:
                                ui.label(f"Prefix can be at most /{network.max_prefixlen}").classes("text-red")
                                return
                            count = 2 ** (new_prefix - network.prefixlen)
                            if count > 256:
                                ui.label(
                                    f"Too many subnets ({count:,}). Showing first 256."
                                ).classes("text-orange mb-2")
                            subnets = list(itertools.islice(network.subnets(new_prefix=new_prefix), 256))

                            ui.label(f"Split into {len(subnets)} subnets:").classes(
                                "text-lg font-semibold mb-2"
                            )

                            columns = [
                                {"name": "subnet", "label": "Subnet", "field": "subnet", "align": "left"},
                                {"name": "first", "label": "First Host", "field": "first", "align": "left"},
                                {"name": "last", "label": "Last Host", "field": "last", "align": "left"},
                                {"name": "hosts", "label": "Usable Hosts", "field": "hosts", "align": "right"},
                            ]
                            rows = []
                            for subnet in subnets:
                                first, last, usable = host_range(subnet)
                                rows.append({
                                    "subnet": str(subnet),
                                    "first": str(first),
                                    "last": str(last),
                                    "hosts": f"{usable:,}",
                                })

                            ui.table(columns=columns, rows=rows, row_key="subnet").classes(
                                "w-full"
                            ).props("flat bordered dense")

                    ui.button("Split", on_click=split_subnet).props(
                        "color=primary icon=call_split"
                    ).classes("mt-2")

            # --- IP in Subnet Check ---
            with ui.tab_panel(check_tab):
                with ui.card().classes("w-full"):
                    ui.label("IP-in-Subnet Checker").classes("text-xl font-semibold mb-2")
                    ui.label("Check if an IP address belongs to a given subnet.").classes(
                        "text-sm text-gray-500 mb-4"
                    )

                    with ui.row().classes("gap-4 items-end"):
                        check_ip_input = ui.input(
                            "IP Address",
                            placeholder="e.g. 192.168.1.50",
                        ).classes("w-64")
                        check_subnet_input = ui.input(
                            "Subnet CIDR",
                            placeholder="e.g. 192.168.1.0/24",
                        ).classes("w-64")

                    check_result = ui.column().classes("w-full mt-4")

                    def check_ip_in_subnet():
                        check_result.clear()
                        with check_result:
                            try:
                                ip = ipaddress.ip_address(check_ip_input.value.strip())
                            except (ValueError, TypeError) as e:
                                ui.label(f"Invalid IP address: {e}").classes("text-red")
                                return

                            try:
                                network = ipaddress.ip_network(check_subnet_input.value.strip(), strict=False)
                            except (ValueError, TypeError) as e:
                                ui.label(f"Invalid subnet: {e}").classes("text-red")
                                return

                            if ip in network:
                                with ui.card().classes("w-full bg-green-100 dark:bg-green-900"):
                                    with ui.row().classes("items-center gap-2"):
                                        ui.icon("check_circle").classes("text-green text-2xl")
                                        ui.label(
                                            f"{ip} IS in subnet {network}"
                                        ).classes("text-lg font-semibold")
                            else:
                                with ui.card().classes("w-full bg-red-100 dark:bg-red-900"):
                                    with ui.row().classes("items-center gap-2"):
                                        ui.icon("cancel").classes("text-red text-2xl")
                                        ui.label(
                                            f"{ip} is NOT in subnet {network}"
                                        ).classes("text-lg font-semibold")

                    ui.button("Check", on_click=check_ip_in_subnet).props(
                        "color=primary icon=search"
                    ).classes("mt-2")
