# Kamoer X2SR Local Proxy — Home Assistant add-on

Runs a **Kamoer X2SR** automatic water changer **entirely on your LAN** (local
MQTT / Home Assistant), with the Kamoer/Alibaba cloud and the phone app out of
the loop. This add-on is just the network proxy; see the main writeup for the
protocol, the reverse-engineering, and the Home Assistant control entities:
**https://github.com/ffirenmatana/kamoer**

> ⚠️ Interoperability work on hardware you own. It takes the pump off the vendor
> cloud (the app shows it "offline") and is reversible. No warranty.

## What it does
Once the pump's MQTT traffic is redirected here (see [Step 3](#3-redirect-the-pumps-traffic-here)), the proxy:
1. terminates the pump's TLS with a self-signed RSA cert (the ESP8266 doesn't validate it);
2. relays plaintext MQTT to your broker (the pump's own login passes through — add it to your broker);
3. injects the command `SUBSCRIBE` the pump never sends itself (Alibaba uses server-side subs);
4. answers the pump's cold-boot requests locally, so it never needs the cloud.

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
- `listen_port` — the port the proxy listens on (default `8883`; see below).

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
- Status: **v0.1 — proven proxy logic, but the add-on packaging needs a test
  build on your HA before trusting it.**
