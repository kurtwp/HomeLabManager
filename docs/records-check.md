# Records vs. Network

Found under **IPAM → Records vs. Network**. It compares your IP records with what
network scans and UniFi syncs actually saw.

| Problem | Means | Button |
|---------|-------|--------|
| Different device | Another MAC address is using a recorded address | Update MAC |
| Moved | A recorded MAC address is now at another address | Follow it |
| In DHCP range | A static address you set sits inside the DHCP range | None |
| Gone quiet | A static address has not been seen for 30 days | Mark inactive |
| Name differs | The device calls itself something else | Rename |
| New arrival | A check added this address in the last 7 days | Keep |

**Ignore** (or **Keep**) hides a difference until the network says something new.
Viewers can read the page but can't change anything.

## What gets compared

- Scans run from the Networks page or on a schedule, and UniFi device and client
  syncs, save what they saw. Run one after installing or updating.
- Only what was seen in the last 7 days is compared.
- A scan learns MAC addresses only for subnets the server is directly connected
  to. UniFi sync covers the rest of a UniFi network.
- The Ping Scan, Nmap Scanner and SNMP pages add records but don't feed this check.

## Your entries are no longer overwritten

Records created by a scan or sync still follow the network. A MAC address or name
on a record you typed in, and the MAC address on a static record, are left alone
by syncs, and the difference shows up here.

**Follow it** replaces the automatically added record at the new address. It
refuses if that record has notes, tags, a device or other details. Uptime and
port monitors keep watching the old address, so update them yourself.
