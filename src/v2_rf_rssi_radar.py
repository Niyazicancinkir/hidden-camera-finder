import argparse
import asyncio
import re
import subprocess
import sys
import unicodedata

from bleak import BleakScanner


def signal_to_dbm(percent):
    return round(max(0, min(100, percent)) / 2 - 100)


def heat_label(rssi):
    if rssi >= -45:
        return "ÇOK SICAK"
    if rssi >= -60:
        return "SICAK"
    if rssi >= -75:
        return "ILIK"
    return "SOĞUK"


def beep_period_seconds(rssi):
    """Map RSSI (-95 to -35 dBm) to a beep interval (1.6 to 0.2 seconds)."""
    strength = max(0.0, min(1.0, (rssi + 95) / 60))
    return round(1.6 - strength * 1.4, 2)


def find_target_rssi(records, kind, address):
    address = address.casefold()
    return next(
        (
            record["RSSI (dBm)"]
            for record in records
            if record.get("Tür") == kind and record.get("Adres", "").casefold() == address
        ),
        None,
    )


def _normalize(text):
    text = text.replace("ı", "i").replace("İ", "I")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).lower()


def parse_wifi(text):
    networks = []
    ssid = ""
    current = None
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key, value = _normalize(key.strip()), value.strip()
        if re.fullmatch(r"ssid\s+\d+", key):
            ssid = value or "(Gizli SSID)"
            current = None
        elif re.fullmatch(r"bssid\s+\d+", key):
            current = {"Tür": "Wi-Fi", "Ad": ssid or "(Gizli SSID)", "Adres": value.upper()}
            networks.append(current)
        elif current is not None and key in ("signal", "sinyal"):
            match = re.search(r"\d+", value)
            if match:
                current["RSSI (dBm)"] = signal_to_dbm(int(match.group()))
        elif current is not None and key in ("channel", "kanal"):
            current["Kanal"] = value
    return [entry for entry in networks if "RSSI (dBm)" in entry]


def scan_wifi():
    if sys.platform != "win32":
        raise RuntimeError("Wi-Fi taraması yalnızca Windows netsh ile destekleniyor.")
    result = subprocess.run(["netsh", "wlan", "show", "networks", "mode=bssid"], capture_output=True, check=True)
    try:
        text = result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        text = result.stdout.decode("oem", errors="replace")
    normalized = _normalize(text)
    if "no wireless interface" in normalized or "kablosuz arabirim yok" in normalized:
        raise RuntimeError("Windows üzerinde kablosuz ağ arabirimi bulunamadı.")
    return parse_wifi(text)


async def scan_ble(seconds=5.0):
    found = await BleakScanner.discover(timeout=seconds, return_adv=True)
    records = []
    for device, advertisement in found.values():
        if advertisement.rssi is None:
            continue
        records.append({"Tür": "BLE", "Ad": device.name or advertisement.local_name or "(Adsız)",
                        "Adres": device.address, "RSSI (dBm)": advertisement.rssi})
    return records


def add_delta(records, baseline):
    result = []
    for record in records:
        item = dict(record)
        rssi = item["RSSI (dBm)"]
        previous = baseline.get((item["Tür"], item["Adres"]))
        item["Delta (dB)"] = rssi - previous if previous is not None else None
        item["Durum"] = heat_label(rssi)
        result.append(item)
    return sorted(result, key=lambda item: -item["RSSI (dBm)"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Wi-Fi ve BLE sinyallerini tara.")
    parser.add_argument("--ble-only", action="store_true")
    parser.add_argument("--seconds", type=float, default=5)
    args = parser.parse_args()
    results = [] if args.ble_only else scan_wifi()
    results.extend(asyncio.run(scan_ble(args.seconds)))
    for result in add_delta(results, {}):
        print(result)
