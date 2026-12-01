from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import List

from faker import Faker

CAMPUSES = (
    ("MACARENA", "Carrera 3 No. 26A-00 (ficticio)", "Chapinero"),
    ("INGENIERIA", "Carrera 7 No. 40B-00 (ficticio)", "Teusaquillo"),
    ("TECNOLOGICA", "Calle 68D Bis A Sur No. 49F-00 (ficticio)", "Ciudad Bolívar"),
    ("VIVERO", "Carrera 5 Este No. 15-00 (ficticio)", "La Candelaria"),
    ("BOSA", "Carrera 87 No. 49-00 Sur (ficticio)", "Bosa"),
    ("ASAB", "Calle 13 No. 31-00 (ficticio)", "Puente Aranda"),
)

UNIT_TYPES = (("ROOM", 1), ("STUDIO", 1), ("APARTMENT", 2))
SPARE_UNIT_STATUSES = ("AVAILABLE", "UNDER_REPAIR")
CATEGORIES = ("PLUMBING", "ELECTRICAL", "APPLIANCE", "STRUCTURE", "OTHER")
PRIORITIES = ("LOW", "MEDIUM", "HIGH")
PAYMENT_PROFILES = ("UP_TO_DATE", "DELINQUENT", "PARTIAL", "DELINQUENT", "UP_TO_DATE")
LEASE_START_MONTHS_AGO = 3
PAYMENT_DAY = 5
REQUEST_PLAN = (
    ("OPEN", 6),
    ("OPEN", 50),
    ("ASSIGNED", 20),
    ("IN_PROGRESS", 28),
    ("CLOSED", 4),
    ("CLOSED", 30),
    ("CLOSED", 120),
    ("CANCELLED", 10),
)


@dataclass(frozen=True)
class DemoPerson:
    userId: str
    fullName: str
    email: str
    documentNumber: str
    phone: str
    group: str


@dataclass(frozen=True)
class DemoBuilding:
    code: str
    name: str
    campus: str
    neighborhood: str
    address: str
    ownerUserId: str


@dataclass(frozen=True)
class DemoUnit:
    buildingCode: str
    code: str
    type: str
    bedrooms: int
    floor: int
    areaSqm: int
    monthlyRent: int
    status: str


@dataclass(frozen=True)
class DemoLease:
    unitCode: str
    tenantUserId: str
    ownerUserId: str
    startMonthsAgo: int
    paymentDay: int
    monthlyRent: int
    paymentProfile: str
    guarantorName: str


@dataclass(frozen=True)
class DemoMaintenanceRequest:
    unitCode: str
    tenantUserId: str
    technicianUserId: str
    category: str
    priority: str
    description: str
    targetStatus: str
    hoursOpen: int


def build_demo_dataset(seed: int = 20261201, count: int = 5) -> dict:
    fake = Faker("es_CO")
    fake.seed_instance(seed)

    owners: List[DemoPerson] = []
    tenants: List[DemoPerson] = []
    technicians: List[DemoPerson] = []

    for index in range(1, count + 1):
        owners.append(_person(fake, "propietario", index, "propietarios"))
        tenants.append(_person(fake, "inquilino", index, "inquilinos"))
    for index in range(1, 3):
        technicians.append(_person(fake, "tecnico", index, "tecnicos"))

    buildings: List[DemoBuilding] = []
    units: List[DemoUnit] = []
    leases: List[DemoLease] = []
    requests: List[DemoMaintenanceRequest] = []

    for index in range(count):
        campus, address, neighborhood = CAMPUSES[index % len(CAMPUSES)]
        b_code = f"ED-{index + 1:02d}"
        buildings.append(DemoBuilding(
            code=b_code,
            name=f"Residencia {fake.last_name()} {neighborhood}",
            campus=campus,
            neighborhood=neighborhood,
            address=address,
            ownerUserId=owners[index].userId,
        ))
        unit_type, bedrooms = UNIT_TYPES[index % len(UNIT_TYPES)]
        unit_code = f"{b_code}-101"
        rent = 900000 + (index * 150000)
        units.append(DemoUnit(
            buildingCode=b_code,
            code=unit_code,
            type=unit_type,
            bedrooms=bedrooms,
            floor=(index % 4) + 1,
            areaSqm=28 + (index * 4),
            monthlyRent=rent,
            status="LEASED",
        ))
        units.append(DemoUnit(
            buildingCode=b_code,
            code=f"{b_code}-102",
            type="ROOM",
            bedrooms=1,
            floor=(index % 4) + 1,
            areaSqm=16 + index,
            monthlyRent=600000 + (index * 50000),
            status=SPARE_UNIT_STATUSES[index % len(SPARE_UNIT_STATUSES)],
        ))
        leases.append(DemoLease(
            unitCode=unit_code,
            tenantUserId=tenants[index].userId,
            ownerUserId=owners[index].userId,
            startMonthsAgo=LEASE_START_MONTHS_AGO,
            paymentDay=PAYMENT_DAY,
            monthlyRent=rent,
            paymentProfile=PAYMENT_PROFILES[index % len(PAYMENT_PROFILES)],
            guarantorName=fake.name(),
        ))

    for position, (status, hours_open) in enumerate(REQUEST_PLAN):
        lease = leases[position % len(leases)]
        requests.append(DemoMaintenanceRequest(
            unitCode=lease.unitCode,
            tenantUserId=lease.tenantUserId,
            technicianUserId=technicians[position % len(technicians)].userId,
            category=CATEGORIES[position % len(CATEGORIES)],
            priority=PRIORITIES[position % len(PRIORITIES)],
            description=f"{fake.sentence(nb_words=8).rstrip('.')} (demo {position + 1:02d})",
            targetStatus=status,
            hoursOpen=hours_open,
        ))

    return {
        "seed": seed,
        "people": [asdict(item) for item in owners + tenants + technicians],
        "buildings": [asdict(item) for item in buildings],
        "units": [asdict(item) for item in units],
        "leases": [asdict(item) for item in leases],
        "maintenanceRequests": [asdict(item) for item in requests],
    }


def _person(fake: Faker, prefix: str, index: int, group: str) -> DemoPerson:
    uid = f"{prefix}.demo.{index:02d}"
    return DemoPerson(
        userId=uid,
        fullName=fake.name(),
        email=f"{uid}@techo.test",
        documentNumber=f"99000{index:05d}",
        phone=f"300000{index:04d}",
        group=group,
    )


def render_json(seed: int = 20261201, count: int = 5) -> str:
    return json.dumps(build_demo_dataset(seed=seed, count=count), ensure_ascii=False, indent=2)
