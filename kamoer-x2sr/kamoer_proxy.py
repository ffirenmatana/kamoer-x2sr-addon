#!/usr/bin/env python3
# Kamoer X2SR local-control proxy — Home Assistant add-on build.
#
# The device (Alibaba Link Kit, ESP8266) speaks MQTT-over-TLS. Once its traffic
# is redirected here (DNS rewrite of its broker hostname, or a router DNAT), this
# proxy:
#   1. terminates the device's TLS with a self-signed RSA cert (the device does
#      NOT validate the cert), using a legacy cipher the ESP8266 offers;
#   2. relays plaintext MQTT to your real broker (the device's own CONNECT — a
#      fixed-timestamp HMAC login — passes straight through, so add that login to
#      your broker);
#   3. injects a SUBSCRIBE for .../thing/service/# after CONNACK (the device never
#      subscribes to its own command topic — Alibaba uses server-side subs — so a
#      plain broker won't route commands to it) and swallows only our SUBACK;
#   4. answers the device's cold-boot requests locally (lan.prefix.get, NTP,
#      deviceinfo.update, awss.enrollee.match, event/property/post) so it never
#      needs the vendor cloud.
#
# Config comes from env vars (set by run.sh from the add-on options):
#   PRODUCT_KEY, DEVICE_NAME, DEVICE_SECRET, LAN_PREFIX,
#   BROKER_HOST, BROKER_PORT, LISTEN_PORT, CERT, KEY
import asyncio, ssl, struct, json, time, os, logging

PK   = os.environ["PRODUCT_KEY"]
DN   = os.environ["DEVICE_NAME"]
BASE = f"/sys/{PK}/{DN}"
BROKER = (os.environ.get("BROKER_HOST", "127.0.0.1"), int(os.environ.get("BROKER_PORT", "1883")))
LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "1883"))
CERT = os.environ.get("CERT", "/data/fake.crt")
KEY  = os.environ.get("KEY",  "/data/fake.key")
CMD_SUB = f"{BASE}/thing/service/#"
OUR_PID = 0xF001
LAN_PREFIX_DATA = {"deviceSecret": os.environ["DEVICE_SECRET"], "prefix": os.environ["LAN_PREFIX"],
                   "productKey": PK, "deviceName": DN}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("kamoer").info

def enc_len(n):
    out = bytearray()
    while True:
        d = n % 128; n //= 128
        out.append(d | (0x80 if n else 0))
        if not n: return bytes(out)

def mk_subscribe(topic, pid):
    tb = topic.encode()
    p = struct.pack("!H", pid) + struct.pack("!H", len(tb)) + tb + b"\x00"
    return bytes([0x82]) + enc_len(len(p)) + p

def mk_publish(topic, payload):
    tb, pb = topic.encode(), payload.encode()
    v = struct.pack("!H", len(tb)) + tb + pb
    return bytes([0x30]) + enc_len(len(v)) + v

def iter_packets(buf):
    i, n, out = 0, len(buf), []
    while i < n:
        b0, mult, val, j = buf[i], 1, 0, i + 1
        while True:
            if j >= n: return out, buf[i:]
            d = buf[j]; val += (d & 0x7f) * mult; j += 1
            if not d & 0x80: break
            mult *= 128
        end = j + val
        if end > n: return out, buf[i:]
        out.append((b0, buf[j:end])); i = end
    return out, b""

def echo_id(p):
    try: return json.loads(p).get("id", "0")
    except Exception: return "0"

def boot_reply(topic, payload):
    ok = lambda m: json.dumps({"code": 200, "data": {}, "id": echo_id(payload),
                               "message": "success", "method": m, "version": "1.0"})
    if topic.endswith("/thing/lan/prefix/get"):
        return mk_publish(f"{BASE}/thing/lan/prefix/get_reply", json.dumps(
            {"code": 200, "data": LAN_PREFIX_DATA, "id": echo_id(payload),
             "message": "success", "method": "thing.lan.prefix.get", "version": "1.0"}))
    if topic.endswith("/thing/deviceinfo/update"):
        return mk_publish(f"{BASE}/thing/deviceinfo/update_reply", ok("thing.deviceinfo.update"))
    if topic.endswith("/thing/awss/enrollee/match"):
        return mk_publish(f"{BASE}/thing/awss/enrollee/match_reply", ok("thing.awss.enrollee.match"))
    if topic.endswith("/thing/event/property/post"):
        return mk_publish(f"{BASE}/thing/event/property/post_reply", ok("thing.event.property.post"))
    if topic.startswith("/ext/ntp/") and topic.endswith("/request"):
        try: dst = json.loads(payload).get("deviceSendTime", "0")
        except Exception: dst = "0"
        now = str(int(time.time() * 1000))
        return mk_publish(f"/ext/ntp/{PK}/{DN}/response",
                          json.dumps({"deviceSendTime": dst, "serverSendTime": now, "serverRecvTime": now}))
    return None

async def handle(dev_r, dev_w):
    peer = dev_w.get_extra_info("peername")
    try:
        mo_r, mo_w = await asyncio.open_connection(*BROKER)
    except Exception as e:
        log(f"broker connect failed: {e}"); dev_w.close(); return
    log(f"device connected {peer}")
    lock = asyncio.Lock(); st = {"subbed": False}

    async def dwrite(b):
        async with lock:
            dev_w.write(b); await dev_w.drain()

    async def dev_to_broker():
        buf = b""
        try:
            while (data := await dev_r.read(4096)):
                mo_w.write(data); await mo_w.drain()
                buf += data; pkts, buf = iter_packets(buf)
                for b0, body in pkts:
                    if b0 >> 4 == 3:                       # PUBLISH from device
                        tlen = (body[0] << 8) | body[1]
                        topic = body[2:2 + tlen].decode("utf-8", "replace")
                        payload = body[2 + tlen:].decode("utf-8", "replace")
                        rep = boot_reply(topic, payload)
                        if rep: await dwrite(rep)
        except Exception:
            pass
        finally:
            try: mo_w.close()
            except Exception: pass

    async def broker_to_dev():
        buf = b""
        try:
            while (data := await mo_r.read(4096)):
                buf += data; pkts, buf = iter_packets(buf); out = bytearray()
                for b0, body in pkts:
                    if b0 >> 4 == 9:                       # SUBACK
                        if ((body[0] << 8) | body[1]) == OUR_PID:
                            continue                       # swallow ours only
                    out += bytes([b0]) + enc_len(len(body)) + body
                    if b0 >> 4 == 2 and not st["subbed"]:  # CONNACK -> inject cmd SUBSCRIBE
                        st["subbed"] = True
                        mo_w.write(mk_subscribe(CMD_SUB, OUR_PID)); await mo_w.drain()
                        log(f"injected SUBSCRIBE -> {CMD_SUB}")
                if out: await dwrite(bytes(out))
        except Exception:
            pass
        finally:
            try: dev_w.close()
            except Exception: pass

    await asyncio.gather(dev_to_broker(), broker_to_dev())
    log(f"device disconnected {peer}")

async def main():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT, KEY)
    try: ctx.minimum_version = ssl.TLSVersion.TLSv1
    except Exception: pass
    try: ctx.set_ciphers("ALL:@SECLEVEL=0")
    except Exception: pass
    srv = await asyncio.start_server(handle, "0.0.0.0", LISTEN_PORT, ssl=ctx)
    log(f"Kamoer X2SR proxy listening on :{LISTEN_PORT} -> broker {BROKER[0]}:{BROKER[1]}")
    async with srv:
        await srv.serve_forever()

asyncio.run(main())
