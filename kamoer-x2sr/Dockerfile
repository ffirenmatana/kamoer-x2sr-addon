ARG BUILD_FROM
FROM ${BUILD_FROM}

RUN apk add --no-cache python3 openssl

COPY kamoer_proxy.py /kamoer_proxy.py
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
