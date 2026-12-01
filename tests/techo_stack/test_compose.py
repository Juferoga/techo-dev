import subprocess
import unittest

from tests.techo_stack.project import MODEL, RecordingRunner, temporary_paths
from techo_stack.compose import (
    Compose, buildable, compose_prefix, docker_prefix, parse_json_lines, plan_targets,
    process_environment, published_tcp_ports, standalone_jobs,
)
from techo_stack.errors import StackError
from techo_stack.settings import load_settings


class PrefixTest(unittest.TestCase):
    def test_local_docker_does_not_pass_a_context(self):
        settings = load_settings(temporary_paths(self), {})
        self.assertEqual(docker_prefix(settings), ["docker"])
        self.assertNotIn("--context", compose_prefix(settings))

    def test_remote_context_and_fixed_project(self):
        settings = load_settings(temporary_paths(self), {"TECHO_DOCKER_CONTEXT": "remoto"})
        command = compose_prefix(settings)
        self.assertEqual(command[:4], ["docker", "--context", "remoto", "compose"])
        self.assertEqual(command[command.index("--project-name") + 1], "techo")
        self.assertEqual(command[command.index("--file") + 1],
                         str(settings.paths.root / "compose.yaml"))

    def test_foreign_compose_variables_are_ignored(self):
        settings = load_settings(temporary_paths(self), {})
        environment = process_environment(
            settings, {"COMPOSE_PROJECT_NAME": "otro", "COMPOSE_FILE": "x.yaml", "HOME": "/h"})
        self.assertNotIn("COMPOSE_PROJECT_NAME", environment)
        self.assertNotIn("COMPOSE_FILE", environment)
        self.assertEqual(environment["HOME"], "/h")


class TargetsTest(unittest.TestCase):
    def test_core_services_always_start(self):
        self.assertEqual(plan_targets(MODEL, [], [])[0], ["caddy", "mailpit", "postgres"])

    def test_named_service_brings_its_dependencies(self):
        targets = plan_targets(MODEL, ["alloy"], [])[0]
        self.assertEqual(targets, ["alloy", "caddy", "loki", "mailpit", "postgres"])

    def test_profiles_add_their_services_and_report_empty_ones(self):
        targets, empty = plan_targets(MODEL, [], ["tools", "apps", "apis"])
        self.assertIn("grafana", targets)
        self.assertEqual(empty, ["apps", "apis"])
        self.assertNotIn("bot", targets)

    def test_unknown_names_are_rejected(self):
        with self.assertRaises(StackError):
            plan_targets(MODEL, ["web"], [])
        with self.assertRaises(StackError):
            plan_targets(MODEL, [], ["otro"])

    def test_only_services_with_build_are_built(self):
        self.assertEqual(buildable(MODEL, ["mailpit", "postgres"]), ["postgres"])

    def test_tunnel_ports_are_tcp_only(self):
        self.assertEqual(published_tcp_ports(MODEL), [5432, 8301, 8443, 12345])


class JobsTest(unittest.TestCase):
    def test_a_job_that_nobody_waits_for_runs_apart(self):
        self.assertEqual(standalone_jobs(MODEL, ["migrations", "postgres"]), ["migrations"])

    def test_a_job_that_a_service_waits_for_stays_in_the_start(self):
        self.assertEqual(standalone_jobs(MODEL, ["bot", "migrations", "postgres"]), [])

    def test_the_integrations_profile_alone_brings_the_migrations(self):
        self.assertIn("migrations", plan_targets(MODEL, [], ["integrations"])[0])


class ExecutionTest(unittest.TestCase):
    def test_failure_raises(self):
        compose = Compose(load_settings(temporary_paths(self), {}), RecordingRunner(lambda command: 1))
        with self.assertRaises(StackError):
            compose.run(["ps"])

    def test_failure_can_be_tolerated(self):
        compose = Compose(load_settings(temporary_paths(self), {}), RecordingRunner(lambda command: 3))
        self.assertEqual(compose.run(["ps"], check=False).returncode, 3)

    def test_missing_docker_is_explained(self):
        def missing(command, **options):
            raise FileNotFoundError("docker")

        compose = Compose(load_settings(temporary_paths(self), {}), missing)
        with self.assertRaises(StackError):
            compose.run(["ps"])

    def test_json_lines_and_arrays_are_accepted(self):
        self.assertEqual(parse_json_lines('{"a":1}\n{"a":2}\n'), [{"a": 1}, {"a": 2}])
        self.assertEqual(parse_json_lines('[{"a":1}]'), [{"a": 1}])
        self.assertEqual(parse_json_lines(""), [])


if __name__ == "__main__":
    unittest.main()
