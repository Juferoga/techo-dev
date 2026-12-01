from __future__ import annotations

from techo_stack.smoke.context import (
    ADMIN, ADMIN_APPLICATIONS, PORTAL, PORTAL_APPLICATIONS, SmokeContext, eventually,
)
from techo_stack.smoke.directory import temporary_outsider, temporary_user
from techo_stack.smoke.identity import outsider_session, temporary_session
from techo_stack.smoke.outcome import CheckSkipped, expect
from techo_stack.smoke.web import send

UNAVAILABLE = "El servicio todavía no está disponible"
NOT_FOUND = "No encontrado"
ECHO_NAME = "techo-smoke-echo"
ECHO_MARKER = "techo-echo"
ECHO_PORTS = {"web": 4101, "admin": 4102, "portal-api": 8101, "admin-api": 8102}
ECHO_SCRIPT = r"""#!/bin/sh
carriage=$(printf '\r')
head=""
while IFS= read -r line; do
  line=${line%"$carriage"}
  [ -n "$line" ] || break
  head="$head$line
"
done
printf 'HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\nConnection: close\r\n\r\n'
printf '%s %s\n%s' techo-echo "$1" "$head"
"""
BOT_PATHS = (
    "/api/bot", "/api/bot/", "/api/bot/link", "/api/BOT/link", "/Api/Bot/link", "/api/%62ot/link",
    "/api//bot/link", "//api/bot/link", "/api/./bot/link", "/api/x/../bot/link",
    "/api/bot%2Flink", "/api/bot;v=1/link",
)
OPERATION_PATHS = (
    "/api/metrics", "/api/health", "/api/metrics/", "/api/health/", "/api/METRICS", "/Api/Health",
    "/api/%6Detrics", "/api/%68ealth", "/api//metrics", "//api/health", "/api/./metrics",
    "/api/x/../health", "/api/%2Fmetrics", "/api/metrics;v=1", "/api/health?probe=1",
)
FORGED_USER = "intruso"
FORGED_KEY = "llave-falsa"
SPOOFED = (
    ("Remote-User", FORGED_USER),
    ("Remote-User", f"{FORGED_USER}-repetido"),
    ("remote-user", f"{FORGED_USER}-minusculas"),
    ("REMOTE-USER", f"{FORGED_USER}-mayusculas"),
    ("Remote_User", f"{FORGED_USER}-guion-bajo"),
    ("REMOTE_USER", f"{FORGED_USER}-guion-bajo-mayusculas"),
    ("Remote-Email", f"{FORGED_USER}@techo.test"),
    ("rEmOtE-eMaIl", f"{FORGED_USER}-mezcla@techo.test"),
    ("Remote_Email", f"{FORGED_USER}-guion-bajo@techo.test"),
    ("Remote-Name", FORGED_USER),
    ("remote_name", f"{FORGED_USER}-guion-bajo"),
    ("Remote-Groups", f"admins,{FORGED_USER}"),
    ("Remote-Groups", f"propietarios,{FORGED_USER}"),
    ("REMOTE-GROUPS", f"admins,{FORGED_USER}-mayusculas"),
    ("Remote_Groups", f"admins,{FORGED_USER}-guion-bajo"),
    ("remote_groups", f"admins,{FORGED_USER}-guion-bajo-minusculas"),
    ("Remote-Extra", FORGED_USER),
    ("Remote_Extra", FORGED_USER),
    ("X-Api-Key", FORGED_KEY),
    ("X-Api-Key", f"{FORGED_KEY}-repetida"),
    ("x-api-key", f"{FORGED_KEY}-minusculas"),
    ("X-API-KEY", f"{FORGED_KEY}-mayusculas"),
    ("X_Api_Key", f"{FORGED_KEY}-guion-bajo"),
    ("x_api_key", f"{FORGED_KEY}-guion-bajo-minusculas"),
    ("X-Api_Key", f"{FORGED_KEY}-mixta"),
    ("X_API-KEY", f"{FORGED_KEY}-mixta-mayusculas"),
    ("Remote.User", f"{FORGED_USER}-punto"),
    ("Remote.Groups", f"admins,{FORGED_USER}-punto"),
    ("X.Api.Key", f"{FORGED_KEY}-punto"),
)
HOP_BY_HOP = ("Connection", "Remote-User, Remote-Email, Remote-Name, Remote-Groups")
CORRELATION = {
    "X-Request-Id": "smoke-request-id",
    "traceparent": "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01",
    "X-Client": "web",
}


def require_absent_applications(context: SmokeContext, names) -> None:
    present = sorted(set(context.running_services()) & set(names))
    if present:
        raise CheckSkipped(f"ya corren servicios reales ({', '.join(present)})")


def redirect_to_https(context: SmokeContext) -> str:
    for host in ("portal", "admin", "auth", "grafana", "files"):
        response = send("GET", f"http://{host}.techo.localhost:8080/ruta?a=1")
        expect(response.status == 308, f"{host}:8080 respondió {response.status}")
        expect(response.header("Location") == f"https://{host}.techo.localhost:8443/ruta?a=1",
               f"redirección inesperada: {response.header('Location')}")
    return "8080 redirige a 8443 en los 5 sitios"


def pending_applications(context: SmokeContext) -> str:
    require_absent_applications(context, PORTAL_APPLICATIONS + ADMIN_APPLICATIONS)
    expect(context.second_factor_session, "no hay sesión de dos factores")
    cases = (
        (temporary_session(context), f"{PORTAL}/"),
        (temporary_session(context), f"{PORTAL}/api/session"),
        (context.second_factor_session, f"{ADMIN}/"),
        (context.second_factor_session, f"{ADMIN}/api/session"),
    )
    for browser, url in cases:
        response = browser.get(url)
        expect(response.status in (502, 503), f"{url} respondió {response.status}")
        expect(UNAVAILABLE in response.text, f"{url} no explica que el servicio falta: {response.text[:150]}")
    return "portal y admin responden 502 con mensaje claro mientras no hay aplicaciones"


def start_echo(context: SmokeContext) -> None:
    image = context.model["services"]["caddy"]["image"]
    context.compose.docker(["rm", "--force", "--volumes", ECHO_NAME], check=False)
    command = ["run", "--detach", "--name", ECHO_NAME, "--network", "techo_default",
               "--memory", "64m", "--label", "techo.smoke=temporary"]
    for alias in ECHO_PORTS:
        command += ["--network-alias", alias]
    ports = " ".join(str(port) for port in ECHO_PORTS.values())
    command += ["--env", f"ECHO_SCRIPT={ECHO_SCRIPT}", "--env", f"ECHO_PORTS={ports}",
                "--entrypoint", "sh", image, "-c",
                'printf "%s" "$ECHO_SCRIPT" > /tmp/echo.sh && chmod 0700 /tmp/echo.sh && '
                'for port in $ECHO_PORTS; do nc -lk -p "$port" -e /tmp/echo.sh "$port" & done; wait']
    context.compose.docker(command)


def stop_echo(context: SmokeContext) -> None:
    context.compose.docker(["rm", "--force", "--volumes", ECHO_NAME])


def parse_echo(text: str) -> dict:
    lines = text.splitlines()
    marker, _, port = (lines[0] if lines else "").partition(" ")
    expect(marker == ECHO_MARKER and len(lines) > 1, f"la respuesta no vino del eco: {text[:150]}")
    target = lines[1].split(" ")[1]
    headers: dict = {}
    for line in lines[2:]:
        name, _, value = line.partition(":")
        headers.setdefault(name.lower(), []).append(value.strip())
    return {"port": port, "path": target.split("?")[0], "headers": headers}


def echoed(response) -> dict:
    expect(response.status == 200, f"el eco respondió {response.status}: {response.text[:200]}")
    return parse_echo(response.text)


def dashed(name: str) -> str:
    return name.lower().replace("_", "-").replace(".", "-")


def identity_like(name: str) -> bool:
    return dashed(name).startswith("remote") or dashed(name) == "x-api-key"


def expected_identity(user) -> dict:
    expected = {"remote-user": user.name, "remote-email": user.email,
                "remote-name": user.display_name}
    if user.groups:
        expected["remote-groups"] = ",".join(sorted(user.groups))
    return expected


def comparable(name: str, value: str) -> str:
    return ",".join(sorted(value.split(","))) if name == "remote-groups" else value


def identity_problems(headers: dict, user) -> list:
    expected = expected_identity(user)
    problems = []
    for name, values in headers.items():
        if not identity_like(name):
            continue
        if name == "remote-groups" and not user.groups and values == [""]:
            continue
        if name not in expected:
            problems.append(f"llegó {name}={values}")
        elif len(values) != 1 or comparable(name, values[0]) != expected[name]:
            problems.append(f"{name} inesperado: {values}")
    problems += [f"falta {name}" for name in expected if name not in headers]
    return sorted(problems)


def check_identity(payload: dict, user, port: int, path: str) -> None:
    expect(payload["port"] == str(port), f"{path}: llegó al puerto {payload['port']} y no a {port}")
    expect(payload["path"] == path, f"ruta inesperada: {payload['path']} en vez de {path}")
    problems = identity_problems(payload["headers"], user)
    expect(not problems, f"{path}: {'; '.join(problems)}")


def check_echo_sees_forgeries(context: SmokeContext) -> None:
    command = ["curl", "--silent", "--show-error", "--fail", "--max-time", "10"]
    for name, value in SPOOFED:
        command += ["--header", f"{name}: {value}"]
    output = context.exec("caddy", command + ["http://portal-api:8101/control"]).stdout
    received = parse_echo(output.decode("utf-8"))["headers"]
    missing = [name for name, value in SPOOFED if value not in received.get(name.lower(), [])]
    expect(not missing, f"el eco no ve estas cabeceras al llamarlo sin Caddy: {missing}")


def check_connection_header_keeps_identity(session, user) -> None:
    response = session.get(f"{PORTAL}/api/session", list(SPOOFED) + [HOP_BY_HOP])
    check_identity(echoed(response), user, ECHO_PORTS["portal-api"], "/session")


def identity_headers(context: SmokeContext) -> str:
    require_absent_applications(context, PORTAL_APPLICATIONS + ADMIN_APPLICATIONS)
    user = temporary_user(context)
    outsider = temporary_outsider(context)
    session = temporary_session(context)
    plain = outsider_session(context)
    admin_session = context.second_factor_session
    outsider_admin = context.outsider_second_factor_session
    expect(admin_session and outsider_admin, "no hay sesiones de dos factores")
    start_echo(context)
    try:
        eventually(lambda: session.get(f"{PORTAL}/listo").status == 200, 30, 1)
        check_echo_sees_forgeries(context)

        anonymous = context.browser().request(
            "GET", f"{PORTAL}/api/session", list(SPOOFED) + [("Accept", "application/json")])
        expect(anonymous.status in (302, 401) and ECHO_MARKER not in anonymous.text,
               f"una petición anónima con cabeceras falsas pasó ({anonymous.status})")
        forged_admin = session.get(f"{ADMIN}/api/session", SPOOFED)
        expect(forged_admin.status in (302, 303) and ECHO_MARKER not in forged_admin.text,
               f"admin pasó con un factor y cabeceras falsas ({forged_admin.status})")
        for browser in (plain, outsider_admin):
            forged_group = browser.get(f"{ADMIN}/api/users", SPOOFED)
            expect(forged_group.status == 403 and ECHO_MARKER not in forged_group.text,
                   f"admin con grupo falsificado respondió {forged_group.status} en vez de 403")

        cases = (
            (session, user, f"{PORTAL}/api/invoices/7", 8101, "/invoices/7"),
            (session, user, f"{PORTAL}/inicio", 4101, "/inicio"),
            (plain, outsider, f"{PORTAL}/api/invoices/8", 8101, "/invoices/8"),
            (plain, outsider, f"{PORTAL}/perfil", 4101, "/perfil"),
            (admin_session, user, f"{ADMIN}/api/users", 8102, "/users"),
            (admin_session, user, f"{ADMIN}/panel", 4102, "/panel"),
        )
        for browser, owner, url, port, path in cases:
            check_identity(echoed(browser.get(url, SPOOFED)), owner, port, path)
        check_connection_header_keeps_identity(session, user)

        traced = echoed(session.get(f"{PORTAL}/api/session", CORRELATION))["headers"]
        for name, value in CORRELATION.items():
            expect(traced.get(name.lower()) == [value], f"{name} no se propagó: {traced.get(name.lower())}")

        for allowed_path in ("/bottles", "/healthy", "/metrics-report"):
            allowed = echoed(session.get(f"{PORTAL}/api{allowed_path}"))
            expect(allowed["path"] == allowed_path,
                   f"el bloqueo de rutas internas alcanza a /api{allowed_path}")
    finally:
        stop_echo(context)
    return f"{len(SPOOFED)} variantes falsificadas no pasan y la identidad sale de Authelia"


def closed_internal_routes(context: SmokeContext) -> str:
    session = temporary_session(context)
    admin_session = context.second_factor_session
    expect(admin_session, "no hay sesión de dos factores")
    checked = 0
    for browser in (context.browser(), session, admin_session):
        for base in (PORTAL, ADMIN):
            for path in BOT_PATHS + OPERATION_PATHS:
                response = browser.get(f"{base}{path}", {"X-Api-Key": context.value("API_KEY_BOT")})
                expect(response.status == 404, f"{base}{path} respondió {response.status} en vez de 404")
                expect(response.text == NOT_FOUND, f"{base}{path}: el 404 no vino de Caddy")
                checked += 1
    return f"{checked} intentos a /api/bot, /api/health y /api/metrics responden 404 desde Caddy"


def expect_session(response, name: str, groups: set) -> None:
    expect(response.status == 200, f"{response.url} respondió {response.status}: {response.text[:300]}")
    body = response.json()
    expect(body.get("userId") == name and set(body.get("groups") or []) == groups
           and body.get("email") == f"{name}@techo.test",
           f"{response.url}: la API real recibió una identidad inesperada: {body}")


def identity_against_real_apis(context: SmokeContext) -> str:
    missing = sorted(set(PORTAL_APPLICATIONS + ADMIN_APPLICATIONS) - set(context.running_services()))
    if missing:
        raise CheckSkipped(f"faltan servicios ({', '.join(missing)})")
    user = temporary_user(context)
    outsider = temporary_outsider(context)
    forged = list(SPOOFED) + [("Accept", "application/json")]
    url = f"{PORTAL}/api/session"
    expect(not outsider.groups, "el usuario sin grupos tiene grupos")
    for extra in ([], [HOP_BY_HOP]):
        expect_session(temporary_session(context).request("GET", url, forged + extra),
                       user.name, set(user.groups))
        refused = outsider_session(context).request("GET", url, forged + extra)
        expect(refused.status == 403,
               f"portal-api aceptó grupos falsificados de un usuario sin grupos: {refused.status}")
    anonymous = context.browser().request("GET", url, forged)
    expect(anonymous.status == 401, f"anónimo con cabeceras falsas respondió {anonymous.status}")
    admin_url = f"{ADMIN}/api/session"
    for browser in (outsider_session(context), context.outsider_second_factor_session):
        denied = browser.request("GET", admin_url, forged)
        expect(denied.status == 403, f"sin grupo admins y con cabeceras falsas: {denied.status}")
    admin_session = context.second_factor_session
    expect(admin_session, "no hay sesión de dos factores")
    expect_session(admin_session.request("GET", admin_url, forged), user.name, set(user.groups))
    return ("con cabeceras Remote-* y X-Api-Key falsificadas, portal-api y admin-api reales ven la "
            "identidad de Authelia; sin sesión 401 y sin grupo 403")
