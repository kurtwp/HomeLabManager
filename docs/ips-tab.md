# IPs Tab

The **IPs** tab provides a centralized view of every IP address tracked in your home lab — whether discovered automatically via UniFi sync, Nmap scans, or added manually. It supports filtering, tagging, device linking, and detailed per-IP views.

## Accessing the IPs Tab

Open **IPAM** in the side menu, then the **IP Addresses** tab, or navigate to `/ips`.

## IP Address List

The main view displays all tracked IP addresses as cards, sorted numerically. Each card shows:

- **Status indicator** — 🟢 Active, 🔴 Inactive, ⚪ Unknown
- **IP Address** — in monospace font, clickable to open the detail page
- **Hostname** — resolved or manually entered name
- **Assignment Type** — badge showing STATIC, DHCP, or RESERVED
- **Source** — how the IP was discovered:
  - `UniFi` — synced from UniFi controller (client)
  - `Infra` — UniFi infrastructure device
  - `Nmap` — found via network scan
  - `Manual` — added by hand
  - `ping_scan` or `snmp_discovery` — found by Ping Scan or SNMP Discovery
- **Live/Stale status** — for Active IPs, a badge shows whether the address is currently connected to the UniFi network:
  - `LIVE` (green) — the IP is in the controller's current client/lease list
  - `STALE` (orange) — the IP is marked Active but no longer appears in live leases
  - Hidden entirely when the UniFi controller is unreachable (a note is shown above the list)
- **Tags** — color-coded chips
- **Network name** — which subnet the IP belongs to
- **Last seen** — timestamp of last activity
- **Delete button** — remove with confirmation

### Filtering

Three filters are available and apply automatically when changed:

| Filter | Options |
|--------|---------|
| Network | All Networks, or a specific subnet |
| Status | All, Active, Inactive |
| Tag | All Tags, or a specific tag |

A count of matching IPs is shown above the list (e.g. "47 IPs").

### Adding an IP

Click **Add IP** to open the creation dialog:

| Field | Required | Description |
|-------|----------|-------------|
| IP Address | Yes | The address (e.g. `192.168.1.50`) |
| Network | Yes | Which subnet it belongs to |
| Hostname | No | DNS name or friendly label |
| MAC Address | No | Hardware address (AA:BB:CC:DD:EE:FF) |
| Assignment Type | No | Static, DHCP, or Reserved (defaults to Static) |
| Notes | No | Markdown-formatted notes |

### Deleting IPs

- **Individual** — red trash icon on any IP card (with confirmation)
- **Bulk** — the **⋮** button beside **Add IP** has **Delete all IP addresses…**, which removes every IP address after a confirmation. Earlier history is kept, but the bulk delete is not logged, notes are not archived and linked devices stay.

When a single IP is deleted:
- Its linked device is also removed if it was the only IP associated with that device (if the device has other IPs, only the IP is deleted)
- Notes attached to the IP are **archived** (not permanently deleted) with the original IP address and hostname stored for future reference
- Archived notes don't appear on newly created IPs but remain in the database for retrieval

## IP Detail Page

Click any address to open it.

### Header

The address, hostname, status and network, with **Wake** (when a MAC is recorded), **Edit** (hostname, MAC, type) and **Delete**.

### Who has had this address

A 30-day strip (seen, monitor down, not seen) and the devices that held the address. It is built from scans and UniFi syncs, one entry per device per day, so it starts from the first check after upgrading.

### Services on this address

**Find services** tries common TCP ports. Name what it finds, open web services, or add a port to the Port Monitor. Existing port monitors appear here too.

### Record

MAC and maker, type, dates, linked device and monitor uptime. It also notes other addresses using the same MAC, which is normal for one machine with two addresses.

### Get an address

Also on the home page and each network. It offers the lowest address that is not recorded, monitored, inside the DHCP range or seen in the last 30 days, and where nothing answers ping, common TCP ports or ARP. Anything that could not be checked is listed. ARP only works on the server's own network, so on other networks a device that ignores everything can be missed. **Reserve it** records the address as reserved.

### Device Type Assignment
A dropdown lets you assign or change the device type for the IP. This works by:
1. If the IP is already linked to a device, it updates that device's type
2. If not linked, it looks for an existing device matching the MAC or hostname
3. If no matching device exists, it creates a new one automatically

This is a quick way to classify discovered IPs without navigating to the Devices tab.

### Notes
A full Markdown notes editor for recording configuration details, access info, or anything relevant. Notes are saved per-IP.

### Tags
Assign and remove tags for categorization and filtering. Tags are shared across the system (IPs, devices, networks).

## IP Data Model

Each IP address record contains:

| Field | Type | Description |
|-------|------|-------------|
| address | String | The IP address (IPv4 or IPv6) |
| hostname | String | DNS name or manual label |
| mac_address | String | Hardware MAC address |
| assignment_type | Enum | `static`, `dhcp`, or `reserved` |
| status | Enum | `active`, `inactive`, or `unknown` |
| source | String | How it was discovered (`unifi_client`, `unifi_device`, `nmap_scan`, `ping_scan`, `snmp_discovery`, `manual`) |
| notes | Text | Markdown notes |
| last_seen | DateTime | Last time the host responded |
| network_id | FK | Parent network/subnet |
| device_id | FK | Linked device (optional) |

## How IPs Are Populated

IPs can enter the system through several paths:

1. **UniFi Sync** — clients and infrastructure devices discovered from the UniFi controller
2. **Network scan** — hosts found by the Scan button on a network, or a scheduled scan
3. **Nmap Scanner and Ping Scan** — results saved from those pages
4. **SNMP Discovery** — devices saved from a discovery
5. **Manual Entry** — added via the Add IP dialog, **Get an address** or Quick add on the home page
6. **Import** — bulk imported via CSV on the Import/Export page
7. **Adopt from DHCP Leases** — one click per lease on the [DHCP lease viewer](dhcp-leases)

## Relationship to Other Features

- **Networks** — every IP belongs to a network. The network detail page shows all its IPs as a table or a subnet map.
- **Devices** — IPs can be linked to devices. The device detail page shows all associated IPs.
- **Home page** — lists addresses that need you and what changed in the last 24 hours.
- **Tags** — shared tagging system for cross-cutting organization.
- **History** — IPs added, edited or deleted one at a time are logged. Bulk deletes and CSV imports are not.
- **Search** — IPs are searchable by address, hostname, or notes content.

## Tips

- Use the Status filter to quickly find inactive/stale IPs that may need cleanup
- The source badges help you understand how each IP was discovered
- Assign device types directly from the IP detail page for quick classification
- MAC address lookups automatically identify the manufacturer — useful for identifying unknown devices
- Use tags like "critical", "IoT", or "guest" to organize IPs across subnets
- Check **Changed in the last 24 hours** on the home page to see what's new
