# IP Conflict Detection

The **Conflict Detection** feature looks for duplicate IP addresses and MAC address conflicts in your records and lists them on the home page.

## What It Detects

### IP Conflicts
Multiple active entries with the same IP address. This can happen when:
- Two devices are statically assigned the same IP
- A DHCP lease conflicts with a static assignment
- Stale entries weren't cleaned up after a re-IP

### MAC Conflicts
The same MAC address appearing on multiple active IPs within the same network. This indicates:
- A device changed its IP but the old entry wasn't updated
- ARP spoofing or a misconfigured device
- Duplicate scan results from different sources

Note: A single MAC with multiple IPs on *different* networks is normal (e.g. a router with interfaces on multiple VLANs) and is not flagged.

## Where Conflicts Appear

### Home Page
Each conflict is a row in the **Needs attention** list, with a button that opens the address. After three, the rest are summed up in one row.

If one machine really does use several addresses, press **That's one machine** on a **Same MAC** row to stop listing it until its addresses change. A shared MAC is also left out when all its addresses belong to one device.

## Conflict Details Shown

For each IP conflict:
- The duplicated address
- Number of entries
- Hostname, MAC, network, source, and last-seen for each entry

For each MAC conflict:
- The duplicated MAC address
- Number of IPs using it on the same network
- Address, hostname, network, and source for each entry

## Resolution

Conflicts must be resolved manually since the system can't determine which entry is correct:

1. Navigate to the IPs page (`/ips`)
2. Find the conflicting entries
3. Delete the stale/incorrect entry, or update it to the correct values

## Tips

- Run a UniFi sync or network scan, then check the home page for new conflicts
- IP conflicts often indicate a DHCP exhaustion issue where static IPs overlap with the DHCP range
- Set DHCP ranges on your networks to help the system classify IPs correctly and avoid overlaps
- MAC conflicts on the same subnet usually mean stale data — delete the older entry
