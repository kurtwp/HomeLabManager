# ISP incident log (step 3 of ISP health)

**Why:** answer "when exactly did it go wrong, and for how long" for each ISP. Both connections carry
everyday traffic (Spectrum has the work PC and TV), so neither is treated as only a backup.
Follows `2026-12-31-isp-scorecard-design.md`. Approved in conversation.

- One table per console, newest first: when, ISP, outage or packet loss, how long, worst loss.
- Outages stand out, and a line above the table counts them and dates the latest one.

## Rules

- Back-to-back readings with trouble are one incident. Any downtime makes it an outage.
- It follows the range switch: 5-minute readings for 24 hours, hourly ones for 7 and 30 days.
- For 7 and 30 days, outages in the hours UniFi hasn't published yet come from 5-minute readings.
  Packet loss doesn't: 5-minute readings catch short blips that hourly ones average away (15 in a day
  against 4 hours in a month), so mixing them would make the last hours look worse than the rest.
- An outage's length is its measured downtime. Packet loss has no measured length, so it says "up to".

## Approaches

- **Follow the range switch (chosen):** agrees with the charts and the scorecard.
- **Always 30 days, 5-minute detail where there is any:** recent days would look worse only because
  they are measured more finely.
- **Matching incidents with alerts and scans:** left out, too few outages to match.
