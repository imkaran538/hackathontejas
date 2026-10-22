"""
Pretend to be the ESP32 sensor node and the ESP32-CAM, so server.py can be tested without hardware.

  python simulate_devices.py sensors high          send one sensor reading: low | moderate | high
  python simulate_devices.py sensors 24 85 70      or exact values: temperature_c humidity_pct soil_moisture_pct
  python simulate_devices.py photo leaf.jpg        upload a leaf photo, like the camera would
  python simulate_devices.py photo                 upload a plain green test image (no file needed)
  python simulate_devices.py loop leaf.jpg         send sensors every 5 s and act as the camera:
                                                   press "Request camera photo" on the dashboard and
                                                   this script uploads leaf.jpg within about 2 s

Settings (optional environment variables):
  SERVER   address of the server, default http://localhost:8000
  API_KEY  only if you started server.py with API_KEY set
"""
import io
import os
import random
import sys
import time

import requests

SERVER = os.environ.get("SERVER", "http://localhost:8000").rstrip("/")
HEADERS = {"X-Key": os.environ["API_KEY"]} if os.environ.get("API_KEY") else {}

SCENARIOS = {                       # temperature_c, humidity_pct, soil_moisture_pct
    "low":      (35, 35, 15),       # hot, dry, dry soil
    "moderate": (26, 70, 50),
    "high":     (24, 88, 75),       # mild, humid, wet soil: favours leaf disease
}


def send_sensors(t, h, m):
    r = requests.post(SERVER + "/api/sensors", headers=HEADERS, timeout=10,
                      json={"temperature_c": t, "humidity_pct": h, "soil_moisture_pct": m})
    print(f"sensors  {t} C, {h}% humidity, {m}% soil  ->  {r.status_code} {r.text.strip()}")


def jpeg_bytes(path):
    if path:
        with open(path, "rb") as f:
            return f.read()
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (300, 300), (30, 120, 40)).save(buf, "JPEG")
    return buf.getvalue()


def send_photo(data):
    r = requests.post(SERVER + "/api/cam/upload", data=data, timeout=60,
                      headers={**HEADERS, "Content-Type": "image/jpeg"})
    print(f"photo    {len(data) // 1024} KB  ->  {r.status_code} {r.text.strip()}")


def pick_values(args):
    if len(args) == 1 and args[0] in SCENARIOS:
        return SCENARIOS[args[0]]
    if len(args) == 3:
        return tuple(float(a) for a in args)
    sys.exit("Use: sensors low|moderate|high   or   sensors <temp_c> <humidity_pct> <soil_pct>")


def loop(path):
    data, base = jpeg_bytes(path), SCENARIOS["high"]
    print(f"Simulating both devices against {SERVER}. Press Ctrl+C to stop.")
    last_sensors = 0
    while True:
        if time.time() - last_sensors >= 5:
            send_sensors(*(round(v + random.uniform(-1.5, 1.5), 1) for v in base))
            last_sensors = time.time()
        if requests.get(SERVER + "/api/cam/poll", headers=HEADERS, timeout=10).json().get("capture"):
            print("camera asked to capture")
            send_photo(data)
        time.sleep(2)


if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        if a[:1] == ["sensors"]:
            send_sensors(*pick_values(a[1:]))
        elif a[:1] == ["photo"]:
            send_photo(jpeg_bytes(a[1] if len(a) > 1 else None))
        elif a[:1] == ["loop"]:
            loop(a[1] if len(a) > 1 else None)
        else:
            print(__doc__)
    except requests.ConnectionError:
        sys.exit(f"Cannot reach {SERVER}. Is server.py running?")
    except KeyboardInterrupt:
        pass
