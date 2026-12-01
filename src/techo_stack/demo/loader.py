from __future__ import annotations

import datetime
import re
import uuid
from typing import Callable, Dict, List

from techo_stack.smoke import postgres
from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.directory import Directory, TemporaryUser, create_directory_entry, finish_directory_entry
from techo_stack.smoke.journey.images import unique_png
from techo_stack.smoke.journey.leasing import period, today
from techo_stack.smoke.journey.prerequisites import require_services
from techo_stack.smoke.journey.repairs import attach
from techo_stack.smoke.journey.sessions import admin, portal
from techo_stack.smoke.outcome import CheckFailed, expect

PAYMENT_METHOD = "SIMULATED_TRANSFER"
IDENTIFIER = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def months_back(day: datetime.date, months: int) -> datetime.date:
    index = day.year * 12 + (day.month - 1) - months
    return datetime.date(index // 12, index % 12 + 1, 1)


def periods_since(day: datetime.date, months: int) -> List[str]:
    return [period(months_back(day, back)) for back in range(months, -1, -1)]


def name_parts(full_name: str) -> tuple:
    parts = full_name.split()
    return parts[0], " ".join(parts[1:]) or parts[0]


def ensure_people(context: SmokeContext, people: List[dict]) -> int:
    directory = Directory(context)
    known = {user["id"] for user in directory.users()}
    created = 0
    for person in people:
        if person["userId"] in known:
            continue
        first, last = name_parts(person["fullName"])
        user = TemporaryUser(person["userId"], context.value("DEMO_USER_PASSWORD"), person["email"],
                             person["fullName"], (person["group"],))
        create_directory_entry(directory, user, first, last)
        finish_directory_entry(context, directory, user)
        created += 1
    return created


def ensure_buildings(console, dataset: dict) -> Dict[str, dict]:
    existing = {item["name"]: item for item in console.items("/buildings")}
    found = {}
    for building in dataset["buildings"]:
        found[building["code"]] = existing.get(building["name"]) or console.post("/buildings", {
            "ownerUserId": building["ownerUserId"], "name": building["name"],
            "address": building["address"], "city": "Bogotá", "campus": building["campus"],
        })
    return found


def ensure_units(console, dataset: dict, buildings: Dict[str, dict]) -> Dict[str, dict]:
    existing = {(item["buildingId"], item["code"]): item for item in console.items("/units")}
    found = {}
    for unit in dataset["units"]:
        building = buildings[unit["buildingCode"]]
        current = existing.get((building["id"], unit["code"]))
        if current is None:
            current = console.post("/units", {
                "buildingId": building["id"], "code": unit["code"], "type": unit["type"],
                "areaM2": unit["areaSqm"], "bedrooms": unit["bedrooms"], "baseRent": unit["monthlyRent"],
            })
            if unit["status"] == "UNDER_REPAIR":
                current = console.put(f"/units/{current['id']}/status",
                                      {"status": "UNDER_REPAIR", "version": current["version"]})
        found[unit["code"]] = current
    return found


def ensure_leases(console, dataset: dict, units: Dict[str, dict], day: datetime.date) -> Dict[str, dict]:
    active = {item["unitId"]: item for item in console.items("/leases?status=ACTIVE")}
    found = {}
    for lease in dataset["leases"]:
        unit = units[lease["unitCode"]]
        current = active.get(unit["id"])
        if current is None:
            start = months_back(day, lease["startMonthsAgo"])
            draft = console.post("/leases", {
                "unitId": unit["id"], "tenantUserId": lease["tenantUserId"],
                "rentAmount": lease["monthlyRent"], "paymentDay": lease["paymentDay"],
                "startDate": start.isoformat(), "endDate": start.replace(year=start.year + 1).isoformat(),
                "guarantors": [{"fullName": lease["guarantorName"], "documentNumber": "9910000000",
                                "phone": "3000000000", "email": "codeudor.demo@techo.test"}],
            })
            current = console.post(f"/leases/{draft['id']}/activation", statuses=(200,))
        found[lease["unitCode"]] = current
    return found


def settle_amount(profile: str, invoice: dict, oldest: bool, current_period: str) -> int:
    if invoice["pendingAmount"] <= 0 or invoice["paidAmount"] > 0 or invoice["period"] >= current_period:
        return 0
    if profile == "UP_TO_DATE":
        return invoice["pendingAmount"]
    if profile == "PARTIAL" and oldest:
        return invoice["pendingAmount"] // 2
    return 0


def bill_leases(context: SmokeContext, console, dataset: dict, leases: Dict[str, dict],
                day: datetime.date) -> Dict[str, int]:
    months = max(item["startMonthsAgo"] for item in dataset["leases"])
    generated = 0
    for wanted in periods_since(day, months):
        generated += console.post("/invoices/generation", {"period": wanted}, statuses=(200,))["created"]
    console.post("/invoices/overdue-evaluation", {}, statuses=(200,))
    payments = 0
    for lease in dataset["leases"]:
        invoices = sorted(console.items(f"/invoices?leaseId={leases[lease['unitCode']]['id']}"),
                          key=lambda item: item["period"])
        tenant = portal(context, lease["tenantUserId"])
        for position, invoice in enumerate(invoices):
            amount = settle_amount(lease["paymentProfile"], invoice, position == 0, period(day))
            if amount > 0:
                tenant.post("/payments", {"invoiceId": invoice["id"], "amount": amount,
                                          "method": PAYMENT_METHOD},
                            headers={"Idempotency-Key": str(uuid.uuid4())})
                payments += 1
    console.post("/invoices/overdue-evaluation", {}, statuses=(200,))
    return {"invoices": generated, "payments": payments}


def advance_request(context: SmokeContext, console, request: dict, created: dict) -> None:
    path = f"/maintenance-requests/{created['id']}"
    tenant = portal(context, request["tenantUserId"])
    status = request["targetStatus"]
    if status == "CANCELLED":
        tenant.delete(path)
        return
    if status == "OPEN":
        return
    console.post(f"{path}/assignment", {"technicianUserId": request["technicianUserId"]}, statuses=(200,))
    if status == "ASSIGNED":
        return
    technician = portal(context, request["technicianUserId"])
    technician.post(f"{path}/start", statuses=(200,))
    if status == "IN_PROGRESS":
        return
    attach(context, technician, created["id"], "EVIDENCE", unique_png(f"demo-{created['id']}"))
    technician.post(f"{path}/closure", {"closingNotes": "Trabajo terminado en la demostración"},
                    statuses=(200,))


def backdate(context: SmokeContext, stamps: List[tuple]) -> None:
    statements = []
    for identifier, hours in stamps:
        expect(IDENTIFIER.fullmatch(identifier) and isinstance(hours, int), f"solicitud inesperada {identifier}")
        statements.append(
            f"update maintenance.requests set created_at = coalesce(closed_at, now()) - "
            f"make_interval(hours => {hours}) where id = '{identifier}';"
            f"update maintenance.status_history set changed_at = "
            f"(select created_at from maintenance.requests where id = '{identifier}') "
            f"where request_id = '{identifier}' and to_status = 'OPEN';")
    if statements:
        result = postgres.query(context, *_owner(context), "begin;" + "".join(statements) + "commit;")
        if result.returncode != 0:
            raise CheckFailed("no se ajustaron las fechas de las solicitudes: "
                              + result.stderr.decode("utf-8", "replace").strip()[:300])


def _owner(context: SmokeContext) -> tuple:
    user, secret = postgres.OWNER
    return user, context.value(secret)


def run_maintenance(context: SmokeContext, console, dataset: dict, leases: Dict[str, dict]) -> int:
    stamps = []
    for request in dataset["maintenanceRequests"]:
        tenant = portal(context, request["tenantUserId"])
        if any(item["description"] == request["description"] for item in tenant.items("/maintenance-requests")):
            continue
        created = tenant.post("/maintenance-requests", {
            "leaseId": leases[request["unitCode"]]["id"], "category": request["category"],
            "priority": request["priority"], "description": request["description"],
        })
        advance_request(context, console, request, created)
        stamps.append((created["id"], request["hoursOpen"]))
    backdate(context, stamps)
    return len(stamps)


def load_demo(context: SmokeContext, dataset: dict, write: Callable[[str], None] = print,
              day: datetime.date = None) -> None:
    require_services(context)
    day = day or today()
    write(f"Personas nuevas en el directorio: {ensure_people(context, dataset['people'])}")
    console = admin(context)
    buildings = ensure_buildings(console, dataset)
    units = ensure_units(console, dataset, buildings)
    leases = ensure_leases(console, dataset, units, day)
    write(f"Edificios: {len(buildings)}, unidades: {len(units)}, contratos activos: {len(leases)}")
    billed = bill_leases(context, console, dataset, leases, day)
    write(f"Cuentas nuevas: {billed['invoices']}, pagos nuevos: {billed['payments']}")
    write(f"Solicitudes de mantenimiento nuevas: {run_maintenance(context, console, dataset, leases)}")
