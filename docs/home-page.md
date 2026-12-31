# Home Page

The home page lists what needs you, shows how full each network is, and shows what changed. Open it with **Dashboard** at the top of the side menu.

The side menu lists the sections of the app. The pages in a section are tabs along the top, so **IPAM → Networks** in these topics means **IPAM** in the menu, then the **Networks** tab.

For a dashboard to leave open on a second monitor, see the Monitoring Wall topic.

The page reads only what is already saved, so it opens quickly. It does not scan anything by itself. It redraws every 60 seconds.

## The top of the page

The headline says how many things need you, or **Nothing needs you**. Under it is when the network was last checked by a scan or a UniFi sync.

| Button | What it does |
|--------|--------------|
| **Scan now** | Scans every network. A card shows each scan's progress and result, with **Show changes** (see the Networks Tab topic). |
| **Get an address** | Finds a free address on a network. **Reserve it** saves a record for it. |

Both buttons are hidden from viewers, and until you have added a network.

## Needs attention

Rows are listed in the order below.

| Badge | Meaning | Buttons |
|-------|---------|---------|
| **Down** | An enabled uptime or port monitor is not answering | **Open**. A ping monitor with a recorded MAC also has **Wake**. |
| **Conflict** | One IP address has more than one active record | **Open** |
| **Same MAC** | One MAC address is on several addresses of a network | **That's one machine**, **Open** |
| **Unknown device** | A MAC address that is not on your MAC Watchlist. These rows appear only after you have added at least one known MAC. | **Name and trust**, **Open** |
| **Different device** | Another MAC answers at an address you recorded | **Review** |
| **Moved** | A device you recorded now answers at another address | **Review** |
| **Clash risk** | A static address is inside the DHCP range | **Review** |
| **New device** | An address was first seen in the last 7 days | **Keep**, **Review** |
| **Stale** | A static address has not been seen for 30 days | **Review** |
| **Name differs** | A device calls itself something else than your record says | **Review** |
| A number of days, **Today** or **Expired** | A certificate, domain or warranty is ending. Certificates and domains use their own alert days (30 by default). Warranties give 30 days' notice. | **View** |
| **Not checked** | No scan or UniFi sync in the last 7 days | **Open** |

- **Review** opens **IPAM → Records vs. Network**, which compares your records with what was last seen. The Records Check topic explains it.
- **Keep** stops listing a new address. **That's one machine** stops listing a shared MAC until its addresses change. A shared MAC is also left out when all its addresses belong to one device.
- When there are more than three rows of one kind, the rest are summed up in one row. **Stale** and **Name differs** are summed up as soon as there is more than one.
- The list shows 12 rows. **Show all** shows the rest.

Viewers see the rows but not the buttons that change anything.

## Networks

Each network has a card with its used and free addresses and a usage bar. The bar turns amber at 60% and red at 85%. Click a card to open the network.

## Changed in the last 24 hours

Up to eight of the newest changes: records added, edited or deleted, and what network scans found (an address back online, marked inactive, given a name or given a new MAC). Times are the server's local time. **All history** opens the History page.

At the bottom are links to your networks, addresses and devices, and how many monitors are up.

## Quick add

Open **Quick add** to add an IP address or a device without leaving the page. Viewers do not see it.
