"""Light, Slate (default) and Dark themes for every page.

Colours are CSS variables chosen by ``<html data-theme=...>``. The choice is kept
in the visitor's NiceGUI user storage, so it needs no database write and works
for read-only accounts too.
"""

from nicegui import app, context, ui

THEMES = {"light": "light_mode", "slate": "contrast", "dark": "dark_mode"}
DEFAULT_THEME = "slate"

# name: light, slate, dark (RGB triplets)
TOKENS = {
    "canvas": ("248 250 252", "30 41 59", "9 9 11"),
    "card": ("255 255 255", "51 65 85", "24 24 27"),
    "raised": ("241 245 249", "61 76 99", "39 39 42"),
    "line": ("203 213 225", "71 85 105", "63 63 70"),
    "fg": ("15 23 42", "241 245 249", "250 250 250"),
    "muted": ("71 85 105", "203 213 225", "161 161 170"),
    "brand": ("3 105 161", "125 211 252", "56 189 248"),
    "onbrand": ("255 255 255", "15 23 42", "9 9 11"),
    "ok": ("4 120 87", "110 231 183", "52 211 153"),
    "warn": ("180 83 9", "252 211 77", "251 191 36"),
    "bad": ("190 18 60", "253 164 175", "251 113 133"),
    "pool": ("109 40 217", "196 181 253", "167 139 250"),
    # Chart lines. Checked for colour blindness and contrast on each theme's cards.
    "series1": ("37 125 224", "51 140 237", "51 140 237"),
    "series2": ("244 114 48", "231 102 36", "231 102 36"),
    "series3": ("0 184 148", "0 168 136", "0 168 136"),
    "series4": ("242 166 0", "210 142 5", "210 142 5"),
}


def _vars(index: int) -> str:
    return "".join(f"--{name}:{values[index]};" for name, values in TOKENS.items())


# Quasar marks its colour classes !important inside a cascade layer. Only an
# !important rule in an earlier layer can override those, hence @layer theme.
CSS = f"""
@font-face {{ font-family:'Inter'; font-weight:100 900; font-display:swap;
  src:url('/static/fonts/inter-latin-wght-normal.woff2') format('woff2'); }}
@font-face {{ font-family:'JetBrains Mono'; font-weight:100 800; font-display:swap;
  src:url('/static/fonts/jetbrains-mono-latin-wght-normal.woff2') format('woff2'); }}
:root, html[data-theme=slate] {{ {_vars(1)} color-scheme:dark; }}
html[data-theme=light] {{ {_vars(0)} color-scheme:light; }}
html[data-theme=dark] {{ {_vars(2)} color-scheme:dark; }}
html, body, body.body--dark, body.body--light {{
  background:rgb(var(--canvas)); color:rgb(var(--fg)); font-family:'Inter', system-ui, sans-serif; }}
body {{ --q-primary:rgb(var(--brand)) !important; --q-dark:rgb(var(--card)) !important;
  --q-dark-page:rgb(var(--canvas)) !important; }}
.font-mono, code, pre {{ font-family:'JetBrains Mono','Fira Code',ui-monospace,monospace !important; }}

@layer theme {{
  .text-red, .text-negative {{ color:rgb(var(--bad)) !important; }}
  .text-green, .text-positive {{ color:rgb(var(--ok)) !important; }}
  .text-orange, .text-warning {{ color:rgb(var(--warn)) !important; }}
  .text-blue, .text-teal, .text-indigo {{ color:rgb(var(--brand)) !important; }}
  .text-purple {{ color:rgb(var(--pool)) !important; }}
  .text-grey, .text-gray {{ color:rgb(var(--muted)) !important; }}
  .q-btn.bg-primary, .q-badge.bg-primary, .q-chip.bg-primary {{ color:rgb(var(--onbrand)) !important; }}
}}

.text-gray-300, .text-gray-400, .text-gray-500, .text-gray-600 {{ color:rgb(var(--muted)) !important; }}
.bg-red-50, .bg-red-100, .bg-red-900, .dark\\:bg-red-900 {{ background-color:rgb(var(--bad) / .15) !important; }}
.bg-green-100, .bg-green-900, .dark\\:bg-green-900 {{ background-color:rgb(var(--ok) / .15) !important; }}
.bg-blue-50, .bg-gray-800, .dark\\:bg-gray-800 {{ background-color:rgb(var(--raised)) !important; }}

.q-header, .q-drawer {{ background:rgb(var(--card)) !important; color:rgb(var(--fg)) !important;
  border-color:rgb(var(--line)) !important; }}
.q-card, .q-table__card {{ background:rgb(var(--card)); color:rgb(var(--fg));
  border:1px solid rgb(var(--line)); border-radius:12px; box-shadow:none; }}
.q-menu, .q-dialog__inner > div {{ background:rgb(var(--card)); color:rgb(var(--fg));
  border:1px solid rgb(var(--line)); }}
.q-table th {{ color:rgb(var(--muted)); font-weight:600; }}
.q-table th, .q-table td, .q-table thead, .q-table tr, .q-table__bottom, .q-separator {{
  border-color:rgb(var(--line)) !important; }}
.q-separator {{ background:rgb(var(--line)); }}
.q-field--outlined .q-field__control:before {{ border-color:rgb(var(--line)); }}
.q-field--outlined .q-field__control:hover:before {{ border-color:rgb(var(--muted)); }}
.q-field__native, .q-field__input, .q-field__prefix, .q-field__suffix {{ color:rgb(var(--fg)) !important; }}
.q-field__label, .q-field__marginal, .q-field__bottom {{ color:rgb(var(--muted)); }}
.q-linear-progress {{ border-radius:999px; }}
.q-btn {{ border-radius:8px; }}
.q-btn--round {{ border-radius:50%; }}
.nicegui-link {{ color:rgb(var(--brand)); }}
:focus-visible {{ outline:2px solid rgb(var(--brand)); outline-offset:2px; }}

.page-container {{ padding:24px; max-width:1500px; margin:0 auto; }}
.nav-item {{ display:flex; align-items:center; gap:.75rem; width:100%; padding:.4rem .75rem;
  border-radius:999px; text-decoration:none; font-size:.875rem; color:rgb(var(--muted)) !important; }}
.nav-item:hover {{ background:rgb(var(--raised)); }}
.nav-item.nav-sub {{ padding-left:2.75rem; }}
.nav-item[aria-current] {{ background:rgb(var(--brand) / .15); color:rgb(var(--brand)) !important;
  font-weight:600; }}
.nav-group .q-item {{ min-height:40px; border-radius:8px; font-weight:600; font-size:.875rem; }}
.nav-group .q-item__section--avatar {{ min-width:36px; }}
.nav-group .nicegui-expansion-content {{ gap:2px; padding:2px 0 6px 8px; }}
.section-tabs {{ display:flex; flex-wrap:wrap; gap:.25rem; width:100%; max-width:1500px; margin:0 auto;
  padding:12px 24px 0; }}
.section-tabs .nav-item {{ width:auto; gap:.4rem; }}
html[data-theme=light] .theme-light, html[data-theme=slate] .theme-slate,
html[data-theme=dark] .theme-dark {{ background:rgb(var(--brand)) !important; color:rgb(var(--onbrand)) !important; }}

.ip-grid {{ display:grid; gap:3px; grid-template-columns:repeat(auto-fill, minmax(2.6rem, 1fr)); width:100%; }}
.ip-cell, .ip-key {{ border:1px solid rgb(var(--line)); border-radius:6px; }}
.ip-cell {{ height:2.25rem; display:flex; align-items:center; justify-content:center;
  font:500 .75rem 'JetBrains Mono',ui-monospace,monospace; color:rgb(var(--muted)); }}
.ip-key {{ display:inline-block; width:1rem; height:1rem; }}
.ip-static {{ background:rgb(var(--brand) / .25); border-color:rgb(var(--brand)); color:rgb(var(--fg)); }}
.ip-dhcp {{ background:rgb(var(--pool) / .22); border:2px dotted rgb(var(--pool)); color:rgb(var(--fg)); }}
.ip-reserved {{ background:rgb(var(--warn) / .2); border:2px dashed rgb(var(--warn)); color:rgb(var(--fg)); }}
.ip-inactive {{ background:rgb(var(--bad) / .25); border:4px double rgb(var(--bad)); color:rgb(var(--fg)); }}
@media (max-width:600px) {{ .page-container {{ padding:16px; }}
  .section-tabs {{ padding:8px 16px 0; }}
  .page-container [class*="min-w-["] {{ min-width:100% !important; }} }}
.split {{ display:grid; grid-template-columns:18rem minmax(0,1fr); gap:1rem; width:100%; align-items:start; }}
@media (max-width:1100px) {{ .split {{ grid-template-columns:minmax(0,1fr); }} }}
.subnet-card {{ display:flex; flex-direction:column; gap:.25rem; width:100%; padding:.75rem; border-radius:12px;
  border:1px solid rgb(var(--line)); background:rgb(var(--card)); color:rgb(var(--fg)) !important;
  text-decoration:none; }}
.subnet-card:hover {{ background:rgb(var(--raised)); }}
.subnet-card[aria-current=page] {{ border-color:rgb(var(--brand)); background:rgb(var(--brand) / .12); }}
.usage-bar {{ width:100%; height:.5rem; border-radius:999px; overflow:hidden; background:rgb(var(--raised));
  border:1px solid rgb(var(--line)); }}
.bg-brand {{ background-color:rgb(var(--brand)); }}
.bg-warn {{ background-color:rgb(var(--warn)); }}
.bg-bad {{ background-color:rgb(var(--bad)); }}
.cell-notes {{ min-width:12rem; max-width:22rem; max-height:4.6em; overflow:hidden; line-height:1.5; }}
.cell-notes * {{ margin:0; font-size:inherit; line-height:inherit; font-weight:inherit; }}
.cell-notes strong, .cell-notes h1, .cell-notes h2, .cell-notes h3 {{ font-weight:600; }}
.cell-notes ul, .cell-notes ol {{ padding-left:1.1rem; }}
.cell-notes ul {{ list-style:disc; }}
.cell-notes ol {{ list-style:decimal; }}
.attention-row {{ display:grid; grid-template-columns:9rem minmax(0,1fr) auto; gap:.75rem; width:100%;
  align-items:center; padding:.6rem 0; border-top:1px solid rgb(var(--line)); }}
.attention-badge {{ justify-self:start; font-size:.75rem; font-weight:600; padding:.1rem .6rem;
  border:1px solid currentColor; border-radius:999px; white-space:nowrap; }}
@media (max-width:700px) {{ .attention-row {{ grid-template-columns:minmax(0,1fr); gap:.35rem; }} }}
.address-grid {{ display:grid; grid-template-columns:minmax(0,1fr) 22rem; gap:1rem; width:100%; align-items:start; }}
@media (max-width:1100px) {{ .address-grid {{ grid-template-columns:minmax(0,1fr); }} }}
.day-strip {{ display:flex; gap:3px; width:100%; }}
.day-cell {{ flex:1; height:2.25rem; border-radius:4px; background:rgb(var(--line)); }}
.day-seen {{ background:rgb(var(--ok)); }}
.day-down {{ background:rgb(var(--bad)); }}
.service-row {{ display:grid; grid-template-columns:minmax(6rem,1fr) minmax(0,2fr) auto 7rem; gap:.75rem;
  width:100%; align-items:center; padding:.4rem 0; border-top:1px solid rgb(var(--line)); }}
.service-row a {{ overflow-wrap:anywhere; }}
@media (max-width:700px) {{ .service-row {{ grid-template-columns:minmax(0,1fr) auto; }} }}
.map-grid {{ display:grid; grid-template-columns:minmax(0,1fr) 20rem; gap:1rem; width:100%; align-items:start; }}
.map-scroll {{ overflow-x:auto; width:100%; }}
.map-tree, .map-tree ul {{ display:flex; justify-content:center; margin:0; padding:0; list-style:none; }}
.map-tree {{ min-width:max-content; margin:0 auto; }}
.map-tree ul {{ padding-top:1.25rem; position:relative; }}
.map-tree ul::before {{ content:''; position:absolute; top:0; left:50%; height:1.25rem; border-left:2px solid rgb(var(--line)); }}
.map-tree li {{ display:flex; flex-direction:column; align-items:center; position:relative; padding:.65rem .4rem 0; }}
.map-tree ul > li::before, .map-tree ul > li::after {{ content:''; position:absolute; top:0; width:50%;
  height:.65rem; border-top:2px solid rgb(var(--line)); }}
.map-tree ul > li::before {{ right:50%; }}
.map-tree ul > li::after {{ left:50%; border-left:2px solid rgb(var(--line)); }}
.map-tree ul > li:first-child::before, .map-tree ul > li:last-child::after {{ border-top:0; }}
.map-node {{ display:flex; flex-direction:column; align-items:center; width:11.5rem; padding:.4rem .5rem;
  border:2px solid rgb(var(--line)); border-radius:10px; background:rgb(var(--card)); color:rgb(var(--fg)) !important;
  text-align:center; text-decoration:none; cursor:pointer; overflow-wrap:anywhere; }}
.map-detail {{ font:400 .7rem 'JetBrains Mono',ui-monospace,monospace; color:rgb(var(--muted)); }}
.map-infra {{ border-color:rgb(var(--brand)); }}
.map-selected {{ background:rgb(var(--brand) / .18); border-width:3px; }}
.map-lost {{ background:rgb(var(--warn) / .14); }}
.map-down {{ border-color:rgb(var(--bad)); }}
.map-single {{ display:contents; }}
.map-group {{ display:flex; flex-direction:column; align-items:center; padding:.5rem;
  border:1px solid rgb(var(--line)); border-radius:14px; background:rgb(var(--raised) / .5); }}
.map-clients {{ display:flex; flex-direction:column; gap:.3rem; padding-top:.5rem; align-items:center; }}
@media (max-width:1100px) {{ .map-grid {{ grid-template-columns:minmax(0,1fr); }} }}
@media (max-width:700px) {{
  .map-tree, .map-tree ul {{ flex-direction:column; min-width:0; width:100%; }}
  .map-tree ul {{ padding:0 0 0 1rem; }}
  .map-tree li {{ align-items:stretch; padding:.5rem 0 0; }}
  .map-tree ul::before, .map-tree ul > li::before, .map-tree ul > li::after {{ display:none; }}
  .map-tree ul {{ border-left:2px solid rgb(var(--line)); }}
  .map-node {{ width:100%; }}
  .map-group {{ align-items:stretch; }}
  .map-clients {{ align-items:stretch; padding-left:1rem; }} }}
.data-table {{ width:100%; border-collapse:collapse; font-size:.875rem; text-align:left; }}
.data-table th {{ padding:.5rem; font-size:.75rem; font-weight:600; color:rgb(var(--muted));
  border-bottom:1px solid rgb(var(--line)); white-space:nowrap; text-align:left; }}
.data-table td {{ padding:.4rem .5rem; border-bottom:1px solid rgb(var(--line)); vertical-align:middle; }}
.data-table tr:hover td {{ background:rgb(var(--raised)); }}
button.ip-cell {{ cursor:pointer; }}
button.ip-cell:hover {{ outline:2px solid rgb(var(--brand)); }}
.card-grid {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(min(19rem, 100%), 1fr)); gap:.75rem; width:100%; }}
.bit {{ height:2.25rem; display:flex; align-items:center; justify-content:center; border-radius:4px;
  border:1px dashed rgb(var(--line)); font:500 .8rem 'JetBrains Mono',ui-monospace,monospace; }}
.bit-net {{ border:1px solid rgb(var(--brand)); background:rgb(var(--brand) / .25); }}
.nicegui-markdown h1 {{ font-size:1.5rem; line-height:2rem; font-weight:700; margin:.5rem 0; }}
.nicegui-markdown h2 {{ font-size:1.25rem; line-height:1.75rem; font-weight:600; margin:1rem 0 .5rem; }}
.nicegui-markdown h3 {{ font-size:1.05rem; line-height:1.5rem; font-weight:600; margin:.75rem 0 .5rem; }}
@media (prefers-reduced-motion: reduce) {{ * {{ transition:none !important; animation:none !important; }} }}
"""

_SHORTCUT = """<script>
document.addEventListener('keydown', function (e) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    const box = document.querySelector('.quick-search input');
    if (box) { e.preventDefault(); box.focus(); box.select(); }
  }
});
</script>"""


def current_theme() -> str:
    stored = app.storage.user
    theme = stored.get("theme")
    if theme not in THEMES:
        # Someone who had picked light mode before the themes existed keeps it.
        theme = "light" if stored.get("dark_mode") is False else DEFAULT_THEME
    return theme


def paint_chart(options: dict, theme: str) -> dict:
    """Set a chart's text and line colours for a theme.

    ECharts draws on a canvas, so it can't follow the CSS variables by itself.
    A series or visualMap piece with a ``token`` gets that theme colour.
    """
    index = list(THEMES).index(theme)

    def rgb(name: str) -> str:
        return f"rgb({TOKENS[name][index].replace(' ', ',')})"

    fg, muted, line, card = (rgb(name) for name in ("fg", "muted", "line", "card"))
    if "visualMap" in options:
        options["visualMap"].setdefault("textStyle", {})["color"] = fg
        for piece in options["visualMap"].get("pieces", []):
            if "token" in piece:
                piece["color"] = rgb(piece["token"])
    if "legend" in options:
        options["legend"].setdefault("textStyle", {})["color"] = fg
        options["legend"]["inactiveColor"] = line
    tooltip = options.setdefault("tooltip", {})
    tooltip.update(backgroundColor=card, borderColor=line)
    tooltip.setdefault("textStyle", {})["color"] = fg
    for key in ("xAxis", "yAxis"):
        if key in options:
            axis = options[key]
            axis.setdefault("axisLabel", {})["color"] = muted
            axis.setdefault("nameTextStyle", {})["color"] = muted
            axis.setdefault("axisLine", {}).setdefault("lineStyle", {})["color"] = line
            axis.setdefault("splitLine", {}).setdefault("lineStyle", {})["color"] = line
    for series in options.get("series", []):
        if "token" in series:
            series["color"] = rgb(series["token"])
        if "borderWidth" in series.get("itemStyle", {}):
            series["itemStyle"]["borderColor"] = card
        if series.get("type") == "pie":
            # ECharts outlines slice labels in white unless told not to
            series.setdefault("label", {}).update(color=fg, textBorderWidth=0)
        for item in series.get("markLine", {}).get("data", []):
            item.setdefault("label", {})["color"] = muted
    return options


def chart(options: dict):
    """A ``ui.echart`` in the current theme's colours. Use this instead of ui.echart."""
    return ui.echart(paint_chart(options, current_theme()))


def apply_theme():
    """Style the current page. Returns the dark-mode element the switcher drives."""
    theme = current_theme()
    ui.add_head_html(f"<script>document.documentElement.dataset.theme='{theme}'</script>" + _SHORTCUT)
    ui.add_css(CSS)
    return ui.dark_mode(theme != "light")


def theme_switcher(dark) -> None:
    def choose(name: str) -> None:
        app.storage.user["theme"] = name
        dark.value = name != "light"
        ui.run_javascript(f"document.documentElement.dataset.theme='{name}'")
        for element in list(context.client.elements.values()):
            if isinstance(element, ui.echart):
                paint_chart(element.options, name)
                element.update()

    with ui.row().classes("items-center gap-0 no-wrap").props('role=group aria-label="Theme"'):
        for name, icon in THEMES.items():
            button = ui.button(icon=icon, color=None, on_click=lambda n=name: choose(n))
            button.props(f'flat dense aria-label="{name.title()} theme"').classes(f"theme-{name} px-2")
            button.tooltip(f"{name.title()} theme")
