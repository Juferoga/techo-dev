from __future__ import annotations

import json
import random
import re

from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.journey.api import download
from techo_stack.smoke.journey.images import PNG_SIGNATURE
from techo_stack.smoke.journey.leasing import formatted_money
from techo_stack.smoke.journey.sessions import OWNER_DEMO, TENANT_DEMO, portal
from techo_stack.smoke.journey.state import needs
from techo_stack.smoke.outcome import expect
from techo_stack.smoke.web import send

BOT = "http://127.0.0.1:8301"
CODE_SHAPE = re.compile(r"[A-HJKMNP-Z2-9]{6}")


def fake_update(chat_id: int, **update) -> str:
    body = dict(update, chatId=chat_id)
    response = send("POST", f"{BOT}/fake/updates", {"Content-Type": "application/json"},
                    json.dumps(body).encode("utf-8"), timeout=60)
    expect(response.status == 200,
           f"POST /fake/updates {json.dumps(body)} respondió {response.status} {response.text[:300]}")
    return "\n".join(response.json()["replies"])


def outbox(chat_id: int) -> list:
    response = send("GET", f"{BOT}/fake/outbox")
    expect(response.status == 200, f"GET /fake/outbox respondió {response.status}")
    return [item["text"] for item in response.json()["messages"] if item["chatId"] == chat_id]


def say(chat_id: int, expected: str, **update) -> str:
    reply = fake_update(chat_id, **update)
    expect(expected in reply, f"el bot respondió a {update} sin '{expected}': {reply!r}")
    return reply


def link_and_balance(context: SmokeContext) -> str:
    state = needs(context, "current_invoice")
    tenant = portal(context, TENANT_DEMO)
    chat_id = random.randrange(10**9, 10**12)
    say(chat_id, "Primero vincula tu cuenta", text="/saldo")
    issued = tenant.post("/telegram-links")
    expect(CODE_SHAPE.fullmatch(issued["code"]), f"código inesperado: {len(issued['code'])} caracteres")
    say(chat_id, "Tu chat quedó vinculado", text=f"/vincular {issued['code']}")
    say(chat_id + 1, "no es válido", text=f"/vincular {issued['code']}")
    state.chat_id = chat_id
    balance = tenant.get("/home")["balance"]
    reply = say(chat_id, "Saldo pendiente:", text="/saldo")
    for line in (f"Saldo pendiente: {formatted_money(balance['pendingAmount'])}",
                 f"En mora: {formatted_money(balance['overdueAmount'])}",
                 f"Cuentas de cobro abiertas: {balance['openInvoices']}"):
        expect(line in reply, f"el saldo del bot no coincide con el portal ({line}): {reply!r}")
    expect(balance["pendingAmount"] >= state.current_invoice["pendingAmount"],
           f"el saldo no incluye la cuenta nueva: {balance}")
    return "código pedido desde el portal, un solo uso, y /saldo coincide con GET /api/home"


def bot_request(context: SmokeContext) -> str:
    state = needs(context, "chat_id", "lease", "unit")
    tenant = portal(context, TENANT_DEMO)
    chat_id = state.chat_id
    description = f"Fuga de prueba reportada por chat {state.tag}"
    context.add_cleanup(lambda: cancel_requests(tenant, description))
    reply = say(chat_id, "Responde con el número", text="/solicitud")
    if "número del contrato" in reply:
        choice = re.search(rf"^(\d+)\. .*{re.escape(state.unit['code'])}$", reply, re.MULTILINE)
        expect(choice, f"el contrato nuevo no aparece en las opciones del bot: {reply!r}")
        reply = say(chat_id, "tipo de daño", text=choice.group(1))
    say(chat_id, "Describe el daño", text="1")
    say(chat_id, "Envía hasta", text=description)
    say(chat_id, "Recibí la foto 1", photoFileName="dano.jpg")
    say(chat_id, "Tu solicitud quedó registrada con prioridad media. Fotos adjuntas: 1.", text="listo")
    found = [item for item in tenant.items("/maintenance-requests")
             if item["description"] == description]
    expect(len(found) == 1, f"el portal muestra {len(found)} solicitudes creadas por el bot")
    detail = tenant.get(f"/maintenance-requests/{found[0]['id']}")
    expect(detail["channel"] == "bot" and detail["priority"] == "MEDIUM"
           and detail["leaseId"] == state.lease["id"], f"solicitud del bot inesperada: {detail}")
    expect(len(detail["attachments"]) == 1, f"la solicitud del bot no tiene su foto: {detail}")
    content = download(context, detail["attachments"][0]["url"])
    expect(content.startswith(PNG_SIGNATURE), "la foto del bot no es un PNG")
    state.bot_request = detail
    owner = portal(context, OWNER_DEMO).get(f"/maintenance-requests/{detail['id']}")
    expect(owner["id"] == detail["id"], "el propietario no ve la solicitud del bot")
    return "/solicitud con foto crea la solicitud (canal bot) y la foto se descarga desde el portal"


def cancel_requests(tenant, description: str) -> None:
    for item in tenant.items("/maintenance-requests"):
        if item["description"] == description and item["status"] in ("OPEN", "ASSIGNED"):
            tenant.delete(f"/maintenance-requests/{item['id']}")
