# Network Map

**Where:** IPAM → Network Map (`/map`)

The map shows what is plugged into what, using the switch ports and access points the UniFi controller reports. It is saved at each UniFi sync (or with **Update from UniFi**), so the page opens without waiting on the controller.

- **Map:** gateway at the top, then switches and access points with the devices on them. Click a switch or access point to see what you would lose if it failed, including known services on those addresses. Each named service is listed once per machine, with its ports. A second address counts with its machine when it has the same MAC, is linked to the same device, or both are on the server running the app. A matching name is not enough.
- **Ports:** each switch and access point with what is on every port.

Needs the UniFi address and API key. Anything UniFi does not place is listed under "Connection not reported". Devices that are switched off or disconnected are not listed, and unmanaged switches are not visible.
