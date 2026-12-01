from __future__ import annotations

import secrets

from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.outcome import expect

SERVICES = (
    ("contracts", "contracts_app", "CONTRACTS_DB_PASSWORD"),
    ("payments", "payments_app", "PAYMENTS_DB_PASSWORD"),
    ("maintenance", "maintenance_app", "MAINTENANCE_DB_PASSWORD"),
    ("bot", "bot_app", "BOT_DB_PASSWORD"),
    ("notifications", "notifications_app", "NOTIFICATIONS_DB_PASSWORD"),
)
OWNER = ("techo_owner", "DB_OWNER_PASSWORD")
READER = ("grafana_reader", "GRAFANA_DB_PASSWORD")
DENIED = "permission denied"
OUTDATED_VOLUME = "si el volumen es anterior a este esquema, recréalo con techo-stack down -v"


def query(context: SmokeContext, user: str, password: str, sql: str):
    return context.exec(
        "postgres",
        ["psql", "--host=postgres", f"--username={user}", "--dbname=techo", "--no-psqlrc",
         "--quiet", "--tuples-only", "--no-align", "--set=ON_ERROR_STOP=1"],
        input_data=sql.encode("utf-8"),
        environment={"PGPASSWORD": password},
        check=False,
    )


def succeeds(context, user, password_name, sql) -> str:
    result = query(context, user, context.value(password_name), sql)
    expect(
        result.returncode == 0,
        f"{user} debía poder ejecutar [{sql}]: {result.stderr.decode('utf-8', 'replace').strip()}",
    )
    return result.stdout.decode("utf-8").strip()


def is_denied(context, user, password_name, sql) -> None:
    result = query(context, user, context.value(password_name), sql)
    message = result.stderr.decode("utf-8", "replace")
    expect(result.returncode != 0, f"{user} no debía poder ejecutar [{sql}]")
    expect(
        DENIED in message or "must be owner" in message,
        f"{user} falló por otra razón en [{sql}]: {message.strip()}",
    )


def layout(context: SmokeContext) -> str:
    names = ",".join(f"'{schema}'" for schema, _, _ in SERVICES)
    schemas = succeeds(
        context, *OWNER,
        "select nspname || ':' || pg_get_userbyid(nspowner) from pg_namespace "
        f"where nspname in ({names}) order by 1;",
    ).splitlines()
    expect(
        schemas == [f"{name}:techo_owner" for name in sorted(item[0] for item in SERVICES)],
        f"esquemas o dueños inesperados: {schemas}; {OUTDATED_VOLUME}",
    )
    expect(succeeds(context, *OWNER, "select current_database();") == "techo", "la base no es techo")
    expect(succeeds(context, *OWNER, "show timezone;") == "America/Bogota", "zona horaria inesperada")
    wrong = query(context, "contracts_app", "clave-equivocada", "select 1;")
    expect(wrong.returncode != 0, "Postgres aceptó una contraseña equivocada")
    return f"base, {len(SERVICES)} esquemas de techo_owner, zona America/Bogota y contraseña obligatoria"


def permissions(context: SmokeContext) -> str:
    suffix = secrets.token_hex(4)
    tables = {schema: f"{schema}.smoke_{suffix}" for schema, _, _ in SERVICES}
    try:
        for table in tables.values():
            succeeds(context, *OWNER,
                     f"create table {table} (id bigserial primary key, note text not null);")
        for schema, user, password_name in SERVICES:
            own = tables[schema]
            unqualified = own.split(".")[1]
            succeeds(context, user, password_name, f"insert into {unqualified} (note) values ('uno');")
            succeeds(context, user, password_name, f"update {own} set note = 'dos';")
            expect(succeeds(context, user, password_name, f"select note from {own};") == "dos",
                   f"{user} no leyó lo que escribió")
            succeeds(context, user, password_name, f"delete from {own};")
            succeeds(context, user, password_name, f"insert into {own} (note) values ('tres');")
            is_denied(context, user, password_name, f"create table {schema}.intruder_{suffix} (id int);")
            is_denied(context, user, password_name, f"drop table {own};")
            for other, table in tables.items():
                if other != schema:
                    is_denied(context, user, password_name, f"select * from {table};")
                    is_denied(context, user, password_name, f"insert into {table} (note) values ('x');")
        writable = "set default_transaction_read_only = off; "
        for schema, table in tables.items():
            expect(succeeds(context, *READER, f"select count(*) from {table};") == "1",
                   f"grafana_reader no leyó {table}")
            for statement in (
                f"insert into {table} (note) values ('x');",
                f"update {table} set note = 'x';",
                f"delete from {table};",
                f"create table {schema}.reader_{suffix} (id int);",
            ):
                is_denied(context, *READER, writable + statement)
    finally:
        for table in tables.values():
            succeeds(context, *OWNER, f"drop table if exists {table};")
    leftovers = succeeds(context, *OWNER,
                         f"select count(*) from pg_tables where tablename like '%{suffix}';")
    expect(leftovers == "0", "quedaron tablas de prueba")
    return "cada usuario en lo suyo, sin acceso a esquemas ajenos, grafana_reader solo lee"
