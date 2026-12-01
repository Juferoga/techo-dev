import re
import unittest

from tests import ROOT
from tests.config.repository import CONTRACT_COPY, names_in, table_rows
from techo_stack.smoke.postgres import SERVICES

IMAGE = ROOT / "images" / "postgres"


def read(name):
    return (IMAGE / name).read_text(encoding="utf-8")


def contract_services():
    text = (CONTRACT_COPY / "datos.md").read_text(encoding="utf-8")
    return [tuple(names_in(cell)[0] for cell in row) for row in table_rows(text, "Esquema")]


class DatabaseTest(unittest.TestCase):
    def test_smoke_covers_the_contract_services(self):
        self.assertEqual(list(SERVICES), contract_services())

    def test_init_creates_every_schema_and_role_with_its_password_variable(self):
        script = read("initdb/10-techo.sh")
        loop = re.search(r"for service in (.+); do", script).group(1).split()
        self.assertEqual(loop, [schema for schema, _, _ in contract_services()])
        compose = (ROOT / "compose" / "core.yaml").read_text(encoding="utf-8")
        for schema, user, variable in contract_services():
            with self.subTest(schema):
                self.assertEqual(user, f"{schema}_app")
                self.assertIn(f'="${variable}"', script)
                self.assertIn(f"CREATE ROLE {user} LOGIN", read("database.sql"))
                self.assertIn(f"{variable}: ${{{variable}}}", compose)

    def test_every_service_user_and_the_reader_can_connect(self):
        granted = re.search(r"GRANT CONNECT ON DATABASE techo TO ([^;]+);", read("database.sql")).group(1)
        self.assertEqual(granted.split(", "),
                         [user for _, user, _ in contract_services()] + ["grafana_reader"])

    def test_notifications_has_its_own_schema_and_user(self):
        self.assertIn(("notifications", "notifications_app", "NOTIFICATIONS_DB_PASSWORD"),
                      contract_services())

    def test_owner_and_reader_roles(self):
        database = read("database.sql")
        self.assertIn("ALTER DATABASE techo OWNER TO techo_owner;", database)
        self.assertIn("CREATE ROLE grafana_reader LOGIN", database)
        self.assertIn("'America/Bogota'", database)
        self.assertIn('AUTHORIZATION techo_owner', read("schema.sql"))

    def test_default_privileges_are_least_privilege(self):
        grants = re.findall(r"GRANT ([A-Z, ]+) ON (TABLES|SEQUENCES) TO ([^;]+);", read("schema.sql"))
        self.assertEqual(grants, [
            ("SELECT, INSERT, UPDATE, DELETE", "TABLES", ':"app_user"'),
            ("USAGE, SELECT, UPDATE", "SEQUENCES", ':"app_user"'),
            ("SELECT", "TABLES", "grafana_reader"),
        ])

    def test_services_never_create_tables(self):
        for statement in ("CREATE TABLE", "GRANT CREATE", "GRANT ALL"):
            self.assertNotIn(statement, read("schema.sql") + read("database.sql"))

    def test_health_requires_a_complete_initialization(self):
        self.assertTrue(read("initdb/10-techo.sh").rstrip().endswith('touch "$PGDATA/techo-initialized"'))
        compose = (ROOT / "compose" / "core.yaml").read_text(encoding="utf-8")
        self.assertIn('test -f "$$PGDATA/techo-initialized" && pg_isready', compose)


if __name__ == "__main__":
    unittest.main()
