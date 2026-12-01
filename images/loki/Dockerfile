FROM grafana/loki:3.7.11
COPY --chmod=0644 loki.yaml /etc/loki/local-config.yaml
COPY --chown=10001:10001 data/ /loki/
