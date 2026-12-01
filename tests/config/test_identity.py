import json
import re
import unittest

from tests import ROOT
from tests.config.repository import CONTRACT_COPY, load_yaml, names_in, requires_yaml, table_rows
from techo_stack.smoke.directory import DEMO_USERS, EXPECTED_GROUPS

CONTRACT = (CONTRACT_COPY / "identidad.md").read_text(encoding="utf-8")
CADDYFILE = (ROOT / "images" / "caddy" / "Caddyfile").read_text(encoding="utf-8")


def contract_line(start):
    return next(line for line in CONTRACT.splitlines() if line.startswith(start))


def contract_identity_headers():
    sentence = contract_line("Antes de forward auth").split("Después copia ")[1].split(" de la respuesta")[0]
    return names_in(sentence)


def snippet(name):
    return re.search(rf"^\({name}\) \{{\n(.*?)^\}}", CADDYFILE, re.MULTILINE | re.DOTALL).group(1)


class DirectoryTest(unittest.TestCase):
    def setUp(self):
        path = ROOT / "images" / "lldap" / "directory.json"
        self.directory = json.loads(path.read_text(encoding="utf-8"))

    def test_groups_and_users_match_the_contract(self):
        for name in self.directory["groups"] + [user["id"] for user in self.directory["users"]]:
            self.assertIn(f"`{name}`", CONTRACT)
        self.assertEqual(tuple(self.directory["groups"]), EXPECTED_GROUPS)
        self.assertEqual({user["id"]: user["group"] for user in self.directory["users"]}, DEMO_USERS)
        self.assertEqual(self.directory["emailDomain"], "techo.test")

    def test_demo_password_is_not_in_the_image(self):
        self.assertNotIn("password", (ROOT / "images" / "lldap" / "directory.json").read_text().lower())


@requires_yaml
class AutheliaTest(unittest.TestCase):
    def setUp(self):
        self.path = ROOT / "images" / "authelia" / "configuration.yml"
        self.config = load_yaml(self.path)

    def test_cookie_domain_and_portal_address(self):
        cookie = self.config["session"]["cookies"][0]
        self.assertEqual(cookie["domain"], "techo.localhost")
        self.assertEqual(cookie["authelia_url"], "https://auth.techo.localhost:8443")

    def test_portal_needs_one_factor_and_admin_the_group_and_two(self):
        self.assertEqual(self.config["access_control"]["rules"], [
            {"domain": "portal.techo.localhost", "policy": "one_factor"},
            {"domain": "admin.techo.localhost", "subject": "group:admins", "policy": "two_factor"},
            {"domain": "admin.techo.localhost", "policy": "deny"},
        ])
        self.assertEqual(self.config["access_control"]["default_policy"], "deny")

    def test_backend_is_lldap_and_mail_goes_to_mailpit(self):
        ldap = self.config["authentication_backend"]["ldap"]
        self.assertEqual((ldap["implementation"], ldap["base_dn"]), ("lldap", "dc=techo,dc=local"))
        self.assertEqual(self.config["notifier"]["smtp"]["address"], "smtp://mailpit:1025")

    def clients(self):
        return {c["client_id"]: c for c in self.config["identity_providers"]["oidc"]["clients"]}

    def test_load_balancer_clients_follow_the_identity_policies(self):
        clients = self.clients()
        self.assertEqual(clients["alb-portal"]["authorization_policy"], "one_factor")
        policies = self.config["identity_providers"]["oidc"]["authorization_policies"]
        self.assertEqual(policies[clients["alb-admin"]["authorization_policy"]], {
            "default_policy": "deny",
            "rules": [{"policy": "two_factor", "subject": "group:admins"}],
        })

    def test_each_load_balancer_client_has_its_own_redirect_and_secret(self):
        for identifier, host in (("alb-portal", "portal"), ("alb-admin", "admin")):
            client = self.clients()[identifier]
            self.assertEqual(client["redirect_uris"], [f"https://{host}.techo.example/oauth2/idpresponse"])
            secret = f"oidc_{identifier.replace('-', '_')}_client_secret_hash"
            self.assertIn(f'client_id: {identifier}\n', self.path.read_text(encoding="utf-8"))
            self.assertIn(secret, self.path.read_text(encoding="utf-8"))

    def test_oidc_clients_are_the_ones_in_the_contract(self):
        clients = self.clients()
        self.assertEqual(set(clients),
                         set(names_in(contract_line("- Clientes OIDC"))) - {"admins"})
        self.assertEqual(clients["grafana"]["redirect_uris"],
                         ["https://grafana.techo.localhost:8443/login/generic_oauth"])
        self.assertTrue(clients["grafana"]["require_pkce"])

    def test_load_balancer_clients_allow_the_scopes_the_load_balancer_requests(self):
        requested = names_in(contract_line("- El ALB pide los alcances"))[0].split()
        for identifier in ("alb-portal", "alb-admin"):
            with self.subTest(identifier):
                self.assertEqual(self.clients()[identifier]["scopes"], requested)

    def test_grafana_receives_groups_in_the_id_token(self):
        oidc = self.config["identity_providers"]["oidc"]
        self.assertIn("groups", oidc["claims_policies"]["grafana"]["id_token"])

    def test_no_secret_is_written_in_the_configuration(self):
        text = self.path.read_text(encoding="utf-8")
        for line in re.findall(r"^\s*(?:client_secret|key|password|secret|hmac_secret|encryption_key): (.+)$",
                               text, re.MULTILINE):
            self.assertIn("{{ secret ", line)
        self.assertNotIn("PRIVATE KEY", text)
        self.assertNotIn("$pbkdf2", text)


class GatewayTest(unittest.TestCase):
    def test_identity_headers_are_copied_as_in_the_contract_without_renaming(self):
        copied = re.search(r"copy_headers (.+)", snippet("forward_identity")).group(1).split()
        self.assertEqual(len(contract_identity_headers()), 4)
        self.assertEqual(copied, contract_identity_headers())

    def test_client_identity_headers_are_removed(self):
        removed = re.findall(r"request_header -(\S+)", snippet("strip_identity"))
        self.assertEqual(removed, ["Remote*", "X-Api-Key"])

    def test_connection_header_cannot_name_identity_headers(self):
        self.assertIn('request_header Connection "(?i)remote-[a-z]+" ""', snippet("strip_identity"))

    def test_global_options_are_exactly_these_so_header_defaults_stay(self):
        block = re.match(r"\{\n(.*?)^\}", CADDYFILE, re.MULTILINE | re.DOTALL).group(1)
        self.assertEqual([line.split()[0] for line in block.splitlines()],
                         ["http_port", "https_port", "auto_https", "local_certs",
                          "skip_install_trust", "admin", "metrics"])

    def test_bot_health_and_metrics_are_closed_before_reaching_an_api(self):
        pattern = re.search(r"@internal path_regexp (\S+)", snippet("application")).group(1)
        for path in ("/api/bot", "/api/bot/balance", "/api/health", "/api/metrics", "/API/Metrics",
                     "/api//health", "/api/metrics;v=1", "/api/bot/"):
            with self.subTest(closed=path):
                self.assertIsNotNone(re.search(pattern, path))
        for path in ("/api/bottles", "/api/healthy", "/api/metrics-report", "/api/session", "/health"):
            with self.subTest(open=path):
                self.assertIsNone(re.search(pattern, path))
        self.assertIn('respond @internal "No encontrado" 404', snippet("application"))

    def test_order_is_enforced_strip_then_block_then_authentication(self):
        application = snippet("application")
        self.assertIn("route {", application)
        order = [application.index(text) for text in
                 ("import strip_identity", "respond @internal", "import forward_identity", "reverse_proxy")]
        self.assertEqual(order, sorted(order))

    def test_sites_reach_the_contract_destinations(self):
        for host, upstreams in (("portal", "web:4101 portal-api:8101"),
                                ("admin", "admin:4102 admin-api:8102")):
            self.assertIn(f"https://{host}.techo.localhost:8443 {{\n\timport application {upstreams}\n",
                          CADDYFILE)
        for host, upstream in (("auth", "authelia:9091"), ("files", "s3:9000"),
                               ("grafana", "grafana:3000")):
            block = re.search(rf"^https://{host}\.techo\.localhost:8443 \{{\n(.*?)^\}}", CADDYFILE,
                              re.MULTILINE | re.DOTALL).group(1)
            self.assertIn(f"reverse_proxy {upstream}", block)

    def test_missing_applications_get_a_clear_answer(self):
        self.assertIn("handle_errors 502 503 504", snippet("unavailable"))
        self.assertIn("import unavailable", snippet("application"))


if __name__ == "__main__":
    unittest.main()
