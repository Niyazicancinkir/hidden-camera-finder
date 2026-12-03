import argparse
import ipaddress
import os
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from manuf import manuf


PORTS = (554, 8554, 80, 8080, 81)
CAMERA_VENDORS = ("espressif", "hikvision", "dahua", "tuya", "tp-link", "tplink", "xiaomi")
MAC_PATTERN = r"(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}"


def local_network():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect(("192.0.2.1", 80))
        address = sock.getsockname()[0]
    ip = ipaddress.IPv4Address(address)
    if ip.is_loopback or ip.is_link_local:
        raise RuntimeError(f"Kullanılabilir yerel IPv4 adresi bulunamadı: {ip}")
    return str(ip), ipaddress.IPv4Network(f"{ip}/24", strict=False)


def _ping(address):
    args = ["ping", "-n", "1", "-w", "350", str(address)] if os.name == "nt" else [
        "ping", "-c", "1", "-W", "1", str(address)
    ]
    subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def parse_arp(text, network, interface_ip=None):
    devices = {}
    in_interface = interface_ip is None or os.name != "nt"
    for line in text.splitlines():
        interface = re.search(r"(?:Interface|Arayüz|Arabirim):\s*(\d+\.\d+\.\d+\.\d+)", line, re.I)
        if interface:
            in_interface = interface.group(1) == interface_ip
            continue
        if not in_interface:
            continue
        ip_match = re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", line)
        mac_match = re.search(MAC_PATTERN, line)
        if not ip_match or not mac_match:
            continue
        try:
            ip = ipaddress.IPv4Address(ip_match.group())
        except ipaddress.AddressValueError:
            continue
        mac = mac_match.group().replace("-", ":").upper()
        if ip in network and ip not in (network.network_address, network.broadcast_address) and not int(mac[:2], 16) & 1:
            devices[str(ip)] = mac
    return devices


@lru_cache(maxsize=1)
def vendor_database():
    return manuf.MacParser()


def vendor_for(mac):
    if int(mac[:2], 16) & 2:
        return "Yerel/rastgele MAC"
    return vendor_database().get_manuf_long(mac) or "Bilinmiyor"


def open_ports(address, timeout=0.3):
    result = []
    for port in PORTS:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            if sock.connect_ex((address, port)) == 0:
                result.append(port)
    return result


def scan_network():
    local_ip, network = local_network()
    with ThreadPoolExecutor(max_workers=64) as executor:
        list(executor.map(_ping, (str(ip) for ip in network.hosts() if str(ip) != local_ip)))
    output = subprocess.run(["arp", "-a"], capture_output=True, text=True, errors="replace", check=True)
    entries = parse_arp(output.stdout, network, local_ip)
    records = []
    for ip, mac in sorted(entries.items(), key=lambda item: ipaddress.IPv4Address(item[0])):
        vendor = vendor_for(mac)
        is_camera_vendor = any(name in vendor.lower() for name in CAMERA_VENDORS)
        records.append({"IP": ip, "MAC": mac, "Üretici": vendor, "Üretici eşleşmesi": is_camera_vendor})
    with ThreadPoolExecutor(max_workers=32) as executor:
        results = list(executor.map(open_ports, (item["IP"] for item in records)))
    for item, ports in zip(records, results):
        score = min(100, (40 if item["Üretici eşleşmesi"] else 0) + (35 if 554 in ports or 8554 in ports else 0) + (15 if any(port in ports for port in (80, 8080, 81)) else 0))
        item["Açık portlar"] = ", ".join(map(str, ports)) or "Yok"
        item["Risk puanı"] = score
    return local_ip, str(network), sorted(records, key=lambda item: -item["Risk puanı"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="İzinli yerel /24 ağını tara.")
    parser.parse_args()
    ip, subnet, devices = scan_network()
    print(f"Yerel IP: {ip} | Ağ: {subnet}")
    for device in devices:
        print(device)
