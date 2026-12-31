"""UniFi Site Manager API service (cloud API at api.ui.com).

Provides cross-site overview: hosts, sites, devices, ISP metrics.
Auth: X-API-KEY header with key from unifi.ui.com → Settings → API Keys.
Base URL: https://api.ui.com/v1
Read-only API.
"""

import httpx
from config import UNIFI_CLOUD_API_KEY


SITE_MANAGER_BASE_URL = "https://api.ui.com/v1"

CLOUD_HEADERS = {
    "X-API-KEY": UNIFI_CLOUD_API_KEY,
    "Accept": "application/json",
}


def is_configured() -> bool:
    """Check if Site Manager API is configured."""
    return bool(UNIFI_CLOUD_API_KEY and UNIFI_CLOUD_API_KEY != "your_cloud_key_here")


def _get_client() -> httpx.Client:
    """Create an httpx client for Site Manager API."""
    return httpx.Client(
        base_url=SITE_MANAGER_BASE_URL,
        headers=CLOUD_HEADERS,
        timeout=15.0,
    )


def test_connection() -> dict:
    """Test the Site Manager API connection."""
    if not is_configured():
        return {
            "success": False,
            "error": "Site Manager API not configured. Set UNIFI_CLOUD_API_KEY in .env "
                     "(get it from unifi.ui.com → Settings → API Keys)",
        }
    try:
        with _get_client() as client:
            r = client.get("/hosts")
            r.raise_for_status()
            data = r.json()
            hosts = data if isinstance(data, list) else data.get("data", [])
            return {
                "success": True,
                "hosts": len(hosts),
            }
    except httpx.ConnectError:
        return {"success": False, "error": "Cannot connect to api.ui.com"}
    except httpx.HTTPStatusError as e:
        return {"success": False, "error": f"HTTP {e.response.status_code}: Check API key"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def fetch_hosts() -> list[dict]:
    """Fetch all hosts (controllers) from Site Manager."""
    with _get_client() as client:
        r = client.get("/hosts")
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, list) else data.get("data", [])


def host_names() -> dict[str, str]:
    """Console names by ID, or nothing when they can't be fetched."""
    try:
        hosts = fetch_hosts()
    except Exception:
        return {}
    return {h.get("id"): (h.get("reportedState") or {}).get("hostname") for h in hosts}


def fetch_host_by_id(host_id: str) -> dict:
    """Fetch a specific host by ID."""
    with _get_client() as client:
        r = client.get(f"/hosts/{host_id}")
        r.raise_for_status()
        return r.json()


def fetch_sites() -> list[dict]:
    """Fetch all sites across all hosts."""
    with _get_client() as client:
        r = client.get("/sites")
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, list) else data.get("data", [])


def fetch_devices() -> tuple[list[dict], list[dict]]:
    """Fetch all devices across all sites (flattened from host groupings).
    
    Returns:
        Tuple of (current_devices, old_devices) — deduplicated by MAC.
        Current = online or from named host. Old = stale/duplicate entries.
    """
    with _get_client() as client:
        r = client.get("/devices")
        r.raise_for_status()
        data = r.json()
        raw_list = data if isinstance(data, list) else data.get("data", [])

        # The API returns [{hostId, hostName, devices: [...]}, ...]
        # Flatten into a single device list with hostName attached
        all_devices = []
        for entry in raw_list:
            host_name = entry.get("hostName") or entry.get("hostId", "Unknown")
            devices = entry.get("devices", [])
            if isinstance(devices, list):
                for dev in devices:
                    dev["_hostName"] = host_name
                    all_devices.append(dev)
            else:
                all_devices.append(entry)

        # Separate current vs old by MAC
        # Current = online or from a named host; Old = stale duplicates
        seen_macs = {}
        old_devices = []
        for dev in all_devices:
            mac = dev.get("mac", "")
            if mac in seen_macs:
                existing = seen_macs[mac]
                # Decide which is current, which is old
                if dev.get("status") == "online" and existing.get("status") != "online":
                    old_devices.append(existing)
                    seen_macs[mac] = dev
                elif dev.get("_hostName", "").isalpha() and not existing.get("_hostName", "").isalpha():
                    old_devices.append(existing)
                    seen_macs[mac] = dev
                else:
                    old_devices.append(dev)
            else:
                seen_macs[mac] = dev

        current_devices = list(seen_macs.values())
        return current_devices, old_devices


def fetch_isp_metrics(interval: str = "5m") -> dict:
    """Fetch ISP metrics at "5m" or "1h" intervals.

    Returns UniFi's answer, or ``{"error": reason, "unsupported": bool}``.
    """
    try:
        r = httpx.get(
            f"{SITE_MANAGER_BASE_URL}/isp-metrics/{interval}",
            headers=CLOUD_HEADERS,
            timeout=15.0,
        )
        if r.status_code == 200:
            return r.json()
    except httpx.TimeoutException:
        return {"error": "api.ui.com took too long to answer.", "unsupported": False}
    except httpx.TransportError:
        return {"error": "Cannot reach api.ui.com.", "unsupported": False}
    except ValueError:
        return {"error": "api.ui.com sent an answer that isn't JSON.", "unsupported": False}

    reasons = {
        401: "api.ui.com rejected the API key. Check UNIFI_CLOUD_API_KEY in .env, then restart the app.",
        404: "The ISP metrics endpoint is not available for this account or firmware version.",
        429: "UniFi says too many requests were made. Wait a few minutes and refresh.",
    }
    return {
        "error": reasons.get(r.status_code, f"api.ui.com answered with HTTP {r.status_code}."),
        "unsupported": r.status_code == 404,
    }
