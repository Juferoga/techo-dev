import unittest

from tests.techo_stack.project import temporary_paths
from techo_stack.settings import load_settings, parse_env


class ParseEnvTest(unittest.TestCase):
    def test_reads_pairs_and_strips_quotes(self):
        values = parse_env("A=1\n\nB='dos palabras'\nC=\"x=y\"\nD=\nsin_igual\n")
        self.assertEqual(values, {"A": "1", "B": "dos palabras", "C": "x=y", "D": ""})


class LoadSettingsTest(unittest.TestCase):
    def test_example_values_are_defaults_and_remote_settings_are_empty(self):
        settings = load_settings(temporary_paths(self), {})
        self.assertEqual(settings.docker_context, "")
        self.assertEqual(settings.ssh_host, "")
        self.assertEqual(settings.require("S3_ACCESS_KEY"), "techo-local")

    def test_env_file_overrides_example_and_process_overrides_file(self):
        paths = temporary_paths(self)
        paths.env_file.write_text("TECHO_DOCKER_CONTEXT=remoto\nTECHO_SSH_HOST=equipo\n", encoding="utf-8")
        settings = load_settings(paths, {"TECHO_SSH_HOST": "otro"})
        self.assertEqual(settings.docker_context, "remoto")
        self.assertEqual(settings.ssh_host, "otro")

    def test_empty_process_variable_disables_remote_context(self):
        paths = temporary_paths(self)
        paths.env_file.write_text("TECHO_DOCKER_CONTEXT=remoto\n", encoding="utf-8")
        self.assertEqual(load_settings(paths, {"TECHO_DOCKER_CONTEXT": ""}).docker_context, "")

    def test_missing_required_value_is_reported(self):
        with self.assertRaises(KeyError):
            load_settings(temporary_paths(self), {}).require("NO_EXISTE")


if __name__ == "__main__":
    unittest.main()
