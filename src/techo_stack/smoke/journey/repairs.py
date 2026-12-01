from __future__ import annotations

from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.journey.api import download, upload
from techo_stack.smoke.journey.images import unique_png
from techo_stack.smoke.journey.sessions import (
    OWNER_DEMO, TECHNICIAN_DEMO, TENANT_DEMO, admin, portal,
)
from techo_stack.smoke.journey.state import needs
from techo_stack.smoke.outcome import expect


def attach(context: SmokeContext, client, request_id: str, kind: str, content: bytes) -> str:
    ticket = client.post("/uploads", {"requestId": request_id, "kind": kind,
                                      "fileName": f"{kind.lower()}.png", "contentType": "image/png"})
    upload(context, ticket["uploadUrl"], "image/png", content)
    confirmed = client.post(f"/uploads/{ticket['attachmentId']}/confirmation",
                            {"requestId": request_id}, statuses=(200,))
    expect(confirmed["id"] == ticket["attachmentId"] and confirmed["kind"] == kind,
           f"confirmación inesperada: {confirmed}")
    expect(download(context, confirmed["url"]) == content,
           "la foto descargada no coincide con la subida")
    return ticket["attachmentId"]


def cancel_if_open(tenant, request_id: str) -> None:
    if tenant.get(f"/maintenance-requests/{request_id}")["status"] in ("OPEN", "ASSIGNED"):
        tenant.delete(f"/maintenance-requests/{request_id}")


def open_with_photo(context: SmokeContext) -> str:
    state = needs(context, "lease")
    tenant = portal(context, TENANT_DEMO)
    created = tenant.post("/maintenance-requests", {
        "leaseId": state.lease["id"], "category": "ELECTRICAL", "priority": "HIGH",
        "description": f"Toma sin corriente en la prueba {state.tag}",
    })
    context.add_cleanup(lambda: cancel_if_open(tenant, created["id"]))
    expect(created["status"] == "OPEN" and created["channel"] == "web"
           and created["tenantUserId"] == TENANT_DEMO, f"solicitud inesperada: {created}")
    state.web_request = created
    state.web_attachment = attach(context, tenant, created["id"], "REPORT",
                                  unique_png(f"reporte-{state.tag}"))
    detail = tenant.get(f"/maintenance-requests/{created['id']}")
    expect([item["id"] for item in detail["attachments"]] == [state.web_attachment],
           f"el detalle no muestra la foto confirmada: {detail['attachments']}")
    return "solicitud abierta con foto subida, confirmada y descargada por files.techo.localhost"


def assign_start_close(context: SmokeContext) -> str:
    state = needs(context, "web_request", "web_attachment")
    request_id = state.web_request["id"]
    path = f"/maintenance-requests/{request_id}"
    console = admin(context)
    technicians = [user["userId"] for user in console.items("/users?group=tecnicos")]
    expect(TECHNICIAN_DEMO in technicians, f"tecnico.demo no aparece en GET /users: {technicians}")
    photo = console.get(path)["attachments"][0]
    expect(download(context, photo["url"]), "administración no puede descargar la foto")
    assigned = console.post(f"{path}/assignment", {"technicianUserId": TECHNICIAN_DEMO},
                            statuses=(200,))
    expect(assigned["status"] == "ASSIGNED" and assigned["technicianUserId"] == TECHNICIAN_DEMO,
           f"asignación inesperada: {assigned}")
    technician = portal(context, TECHNICIAN_DEMO)
    expect(request_id in [item["id"] for item in technician.items("/maintenance-requests")],
           "el técnico no ve la solicitud asignada")
    home = technician.get("/home")
    expect(request_id in [item["id"] for item in home["openRequests"]],
           f"la solicitud no aparece en el inicio del técnico: {home}")
    started = technician.post(f"{path}/start", statuses=(200,))
    expect(started["status"] == "IN_PROGRESS", f"no quedó en curso: {started['status']}")
    technician.rejected("POST", f"{path}/start", 409)
    technician.rejected("POST", f"{path}/closure", 422, {"closingNotes": "Sin evidencia todavía"})
    attach(context, technician, request_id, "EVIDENCE", unique_png(f"evidencia-{state.tag}"))
    closed = technician.post(f"{path}/closure", {"closingNotes": "Se cambió la toma de prueba"},
                             statuses=(200,))
    expect(closed["status"] == "CLOSED" and closed.get("closedAt"), f"no quedó cerrada: {closed}")
    final = portal(context, TENANT_DEMO).get(path)
    kinds = sorted(item["kind"] for item in final["attachments"])
    steps = [entry["toStatus"] for entry in final["history"]]
    expect(kinds == ["EVIDENCE", "REPORT"], f"adjuntos finales inesperados: {kinds}")
    expect(steps == ["OPEN", "ASSIGNED", "IN_PROGRESS", "CLOSED"], f"historial inesperado: {steps}")
    expect(portal(context, OWNER_DEMO).get(path)["status"] == "CLOSED",
           "el propietario no ve la solicitud cerrada")
    return ("admin asigna a tecnico.demo, el técnico inicia, no cierra sin evidencia, la sube y "
            "cierra; historial completo")
