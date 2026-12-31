# ISP alerts (step 4b of ISP health)

**Why:** hear about an internet problem without opening the tab. Approved in conversation.

Every 5 minutes the app reads UniFi's 5-minute readings and sends, through the existing channels:

- **ISP Down:** a connection had downtime. Names the console and ISP.
- **ISP Down, no readings:** a console has sent nothing for 30 minutes while another one has. A console with
  a single connection can't report its own outage until it is back.
- **ISP Recovered:** two clean readings in a row, with the total downtime.
- **ISP Packet Loss:** 5% or more for three readings in a row (15 minutes).

## Rules

- Each incident is stored, so a restart doesn't repeat or lose an alert.
- An alert that no channel could deliver is tried again every 5 minutes for a day. If the connection is back
  by then, one "was down" message replaces the two.
- Trouble that ended before the first run isn't reported.
- Outages with fewer than two clean readings between them are one outage.
- If every console is quiet, nothing is sent: that points to UniFi's cloud or this server's own connection.
- Each alert has its own switch per channel on the Notifications page.

## Approaches

- **Work incidents out from the last day of readings on every run (chosen):** late or refilled readings
  sort themselves out.
- **Compare only the newest reading with the one before:** misses anything that arrives late.
