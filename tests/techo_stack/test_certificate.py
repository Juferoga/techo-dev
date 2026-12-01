import unittest

from tests.techo_stack.project import RecordingRunner, temporary_paths
from techo_stack import certificate
from techo_stack.compose import Compose
from techo_stack.errors import StackError
from techo_stack.settings import load_settings

CERTIFICATE = b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n"


class ExtractTest(unittest.TestCase):
    def extract(self, output, code=0):
        paths = temporary_paths(self)
        runner = RecordingRunner(lambda command: code, stdout=output)
        certificate.extract(Compose(load_settings(paths, {}), runner), paths)
        return paths, runner

    def test_saves_the_public_certificate_in_the_ignored_folder(self):
        paths, runner = self.extract(CERTIFICATE)
        self.assertEqual(paths.root_certificate.read_bytes(), CERTIFICATE)
        self.assertEqual(paths.root_certificate.parent.name, ".local")
        self.assertEqual(runner.calls[0][-3:], ["caddy", "cat", "/public/root.crt"])

    def test_rejects_private_keys_and_failures(self):
        with self.assertRaises(StackError):
            self.extract(CERTIFICATE + b"-----BEGIN EC " + b"PRIVATE KEY-----\n")
        with self.assertRaises(StackError):
            self.extract(b"", code=1)

    def test_instructions_are_manual(self):
        text = certificate.instructions("/ruta/raiz.crt")
        self.assertIn("Este comando no lo instala", text)
        self.assertIn("/ruta/raiz.crt", text)


if __name__ == "__main__":
    unittest.main()
