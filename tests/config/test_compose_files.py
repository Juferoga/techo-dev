import re
import unittest

from tests import ROOT
from tests.config.repository import (
    CONTRACT_COPY, compose_files, load_yaml, merged_compose, names_in, requires_yaml, table_rows,
)
from techo_stack.credentials import environment_name, secret_names
from techo_stack.settings import PROFILES, parse_env
from techo_stack.smoke.containers import INFRASTRUCTURE, JOBS_ONCE
from techo_stack.smoke.journey.prerequisites import APPLICATION_SERVICES

CORE = {"postgres", "lldap", "authelia", "caddy", "s3", "queue", "mailpit"}
TOOLS = {"grafana", "prometheus", "loki", "alloy"}
EXPECTED_PROFILES = {
    **{name: [] for name in CORE},
    **{name: ["tools"] for name in TOOLS},
    "web": ["apps"], "admin": ["apps"],
    "portal-api": ["apis"], "admin-api": ["apis"],
    "contracts": ["services", "apis"], "payments": ["services", "apis"],
    "maintenance": ["services", "apis"],
    "bot": ["integrations"], "notifications": ["integrations"],
    "receipts": ["integrations"], "reminders": ["integrations"],
    "migrations": ["services", "apis", "integrations"],
}
JAVA = {"contracts", "maintenance", "portal-api", "admin-api"}
WITH_DATABASE = {"contracts", "payments", "maintenance", "bot", "notifications"}
SOURCES = {
    "migrations": ("data/techo-db", {}),
    "contracts": ("services/techo-contracts", {"commons": "libs/techo-java-commons"}),
    "payments": ("services/techo-payments", {}),
    "maintenance": ("services/techo-maintenance", {"commons": "libs/techo-java-commons"}),
    "portal-api": ("services/techo-portal-api", {"commons": "libs/techo-java-commons"}),
    "admin-api": ("services/techo-admin-api", {"commons": "libs/techo-java-commons"}),
    "web": ("apps/techo-web", {"brand": ".ud-manual-marca"}),
    "admin": ("apps/techo-admin", {"brand": ".ud-manual-marca"}),
    "bot": ("integrations/techo-bot", {}),
    "notifications": ("integrations/techo-notifications", {}),
    "receipts": ("functions/techo-receipts", {}),
    "reminders": ("functions/techo-reminders", {}),
}
FROM_COMPOSE_TO_WORKSPACE = "../../../"


def contract_ports():
    text = (CONTRACT_COPY / "puertos.md").read_text(encoding="utf-8")
    return {
        names_in(row[0])[0]: {(int(port), protocol or "tcp")
                              for port, protocol in re.findall(r"(\d+)(?:/(udp))?", row[1])}
        for row in table_rows(text, "Servicio")
    }


def development_variables():
    text = (CONTRACT_COPY / "variables.md").read_text(encoding="utf-8")
    return {name for row in table_rows(text, "Variable") for name in names_in(row[0])}


@requires_yaml
class ComposeTest(unittest.TestCase):
    def setUp(self):
        self.model = merged_compose()
        self.services = self.model["services"]

    def test_project_is_called_techo_and_every_file_is_included(self):
        main = load_yaml(ROOT / "compose.yaml")
        self.assertEqual(main["name"], "techo")
        present = sorted(f"compose/{path.name}" for path in (ROOT / "compose").glob("*.yaml"))
        self.assertEqual(sorted(main["include"]), present)

    def test_declares_the_infrastructure_the_application_and_the_migrations(self):
        self.assertEqual(set(self.services), set(EXPECTED_PROFILES))
        self.assertEqual(set(INFRASTRUCTURE), CORE | TOOLS)
        self.assertEqual(set(APPLICATION_SERVICES) | set(JOBS_ONCE), set(self.services) - CORE - TOOLS)

    def test_each_service_belongs_to_its_profiles(self):
        for name, body in self.services.items():
            with self.subTest(name):
                self.assertEqual(body.get("profiles", []), EXPECTED_PROFILES[name])
                self.assertTrue(set(body.get("profiles", [])) <= set(PROFILES))

    def test_a_profile_alone_includes_every_dependency(self):
        for name, body in self.services.items():
            for profile in body.get("profiles", []):
                for dependency in body.get("depends_on", {}):
                    with self.subTest(service=name, profile=profile, dependency=dependency):
                        available = self.services[dependency].get("profiles", [])
                        self.assertTrue(not available or profile in available)

    def test_every_service_has_healthcheck_memory_limit_and_restart(self):
        for name, body in self.services.items():
            with self.subTest(name):
                self.assertRegex(body["mem_limit"], r"^\d+m$")
                self.assertNotIn("container_name", body)
                if name in JOBS_ONCE:
                    self.assertEqual(body["restart"], "no")
                    self.assertNotIn("healthcheck", body)
                else:
                    self.assertTrue(body["healthcheck"]["test"])
                    self.assertEqual(body["restart"], "unless-stopped")

    def test_java_services_have_time_to_start(self):
        for name in JAVA:
            with self.subTest(name):
                period = self.services[name]["healthcheck"]["start_period"]
                self.assertGreaterEqual(int(period.rstrip("s")), 120)

    def test_dependencies_wait_for_health_or_completion(self):
        for name, body in self.services.items():
            for dependency, rule in body.get("depends_on", {}).items():
                with self.subTest(service=name, dependency=dependency):
                    wanted = ("service_completed_successfully" if dependency in JOBS_ONCE
                              else "service_healthy")
                    self.assertEqual(rule, {"condition": wanted})

    def test_every_service_with_a_database_waits_for_the_migrations(self):
        users = {name for name, body in self.services.items() if "DB_SCHEMA" in body.get("environment", {})}
        self.assertEqual(users, WITH_DATABASE)
        for name in users:
            with self.subTest(name):
                self.assertIn("migrations", self.services[name]["depends_on"])
                self.assertIn("postgres", self.services[name]["depends_on"])
        self.assertEqual(list(self.services["migrations"]["depends_on"]), ["postgres"])

    def test_application_images_build_from_their_repository_with_named_contexts(self):
        for name, (folder, contexts) in SOURCES.items():
            with self.subTest(name):
                build = self.services[name]["build"]
                self.assertEqual(self.services[name]["image"], f"techo/{name}:dev")
                self.assertEqual(build["context"], FROM_COMPOSE_TO_WORKSPACE + folder)
                self.assertEqual(build.get("additional_contexts", {}),
                                 {key: FROM_COMPOSE_TO_WORKSPACE + value for key, value in contexts.items()})

    def test_service_addresses_use_the_service_name_and_its_contract_port(self):
        ports = contract_ports()
        checked = 0
        for name, body in self.services.items():
            for variable, value in body.get("environment", {}).items():
                match = re.fullmatch(r"http://([a-z0-9-]+):(\d+)(?:/.*)?", str(value))
                if match:
                    with self.subTest(service=name, variable=variable):
                        self.assertIn((int(match.group(2)), "tcp"), ports[match.group(1)])
                        checked += 1
        self.assertGreater(checked, 15)

    def test_each_application_listens_on_its_contract_port(self):
        ports = contract_ports()
        for name in APPLICATION_SERVICES:
            with self.subTest(name):
                self.assertIn((int(self.services[name]["environment"]["PORT"]), "tcp"), ports[name])

    def test_each_database_user_gets_only_its_own_password(self):
        for name in WITH_DATABASE:
            with self.subTest(name):
                environment = self.services[name]["environment"]
                self.assertEqual((environment["DB_SCHEMA"], environment["DB_USER"]), (name, f"{name}_app"))
                self.assertEqual(environment["DB_PASSWORD"], f"${{{name.upper()}_DB_PASSWORD}}")

    def test_the_bot_key_is_shared_by_exactly_the_three_that_need_it(self):
        users = {name for name, body in self.services.items() if "API_KEY_BOT" in body.get("environment", {})}
        self.assertEqual(users, {"bot", "portal-api", "notifications"})
        for name in users:
            self.assertEqual(self.services[name]["environment"]["API_KEY_BOT"], "${API_KEY_BOT}")

    def test_local_identity_and_fake_telegram_are_declared(self):
        for name in ("portal-api", "admin-api"):
            environment = self.services[name]["environment"]
            self.assertEqual((environment["APP_ENV"], environment["IDENTITY_PROVIDER"]),
                             ("local", "gateway-headers"))
        self.assertEqual(self.services["bot"]["environment"]["TELEGRAM_TOKEN"], "${TELEGRAM_TOKEN}")

    def test_logs_go_to_alloy_over_udp_so_a_missing_alloy_blocks_nothing(self):
        for name, body in self.services.items():
            with self.subTest(name):
                logging = body["logging"]
                self.assertEqual(logging["driver"], "syslog")
                self.assertEqual(logging["options"]["syslog-address"], "udp://127.0.0.1:1514")
                self.assertEqual(logging["options"]["mode"], "non-blocking")

    def test_core_never_depends_on_tools(self):
        for name in CORE:
            self.assertTrue(set(self.services[name].get("depends_on", {})) <= CORE, name)

    def test_there_are_no_bind_mounts(self):
        declared = set(self.model["volumes"])
        for name, body in self.services.items():
            for volume in body.get("volumes", []):
                with self.subTest(service=name, volume=volume):
                    self.assertIsInstance(volume, str)
                    self.assertIn(volume.split(":")[0], declared)
            self.assertNotIn("volumes_from", body)

    def test_docker_socket_is_never_referenced(self):
        paths = compose_files() + [path for path in (ROOT / "images").rglob("*") if path.is_file()]
        for path in paths:
            self.assertNotIn("docker.sock", path.read_text(encoding="utf-8"), str(path))

    def test_named_volumes_have_no_host_path_driver_options(self):
        for name, body in self.model["volumes"].items():
            self.assertFalse(body, name)

    def test_secrets_come_from_the_environment_so_they_work_on_a_remote_engine(self):
        self.assertEqual(self.model["configs"], {})
        for name, body in self.model["secrets"].items():
            with self.subTest(name):
                self.assertEqual(list(body), ["environment"])

    def test_every_secret_is_provided_by_init_or_the_env_file(self):
        provided = {environment_name(name) for name in secret_names()}
        provided |= set(parse_env((ROOT / ".env.example").read_text(encoding="utf-8")))
        for name, body in self.model["secrets"].items():
            self.assertIn(body["environment"], provided, name)

    def test_every_interpolated_variable_is_in_the_env_example(self):
        example = set(parse_env((ROOT / ".env.example").read_text(encoding="utf-8")))
        for path in compose_files():
            used = re.findall(r"(?<!\$)\$\{(\w+)", path.read_text(encoding="utf-8"))
            self.assertTrue(set(used) <= example, f"{path.name}: {set(used) - example}")

    def test_ports_are_loopback_only_and_keep_the_same_number(self):
        for name, body in self.services.items():
            for port in body.get("ports", []):
                with self.subTest(service=name, port=port):
                    match = re.fullmatch(r"127\.0\.0\.1:(\d+):(\d+)(/udp)?", port)
                    self.assertIsNotNone(match)
                    self.assertEqual(match.group(1), match.group(2))

    def test_ports_and_protocols_match_the_contract(self):
        expected = contract_ports()
        for name, body in self.services.items():
            with self.subTest(name):
                published = {(int(number), protocol or "tcp") for number, protocol in
                             (re.findall(r":(\d+)(?:/(udp))?$", port)[0] for port in body.get("ports", []))}
                self.assertEqual(published, expected.get(name, set()))
        self.assertEqual(set(self.services) - set(expected), set(JOBS_ONCE))

    def test_readme_tunnel_forwards_every_published_tcp_port_and_nothing_else(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        forwarded = re.findall(r"-L 127\.0\.0\.1:(\d+):127\.0\.0\.1:(\d+)", readme)
        self.assertTrue(all(local == remote for local, remote in forwarded))
        published = {number for name in self.services
                     for number, protocol in contract_ports().get(name, set()) if protocol == "tcp"}
        self.assertEqual(sorted(int(local) for local, _ in forwarded), sorted(published))

    def test_caddy_answers_the_public_names_inside_the_network(self):
        aliases = set(self.services["caddy"]["networks"]["default"]["aliases"])
        text = (CONTRACT_COPY / "puertos.md").read_text(encoding="utf-8")
        self.assertEqual(aliases, set(re.findall(r"https://([a-z.]+):8443", text)))

    def test_grafana_gets_only_the_public_certificate(self):
        self.assertIn("caddy-public:/certificates:ro", self.services["grafana"]["volumes"])
        for name, body in self.services.items():
            if name != "caddy":
                mounted = {volume.split(":")[0] for volume in body.get("volumes", [])}
                self.assertNotIn("caddy-data", mounted, name)


class EnvExampleTest(unittest.TestCase):
    def test_declares_the_development_variables_of_the_contract(self):
        values = parse_env((ROOT / ".env.example").read_text(encoding="utf-8"))
        self.assertEqual(set(values), development_variables())
        self.assertIn("NOTIFICATIONS_DB_PASSWORD", values)

    def test_does_not_name_any_machine(self):
        values = parse_env((ROOT / ".env.example").read_text(encoding="utf-8"))
        self.assertEqual((values["TECHO_DOCKER_CONTEXT"], values["TECHO_SSH_HOST"]), ("", ""))


if __name__ == "__main__":
    unittest.main()
