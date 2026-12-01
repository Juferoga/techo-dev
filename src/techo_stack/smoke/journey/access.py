from __future__ import annotations

import uuid

from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.journey.sessions import TECHNICIAN_DEMO, TENANT_DEMO, portal, temporary_portal
from techo_stack.smoke.journey.state import needs
from techo_stack.smoke.outcome import expect

VOLATILE = ("requestId", "instance")


def stable(problem: dict) -> dict:
    return {key: value for key, value in problem.items() if key not in VOLATILE}


def attempts(state) -> dict:
    lease = state.lease["id"]
    invoice = state.current_invoice["id"]
    payment = state.payments[0]["payment"]["id"]
    request = state.web_request["id"]
    return {
        "reads": (f"/leases/{lease}", f"/invoices/{invoice}", f"/payments/{payment}/receipt",
                  f"/maintenance-requests/{request}"),
        "writes": (
            ("DELETE", f"/maintenance-requests/{request}", None, {}),
            ("POST", "/payments",
             {"invoiceId": invoice, "amount": 1, "method": "SIMULATED_CASH"},
             {"Idempotency-Key": str(uuid.uuid4())}),
            ("POST", "/uploads",
             {"requestId": request, "kind": "REPORT", "fileName": "a.png",
              "contentType": "image/png"}, {}),
            ("POST", f"/uploads/{state.web_attachment}/confirmation", {"requestId": request}, {}),
        ),
    }


def hidden(client, method: str, path: str, body=None, headers=None) -> dict:
    return client.rejected(method, path, 404, body, headers)


def foreign_resources(context: SmokeContext) -> str:
    state = needs(context, "lease", "current_invoice", "payments", "web_request", "web_attachment",
                  "bot_request")
    tenant = temporary_portal(context, "inquilinos")
    owner = temporary_portal(context, "propietarios")
    plan = attempts(state)
    checked = 0
    for client in (tenant, owner):
        for path in plan["reads"]:
            foreign = hidden(client, "GET", path)
            missing = path.replace(path.split("/")[2], str(uuid.uuid4()))
            expect(stable(foreign) == stable(hidden(client, "GET", missing)),
                   f"{client.user}: el 404 de {path} se distingue del de un recurso inexistente")
            checked += 1
        for collection in ("/leases", "/invoices", "/maintenance-requests"):
            expect(client.items(collection) == [], f"{client.user} ve elementos ajenos en {collection}")
            checked += 1
    for method, path, body, headers in plan["writes"]:
        hidden(tenant, method, path, body, headers)
        checked += 1
    technician = portal(context, TECHNICIAN_DEMO)
    unassigned = f"/maintenance-requests/{state.bot_request['id']}"
    hidden(technician, "GET", unassigned)
    hidden(technician, "POST", f"{unassigned}/start")
    technician.rejected("GET", f"/leases/{state.lease['id']}", 403)
    portal(context, TENANT_DEMO).rejected(
        "POST", f"/maintenance-requests/{state.web_request['id']}/start", 403)
    untouched = portal(context, TENANT_DEMO).get(f"/invoices/{state.current_invoice['id']}")
    expect(len(untouched["payments"]) == 1, "un intento ajeno cambió la cuenta")
    return (f"{checked + 4} intentos ajenos de un inquilino y un propietario temporales y del técnico "
            "responden 404 igual que un id inexistente; el grupo equivocado recibe 403")
