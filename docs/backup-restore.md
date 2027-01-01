# Backup & Restore

The **Backup & Restore** feature provides one-click database backups and the ability to restore from any previous backup — all from the UI.

## Accessing Backup & Restore

Open **Admin** in the side menu, then the **Backup & Restore** tab, or navigate to `/backup`.

## Creating a Backup

1. Click **Create Backup Now**
2. The database is copied to the `backups/` directory with a timestamped filename. The app keeps working meanwhile
3. The copy is checked, and a message shows its filename and size. If something is wrong, no backup is kept and the message says why

A large database can take a minute. You can leave the page; the result will be there when you come back. Only one backup, restore or compacting can run at a time.

Backups are named: `backup_YYYYMMDD_HHMMSS.db`

## What's Included

A backup contains the complete SQLite database — everything:
- Networks, VLANs, and utilization data
- IP addresses with all metadata
- Devices with types, locations, and custom fields
- Tags and tag assignments
- Documentation/knowledge base articles
- Change history (changelog)
- Uptime monitoring data and ping history
- Notification logs
- Firmware tracking data

Telephony data is kept in a separate database, `pstn.db`, which is **not** included. Back it up separately.

Also copy these yourself, especially when moving to another machine:
- `.env` – your settings, API keys and `STORAGE_SECRET`. Keep it private.
- `archive/` – old ping results, if you archive them on the Uptime page

## Restoring a Backup

1. Find the backup you want to restore in the list
2. Click the **restore** (orange) button
3. Confirm the restore in the dialog
4. Wait for **Database restored**. Changes may fail to save until then
5. **Restart the application**, so that schedules and settings are loaded from the restored data

The backup is checked first, and a damaged one is refused. If a restore is interrupted, the current data stays as it was. It needs free disk space for the current database plus about three times the backup's size.

Before restoring, the app saves a copy of the current database in `backups/` named `pre_restore_YYYYMMDD_HHMMSS.db`. That file does not appear in the list on this page; see **Tips** for how to go back to it.

## Managing Backups

- **List** — all backups are shown with filename, size, and creation date
- **Delete** — remove old backups you no longer need (with confirmation)
- Backups are stored in the `backups/` directory alongside your application

## Ping Archive

Old ping results can move from the database to zipped files in `archive/` (see [Monitoring](monitoring)). Database backups don't include them. **Download archive** gives you all of them in one zip file.

## Storage

Backups are plain SQLite `.db` files. Each backup is roughly the same size as your current database (shown at the top of the page). Ping results take up most of the space: without them it is usually under 10 MB, but a few dozen monitors can bring it to hundreds of MB within months. To keep it smaller, archive old results on the Uptime page, then compact the database.

Backups and the ping archive are normally stored on the same disk as the app, so a failed disk or SD card would take them too. Copy `backups/` and `archive/` to another machine regularly.

## Compacting the Database

**Compact database** rebuilds the database file without its unused space, for example after old ping results were archived. The page shows how much space it would give back. It needs free disk space of about twice the database's size. On a large database it can take a few minutes, and changes may fail to save while it runs.

## When to Back Up

- Before bulk imports or "Delete All" operations
- Before application upgrades
- Before restoring a different backup
- After completing a major configuration effort you don't want to repeat
- On a regular schedule (weekly/monthly) for peace of mind

## Tips

- The `backups/` directory is gitignored — backups stay local to your server
- If a backup has a `-wal` file next to it with the same name, copy both. The `-wal` file holds recent changes
- Backup files are standard SQLite — you can open them with any SQLite tool for inspection
- To undo a restore, rename the `pre_restore_*` file in `backups/` so that its name starts with `backup_`, then restore it from the list
- For automated backups, a cron job can run `sqlite3 home_lab_manager.db ".backup /path/to/copy.db"`. A plain file copy can miss recent changes while the app is running.
