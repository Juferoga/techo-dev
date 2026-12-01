from __future__ import annotations

import base64
import json
import secrets
import time
from urllib.parse import urlencode

from techo_stack import credentials
from techo_stack.smoke.context import GRAFANA, PORTAL, SmokeContext, eventually
from techo_stack.smoke.directory import temporary_user
from techo_stack.smoke.identity import temporary_session
from techo_stack.smoke.outcome import expect
from techo_stack.smoke.web import send

PROMETHEUS = "http://127.0.0.1:9090"
LOKI = "http://127.0.0.1:3100"
GRAFANA_DIRECT = "http://127.0.0.1:3000"
JOBS = ("prometheus", "caddy", "authelia", "s3", "mailpit", "grafana", "loki", "alloy")
APPLICATION_JOBS = (
    "contracts", "payments", "maintenance", "portal-api", "admin-api", "bot", "notifications",
    "receipts", "reminders",
)
DATASOURCES = ("techo-prometheus", "techo-loki", "techo-postgres")
DASHBOARD = "techo-infra-health"
BUSINESS_DASHBOARDS = ("techo-occupancy", "techo-delinquency", "techo-maintenance-times")
LOAD_HINT = "carga los datos de demostración con bin/techo-stack demo load y repite"


def prometheus_targets(context: SmokeContext) -> str:
    running = set(context.running_services())
    absent = set(APPLICATION_JOBS) - running

    def all_up():
        response = send("GET", f"{PROMETHEUS}/api/v1/targets?state=active")
        targets = response.json()["data"]["activeTargets"]
        found = {target["labels"]["job"]: target for target in targets}
        missing = [job for job in JOBS + APPLICATION_JOBS if job not in found]
        expect(not missing, f"faltan targets: {missing}")
        expected = {job: target for job, target in found.items() if job not in absent}
        down = [f"{job}: {target.get('lastError')}" for job, target in expected.items()
                if target["health"] != "up"]
        expect(not down, f"targets caídos: {down}")
        return len(expected)

    count = eventually(all_up, 90, 3)
    return f"{count} targets arriba"


def logs_reach_loki(context: SmokeContext) -> str:
    marker = f"smoke-log-{secrets.token_hex(6)}"
    temporary_session(context).get(f"{PORTAL}/{marker}")

    def find():
        end = time.time_ns()
        parameters = urlencode({"query": f'{{source="docker", service="caddy"}} |= "{marker}"',
                                "start": str(end - 600 * 10**9), "end": str(end), "limit": "5"})
        response = send("GET", f"{LOKI}/loki/api/v1/query_range?{parameters}")
        expect(response.status == 200, f"Loki respondió {response.status}")
        return response.json()["data"]["result"]

    eventually(find, 60, 3)
    services = send("GET", f"{LOKI}/loki/api/v1/label/service/values").json().get("data", [])
    return f"un registro de Caddy llegó por syslog; servicios con logs: {', '.join(sorted(services))}"


def grafana_admin(context: SmokeContext, method: str, path: str, body=None):
    password = credentials.read_secret(context.settings.paths, "grafana_admin_password")
    token = base64.b64encode(f"admin:{password}".encode("utf-8")).decode("ascii")
    headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json",
               "Accept": "application/json"}
    data = json.dumps(body).encode("utf-8") if body is not None else None
    return send(method, f"{GRAFANA_DIRECT}{path}", headers, data, timeout=30)


def grafana_provisioning(context: SmokeContext) -> str:
    listed = grafana_admin(context, "GET", "/api/datasources")
    expect(listed.status == 200, f"Grafana respondió {listed.status} al listar fuentes de datos")
    identifiers = {source["uid"] for source in listed.json()}
    expect(set(DATASOURCES) <= identifiers, f"faltan fuentes de datos: {identifiers}")
    for identifier in DATASOURCES:
        def healthy(identifier=identifier):
            health = grafana_admin(context, "GET", f"/api/datasources/uid/{identifier}/health")
            expect(health.status == 200 and health.json().get("status") == "OK",
                   f"{identifier}: {health.status} {health.text[:300]}")
            return True

        eventually(healthy, 60, 3)
    query = grafana_admin(context, "POST", "/api/ds/query", {
        "from": "now-5m", "to": "now",
        "queries": [{"refId": "A", "format": "table", "rawQuery": True,
                     "rawSql": "select current_user::text as usuario",
                     "datasource": {"uid": "techo-postgres", "type": "grafana-postgresql-datasource"}}],
    })
    expect(query.status == 200, f"consulta SQL desde Grafana respondió {query.status}: {query.text[:300]}")
    values = query.json()["results"]["A"]["frames"][0]["data"]["values"]
    expect(values == [["grafana_reader"]], f"Grafana no consulta como grafana_reader: {values}")
    dashboard = grafana_admin(context, "GET", f"/api/dashboards/uid/{DASHBOARD}")
    expect(dashboard.status == 200, f"falta el tablero de salud ({dashboard.status})")
    title = dashboard.json()["dashboard"]["title"]
    return f"3 fuentes de datos sanas, Postgres como grafana_reader y tablero '{title}'"


def numeric_columns(frame: dict) -> list:
    fields = frame["schema"]["fields"]
    values = frame["data"]["values"]
    return [(field["name"], column) for field, column in zip(fields, values)
            if field.get("type") == "number"]


def plain(value) -> str:
    if value is None:
        return "sin dato"
    return str(int(value)) if float(value).is_integer() else f"{value:.2f}"


def describe_frame(frame: dict) -> tuple:
    fields = frame["schema"]["fields"]
    values = frame["data"]["values"]
    numbers = numeric_columns(frame)
    labels = [column for field, column in zip(fields, values) if field.get("type") == "string"]
    rows = len(values[0]) if values else 0
    parts = []
    for row in range(rows):
        shown = [f"{name}={plain(column[row])}" if len(numbers) > 1 or labels else plain(column[row])
                 for name, column in numbers]
        prefix = f"{labels[0][row]}: " if labels else ""
        parts.append(prefix + ", ".join(shown))
    nonzero = any(value not in (None, 0) for _, column in numbers for value in column)
    return "; ".join(parts), nonzero, rows


def panel_samples(context: SmokeContext, uid: str) -> list:
    found = grafana_admin(context, "GET", f"/api/dashboards/uid/{uid}")
    expect(found.status == 200, f"falta el tablero {uid} ({found.status})")
    board = found.json()["dashboard"]
    samples = []
    for panel in board["panels"]:
        queries = [dict(target, datasource=target.get("datasource", panel["datasource"]),
                        intervalMs=60000, maxDataPoints=500) for target in panel["targets"]]
        response = grafana_admin(context, "POST", "/api/ds/query",
                                 {"from": "now-6h", "to": "now", "queries": queries})
        expect(response.status == 200,
               f"'{panel['title']}': Grafana respondió {response.status}: {response.text[:300]}")
        text, nonzero, rows = [], False, 0
        for reference, result in response.json()["results"].items():
            expect(not result.get("error"), f"'{panel['title']}' ({reference}): {result.get('error')}")
            for frame in result.get("frames", []):
                described = describe_frame(frame)
                text.append(described[0])
                nonzero = nonzero or described[1]
                rows += described[2]
        samples.append((board["title"], panel["title"], " | ".join(text), nonzero and rows > 0))
    return samples


def business_dashboards(context: SmokeContext) -> str:
    samples = []
    for uid in BUSINESS_DASHBOARDS:
        samples.extend(panel_samples(context, uid))
    empty = [f"{board} / {panel}" for board, panel, _, filled in samples if not filled]
    expect(not empty, f"paneles sin valores distintos de cero ({'; '.join(empty)}); {LOAD_HINT}")
    return f"{len(BUSINESS_DASHBOARDS)} tableros y {len(samples)} paneles con datos y sin errores"


def grafana_trusts_proxy(context: SmokeContext) -> str:
    resolved = context.exec("grafana", ["getent", "hosts", "auth.techo.localhost"]).stdout.decode()
    address = resolved.split()[0] if resolved.split() else ""
    expect(address and not address.startswith("127.") and address != "::1",
           f"auth.techo.localhost resuelve a {address or 'nada'} dentro de Grafana")
    context.exec("grafana", ["test", "-s", "/certificates/root.crt"])
    return f"dentro de Grafana auth.techo.localhost resuelve a {address} (Caddy)"


def grafana_login(context: SmokeContext) -> str:
    user = temporary_user(context)
    session = temporary_session(context)

    def remove_grafana_user():
        found = grafana_admin(context, "GET", f"/api/users/lookup?loginOrEmail={user.name}")
        if found.status == 200:
            removed = grafana_admin(context, "DELETE", f"/api/admin/users/{found.json()['id']}")
            if removed.status != 200:
                raise RuntimeError(f"no se borró el usuario de Grafana: {removed.status}")

    context.add_cleanup(remove_grafana_user)
    final, visited = session.follow(f"{GRAFANA}/login/generic_oauth")
    trail = " > ".join(url.split("?")[0] for url in visited)
    expect(any(url.startswith("https://auth.techo.localhost:8443/api/oidc/authorization") for url in visited),
           f"Grafana no fue a Authelia: {trail}")
    expect(final.status == 200 and final.url.startswith(GRAFANA),
           f"el login terminó en {final.status}: {trail}")
    me = session.request("GET", f"{GRAFANA}/api/user", {"Accept": "application/json"})
    expect(me.status == 200, f"Grafana no creó la sesión ({me.status}): {trail}")
    expect(me.json()["login"] == user.name, f"usuario inesperado en Grafana: {me.json()}")
    organizations = session.request("GET", f"{GRAFANA}/api/user/orgs", {"Accept": "application/json"})
    role = organizations.json()[0]["role"]
    expect(role == "Admin", f"el grupo admins debía dar rol Admin y dio {role}")
    return "login OIDC completo contra Authelia; el grupo admins entra como Admin"
