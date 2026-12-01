#!/bin/sh
set -eu

rm -f /tmp/techo-bootstrap.ready
(/opt/techo/bootstrap.sh && touch /tmp/techo-bootstrap.ready) &

exec /docker-entrypoint.sh "$@"
