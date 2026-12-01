from __future__ import annotations

import re

from techo_stack.smoke.context import ADMIN, FILES, PORTAL, SmokeContext
from techo_stack.smoke.directory import ADMIN_GROUP, DEMO_USERS
from techo_stack.smoke.journey.delivery import RECEIPT_QUEUES, failed_messages
from techo_stack.smoke.journey.prerequisites import require_services
from techo_stack.smoke.journey.sessions import TENANT_DEMO, admin, portal
from techo_stack.smoke.journey.state import journey
from techo_stack.smoke.outcome import expect
from techo_stack.smoke.queues import dead_messages

NOTICE = "no es un canal oficial de la Universidad Distrital"
NOTIFICATION_QUEUE = "techo-notification-events"


def check_application(browser, base: str, deep_link: str) -> None:
    page = browser.get(f"{base}{deep_link}")
    expect(page.status == 200 and page.header("Content-Type").startswith("text/html"),
           f"{base}{deep_link} respondió {page.status} {page.header('Content-Type')}")
    policy = page.header("Content-Security-Policy")
    expect(FILES in policy, f"{base}: la política de contenido no admite {FILES}: {policy}")
    scripts = re.findall(r'<script[^>]+src="/?([^"]+\.js)"', page.text)
    expect(scripts, f"{base}: la página no carga ningún script")
    sources = []
    pending = [f"{base}/{name}" for name in scripts]
    visited = set()
    while pending:
        url = pending.pop()
        if url in visited:
            continue
        visited.add(url)
        script = browser.get(url, {"Accept": "*/*"})
        expect(script.status == 200 and "javascript" in script.header("Content-Type"),
               f"{url} respondió {script.status} {script.header('Content-Type')}")
        sources.append(script.text)
        pending += [f"{base}/{name}" for name in re.findall(r"(chunk-[A-Z0-9]+\.js)", script.text)]
    expect(any(NOTICE in source for source in sources), f"{base}: los scripts no traen el aviso académico")


def applications_and_sessions(context: SmokeContext) -> str:
    require_services(context)
    state = journey(context)
    for name in (NOTIFICATION_QUEUE,) + RECEIPT_QUEUES:
        state.baseline[f"dead:{name}"] = dead_messages(name)
    state.baseline["failed"] = failed_messages()
    for name, group in DEMO_USERS.items():
        if group == ADMIN_GROUP:
            portal(context, name).rejected("GET", "/session", 403)
            continue
        session = portal(context, name).get("/session")
        expect(session["userId"] == name and session["groups"] == [group]
               and session["email"] == f"{name}@techo.test", f"sesión inesperada de {name}: {session}")
    console = admin(context)
    session = console.get("/session")
    expect(session["userId"] == "admin.demo" and "admins" in session["groups"],
           f"sesión de administración inesperada: {session}")
    check_application(portal(context, TENANT_DEMO).browser, PORTAL, "/mantenimiento")
    check_application(console.browser, ADMIN, "/contratos")
    return ("portal y consola cargan por Caddy con su aviso y CSP; GET /api/session coincide con "
            "Authelia para los 4 usuarios demo (admin en la consola con TOTP; en el portal, 403)")
