from __future__ import annotations

from urllib.parse import quote

from techo_stack.smoke.context import SmokeContext, eventually
from techo_stack.smoke.outcome import CheckFailed, expect
from techo_stack.smoke.web import send

MAILPIT = "http://127.0.0.1:8025"
ACADEMIC_NOTICE = "Proyecto académico, no es un canal oficial de la Universidad Distrital"
SEARCH_LIMIT = 500


def search(address: str) -> list:
    query = quote(f'to:"{address}"')
    response = send("GET", f"{MAILPIT}/api/v1/search?query={query}&limit={SEARCH_LIMIT}")
    expect(response.status == 200, f"Mailpit respondió {response.status}")
    return response.json().get("messages") or []


def read(identifier: str) -> dict:
    response = send("GET", f"{MAILPIT}/api/v1/message/{identifier}")
    expect(response.status == 200, f"Mailpit respondió {response.status} al leer un correo")
    return response.json()


def remember(state, address: str) -> None:
    state.mail_seen[address] = {message["ID"] for message in search(address)}


def arrivals(state, address: str, subject: str) -> list:
    return [message for message in search(address)
            if message["ID"] not in state.mail_seen[address] and message["Subject"] == subject]


def check_notice(address: str, message: dict) -> None:
    text = message.get("Text", "").rstrip()
    expect(text.endswith(ACADEMIC_NOTICE),
           f"el correo '{message['Subject']}' a {address} no termina con el aviso académico: {text[-200:]!r}")
    expect(ACADEMIC_NOTICE in message.get("HTML", ""),
           f"el HTML de '{message['Subject']}' a {address} no trae el aviso académico")


def expect_mail(context: SmokeContext, state, address: str, subject: str, count: int = 1,
                containing: str = "", seconds: float = 60) -> list:
    def found():
        messages = [read(item["ID"]) for item in arrivals(state, address, subject)]
        matching = [message for message in messages if containing in message.get("Text", "")]
        if len(matching) < count:
            subjects = sorted({item["Subject"] for item in search(address)
                               if item["ID"] not in state.mail_seen[address]})
            raise CheckFailed(
                f"a {address} llegaron {len(matching)} de {count} correos '{subject}'"
                + (f" con '{containing}'" if containing else "")
                + f"; asuntos nuevos: {subjects}")
        return matching

    messages = eventually(found, seconds, 2)
    for message in messages:
        check_notice(address, message)
    return messages
