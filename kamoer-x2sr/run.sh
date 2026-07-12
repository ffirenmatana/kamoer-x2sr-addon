#!/usr/bin/with-contenv bashio
# Read add-on options -> env, make the self-signed RSA cert once, run the proxy.
export PRODUCT_KEY="$(bashio::config 'product_key')"
export DEVICE_NAME="$(bashio::config 'device_name')"
export DEVICE_SECRET="$(bashio::config 'device_secret')"
export LAN_PREFIX="$(bashio::config 'lan_prefix')"
export BROKER_HOST="$(bashio::config 'broker_host')"
export BROKER_PORT="$(bashio::config 'broker_port')"
export LISTEN_PORT="$(bashio::config 'listen_port')"
export CERT=/data/fake.crt
export KEY=/data/fake.key

if bashio::var.is_empty "${PRODUCT_KEY}" || bashio::var.is_empty "${DEVICE_NAME}" \
   || bashio::var.is_empty "${DEVICE_SECRET}" || bashio::var.is_empty "${LAN_PREFIX}"; then
  bashio::exit.nok "product_key / device_name / device_secret / lan_prefix must all be set (capture them once — see README)."
fi

if [ ! -f "${CERT}" ]; then
  bashio::log.info "Generating self-signed RSA cert (the pump does not validate it)…"
  openssl req -x509 -newkey rsa:2048 -keyout "${KEY}" -out "${CERT}" \
    -days 3650 -nodes -subj "/CN=iot.example.com" 2>/dev/null
fi

bashio::log.info "Starting Kamoer X2SR proxy on :${LISTEN_PORT} -> ${BROKER_HOST}:${BROKER_PORT}"
exec python3 /kamoer_proxy.py
