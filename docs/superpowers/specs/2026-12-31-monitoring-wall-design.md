# Monitoring wall

**Why:** a page to leave open on a second monitor and glance at. The home page stays the place to act on things.

**Agreed with the user:** all three mockups (Neon, Orbit, Mix), as a separate dashboard, for monitoring only.

## What it is
- One page, `/wall`, called **Monitoring Wall**, first under Monitoring. (The home page is already called Dashboard.)
- `?view=mix|neon|orbit` picks the view, so each can be bookmarked on its own monitor. Without it, the last one used, or Mix.
- No side menu and no buttons that change anything, so viewers can use it too. Titles link to the page with the details.
- Always dark, whatever the theme. Redraws every 30 seconds. A Full screen button.
- On a large screen (1200 x 1000 or more) it fills the window without scrolling. Smaller screens scroll.

## Data
- From the database: monitors, what needs attention, networks, changes, scans, certificates, domains, ping results.
- From UniFi, only while the page is open, shared by everyone who has it open: gateway health (at most once a minute) and 5-minute ISP readings (every 5 minutes). If a fetch fails, the last readings stay, with the reason.
- A panel without data is left out, so the page works on a new install and without UniFi.
- On the map each ring is a network and the biggest is outermost. A dot is one address, or several when a ring is full. Up to six networks.

## Approaches
- **Hand-drawn SVG from Python (chosen):** exact look, small, redraws in one piece.
- ECharts: hover details, but it can't draw the map, and a wall screen has no mouse.
- One view only: less code, but all three were wanted, and they share data and panels.
