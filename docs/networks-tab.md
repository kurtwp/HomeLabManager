# Networks Tab

The **Networks** tab is the central place to manage all your network subnets and VLANs. It provides a complete view of your IP address space, utilization tracking, and quick access to scanning and network details.

## Accessing the Networks Tab

Open **IPAM → Networks** in the side menu, or navigate to `/networks`.

## Features

### Layout

The page has two panes: the list of networks on the left and the selected network on the right. Click a network in the list to open it.

### Network List

Each network in the list shows:

- **CIDR** — the subnet in CIDR notation (e.g. `192.168.1.0/24`)
- **VLAN ID** — displayed as a badge when assigned
- **Name** — a friendly label for the network (e.g. "Main LAN", "IoT VLAN")
- **Description** — optional notes
- **Tags** — color-coded tag chips for categorization
- **Gateway** — when set
- **Utilization** — used and total addresses, percentage and a bar

### Adding a Network

Click the **Add Network** button to open the creation dialog. Fields include:

| Field | Required | Description |
|-------|----------|-------------|
| Name | Yes | Friendly name for the network |
| CIDR | Yes | Subnet in CIDR notation (e.g. `10.0.0.0/24`) |
| VLAN ID | No | VLAN tag (1–4094) |
| Gateway | No | Default gateway IP |
| DNS Servers | No | Comma-separated DNS servers |
| Description | No | Free-text description |
| DHCP Start | No | Start of DHCP range — used to auto-classify IPs |
| DHCP End | No | End of DHCP range |

The DHCP range is used during scans to automatically classify discovered IPs as either Static or DHCP based on whether they fall within the defined range.

### Filtering

Type in **Filter subnets** to match a name, CIDR, VLAN, gateway or description. Use **Filter by Tag** to show only networks with a specific tag.

### Network Actions

The buttons at the top of the selected network are:

- **Scan** — runs a network scan (ping sweep) against the subnet, discovers new hosts, and marks missing ones as inactive
- **Delete** — removes the network and all associated IP addresses (with confirmation)

### Bulk Delete

The **Delete All** button removes every network and all associated IPs. A confirmation dialog warns that this cannot be undone.

## Selected Network

Each network also has its own address, `/networks/{id}`. The right pane shows:

- Gateway, DNS servers, description and utilization
- **IP addresses**, with a **Table / Map** switch (the choice is remembered):
  - **Table** — filterable list with status, hostname, MAC, type, device and notes, plus edit and delete
  - **Map** — a color-coded grid of the first 256 host addresses (free, static, DHCP, reserved, inactive). Click a free cell to add that address.
- **Add IP** and **Refresh Hostnames** (reverse DNS lookup)
- **Tags**, **DHCP Range** and **Network Notes**

## Utilization Tracking

Each network shows real-time utilization calculated as:

```
used IPs / (total addresses - 2) × 100%
```

The total excludes the network and broadcast addresses. This utilization is also shown on the Dashboard in the **Network Utilization** section with progress bars.

## Integration with Scans

Networks are the primary target for discovery scans:

- **Ping Scan** — quick ICMP sweep of the subnet
- **Nmap Scanner** — detailed port/service scanning
- **Scheduled Scans** — automated recurring scans via the scheduler

When a scan completes, newly discovered hosts are added as IP entries under the network, and hosts that no longer respond are marked inactive.

## Tips

- Define DHCP ranges to get automatic static/DHCP classification on scan results
- Use tags to group networks by location, function, or environment
- Check the Dashboard for a quick overview of utilization across all networks
- The subnet map gives an instant visual of where free space exists
