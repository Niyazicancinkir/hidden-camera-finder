import argparse
import ipaddress
import json
import os
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from urllib.error import URLError
from urllib.request import Request, urlopen

from manuf import manuf


PORTS = (554, 8554, 80, 8080, 81)
CAMERA_VENDORS = ("espressif", "hikvision", "dahua", "tuya", "tp-link", "tplink", "xiaomi")
OUI_VENDOR_FALLBACKS = {"CC:68:C7": "Espressif Inc."}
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
    vendor = vendor_database().get_manuf_long(mac)
    oui = mac[:8].replace("-", ":").upper()
    return vendor or OUI_VENDOR_FALLBACKS.get(oui) or "Bilinmiyor"


@lru_cache(maxsize=512)
def maclookup_vendor_for(oui):
    prefix = re.sub(r"[^0-9A-Fa-f]", "", oui)[:6].upper()
    if len(prefix) != 6:
        return None, "not_found"
    request = Request(
        f"https://api.maclookup.app/v2/macs/{prefix}",
        headers={"Accept": "application/json", "User-Agent": "CihazDedektifi/1.0"},
    )
    try:
        with urlopen(request, timeout=3) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (OSError, URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError):
        return None, "unavailable"
    company = data.get("company") if data.get("success") and data.get("found") else None
    return (company, "found") if isinstance(company, str) and company.strip() else (None, "not_found")


def open_ports(address, timeout=0.3):
    result = []
    for port in PORTS:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            if sock.connect_ex((address, port)) == 0:
                result.append(port)
    return result


def probe_open_port(address, port, timeout=2):
    ipaddress.IPv4Address(address)
    if port not in PORTS:
        raise ValueError("Yalnızca tarayıcının tanıdığı portlar test edilebilir.")
    with socket.create_connection((address, port), timeout=timeout) as sock:
        result = {"IP": address, "Port": port, "TCP": "Bağlantı başarılı"}
        if port not in (80, 81, 8080):
            result["Not"] = "Yalnızca TCP el sıkışması yapıldı; RTSP/video isteği gönderilmedi."
            return result

        sock.settimeout(timeout)
        sock.sendall(
            f"HEAD / HTTP/1.0\r\nHost: {address}\r\nConnection: close\r\n\r\n".encode("ascii")
        )
        response = sock.recv(4096).decode("iso-8859-1", errors="replace")
        headers = response.split("\r\n")
        result["HTTP"] = headers[0] if headers and headers[0].startswith("HTTP/") else "Yanıt başlığı alınamadı"
        result["Sunucu"] = next(
            (line.split(":", 1)[1].strip() for line in headers[1:] if line.lower().startswith("server:")),
            "Belirtilmedi",
        )
        result["Not"] = "Yalnızca HEAD / başlık isteği gönderildi; görüntü veya akış alınmadı."
        return result


def scan_network(enrich_vendors=True):
    local_ip, network = local_network()
    with ThreadPoolExecutor(max_workers=64) as executor:
        list(executor.map(_ping, (str(ip) for ip in network.hosts() if str(ip) != local_ip)))
    output = subprocess.run(["arp", "-a"], capture_output=True, text=True, errors="replace", check=True)
    entries = parse_arp(output.stdout, network, local_ip)
    records = []
    for ip, mac in sorted(entries.items(), key=lambda item: ipaddress.IPv4Address(item[0])):
        vendor = vendor_for(mac)
        is_camera_vendor = any(name in vendor.lower() for name in CAMERA_VENDORS)
        records.append({
            "IP": ip,
            "MAC": mac,
            "Üretici": vendor,
            "Üretici kaynağı": "Yerel OUI veritabanı" if vendor != "Bilinmiyor" else "Bilinmiyor",
            "Üretici eşleşmesi": is_camera_vendor,
        })
    with ThreadPoolExecutor(max_workers=32) as executor:
        results = list(executor.map(open_ports, (item["IP"] for item in records)))
    for item, ports in zip(records, results):
        item["Açık portlar"] = ", ".join(map(str, ports)) or "Yok"
        item["Risk puanı"] = min(
            100,
            (40 if item["Üretici eşleşmesi"] else 0)
            + (35 if 554 in ports or 8554 in ports else 0)
            + (15 if any(port in ports for port in (80, 8080, 81)) else 0),
        )

    if enrich_vendors:
        candidate_ouis = {
            item["MAC"][:8].replace(":", "").upper()
            for item in records
            if item["Risk puanı"] > 0 and not int(item["MAC"][:2], 16) & 2
        }
        if candidate_ouis:
            with ThreadPoolExecutor(max_workers=min(8, len(candidate_ouis))) as executor:
                lookups = dict(zip(candidate_ouis, executor.map(maclookup_vendor_for, candidate_ouis)))
            for item in records:
                oui = item["MAC"][:8].replace(":", "").upper()
                if item["Risk puanı"] <= 0 or oui not in lookups:
                    continue
                online_vendor, status = lookups[oui]
                if online_vendor:
                    item["Üretici"] = online_vendor
                    item["Üretici kaynağı"] = "MACLookup API"
                elif status == "not_found":
                    item["Üretici kaynağı"] = "MACLookup: kayıt yok"
                else:
                    item["Üretici kaynağı"] = "MACLookup: erişilemedi"
                item["Üretici eşleşmesi"] = any(
                    name in item["Üretici"].lower() for name in CAMERA_VENDORS
                )
                ports = [int(port) for port in item["Açık portlar"].split(", ") if port.isdigit()]
                item["Risk puanı"] = min(
                    100,
                    (40 if item["Üretici eşleşmesi"] else 0)
                    + (35 if 554 in ports or 8554 in ports else 0)
                    + (15 if any(port in ports for port in (80, 8080, 81)) else 0),
                )
    return local_ip, str(network), sorted(records, key=lambda item: -item["Risk puanı"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="İzinli yerel /24 ağını tara.")
    parser.parse_args()
    ip, subnet, devices = scan_network()
    print(f"Yerel IP: {ip} | Ağ: {subnet}")
    for device in devices:
        print(device)
