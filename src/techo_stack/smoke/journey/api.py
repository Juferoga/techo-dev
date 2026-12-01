from __future__ import annotations

import json
from urllib.parse import urlsplit

from techo_stack.smoke.context import FILES, PORTAL
from techo_stack.smoke.outcome import CheckFailed, expect
from techo_stack.smoke.web import Browser, Response, send

JSON_ACCEPT = "application/json, application/problem+json"
EVIDENCE_LIMIT = 600


def evidence(method: str, url: str, sent, response: Response) -> str:
    lines = [f"{method} {url.split('?X-Amz')[0]}"]
    if sent is not None:
        lines.append(f"envió {json.dumps(sent, ensure_ascii=False)[:EVIDENCE_LIMIT]}")
    lines.append(f"respondió {response.status} {response.text[:EVIDENCE_LIMIT]}")
    request_id = response.header("X-Request-Id")
    if request_id:
        lines.append(f"X-Request-Id {request_id}")
    return " | ".join(lines)


class Api:
    def __init__(self, browser: Browser, base: str, user: str):
        self.browser = browser
        self.base = base
        self.user = user

    def call(self, method: str, path: str, body=None, headers=None) -> Response:
        merged = {"Accept": JSON_ACCEPT}
        merged.update(headers or {})
        if body is not None:
            merged["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        return self.browser.request(method, f"{self.base}/api{path}", merged, body=data)

    def expect_status(self, method: str, path: str, statuses, body=None, headers=None) -> Response:
        response = self.call(method, path, body, headers)
        expect(response.status in statuses,
               f"{self.user}: se esperaba {'/'.join(map(str, statuses))} y "
               + evidence(method, f"{self.base}/api{path}", body, response))
        return response

    def get(self, path: str):
        return self.expect_status("GET", path, (200,)).json()

    def post(self, path: str, body=None, statuses=(200, 201), headers=None):
        return self.expect_status("POST", path, statuses, body, headers).json()

    def put(self, path: str, body, statuses=(200,)):
        return self.expect_status("PUT", path, statuses, body).json()

    def delete(self, path: str) -> None:
        self.expect_status("DELETE", path, (204,))

    def rejected(self, method: str, path: str, status: int, body=None, headers=None) -> dict:
        response = self.expect_status(method, path, (status,), body, headers)
        content_type = response.header("Content-Type")
        expect(content_type.startswith("application/problem+json"),
               f"{self.user}: el error no es RFC 9457 ({content_type}): "
               + evidence(method, f"{self.base}/api{path}", body, response))
        return response.json()

    def items(self, path: str) -> list:
        separator = "&" if "?" in path else "?"
        found, page = [], 0
        while True:
            body = self.get(f"{path}{separator}page={page}&size=100")
            expect(isinstance(body, dict) and isinstance(body.get("items"), list),
                   f"{path} no respondió una página: {str(body)[:200]}")
            found.extend(body["items"])
            page += 1
            if not body["items"] or len(found) >= body["total"]:
                return found


def require_files_host(url: str) -> None:
    parts = urlsplit(url)
    expect(f"{parts.scheme}://{parts.netloc}" == FILES,
           f"la URL prefirmada no usa {FILES}: {parts.scheme}://{parts.netloc}")


def upload(context, url: str, content_type: str, content: bytes, origin: str = PORTAL) -> None:
    require_files_host(url)
    preflight = send("OPTIONS", url,
                     {"Origin": origin, "Access-Control-Request-Method": "PUT",
                      "Access-Control-Request-Headers": "content-type"}, ca_file=context.ca_file)
    expect(preflight.status in (200, 204)
           and preflight.header("Access-Control-Allow-Origin") == origin,
           f"el almacenamiento no admite por CORS la carga desde {origin}: {preflight.status}")
    response = send("PUT", url, {"Content-Type": content_type, "Origin": origin}, content,
                    ca_file=context.ca_file)
    if response.status != 200:
        raise CheckFailed("falló la carga prefirmada: " + evidence("PUT", url, None, response))


def download(context, url: str) -> bytes:
    require_files_host(url)
    response = send("GET", url, ca_file=context.ca_file)
    expect(response.status == 200, "falló la descarga prefirmada: " + evidence("GET", url, None, response))
    return response.body
