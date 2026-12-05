import ipaddress
import io
import json
import socket
import sys
import time
import unittest
from unittest.mock import MagicMock, patch
import urllib.request
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from v1_network_scanner import maclookup_vendor_for, parse_arp, probe_open_port, vendor_for
from v2_rf_rssi_radar import add_delta, beep_period_seconds, find_target_rssi, heat_label, parse_wifi
from v3_optical_magnetometer import (
    GlintDetector,
    MagnetometerListener,
    highlight_ir,
    magnetic_beep_period,
    parse_magnetic_data,
)


class DetectorTests(unittest.TestCase):
    def test_arp_and_vendor(self):
        arp = """Interface: 192.168.1.76 --- 0x4
        192.168.1.10  24-0a-c4-00-00-01 dynamic
        192.168.1.255 ff-ff-ff-ff-ff-ff static
        Interface: 192.168.1.77 --- 0x5
        192.168.1.11  24-0a-c4-00-00-02 dynamic
        """
        result = parse_arp(arp, ipaddress.IPv4Network("192.168.1.0/24"), "192.168.1.76")
        self.assertEqual(result, {"192.168.1.10": "24:0A:C4:00:00:01"})
        self.assertIn("Espressif", vendor_for(result["192.168.1.10"]))
        self.assertEqual(vendor_for("CC:68:C7:97:D8:98"), "Espressif Inc.")
        self.assertEqual(vendor_for("02:00:00:00:00:01"), "Yerel/rastgele MAC")

    @patch("v1_network_scanner.urlopen")
    def test_maclookup_queries_only_oui_prefix(self, mock_urlopen):
        maclookup_vendor_for.cache_clear()
        mock_urlopen.return_value = io.BytesIO(
            json.dumps({"success": True, "found": True, "company": "Espressif Inc."}).encode()
        )
        self.assertEqual(maclookup_vendor_for("CC68C7"), ("Espressif Inc.", "found"))
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.maclookup.app/v2/macs/CC68C7")
        self.assertNotIn("97D898", request.full_url)
        maclookup_vendor_for.cache_clear()

    @patch("v1_network_scanner.socket.create_connection")
    def test_safe_port_probe_uses_http_head_without_streaming(self, mock_connect):
        mock_socket = MagicMock()
        mock_socket.__enter__.return_value = mock_socket
        mock_socket.recv.return_value = b"HTTP/1.1 200 OK\r\nServer: Example\r\n\r\n"
        mock_connect.return_value = mock_socket
        result = probe_open_port("192.168.1.89", 80)
        request = mock_socket.sendall.call_args.args[0]
        self.assertTrue(request.startswith(b"HEAD / HTTP/1.0"))
        self.assertNotIn(b"GET ", request)
        self.assertEqual(result["HTTP"], "HTTP/1.1 200 OK")
        self.assertIn("görüntü veya akış alınmadı", result["Not"])

    def test_wifi_and_delta(self):
        text = """SSID 1 :
            BSSID 1 : 24:0A:C4:11:22:33
            Sinyal : 90%
            Kanal : 6
            BSSID 2 : 24:0A:C4:11:22:44
            Sinyal : 80%
        """
        records = parse_wifi(text)
        self.assertEqual(records[0]["Ad"], "(Gizli SSID)")
        self.assertEqual(records[0]["RSSI (dBm)"], -55)
        self.assertEqual(len(records), 2)
        rows = add_delta(records, {("Wi-Fi", records[0]["Adres"]): -70})
        self.assertEqual(rows[0]["Delta (dB)"], 15)
        self.assertIsNone(rows[1]["Delta (dB)"])
        self.assertEqual(heat_label(-45), "ÇOK SICAK")
        self.assertEqual(heat_label(-60), "SICAK")

    def test_rssi_approach_beep_mapping_and_target_lookup(self):
        self.assertGreater(beep_period_seconds(-80), beep_period_seconds(-45))
        self.assertEqual(beep_period_seconds(-100), 1.6)
        self.assertEqual(beep_period_seconds(-20), 0.2)
        records = [{"Tür": "BLE", "Adres": "AA:BB:CC", "RSSI (dBm)": -52}]
        self.assertEqual(find_target_rssi(records, "BLE", "aa:bb:cc"), -52)
        self.assertIsNone(find_target_rssi(records, "Wi-Fi", "AA:BB:CC"))

    def test_magnetic_alarm_beep_speeds_up_with_deviation(self):
        self.assertGreater(magnetic_beep_period(20, 10), magnetic_beep_period(50, 10))
        self.assertEqual(magnetic_beep_period(10, 10), 1.2)
        self.assertEqual(magnetic_beep_period(1000, 10), 0.3)

    def test_glint_consistency_and_size(self):
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        cv2.circle(frame, (50, 50), 5, (255, 255, 255), -1)
        detector = GlintDetector()
        self.assertEqual(detector.process(frame)[1], 0)
        self.assertEqual(detector.process(frame)[1], 0)
        self.assertEqual(detector.process(frame)[1], 1)
        self.assertEqual(detector.process(frame, max_area=10)[1], 0)
        self.assertEqual(detector.process(frame)[1], 0)

    def test_purple_highlight(self):
        hsv = np.uint8([[[150, 255, 200], [50, 255, 200]]])
        image, count = highlight_ir(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR))
        self.assertEqual(count, 1)
        self.assertGreater(int(image[0, 0, 2]), int(image[0, 0, 1]))

    def test_sensor_payload(self):
        data = {"payload": [{"name": "accelerometer", "values": {"x": 1, "y": 2, "z": 3}},
                            {"name": "magnetometer", "values": {"x": 3, "y": 4, "z": 0}}]}
        self.assertEqual(parse_magnetic_data(data), [(3.0, 4.0, 0.0)])
        with self.assertRaises(ValueError):
            parse_magnetic_data({"x": "nan", "y": 0, "z": 0})

    def test_udp_http_and_calibration(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        listener = MagnetometerListener("127.0.0.1", port)
        listener.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                sender.sendto(b'{"x":3,"y":4,"z":0}', ("127.0.0.1", port))
            deadline = time.monotonic() + 2
            while not listener.snapshot()[0] and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(listener.calibrate(), 5)
            payload = {"payload": [{"name": "magnetometer", "values": {"x": 0, "y": 0, "z": 12}}]}
            request = urllib.request.Request(f"http://127.0.0.1:{port}/data",
                                             data=json.dumps(payload).encode(),
                                             headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=2) as response:
                self.assertEqual(response.status, 200)
            samples, baseline, error = listener.snapshot()
            self.assertEqual(samples[-1][2], 12)
            self.assertEqual(baseline, 5)
            self.assertIsNone(error)
        finally:
            listener.stop()


if __name__ == "__main__":
    unittest.main()
