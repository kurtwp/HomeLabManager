# Monitoring

The **Monitoring** pages provide continuous monitoring of your infrastructure — checking host availability, service ports, and firmware versions. All monitors share the same underlying engine with configurable intervals, retries, notifications, and historical graphing.

Open **Monitoring** in the side menu. Its pages are tabs along the top; the Firmware Tracker is a tab under **Devices**. A badge in the header shows how many monitored hosts are down.

## Menu Items

| Item | Route | Purpose |
|------|-------|---------|
| Uptime Monitor | `/uptime` | Ping (ICMP) monitoring of host reachability |
| Monitoring Wall | `/wall` | Read-only dashboard for a second monitor or a TV (see the Monitoring Wall topic) |
| Port Monitor | `/port-monitor` | TCP port monitoring of service availability |
| SSL Certificates | `/ssl-tracker` | Monitor TLS certificate expiry dates |
| Domain Tracker | `/domain-tracker` | Monitor domain registration expiry dates |
| Firmware Tracker | `/firmware` | Track UniFi device firmware versions |

---

## Uptime Monitor

**Purpose:** Continuously ping hosts to verify they're reachable on the network.

**Access:** Monitoring → Uptime Monitor, or `/uptime`

### Adding a Monitor

Click **Add Host** and configure:

| Field | Required | Description |
|-------|----------|-------------|
| Name | Yes | Friendly label (e.g. "Main Server") |
| IP Address | Yes | Target host to ping |
| Profile | Yes | Preset timing or Custom |

### Monitoring Profiles

| Profile | Heartbeat Interval | Retries | Retry Interval | Time to Alert |
|---------|-------------------|---------|----------------|---------------|
| Standard / Internal Devices | 60 seconds | 3 | 30 seconds | ~90 seconds |
| Critical Infrastructure | 30 seconds | 2 | 10 seconds | ~20 seconds |
| Non-Critical / IoT Devices | 300 seconds (5 min) | 3 | 60 seconds | ~3 minutes |
| Custom | User-defined | User-defined | User-defined | Varies |

### How It Works

1. The scheduler pings each enabled host at its configured interval
2. If a ping fails, it enters retry mode (faster checks at the retry interval)
3. Only after all retries are exhausted is the host marked "down"
4. Notifications fire on status transitions (up → down, down → recovered)
5. **Reminder notifications** are sent every 24 hours while a host remains down
6. Every check records latency for historical graphing

### Keeping and Archiving Ping Results

Every check is stored, which adds up: a few dozen monitors can reach millions of results in months. **Keep in the database for** at the bottom of the Uptime page sets how long they stay there:

- 30 days, 90 days, 180 days, 1 year, or **Everything** (the default, nothing is archived)
- Older results, including those from port monitors, move to the archive every night at 03:30 server time, a whole day at a time
- Monitors, their overall uptime percentages and the up/down events stay in the database
- The archive is one zipped CSV file per day (UTC) in the `archive/` folder, for example `archive/2026/pings_2026-07-11.zip`. You can open it in a spreadsheet
- Each file is read back and checked before anything is deleted from the database. If that fails, nothing is deleted and the Uptime page says why
- Archive files are kept until you delete them. They are not part of database backups; use **Download archive** on the Backup & Restore page. Results of monitors you have removed are only in the files
- Archiving makes room inside the database file but doesn't shrink it. Use **Compact database** on the Backup & Restore page for that

### Features

- Clickable status filter badges (Up / Down) on the list page
- Quick check button for instant manual ping
- Edit monitors: name, IP, interval, retries, enable/disable
- The home page lists hosts that are down, and shows how many monitors are up

### Detail Page

Click any host card to see `/uptime/{id}`:

- **Heartbeat bar** — colored blocks showing recent check results
- **Stats row:** Current ping, Avg ping (24h), Uptime (24h), Uptime (30d)
- **Response time chart** — line graph with selectable range (1h–24h), downtime shown as red bands
- **History** — pick a day to see its response times, uptime and failed checks. Older days come from the archive
- **Recent events** — status change history

Times on this and every other page are the server's local time. If they are off by whole hours, check the server's time zone with `timedatectl`. The list of backups is the exception: it shows UTC and says so.

---

## Port Monitor

**Purpose:** Check that specific TCP services are responding (HTTP, SSH, DNS, databases, etc.).

**Access:** Monitoring → Port Monitor, or `/port-monitor`

### Adding a Port Monitor

Click **Add Port Monitor** and configure:

| Field | Required | Description |
|-------|----------|-------------|
| Name | Yes | Friendly label (e.g. "Web Server HTTPS") |
| IP Address | Yes | Target host |
| TCP Port | Yes | Port number to check |
| Check Interval | Yes | How often to check (30s–5min) |
| Retries | Yes | Failed checks before alerting |
| Retry Interval | Yes | Time between retries |

### Common Port Shortcuts

Quick-select buttons in the add dialog:

| Port | Service | Port | Service |
|------|---------|------|---------|
| 80 | HTTP | 3389 | RDP |
| 443 | HTTPS | 3306 | MySQL |
| 22 | SSH | 5432 | PostgreSQL |
| 53 | DNS | 6379 | Redis |
| 8080 | Alt HTTP | 8443 | UniFi |
| 21 | FTP | 25 | SMTP |

### Multiple Ports Per IP

The same IP can have multiple port monitors. Example:
- `192.168.2.10` — Ping (via Uptime Monitor)
- `192.168.2.10:80` — HTTP
- `192.168.2.10:443` — HTTPS
- `192.168.2.10:22` — SSH

Each runs independently with its own status and history.

### How It Works

1. Opens a TCP socket to the target IP:port
2. If connection succeeds, the service is "up" — connection time is recorded as latency
3. If connection is refused or times out, the service is "down"
4. Same retry logic as uptime monitoring before alerting

### Detail Page

Same as uptime monitors but labeled "TCP Port :443" with Y-axis showing "TCP Connect Time (ms)".

### Difference from Uptime Monitor

| | Uptime Monitor | Port Monitor |
|---|---|---|
| Checks | Host reachability (ICMP ping) | Service availability (TCP port) |
| Measures | Ping latency | TCP connect time |
| Use case | Is the device on? | Is the service running? |

A host can respond to ping while a service on it is down — that's why you'd monitor both.

---

## SSL Certificates

**Purpose:** Monitor TLS/SSL certificate expiry dates on internal HTTPS services.

**Access:** Monitoring → SSL Certificates, or `/ssl-tracker`

**Features:**
- Checks any host:port for certificate details (works with self-signed certs)
- Automatic checks every 12 hours
- Notifications when certs enter the warning window (configurable: 7/14/30/60/90 days)
- Test Connection button before saving
- Status badges: Valid, Expiring Soon, Expired, Error
- Shows issuer, subject, validity dates, days remaining

**Common services to monitor:** UniFi (443), Proxmox (8006), Synology (5001), Home Assistant (8123)

See [SSL Tracker](ssl-tracker) for full documentation.

---

## Domain Tracker

**Purpose:** Monitor domain registration expiry dates via WHOIS lookup.

**Access:** Monitoring → Domain Tracker, or `/domain-tracker`

**Features:**
- WHOIS-based lookup for registrar, creation/expiry dates, name servers
- Automatic daily checks
- Notifications when domains enter the warning window
- Auto-renew flag for tracking which domains need manual attention
- Test WHOIS Lookup button before saving
- Status badges: Valid, Expiring Soon, Expired

**Requires:** `whois` package (`sudo apt install whois`)

See [Domain Tracker](domain-tracker) for full documentation.

---

## Firmware Tracker

**Purpose:** Monitor UniFi device firmware versions and get notified of available updates.

**Access:** Devices → Firmware Tracker, or `/firmware`

The Firmware Tracker monitors two distinct things:

1. **Device firmware** — the firmware running on individual UniFi devices (APs, switches, gateways), via the local Integration API.
2. **Controller / application updates** — updates to the UniFi *applications* themselves (Network, Protect, Access, Talk, etc.) running on your console, via the cloud Site Manager API.

### How It Works — Device Firmware

1. Pulls device data from the UniFi Integration API
2. Reads the `firmwareUpdatable` flag and available upgrade version for each device
3. Tracks each device by MAC address
4. When a new update is detected, sends a notification
5. Runs automatically every 6 hours via the scheduler

### How It Works — Controller / Application Updates

The local Integration API **cannot** see controller/application-level updates (for example, "Network Update Available" shown in the UniFi UI). Only the cloud **Site Manager API** (`api.ui.com`) exposes them.

1. Queries `GET https://api.ui.com/v1/hosts` using your `UNIFI_CLOUD_API_KEY`
2. Reads each console's `reportedState.controllers[]` list
3. For each application, compares `version` (current) against `updateAvailable`
4. Surfaces updates like `network 10.5.67 → 10.6.101` or `access → 4.3.7+12090`
5. Fires notifications and webhook triggers when a new update is first detected
6. Runs automatically every 6 hours via the scheduler

> **Note:** If `UNIFI_CLOUD_API_KEY` is not set, the Controller & Application Updates section shows a hint explaining how to configure it. Device firmware tracking still works without it.

### Firmware Page

- **Summary cards:** Total tracked, up-to-date, updates available
- **Controller & Application Updates section:** Cards for any UniFi application with an update available (Network, Protect, Access, etc.), plus a table of up-to-date applications per console
- **Updates Available section:** Highlighted cards showing device name, current version, available version
- **Up to Date section:** Table of devices running latest firmware
- **Manual check button:** Run an immediate scan of both device firmware and controller updates (shows spinner while checking)
- **Firmware Change History:** Table of all detected version changes with old → new version and timestamp

### Data Tracked

| Field | Description |
|-------|-------------|
| Device MAC | Unique identifier |
| Device Name | From UniFi |
| Model | Hardware model |
| Current Version | Running firmware |
| Available Version | Upgrade available (if any) |
| Last Checked | When last scanned |
| Last Updated | When firmware version changed |

### Notifications

When a firmware update is newly detected, an alert is sent through all enabled notification channels (email, webhook, Pushover, Telegram) with low priority.

### Requirements

- **Device firmware:** UniFi Integration must be configured (API key, base URL, site ID in `.env`), and devices must be managed by the UniFi controller
- **Controller / application updates:** the Site Manager cloud API key (`UNIFI_CLOUD_API_KEY`) must be set in `.env` — get it from unifi.ui.com → Settings → API Keys (read-only key is fine)

---

## On the Home Page

Under **Needs attention**, the home page lists monitors that are down and certificates and domains that are inside their alert days. A link at the bottom shows how many monitors are up, and the badge in the header shows how many are down. See the Home Page topic.

---

## Notifications

All three monitor types integrate with the notification system:

| Event | Source | Priority |
|-------|--------|----------|
| Host down | Uptime Monitor | High |
| Host still down (24h reminder) | Uptime Monitor | High |
| Host recovered | Uptime Monitor | Normal |
| Service port down | Port Monitor | High |
| Service still down (24h reminder) | Port Monitor | High |
| Service recovered | Port Monitor | Normal |
| Firmware update available | Firmware Tracker | Low |
| SSL certificate expiring | SSL Certificates | Normal (High at 7 days or less) |
| Domain registration expiring | Domain Tracker | Normal (High at 7 days or less) |

The 24-hour reminder repeats daily until the host/service recovers or the monitor is removed.

Configure notifications at Admin → Notifications or see the [Notifications](notifications) documentation.

---

## Tips

- Use Uptime Monitor for "is the device on the network?" checks
- Use Port Monitor for "is the service running?" checks  
- Monitor both ping + key ports on critical servers for complete coverage
- Shorter intervals (30s) for production services, longer (5min) for non-critical
- The detail page heartbeat bar gives instant visual status at a glance
- Check firmware weekly to stay on top of security patches
- Notifications ensure you know about issues even when not looking at the home page
