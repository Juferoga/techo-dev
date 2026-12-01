from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone
from typing import Mapping, Optional
from urllib.parse import quote, urlsplit

ALGORITHM = "AWS4-HMAC-SHA256"
UNSIGNED = "UNSIGNED-PAYLOAD"


def _hmac(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _encode(value: str) -> str:
    return quote(value, safe="-_.~")


def presign(
    method: str,
    endpoint: str,
    path: str,
    access_key: str,
    secret_key: str,
    region: str = "us-east-1",
    expires: int = 300,
    now: Optional[datetime] = None,
    query: Optional[Mapping[str, str]] = None,
) -> str:
    moment = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    day = moment[:8]
    host = urlsplit(endpoint).netloc
    scope = f"{day}/{region}/s3/aws4_request"
    parameters = dict(query or {})
    parameters.update(
        {
            "X-Amz-Algorithm": ALGORITHM,
            "X-Amz-Credential": f"{access_key}/{scope}",
            "X-Amz-Date": moment,
            "X-Amz-Expires": str(expires),
            "X-Amz-SignedHeaders": "host",
        }
    )
    canonical_query = "&".join(
        f"{_encode(key)}={_encode(value)}" for key, value in sorted(parameters.items())
    )
    canonical_path = quote(path, safe="/-_.~")
    canonical = "\n".join(
        [method, canonical_path, canonical_query, f"host:{host}\n", "host", UNSIGNED]
    )
    string_to_sign = "\n".join(
        [ALGORITHM, moment, scope, hashlib.sha256(canonical.encode("utf-8")).hexdigest()]
    )
    key = _hmac(f"AWS4{secret_key}".encode("utf-8"), day)
    for part in (region, "s3", "aws4_request"):
        key = _hmac(key, part)
    signature = hmac.new(key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{endpoint}{canonical_path}?{canonical_query}&X-Amz-Signature={signature}"
