# ISP trend charts (step 1 of ISP health)

**Why:** see at a glance how each ISP is doing, and have proof when one misbehaves.

**Later steps, not in this one:** 2 uptime scorecard and ISP comparison, 3 incident log,
4 alerts, reports, CSV export and saved history, 5 plan speeds labelled as plan speeds.

## What changes on Site Manager → ISP Metrics

- Loads when the tab is opened. A Refresh button reloads it.
- "Latest" really is the latest: UniFi lists readings oldest first, and the page used the first one.
- Downtime is in seconds, not minutes (970 s in one hour goes with 73% uptime).
- When UniFi refuses a request, the page gives the reason, such as a rejected key. The version
  advice only shows when the endpoint is missing (404).
- One 24 hours / 7 days / 30 days switch above all charts.
- Per console: a latency chart (average and highest per ISP), a strip per ISP coloured clear /
  packet loss / down / no reading, and a weekday-by-hour heatmap of hours with loss or downtime
  over 30 days. The heatmap leaves out latency, which is too steady to show a pattern.
- Times are in the server's time zone, on every chart and table.

## Rules

- 24 hours uses 5-minute readings; 7 and 30 days use hourly ones. If the hourly call fails, the
  24-hour view still works.
- Missing readings break the line and show as "no reading", never as healthy.
- A colour belongs to an ISP, and is the same on every console.

## Approaches

- **Read straight from UniFi (chosen):** no new table or background job; limited to about 30 days.
- **Save readings in the database now:** longer history, but adds a table and a job that nothing
  in this step needs. It comes with step 4.
