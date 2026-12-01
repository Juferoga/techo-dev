import contextlib
import io
import json
import unittest
from unittest import mock

from tests.techo_stack.project import MODEL, temporary_paths
from techo_stack import cli, credentials
from techo_stack.errors import StackError
from techo_stack.smoke.outcome import CheckFailed


class FakeCompose:
    def __init__(self, events):
        self.events = events
        self.up_code = 0
        self.job_code = 0

    def model(self):
        return MODEL

    def run(self, arguments, **options):
        self.events.append(("compose", list(arguments)))

        class Result:
            returncode = (self.up_code if "up" in arguments
                          else self.job_code if arguments[0] == "run" else 0)

        return Result()


class FakeTunnel:
    def __init__(self, events):
        self.events = events

    def open(self, host, ports):
        self.events.append(("tunnel-open", host, ports))
        return True

    def close(self):
        self.events.append(("tunnel-close",))
        return True


class FakeApplication(cli.Application):
    def __init__(self, paths, environment):
        self.events = []
        self.compose_double = FakeCompose(self.events)
        super().__init__(paths.root, environment)

    def reload(self):
        super().reload()
        self.compose = self.compose_double
        self.tunnel = FakeTunnel(self.events)


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.paths = temporary_paths(self)
        credentials.ensure_secrets(self.paths, rsa_generator=lambda: "llave\n")

    def run_command(self, *arguments, environment=None):
        application = FakeApplication(self.paths, environment or {})
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = application.dispatch(arguments[0], list(arguments[1:]))
        return code, application.events, output.getvalue()

    def compose_calls(self, events):
        return [event[1] for event in events if event[0] == "compose"]

    def test_init_reports_what_it_removes_during_a_migration(self):
        self.run_command("init")
        (self.paths.secrets_directory / "oidc_retired_client_secret").write_text("x", encoding="utf-8")
        _, _, output = self.run_command("init")
        self.assertIn("Eliminado porque ya no se usa: oidc_retired_client_secret", output)
        _, _, output = self.run_command("init")
        self.assertIn("no se cambió ningún secreto", output)

    def test_up_builds_one_service_at_a_time_then_starts_without_building(self):
        _, events, _ = self.run_command("up", "--profile", "tools")
        calls = self.compose_calls(events)
        builds = [call for call in calls if "build" in call]
        self.assertTrue(all(call[-2] == "build" for call in builds))
        self.assertEqual([call[-1] for call in builds],
                         ["alloy", "caddy", "grafana", "loki", "postgres"])
        up = calls[-1]
        self.assertIn("--no-build", up)
        self.assertIn("--wait", up)
        self.assertEqual(up[-6:], ["alloy", "caddy", "grafana", "loki", "mailpit", "postgres"])

    def test_up_accepts_names_between_options_and_no_build(self):
        _, events, _ = self.run_command("up", "loki", "--no-build", "--profile", "apps", "grafana")
        calls = self.compose_calls(events)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][-5:], ["caddy", "grafana", "loki", "mailpit", "postgres"])

    def test_up_runs_a_job_nobody_waits_for_apart_from_the_wait(self):
        _, events, _ = self.run_command("up", "--no-build", "migrations")
        wait, job = self.compose_calls(events)
        self.assertIn("--wait", wait)
        self.assertNotIn("migrations", wait)
        self.assertEqual(job, ["run", "--rm", "--no-deps", "migrations"])

    def test_up_leaves_the_job_to_compose_when_a_service_waits_for_it(self):
        _, events, _ = self.run_command("up", "--no-build", "--profile", "integrations")
        calls = self.compose_calls(events)
        self.assertEqual(len(calls), 1)
        self.assertIn("migrations", calls[0])
        self.assertIn("bot", calls[0])

    def test_up_fails_when_the_job_fails(self):
        application = FakeApplication(self.paths, {})
        application.compose_double.job_code = 1
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(StackError, "migrations"):
            application.dispatch("up", ["--no-build", "migrations"])

    def test_empty_profile_is_announced(self):
        _, _, output = self.run_command("up", "--no-build", "--profile", "apps")
        self.assertIn("apps todavía no tiene servicios", output)

    def test_up_opens_the_tunnel_only_with_a_remote_host(self):
        _, events, _ = self.run_command("up", "--no-build")
        self.assertFalse([event for event in events if event[0] == "tunnel-open"])
        _, events, _ = self.run_command("up", "--no-build", environment={"TECHO_SSH_HOST": "equipo"})
        self.assertEqual(events[-1], ("tunnel-open", "equipo", [5432, 8301, 8443, 12345]))

    def test_down_closes_the_tunnel_first_and_keeps_volumes(self):
        _, events, _ = self.run_command("down")
        self.assertEqual(events[0], ("tunnel-close",))
        self.assertNotIn("--volumes", self.compose_calls(events)[0])

    def test_down_with_v_removes_only_project_volumes_through_compose(self):
        _, events, _ = self.run_command("down", "-v")
        call = self.compose_calls(events)[0]
        self.assertEqual(call, ["--profile", "*", "down", "--remove-orphans", "--volumes"])
        self.assertNotIn("prune", call)

    def test_demo_json_prints_the_dataset_without_touching_the_stack(self):
        code, events, output = self.run_command("demo", "json")
        self.assertEqual(code, 0)
        self.assertEqual(events, [])
        self.assertEqual(len(json.loads(output)["buildings"]), 5)

    def test_demo_load_runs_the_loader_cleans_up_and_closes_its_tunnel(self):
        context = mock.Mock()
        context.clean_up.return_value = []
        with mock.patch("techo_stack.cli.certificate.extract"), \
                mock.patch("techo_stack.smoke.context.SmokeContext", return_value=context), \
                mock.patch("techo_stack.demo.loader.load_demo") as load:
            code, events, _ = self.run_command("demo", environment={"TECHO_SSH_HOST": "equipo"})
        self.assertEqual(code, 0)
        load.assert_called_once()
        self.assertIn("buildings", load.call_args[0][1])
        context.clean_up.assert_called_once()
        self.assertEqual([event[0] for event in events if event[0].startswith("tunnel")],
                         ["tunnel-open", "tunnel-close"])

    def test_demo_load_reports_a_failed_step_as_an_error_and_still_cleans_up(self):
        context = mock.Mock()
        context.clean_up.return_value = []
        application = FakeApplication(self.paths, {})
        with mock.patch("techo_stack.cli.certificate.extract"), \
                mock.patch("techo_stack.smoke.context.SmokeContext", return_value=context), \
                mock.patch("techo_stack.demo.loader.load_demo", side_effect=CheckFailed("sin servicio")), \
                contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaisesRegex(StackError, "datos de demostración.*sin servicio"):
            application.dispatch("demo", ["load"])
        context.clean_up.assert_called_once()

    def test_demo_rejects_unknown_actions(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_command("demo", "borrar")

    def test_logs_forwards_service_names(self):
        _, events, _ = self.run_command("logs", "caddy")
        self.assertEqual(self.compose_calls(events)[0], ["--profile", "*", "logs", "--tail", "200", "caddy"])

    def test_unknown_command_shows_usage(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.run_command("otro")[0], 2)

    def test_main_reports_errors_without_traceback(self):
        errors = io.StringIO()
        failure = StackError("algo falló")
        with mock.patch.object(cli.certificate, "extract", side_effect=failure), \
                contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["certificate"], self.paths.root)
        self.assertEqual(code, 1)
        self.assertEqual(errors.getvalue(), "Error: algo falló\n")

    def test_help(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(cli.main(["help"], self.paths.root), 0)
        self.assertIn("techo-stack", output.getvalue())


if __name__ == "__main__":
    unittest.main()
