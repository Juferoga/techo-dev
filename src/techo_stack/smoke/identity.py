from __future__ import annotations

import base64
import json
import re
import secrets
import time
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from techo_stack import credentials
from techo_stack.smoke.context import ADMIN, AUTH, PORTAL, SmokeContext, eventually
from techo_stack.smoke.directory import (
    ADMIN_GROUP, DEMO_USERS, TemporaryUser, temporary_outsider, temporary_user,
)
from techo_stack.smoke.outcome import CheckFailed, expect
from techo_stack.smoke.totp import totp
from techo_stack.smoke.web import Browser, Response, send

MAILPIT = "http://127.0.0.1:8025"
PORTAL_CLIENT = "alb-portal"
ADMIN_CLIENT = "alb-admin"
LOAD_BALANCER_REDIRECTS = {
    PORTAL_CLIENT: "https://portal.techo.example/oauth2/idpresponse",
    ADMIN_CLIENT: "https://admin.techo.example/oauth2/idpresponse",
}
NOT_AUTHORIZED = (301, 302, 303, 307, 401, 403)
ONE_FACTOR = 1
TWO_FACTORS = 2
UNUSED_STEP_SECONDS = 75
UNUSED_STEP_PAUSE = 16


def authelia_call(browser: Browser, method: str, path: str, body=None) -> dict:
    response = browser.request(method, f"{AUTH}{path}", json_body=body,
                               headers={"Accept": "application/json"})
    expect(response.status == 200, f"{method} {path} respondió {response.status}: {response.text[:200]}")
    payload = response.json() if response.body else {"status": "OK"}
    expect(payload.get("status") == "OK", f"{method} {path} falló: {response.text[:200]}")
    return payload


def login(context: SmokeContext, username: str, password: str) -> Browser:
    browser = context.browser()
    response = browser.request(
        "POST", f"{AUTH}/api/firstfactor",
        json_body={"username": username, "password": password, "keepMeLoggedIn": False,
                   "targetURL": f"{PORTAL}/", "requestMethod": "GET"},
    )
    expect(response.status == 200 and response.json().get("status") == "OK",
           f"primer factor falló para {username}: {response.status} {response.text[:200]}")
    cookies = response.header_values("Set-Cookie")
    expect(any("domain=techo.localhost" in cookie.lower() for cookie in cookies),
           f"la cookie de sesión no usa el dominio techo.localhost: {len(cookies)} cookies")
    return browser


def temporary_session(context: SmokeContext) -> Browser:
    if not context.temporary_session:
        user = temporary_user(context)
        context.temporary_session = login(context, user.name, user.password)
    return context.temporary_session


def outsider_session(context: SmokeContext) -> Browser:
    if not context.outsider_session:
        user = temporary_outsider(context)
        context.outsider_session = login(context, user.name, user.password)
    return context.outsider_session


def require_level(browser: Browser, level: int) -> None:
    found = authelia_call(browser, "GET", "/api/state")["data"]["authentication_level"]
    expect(found == level, f"la sesión debía tener nivel {level} y tiene {found}")


def admin_answers(browser: Browser):
    return (browser.get(f"{ADMIN}/"),
            browser.request("GET", f"{ADMIN}/api/session", {"Accept": "application/json"}))


def expect_forbidden(browser: Browser, who: str) -> None:
    for response in admin_answers(browser):
        expect(response.status == 403, f"{who}: {response.url} respondió {response.status} en vez de 403")


def expect_second_factor_required(browser: Browser, who: str) -> None:
    page, api = admin_answers(browser)
    expect(page.status in (302, 303) and page.header("Location").startswith(f"{AUTH}/"),
           f"{who}: admin con un factor respondió {page.status} y no pide el segundo factor")
    expect(api.status == 401, f"{who}: la API de admin con un factor respondió {api.status}")


def passed_authentication(response: Response) -> bool:
    return response.status not in NOT_AUTHORIZED


def demo_logins(context: SmokeContext) -> str:
    password = context.value("DEMO_USER_PASSWORD")
    for name in DEMO_USERS:
        browser = login(context, name, password)
        response = browser.get(f"{PORTAL}/")
        expect(passed_authentication(response), f"{name} no pasó al portal ({response.status})")
        authelia_call(browser, "POST", "/api/logout", {})
    rejected = context.browser().request(
        "POST", f"{AUTH}/api/firstfactor",
        json_body={"username": f"nadie.{secrets.token_hex(4)}", "password": "clave-equivocada",
                   "keepMeLoggedIn": False},
    )
    expect(rejected.status == 401, f"una credencial falsa respondió {rejected.status}")
    return "los 4 usuarios demo entran con un factor y la cookie es de techo.localhost"


def factor_policies(context: SmokeContext) -> str:
    anonymous = context.browser().get(f"{PORTAL}/inicio")
    expect(anonymous.status in (302, 303), f"portal anónimo respondió {anonymous.status}")
    expect(anonymous.header("Location").startswith(f"{AUTH}/"),
           f"portal anónimo no redirige a Authelia: {anonymous.header('Location')}")
    api = context.browser().request("GET", f"{PORTAL}/api/session", {"Accept": "application/json"})
    expect(api.status == 401, f"API anónima respondió {api.status}")
    session = temporary_session(context)
    portal = session.get(f"{PORTAL}/")
    expect(passed_authentication(portal), f"un factor no abre el portal ({portal.status})")
    require_level(session, ONE_FACTOR)
    expect_second_factor_required(session, "usuario del grupo admins")
    return "portal con un factor; admin no pasa con un solo factor"


def admin_requires_group(context: SmokeContext) -> str:
    password = context.value("DEMO_USER_PASSWORD")
    rejected = 0
    for name, group in DEMO_USERS.items():
        browser = login(context, name, password)
        if group == ADMIN_GROUP:
            expect_second_factor_required(browser, name)
        else:
            expect_forbidden(browser, name)
            rejected += 1
        authelia_call(browser, "POST", "/api/logout", {})
    outsider = outsider_session(context)
    expect_forbidden(outsider, "usuario sin grupos")
    portal = outsider.get(f"{PORTAL}/")
    expect(passed_authentication(portal), f"un usuario sin grupos no abre el portal ({portal.status})")
    return f"{rejected} usuarios demo y uno sin grupos reciben 403 en admin; admin.demo debe usar dos factores"


def mail_messages(address: str) -> list:
    search = quote(f'to:"{address}"')
    response = send("GET", f"{MAILPIT}/api/v1/search?query={search}")
    expect(response.status == 200, f"Mailpit respondió {response.status}")
    return response.json().get("messages") or []


def delete_mail(address: str, keep=frozenset()) -> None:
    identifiers = [message["ID"] for message in mail_messages(address) if message["ID"] not in keep]
    if identifiers:
        send("DELETE", f"{MAILPIT}/api/v1/messages", {"Content-Type": "application/json"},
             json.dumps({"IDs": identifiers}).encode("utf-8"))


def delete_mail_messages(context: SmokeContext, address: str) -> None:
    keep = frozenset(message["ID"] for message in mail_messages(address))
    context.add_cleanup(lambda: delete_mail(address, keep))


def delete_all_mail(context: SmokeContext, address: str) -> None:
    context.add_cleanup(lambda: delete_mail(address))


def one_time_code(text: str) -> str:
    candidates = re.findall(r"^\s*([A-Z0-9]{6,10})\s*$", text, flags=re.MULTILINE)
    expect(candidates, "el correo no trae un código de un solo uso reconocible")
    return candidates[-1]


def registration_mail(address: str, previous: frozenset) -> dict:
    messages = eventually(
        lambda: [item for item in mail_messages(address) if item["ID"] not in previous], 30, 1)
    response = send("GET", f"{MAILPIT}/api/v1/message/{messages[0]['ID']}")
    return response.json()


def enroll_totp(context: SmokeContext, user: TemporaryUser, mail_cleanup=delete_all_mail):
    browser = login(context, user.name, user.password)
    previous = frozenset(item["ID"] for item in mail_messages(user.email))
    mail_cleanup(context, user.email)
    authelia_call(browser, "POST", "/api/user/session/elevation", {})
    mail = registration_mail(user.email, previous)
    expect(mail["From"]["Address"] == "avisos@techo.test", f"remitente inesperado: {mail['From']}")
    authelia_call(browser, "PUT", "/api/user/session/elevation", {"otc": one_time_code(mail["Text"])})
    registration = authelia_call(browser, "PUT", "/api/secondfactor/totp/register",
                                 {"period": 30, "algorithm": "SHA1", "length": 6})
    secret = registration["data"]["base32_secret"]

    def confirmed():
        authelia_call(browser, "POST", "/api/secondfactor/totp/register",
                      {"token": totp(secret, time.time())})
        return True

    eventually(confirmed, UNUSED_STEP_SECONDS, UNUSED_STEP_PAUSE)
    context.add_cleanup(
        lambda: context.exec("authelia", ["authelia", "storage", "user", "totp", "delete", user.name])
    )
    return secret, mail["Subject"]


def pass_second_factor(browser: Browser, secret: str) -> None:
    authelia_call(browser, "POST", "/api/secondfactor/totp",
                  {"token": totp(secret, time.time() + 30), "targetURL": f"{ADMIN}/"})
    require_level(browser, TWO_FACTORS)


def second_factor(context: SmokeContext) -> str:
    user = temporary_user(context)
    secret, subject = enroll_totp(context, user)
    fresh = login(context, user.name, user.password)
    expect_second_factor_required(fresh, "usuario del grupo admins antes del TOTP")
    pass_second_factor(fresh, secret)
    for response in admin_answers(fresh):
        expect(passed_authentication(response), f"admin no abre con TOTP ({response.status})")
    context.second_factor_session = fresh
    return f"código por correo en Mailpit ('{subject}'), TOTP registrado y admin abre"


def outsider_with_second_factor(context: SmokeContext) -> str:
    user = temporary_outsider(context)
    secret, _ = enroll_totp(context, user)
    fresh = login(context, user.name, user.password)
    pass_second_factor(fresh, secret)
    expect_forbidden(fresh, "usuario sin grupos con dos factores")
    context.outsider_second_factor_session = fresh
    return "con dos factores y sin grupo admins, admin sigue respondiendo 403"


def discovery(context: SmokeContext) -> str:
    response = send("GET", f"{AUTH}/.well-known/openid-configuration", ca_file=context.ca_file)
    expect(response.status == 200, f"descubrimiento OIDC respondió {response.status}")
    document = response.json()
    expect(document["issuer"] == AUTH, f"emisor inesperado: {document['issuer']}")
    keys = send("GET", document["jwks_uri"], ca_file=context.ca_file).json()["keys"]
    expect(any(key.get("kid") == "techo" and key.get("kty") == "RSA" for key in keys),
           "no se publica la llave RSA del emisor")
    return "emisor https://auth.techo.localhost:8443 con llave RSA publicada"


def authorize(browser: Browser, client: str):
    redirect = urlsplit(LOAD_BALANCER_REDIRECTS[client])
    state = secrets.token_urlsafe(24)
    parameters = urlencode({"client_id": client, "response_type": "code",
                            "scope": "openid profile email groups",
                            "redirect_uri": LOAD_BALANCER_REDIRECTS[client], "state": state})
    response, visited = browser.follow(f"{AUTH}/api/oidc/authorization?{parameters}",
                                       stop_host=redirect.hostname)
    final = urlsplit(visited[-1])
    if final.hostname != redirect.hostname:
        expect(final.hostname == urlsplit(AUTH).hostname and response.status == 200,
               f"{client}: la autorización terminó en {response.status} {visited[-1].split('?')[0]}")
        return {}
    answer = parse_qs(final.query)
    expect(final.path == redirect.path and answer.get("state") == [state],
           f"{client}: respuesta inesperada: {final.path}")
    return answer


def redeem(context: SmokeContext, client: str, code: str) -> dict:
    secret = credentials.read_secret(context.settings.paths,
                                     f"oidc_{client.replace('-', '_')}_client_secret")
    basic = base64.b64encode(f"{client}:{secret}".encode("utf-8")).decode("ascii")
    token = context.browser().request(
        "POST", f"{AUTH}/api/oidc/token", {"Authorization": f"Basic {basic}"},
        form={"grant_type": "authorization_code", "code": code,
              "redirect_uri": LOAD_BALANCER_REDIRECTS[client]},
    )
    expect(token.status == 200, f"{client} no canjeó el código: {token.status} {token.text[:200]}")
    tokens = token.json()
    expect("id_token" in tokens, f"{client} no recibió id_token")
    info = send("GET", f"{AUTH}/api/oidc/userinfo",
                {"Authorization": f"Bearer {tokens['access_token']}"}, ca_file=context.ca_file)
    if info.status != 200:
        raise CheckFailed(f"userinfo respondió {info.status}")
    return info.json()


def expect_identity(claims: dict, user: TemporaryUser) -> None:
    expect(claims.get("preferred_username") == user.name, f"usuario inesperado: {claims}")
    expect(set(claims.get("groups") or []) == set(user.groups), f"grupos inesperados: {claims}")


def portal_load_balancer_client(context: SmokeContext) -> str:
    user = temporary_outsider(context)
    answer = authorize(outsider_session(context), PORTAL_CLIENT)
    expect("code" in answer, f"{PORTAL_CLIENT} no entregó código con un factor: {answer}")
    expect_identity(redeem(context, PORTAL_CLIENT, answer["code"][0]), user)
    return f"{PORTAL_CLIENT} entrega código y userinfo con un factor a un usuario sin grupos"


def admin_load_balancer_client(context: SmokeContext) -> str:
    one_factor = authorize(temporary_session(context), ADMIN_CLIENT)
    expect(not one_factor, f"{ADMIN_CLIENT} respondió con un solo factor: {sorted(one_factor)}")
    outsider = context.outsider_second_factor_session
    admin = context.second_factor_session
    expect(outsider and admin, "no hay sesiones de dos factores")
    denied = authorize(outsider, ADMIN_CLIENT)
    expect("code" not in denied and denied.get("error") == ["access_denied"],
           f"{ADMIN_CLIENT} no negó al usuario sin grupo admins: {denied}")
    answer = authorize(admin, ADMIN_CLIENT)
    expect("code" in answer, f"{ADMIN_CLIENT} no entregó código al grupo admins: {answer}")
    expect_identity(redeem(context, ADMIN_CLIENT, answer["code"][0]), temporary_user(context))
    return f"{ADMIN_CLIENT} exige dos factores y grupo admins; sin el grupo responde access_denied"
