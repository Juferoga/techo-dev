import base64
import hashlib
import shutil
import stat
import unittest

from tests.techo_stack.project import FAKE_KEY, temporary_paths
from techo_stack import credentials
from techo_stack.errors import StackError
from techo_stack.settings import parse_env


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def decode_adapted(value):
    standard = value.replace(".", "+")
    return base64.b64decode(standard + "=" * (-len(standard) % 4))


class DigestTest(unittest.TestCase):
    def test_digest_has_authelia_format_and_verifies(self):
        digest = credentials.pbkdf2_digest("secreto", b"0123456789abcdef", 1000)
        _, algorithm, iterations, salt, derived = digest.split("$")
        self.assertEqual((algorithm, iterations), ("pbkdf2-sha512", "1000"))
        self.assertNotIn("=", salt + derived)
        self.assertNotIn("+", salt + derived)
        expected = hashlib.pbkdf2_hmac("sha512", b"secreto", decode_adapted(salt), 1000)
        self.assertEqual(decode_adapted(derived), expected)


class InitializationTest(unittest.TestCase):
    def setUp(self):
        self.paths = temporary_paths(self)

    def generate(self):
        return credentials.ensure_secrets(self.paths, rsa_generator=lambda: FAKE_KEY)

    def snapshot(self):
        return {
            name: (self.paths.secrets_directory / name).read_text(encoding="utf-8")
            for name in credentials.secret_names()
        }

    def test_creates_every_secret_with_private_permissions(self):
        self.generate()
        self.assertEqual(mode(self.paths.local_directory), 0o700)
        self.assertEqual(mode(self.paths.secrets_directory), 0o700)
        for name in credentials.secret_names():
            self.assertEqual(mode(self.paths.secrets_directory / name), 0o600, name)

    def test_second_run_changes_nothing(self):
        self.generate()
        first = self.snapshot()
        self.assertEqual(self.generate(), [])
        self.assertEqual(self.snapshot(), first)

    def test_repairs_permissions(self):
        self.generate()
        target = self.paths.secrets_directory / "authelia_session_secret"
        target.chmod(0o644)
        self.generate()
        self.assertEqual(mode(target), 0o600)

    def test_new_client_secret_renews_its_digest(self):
        self.generate()
        before = self.snapshot()
        (self.paths.secrets_directory / "oidc_grafana_client_secret").unlink()
        created = self.generate()
        self.assertEqual(created, ["oidc_grafana_client_secret", "oidc_grafana_client_secret_hash"])
        self.assertNotEqual(self.snapshot()["oidc_grafana_client_secret_hash"],
                            before["oidc_grafana_client_secret_hash"])

    def test_secrets_are_different_from_each_other(self):
        self.generate()
        values = list(self.snapshot().values())
        self.assertEqual(len(values), len(set(values)))

    def test_environment_exposes_secrets_for_compose(self):
        self.generate()
        environment = credentials.secret_environment(self.paths)
        self.assertEqual(environment["TECHO_SECRET_AUTHELIA_OIDC_PRIVATE_KEY"], FAKE_KEY)
        self.assertEqual(len(environment), len(credentials.secret_names()))

    def test_missing_secret_is_an_error(self):
        with self.assertRaises(StackError):
            credentials.read_secret(self.paths, "oidc_alb_admin_client_secret")

    def leftover_client(self):
        names = ["oidc_retired_client_secret", "oidc_retired_client_secret_hash"]
        for name in names:
            (self.paths.secrets_directory / name).write_text("anterior", encoding="utf-8")
        return names

    def test_initialize_migrates_a_local_folder_from_a_previous_design(self):
        self.generate()
        before = self.snapshot()
        missing = [name for name in credentials.secret_names() if name.startswith("oidc_alb_")]
        self.assertEqual(len(missing), 4)
        for name in missing:
            (self.paths.secrets_directory / name).unlink()
        leftovers = self.leftover_client()
        self.paths.env_file.write_text("BOT_DB_PASSWORD=propia\n", encoding="utf-8")
        created, removed = credentials.initialize(self.paths)
        self.assertEqual(removed, leftovers)
        self.assertIn(".env: NOTIFICATIONS_DB_PASSWORD", created)
        self.assertEqual([name for name in created if not name.startswith(".env")], missing)
        after = self.snapshot()
        for name in set(before) - set(missing):
            self.assertEqual(after[name], before[name], name)
        self.assertEqual(parse_env(self.paths.env_file.read_text(encoding="utf-8"))["BOT_DB_PASSWORD"],
                         "propia")
        self.assertEqual(credentials.initialize(self.paths), ([], []))

    def test_only_unused_client_secrets_are_removed(self):
        self.generate()
        other = self.paths.secrets_directory / "nota_propia"
        other.write_text("no se toca", encoding="utf-8")
        self.leftover_client()
        credentials.remove_unused_client_secrets(self.paths)
        present = sorted(path.name for path in self.paths.secrets_directory.iterdir())
        self.assertEqual(present, sorted(credentials.secret_names() + ["nota_propia"]))

    def test_env_file_is_created_private_from_example(self):
        self.assertEqual(credentials.ensure_env_file(self.paths), [".env"])
        self.assertEqual(mode(self.paths.env_file), 0o600)
        self.assertEqual(credentials.ensure_env_file(self.paths), [])

    def test_env_file_keeps_values_and_adds_missing_keys(self):
        self.paths.env_file.write_text("S3_ACCESS_KEY=propia\nEXTRA=1", encoding="utf-8")
        credentials.ensure_env_file(self.paths)
        values = parse_env(self.paths.env_file.read_text(encoding="utf-8"))
        self.assertEqual((values["S3_ACCESS_KEY"], values["EXTRA"]), ("propia", "1"))
        self.assertIn("DEMO_USER_PASSWORD", values)
        self.assertEqual(mode(self.paths.env_file), 0o600)

    @unittest.skipUnless(shutil.which("openssl"), "openssl no disponible")
    def test_openssl_produces_a_pem_private_key(self):
        self.assertIn("PRIVATE KEY-----", credentials.generate_rsa_key())


if __name__ == "__main__":
    unittest.main()
