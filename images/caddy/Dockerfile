FROM caddy:2.11.9-alpine
COPY --chmod=0644 Caddyfile /etc/caddy/Caddyfile
COPY --chmod=0755 start.sh /opt/techo/start.sh
CMD ["/opt/techo/start.sh"]
