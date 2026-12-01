from __future__ import annotations

import json

from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.outcome import expect

INFRASTRUCTURE = (
    "postgres", "lldap", "authelia", "caddy", "grafana", "prometheus",
    "loki", "alloy", "s3", "queue", "mailpit",
)
JOBS_ONCE = ("migrations",)


def all_healthy(context: SmokeContext) -> str:
    containers = {item["Service"]: item for item in context.compose.containers()}
    missing = [name for name in INFRASTRUCTURE if name not in containers]
    expect(not missing, f"sin contenedor: {', '.join(missing)}; levanta con --profile tools")
    lasting = sorted(name for name in containers if name not in JOBS_ONCE)
    unhealthy = [
        f"{name}={containers[name].get('State')}/{containers[name].get('Health')}"
        for name in lasting
        if containers[name].get("State") != "running" or containers[name].get("Health") != "healthy"
    ]
    expect(not unhealthy, f"servicios no sanos: {', '.join(unhealthy)}")
    failed = [
        f"{name}={containers[name].get('State')} código {containers[name].get('ExitCode')}"
        for name in JOBS_ONCE
        if name in containers
        and (containers[name].get("State") != "exited" or containers[name].get("ExitCode") != 0)
    ]
    expect(not failed, f"tareas de una sola ejecución sin terminar bien: {', '.join(failed)}")
    done = [name for name in JOBS_ONCE if name in containers]
    return f"{len(lasting)} servicios sanos" + (f"; {', '.join(done)} terminó con 0" if done else "")


def runtime_isolation(context: SmokeContext) -> str:
    identifiers = [item["ID"] for item in context.compose.containers()]
    result = context.compose.docker(["inspect"] + identifiers)
    inspected = json.loads(result.stdout.decode("utf-8"))
    published = 0
    for container in inspected:
        name = container["Name"].lstrip("/")
        host = container["HostConfig"]
        for bindings in (host.get("PortBindings") or {}).values():
            for binding in bindings or []:
                published += 1
                expect(binding.get("HostIp") == "127.0.0.1", f"{name} publica fuera de 127.0.0.1")
        expect(host.get("Memory", 0) > 0, f"{name} no tiene límite de memoria")
        expect(host.get("LogConfig", {}).get("Type") == "syslog", f"{name} no usa syslog")
        for mount in container.get("Mounts") or []:
            expect(mount["Type"] != "bind", f"{name} tiene un bind mount en {mount['Destination']}")
            if mount["Type"] == "volume":
                expect(
                    mount["Name"].startswith("techo_"),
                    f"{name} usa un volumen ajeno o anónimo en {mount['Destination']}",
                )
    return f"{published} puertos en 127.0.0.1, sin bind mounts ni volúmenes anónimos"
