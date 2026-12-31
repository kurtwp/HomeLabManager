# Uptime scorecard and ISP comparison (step 2 of ISP health)

**Why:** answer "how reliable is each ISP" and "is the backup worth keeping" without reading charts.
Follows `2026-12-31-isp-trend-charts-design.md`. Approved in conversation.

- **Scorecard**, per console, between the latest readings and the charts: for each ISP over 24 hours,
  7 days and 30 days: uptime, outages, longest outage, total downtime, and time without data.
- **Comparison**, for consoles with two or more connections, over 30 days: average latency, highest
  latency, hours with packet loss.
- **Backup check**, same consoles: did all connections ever go down together.

## Rules

- Uptime is worked out from seconds of downtime over the time there are readings for, and rounded
  down, so any downtime keeps it below 100%.
- Time without readings is shown, never counted as up or down.
- 7 and 30 days use hourly readings, then 5-minute ones for the hours UniFi hasn't published yet, so
  the ranges agree. Hours with packet loss use hourly readings only: 5-minute ones catch loss that
  hourly ones average away, and mixing them would skew the count.
- Back-to-back readings with downtime are one outage. Its length is its total downtime.
- "Together" means within the same reading (an hour, or 5 minutes), and the page says so.

## Approaches

- **Work it out from the readings already loaded (chosen):** no extra requests.
- **Use UniFi's own uptime figure:** whole percents only, which hides short outages.
