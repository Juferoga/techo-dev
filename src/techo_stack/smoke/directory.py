from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from typing import List

from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.outcome import CheckFailed, expect
from techo_stack.smoke.web import send

BASE_URL = "http://127.0.0.1:17170"
EXPECTED_GROUPS = ("admins", "propietarios", "inquilinos", "tecnicos")
ADMIN_GROUP = "admins"
MEMBER_GROUPS = (ADMIN_GROUP, "inquilinos")
OUTSIDER_GROUPS = ()
DEMO_USERS = {
    "admin.demo": "admins",
    "propietario.demo": "propietarios",
    "inquilino.demo": "inquilinos",
    "tecnico.demo": "tecnicos",
}


class Directory:
    def __init__(self, context: SmokeContext):
        self.context = context
        body = json.dumps({"username": "admin", "password": context.value("LLDAP_ADMIN_PASSWORD")})
        response = send("POST", f"{BASE_URL}/auth/simple/login",
                        {"Content-Type": "application/json"}, body.encode("utf-8"))
        expect(response.status == 200, f"lldap rechazó el login de admin ({response.status})")
        self.token = response.json()["token"]

    def graphql(self, query: str, variables=None) -> dict:
        body = json.dumps({"query": query, "variables": variables or {}})
        response = send(
            "POST", f"{BASE_URL}/api/graphql",
            {"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"},
            body.encode("utf-8"),
        )
        payload = response.json()
        if "errors" in payload:
            raise CheckFailed(f"lldap: {payload['errors'][0]['message']}")
        return payload["data"]

    def users(self) -> List[dict]:
        return self.graphql("query { users { id email groups { id displayName } } }")["users"]

    def groups(self) -> dict:
        found = self.graphql("query { groups { id displayName } }")["groups"]
        return {group["displayName"]: group["id"] for group in found}


@dataclass
class TemporaryUser:
    name: str
    password: str
    email: str
    display_name: str
    groups: tuple


def create_directory_entry(directory: Directory, user: TemporaryUser, first_name: str,
                           last_name: str) -> None:
    directory.graphql(
        "mutation($user: CreateUserInput!) { createUser(user: $user) { id } }",
        {"user": {"id": user.name, "email": user.email, "displayName": user.display_name,
                  "firstName": first_name, "lastName": last_name}},
    )


def finish_directory_entry(context: SmokeContext, directory: Directory, user: TemporaryUser) -> None:
    context.exec(
        "lldap",
        ["/app/lldap_set_password", "--base-url", "http://127.0.0.1:17170",
         "--token", directory.token, "--username", user.name],
        environment={"LLDAP_USER_PASSWORD": user.password},
    )
    identifiers = directory.groups()
    for group in user.groups:
        directory.graphql(
            "mutation($user: String!, $group: Int!) "
            "{ addUserToGroup(userId: $user, groupId: $group) { ok } }",
            {"user": user.name, "group": identifiers[group]},
        )


def create_user(context: SmokeContext, groups: tuple) -> TemporaryUser:
    directory = Directory(context)
    name = f"smoke.{secrets.token_hex(4)}"
    user = TemporaryUser(name, secrets.token_urlsafe(18), f"{name}@techo.test",
                         "Prueba Temporal", groups)
    create_directory_entry(directory, user, "Prueba", "Temporal")
    context.add_cleanup(
        lambda: Directory(context).graphql(
            "mutation($id: String!) { deleteUser(userId: $id) { ok } }", {"id": user.name}
        )
    )
    finish_directory_entry(context, directory, user)
    return user


def temporary_user(context: SmokeContext) -> TemporaryUser:
    if not context.temporary_user:
        context.temporary_user = create_user(context, MEMBER_GROUPS)
    return context.temporary_user


def temporary_outsider(context: SmokeContext) -> TemporaryUser:
    if not context.temporary_outsider:
        context.temporary_outsider = create_user(context, OUTSIDER_GROUPS)
    return context.temporary_outsider


def snapshot(directory: Directory):
    return sorted(
        (user["id"], user["email"], tuple(sorted(group["displayName"] for group in user["groups"])))
        for user in directory.users()
        if not user["id"].startswith("smoke.")
    )


def toy_directory(context: SmokeContext) -> str:
    directory = Directory(context)
    groups = directory.groups()
    missing = [name for name in EXPECTED_GROUPS if name not in groups]
    expect(not missing, f"faltan grupos: {missing}")
    users = {entry[0]: entry for entry in snapshot(directory)}
    for name, group in DEMO_USERS.items():
        expect(name in users, f"falta el usuario {name}")
        expect(users[name][1] == f"{name}@techo.test", f"correo inesperado para {name}")
        expect(users[name][2] == (group,), f"grupos inesperados para {name}: {users[name][2]}")
    return "4 grupos y 4 usuarios de juguete con su grupo y correo"


def idempotent_bootstrap(context: SmokeContext) -> str:
    before = (snapshot(Directory(context)), Directory(context).groups())
    result = context.exec("lldap", ["/opt/techo/bootstrap.sh"], timeout=180)
    output = result.stdout.decode("utf-8")
    expect("creado" not in output and "agregado" not in output, f"la segunda pasada hizo cambios: {output}")
    after = (snapshot(Directory(context)), Directory(context).groups())
    expect(before == after, "el directorio cambió al repetir el arranque")
    return "repetir el arranque no cambia nada"
