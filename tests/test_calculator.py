"""The calculator's numbers, including the cases that have no broadcast address."""

import ipaddress

from app.pages.calculator import describe


def _result(cidr):
    return dict(describe(ipaddress.ip_network(cidr, strict=False)))


def test_ordinary_subnet():
    result = _result("192.168.20.30/24")
    assert result["Network Address"] == "192.168.20.0/24"
    assert result["Broadcast Address"] == "192.168.20.255"
    assert result["Usable Host Range"] == "192.168.20.1 – 192.168.20.254"
    assert result["Usable Hosts"] == "254"


def test_point_to_point_and_single_host():
    assert _result("10.0.0.3/31")["Usable Hosts"] == "2"
    assert _result("10.0.0.3/32")["Usable Host Range"] == "10.0.0.3"


def test_huge_networks_answer_without_listing_hosts():
    assert _result("10.0.0.0/8")["Usable Hosts"] == "16,777,214"
    assert _result("2001:db8::/32")["Broadcast Address"] == "N/A (IPv6)"
