# ISP saved history (step 4a of ISP health)

**Why:** UniFi keeps about 30 days. Saving the readings lets the tab look back a year, and gives the
reports planned next something to work from. Approved in conversation.

- An hourly job stores UniFi's hourly readings. The first run stores the 30 days UniFi still has.
- Every run compares all the readings UniFi has, so time the app was off is filled in later.
- Readings are kept for 2 years (about 50,000 rows for three connections).
- The tab gets 90 day and 1 year ranges.

## Rules

- One row per console, connection and hour. A reading UniFi changes later is updated; nothing else is rewritten.
- The tab joins saved and live readings, and live ones win. If the hourly request fails, saved ones are shown.
- The ISP is saved with each reading. After changing ISP on a port, the new ISP doesn't inherit the old one's
  history: the old rows are kept but not shown.
- A console no longer in UniFi's answer isn't shown.
- 90 day and 1 year uptime appear only when there are readings older than the range before them.
- Long ranges draw one latency point per 6 hours or per day: the average, and the highest. The readings
  table stops at 30 days. Both keep the page light.
- The table is created at startup, like the app's others.

## Approaches

- **Hourly readings (chosen):** small, and what the 7 and 30 day ranges already use.
- **5-minute readings too:** 12 times the rows, for blips that rarely matter months later.
