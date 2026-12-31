# Discovery Features

The **Discovery** section in the side menu provides the network scanning and device discovery tools available in the Home Lab Manager.

> **Which scans feed Records vs. network?** Only the **Scan** button on a network, **Scan now** on the home page, scheduled scans and UniFi syncs. The Nmap Scanner and Ping Scan pages save addresses, but the Records vs. network page and the home page do not compare what they saw with your records.

---

## Menu Items

| Tool | Route | Description |
|------|-------|-------------|
| UniFi Sync (Local) | `/unifi` | Pull data from your local UniFi controller |
| Site Manager (Cloud) | `/site-manager` | Cloud API for cross-site UniFi overview |
| Firewall Rules | `/firewall` | View firewall policies from the UDM SE |
| SNMP Discovery | `/snmp` | Query devices for system info via SNMP |
| Nmap Scanner | `/nmap` | Run nmap commands with GUI interface |
| Ping Scan | `/ping-scan` | Fast ICMP host discovery using fping/ping |
| Scheduled Scans | `/scheduler` | Configure recurring automatic scans |

---

## UniFi Sync (Local)

**Purpose:** Pull networks, devices, and clients directly from your local UniFi controller.

**Requirements:**
- UniFi API key (generated at Console → Integrations)
- Console IP reachable from the server
- Set `UNIFI_API_KEY`, `UNIFI_BASE_URL`, `UNIFI_SITE_ID` in `.env`

**Capabilities:**
- **Test Connection** — verify API key and connectivity
- **Sync Networks** — pulls VLANs/subnets with gateway and DHCP range
- **Sync Devices** — pulls APs, switches, gateways with IPs and device types
- **Sync Clients** — pulls all connected clients with hostnames and MACs
- **Sync Everything** — one-click full sync

**Behavior:**
- Automatically classifies IPs as Static or DHCP based on DHCP ranges
- Marks disconnected clients as inactive after each sync
- Detects duplicates by MAC address and hostname
- Tags IPs with source (`unifi_client`, `unifi_device`)
- Infrastructure devices get their management IPs linked

A sync runs in the background, so you can leave the page and come back to the result.

**Debug:** Expandable "Raw API Data" section shows actual JSON responses from the controller.

---

## Site Manager (Cloud)

**Purpose:** Cross-site overview of all UniFi deployments via Ubiquiti's cloud API.

**Requirements:**
- Cloud API key from unifi.ui.com → Settings → API Keys
- Set `UNIFI_CLOUD_API_KEY` in `.env`

**Tabs:**
- **Hosts** — list all controllers (UDM SE, UCK, etc.) with firmware info
- **Sites** — all sites across all hosts with device counts
- **Devices** — all devices across all sites (current + previous locations)
- **ISP Metrics** — latency, uptime, outages and packet loss for each internet connection, with history, alerts and reports

**ISP Metrics Details:**
- Loads when you open the tab; **Refresh** fetches the readings again
- **24 hours / 7 days / 30 days / 90 days / 1 year** sets the range of the charts. 24 hours uses 5-minute readings (`/v1/isp-metrics/5m`), the others hourly ones (`/v1/isp-metrics/1h`), which can run a few hours behind
- Shows the latest reading per ISP: latency, uptime, packet loss and downtime. Plan download and upload are the speeds UniFi has on file for the connection, not a speed test
- **Uptime** table: uptime, outages, longest outage and total downtime per ISP over 24 hours, 7 days and 30 days, plus 90 days and 1 year once there is enough history. Time without data is listed, not counted
- **ISP comparison**, for consoles with two or more connections: latency, hours with packet loss, and whether all connections went down together, over the range you pick
- **Latency** chart: average (thick line) and highest (thin line) per ISP. A break in the line means no readings
- **Packet loss and downtime** strip: each cell shows the worst reading in its time span
- **Incidents**: every outage and packet loss in the chosen range, newest first, with when, how long and the worst loss. 24 hours is more detailed, so it lists short packet loss that the longer ranges don't
- **When … has trouble**: weekdays and hours with packet loss or downtime over the last 30 days
- Times are in the server's time zone
- **Saved history**: UniFi keeps about 30 days, so the app saves the hourly readings every hour and keeps them for 2 years. 90 days and 1 year fill in as history builds up. After you change ISP on a port, the tab shows only the new ISP's history
- Supports multiple WANs (wan, wan2) if configured
- Expandable table with the readings in the range, newest first (the last 30 days for the longer ranges)
- **Download CSV**: every reading in the range that is showing, for a spreadsheet or to show your ISP
- **Reports**: a summary of any of the last 12 weeks or months: uptime and how it compares with the period before, outages, downtime, average latency and hours with packet loss. **Send now** sends it to your notification channels. **Send automatically** does so every week, every month or both (off by default): weekly on Mondays and monthly on the 1st, from 08:00. Reports use saved history, so the first ones may cover only part of a period
- **Alerts** when a connection goes down, recovers, or loses 5% or more of its packets for 15 minutes. See [Notifications](notifications)
- Requires: UniFi OS 5.0.3+, Network App 8.3.32+

---

## Firewall Rules

**Purpose:** View firewall policies from your UniFi Dream Machine without opening the UniFi console.

**Access:** Discovery → Firewall Rules, or `/firewall`

**Data source:** Integration API `GET /v1/sites/{siteId}/firewall/policies` + `/firewall/zones`

**Features:**
- **Summary cards** — total rules, enabled count, user-defined count
- **Rules table** — sortable by order (precedence), name, action, and status
- **Zone resolution** — zone IDs resolved to names, and network IDs inside each zone mapped to VLAN/network names
- **Rule detail dialog** — click any row for full details: action, source/destination zones, IP version, connection state filters, logging, origin, traffic filter
- **Refresh button** — re-fetch from the controller on demand

**Read-only:** Rules are managed in the UniFi console; this page only displays them.

See [Firewall Rule Viewer](firewall-viewer) for full documentation.

---

## DHCP Leases

**Purpose:** See active DHCP leases and statically assigned clients on your UniFi network.

**Access:** IPAM → DHCP Leases, or `/dhcp-leases`

**Data source:** Legacy controller API `GET /proxy/network/api/s/default/stat/sta` — the Integration API has no lease endpoint, and `stat/dhcpd` is not exposed on this firmware.

**Features:**
- **Summary cards** — total clients, DHCP leases, static, expiring/expired
- **Clients table** — IP, hostname, MAC, vendor, network, VLAN, lease expiry, time left, connected uptime, and static/DHCP type
- **Live search filter** — filter by IP, hostname, or MAC as you type
- **Lease countdown** — "Time Left" shows remaining lease time; ⚠️ warning under 1 hour
- **Read-only** — no lease changes are made

See [DHCP Lease Viewer](dhcp-leases) for full documentation.

---

## SNMP Discovery

**Purpose:** Query network devices for detailed system information via SNMP protocol. Ideal for non-UniFi environments — auto-creates devices with type and manufacturer identification.

**Requirements:**
- `snmpget` and `snmpwalk` installed (`sudo apt install snmp`)
- Target devices must have SNMP enabled with correct community string

**SNMP Versions Supported:**
- **SNMPv1** — community string only
- **SNMPv2c** (default) — community string only
- **SNMPv3** — username, security level, auth/priv protocols and passwords

**Tabs:**
- **Query Single Device** — enter an IP, get full system info
- **Scan Network** — probe all known IPs in a network for SNMP-enabled devices
- **Query Known Devices** — SNMP query all IPs in the database

**Information Gathered:**
- System name, description, location, contact
- Uptime
- Object ID (used for device type identification)
- Interface count with details (name, status up/down, speed, MAC)

**Actions on Results:**
- **Save as Note** — store SNMP results as a markdown note on the IP
- **Create/Update Device** — auto-create a Device record with:
  - Device type identified from sysObjectID (Switch, Router, AP, Server, NAS)
  - Manufacturer identified from OID and sysDescr (Cisco, MikroTik, HP, Synology, etc.)
  - Location from SNMP sysLocation
  - Linked to the IP address automatically

**Device Type Identification (from sysObjectID):**

| OID Prefix | Manufacturer | Type |
|------------|-------------|------|
| 1.3.6.1.4.1.9 | Cisco | Switch |
| 1.3.6.1.4.1.14988 | MikroTik | Router |
| 1.3.6.1.4.1.2636 | Juniper | Router |
| 1.3.6.1.4.1.11 | HP/Aruba | Switch |
| 1.3.6.1.4.1.41112 | Ubiquiti | Access Point |
| 1.3.6.1.4.1.674 | Dell | Server |
| 1.3.6.1.4.1.6876 | VMware | Server |
| 1.3.6.1.4.1.8072 | Net-SNMP | Server (Linux) |
| 1.3.6.1.4.1.6574 | Synology | NAS |
| 1.3.6.1.4.1.24681 | QNAP | NAS |

**Workflow for Non-UniFi Users:**
1. Add networks manually or via CIDR
2. Press **Scan** on the network (or run a Ping Scan) to discover active hosts
3. Run SNMP Scan on the discovered IPs
4. Click "Create/Update Device" on each responding device
5. Result: full device inventory with types, manufacturers, and locations — no UniFi required

---

## Nmap Scanner

**Purpose:** Run nmap scans with a full GUI — port scanning, OS detection, service version identification.

**Requirements:**
- `nmap` installed (`sudo apt install nmap`)
- For privileged scans: `echo "$USER ALL=(ALL) NOPASSWD: /usr/bin/nmap" | sudo tee /etc/sudoers.d/nmap`

**Tabs:**
- **Quick Scan** — pick target + scan type from presets
- **Custom Command** — enter any nmap arguments freeform

**Quick Scan Presets:**
| Scan Type | Command | Requires Sudo |
|-----------|---------|:-------------:|
| Ping Scan | `-sn` | No |
| SYN Scan | `-sS` | Yes |
| TCP Connect | `-sT` | No |
| Service Version | `-sV` | No |
| Service + OS | `-sV -O` | Yes |
| Aggressive | `-A` | Yes |
| Common Ports | `-p 1-1024` | No |
| All Ports | `-p-` | Recommended |

**Features:**
- "Run as root (sudo)" toggle for privileged scans
- Timing options (T2–T5)
- Extra arguments field
- Results parsed into expandable host cards with port tables
- Raw output always available
- "Save Results to Database" — saves OS/port info as Notes on each IP
- Clear button to reset inputs
- Background thread execution (no "Connection lost" on long scans)
- 30-minute timeout for large scans

---

## Ping Scan

**Purpose:** Fast ICMP host discovery — find what's alive on a network.

**Requirements:**
- `fping` recommended (`sudo apt install fping`) — ~1 second for a /24
- Falls back to threaded `ping` if fping not installed (~5 seconds for a /24)

**Features:**
- Select target by typing CIDR or picking from known networks
- Configurable timeout (1–5 seconds)
- Results show IP, hostname (reverse DNS), and latency
- Automatically saves discovered IPs to the database
- Classifies as Static or DHCP using DHCP range settings
- Shows scan method badge (`fping` or `ping`)
- Summary badges: alive count, no-response count, new IPs added, updated

**How it Saves:**
- New IPs are created with source `ping_scan`
- Existing IPs get `last_seen` and `status` updated
- IPs not matching any network in the DB are skipped

---

## Scheduled Scans

**Purpose:** Configure recurring automatic network scans on a schedule.

**Features:**
- Schedule ping scans per-network
- Configurable intervals: 15min, 30min, 1h, 2h, 6h, 12h, 24h
- View active schedules with next run time
- Remove scheduled jobs
- Schedules are saved in the database and restart with the app; a scan that fell due while it was down runs a minute after startup
- Uses APScheduler background scheduler

**How it works:**
- Scheduled jobs run the same scan as the **Scan** button: `nmap -sn`, or ping if `nmap` is not installed
- Discovered hosts are added to the database automatically
- Missing hosts are marked inactive, except static addresses and addresses seen in the last hour
- What a scheduled scan changed appears on the home page under **Changed in the last 24 hours**

---

## MAC OUI Fingerprinting

**Where:** Shown on the IP detail page in the Record card.

**What it does:** Resolves the first 3 bytes of a MAC address to the manufacturer/vendor name using the IEEE OUI database.

**Examples:**
- `60:22:32:89:B4:34` → Ubiquiti Inc
- `F4:39:09:49:57:57` → Hewlett Packard
- `3C:8D:20:E4:CD:2D` → Google Inc

**Database:** `mac-vendors.txt` in the project root (39,719 entries). Loaded into memory at startup.

---

## Comparison of Scan Methods

| Method | Speed (/24) | Finds | Root Needed | Adds to DB |
|--------|-------------|-------|:-----------:|:----------:|
| fping | ~1 sec | Alive hosts | No | Yes |
| Threaded ping | ~5 sec | Alive hosts | No | Yes |
| nmap -sn | ~5 sec | Alive hosts (ARP on local) | No | Yes (via network scan button) |
| nmap -sV | 5-30 min | Ports + services | No (sudo better) | Yes (Save button) |
| nmap -A | 15-30 min | OS + ports + services | Yes | Yes (Save button) |
| SNMP | ~2 sec/host | System info, interfaces | No | Yes (Save button) |
| UniFi Sync | ~3 sec | Clients, devices, networks | No | Yes (auto) |

---

## Recommended Workflow

1. **First time setup:** Sync from UniFi (if available) or manually add a network
2. **Initial discovery:** Press **Scan** on the network, or run a Ping Scan
3. **Detailed info:** Run nmap Service + OS detection on specific IPs of interest
4. **SNMP:** Query managed switches/servers that have SNMP enabled
5. **Ongoing:** Set up scheduled scans for continuous discovery
6. **Classify:** Click IPs to set device types for newly discovered hosts
