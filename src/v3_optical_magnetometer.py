import argparse
import json
import math
import socket
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np


class GlintDetector:
    def __init__(self):
        self.tracks = []

    def process(self, frame, threshold=245, min_area=3, max_area=300, circularity=0.70, frames=3):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        _, mask = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in contours:
            area = cv2.contourArea(contour)
            perimeter = cv2.arcLength(contour, True)
            if not min_area <= area <= max_area or perimeter == 0:
                continue
            if 4 * math.pi * area / (perimeter * perimeter) <= circularity:
                continue
            (x, y), radius = cv2.minEnclosingCircle(contour)
            candidates.append((x, y, radius))
        next_tracks = []
        used = set()
        confirmed = []
        for x, y, radius in candidates:
            matches = [(math.hypot(x - tx, y - ty), index, count)
                       for index, (tx, ty, count) in enumerate(self.tracks)
                       if index not in used and math.hypot(x - tx, y - ty) <= max(8, radius * 2)]
            count = 1
            if matches:
                _, index, previous_count = min(matches)
                used.add(index)
                count = previous_count + 1
            next_tracks.append((x, y, count))
            if count >= frames:
                confirmed.append((int(x), int(y), max(8, int(radius) + 4)))
        self.tracks = next_tracks
        output = frame.copy()
        for x, y, radius in confirmed:
            cv2.circle(output, (x, y), radius, (0, 0, 255), 2)
        return output, len(confirmed)


def magnetic_beep_period(delta, threshold):
    """Return 1.2–0.3 seconds as magnetic deviation rises above the alarm threshold."""
    threshold = max(0.1, float(threshold))
    excess = max(0.0, float(delta) - threshold)
    strength = min(1.0, excess / (threshold * 4))
    return round(1.2 - strength * 0.9, 2)


def highlight_ir(frame, min_brightness=100):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    purple = cv2.inRange(hsv, np.array([125, 45, min_brightness]), np.array([175, 255, 255]))
    output = frame.copy()
    overlay = np.zeros_like(frame)
    overlay[:] = (0, 0, 255)
    blended = cv2.addWeighted(frame, 0.25, overlay, 0.75, 0)
    output[purple > 0] = blended[purple > 0]
    return output, int(np.count_nonzero(purple))


def parse_magnetic_data(data):
    if not isinstance(data, dict):
        raise ValueError("JSON nesnesi bekleniyor.")
    if "payload" in data:
        if not isinstance(data["payload"], list):
            raise ValueError("payload bir liste olmalı.")
        entries = [item for item in data["payload"] if isinstance(item, dict) and
                   str(item.get("name", "")).lower() in ("magnetometer", "magneticfield", "magnetic_field")]
    elif "magnetometer" in data:
        entries = [data["magnetometer"]]
    elif "name" in data and str(data["name"]).lower() not in ("magnetometer", "magneticfield", "magnetic_field"):
        entries = []
    else:
        entries = [data]
    values = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Manyetometre verisi nesne olmalı.")
        coordinates = entry.get("values", entry)
        if not isinstance(coordinates, dict):
            raise ValueError("Manyetometre values alanı nesne olmalı.")
        try:
            xyz = tuple(float(coordinates[axis]) for axis in ("x", "y", "z"))
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError("Sayısal x, y, z alanları gerekli.") from exc
        if not all(math.isfinite(value) for value in xyz):
            raise ValueError("Manyetik alan değerleri sonlu olmalı.")
        values.append(xyz)
    return values


class MagnetometerListener:
    def __init__(self, host="0.0.0.0", port=5005):
        self.host = host
        self.port = port
        self.lock = threading.Lock()
        self.samples = deque(maxlen=200)
        self.error = None
        self.baseline = None
        self.running = False
        self.udp = None
        self.http = None

    def accept(self, raw):
        data = json.loads(raw)
        samples = parse_magnetic_data(data)
        with self.lock:
            for xyz in samples:
                self.samples.append((time.time(), xyz, math.sqrt(sum(value * value for value in xyz))))
        return len(samples)

    def start(self):
        listener = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if size < 0 or size > 1_000_000:
                        raise ValueError("Geçersiz veri boyutu.")
                    self.connection.settimeout(3)
                    listener.accept(self.rfile.read(size))
                except (ValueError, UnicodeDecodeError, OSError) as exc:
                    with listener.lock:
                        listener.error = f"HTTP verisi: {exc}"
                    self.send_error(400, "Invalid sensor data")
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")

            def log_message(self, format, *args):
                return

        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            udp.bind((self.host, self.port))
            udp.settimeout(0.5)
            http = ThreadingHTTPServer((self.host, self.port), Handler)
        except OSError:
            udp.close()
            raise
        http.daemon_threads = True
        self.udp = udp
        self.http = http
        self.running = True
        threading.Thread(target=self._receive, daemon=True).start()
        threading.Thread(target=http.serve_forever, daemon=True).start()

    def _receive(self):
        while self.running:
            try:
                raw, _ = self.udp.recvfrom(65535)
                if not self.accept(raw):
                    raise ValueError("Paket manyetometre verisi içermiyor.")
            except socket.timeout:
                continue
            except (ValueError, UnicodeDecodeError) as exc:
                with self.lock:
                    self.error = f"UDP verisi: {exc}"
            except OSError as exc:
                if self.running:
                    with self.lock:
                        self.error = f"UDP dinleyicisi: {exc}"
                break

    def snapshot(self):
        with self.lock:
            return list(self.samples), self.baseline, self.error

    def calibrate(self):
        with self.lock:
            if not self.samples:
                raise ValueError("Kalibrasyon için önce manyetometre verisi alınmalı.")
            recent = list(self.samples)[-20:]
            self.baseline = sum(sample[2] for sample in recent) / len(recent)
            return self.baseline

    def stop(self):
        self.running = False
        if self.http is not None:
            self.http.shutdown()
            self.http.server_close()
        if self.udp is not None:
            self.udp.close()


def main():
    parser = argparse.ArgumentParser(description="Optik tarama veya manyetometre dinleme.")
    parser.add_argument("--mode", choices=("optical", "ir", "sensor"), default="optical")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--port", type=int, default=5005)
    args = parser.parse_args()
    if args.mode == "sensor":
        listener = MagnetometerListener(port=args.port)
        listener.start()
        print(f"UDP ve HTTP :{args.port} dinleniyor. Çıkmak için Ctrl+C.")
        try:
            last = 0
            while True:
                samples, baseline, error = listener.snapshot()
                if samples and samples[-1][0] != last:
                    last, xyz, magnitude = samples[-1]
                    print(f"x,y,z={xyz} | {magnitude:.2f} µT | {error or ''}", flush=True)
                time.sleep(0.25)
        except KeyboardInterrupt:
            pass
        finally:
            listener.stop()
        return
    capture = cv2.VideoCapture(args.camera)
    if not capture.isOpened():
        capture.release()
        raise RuntimeError(f"Kamera açılamadı: {args.camera}")
    detector = GlintDetector()
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                raise RuntimeError("Kameradan kare okunamadı.")
            image, count = detector.process(frame) if args.mode == "optical" else highlight_ir(frame)
            cv2.putText(image, f"Candidates: {count}", (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            cv2.imshow("Camera detective - Q to quit", image)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        capture.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
