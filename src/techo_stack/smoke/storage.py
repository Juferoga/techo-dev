from __future__ import annotations

import secrets

from techo_stack.smoke.context import FILES, PORTAL, SmokeContext
from techo_stack.smoke.outcome import expect
from techo_stack.smoke.sigv4 import presign
from techo_stack.smoke.web import send

BUCKET = "techo-files"
DIRECT = "http://127.0.0.1:9000"
INTERNAL = "http://s3:9000"


def signed(context: SmokeContext, method: str, endpoint: str, path: str, secret: str = "", query=None) -> str:
    return presign(method, endpoint, path, context.value("S3_ACCESS_KEY"),
                   secret or context.value("S3_SECRET_KEY"), query=query)


def access_control(context: SmokeContext) -> str:
    bucket = send("HEAD", signed(context, "HEAD", DIRECT, f"/{BUCKET}"))
    expect(bucket.status == 200, f"el bucket {BUCKET} no responde con credenciales ({bucket.status})")
    probe = f"/{BUCKET}/smoke/anonymous-{secrets.token_hex(4)}.txt"
    attempts = (
        ("GET", f"{DIRECT}/"),
        ("GET", f"{DIRECT}/{BUCKET}"),
        ("PUT", f"{DIRECT}{probe}"),
        ("GET", f"{DIRECT}{probe}"),
        ("DELETE", f"{DIRECT}{probe}"),
    )
    for method, url in attempts:
        response = send(method, url, body=b"anonimo" if method == "PUT" else None)
        expect(response.status == 403, f"acceso anónimo {method} {url} respondió {response.status}")
    through = send("GET", f"{FILES}/{BUCKET}", ca_file=context.ca_file)
    expect(through.status == 403, f"acceso anónimo por Caddy respondió {through.status}")
    wrong = send("GET", signed(context, "GET", DIRECT, f"/{BUCKET}", secret="clave-equivocada",
                               query={"list-type": "2"}))
    expect(wrong.status == 403, f"una firma con otra llave respondió {wrong.status}")
    listing = send("GET", signed(context, "GET", DIRECT, f"/{BUCKET}", query={"list-type": "2"}))
    expect(listing.status == 200, f"listar con credenciales respondió {listing.status}")
    return "bucket presente; sin firma o con otra llave responde 403"


def internal_curl(context: SmokeContext, arguments, input_data=None) -> bytes:
    command = ["curl", "--silent", "--show-error", "--fail-with-body", "--max-time", "20"]
    return context.exec("caddy", command + arguments, input_data=input_data).stdout


def internal_presigned(context: SmokeContext) -> str:
    path = f"/{BUCKET}/smoke/internal-{secrets.token_hex(4)}.txt"
    content = f"interno {secrets.token_hex(16)}".encode("ascii")
    try:
        internal_curl(context, ["--upload-file", "-", signed(context, "PUT", INTERNAL, path)], content)
        downloaded = internal_curl(context, [signed(context, "GET", INTERNAL, path)])
        expect(downloaded == content, "la descarga interna no coincide con lo subido")
    finally:
        send("DELETE", signed(context, "DELETE", DIRECT, path))
    return "subida y descarga prefirmadas por http://s3:9000 desde la red interna"


def browser_presigned(context: SmokeContext) -> str:
    path = f"/{BUCKET}/smoke/browser {secrets.token_hex(4)}.txt"
    content = f"navegador {secrets.token_hex(16)}".encode("ascii")
    try:
        upload_url = signed(context, "PUT", FILES, path)
        preflight = send("OPTIONS", upload_url,
                         {"Origin": PORTAL, "Access-Control-Request-Method": "PUT",
                          "Access-Control-Request-Headers": "content-type"},
                         ca_file=context.ca_file)
        expect(preflight.status in (200, 204), f"preflight CORS respondió {preflight.status}")
        expect(preflight.header("Access-Control-Allow-Origin") == PORTAL, "CORS no admite el portal")
        foreign_preflight = send("OPTIONS", upload_url,
                                 {"Origin": "https://ajeno.example", "Access-Control-Request-Method": "PUT"},
                                 ca_file=context.ca_file)
        expect(foreign_preflight.header("Access-Control-Allow-Origin") == "", "CORS admite un origen ajeno")
        uploaded = send("PUT", upload_url, {"Content-Type": "text/plain", "Origin": PORTAL}, content,
                        ca_file=context.ca_file)
        expect(uploaded.status == 200, f"subida por Caddy respondió {uploaded.status}: {uploaded.text[:300]}")
        downloaded = send("GET", signed(context, "GET", FILES, path), ca_file=context.ca_file)
        expect(downloaded.status == 200 and downloaded.body == content,
               f"descarga por Caddy respondió {downloaded.status}")
        foreign = signed(context, "GET", INTERNAL, path).replace(INTERNAL, FILES)
        crossed = send("GET", foreign, ca_file=context.ca_file)
        expect(crossed.status == 403, f"una firma hecha para otro host respondió {crossed.status}")
    finally:
        send("DELETE", signed(context, "DELETE", DIRECT, path))
    gone = send("GET", signed(context, "GET", DIRECT, path))
    expect(gone.status == 404, f"el objeto de prueba no se borró ({gone.status})")
    return "subida y descarga prefirmadas por https://files.techo.localhost:8443, con CORS"
