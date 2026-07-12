# Fully local Home Assistant control of the Kamoer X2SR — no cloud, no app (with a HA add-on)

**TL;DR:** I've reverse-engineered the Kamoer X2SR auto water changer and now drive
it **entirely from local Home Assistant / Mosquitto** — start/stop the fill and
drain heads with a chosen volume, see live progress, and it auto-stops at target —
with the Kamoer cloud and phone app completely out of the loop. It's packaged as a
Home Assistant **add-on** plus a full writeup so you can replicate it on your own
unit. One catch: it needs a **one-time traffic redirect** on your router (a DNAT
rule) or your DNS. Details below.

**Repos:**
- Reverse-engineering + reference code + HA package: https://github.com/ffirenmatana/kamoer
- The Home Assistant add-on (the proxy): https://github.com/ffirenmatana/kamoer-x2sr-addon

---

## What it actually does
- Runs the X2SR on your LAN only — no Alibaba/Kamoer cloud, no internet dependency.
- Start **fill** and/or **drain** with a set volume (balanced water change, or
  fill-only / drain-only top-ups).
- Live telemetry into HA: volume transferred, % progress, ETA.
- **The pump auto-stops at the commanded volume** — a metered change is
  self-terminating, so you can automate it (I run a daily change on a schedule).
- Measured ~**900 mL/min per head** on my unit.

## How it works (the short version)
The X2SR is an **ESP8266** running **Alibaba Cloud IoT (Link Kit)**, talking
**MQTT-over-TLS**. Two things make local control possible: it **doesn't validate
the server TLS certificate**, and its entire control protocol is tunnelled through
a single text property (`PumpSerialNumber`, a hex frame). A small proxy terminates
its TLS with a self-signed cert, answers the handful of cloud requests it makes at
boot (so it never needs the cloud), injects the MQTT `SUBSCRIBE` it relies on
Alibaba's servers to do for it, and relays everything to your own broker. Full
teardown (protocol, calibration, safety) is in the repo.

## Steps to replicate
1. **Capture your device's values once** (ProductKey, DeviceName, a device secret,
   a LAN prefix, and its MQTT login) via a transparent capture — walked through in
   the repo's `X2SR-REVERSE-ENGINEERING.md`.
2. **Add the pump's MQTT login to your broker** (HA Mosquitto add-on → `logins`).
3. **Install the add-on**, plug in your captured values.
4. **Redirect the pump's traffic to the proxy** — the one manual bit (see below).
5. **Add the HA control entities** (a YAML package in the repo: volume inputs,
   start/stop, decoded telemetry sensors, safety automations, a dashboard card).

## ⚠️ The one requirement: a traffic redirect
The pump has its broker baked in, so *something in its network path* has to send
its traffic to the proxy instead of the cloud. HA can't do this on its own. There
are two ways — pick **one**, you don't need both.

**Option A — router DNAT (what I use; most robust).** One rule on your router
redirects the pump's `:1883` to the proxy's `:8883`:
```
iptables -t nat -I PREROUTING -s <pump-ip> -p tcp --dport 1883 \
  -j DNAT --to-destination <proxy-ip>:8883
```
Because it redirects to a *different* port, it never clashes with your existing
Mosquitto broker, and it doesn't depend on the pump's DNS behaviour. On UniFi/
pfSense/OPNsense this is a port-forward/NAT rule in the UI.

**Option B — AdGuard Home in HA + DHCP (no router shell).** If you'd rather not
touch iptables: install the **AdGuard Home add-on** in Home Assistant, point your
**router's DHCP to hand out AdGuard's IP as the DNS server** (so your gear resolves
through it), and add a single **DNS Rewrite**:
`public.iot-as-mqtt.<region>.aliyuncs.com → <proxy-ip>`. On its next boot the pump
resolves its broker straight to the proxy — I verified by packet capture that it
does a fresh DNS lookup every boot and honours the answer (no hardcoded fallback),
so this genuinely works. If you already run AdGuard/Pi-hole as your network DNS,
you're most of the way there — it's just the one rewrite. **One gotcha:** the pump
dials port **1883**, which your Mosquitto broker usually already occupies on the HA
host, and two services can't share it — so with the DNS route the proxy needs its
**own LAN IP** (a small separate box, or an add-on with a dedicated IP). That's the
reason I default to Option A on a single-box setup: DNAT redirects to `:8883` and
sidesteps the clash. Either way it's a **one-time setup step**.

## Limitations / honest caveats
- **The app will show the pump "offline"** once redirected — expected; it's off the
  cloud. Fully reversible (drop the redirect and it's back).
- **You must be able to redirect its traffic** — a router that does DNAT, or DNS
  you control. No way around this; the endpoint is in the firmware.
- **The two pump heads aren't volume-matched** (mine drains a touch more than it
  fills), so a "balanced" change drifts the sump slightly over large volumes — I
  add a level-based safety and per-head calibration is on my list.
- **Stopping mid-run isn't 100% reliable over MQTT** — the safe stop is the
  device's own auto-stop at target; treat a hard cut (mains power) as a last
  resort, since it forces a cold boot.
- **This is one person's teardown of one unit** — firmware revisions may differ.
- **The add-on is v0.1** — the proxy has run my pump reliably for days, but the
  add-on *packaging* still wants a test-install before you trust it. Feedback
  welcome.

## Expected outcome
A reef-controller-independent, cloud-free water changer you can automate: metered
fill/drain from HA (scheduled or on-demand), live progress, auto-stop at target,
and everything staying up even if your internet doesn't. For ~£30 of pump that's a
genuinely useful bit of automation.

Happy to help anyone who wants to try it — post here or open an issue on the repos.

⚠️ *Interoperability work on your own hardware. It takes the pump off the vendor
cloud and is reversible. Be careful actuating a pump that moves saltwater into your
system, and test with tiny volumes first.*
