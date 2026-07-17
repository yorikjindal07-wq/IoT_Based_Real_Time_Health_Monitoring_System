"""Send safe synthetic readings to a local VitalWatch server."""
import json
import random
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen

URL = "http://127.0.0.1:8000/api/v1/readings"
while True:
    payload = {"device_id": "demo-watch-01", "timestamp": datetime.now(timezone.utc).isoformat(),
               "heart_rate": round(random.gauss(74, 4), 1), "spo2": round(random.gauss(98, .6), 1),
               "temperature_c": round(random.gauss(36.7, .15), 1), "ecg": round(random.uniform(450, 700)),
               "battery_pct": 82, "fall_detected": False}
    request = Request(URL, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request) as response:
        print(response.read().decode())
    time.sleep(1)
