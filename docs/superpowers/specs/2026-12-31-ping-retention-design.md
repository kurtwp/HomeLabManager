# Ping result retention and archive

**Why:** every uptime and port check is stored and nothing removes old ones. The live server has almost
4 million rows, most of its 392 MB database, and gains about 170,000 a week. Zipped, a week is 0.74 MB.
Approved in conversation.

- **Uptime page:** "Keep in the database for": 30, 90 or 180 days, 1 year, or everything (the default).
- **Every night at 03:30** older days move to `archive/<year>/pings_<day>.zip`, one CSV file per UTC day.
- **Monitor page:** History shows one day: response times, uptime and failed checks, wherever it is stored.
- **Backup page:** "Download archive", and "Compact database" to give freed space back to the disk.

## Rules

- A day is written to a temporary file, read back and compared before it replaces the real one. Only then
  are its rows deleted, in small batches with a pause. A file that exists is added to, so a run that was cut
  short can be repeated. Any error stops the run and is shown on the Uptime page.
- The setting is read again before each day, so switching to "everything" stops the job.
- Results from before a monitor was created aren't shown: SQLite can reuse a deleted monitor's number.
- 30 days is the shortest choice, because the monitor page shows 30 day uptime.
- Compacting needs about twice the database's size free. No backup or restore can start meanwhile.

## Approaches

- **Zipped CSV files (chosen):** exact, small, and readable without the app.
- **Hourly averages in the database:** faster over long periods, but loses single checks.
- **A second SQLite database:** exact, but moves the size elsewhere instead of reducing it.
