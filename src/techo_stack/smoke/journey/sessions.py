from __future__ import annotations

import re
import time
from urllib.parse import parse_qs, urlsplit

from techo_stack.smoke.context import ADMIN, PORTAL, SmokeContext, eventually
from techo_stack.smoke.directory import DEMO_USERS, TemporaryUser, create_user
from techo_stack.smoke.identity import (
    UNUSED_STEP_PAUSE, UNUSED_STEP_SECONDS, authelia_call, delete_mail_messages, enroll_totp, login,
    pass_second_factor,
)
from techo_stack.smoke.journey.api import Api
from techo_stack.smoke.journey.state import journey
from techo_stack.smoke.outcome import CheckFailed

ADMIN_DEMO = "admin.demo"
OWNER_DEMO = "propietario.demo"
TENANT_DEMO = "inquilino.demo"
TECHNICIAN_DEMO = "tecnico.demo"


def demo_user(context: SmokeContext, name: str) -> TemporaryUser:
    return TemporaryUser(name, context.value("DEMO_USER_PASSWORD"), f"{name}@techo.test", name,
                         (DEMO_USERS[name],))


def portal(context: SmokeContext, name: str) -> Api:
    state = journey(context)
    if name not in state.sessions:
        browser = login(context, name, context.value("DEMO_USER_PASSWORD"))
        state.sessions[name] = Api(browser, PORTAL, name)
        context.add_cleanup(lambda: authelia_call(browser, "POST", "/api/logout", {}))
    return state.sessions[name]


def temporary_portal(context: SmokeContext, group: str) -> Api:
    state = journey(context)
    key = f"temporal:{group}"
    if key not in state.sessions:
        user = create_user(context, (group,))
        state.sessions[key] = Api(login(context, user.name, user.password), PORTAL, user.name)
    return state.sessions[key]


def stored_totp_secret(export: str, name: str):
    for uri in re.findall(r"otpauth://totp/\S+", export):
        parts = urlsplit(uri)
        if parts.path.endswith(f":{name}") or parts.path.endswith(f"%3A{name}"):
            return parse_qs(parts.query)["secret"][0]
    return None


def registered_secret(context: SmokeContext, name: str):
    result = context.exec("authelia", ["authelia", "storage", "user", "totp", "export", "uri"])
    return stored_totp_secret(result.stdout.decode("utf-8"), name)


def admin(context: SmokeContext) -> Api:
    state = journey(context)
    if state.admin is None:
        user = demo_user(context, ADMIN_DEMO)
        secret = registered_secret(context, user.name)
        if secret is None:
            secret, _ = enroll_totp(context, user, delete_mail_messages)
            state.totp_origin = "TOTP temporal registrado y borrado al final"
        else:
            state.totp_origin = "TOTP que admin.demo ya tenía registrado, sin cambiarlo"
        browser = login(context, user.name, user.password)

        def second_step():
            try:
                pass_second_factor(browser, secret)
            except CheckFailed as error:
                raise CheckFailed(f"segundo factor de admin.demo: {error}") from error
            return True

        eventually(second_step, UNUSED_STEP_SECONDS, UNUSED_STEP_PAUSE)
        state.admin = Api(browser, ADMIN, ADMIN_DEMO)
    return state.admin


def now_milliseconds() -> int:
    return int(time.time() * 1000)
