import socket
import unittest
from pathlib import Path

from tests.techo_stack.project import RecordingRunner, temporary_paths
from techo_stack.errors import StackError
from techo_stack.tunnel import (
    MAXIMUM_SOCKET_PATH, Tunnel, busy_ports, default_socket_path, open_command,
)


class CommandTest(unittest.TestCase):
    def test_forwards_each_port_on_loopback_with_the_same_number(self):
        command = open_command("equipo", "/s", [8443, 5432])
        forwards = [command[index + 1] for index, part in enumerate(command) if part == "-L"]
        self.assertEqual(forwards, ["127.0.0.1:8443:127.0.0.1:8443", "127.0.0.1:5432:127.0.0.1:5432"])
        self.assertEqual(command[-2:], ["--", "equipo"])

    def test_cannot_leave_a_half_open_or_prompting_tunnel(self):
        command = open_command("equipo", "/s", [1])
        for option in ("ExitOnForwardFailure=yes", "BatchMode=yes", "ControlPersist=no",
                       "ServerAliveCountMax=3"):
            self.assertIn(option, command)
        self.assertIn("-M", command)

    def test_socket_path_fits_the_unix_limit(self):
        self.assertLessEqual(len(str(default_socket_path())), MAXIMUM_SOCKET_PATH)


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        self.paths = temporary_paths(self)
        self.alive = False
        self.runner = RecordingRunner(self.respond)

    def respond(self, command):
        if "-M" in command:
            self.alive = True
            return 0
        operation = command[command.index("-O") + 1]
        if operation == "exit":
            self.alive = False
            return 0
        return 0 if self.alive else 255

    def tunnel(self, busy=()):
        return Tunnel(self.paths, runner=self.runner, port_checker=lambda ports: list(busy),
                      socket_path=self.paths.root / "run" / "s.sock")

    def opens(self):
        return [call for call in self.runner.calls if "-M" in call]

    def test_open_records_state_and_second_open_is_reused(self):
        self.assertTrue(self.tunnel().open("equipo", [8443, 5432]))
        self.assertFalse(self.tunnel().open("equipo", [5432, 8443]))
        self.assertEqual(len(self.opens()), 1)
        self.assertEqual(self.tunnel().active()["ports"], [5432, 8443])

    def test_changed_ports_replace_the_previous_tunnel(self):
        self.tunnel().open("equipo", [8443])
        self.assertTrue(self.tunnel().open("equipo", [8443, 8080]))
        self.assertTrue(any("exit" in call for call in self.runner.calls))
        self.assertEqual(len(self.opens()), 2)

    def test_ssh_does_not_inherit_the_caller_pipes(self):
        self.tunnel().open("equipo", [8443])
        index = self.runner.calls.index(self.opens()[0])
        options = self.runner.options[index]
        for stream in ("stdin", "stdout", "stderr"):
            self.assertIsNotNone(options.get(stream), stream)

    def test_close_exits_and_forgets(self):
        self.tunnel().open("equipo", [8443])
        self.assertTrue(self.tunnel().close())
        self.assertFalse(self.alive)
        self.assertFalse(self.paths.tunnel_state.exists())
        self.assertFalse(self.tunnel().close())

    def test_stale_state_is_removed(self):
        self.tunnel().open("equipo", [8443])
        self.alive = False
        self.assertFalse(self.tunnel().close())
        self.assertFalse(self.paths.tunnel_state.exists())

    def test_busy_local_ports_stop_the_tunnel(self):
        with self.assertRaisesRegex(StackError, "8443"):
            self.tunnel(busy=[8443]).open("equipo", [8443])
        self.assertEqual(self.opens(), [])

    def test_ssh_failure_leaves_no_state(self):
        self.runner.results = lambda command: 255
        with self.assertRaises(StackError):
            self.tunnel().open("equipo", [8443])
        self.assertFalse(self.paths.tunnel_state.exists())


class BusyPortsTest(unittest.TestCase):
    def test_detects_a_listening_port(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            self.assertEqual(busy_ports([port]), [port])


if __name__ == "__main__":
    unittest.main()
