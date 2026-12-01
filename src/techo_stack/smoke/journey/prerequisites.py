from __future__ import annotations

from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.outcome import CheckSkipped

APPLICATION_SERVICES = (
    "contracts", "payments", "maintenance", "portal-api", "admin-api", "web", "admin", "bot",
    "notifications", "receipts", "reminders",
)
JOURNEY_SERVICES = (
    "contracts", "payments", "maintenance", "portal-api", "admin-api", "web", "admin", "bot",
    "notifications",
)


def require_services(context: SmokeContext, names=JOURNEY_SERVICES) -> None:
    missing = sorted(set(names) - set(context.running_services()))
    if missing:
        raise CheckSkipped(f"faltan servicios ({', '.join(missing)}); levanta todos los perfiles")
