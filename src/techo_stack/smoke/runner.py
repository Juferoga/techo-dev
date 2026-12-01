from __future__ import annotations

from typing import Callable, List, Sequence, Tuple

from techo_stack.compose import Compose
from techo_stack.settings import Settings
from techo_stack.smoke import (
    containers, directory, gateway, identity, observability, postgres, queues, storage,
)
from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.journey import (
    access, applications, billing, chat, delivery, leasing, repairs, saga,
)
from techo_stack.smoke.outcome import CheckSkipped

Check = Tuple[str, str, Callable]

CHECKS: Tuple[Check, ...] = (
    ("contenedores", "todos sanos", containers.all_healthy),
    ("contenedores", "puertos, memoria, logs y montajes", containers.runtime_isolation),
    ("postgres", "base y esquemas", postgres.layout),
    ("postgres", "permisos por usuario", postgres.permissions),
    ("lldap", "directorio de juguete", directory.toy_directory),
    ("lldap", "arranque idempotente", directory.idempotent_bootstrap),
    ("authelia", "descubrimiento OIDC", identity.discovery),
    ("authelia", "usuarios demo y cookie", identity.demo_logins),
    ("authelia", "un factor y dos factores", identity.factor_policies),
    ("authelia", "admin solo para el grupo admins", identity.admin_requires_group),
    ("authelia", "TOTP con correo en Mailpit", identity.second_factor),
    ("authelia", "dos factores sin grupo admins", identity.outsider_with_second_factor),
    ("authelia", "cliente OIDC alb-portal", identity.portal_load_balancer_client),
    ("authelia", "cliente OIDC alb-admin", identity.admin_load_balancer_client),
    ("caddy", "redirección a HTTPS", gateway.redirect_to_https),
    ("caddy", "aplicaciones pendientes", gateway.pending_applications),
    ("caddy", "cabeceras de identidad con eco", gateway.identity_headers),
    ("caddy", "rutas internas cerradas desde fuera", gateway.closed_internal_routes),
    ("caddy", "identidad contra las APIs reales", gateway.identity_against_real_apis),
    ("colas", "colas y DLQ declaradas", queues.declared_queues),
    ("colas", "envío y recepción", queues.round_trip),
    ("colas", "reenvío a DLQ", queues.dead_letter_redrive),
    ("s3", "bucket y credenciales", storage.access_control),
    ("s3", "URL prefirmada interna", storage.internal_presigned),
    ("s3", "URL prefirmada por Caddy", storage.browser_presigned),
    ("recorrido", "aplicaciones y sesiones", applications.applications_and_sessions),
    ("recorrido", "edificio, unidad y contrato activo", leasing.lease_activation),
    ("recorrido", "archivos de unidad y contrato", leasing.unit_files),
    ("recorrido", "cuentas de cobro y mora", billing.invoice_generation),
    ("recorrido", "bot: vínculo y saldo", chat.link_and_balance),
    ("recorrido", "recordatorio de cobro", saga.reminder_dispatch),
    ("recorrido", "pago idempotente", billing.idempotent_payment),
    ("recorrido", "solicitud con foto", repairs.open_with_photo),
    ("recorrido", "asignar, iniciar y cerrar", repairs.assign_start_close),
    ("recorrido", "bot: solicitud con foto", chat.bot_request),
    ("recorrido", "recursos ajenos", access.foreign_resources),
    ("recorrido", "recibo listo y PDF", saga.receipt_ready),
    ("recorrido", "correo por cada evento", delivery.mail_per_event),
    ("recorrido", "avisos por el bot", delivery.chat_notifications),
    ("recorrido", "cola de notificaciones limpia", delivery.clean_queues),
    ("observabilidad", "targets de Prometheus", observability.prometheus_targets),
    ("observabilidad", "logs en Loki", observability.logs_reach_loki),
    ("grafana", "fuentes de datos y tablero", observability.grafana_provisioning),
    ("grafana", "tableros de negocio con datos", observability.business_dashboards),
    ("grafana", "resolución y certificado interno", observability.grafana_trusts_proxy),
    ("grafana", "login OIDC", observability.grafana_login),
)


def select(checks: Sequence[Check], groups: Sequence[str]) -> List[Check]:
    if not groups:
        return list(checks)
    return [check for check in checks if check[0] in groups]


def execute(context, checks: Sequence[Check], write=print) -> int:
    passed = failed = skipped = 0
    try:
        for group, name, function in checks:
            try:
                detail = function(context)
                passed += 1
                write(f"OK       {group}: {name}. {detail}")
            except CheckSkipped as reason:
                skipped += 1
                write(f"OMITIDA  {group}: {name}. {reason}")
            except Exception as error:
                failed += 1
                write(f"FALLA    {group}: {name}. {type(error).__name__}: {error}")
    finally:
        problems = context.clean_up()
        for problem in problems:
            failed += 1
            write(f"FALLA    limpieza. {problem}")
    write(f"Resultado: {passed} correctas, {failed} con falla, {skipped} omitidas")
    return 1 if failed else 0


def run_smoke(settings: Settings, compose: Compose, groups: Sequence[str]) -> int:
    context = SmokeContext(settings, compose)
    checks = select(CHECKS, groups)
    if not checks:
        known = sorted({check[0] for check in CHECKS})
        print(f"No hay pruebas para ese grupo. Grupos: {', '.join(known)}")
        return 2
    return execute(context, checks, write=lambda line: print(line, flush=True))
