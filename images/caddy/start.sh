#!/bin/sh
set -eu

authority="/data/caddy/pki/authorities/local/root.crt"
published="/public/root.crt"

rm -f "$published"

(
  while [ ! -s "$authority" ]; do
    sleep 1
  done
  cp "$authority" "$published.tmp"
  chmod 0644 "$published.tmp"
  mv "$published.tmp" "$published"
) &

exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile
