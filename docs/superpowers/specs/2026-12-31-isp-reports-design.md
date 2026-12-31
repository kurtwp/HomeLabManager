# ISP reports and CSV export (step 4c, the last of ISP health)

**Why:** a regular summary to compare providers with, without opening the tab, and the raw numbers for
anyone who wants to dig or to show an ISP. Agreed as part of the ISP plan; the details are defaults chosen
while building.

- **Reports** button on the ISP Metrics tab: pick one of the last 12 weeks or months. Per connection:
  uptime, the uptime of the period before, outages, longest, downtime, average latency, hours with packet
  loss and time without data. Below it, every outage.
- **Send automatically:** never (the default), weekly, monthly, or both, through the existing channels.
  **Send now** sends the report on screen.
- **Download CSV:** every reading in the range that is showing.

## Rules

- Weeks run Monday to Sunday and months from the 1st, in the server's time zone.
- Reports use saved hourly readings. One is sent from 08:00 on the day after the period ends, when UniFi
  has published its last hours.
- An hourly check sends what is due, so a server that was off at 08:00 sends it later. After 3 days it is
  dropped. If no channel could deliver it, it is tried again.
- Switching reports on doesn't send the period that has already ended.
- A period without readings isn't sent.

## Approaches

- **Text in the message (chosen):** readable in email, chat and push alike.
- **PDF or HTML attachment:** nicer in email, impossible on the other channels.
