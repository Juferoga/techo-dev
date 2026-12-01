from __future__ import annotations

import http.client
import json
import socket
import ssl
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Dict, List, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import urlencode, urljoin, urlsplit

LOOPBACK = "127.0.0.1"
REDIRECTS = (301, 302, 303, 307, 308)
METHODS_WITH_BODY = ("POST", "PUT", "PATCH")
Headers = Union[Mapping[str, str], Sequence[Tuple[str, str]]]


def header_pairs(headers: Optional[Headers]) -> List[Tuple[str, str]]:
    if isinstance(headers, Mapping):
        return list(headers.items())
    return list(headers or [])


def transmit(connection, method: str, target: str, pairs, body: Optional[bytes]) -> None:
    names = {name.lower() for name, _ in pairs}
    connection.putrequest(method, target, skip_accept_encoding="accept-encoding" in names)
    if "content-length" not in names:
        if body is not None:
            connection.putheader("Content-Length", str(len(body)))
        elif method in METHODS_WITH_BODY:
            connection.putheader("Content-Length", "0")
    for name, value in pairs:
        connection.putheader(name, value)
    connection.endheaders(body)


@dataclass
class Response:
    url: str
    status: int
    headers: List[Tuple[str, str]]
    body: bytes

    def header(self, name: str, default: str = "") -> str:
        for key, value in self.headers:
            if key.lower() == name.lower():
                return value
        return default

    def header_values(self, name: str) -> List[str]:
        return [value for key, value in self.headers if key.lower() == name.lower()]

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.text)


class LoopbackConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.create_connection((LOOPBACK, self.port), self.timeout)


class LoopbackSecureConnection(http.client.HTTPSConnection):
    def __init__(self, host, port, context, timeout):
        super().__init__(host, port, context=context, timeout=timeout)
        self.tls_context = context

    def connect(self):
        raw = socket.create_connection((LOOPBACK, self.port), self.timeout)
        self.sock = self.tls_context.wrap_socket(raw, server_hostname=self.host)


def send(
    method: str,
    url: str,
    headers: Optional[Headers] = None,
    body: Optional[bytes] = None,
    ca_file: Optional[str] = None,
    timeout: float = 20,
) -> Response:
    parts = urlsplit(url)
    secure = parts.scheme == "https"
    port = parts.port or (443 if secure else 80)
    if secure:
        context = ssl.create_default_context(cafile=ca_file)
        connection = LoopbackSecureConnection(parts.hostname, port, context, timeout)
    else:
        connection = LoopbackConnection(parts.hostname, port, timeout=timeout)
    target = parts.path or "/"
    if parts.query:
        target += f"?{parts.query}"
    try:
        transmit(connection, method, target, header_pairs(headers), body)
        raw = connection.getresponse()
        return Response(url, raw.status, raw.getheaders(), raw.read())
    finally:
        connection.close()


@dataclass
class Cookie:
    name: str
    value: str
    domain: str
    host_only: bool
    path: str
    secure: bool

    def matches(self, scheme: str, host: str, path: str) -> bool:
        if self.secure and scheme != "https":
            return False
        if self.host_only:
            if host != self.domain:
                return False
        elif host != self.domain and not host.endswith(f".{self.domain}"):
            return False
        prefix = self.path.rstrip("/")
        return path == self.path or path.startswith(f"{prefix}/")


def parse_cookie(line: str, request_host: str) -> Tuple[Cookie, bool]:
    pieces = [piece.strip() for piece in line.split(";")]
    name, _, value = pieces[0].partition("=")
    attributes: Dict[str, str] = {}
    for piece in pieces[1:]:
        key, _, attribute = piece.partition("=")
        attributes[key.lower()] = attribute
    domain = attributes.get("domain", "").lstrip(".").lower()
    expired = False
    if "max-age" in attributes:
        expired = int(attributes["max-age"] or 0) <= 0
    elif "expires" in attributes:
        try:
            moment = parsedate_to_datetime(attributes["expires"])
            expired = moment.year < 2000
        except (TypeError, ValueError):
            expired = False
    cookie = Cookie(
        name=name,
        value=value,
        domain=domain or request_host,
        host_only=not domain,
        path=attributes.get("path") or "/",
        secure="secure" in attributes,
    )
    return cookie, expired or not value


class Browser:
    def __init__(self, ca_file: str):
        self.ca_file = ca_file
        self.cookies: Dict[Tuple[str, str, str], Cookie] = {}

    def request(
        self,
        method: str,
        url: str,
        headers: Optional[Headers] = None,
        json_body=None,
        form=None,
        body: Optional[bytes] = None,
    ) -> Response:
        parts = urlsplit(url)
        merged = header_pairs(headers)
        defaults: Dict[str, str] = {}
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            defaults = {"Content-Type": "application/json", "Accept": "application/json"}
        if form is not None:
            body = urlencode(form).encode("ascii")
            defaults = {"Content-Type": "application/x-www-form-urlencoded"}
        present = {name for name, _ in merged}
        merged += [(name, value) for name, value in defaults.items() if name not in present]
        applicable = [
            f"{cookie.name}={cookie.value}"
            for cookie in self.cookies.values()
            if cookie.matches(parts.scheme, parts.hostname, parts.path or "/")
        ]
        if applicable:
            merged.append(("Cookie", "; ".join(applicable)))
        response = send(method, url, merged, body, self.ca_file)
        for line in response.header_values("Set-Cookie"):
            cookie, expired = parse_cookie(line, parts.hostname)
            key = (cookie.domain, cookie.path, cookie.name)
            if expired:
                self.cookies.pop(key, None)
            else:
                self.cookies[key] = cookie
        return response

    def get(self, url: str, headers: Optional[Headers] = None) -> Response:
        pairs = header_pairs(headers)
        if "accept" not in {name.lower() for name, _ in pairs}:
            pairs.insert(0, ("Accept", "text/html"))
        return self.request("GET", url, pairs)

    def follow(self, url: str, stop_host: str = "", limit: int = 12) -> Tuple[Response, List[str]]:
        visited = [url]
        response = self.get(url)
        for _ in range(limit):
            if response.status not in REDIRECTS:
                return response, visited
            location = urljoin(response.url, response.header("Location"))
            visited.append(location)
            if stop_host and urlsplit(location).hostname == stop_host:
                return response, visited
            response = self.get(location)
        return response, visited
