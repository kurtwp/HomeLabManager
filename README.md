<div align="center">

<img src="assets/readme/banner.svg" alt="Home Lab Manager: know every address on your network" width="100%">

<br>

[![Python 3.14](https://img.shields.io/badge/Python-3.14-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![NiceGUI](https://img.shields.io/badge/UI-NiceGUI-5898d4?style=for-the-badge)](https://nicegui.io/)
[![SQLite](https://img.shields.io/badge/Data-SQLite-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://sqlite.org/)
[![UniFi optional](https://img.shields.io/badge/UniFi-optional-0559C9?style=for-the-badge&logo=ubiquiti&logoColor=white)](#-configuration)
[![License](https://img.shields.io/badge/License-PolyForm_Noncommercial-8b5cf6?style=for-the-badge)](LICENSE)

**[Quick start](#-quick-start)** · **[The tour](#-the-tour)** · **[Features](#-everything-in-the-box)** · **[API](#-rest-api)** · **[Docs](docs/)**

</div>

---

**Your spreadsheet says the printer is at `.40`. The printer disagrees.**

Home Lab Manager is a self-hosted IPAM and equipment tracker that writes your network down, then keeps checking whether what you wrote is still true. One app, a SQLite database, your own hardware.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/readme/home-light.png">
  <img alt="Dashboard listing what needs attention: a host that is down, a different device on an address, a moved printer, and expiring certificate, warranty and domain" src="assets/readme/home.png">
</picture>

<p align="center"><sub>Every screenshot here shows a made-up demo network.</sub></p>

<p align="center">🆕 <b><a href="#the-monitoring-wall">The Monitoring Wall</a></b>: your whole network on a second monitor, or the living room TV.</p>

## ✨ Why you might keep it open

| Feature | What it does for you |
|---|---|
| 🚨 **It tells you what needs you** | Hosts that are down, strangers on your addresses, expiring certificates, domains and warranties, all in one list. |
| 🔍 **It checks your records** | Records vs. network shows where the two disagree. Fix most differences with one click, or ignore them. |
| 🕰️ **It remembers** | Who has had each address over the last 30 days, and which services answer on it. |
| 🎯 **It finds you a free address** | Checked against records, past use, ping, common ports and ARP before it is offered. |
| 💥 **It answers "what if this switch dies?"** | A map drawn from UniFi port data lists the devices and services you would lose. |
| 📺 **It fills a spare screen** | A read-only wall for a second monitor or a TV: what needs you, every address, internet and ping times. |
| 🌍 **It keeps your provider honest** | Latency, outages and packet loss for each internet connection, for up to a year, with alerts and reports. |

## 📸 The tour

### The Monitoring Wall
Leave it open and glance at it. Every dot is an address, and when one you monitor goes down, it lights up with its name. Point at a dot to see what it is, or click to open it. It only shows things, so a viewer account is all the screen needs.

<img src="assets/readme/wall-mix.webp" alt="Monitoring Wall, Mix view: a glowing map of 101 addresses with backup-box marked as down, surrounded by what needs attention, gateway load, recent changes, upcoming expiry dates, network use, internet latency and ping times">

There are three views to choose from. On larger screens everything grows to fit, and **TV size** makes it readable from the couch.

<table>
<tr>
<td width="50%"><img src="assets/readme/wall-orbit.webp" alt="Orbit view: a large address map with a timeline of outages, packet loss, changes and scans over the last 24 hours"></td>
<td width="50%"><img src="assets/readme/wall-tv.webp" alt="Neon view in TV size: large internet chart, monitors, network use and gateway load"></td>
</tr>
<tr>
<td align="center"><sub><b>Orbit</b>, with a timeline of the last 24 hours</sub></td>
<td align="center"><sub><b>Neon</b>, in TV size</sub></td>
</tr>
</table>

Setting one up: **[Monitoring Wall guide](docs/monitoring-wall.md)**

### Is it you, or your internet provider?
With UniFi Site Manager connected, see each connection's latency, outages and packet loss side by side, from the last 24 hours up to a year. Get an alert when one goes down, and a weekly or monthly report.

<img src="assets/readme/internet.png" alt="Internet health for two providers over 30 days: a latency chart, a strip showing packet loss and downtime, and a list of incidents">

### Records vs. network
Moved, renamed or swapped devices show up side by side with what you wrote down.

<img src="assets/readme/moved-device.gif" alt="Animated demo: the dashboard reports a moved printer, Review opens Records vs. network, Follow it updates the record, and the dashboard drops from 7 things to 6">

### What breaks if this breaks?
With UniFi connected, click any switch or access point to see everything behind it.

<img src="assets/readme/map.png" alt="Network map with a panel listing what would be lost if the core switch failed">

### Every address has a story
Thirty days of history, the services that answer, and a Wake-on-LAN button.

<img src="assets/readme/address.png" alt="Address page with a 30 day history strip and a list of services">

### See the whole subnet at a glance
Static, DHCP, reserved, inactive and free, one square each.

<img src="assets/readme/subnet.png" alt="Subnet map of a /24 with each address coloured by type">

<details>
<summary><b>More: what is on every switch port</b></summary>
<br>
<img src="assets/readme/ports.png" alt="Ports view listing what is plugged into each switch and access point">
</details>

## 🚀 Quick start

```bash
git clone https://github.com/kurtwp/HomeLabManager.git
cd HomeLabManager

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env      # then edit it
python main.py
```

Open **http://localhost:8080**, add a network, press **Scan now**.

> [!IMPORTANT]
> Login is off until the first account exists, and the app listens on all interfaces by default. Go to `http://localhost:8080/login` and create your admin account before anyone else on your network does. The REST API stays off until you set an `API_KEY` in `.env`.

**You need:** Python 3.14 (3.11 or newer should also work, but only 3.14 has been tested). `nmap` is recommended for scanning, with ICMP ping as the fallback.

Running it for real? The **[installation guide](INSTALL.md)** covers Ubuntu, a systemd service, backups and upgrades.

## 🧭 How it works

```mermaid
flowchart LR
    A["nmap · ping · SNMP"] --> C
    B["UniFi (optional)"] --> C
    U["You · CSV import"] --> R
    C["What was seen"] <-->|compare| R["What you wrote down"]
    R --> DB[("SQLite")]
    C --> DB
    DB --> W["Web UI"]
    DB --> API["REST API"]
    DB --> N["Email · Discord · Slack · Pushover · Telegram"]
```

## 🧰 Everything in the box

<details open>
<summary><b>🌐 Addresses and networks</b></summary>

- Networks and VLANs with clickable subnet maps
- Static, DHCP and reserved assignments with status tracking
- Address history, services, and **Get an address**
- Records vs. network comparison and conflict detection
- DHCP lease view and IPv4/IPv6 calculator

</details>

<details>
<summary><b>🖥️ Devices and discovery</b></summary>

- Inventory with types, manufacturer, model, locations and custom fields
- Scanning with nmap or ping, SNMP discovery, hostname resolution
- UniFi sync of networks, devices and clients, firmware tracking, Site Manager cloud API, firewall rule viewer
- Network map and switch port view (UniFi)
- MAC watchlist and Wake-on-LAN

</details>

<details>
<summary><b>📡 Monitoring and alerts</b></summary>

- [Monitoring Wall](docs/monitoring-wall.md): a read-only, full-screen dashboard for a second monitor or a TV, with three views and a TV size
- Uptime (ping) and port monitors, with a zipped archive of old results you can browse by day
- Internet connection health per ISP: latency, uptime, outages and packet loss from the last 24 hours up to a year, with saved history, outage alerts, weekly and monthly reports, and CSV export (UniFi Site Manager)
- SSL certificate, domain expiry and warranty tracking
- Email, webhook (Discord/Slack), Pushover and Telegram, with per-event channel choices
- Scheduled scans and checks

</details>

<details>
<summary><b>📝 Notes, records and access</b></summary>

- Markdown notes on addresses, devices and networks, with live preview
- A knowledge base for how-tos, troubleshooting and runbooks
- Tags, global search (Ctrl+K / Cmd+K) and a full change history
- CSV import and export, backup and restore
- The running version, a restart reminder after updates, and an optional weekly check for new releases
- Admin and viewer roles, bcrypt passwords, lockout after failed logins
- Light, Slate (default) and Dark themes

</details>

<details>
<summary><b>☎️ Telephony</b></summary>

Number ranges, phone numbers and customers, kept in a separate database.

</details>

## 🔌 REST API

Set `API_KEY` in `.env`, restart, and plug in Home Assistant, Grafana, Ansible or a shell script. Add `API_READ_ONLY_KEY` for tools that should look but not touch.

```bash
curl -H "X-API-KEY: $API_KEY" http://localhost:8080/api/dashboard
```

Interactive docs are at `/api/docs`. Details are in the [REST API guide](docs/rest-api.md).

## ⚙ Configuration

<details>
<summary><b>Environment variables</b></summary>

Copy `.env.example` to `.env` and set your values:

| Variable | Description | Default |
|----------|-------------|---------|
| `DATABASE_URL` | SQLite database path | `sqlite:///./home_lab_manager.db` |
| `APP_TITLE` | Browser tab title | `Home Lab Manager` |
| `APP_PORT` | Web server port | `8080` |
| `STORAGE_SECRET` | Signs the sign-in cookies. Set a long random value, or every restart signs everyone out | new at each start |
| `API_KEY` | REST API key with full access | — |
| `API_READ_ONLY_KEY` | Optional REST API key that can read but not change anything | — |
| `UNIFI_API_KEY` | UniFi Network API key | — |
| `UNIFI_BASE_URL` | UniFi console URL | `https://192.168.2.254` |
| `UNIFI_SITE_ID` | UniFi site UUID | — |
| `UNIFI_CLOUD_API_KEY` | UniFi Site Manager key from unifi.ui.com, needed for Site Manager and ISP Metrics. Restart after changing it | — |
| `NOTIFICATIONS_ENABLED` | Enable notification system | `false` |
| `NOTIFY_EMAIL_ENABLED` | Enable email alerts | `false` |
| `NOTIFY_WEBHOOK_ENABLED` | Enable webhook alerts | `false` |
| `NOTIFY_PUSHOVER_ENABLED` | Enable Pushover alerts | `false` |
| `NOTIFY_TELEGRAM_ENABLED` | Enable Telegram alerts | `false` |

</details>

## 🏗️ Under the hood

**Python · NiceGUI · FastAPI · SQLAlchemy · SQLite · Alembic · APScheduler**

<details>
<summary><b>Project structure</b></summary>

```
HomeLabManager/
├── main.py                    # App entry point and page routing
├── config.py                  # Environment-based configuration
├── requirements.txt           # Python dependencies
├── .env.example               # Config template
├── alembic/                   # Database migrations (Alembic)
│   ├── alembic.ini
│   ├── env.py
│   └── versions/
├── static/                    # Fonts, custom.css and wall.css (the Monitoring Wall)
└── app/
    ├── database/db.py         # SQLAlchemy setup, get_session() context manager
    ├── models/                # ORM models (Network, IP, Device, Tag, User, etc.)
    ├── api/                   # REST API (FastAPI routers, Pydantic schemas, auth)
    ├── pages/                 # NiceGUI page components
    ├── services/              # Business logic (CRUD, scanner, notifications, auth)
    └── utils/                 # Validators, formatters, constants
```

</details>

## 🗺️ Roadmap

- [x] Core records, scanner, notes, search and history
- [x] Subnet maps, tags, CSV import/export
- [x] UniFi integration, scheduled scans, custom fields
- [x] Notifications, accounts, firmware and uptime monitoring
- [x] REST API
- [x] Attention dashboard, records check, address history and network map
- [x] Internet connection health: charts, history, alerts and reports
- [x] Monitoring Wall for a second monitor or a TV
- [ ] More reporting and a mobile-friendly layout

The original plan is in [home-lab-features.md](home-lab-features.md).

## 🤝 Join in

Found a bug or want a feature? [Open an issue](https://github.com/kurtwp/HomeLabManager/issues). Before sending code, please read the [contributor agreement](CLA.md).

## 💼 License and commercial use

Home Lab Manager is free for personal, home lab, and educational use under the PolyForm Noncommercial License. 

**Using this software in a commercial environment or embedding it into a commercial product is strictly prohibited under the standard license.**

If you represent a business and want to use, modify, or integrate Home Lab Manager commercially, please reach out to negotiate a standard commercial license.

📬 **Contact:** Open an inquiry on the [GitHub issues page](https://github.com/kurtwp/HomeLabManager/issues).

<div align="center">
<br>

**If it saved you from one address conflict, give it a ⭐**

</div>
