# Kamoer X2SR — Home Assistant Add-on

A Home Assistant add-on repository containing the **local-control proxy** for the
**Kamoer X2SR** automatic water changer — run the pump entirely on your LAN
(local MQTT / Home Assistant), no vendor cloud, no phone app.

This is the companion to the reverse-engineering writeup and reference code:
**https://github.com/ffirenmatana/kamoer**

## Install
Home Assistant → **Settings → Add-ons → ⋮ → Repositories** → add:
```
https://github.com/ffirenmatana/kamoer-x2sr-addon
```
then install **Kamoer X2SR Local Proxy** and follow its
[README](kamoer-x2sr/README.md) (capture your device values, set the options,
redirect the pump's traffic).

## What's here
- [`kamoer-x2sr/`](kamoer-x2sr/) — the add-on (Dockerfile, config, the parameterised proxy).

> ⚠️ v0.1 — the proxy logic is proven in daily use, but the add-on packaging
> needs a test build on your Home Assistant before trusting it. Interoperability
> work on hardware you own; reversible; no warranty.
