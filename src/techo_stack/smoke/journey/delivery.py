from __future__ import annotations

from collections import Counter

from techo_stack.smoke.context import SmokeContext, eventually
from techo_stack.smoke.journey.chat import outbox
from techo_stack.smoke.journey.leasing import formatted_money
from techo_stack.smoke.journey.mailbox import expect_mail
from techo_stack.smoke.journey.sessions import OWNER_DEMO, TECHNICIAN_DEMO, TENANT_DEMO
from techo_stack.smoke.journey.state import needs
from techo_stack.smoke.outcome import CheckFailed, expect
from techo_stack.smoke.queues import dead_messages, queued_messages
from techo_stack.smoke.web import send

NOTIFICATION_QUEUE = "techo-notification-events"
NOTIFICATIONS = "http://127.0.0.1:8302"
TENANT_MAIL = f"{TENANT_DEMO}@techo.test"
OWNER_MAIL = f"{OWNER_DEMO}@techo.test"
TECHNICIAN_MAIL = f"{TECHNICIAN_DEMO}@techo.test"
RECEIPT_REQUESTS = "techo-receipt-requests"
RECEIPT_RESULTS = "techo-receipt-results"
RECEIPT_QUEUES = (RECEIPT_REQUESTS, RECEIPT_RESULTS)


def expected_mail(state) -> list:
    rent = formatted_money(state.rent)
    overdue_total = formatted_money(state.overdue_invoice["totalAmount"]) if state.overdue_invoice else rent
    payment_amounts = (
        [formatted_money(item["payment"]["amount"]) for item in state.payments]
        if state.payments
        else [rent, overdue_total]
    )
    payment_counts = Counter(payment_amounts)
    receipt_numbers = [item.get("receipt", {}).get("number", "") for item in state.payments] or [""]
    entries = [
        ("lease.created", TENANT_MAIL, "Tu contrato de arriendo quedó activo", 1, rent),
        ("lease.created", OWNER_MAIL, "Se activó un contrato en una de tus unidades", 1, rent),
        ("invoice.issued", TENANT_MAIL, "Tienes una nueva cuenta de cobro", 2, rent),
        ("invoice.overdue", TENANT_MAIL, "Tu cuenta de cobro está en mora", 1, overdue_total),
    ]
    for amount, count in payment_counts.items():
        entries.append(("payment.registered", TENANT_MAIL, "Registramos tu pago", count, amount))
        entries.append(
            ("payment.registered", OWNER_MAIL, "Registramos un pago de tu arrendatario", count, amount)
        )
    for number in receipt_numbers:
        entries.append(("receipt.ready", TENANT_MAIL, "Tu recibo está listo", 1, number))
    entries.append(("rent.reminder-due", TENANT_MAIL, "Recordatorio de pago de tu arriendo", 1, rent))
    entries.extend([
        ("maintenance.created", OWNER_MAIL, "Nueva solicitud de mantenimiento", 2, ""),
        ("maintenance.assigned", TECHNICIAN_MAIL, "Te asignaron una solicitud de mantenimiento", 1, ""),
        ("maintenance.assigned", TENANT_MAIL, "Tu solicitud de mantenimiento ya tiene técnico", 1, ""),
        ("maintenance.closed", TENANT_MAIL, "Tu solicitud de mantenimiento quedó cerrada", 1, ""),
        ("maintenance.closed", OWNER_MAIL,
         "Se cerró una solicitud de mantenimiento de tu unidad", 1, ""),
    ])
    return entries


def mail_per_event(context: SmokeContext) -> str:
    state = needs(context, "lease", "payments", "web_request", "bot_request")
    problems, total, events = [], 0, set()
    for position, (event, address, subject, count, containing) in enumerate(expected_mail(state)):
        try:
            found = expect_mail(context, state, address, subject, count, containing,
                                seconds=90 if position == 0 else 30)
            total += len(found)
            events.add(event)
        except CheckFailed as error:
            problems.append(f"{event}: {error}")
    expect(not problems, " || ".join(problems))
    return f"{total} correos de {len(events)} eventos, todos terminan con el aviso académico"


def chat_notifications(context: SmokeContext) -> str:
    state = needs(context, "chat_id", "payments", "web_request")
    expected = ("Registramos tu pago", "Tu solicitud de mantenimiento ya tiene técnico",
                "Tu solicitud de mantenimiento quedó cerrada")

    def received():
        texts = outbox(state.chat_id)
        missing = [title for title in expected if not any(text.startswith(title) for text in texts)]
        if missing:
            raise CheckFailed(f"al chat vinculado no llegaron: {missing}")
        return texts

    eventually(received, 45, 2)
    return "notifications entrega por el bot los avisos de pago y mantenimiento al chat vinculado"


def failed_messages() -> float:
    response = send("GET", f"{NOTIFICATIONS}/metrics")
    expect(response.status == 200, f"notifications /metrics respondió {response.status}")
    return sum(float(line.rsplit(" ", 1)[1]) for line in response.text.splitlines()
               if line.startswith("techo_notifications_messages_total{") and 'result="failed"' in line)


def drained(name: str) -> bool:
    pending = queued_messages(name)
    if pending:
        raise CheckFailed(f"{name} conserva {pending} mensajes sin atender")
    return True


def clean_queues(context: SmokeContext) -> str:
    state = needs(context, "lease")
    eventually(lambda: drained(NOTIFICATION_QUEUE), 90, 3)
    for name in (NOTIFICATION_QUEUE,) + RECEIPT_QUEUES:
        eventually(lambda name=name: drained(name), 60, 3)
        dead = dead_messages(name)
        expect(dead == state.baseline[f"dead:{name}"],
               f"la DLQ de {name} pasó de {state.baseline[f'dead:{name}']} a {dead} mensajes")
    failed = failed_messages()
    expect(failed == state.baseline["failed"],
           f"notifications falló al atender {failed - state.baseline['failed']:.0f} mensajes")
    return ("las colas de notificaciones y de recibos quedan vacías, sin mensajes nuevos en sus DLQ "
            "ni fallos")
