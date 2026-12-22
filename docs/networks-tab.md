# Networks Tab

The **Networks** tab is the central place to manage all your network subnets and VLANs. It provides a complete view of your IP address space, utilization tracking, and quick access to scanning and network details.

## Accessing the Networks Tab

Open **IPAM** in the side menu, then the **Networks** tab, or navigate to `/networks`.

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
| DHCP Start | No | Start of the DHCP range |
| DHCP End | No | End of DHCP range |

The DHCP range is used by:

- **Scan**, scheduled scans, **Ping Scan** and **UniFi sync**, to record an address as DHCP (inside the range) or Static (outside it).
- **Records vs. network** and the home page, to point out static addresses inside the range.
- **Get an address**, so it does not suggest an address inside the range.

A scan sets this only on the records it adds. Records you already have keep their type. Without a range, new addresses are recorded as DHCP.

### Filtering

Type in **Filter subnets** to match a name, CIDR, VLAN, gateway or description. Use **Filter by Tag** to show only networks with a specific tag.

### Network Actions

The buttons at the top of the selected network are:

- **Get an address** — finds a free address; **Reserve it** saves a record for it
- **Scan** — finds which addresses answer (see **Scanning a network** below)
- **Delete** — removes the network and all associated IP addresses (with confirmation)

### Bulk Delete

**Delete all networks…**, behind the **⋮** button beside **Add Network**, removes every network and all associated IPs. A confirmation dialog warns that this cannot be undone.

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

The total excludes the network and broadcast addresses. The bar turns amber at 60% and red at 85%. Each network's usage is also shown on the home page.

## Scanning a network

Press **Scan** on a selected network. The scan runs in the background, so you can leave the page. A card shows its progress and then the result, for example:

> Scan of Main LAN complete: 24 hosts found, 2 added, 1 marked inactive

A scan:

- adds addresses that answer and have no record yet, with their name from reverse DNS when there is one
- marks a record that answers as active
- marks a record inactive when it does not answer. Static addresses, and addresses seen in the last hour, are left as they are.
- fills in a missing name, and notes a MAC address when it can see one (this usually needs the app to run as root, or the network to be the server's own)

Scanning uses `nmap`, and plain ping if `nmap` is not installed.

### Show changes

When a scan changed something, the result card has a **Show changes** button. It lists each address that changed, with a link to it, and what happened:

| Change | Meaning |
|--------|---------|
| **New address** | It answered and had no record, so one was added |
| **Back online** | It was marked inactive and answers again |
| **Name found** | The record had no name and the scan found one |
| **MAC changed** | A different device now holds the address |
| **Marked inactive** | It did not answer |

Press **Hide changes** to close the list. **Reload page to update the tables** redraws the page with the new data. The **X** removes the card (not shown to viewers).

The card is kept for an hour, or until the app restarts. If a scan changed nothing, there is no **Show changes** button. Scheduled scans do not show this card; what they changed appears on the home page under **Changed in the last 24 hours**.

## Which scans feed Records vs. network

The **Records vs. network** page and the home page compare your records with what these have seen:

- the **Scan** button on a network, **Scan now** on the home page, and scheduled scans
- a UniFi sync

The **Ping Scan** and **Nmap Scanner** pages do not count towards that comparison.

## Tips

- Use tags to group networks by location, function, or environment
- The subnet map gives an instant visual of where free space exists
