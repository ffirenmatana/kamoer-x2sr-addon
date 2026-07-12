ARG BUILD_FROM
FROM ${BUILD_FROM}

RUN apk add --no-cache python3 openssl py3-paho-mqtt

COPY kamoer_proxy.py /kamoer_proxy.py
COPY kamoer_controller.py /kamoer_controller.py
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
