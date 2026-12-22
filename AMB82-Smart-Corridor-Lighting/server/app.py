import argparse
import csv
import io
import json
import math
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".deps"))
from paho.mqtt import client as mqtt
from model import baseline, load_model, predict

CSV_FIELDS = ["received_at", "source", "boot", "seq", "uptime_ms", "lux",
              "ambient_lux", "pir", "led_count", "sensor_ok", "mqtt_ok",
              "state", "decision", "ai_count", "ai_confidence"]

def validate(payload):
    if not isinstance(payload, dict) or payload.get("source") not in ("hardware", "simulation"):
        raise ValueError("Unknown source")
    for field in ("boot", "seq", "uptime_ms", "pir", "led_count"):
        if type(payload.get(field)) is not int:
            raise ValueError("Invalid integer field " + field)
    for field in ("lux", "ambient_lux"):
        value = payload.get(field)
        if type(value) not in (int, float) or not math.isfinite(value) or not -1 <= value <= 60000:
            raise ValueError("Invalid light reading")
    if payload["pir"] not in (0, 1) or not 0 <= payload["led_count"] <= 5:
        raise ValueError("Invalid state")
    if payload["boot"] < 0 or payload["seq"] < 0 or payload["uptime_ms"] < 0:
        raise ValueError("Negative counter")
    if type(payload.get("sensor_ok")) is not bool or type(payload.get("mqtt_ok")) is not bool:
        raise ValueError("Invalid status flag")
    if payload.get("state") not in ("WARMUP", "SETTLING", "SENSOR_ERROR", "ON", "IDLE"):
        raise ValueError("Invalid state")
    if payload.get("decision") not in ("AI", "LOCAL"):
        raise ValueError("Invalid decision source")
    return {key: payload[key] for key in CSV_FIELDS if key in payload}

class Application:
    def __init__(self, args):
        self.args = args
        self.model = load_model()
        self.lock = threading.RLock()
        self.rows = deque(maxlen=600)
        self.latest = None
        self.broker_online = False
        self.invalid_messages = 0
        self.last_device = None
        self.last_seq = -1
        self.controls = {"lux": 25.0, "pir": False, "sensor_ok": True}
        self.serial_connected = False
        self.serial_error = ""
        self.serial_received = 0
        self.serial_last_received = None
        self.serial_log = deque(maxlen=50)
        self.csv_error = ""
        suffix = "/simulation" if args.simulate else ""
        self.topic = args.topic.rstrip("/") + suffix
        self.telemetry_topic = self.topic + "/telemetry"
        self.advice_topic = self.topic + "/advice"
        self.last_advice = None
        args.data.mkdir(parents=True, exist_ok=True)
        filename = "simulation.csv" if args.simulate else "serial_hardware.csv" if args.serial_port else "hardware.csv"
        self.csv_path = args.data / filename
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id="g5-server-" + str(time.time_ns()))
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_message = self.on_message
        self.client.reconnect_delay_set(1, 10)
        self.client.connect_async(args.broker, args.mqtt_port, 30)
        self.client.loop_start()

    def on_connect(self, client, userdata, flags, code, properties):
        with self.lock:
            self.broker_online = code == 0
        if code == 0:
            client.subscribe(self.telemetry_topic)
            if self.args.simulate:
                client.subscribe(self.advice_topic)

    def on_disconnect(self, client, userdata, flags, code, properties):
        with self.lock:
            self.broker_online = False

    def on_message(self, client, userdata, message):
        try:
            if message.retain:
                return
            if message.topic == self.advice_topic and self.args.simulate:
                boot, seq, lux, count = message.payload.decode().split(",")
                with self.lock:
                    self.last_advice = (int(boot), int(seq), float(lux), int(count), time.monotonic())
                return
            if message.topic != self.telemetry_topic:
                return
            # In USB mode Serial is authoritative. Broker echoes must not double-log.
            if self.args.serial_port:
                return
            self.ingest(json.loads(message.payload), "mqtt")
        except (ValueError, KeyError, UnicodeError, TypeError):
            with self.lock:
                self.invalid_messages += 1

    def ingest(self, message, transport):
        payload = validate(message)
        expected = "simulation" if self.args.simulate else "hardware"
        if payload["source"] != expected:
            return False
        ambient = payload["ambient_lux"]
        eligible = payload["sensor_ok"] and ambient >= 0
        count, confidence = predict(self.model, ambient) if eligible else (0, 0)
        row = {**payload, "received_at": time.time(), "ai_count": count,
               "ai_confidence": round(confidence, 3)}
        with self.lock:
            if payload["boot"] == self.last_device and payload["seq"] <= self.last_seq:
                return False
            try:
                existed = self.csv_path.exists() and self.csv_path.stat().st_size > 0
                with self.csv_path.open("a", encoding="utf-8", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
                    if not existed:
                        writer.writeheader()
                    writer.writerow(row)
                self.csv_error = ""
            except OSError as error:
                self.csv_error = str(error)
            self.last_device, self.last_seq = payload["boot"], payload["seq"]
            self.latest = row
            self.rows.append(row)
        if eligible and self.broker_online:
            advice = f'{payload["boot"]},{payload["seq"]},{ambient:.2f},{count}'
            self.client.publish(self.advice_topic, advice, qos=0, retain=False)
        return True

    def read_serial(self, stop):
        import serial
        while not stop.is_set():
            device = serial.Serial()
            device.port = self.args.serial_port
            device.baudrate = self.args.baud
            device.timeout = 0.5
            device.dtr = False
            device.rts = False
            try:
                device.open()
                with self.lock:
                    self.serial_connected = True
                    self.serial_error = ""
                buffer = bytearray()
                while not stop.is_set():
                    buffer.extend(device.read(max(1, min(device.in_waiting, 4096))))
                    while b"\n" in buffer:
                        raw, _, remaining = buffer.partition(b"\n")
                        buffer = bytearray(remaining)
                        line = raw.decode("utf-8", errors="replace").strip()
                        if not line:
                            continue
                        with self.lock:
                            self.serial_log.append(line[:2000])
                            self.serial_last_received = time.time()
                        if not line.startswith("{"):
                            continue
                        try:
                            message = json.loads(line)
                            if self.ingest(message, "serial"):
                                with self.lock:
                                    self.serial_received += 1
                                # Forward the actual board values, preserving mqtt_ok.
                                if self.broker_online:
                                    self.client.publish(self.telemetry_topic, json.dumps(message),
                                                        qos=0, retain=False)
                        except (ValueError, KeyError, UnicodeError, TypeError):
                            with self.lock:
                                self.invalid_messages += 1
                    if len(buffer) > 65536:
                        buffer.clear()
                        with self.lock:
                            self.invalid_messages += 1
            except (serial.SerialException, OSError) as error:
                with self.lock:
                    self.serial_error = str(error)
            finally:
                if device.is_open:
                    device.close()
                with self.lock:
                    self.serial_connected = False
            stop.wait(2)

    def snapshot(self):
        with self.lock:
            return {"mode": "simulation" if self.args.simulate else "hardware",
                    "broker_online": self.broker_online, "topic": self.topic,
                    "model": self.model["algorithm"], "model_origin": self.model["origin"],
                    "latest": self.latest, "history": list(self.rows),
                    "invalid_messages": self.invalid_messages, "controls": dict(self.controls),
                    "transport": "serial" if self.args.serial_port else "mqtt",
                    "serial_port": self.args.serial_port, "serial_baud": self.args.baud,
                    "serial_connected": self.serial_connected,
                    "serial_error": self.serial_error, "serial_received": self.serial_received,
                    "serial_last_received": self.serial_last_received,
                    "serial_log": list(self.serial_log), "csv_error": self.csv_error}

    def simulate(self, stop):
        boot = int(time.time())
        seq, count, last_motion = 0, 0, None
        changed_at = None
        ambient, decision = -1.0, "LOCAL"
        start = time.monotonic()
        while not stop.wait(0.1):
            now = time.monotonic()
            with self.lock:
                controls = dict(self.controls)
                advice = self.last_advice
            lux, motion, sensor_ok = controls["lux"], controls["pir"], controls["sensor_ok"]
            ambient = lux if sensor_ok else -1.0
            if motion and sensor_ok:
                last_motion = now
            if not sensor_ok or last_motion is None or now - last_motion >= 10:
                count, decision, changed_at = 0, "LOCAL", None
            elif changed_at is None or now - changed_at >= 5:
                previous, decision = count, "LOCAL"
                count = baseline(ambient)
                if advice and advice[0] == boot and now - advice[4] <= 5 and abs(advice[2] - ambient) <= 3:
                    if count and 1 <= advice[3] <= 5 and abs(advice[3] - count) <= 1:
                        count, decision = advice[3], "AI"
                if count != previous:
                    changed_at = now
            if now - start < (seq + 1):
                continue
            seq += 1
            payload = {"source": "simulation", "device": "g5", "boot": boot, "seq": seq,
                       "uptime_ms": int((now-start)*1000), "lux": lux,
                       "ambient_lux": ambient, "pir": int(motion),
                       "led_count": count, "sensor_ok": sensor_ok,
                       "mqtt_ok": self.broker_online, "decision": decision,
                       "state": "SENSOR_ERROR" if not sensor_ok else "ON" if count else "IDLE"}
            self.client.publish(self.telemetry_topic, json.dumps(payload), retain=False)

def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass
        def respond(self, content, content_type="application/json", status=200):
            if isinstance(content, (dict, list)):
                content = json.dumps(content, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)
        def do_GET(self):
            if self.path == "/":
                self.respond(Path(__file__).with_name("index.html").read_bytes(), "text/html")
            elif self.path == "/api/state":
                self.respond(app.snapshot())
            elif self.path == "/api/export":
                stream = io.StringIO()
                writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
                writer.writeheader()
                with app.lock:
                    writer.writerows(app.rows)
                self.respond(stream.getvalue().encode("utf-8-sig"), "text/csv")
            else:
                self.respond({"error": "Not found"}, status=404)
        def do_POST(self):
            if self.path != "/api/sim" or not app.args.simulate:
                return self.respond({"error": "Simulation endpoint disabled"}, status=403)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size < 1000:
                    raise ValueError()
                payload = json.loads(self.rfile.read(size))
                if type(payload.get("lux")) not in (int, float) or not math.isfinite(payload["lux"]) or not 0 <= payload["lux"] <= 1000:
                    raise ValueError()
                if type(payload.get("pir")) is not bool or type(payload.get("sensor_ok")) is not bool:
                    raise ValueError()
                with app.lock:
                    app.controls = {key: payload[key] for key in ("lux", "pir", "sensor_ok")}
                self.respond({"ok": True})
            except (ValueError, TypeError):
                self.respond({"error": "Invalid controls"}, status=400)
    return Handler

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--broker", default="test.mosquitto.org")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--topic", default="aiot/g5/corridor-71d864bc")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--simulate", action="store_true")
    source.add_argument("--serial-port", help="Read real JSON telemetry from e.g. COM5")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--data", type=Path, default=Path(__file__).with_name("data"))
    args = parser.parse_args()
    app = Application(args)
    stop = threading.Event()
    if args.simulate:
        threading.Thread(target=app.simulate, args=(stop,), daemon=True).start()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(app))
    if args.serial_port:
        threading.Thread(target=app.read_serial, args=(stop,), daemon=True).start()
    print(f"Dashboard http://{args.host}:{args.port} | mode={'simulation' if args.simulate else 'hardware'}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        app.client.disconnect()
        app.client.loop_stop()

if __name__ == "__main__":
    main()

