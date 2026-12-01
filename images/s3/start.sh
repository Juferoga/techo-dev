#!/bin/sh
set -eu

require_plain_token() {
  case "$2" in
    "" | *[!A-Za-z0-9._+=-]*)
      echo "$1 solo admite letras, numeros y los signos . _ + = -" >&2
      exit 1
      ;;
  esac
}

require_plain_token S3_ACCESS_KEY "${S3_ACCESS_KEY:-}"
require_plain_token S3_SECRET_KEY "${S3_SECRET_KEY:-}"
require_plain_token S3_BUCKET "${S3_BUCKET:-}"

rm -f /tmp/techo-bucket.ready

cat > /tmp/s3.json <<JSON
{
  "identities": [
    {
      "name": "techo",
      "credentials": [{ "accessKey": "${S3_ACCESS_KEY}", "secretKey": "${S3_SECRET_KEY}" }],
      "actions": ["Read:${S3_BUCKET}", "Write:${S3_BUCKET}", "List:${S3_BUCKET}", "Tagging:${S3_BUCKET}"]
    }
  ]
}
JSON
chown seaweed:seaweed /tmp/s3.json
chmod 0400 /tmp/s3.json

/opt/techo/create-bucket.sh &

exec /entrypoint.sh server \
  -ip=127.0.0.1 \
  -ip.bind=0.0.0.0 \
  -volume.max=100 \
  -master.volumeSizeLimitMB=256 \
  -master.telemetry=false \
  -metricsPort=9327 \
  -filer \
  -s3 \
  -s3.port=9000 \
  -s3.port.iceberg=0 \
  -s3.port.lance=0 \
  -s3.iam=false \
  -s3.autoCreateBucket=false \
  -s3.allowedOrigins="${S3_ALLOWED_ORIGINS}" \
  -s3.config=/tmp/s3.json
