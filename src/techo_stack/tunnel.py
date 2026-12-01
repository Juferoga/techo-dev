from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Sequence

from techo_stack.credentials import ensure_private_directory, write_private_file
from techo_stack.errors import StackError
from techo_stack.settings import Paths

LOOPBACK = "127.0.0.1"
MAXIMUM_SOCKET_PATH = 86


def default_socket_path() -> Path:
    folder = f"techo-tunnel-{os.getuid()}"
    candidate = Path(tempfile.gettempdir()) / folder / "ssh.sock"
    if len(str(candidate)) > MAXIMUM_SOCKET_PATH:
        candidate = Path(os.sep) / "tmp" / folder / "ssh.sock"
    return candidate


def open_command(host: str, socket_path: str, ports: Sequence[int]) -> List[str]:
    command = [
        "ssh",
        "-f",
        "-N",
        "-T",
        "-M",
        "-S",
        socket_path,
        "-o",
        "ControlPersist=no",
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=15",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=3",
    ]
    for port in ports:
        command += ["-L", f"{LOOPBACK}:{port}:{LOOPBACK}:{port}"]
    return command + ["--", host]


def control_command(host: str, socket_path: str, operation: str) -> List[str]:
    return ["ssh", "-S", socket_path, "-O", operation, "--", host]


def busy_ports(ports: Sequence[int]) -> List[int]:
    busy = []
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((LOOPBACK, port))
                probe.listen(1)
            except OSError:
                busy.append(port)
                continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
            client.settimeout(0.3)
            if client.connect_ex((LOOPBACK, port)) == 0:
                busy.append(port)
    return busy


class Tunnel:
    def __init__(self, paths: Paths, runner=subprocess.run, port_checker=busy_ports, socket_path=None):
        self.paths = paths
        self.runner = runner
        self.port_checker = port_checker
        self.socket_path = socket_path or default_socket_path()

    def state(self) -> Optional[dict]:
        if not self.paths.tunnel_state.is_file():
            return None
        try:
            return json.loads(self.paths.tunnel_state.read_text(encoding="utf-8"))
        except ValueError:
            return None

    def _control(self, state: dict, operation: str) -> bool:
        result = self.runner(
            control_command(state["host"], state["socket"], operation),
            stdin=subprocess.DEVNULL,
            capture_output=True,
        )
        return result.returncode == 0

    def active(self) -> Optional[dict]:
        state = self.state()
        if state and self._control(state, "check"):
            return state
        return None

    def _forget(self, state: Optional[dict]) -> None:
        if state:
            leftover = Path(state["socket"])
            if leftover.exists() and stat.S_ISSOCK(leftover.lstat().st_mode):
                leftover.unlink()
        if self.paths.tunnel_state.exists():
            self.paths.tunnel_state.unlink()

    def close(self) -> bool:
        state = self.state()
        if not state:
            return False
        closed = False
        if self._control(state, "check"):
            if not self._control(state, "exit"):
                raise StackError("no se pudo cerrar el túnel SSH")
            closed = True
        self._forget(state)
        return closed

    def _prepare_socket_directory(self) -> None:
        directory = self.socket_path.parent
        if directory.exists() and directory.lstat().st_uid != os.getuid():
            raise StackError(f"la carpeta {directory} pertenece a otro usuario")
        ensure_private_directory(directory)

    def open(self, host: str, ports: Sequence[int]) -> bool:
        wanted = sorted(ports)
        current = self.active()
        if current and current["host"] == host and current["ports"] == wanted:
            return False
        self.close()
        busy = self.port_checker(wanted)
        if busy:
            listed = ", ".join(str(port) for port in busy)
            raise StackError(f"no se puede abrir el túnel: puertos ocupados en esta máquina: {listed}")
        self._prepare_socket_directory()
        if self.socket_path.exists():
            if self._control({"host": host, "socket": str(self.socket_path)}, "check"):
                self._control({"host": host, "socket": str(self.socket_path)}, "exit")
            if self.socket_path.exists():
                self.socket_path.unlink()
        ensure_private_directory(self.paths.local_directory)
        log_path = self.paths.local_directory / "tunnel.log"
        with open(log_path, "wb") as log:
            result = self.runner(
                open_command(host, str(self.socket_path), wanted),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log,
            )
        if result.returncode != 0:
            detail = log_path.read_text(encoding="utf-8", errors="replace").strip()
            raise StackError(f"ssh no pudo abrir el túnel: {detail}")
        state = {"host": host, "socket": str(self.socket_path), "ports": wanted}
        write_private_file(self.paths.tunnel_state, json.dumps(state) + "\n")
        return True
