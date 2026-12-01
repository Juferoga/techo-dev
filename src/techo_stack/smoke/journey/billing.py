from __future__ import annotations

import json
import uuid

from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.journey.api import evidence
from techo_stack.smoke.journey.sessions import OWNER_DEMO, TENANT_DEMO, admin, portal
from techo_stack.smoke.journey.state import needs
from techo_stack.smoke.outcome import expect

METHOD = "SIMULATED_TRANSFER"


def invoice_of(invoices: list, lease_id: str, wanted: str) -> dict:
    found = [item for item in invoices if item["leaseId"] == lease_id and item["period"] == wanted]
    expect(len(found) == 1, f"se esperaba una cuenta del periodo {wanted} y hay {len(found)}")
    return found[0]


def settle(client, lease_id: str) -> None:
    for invoice in client.items("/invoices"):
        if invoice["leaseId"] == lease_id and invoice["pendingAmount"] > 0:
            client.expect_status(
                "POST", "/payments", (200, 201),
                {"invoiceId": invoice["id"], "amount": invoice["pendingAmount"], "method": METHOD},
                {"Idempotency-Key": str(uuid.uuid4())})


def invoice_generation(context: SmokeContext) -> str:
    state = needs(context, "lease", "schedule")
    console = admin(context)
    tenant = portal(context, TENANT_DEMO)
    lease_id = state.lease["id"]
    current, previous = state.schedule.reminder_period, state.schedule.overdue_period
    context.add_cleanup(lambda: settle(tenant, lease_id))
    for wanted in (previous, current):
        result = console.post("/invoices/generation", {"period": wanted}, statuses=(200,))
        expect(result["created"] >= 1, f"generar {wanted} no creó cuentas: {result}")
        again = console.post("/invoices/generation", {"period": wanted}, statuses=(200,))
        expect(again["created"] == 0, f"repetir {wanted} duplicó cuentas: {again}")
    invoices = console.items(f"/invoices?leaseId={lease_id}")
    expect(len(invoices) == 2, f"el contrato debía tener 2 cuentas y tiene {len(invoices)}")
    evaluated = console.post("/invoices/overdue-evaluation", {}, statuses=(200,))
    expect(evaluated["overdue"] >= 1, f"la evaluación de mora no marcó cuentas: {evaluated}")
    mine = tenant.items("/invoices")
    state.current_invoice = invoice_of(mine, lease_id, current)
    state.overdue_invoice = invoice_of(mine, lease_id, previous)
    expect(state.overdue_invoice["status"] == "OVERDUE",
           f"la cuenta vencida no quedó en mora: {state.overdue_invoice}")
    detail = tenant.get(f"/invoices/{state.current_invoice['id']}")
    rent = [item["amount"] for item in detail["items"] if item["concept"] == "RENT"]
    expect(rent == [state.rent], f"el ítem de canon no coincide: {detail['items']}")
    owner = portal(context, OWNER_DEMO)
    expect(owner.get(f"/invoices/{state.current_invoice['id']}")["ownerUserId"] == OWNER_DEMO,
           "el propietario no ve la cuenta de su contrato")
    summary = console.get("/dashboard")
    expect(summary["units"]["leased"] >= 1 and summary["overdue"]["count"] >= 1,
           f"el tablero de administración no refleja el contrato ni la mora: {summary}")
    return (f"cuentas de {previous} y {current} sin duplicados, una en mora; "
            "inquilino y propietario las ven")


def pay(client, body: dict, key: str):
    return client.call("POST", "/payments", body, {"Idempotency-Key": key})


def idempotent_payment(context: SmokeContext) -> str:
    state = needs(context, "current_invoice", "overdue_invoice")
    tenant = portal(context, TENANT_DEMO)
    invoice = state.current_invoice
    body = {"invoiceId": invoice["id"], "amount": invoice["pendingAmount"], "method": METHOD}
    tenant.rejected("POST", "/payments", 400, body)
    key = str(uuid.uuid4())
    first = pay(tenant, body, key)
    url = f"{tenant.base}/api/payments"
    expect(first.status in (200, 201), "el pago falló: " + evidence("POST", url, body, first))
    paid = first.json()
    expect(paid["invoice"]["status"] == "PAID" and paid["invoice"]["pendingAmount"] == 0,
           f"la cuenta no quedó pagada: {paid['invoice']}")
    state.payments.append(paid)
    repeated = pay(tenant, body, key)
    expect(repeated.status == first.status and repeated.json() == paid,
           f"repetir con la misma llave cambió la respuesta: primera {first.status} "
           f"{json.dumps(paid)} y repetida {repeated.status} {repeated.text[:500]}")
    changed = dict(body, amount=body["amount"] - 1)
    tenant.rejected("POST", "/payments", 422, changed, {"Idempotency-Key": key})
    tenant.rejected("POST", "/payments", 422, body, {"Idempotency-Key": str(uuid.uuid4())})
    detail = tenant.get(f"/invoices/{invoice['id']}")
    expect(len(detail["payments"]) == 1 and detail["paidAmount"] == body["amount"],
           f"la cuenta registra más de un pago: {detail}")
    late = tenant.get(f"/invoices/{state.overdue_invoice['id']}")
    second = tenant.post("/payments",
                         {"invoiceId": late["id"], "amount": late["pendingAmount"], "method": METHOD},
                         headers={"Idempotency-Key": str(uuid.uuid4())})
    expect(second["invoice"]["status"] == "PAID", f"la cuenta en mora no quedó pagada: {second}")
    state.payments.append(second)
    return ("sin llave 400, repetir devuelve la misma respuesta con un solo pago, otra cifra con la "
            "misma llave 422, sobrepago 422; también se pagó la cuenta en mora")

