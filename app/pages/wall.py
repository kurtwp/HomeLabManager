"""The monitoring wall: a read-only dashboard to leave open on a second monitor.

Every panel is drawn here as HTML and SVG, so a redraw replaces the whole wall in one
piece. Anything that comes from the database or UniFi goes through ``escape``.
"""

import logging
from datetime import datetime, timedelta, timezone
from html import escape
from itertools import permutations
from math import ceil, cos, dist, pi, sin
from pathlib import Path

from nicegui import app, run, ui

from app.services.attention_service import ago
from app.services.isp_health import Point, strip
from app.services.wall_service import RINGS, Gateway, Host, Line, Local, Mark, Net, Remote, fetch_local, fetch_remote

logger = logging.getLogger(__name__)

VIEWS = {"mix": "Mix", "neon": "Neon", "orbit": "Orbit"}
SIZES = ("normal", "tv")
REFRESH = 30  # seconds
STYLE = Path(__file__).resolve().parents[2] / "static" / "wall.css"
LINE_COLOURS = ("#35d6ff", "#ff5cd6", "#b69cff", "#d5e2f2")
CORNERS = ((440, 14), (440, 592), (10, 14), (10, 592))  # of the map, for the names of down devices
NET_COLOURS = ("#5ee6d0", "#4fa8ff", "#b69cff", "#d5e2f2", "#a5e06a", "#f0a98c")
TONES = {"text-red": "bad", "text-orange": "warn"}
WARM, HOT = 60, 85  # percent full, as on the home page
SLOW, VERY_SLOW = 10, 20  # ms


# --- Small parts ---

def _panel(title: str, body: str, link: str = "", css: str = "", aside: str = "") -> str:
    name = f'<a href="{link}">{title}</a>' if link else title
    return f'<section class="panel {css}"><div class="top"><h2>{name}</h2>{aside}</div>{body}</section>'


def _row(css: str, *panels: str) -> str:
    kept = "".join(p for p in panels if p)
    return f'<div class="row {css}">{kept}</div>' if kept else ""


def _column(css: str, *panels: str) -> str:
    kept = "".join(p for p in panels if p)
    return f'<div class="column {css}">{kept}</div>' if kept else ""


def _key(*entries: tuple[str, str]) -> str:
    return '<div class="key">' + "".join(
        f'<span><i style="background:{colour}"></i>{escape(text)}</span>' for colour, text in entries) + "</div>"


def _hours(now: datetime) -> str:
    """The time axis under every 24-hour chart."""
    local = now.replace(tzinfo=timezone.utc).astimezone()
    times = [f"{local - timedelta(hours=back):%H:%M}" for back in (24, 18, 12, 6)] + ["Now"]
    return '<div class="hours">' + "".join(f"<span>{t}</span>" for t in times) + "</div>"


def _top(values: list[float]) -> int:
    """A round top for an axis that fits these values."""
    highest = max(values, default=0) * 1.05
    for top in (3, 6, 15, 30, 60, 90, 150, 300, 600, 900, 1500, 3000):
        if highest <= top:
            return top
    return ceil(highest / 3000) * 3000


def _axis(top: int) -> str:
    return (f'<div class="axis"><span>{top} ms</span><span>{top * 2 // 3}</span>'
            f"<span>{top // 3}</span><span>0</span></div>")


def _path(points: list[Point], top: float, now: datetime) -> tuple[str, str]:
    """The line and the area under it, on a 1000 x 100 canvas. A gap in the readings is a gap in the line."""
    start = now.replace(tzinfo=timezone.utc) - timedelta(hours=24)
    runs: list[list[tuple[float, float]]] = []
    before = None
    for p in points:
        if p.latency is None:
            before = None
            continue
        x = (p.time - start) / timedelta(hours=24) * 1000
        if before is None or p.time - before > timedelta(minutes=15):
            runs.append([])
        runs[-1].append((x, 100 - min(p.latency / top, 1) * 100))
        before = p.time
    line = area = ""
    for one in runs:
        shape = "L".join(f"{x:.1f} {y:.1f}" for x, y in one)
        line += f"M{shape}"
        area += f"M{one[0][0]:.1f} 100L{shape}L{one[-1][0]:.1f} 100Z"
    return line, area


# --- Panels ---

def _attention(data: Local, limit: int) -> str:
    rows = ""
    for item in data.items[:limit]:
        detail = f"<small>{escape(item.detail)}</small>" if item.detail else ""
        rows += (f'<li><b class="{TONES.get(item.colour, "info")}">{escape(item.label)}</b>'
                 f'<a href="{escape(item.link or "/")}">{escape(item.title)}</a>{detail}</li>')
    more = len(data.items) - limit
    if more > 0:
        rows += f'<li><b></b><a href="/">and {more} more</a></li>'
    return f'<ul class="attention">{rows}</ul>' if rows else ""


def _headline(data: Local) -> str:
    count = len(data.items)
    words = f"{count} {'thing needs' if count == 1 else 'things need'} you" if count else "Nothing needs you"
    seen = f"Network last checked {ago(data.checked, data.now)}" if data.checked else "Network not checked yet"
    return f"<h1>{words}</h1><p>{seen}</p>"


def _dial(data: Local) -> str:
    """Monitors as one ring: a part for each when there are few, otherwise a share."""
    if not data.total:
        return ""
    down, waiting = len(data.down), data.total - data.up - len(data.down)
    states = ["bad"] * down + ["idle"] * waiting + ["good"] * data.up
    size, gap = 360 / data.total, 2 if 1 < data.total <= 60 else 0
    arcs = "".join(
        f'<circle class="{state}" cx="75" cy="75" r="62" pathLength="360" '
        f'stroke-dasharray="{size - gap:.2f} 360" transform="rotate({i * size - 90:.2f} 75 75)"></circle>'
        for i, state in enumerate(states)) if data.total <= 60 else "".join(
        f'<circle class="{state}" cx="75" cy="75" r="62" pathLength="360" '
        f'stroke-dasharray="{number * size:.2f} 360" transform="rotate({before * size - 90:.2f} 75 75)"></circle>'
        for state, number, before in (("bad", down, 0), ("idle", waiting, down), ("good", data.up, down + waiting)) if number)
    return (f'<a class="dial" href="/uptime" aria-label="{data.up} of {data.total} monitors up">'
            f'<svg viewBox="0 0 150 150" aria-hidden="true">{arcs}</svg>'
            f"<span><strong>{data.up}</strong>of {data.total} up</span></a>")


def _monitors(data: Local, limit: int, css: str = "") -> str:
    return (f'<section class="panel {css}"><div class="status">{_dial(data)}<div>{_headline(data)}</div></div>'
            f"{_attention(data, limit)}</section>")


def _state(line: Line) -> str:
    """What to say about a connection under its latency."""
    if line.stale:
        return f'<em class="warn">No readings since {line.stale.astimezone():%H:%M}</em>'
    up = "" if line.uptime is None else f"{line.uptime:g}% up"
    loss = f"{line.lossy} with packet loss" if line.lossy else "no packet loss"
    return f'<em class="bad">Down</em>, {loss}' if line.down else ", ".join(t for t in (up, loss) if t)


def _speed(line: Line) -> str:
    return "—" if line.latency is None else f"{line.latency:.0f} ms"


def _plot(lines: list[Line], now: datetime, colours: tuple = LINE_COLOURS, area: bool = True) -> str:
    top = _top([p.latency for line in lines for p in line.points if p.latency is not None])
    fills = drawn = defs = ""
    for i, line in enumerate(lines):
        colour = colours[i % len(colours)]
        path, under = _path(line.points, top, now)
        defs += (f'<linearGradient id="fill{i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{colour}" '
                 f'stop-opacity=".45"></stop><stop offset="1" stop-color="{colour}" stop-opacity="0"></stop></linearGradient>')
        fills += f'<path d="{under}" fill="url(#fill{i})"></path>' if area else ""
        drawn += f'<path class="line" d="{path}" stroke="{colour}" style="--glow:{colour}"></path>'
    words = ", ".join(f"{line.name} {_speed(line)} on average" for line in lines)
    return (f'<div class="chart">{_axis(top)}<svg viewBox="0 0 1000 100" preserveAspectRatio="none" role="img" '
            f'aria-label="{escape(words)}"><defs>{defs}</defs><path class="grid" d="M0 0H1000M0 33.3H1000M0 66.7H1000M0 100H1000">'
            f"</path>{fills}{drawn}</svg><span></span>{_hours(now)}</div>")


def _internet(remote: Remote, now: datetime) -> str:
    note = f'<p class="note">Not updated: {escape(remote.isp_error)}</p>' if remote.isp_error else ""
    if not remote.lines:
        return _panel("Internet, last 24 hours", note, "/site-manager") if note else ""
    shown = remote.lines[:len(LINE_COLOURS)]
    figures = "".join(
        f'<div style="--c:{colour}"><strong>{_speed(line)}</strong><span>{escape(line.name)}</span><small>{_state(line)}</small></div>'
        for colour, line in zip(LINE_COLOURS, shown))
    return _panel("Internet, last 24 hours", f'<div class="figures">{figures}</div>{_plot(shown, now)}{note}',
                  "/site-manager", "grow wide")


def _strips(remote: Remote, now: datetime) -> str:
    """Each connection by itself: its latency, and a cell for every half hour."""
    parts = ""
    for colour, line in zip(LINE_COLOURS, remote.lines):
        cells = strip(line.points, 24, 30, now.replace(tzinfo=timezone.utc))
        path, _ = _path(line.points, _top([p.latency for p in line.points if p.latency is not None]), now)
        parts += (f'<div class="strip" style="--c:{colour}"><div><span>{escape(line.name)}</span><strong>{_speed(line)}</strong></div>'
                  f'<svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true"><path class="line" d="{path}" '
                  f'stroke="{colour}" style="--glow:transparent"></path></svg><div class="cells" aria-hidden="true">'
                  + "".join(f'<i class="{cell.state}"></i>' for cell in cells) + f"</div><small>{_state(line)}</small></div>")
    if remote.isp_error:
        parts += f'<p class="note">Not updated: {escape(remote.isp_error)}</p>'
    if not parts:
        return ""
    key = _key(("var(--warn)", "Packet loss"), ("var(--bad)", "Down")) if remote.lines else ""
    return f'<section class="strips"><h2><a href="/site-manager">Internet, last 24 hours</a></h2>{parts}{key}</section>'


def on_map(networks: list[Net]) -> list[tuple[Net, str]]:
    """The networks that get a ring and their colours, in the order they are listed."""
    biggest = sorted(networks, key=lambda n: -n.used)[:RINGS]
    return list(zip([n for n in networks if n in biggest], NET_COLOURS))


def _usage(data: Local, title: str, css: str = "", by_ring: bool = True) -> str:
    """How full each network is. ``by_ring`` uses the map's colours, otherwise the colour says how full."""
    parts = ""
    shown = on_map(data.networks)
    for net, colour in shown:
        tone = "bad" if net.percent >= HOT else "warn" if net.percent >= WARM else ""
        ring = colour if by_ring else f"var(--{tone or 'info'})"
        parts += (f'<a class="net" href="/networks/{net.id}" style="--c:{ring}"><span class="full"><svg viewBox="0 0 128 128" '
                  f'aria-hidden="true"><circle class="ticks" cx="64" cy="64" r="61"></circle><circle class="track" cx="64" cy="64" r="50"></circle>'
                  f'<circle class="used" cx="64" cy="64" r="50" pathLength="100" stroke-dasharray="{net.percent:.1f} 100" '
                  f'transform="rotate(-90 64 64)"></circle></svg><strong>{net.percent:.0f}%</strong></span><span><b>{escape(net.name)}</b>'
                  f'<small>{escape(net.cidr)}<br>{net.used} used, <em class="{tone}">{net.free} free</em></small></span></a>')
    more = len(data.networks) - len(shown)
    aside = f"<p>and {more} more</p>" if more > 0 else ""
    return _panel(title, f'<div class="nets {css}">{parts}</div>', "/networks", "wide", aside) if parts else ""


def _meter(name: str, value: str, percent: float, tone: str) -> str:
    return (f'<div class="meter" style="--c:var(--{tone})"><span>{name}</span><b>{value}</b>'
            f'<i><i style="width:{min(max(percent, 0), 100):.0f}%"></i></i></div>')


def _gateway(gateway: Gateway | None) -> str:
    if gateway is None:
        return ""
    rows = ""
    for name, value, unit, warm, hot in (("Processor", gateway.cpu, "%", 70, 90), ("Memory", gateway.memory, "%", 85, 95),
                                         ("Temperature", gateway.temperature, " °C", 75, 90)):
        if value is not None:
            tone = "bad" if value >= hot else "warn" if value >= warm else "info"
            rows += _meter(name, f"{value:.0f}{unit}", value, tone)
    days = f"Up {gateway.days} day{'' if gateway.days == 1 else 's'}." if gateway.days else "Up less than a day."
    update = ' <em class="warn">A firmware update is available.</em>' if gateway.update else " No firmware update waiting."
    return _panel(escape(gateway.name), f'<div class="meters">{rows}</div><p>{days}{update}</p>', "/firmware")


def _pings(data: Local) -> str:
    known = [v for v in data.pings if v is not None]
    if not known:
        return ""
    top = _top(known)
    bars = ""
    for value in data.pings:
        tone = "" if value is None else "slowest" if value > VERY_SLOW else "slow" if value > SLOW else "fast"
        bars += f'<i class="{tone}" style="height:{0 if value is None else max(value / top * 100, 1):.1f}%"></i>'
    average = sum(known) / len(known)
    key = _key(("var(--info)", f"Up to {SLOW} ms"), ("var(--warn)", f"Up to {VERY_SLOW} ms"), ("var(--hot)", "Slower"))
    return _panel("Average ping response, every half hour",
                  f'<div class="chart">{_axis(top)}<div class="bars" role="img" aria-label="{average:.1f} ms on average, '
                  f'{max(known):.1f} ms at most">{bars}</div><span></span>{_hours(data.now)}</div>', "/uptime", "grow wide", key)


def _changes(data: Local, limit: int) -> str:
    rows = ""
    for change in data.changes[:limit]:
        when = change.when.replace(tzinfo=timezone.utc).astimezone()
        text = escape(change.text)
        rows += f"<li><time>{when:%H:%M}</time>" + (f'<a href="{escape(change.link)}">{text}</a>' if change.link else f"<span>{text}</span>") + "</li>"
    return _panel("Changed in the last 24 hours", f'<ul class="changes">{rows}</ul>' if rows else "<p>No changes recorded.</p>", "/history")


def _expiring(data: Local, limit: int) -> str:
    rows = ""
    for e in data.expiring[:limit]:
        tone = "bad" if e.days < 0 else "warn" if e.days <= e.notice else "info"
        left = "Expired" if e.days < 0 else "Today" if e.days == 0 else f"{e.days} day{'' if e.days == 1 else 's'}"
        rows += _meter(f"{escape(e.name)} <small>{e.kind}</small>", left, e.days / 90 * 100, tone)
    return _panel("Next to expire", f'<div class="meters">{rows}</div>', "/ssl-tracker", "grow") if rows else ""


def _dots(net: Net, radius: float) -> tuple[list[tuple[str, str, list[Host]]], int]:
    """(state, name, addresses) for each dot on a ring, and how many addresses one stands for."""
    room = int(2 * pi * radius / 15)
    each = ceil(len(net.hosts) / room) or 1
    dots = []
    for i in range(0, len(net.hosts), each):
        group = net.hosts[i:i + each]
        bad = [host.name for host in group if host.state == "down"]
        state = "down" if bad else "quiet" if all(host.state == "quiet" for host in group) else "up"
        dots.append((state, ", ".join(bad), group))
    return dots, each


def _about(net: Net, group: list[Host], now: datetime) -> str:
    """What the pointer shows on a dot."""
    if len(group) > 1:
        words = {"down": " (down)", "quiet": " (inactive)"}
        rows = [f"{host.address} {host.label or host.name}".strip() + words.get(host.state, "") for host in group[:8]]
        rows += [f"and {len(group) - 8} more"] if len(group) > 8 else []
        return "\n".join([f"{len(group)} addresses on {net.name}", *rows])
    [host] = group
    state = {"down": "Down", "quiet": "Inactive"}.get(host.state, "Active")
    seen = f", last seen {ago(host.seen, now)}" if host.seen else ""
    return f"{host.label or host.name or 'No name recorded'}\n{host.address} on {net.name}\n{state}{seen}"


def _spot(net: Net, group: list[Host], x: float, y: float, now: datetime) -> str:
    """An unseen target over a dot, bigger than the dot. Not in the tab order: there can be hundreds."""
    link = f"/ips/{group[0].id}" if len(group) == 1 else f"/networks/{net.id}"
    return (f'<a href="{link}" tabindex="-1" data-tip="{escape(_about(net, group, now))}">'
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="10"></circle></a>')


def _labels(down: list[tuple[float, float, str]]) -> str:
    """The names of up to four down devices, each in the corner that keeps the lines short."""
    named = down[:len(CORNERS)]

    def end(corner: tuple[int, int]) -> tuple[int, int]:
        return corner[0] if corner[0] > 320 else corner[0] + 190, corner[1] + 17

    corners = min(permutations(CORNERS, len(named)), key=lambda order: sum(
        dist(end(corner), (x, y)) for corner, (x, y, _) in zip(order, named)))
    text = ""
    for (left, top), (x, y, name) in zip(corners, named):
        to_x, to_y = end((left, top))
        short = name if len(name) <= 20 else f"{name[:19]}…"
        text += (f'<path d="M{x:.1f} {y:.1f}L{to_x} {to_y}"></path><rect x="{left}" y="{top}" width="190" height="34" rx="6"></rect>'
                 f'<text x="{left + 95}" y="{top + 23}">{escape(short)}</text>')
    return text


def _map(data: Local) -> str:
    if not data.networks:
        return '<section class="map empty"><p>The map draws your networks. <a href="/networks">Add the first one</a></p></section>'
    rings = sorted(on_map(data.networks), key=lambda pair: pair[0].used)  # the biggest outermost
    count, grouped = len(rings), False
    lines = shapes = marks = spots = ""
    bad = []
    for index, (net, colour) in enumerate(rings):
        radius = 270 if count == 1 else 118 + index * (270 - 118) / (count - 1)
        lines += f'<circle cx="320" cy="320" r="{radius:.0f}"></circle>'
        dots, each = _dots(net, radius)
        grouped |= each > 1
        paths = {"up": "", "quiet": ""}
        for i, (state, name, group) in enumerate(dots):
            angle = (i + index * .37) / len(dots) * 2 * pi - pi / 2
            x, y = 320 + radius * cos(angle), 320 + radius * sin(angle)
            spots += _spot(net, group, x, y, data.now)
            if state != "down":
                paths[state] += f"M{x:.1f} {y:.1f}h.01"
                continue
            marks += (f'<circle class="ping" cx="{x:.1f}" cy="{y:.1f}" r="24"></circle>'
                      f'<circle class="dot" cx="{x:.1f}" cy="{y:.1f}" r="9"></circle>')
            bad.append((x, y, name))
        shapes += f'<path d="{paths["up"]}" stroke="{colour}"></path><path d="{paths["quiet"]}" stroke="{colour}" opacity=".35"></path>'
    ticks = "".join(f"M{320 + 296 * cos(a):.1f} {320 + 296 * sin(a):.1f}L{320 + 305 * cos(a):.1f} {320 + 305 * sin(a):.1f}"
                    for a in (i / 120 * 2 * pi for i in range(120)))
    total = sum(net.used for net in data.networks)
    down = f" Down: {', '.join(data.down)}." if data.down else ""
    note = "Each dot is an address, or a few where a ring is full." if grouped else "Each dot is an address."
    return (f'<section class="map"><svg viewBox="0 0 640 640" role="img" aria-label="Map of {total} addresses on {len(data.networks)} networks.{escape(down)}">'
            '<defs><radialGradient id="core"><stop offset=".3" stop-color="var(--core)"></stop><stop offset="1" stop-color="var(--core)" stop-opacity="0">'
            f'</stop></radialGradient></defs><path class="ticks" d="{ticks}"></path><g class="orbits">{lines}</g><g class="hosts">{shapes}</g>'
            '<circle cx="320" cy="320" r="100" fill="url(#core)" opacity=".3"></circle><circle class="hub" cx="320" cy="320" r="66"></circle>'
            f'<text class="total" x="320" y="324">{total}</text><text class="unit" x="320" y="348">address{"" if total == 1 else "es"}</text>'
            f'<g class="down">{_labels(bad)}{marks}</g><g class="spots">{spots}</g></svg><p>{note} Faint dots are inactive.</p></section>')


def _timeline(data: Local, remote: Remote) -> str:
    start = data.now.replace(tzinfo=timezone.utc) - timedelta(hours=24)

    def cells(state: str) -> list[Mark]:
        found = []
        for line in remote.lines:
            for p in line.points:
                if p.state == state:
                    at = (p.time - start) / timedelta(hours=24)
                    found.append(Mark(max(at, 0), at, line.name))
        return found

    lanes = [("Down", "bad", data.outages + cells("down")), ("Packet loss", "warn", cells("loss")),
             ("Record changes", "info", data.edits), ("Scans", "scan", data.scans)]
    rows = ""
    for name, tone, marks in lanes:
        spans = "".join(f'<i style="left:{m.start * 100:.2f}%;width:{(m.end - m.start) * 100:.2f}%" title="{escape(m.text)}"></i>' for m in marks)
        rows += f'<div class="lane" style="--c:var(--{tone})"><span>{name}</span><div aria-label="{len(marks)}" role="img">{spans}</div></div>'
    return f'<section class="timeline"><h2>The last 24 hours</h2>{rows}<div class="lane"><span></span>{_hours(data.now)}</div></section>'


# --- Views ---
# ``tv`` leaves panels out, so the rest is big enough to read across a room.

def neon(data: Local, remote: Remote, tv: bool = False) -> str:
    use = _usage(data, "How full each network is", "tall", by_ring=False)
    if tv:
        return _row("r5", _internet(remote, data.now), _monitors(data, 3)) + _row("r3", use, _gateway(remote.gateway))
    return (_row("r5", _internet(remote, data.now), _monitors(data, 4))
            + _row("r3", use, _gateway(remote.gateway))
            + _row("r4", _pings(data), _changes(data, 5)))


def orbit(data: Local, remote: Remote, tv: bool = False) -> str:
    left = (f'<section class="summary">{_headline(data)}'
            + (f'<p><a href="/uptime">{data.up} of {data.total} monitors are up</a></p>' if data.total else "")
            + f"{_attention(data, 3 if tv else 5)}</section>")
    return (_row("r6 middle", left, _map(data), _strips(remote, data.now))
            + ("" if tv else _row("snug", _usage(data, "Networks on the map"))) + _row("snug", _timeline(data, remote)))


def mix(data: Local, remote: Remote, tv: bool = False) -> str:
    if tv:
        return (_row("r5", _monitors(data, 3), _map(data), _usage(data, "Networks on the map"))
                + _row("r3", _internet(remote, data.now), _gateway(remote.gateway)))
    return (_row("r6", _column("side", _monitors(data, 3, "grow"), _gateway(remote.gateway)), _map(data),
                 _column("side", _changes(data, 5), _expiring(data, 4)))
            + _row("snug", _usage(data, "Networks on the map, and how full each one is"))
            + _row("r3", _internet(remote, data.now), _pings(data)))


# Shows what a dot stands for beside the pointer. It listens on the page, because the map is redrawn all the time.
TIP = """<div id="wall-tip" hidden></div><script>
(() => {
  const tip = document.getElementById('wall-tip');
  document.addEventListener('mouseover', event => {
    const spot = event.target.closest('[data-tip]');
    tip.hidden = !spot;
    if (!spot) return;
    tip.textContent = spot.dataset.tip;
    tip.style.left = 0;  // so its width isn't squeezed by where it was
    const dot = spot.getBoundingClientRect(), box = tip.getBoundingClientRect();
    const right = dot.right + 8 + box.width < innerWidth;
    tip.style.left = Math.max(8, right ? dot.right + 8 : dot.left - 8 - box.width) + 'px';
    tip.style.top = Math.max(8, Math.min(dot.top, innerHeight - box.height - 8)) + 'px';
  });
  document.addEventListener('mouseleave', () => tip.hidden = true);
})();
</script>"""

DRAW = {"mix": mix, "neon": neon, "orbit": orbit}


def render_wall(view: str = "", size: str = ""):
    """Build the page. It has its own look, so it doesn't use the shared layout."""
    stored = app.storage.user
    state = {"view": view if view in VIEWS else stored.get("wall_view"), "size": size if size in SIZES else stored.get("wall_size"),
             "local": None, "remote": Remote(), "busy": False}
    if state["view"] not in VIEWS:
        state["view"] = "mix"
    if state["size"] not in SIZES:
        state["size"] = "normal"
    ui.dark_mode(True)
    ui.page_title("Monitoring Wall")
    ui.add_head_html(f'<link rel="stylesheet" href="/static/wall.css?v={STYLE.stat().st_mtime_ns}">')  # so updates aren't cached

    ui.add_body_html(TIP)

    def draw() -> None:
        for name, button in buttons.items():
            button.props(f'aria-pressed={"true" if name == state["view"] else "false"}')
        wall.classes(replace=f"wall {state['view']}")
        tv = state["size"] == "tv"
        root.classes(add="tv") if tv else root.classes(remove="tv")
        sizer.props(f'aria-pressed={"true" if tv else "false"}')
        if state["local"]:
            content.set_content(DRAW[state["view"]](state["local"], state["remote"], tv))

    def choose(view: str = "", size: str = "") -> None:
        state["view"] = stored["wall_view"] = view or state["view"]
        state["size"] = stored["wall_size"] = size or state["size"]
        ui.navigate.history.replace(f"/wall?view={state['view']}&size={state['size']}")  # no page load, which would leave full screen
        draw()

    async def refresh() -> None:
        if state["busy"]:
            return  # UniFi is slow to answer
        state["busy"] = True
        try:
            state["local"] = await run.io_bound(fetch_local)
            if state["remote"] == Remote():
                draw()  # don't wait for UniFi the first time
            state["remote"] = await run.io_bound(fetch_remote)
            draw()
            updated.set_text(f"Updated {datetime.now():%H:%M:%S}")
            updated.classes(remove="bad")
        except Exception as error:
            logger.exception("The monitoring wall could not be drawn")
            updated.set_text(f"Not updated at {datetime.now():%H:%M:%S}: {error}")
            updated.classes(add="bad")
        finally:
            state["busy"] = False

    root = ui.query("html")  # its text size sets the size of everything
    with ui.element("main").classes("wall") as wall:
        with ui.element("header"):
            ui.link("Home Lab Manager", "/").classes("name")
            buttons = {}
            with ui.element("div").classes("views").props('role=group aria-label="View"'):
                for name, label in VIEWS.items():
                    with ui.element("button").props("type=button").mark(name).on("click", lambda n=name: choose(n)) as buttons[name]:
                        ui.label(label)
            updated = ui.label("Loading…").classes("updated")
            with ui.element("button").props("type=button").classes("size").mark("size").on(
                    "click", lambda: choose(size="normal" if state["size"] == "tv" else "tv")) as sizer:
                ui.label("TV size")
            with ui.element("button").props("type=button").classes("screen").on("click", js_handler="""() => {
                if (document.fullscreenElement) document.exitFullscreen();
                else document.documentElement.requestFullscreen(); }"""):
                ui.label("Full screen")
        content = ui.html("", sanitize=False).classes("content")
    draw()
    ui.timer(REFRESH, refresh, immediate=True)
