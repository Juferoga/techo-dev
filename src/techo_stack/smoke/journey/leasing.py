from __future__ import annotations

import datetime
import random
from dataclasses import dataclass

from techo_stack.smoke.context import ADMIN, SmokeContext
from techo_stack.smoke.journey.api import download, upload
from techo_stack.smoke.journey.images import small_pdf, unique_png
from techo_stack.smoke.journey.mailbox import remember
from techo_stack.smoke.journey.prerequisites import require_services
from techo_stack.smoke.journey.sessions import (
    OWNER_DEMO, TECHNICIAN_DEMO, TENANT_DEMO, admin, portal,
)
from techo_stack.smoke.journey.state import journey, needs
from techo_stack.smoke.outcome import expect
from techo_stack.smoke.web import send

BOGOTA = datetime.timezone(datetime.timedelta(hours=-5))
LATEST_PAYMENT_DAY = 28
REMINDER_OFFSETS = (2, 3, 4, 5, 1, 0)
MAILBOXES = tuple(f"{name}@techo.test" for name in (TENANT_DEMO, OWNER_DEMO, TECHNICIAN_DEMO))


def today() -> datetime.date:
    return datetime.datetime.now(BOGOTA).date()


def previous_month(day: datetime.date) -> datetime.date:
    return (day.replace(day=1) - datetime.timedelta(days=1)).replace(day=1)


def period(day: datetime.date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


@dataclass(frozen=True)
class Schedule:
    payment_day: int
    due: datetime.date
    overdue_period: str
    reminder_period: str
    lease_start: datetime.date


def schedule(day: datetime.date) -> Schedule:
    for offset in REMINDER_OFFSETS:
        due = day + datetime.timedelta(days=offset)
        if due.day <= LATEST_PAYMENT_DAY:
            break
    start = previous_month(due)
    return Schedule(due.day, due, period(start), period(due), start)


def formatted_money(amount: int) -> str:
    return "$" + f"{amount:,}".replace(",", ".")


def lease_activation(context: SmokeContext) -> str:
    require_services(context)
    state = journey(context)
    for address in MAILBOXES:
        remember(state, address)
    console = admin(context)
    state.rent = 600000 + random.randrange(1000, 99999)
    state.building = console.post("/buildings", {
        "ownerUserId": OWNER_DEMO, "name": f"Edificio Smoke {state.tag}",
        "address": "Calle Inventada 12 34", "city": "Bogotá", "campus": "INGENIERIA",
    })
    unit = console.post("/units", {
        "buildingId": state.building["id"], "code": f"S-{state.tag}", "type": "STUDIO",
        "areaM2": 28.5, "bedrooms": 1, "baseRent": state.rent,
    })
    expect(unit["status"] == "AVAILABLE" and unit["ownerUserId"] == OWNER_DEMO,
           f"unidad nueva inesperada: {unit}")
    state.unit = unit
    plan = schedule(today())
    state.schedule = plan
    start = plan.lease_start
    draft = console.post("/leases", {
        "unitId": unit["id"], "tenantUserId": TENANT_DEMO, "rentAmount": state.rent,
        "paymentDay": plan.payment_day, "startDate": start.isoformat(),
        "endDate": start.replace(year=start.year + 1).isoformat(),
        "guarantors": [{"fullName": "Persona Ficticia", "documentNumber": "0000000000",
                        "phone": "3000000000", "email": "codeudor@techo.test"}],
    })
    expect(draft["status"] == "DRAFT", f"el contrato nuevo no quedó en borrador: {draft['status']}")
    active = console.post(f"/leases/{draft['id']}/activation", statuses=(200,))
    expect(active["status"] == "ACTIVE", f"el contrato no quedó activo: {active['status']}")
    state.lease = active
    context.add_cleanup(lambda: terminate_lease(console, active["id"]))
    leased = console.get(f"/units/{unit['id']}")
    expect(leased["status"] == "LEASED", f"la unidad no quedó arrendada: {leased['status']}")
    console.rejected("POST", f"/leases/{draft['id']}/activation", 409)
    for name in (TENANT_DEMO, OWNER_DEMO):
        client = portal(context, name)
        seen = client.get(f"/leases/{active['id']}")
        expect(seen["tenantUserId"] == TENANT_DEMO and seen["ownerUserId"] == OWNER_DEMO,
               f"{name} ve un contrato inesperado: {seen}")
        listed = [lease["id"] for lease in client.items("/leases")]
        expect(active["id"] in listed, f"el contrato no aparece en la lista de {name}")
    return (f"edificio, unidad {unit['code']} y contrato activo; inquilino y propietario lo ven; "
            f"{state.totp_origin}")


def terminate_lease(console, lease_id: str) -> None:
    if console.get(f"/leases/{lease_id}")["status"] == "ACTIVE":
        console.post(f"/leases/{lease_id}/termination", {"reason": "Fin de la prueba automática"},
                     statuses=(200,))


def unit_files(context: SmokeContext) -> str:
    state = needs(context, "unit", "lease")
    console = admin(context)
    unit_id, lease_id = state.unit["id"], state.lease["id"]
    photo = unique_png(f"unidad-{state.tag}")
    ticket = console.post(f"/units/{unit_id}/photos/upload-url",
                          {"fileName": "fachada.png", "contentType": "image/png"}, statuses=(200,))
    upload(context, ticket["uploadUrl"], "image/png", photo, ADMIN)
    saved = console.post(f"/units/{unit_id}/photos",
                         {"objectKey": ticket["objectKey"], "contentType": "image/png"})
    expect(download(context, saved["url"]) == photo, "la foto descargada no coincide con la subida")
    console.delete(f"/units/{unit_id}/photos/{saved['id']}")
    gone = send("GET", saved["url"], ca_file=context.ca_file)
    expect(gone.status == 404, f"la foto borrada sigue en el almacenamiento ({gone.status})")
    document = small_pdf(f"contrato-{state.tag}")
    ticket = console.post(f"/leases/{lease_id}/documents/upload-url",
                          {"fileName": "contrato.pdf", "contentType": "application/pdf"},
                          statuses=(200,))
    upload(context, ticket["uploadUrl"], "application/pdf", document, ADMIN)
    saved = console.post(f"/leases/{lease_id}/documents",
                         {"kind": "CONTRACT", "objectKey": ticket["objectKey"],
                          "fileName": "contrato.pdf"})
    link = console.get(f"/leases/{lease_id}/documents/{saved['id']}/download-url")
    expect(download(context, link["url"]) == document, "el PDF descargado no coincide con el subido")
    return "foto de unidad (subir, ver, borrar) y PDF del contrato (subir, descargar) por files.techo.localhost"
