# Ping result retention

**Why:** every uptime and port check is stored and nothing removes old ones. The live server has almost
4 million rows, most of its 392 MB database, and every backup is a full copy. Approved in conversation.

- **Uptime page:** "Keep ping results for": 30 days, 90 days, 180 days, 1 year or everything. It starts on
  everything. Choosing a shorter time first says how many results will go, and asks.
- **Every night at 03:30** results older than that are deleted. Port monitor results are included.
- **Backup page:** "Compact database" gives the freed space back to the disk.
- **History page:** its "Auto-delete older than" is renamed "Delete older than": nothing is automatic there.

## Rules

- Monitors, their overall uptime percentages and the up/down events are never touched.
- Deleting goes in small batches with a pause, so checks can still be saved. The setting is read again
  before each batch, so switching back to "everything" stops it.
- 30 days is the shortest choice, because the detail page shows 30 day uptime.
- Compacting needs about twice the database's size free, and is refused without it.
- Only admins can change the setting or compact.

## Approaches

- **A setting in the database (chosen):** a small key/value table. Takes effect without a restart.
- **A line in .env:** only read at startup.
- **Hourly averages of old results:** smaller loss of detail, but nothing in the app shows them.
