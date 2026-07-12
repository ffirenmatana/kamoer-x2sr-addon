#!/usr/bin/env python3
# Kamoer X2SR controller — the "brains", as a pure MQTT app.
#
# Runs alongside the proxy (which handles the device<->broker link). This talks to
# the SAME broker as a normal MQTT client and:
#   * publishes Home Assistant MQTT-Discovery entities (no YAML package needed):
#       number: fill volume (L), drain volume (L)
#       button: Start change, Stop change
#       sensor: fill transferred (L), drain transferred (L), progress (%), state
#       binary_sensor: running
#   * turns a Start press into the device control frames (fill + head-gap + drain),
#     Stop into a burst stop;
#   * decodes the device's telemetry posts and republishes entity state;
#   * optionally runs a daily automatic change.
#
# Frame + telemetry formats are the ones from the reverse-engineering (see the
# `kamoer` repo). NB: the telemetry byte offsets below are the load-bearing bit —
# verify them against your unit if fill/drain progress looks wrong.
import os, ssl, json, time, struct, threading, logging
import paho.mqtt.client as mqtt

PK = os.environ["PRODUCT_KEY"]; DN = os.environ["DEVICE_NAME"]
DEV_SET  = f"/sys/{PK}/{DN}/thing/service/property/set"      # commands -> pump
DEV_POST = f"/sys/{PK}/{DN}/thing/event/property/post"       # telemetry <- pump

BROKER_HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
BROKER_PORT = int(os.environ.get("MQTT_PORT", "1883"))
BROKER_USER = os.environ.get("MQTT_USER", "")
BROKER_PASS = os.environ.get("MQTT_PASS", "")
HEAD_GAP_S  = float(os.environ.get("HEAD_GAP_S", "5"))
POLL_S      = float(os.environ.get("POLL_INTERVAL_S", "15"))
FLOW_MLMIN  = float(os.environ.get("FLOW_ML_MIN", "900"))    # per head, for ETA
AUTO_ENABLED = os.environ.get("AUTO_ENABLED", "false").lower() == "true"
AUTO_TIME    = os.environ.get("AUTO_TIME", "17:00")          # HH:MM local
AUTO_VOL_L   = float(os.environ.get("AUTO_VOLUME_L", "0"))

DISC = "homeassistant"                                       # discovery prefix
NODE = "kamoer_x2sr"                                         # entity node id
BASE = f"{NODE}"                                             # our state/cmd topics
AVAIL = f"{BASE}/availability"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("kamoer-ctl").info

DEVICE = {"identifiers": [f"kamoer_x2sr_{DN}"], "name": "Kamoer X2SR",
          "manufacturer": "Kamoer", "model": "X2SR"}

state = {"fill_l": 0.0, "drain_l": 0.0, "seq": 0, "running": False,
         "req_fill_ml": 0, "req_drain_ml": 0,
         "fill_x_ml": 0.0, "drain_x_ml": 0.0, "change": "Idle"}
lock = threading.Lock()

def f32(h):
    try: return struct.unpack(">f", bytes.fromhex(h))[0]
    except Exception: return None

def next_seq():
    with lock:
        state["seq"] = (state["seq"] + 1) % 256
        return state["seq"]

def publish_frame(cli, hexbody):
    seq = next_seq()
    payload = json.dumps({"method": "thing.service.property.set",
                          "id": str(int(time.time())),
                          "params": {"PumpSerialNumber": f"{seq:02x}{hexbody}"},
                          "version": "1.0.0"})
    cli.publish(DEV_SET, payload, qos=0)

def vol_hex(ml):
    return struct.pack(">f", float(ml)).hex()

def head_start(cli, ch, ml):          # ch '01'=fill '00'=drain
    publish_frame(cli, f"0200070008000e{ch}0100{vol_hex(ml)}")

def head_stop(cli, ch):
    publish_frame(cli, f"0200070008000e{ch}000042c80000")

def poll(cli):
    publish_frame(cli, "00000000080005")

def burst_stop(cli):
    for _ in range(4):
        head_stop(cli, "00"); head_stop(cli, "01"); time.sleep(1)

# ---------- discovery ----------
def cfg(cli, comp, oid, extra):
    d = {"name": extra.pop("name"), "unique_id": f"{NODE}_{oid}",
         "availability_topic": AVAIL, "device": DEVICE}
    d.update(extra)
    cli.publish(f"{DISC}/{comp}/{NODE}/{oid}/config", json.dumps(d), retain=True)

def publish_discovery(cli):
    cfg(cli, "number", "fill", {"name": "Kamoer Fill volume",
        "command_topic": f"{BASE}/fill/set", "state_topic": f"{BASE}/fill",
        "min": 0, "max": 300, "step": 0.1, "unit_of_measurement": "L",
        "icon": "mdi:water-plus", "mode": "box"})
    cfg(cli, "number", "drain", {"name": "Kamoer Drain volume",
        "command_topic": f"{BASE}/drain/set", "state_topic": f"{BASE}/drain",
        "min": 0, "max": 300, "step": 0.1, "unit_of_measurement": "L",
        "icon": "mdi:water-minus", "mode": "box"})
    cfg(cli, "button", "start", {"name": "Kamoer Start change",
        "command_topic": f"{BASE}/start", "icon": "mdi:play"})
    cfg(cli, "button", "stop", {"name": "Kamoer Stop change",
        "command_topic": f"{BASE}/stop", "icon": "mdi:stop"})
    cfg(cli, "binary_sensor", "running", {"name": "Kamoer Running",
        "state_topic": f"{BASE}/running", "payload_on": "ON", "payload_off": "OFF",
        "device_class": "running"})
    cfg(cli, "sensor", "state", {"name": "Kamoer Change state",
        "state_topic": f"{BASE}/state", "icon": "mdi:state-machine"})
    cfg(cli, "sensor", "fill_x", {"name": "Kamoer Fill transferred",
        "state_topic": f"{BASE}/fill_x", "unit_of_measurement": "L", "icon": "mdi:water-plus"})
    cfg(cli, "sensor", "drain_x", {"name": "Kamoer Drain transferred",
        "state_topic": f"{BASE}/drain_x", "unit_of_measurement": "L", "icon": "mdi:water-minus"})
    cfg(cli, "sensor", "progress", {"name": "Kamoer Progress",
        "state_topic": f"{BASE}/progress", "unit_of_measurement": "%", "icon": "mdi:progress-clock"})
    cli.publish(AVAIL, "online", retain=True)
    push_state(cli)

def push_state(cli):
    cli.publish(f"{BASE}/fill", f"{state['fill_l']:.1f}", retain=True)
    cli.publish(f"{BASE}/drain", f"{state['drain_l']:.1f}", retain=True)
    cli.publish(f"{BASE}/running", "ON" if state["running"] else "OFF", retain=True)
    cli.publish(f"{BASE}/state", state["change"], retain=True)
    cli.publish(f"{BASE}/fill_x", f"{state['fill_x_ml']/1000:.2f}", retain=True)
    cli.publish(f"{BASE}/drain_x", f"{state['drain_x_ml']/1000:.2f}", retain=True)
    tot = state["req_fill_ml"] + state["req_drain_ml"]
    done = state["fill_x_ml"] + state["drain_x_ml"]
    cli.publish(f"{BASE}/progress", str(int(100 * done / tot)) if tot > 0 else "0", retain=True)

# ---------- change control ----------
def start_change(cli):
    with lock:
        if state["running"]:
            return
        fml = int(state["fill_l"] * 1000); dml = int(state["drain_l"] * 1000)
        if max(fml, dml) <= 0:
            log("start ignored: both volumes 0"); return
        state.update(running=True, req_fill_ml=fml, req_drain_ml=dml,
                     fill_x_ml=0.0, drain_x_ml=0.0, change="Running")
    log(f"START fill={fml}mL drain={dml}mL")
    if fml > 0: head_start(cli, "01", fml)
    if fml > 0 and dml > 0: time.sleep(HEAD_GAP_S)
    if dml > 0: head_start(cli, "00", dml)
    time.sleep(3); poll(cli)
    push_state(cli)

def stop_change(cli, reason="manual"):
    log(f"STOP ({reason})"); burst_stop(cli)
    with lock:
        state.update(running=False, change="Idle")
    push_state(cli)

def on_telemetry(cli, raw):
    if "00580005" not in raw or len(raw) < 70:
        return
    runflag = int(raw[50:52], 16)
    if runflag > 0:                                    # running blob has live counters
        dt, dr = f32(raw[32:40]), f32(raw[40:48])      # drain head: target/remaining
        ft, fr = f32(raw[54:62]), f32(raw[62:70])      # fill head:  target/remaining
        with lock:
            if ft is not None and fr is not None: state["fill_x_ml"] = max(0.0, ft - fr)
            if dt is not None and dr is not None: state["drain_x_ml"] = max(0.0, dt - dr)
        push_state(cli)
    else:
        # run-flag cleared while we think a change is running -> device auto-stopped
        with lock: was = state["running"]
        if was and (state["fill_x_ml"] >= state["req_fill_ml"] - 150 or
                    state["drain_x_ml"] >= state["req_drain_ml"] - 150):
            log("device auto-stopped at target")
            with lock: state.update(running=False, change="Idle")
            push_state(cli)

# ---------- mqtt plumbing ----------
def on_connect(cli, u, f, rc, props=None):
    log(f"broker connected rc={rc}")
    cli.subscribe([(f"{BASE}/fill/set", 0), (f"{BASE}/drain/set", 0),
                   (f"{BASE}/start", 0), (f"{BASE}/stop", 0), (DEV_POST, 0)])
    publish_discovery(cli)

def on_message(cli, u, msg):
    t = msg.topic; p = msg.payload.decode("utf-8", "replace")
    try:
        if t == f"{BASE}/fill/set":
            state["fill_l"] = float(p); cli.publish(f"{BASE}/fill", f"{state['fill_l']:.1f}", retain=True)
        elif t == f"{BASE}/drain/set":
            state["drain_l"] = float(p); cli.publish(f"{BASE}/drain", f"{state['drain_l']:.1f}", retain=True)
        elif t == f"{BASE}/start":
            start_change(cli)
        elif t == f"{BASE}/stop":
            stop_change(cli)
        elif t == DEV_POST:
            raw = (json.loads(p).get("params", {}) or {}).get("PumpSerialNumber", "")
            if raw: on_telemetry(cli, raw)
    except Exception as e:
        log(f"msg err on {t}: {e}")

def poll_loop(cli):
    while True:
        time.sleep(POLL_S)
        if state["running"]:
            try: poll(cli)
            except Exception: pass

def auto_loop(cli):
    fired = None
    while True:
        time.sleep(20)
        now = time.strftime("%H:%M")
        if AUTO_ENABLED and AUTO_VOL_L > 0 and now == AUTO_TIME and fired != now and not state["running"]:
            fired = now
            log(f"AUTO change {AUTO_VOL_L}L")
            state["fill_l"] = state["drain_l"] = AUTO_VOL_L
            cli.publish(f"{BASE}/fill", f"{AUTO_VOL_L:.1f}", retain=True)
            cli.publish(f"{BASE}/drain", f"{AUTO_VOL_L:.1f}", retain=True)
            start_change(cli)
        if now != AUTO_TIME:
            fired = None

def main():
    cli = mqtt.Client(client_id="kamoer_x2sr_ctl")
    if BROKER_USER:
        cli.username_pw_set(BROKER_USER, BROKER_PASS)
    cli.will_set(AVAIL, "offline", retain=True)
    cli.on_connect = on_connect
    cli.on_message = on_message
    cli.connect(BROKER_HOST, BROKER_PORT, 60)
    threading.Thread(target=poll_loop, args=(cli,), daemon=True).start()
    threading.Thread(target=auto_loop, args=(cli,), daemon=True).start()
    cli.loop_forever()

if __name__ == "__main__":
    main()
