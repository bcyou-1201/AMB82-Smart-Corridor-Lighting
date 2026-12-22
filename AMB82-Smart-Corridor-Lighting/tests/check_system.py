"""Software and cloud integration checks. No physical measurement is fabricated."""
import json
import math
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".deps"), str(ROOT / "server")]
from model import baseline, load_model, predict
from app import validate
from paho.mqtt import client as mqtt

(ROOT / "evidence").mkdir(exist_ok=True)
results = []
def record(name, condition, detail=""):
    results.append({"name": name, "passed": bool(condition), "detail": detail})
    print(name, "PASS" if condition else "FAIL", detail, flush=True)

def request(path, data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request("http://127.0.0.1:8876" + path, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3) as response:
        return json.load(response)

model = load_model()
checks = [(0,5),(5,5),(9.9,5),(10,4),(19.9,4),(20,3),(29.9,3),
          (30,2),(39.9,2),(40,1),(49.9,1),(50,0),(80,0),(1000,0)]
record("rule_boundaries", all(baseline(x) == y for x,y in checks), str(len(checks)) + " cases")
record("trained_model_representative_levels",
       all(predict(model,x)[0] == y for x,y in [(5,5),(15,4),(25,3),(35,2),(45,1),(70,0)]))
for bad in [-1, float("nan"), float("inf")]:
    try:
        predict(model, bad)
        ok = False
    except ValueError:
        ok = True
    record("model_rejects_" + str(bad), ok)
for payload in [{}, {"source":"hardware","boot":0,"seq":True}, {"source":"bad"}]:
    try:
        validate(payload)
        ok = False
    except ValueError:
        ok = True
    record("rejects_invalid_payload", ok)

process = subprocess.Popen(
    [sys.executable, str(ROOT / "server/app.py"), "--simulate", "--port", "8876",
     "--topic", "aiot/g5/software-check-" + str(time.time_ns()),
     "--data", str(ROOT / "evidence/integration")],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    snapshot = None
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(process.stdout.read())
        try:
            snapshot = request("/api/state")
            if snapshot["latest"] and snapshot["broker_online"]:
                break
        except (OSError, ValueError):
            pass
        time.sleep(1)
    record("public_cloud_mqtt_roundtrip",
           bool(snapshot and snapshot["latest"] and snapshot["broker_online"]),
           "test.mosquitto.org; synthetic source via isolated simulation topic")
    if not snapshot or not snapshot["latest"]:
        raise RuntimeError("Cloud telemetry not received within 40 seconds")

    request("/api/sim", {"lux":5, "pir":False, "sensor_ok":True})
    time.sleep(3)
    request("/api/sim", {"lux":5, "pir":True, "sensor_ok":True})
    time.sleep(2)
    snapshot = request("/api/state")
    record("cloud_ai_feedback_applied", snapshot["latest"]["led_count"] == 5 and
           snapshot["latest"]["decision"] == "AI", json.dumps(snapshot["latest"]))
    for lux, expected in [(25, 3), (45, 1), (70, 0), (5, 5)]:
        request("/api/sim", {"lux":lux, "pir":True, "sensor_ok":True})
        time.sleep(7)
        current = request("/api/state")["latest"]
        record("held_level_" + str(lux), current["led_count"] == expected and
               current["ambient_lux"] == lux, json.dumps(current))
    request("/api/sim", {"lux":5, "pir":False, "sensor_ok":True})
    time.sleep(11.5)
    record("simulation_hold_timeout", request("/api/state")["latest"]["led_count"] == 0)
    request("/api/sim", {"lux":70,"pir":True,"sensor_ok":True})
    time.sleep(2)
    record("simulation_bright_keeps_off", request("/api/state")["latest"]["led_count"] == 0)
    request("/api/sim", {"lux":25,"pir":True,"sensor_ok":False})
    time.sleep(2)
    snapshot = request("/api/state")
    record("simulation_sensor_failure", snapshot["latest"]["state"] == "SENSOR_ERROR" and
           snapshot["latest"]["led_count"] == 0)
    with urllib.request.urlopen("http://127.0.0.1:8876/api/export") as response:
        exported = response.read().decode("utf-8-sig")
    record("csv_export", "received_at,source,boot" in exported and "simulation" in exported)

    Path(ROOT / "evidence/dashboard_state.json").write_text(
        json.dumps(snapshot,ensure_ascii=False,indent=2),encoding="utf-8")
finally:
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
    report = {"scope": "software + public MQTT + synthetic simulator",
              "hardware_tested": False, "results": results}
    (ROOT / "evidence/software_checks.json").write_text(
        json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
if not all(item["passed"] for item in results):
    raise SystemExit(1)

