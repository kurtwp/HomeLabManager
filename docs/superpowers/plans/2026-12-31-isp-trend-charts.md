# ISP trend charts plan

**Spec:** `docs/superpowers/specs/2026-12-31-isp-trend-charts-design.md`
**Stack:** Python 3.14, NiceGUI 4.2 (`ui.echart` through `theme.chart`), pytest. No new packages.

- [x] **1. Fetching** (`app/services/site_manager_service.py`): `fetch_isp_metrics(interval="5m") -> dict`
  returns UniFi's payload, or `{"error": str, "unsupported": bool}`. Tests: 401, 404, 429, no connection.
- [x] **2. Readings** (`app/services/isp_health.py`, no UI): `parse`, `within`, `strip`, `trouble_by_hour`.
  Tests: order, missing values, gaps, seconds of downtime, local weekday and hour.
- [x] **3. Theme** (`app/pages/theme.py`): line colours per theme, and `token` on series and visualMap
  pieces so they repaint when the theme changes.
- [x] **4. Page** (`app/pages/isp_health.py`, called from `site_manager.py`): tab, switch, charts, table.
  Tests: loads on opening the tab, off the event loop; shows the newest reading; errors; hourly failure.
- [x] **5. Check** in a browser with real readings in all three themes; update `docs/discovery-features.md`.

**Review focus:** two WANs on one ISP; console with no recent readings; null values from UniFi;
switching range while loading; ISP names containing HTML.
