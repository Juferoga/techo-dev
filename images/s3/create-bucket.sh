#!/bin/sh
set -eu

weed_shell() {
  echo "$1" | timeout 30 weed shell -master=127.0.0.1:9333 -filer=127.0.0.1:8888 2>&1
}

attempt=0
while [ "$attempt" -lt 120 ]; do
  if wget -q -O /dev/null http://127.0.0.1:9000/healthz 2>/dev/null; then
    if weed_shell "s3.bucket.list" | grep -Eq "(^|[[:space:]])${S3_BUCKET}([[:space:]]|$)"; then
      touch /tmp/techo-bucket.ready
      echo "bucket ${S3_BUCKET} listo"
      exit 0
    fi
    weed_shell "s3.bucket.create -name ${S3_BUCKET}" || true
  fi
  attempt=$((attempt + 1))
  sleep 1
done

echo "no se pudo preparar el bucket ${S3_BUCKET}" >&2
exit 1
