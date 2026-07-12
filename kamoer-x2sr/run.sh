#!/usr/bin/with-contenv bashio
# Read add-on options -> env, make the self-signed RSA cert once, then run BOTH
# the proxy (device<->broker relay) and the controller (MQTT-discovery entities).
export PRODUCT_KEY="$(bashio::config 'product_key')"
export DEVICE_NAME="$(bashio::config 'device_name')"
export DEVICE_SECRET="$(bashio::config 'device_secret')"
export LAN_PREFIX="$(bashio::config 'lan_prefix')"
export BROKER_HOST="$(bashio::config 'broker_host')"
export BROKER_PORT="$(bashio::config 'broker_port')"
export LISTEN_PORT="$(bashio::config 'listen_port')"
export CERT=/data/fake.crt
export KEY=/data/fake.key

# controller config
export MQTT_HOST="$(bashio::config 'broker_host')"
export MQTT_PORT="$(bashio::config 'broker_port')"
export MQTT_USER="$(bashio::config 'broker_user')"
export MQTT_PASS="$(bashio::config 'broker_pass')"
export HEAD_GAP_S="$(bashio::config 'head_gap_s')"
export POLL_INTERVAL_S="$(bashio::config 'poll_interval_s')"
export FLOW_ML_MIN="$(bashio::config 'flow_ml_min')"
export AUTO_ENABLED="$(bashio::config 'auto_enabled')"
export AUTO_TIME="$(bashio::config 'auto_time')"
export AUTO_VOLUME_L="$(bashio::config 'auto_volume_l')"

if bashio::var.is_empty "${PRODUCT_KEY}" || bashio::var.is_empty "${DEVICE_NAME}" \
   || bashio::var.is_empty "${DEVICE_SECRET}" || bashio::var.is_empty "${LAN_PREFIX}"; then
  bashio::exit.nok "product_key / device_name / device_secret / lan_prefix must all be set (capture them once — see README)."
fi

if [ ! -f "${CERT}" ]; then
  bashio::log.info "Generating self-signed RSA cert (the pump does not validate it)…"
  openssl req -x509 -newkey rsa:2048 -keyout "${KEY}" -out "${CERT}" \
    -days 3650 -nodes -subj "/CN=iot.example.com" 2>/dev/null
fi

term() { bashio::log.info "stopping…"; kill "${PROXY_PID}" "${CTL_PID}" 2>/dev/null; exit 0; }
trap term SIGTERM SIGINT

bashio::log.info "Starting proxy on :${LISTEN_PORT} -> ${BROKER_HOST}:${BROKER_PORT}"
python3 /kamoer_proxy.py & PROXY_PID=$!

bashio::log.info "Starting controller (MQTT discovery) -> ${MQTT_HOST}:${MQTT_PORT}"
python3 /kamoer_controller.py & CTL_PID=$!

# if either dies, take the add-on down so the supervisor restarts it
wait -n "${PROXY_PID}" "${CTL_PID}"
term
