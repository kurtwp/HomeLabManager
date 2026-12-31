# Installation Guide — Home Lab Manager

This guide covers installing the Home Lab Manager on an Ubuntu server (tested on 24.04 and 26.04).

---

## Requirements

- Ubuntu 22.04, 24.04, or 26.04 (any Linux with systemd works)
- Python 3.14 (3.11 or newer should also work, but only 3.14 has been tested)
- nmap (for network scanning)
- snmp tools (for SNMP discovery)
- whois (for the Domain Tracker) and openssl (for SSL certificate checks)
- fping (optional, makes Ping Scan faster)
- Git

---

## Step 1: Install System Dependencies

```bash
sudo apt update
sudo apt install git nmap snmp snmp-mibs-downloader whois openssl fping sqlite3
```

### Python

Ubuntu 26.04 ships with Python 3.14:

```bash
sudo apt install python3 python3-venv python3-dev
```

Verify:

```bash
python3 --version
# Python 3.14.x
```

On older Ubuntu releases the system Python may be 3.11 or newer (24.04 has 3.12), which should also work. Releases with an older Python need a newer one installed first.

---

## Step 2: Clone the Repository

```bash
cd /opt
sudo git clone https://github.com/kurtwp/HomeLabManager.git
sudo chown -R $USER:$USER /opt/HomeLabManager
cd /opt/HomeLabManager
```

---

## Step 3: Create Virtual Environment and Install Dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

---

## Step 4: Configure Environment

```bash
cp .env.example .env
nano .env
```

Edit the following values:

```bash
# Required
DATABASE_URL=sqlite:///./home_lab_manager.db
APP_TITLE=Home Lab Manager
APP_PORT=80

# Set a long random value so sign-ins survive a restart. To create one:
#   python3 -c "import secrets; print(secrets.token_hex(32))"
STORAGE_SECRET=change_me_to_a_long_random_value

# UniFi Integration (optional — leave defaults if you don't have UniFi)
UNIFI_API_KEY=your_local_api_key
UNIFI_BASE_URL=https://192.168.x.x
UNIFI_SITE_ID=your_site_uuid

# UniFi Cloud / Site Manager (optional)
UNIFI_CLOUD_API_KEY=your_cloud_key
```

### Getting API Keys

- **Local Network API Key**: Sign into your UniFi console → Integrations → Create API Key
- **Cloud Site Manager Key**: Sign into unifi.ui.com → Settings → API Keys → Create

If you don't have UniFi hardware, leave these as the defaults — the app works without them using ping/nmap scanning.

---

## Step 5: Allow Nmap Without Password (Optional but Recommended)

```bash
echo "$USER ALL=(ALL) NOPASSWD: /usr/bin/nmap" | sudo tee /etc/sudoers.d/nmap
sudo chmod 440 /etc/sudoers.d/nmap
```

This enables the Nmap Scanner page to run privileged scans (SYN scan, OS detection) without prompting for a password.

---

## Step 6: Test the Application

```bash
cd /opt/HomeLabManager
source .venv/bin/activate
APP_PORT=8080 python main.py
```

Port 8080 is used for this test because an ordinary user cannot open port 80. You should see:

```
NiceGUI ready to go on http://localhost:8080, and http://<your-server-ip>:8080
```

Open `http://<your-server-ip>:8080` to check it, then press Ctrl+C to stop the test.

---

## Step 7: Create Systemd Service

Copy the included service file:

```bash
sudo cp /opt/HomeLabManager/homeipmanager.service /etc/systemd/system/
```

Edit it if you need to (the default runs as root so it can use port 80):

```bash
sudo nano /etc/systemd/system/homeipmanager.service
```

Contents:

```ini
[Unit]
Description=Home Lab Manager
After=network.target

[Service]
Type=simple
User=root
Group=root
WorkingDirectory=/opt/HomeLabManager
Environment="PATH=/opt/HomeLabManager/.venv/bin:/usr/bin:/bin"
ExecStart=/opt/HomeLabManager/.venv/bin/python main.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

> **Note**: The service runs as root to bind to port 80. For a home lab this is fine.
> To run on port 8080 as a regular user instead, change `User=youruser`, `Group=youruser`
> and set `APP_PORT=8080` in `.env`.

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable homeipmanager
sudo systemctl start homeipmanager
```

Check status:

```bash
sudo systemctl status homeipmanager
```

---

## Step 8: Access the Application

Open a browser and navigate to:

```
http://<server-ip>
```

For example: `http://192.168.2.1`

---

## Updating

When new code is pushed to GitHub, back up first (see below), then:

```bash
cd /opt/HomeLabManager
git pull
source .venv/bin/activate
pip install -r requirements.txt
sudo systemctl restart homeipmanager
```

Run `git pull` without `sudo`, because the folder belongs to your user. New database tables are created when the app starts.

The running version is at the bottom of the side menu and on the Settings page. If it says **Restart to finish updating**, the new code is there but the app hasn't been restarted yet.

**Settings → Check for updates every week** tells you when a new release is out. It is off by default, because it asks GitHub. It never installs anything.

---

## Backup

Back up these files:

| File | Description |
|------|-------------|
| `.env` | API keys and configuration |
| `home_lab_manager.db` | All application data except telephony |
| `pstn.db` | Telephony data, if you use it |
| `archive/` | Archived ping results, if you use the ping archive |

The app uses these databases while it runs, and a plain file copy can miss recent changes. Use `sqlite3 ... ".backup ..."` as shown below.

### Automated Daily Backup

Create `/home/youruser/backups/backup_homeip.sh`:

```bash
#!/bin/bash
APP_DIR=/opt/HomeLabManager
BACKUP_DIR=/home/youruser/backups/homeipmanager
DATE=$(date +%Y%m%d)
mkdir -p $BACKUP_DIR
cp $APP_DIR/.env $BACKUP_DIR/.env
sqlite3 $APP_DIR/home_lab_manager.db ".backup $BACKUP_DIR/home_lab_manager_$DATE.db"
if [ -f $APP_DIR/pstn.db ]; then
  sqlite3 $APP_DIR/pstn.db ".backup $BACKUP_DIR/pstn_$DATE.db"
fi
if [ -d $APP_DIR/archive ]; then
  cp -ru $APP_DIR/archive $BACKUP_DIR/
fi
# Keep only last 7 days
find $BACKUP_DIR -name "*.db" -mtime +7 -delete
```

```bash
chmod +x /home/youruser/backups/backup_homeip.sh
crontab -e
# Add this line:
0 2 * * * /home/youruser/backups/backup_homeip.sh
```

### Restore

On a new server, do Steps 1 to 3 first. On the same server, stop the app:

```bash
sudo systemctl stop homeipmanager
```

Then copy the files back:

```bash
cd /opt/HomeLabManager
cp /path/to/backup/.env .env
rm -f home_lab_manager.db-wal home_lab_manager.db-shm
cp /path/to/backup/home_lab_manager_YYYYMMDD.db home_lab_manager.db
# If you use telephony:
rm -f pstn.db-wal pstn.db-shm
cp /path/to/backup/pstn_YYYYMMDD.db pstn.db
# If you use the ping archive:
cp -r /path/to/backup/archive .
```

Start the app with `sudo systemctl start homeipmanager`. On a new server, do Step 7 to create the service first.

---

## Troubleshooting

### Check logs

```bash
sudo journalctl -u homeipmanager -n 50 --no-pager
```

### ModuleNotFoundError

Reinstall dependencies:

```bash
cd /opt/HomeLabManager
source .venv/bin/activate
pip install -r requirements.txt
sudo systemctl restart homeipmanager
```

### Port 80 permission denied

Ensure the service runs as root, or use port 8080:

```bash
# Option A: Run as root (for port 80)
sudo sed -i 's/User=.*/User=root/' /etc/systemd/system/homeipmanager.service
sudo sed -i 's/Group=.*/Group=root/' /etc/systemd/system/homeipmanager.service
sudo systemctl daemon-reload
sudo systemctl restart homeipmanager

# Option B: Use port 8080 (no root needed)
# Edit .env: APP_PORT=8080
# Edit service: User=youruser, Group=youruser
```

### Packages missing or failing after a Python upgrade

A virtual environment belongs to the Python version that created it. If you see `No module named 'nicegui'` after upgrading Python or pulling a new `requirements.txt`, rebuild it:

```bash
cd /opt/HomeLabManager
rm -rf .venv
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
sudo systemctl restart homeipmanager
```

### Database locked

If you see SQLite "database is locked" errors, ensure only one instance is running:

```bash
sudo systemctl stop homeipmanager
# Kill any stray processes
pkill -f "python main.py"
sudo systemctl start homeipmanager
```

---

## Architecture

```
/opt/HomeLabManager/
├── main.py              # Application entry point
├── config.py            # Environment-based configuration
├── .env                 # Secrets and settings (NOT in git)
├── home_lab_manager.db  # SQLite database (NOT in git)
├── requirements.txt     # Python dependencies
├── homeipmanager.service # Systemd unit file
├── alembic.ini          # Database migration settings
├── alembic/             # Database migrations
├── app/
│   ├── database/        # SQLAlchemy setup
│   ├── models/          # ORM models
│   ├── pages/           # NiceGUI UI pages
│   ├── services/        # Business logic
│   └── utils/           # Helpers
└── static/              # CSS
```
