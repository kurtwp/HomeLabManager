# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Anyone who downloads Home Lab Manager from its public repository and self-hosts it to manage their own network and equipment. The author is one of those users, not the only intended one.

Their job: see which IP or device is what, find free addresses, spot what is down or expiring, and keep notes on how problems were solved.

Future work should not assume the author's own network, hardware or familiarity with the app. A new user starts from a fresh install with their own setup.

## Product Purpose

A self-hosted IP address management (IPAM) and equipment tracking application for home labs. It exists so that one place holds the record of a network: its addresses, its devices, their health and the documentation about them.

## Positioning

One self-hosted app combining IP management, equipment inventory, UniFi sync, monitoring and how-to documentation, with the data kept locally in SQLite.

## Operating Context

- Runs on the user's own machine or server (the install guide covers Ubuntu with systemd) and is used in a browser.
- Networks are filled in by hand, by CSV import, by nmap, ping or SNMP scans, or by UniFi sync. Scans and checks can run on a schedule.
- Alerts can go out by email, webhook (Discord or Slack), Pushover or Telegram.
- A REST API serves integrations such as Home Assistant, Grafana and Ansible.

## Capabilities and Constraints

- IPAM: networks and VLANs, subnet maps, IP assignments and status, conflict detection, IPv4 and IPv6 calculator.
- Inventory: devices, types, locations, custom fields, tags, firmware tracking.
- Monitoring: uptime, ports, internet connections, SSL certificates, domain expiry.
- Records: Markdown notes, a knowledge base, change history, global search, CSV import and export, backup and restore.
- Telephony (number ranges, phone numbers, customers, stored in a separate database) is part of the product but secondary to the home lab functions.
- UniFi features are optional and need the user's own UniFi console and API key.
- Built with Python, NiceGUI, FastAPI and SQLite, and remains a self-hosted web app on that stack.
- Login is optional and off until the first account is created. Accounts carry an admin or viewer role. Viewers are read-only: they can browse and export inventory data and change their own password, but cannot change records, run scans or syncs, or open pages that hold credentials. The REST API is separate and uses its own key, which grants full access.

## Brand Commitments

- Name: "Home Lab Manager", as the app shows it.
- Three themes: Light, Slate (the default) and Dark, switched from the header.
- Inter for text and JetBrains Mono for addresses and other technical values, both served by the app.
- Licence: PolyForm Noncommercial 1.0.0. Free to download, use, modify and share for noncommercial purposes. Commercial use needs a separate licence.

## Evidence on Hand

- Feature documentation in `docs/`, plus `README.md` and `INSTALL.md`.
- No screenshots, testimonials, user counts or benchmarks. Do not invent any.

## Product Principles

1. Work for a stranger's network: nothing should depend on the author's own setup.
2. The user's data stays local, on a machine they control.
3. One place for the record: addresses, devices, health and documentation link to each other.
4. External integrations are optional; the core works without them.
5. The home lab comes first; telephony stays secondary.

## Accessibility & Inclusion

No formal standard is required. Aim for WCAG AA contrast and keyboard use.

Desktop first. Being usable on a phone is a goal, not yet a requirement.
