# Kamoer X2SR Local Proxy — Home Assistant add-on

Runs a **Kamoer X2SR** automatic water changer **entirely on your LAN** (local
MQTT / Home Assistant), with the Kamoer/Alibaba cloud and the phone app out of
the loop. The add-on includes **both** the network proxy **and** the control
entities (published via MQTT Discovery) — **no separate YAML package needed**.
Protocol/teardown reference: **https://github.com/ffirenmatana/kamoer**

> ⚠️ Interoperability work on hardware you own. It takes the pump off the vendor
> cloud (the app shows it "offline") and is reversible. No warranty.

## What it does
Once the pump's MQTT traffic is redirected here (see [Step 3](#3-redirect-the-pumps-traffic-here)), the proxy:
1. terminates the pump's TLS with a self-signed RSA cert (the ESP8266 doesn't validate it);
2. relays plaintext MQTT to your broker (the pump's own login passes through — add it to your broker);
3. injects the command `SUBSCRIBE` the pump never sends itself (Alibaba uses server-side subs);
4. answers the pump's cold-boot requests locally, so it never needs the cloud.

A second part (the **controller**) talks to the same broker and publishes the
control entities + decodes telemetry — see below.

## Control entities (auto-created via MQTT Discovery)
Once running (and with the [HA Mosquitto integration](https://www.home-assistant.io/integrations/mqtt/) set up), a **Kamoer X2SR** device appears with:

| Entity | What it does |
|---|---|
| `number` Fill volume / Drain volume (L) | set the next change (0 skips a head → fill-only / drain-only allowed) |
| `button` Start change / Stop change | start the fill+drain; burst-stop |
| `binary_sensor` Running | pump active |
| `sensor` Change state | Idle / Running |
| `sensor` Fill transferred / Drain transferred (L), Progress (%) | live progress, decoded from device telemetry |

The pump **auto-stops at the commanded volume** (device-side); the controller
detects that and flips back to Idle. An optional **daily automatic change** is
built in (`auto_enabled` / `auto_time` / `auto_volume_l`).

> **Safety is yours to wire** — it depends on *your* sump level sensor, which a
> generic add-on can't know. Add a HA automation that stops a change if your sump
> drops too far, e.g.:
> ```yaml
> - alias: Kamoer — stop if sump drops
>   trigger:
>     - platform: numeric_state
>       entity_id: sensor.your_sump_level   # <-- your sensor
>       below: 20
>       for: "00:02:00"                      # debounce noise
>   condition:
>     - condition: state
>       entity_id: binary_sensor.kamoer_running
>       state: "on"
>   action:
>     - action: button.press
>       target: { entity_id: button.kamoer_stop_change }
> ```

## 1. Capture your device values (one-time)
Every unit has its own identifiers. Capture them once with a transparent MITM
(see the main repo's `X2SR-REVERSE-ENGINEERING.md`, §4/§6). You need:

| Option | What it is |
|---|---|
| `product_key` | Alibaba ProductKey (same for all X2SRs of a model) |
| `device_name` | Alibaba DeviceName (unique per unit) |
| `device_secret` | from the `thing/lan/prefix/get_reply` |
| `lan_prefix` | ditto |

You'll also need the pump's MQTT login (`<DeviceName>&<ProductKey>` + its static
password) — **add that login to your broker** (HA Mosquitto add-on → `logins`).

## 2. Install & configure
Add this repo (Settings → Add-ons → ⋮ → Repositories →
`https://github.com/ffirenmatana/kamoer-x2sr-addon`), install **Kamoer X2SR Local
Proxy**, and set the four captured values plus:
- `broker_host` / `broker_port` — your MQTT broker (default `127.0.0.1:1883`, the HA Mosquitto add-on).
- `broker_user` / `broker_pass` — an MQTT login for the **controller** (discovery + commands). Use a HA/Mosquitto user.
- `listen_port` — the port the **proxy** listens on (default `8883`; see below).
- Change behaviour (all optional, sensible defaults): `head_gap_s`, `poll_interval_s`, `flow_ml_min`, and the built-in daily change `auto_enabled` / `auto_time` / `auto_volume_l`.

## 3. Redirect the pump's traffic here
The pump resolves its broker by DNS every boot (confirmed: it queries
`public.iot-as-mqtt.<region>.aliyuncs.com` and connects to whatever the answer
is — no hardcoded fallback). Two ways to send it here:

**A) DNS rewrite (most portable — no router shell).** In the DNS server your
network hands out (Pi-hole / AdGuard / router), rewrite
`public.iot-as-mqtt.<region>.aliyuncs.com` → the proxy's IP, and set
`listen_port: 1883` (the port the pump dials).
⚠️ **Port clash:** the pump connects on **1883**, which your MQTT broker probably
already uses on the same host. With `host_network`, the add-on can't share it —
so for the DNS method the proxy needs its **own LAN IP** (or a host where 1883 is
free). If that's awkward, use method B.

**B) Router DNAT (what the reference build uses).** Leave `listen_port: 8883` and
add one rule on your router redirecting the pump's `:1883` to the proxy's
`:8883` — no clash with your broker, and no dependency on DNS:
```
iptables -t nat -I PREROUTING -s <pump-ip> -p tcp --dport 1883 \
  -j DNAT --to-destination <proxy-ip>:8883
```

## Notes
- `host_network: true` lets the add-on bind the host's LAN IP on `listen_port`.
- The self-signed cert is generated once into `/data` on first start.
- If the pump can't reach the proxy (proxy down + DNS pointing here), it's offline
  — same as if the cloud were unreachable. Keep the add-on on `boot: auto`.
- Status: **v0.2 — the proxy + control logic are proven (ran the reference pump
  for days), but this add-on *packaging* (bashio, MQTT-discovery, telemetry byte
  offsets) still needs a real test-install on your HA before you trust it. The
  telemetry offsets in `kamoer_controller.py` are the most likely thing to need a
  tweak on a different firmware — verify fill/drain progress against a known dose.**
