# Monitoring Wall

A dashboard to leave open on a second monitor or a TV. It only shows things: there are no buttons that change anything, so viewers can use it too. To act on something, use the home page.

**Access:** Monitoring → Monitoring Wall, or `/wall`

## Views

Switch views at the top. The app remembers the last one you used.

| View | Shows | Address |
|------|-------|---------|
| **Mix** | The map in the middle, with monitors, the gateway, changes and what expires next around it. Internet and ping charts below. | `/wall?view=mix` |
| **Neon** | Large internet and ping charts, how full each network is, monitors, the gateway and changes | `/wall?view=neon` |
| **Orbit** | A large map, what needs you, each internet connection by itself, and a timeline of the last 24 hours | `/wall?view=orbit` |

Bookmark an address to give each screen its own view. Add `&size=tv` or `&size=normal` to set its size too.

**Full screen** hides the browser. Press **Esc** to leave. On a window of at least 1200 × 1000 pixels a view fits without scrolling, so on a 1920 × 1080 monitor use Full screen. On anything larger, text and panels grow with the screen. The wall is always dark, whatever your theme.

## On a TV

**TV size** makes everything about 1.5 times bigger, to read from across a room. It fits any screen that is wider than it is high, without scrolling. To make room, some panels are left out:

| View | Left out in TV size |
|------|---------------------|
| **Mix** | Ping chart, changes, what expires next |
| **Neon** | Ping chart, changes |
| **Orbit** | How full each network is, and the latency lines |

What needs you is always shown, three at a time. Each browser remembers its own size, so a TV and a monitor on different computers can differ. If one computer drives both, bookmark an address with a size for each.

- Use a small computer or a streaming stick with a current browser. Browsers built into TVs are often too old.
- Sign in on the TV with a **viewer** account. The wall shows device names and addresses to anyone in the room.
- Turn off the TV's screen saver and power-off timer if it should stay on.
- On an OLED TV, a picture that stays still all day can leave a permanent mark.

## The map

- Each ring is a network, in the same colour as its ring under **Networks on the map**. The network with the most addresses is outermost.
- Each dot is an address you have recorded. On a full ring, one dot stands for a few. Faint dots are inactive addresses.
- Point at a dot to see its name, address and network, and when it was last seen. Click it to open that address. Where a dot stands for a few addresses, it lists them and opens the network instead.
- A dot lights up when an enabled ping monitor for that address is down, with the monitor's name beside it. Up to four names are shown.
- Up to six networks are drawn, the biggest first.

## Colours

- **Network use** turns amber at 60% and red at 85%, as on the home page.
- **Ping bars** are blue up to 10 ms, amber up to 20 ms, and pink above that. Each bar is the average of all monitors over half an hour.
- **Gateway:** processor turns amber at 70% and red at 90%, memory at 85% and 95%, and temperature at 75 °C and 90 °C.

## Where it comes from

The page redraws every 30 seconds from what is already saved. While it is open, it also asks UniFi for the gateway's health (at most once a minute) and for internet readings (every 5 minutes). However many screens are open, UniFi gets one request.

Internet readings are 5-minute ones, 6 to 12 minutes old when they arrive. They catch short packet loss that the hourly readings on the **ISP Metrics** tab average away.

A panel with nothing to show is left out. The internet panels need a Site Manager API key, and the gateway panel needs the UniFi connection. If the internet readings can't be fetched, the last ones stay with the reason under them. If the page itself can't refresh, the time at the top turns red.
