from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import List, Optional

from techo_stack import certificate, credentials
from techo_stack.compose import (
    Compose, buildable, plan_targets, published_tcp_ports, standalone_jobs,
)
from techo_stack.errors import StackError
from techo_stack.settings import PROFILES, Paths, load_settings
from techo_stack.tunnel import Tunnel

WAIT_SECONDS = 600

USAGE = """Uso: techo-stack <comando> [opciones]

  init                                  genera .env y los secretos locales
  build [servicio...] [--profile X]     construye las imágenes, de a una
  up [servicio...] [--profile X]        construye, levanta y abre el túnel
     [--no-build]                       levanta sin construir
  down [-v]                             apaga y cierra el túnel; -v borra los volúmenes de techo
  status                                estado de los contenedores y del túnel
  logs [servicio...] [-f]               últimos registros
  tunnel [open|close|status]            abre (por defecto), cierra o revisa el túnel SSH
  certificate                           extrae el certificado raíz de Caddy
  smoke                                 prueba de integración contra el stack levantado
  demo [load|json]                      carga los datos de demostración o imprime el conjunto

Perfiles: apps, apis, services, integrations, tools"""

URLS = (
    ("Portal", "https://portal.techo.localhost:8443"),
    ("Administración", "https://admin.techo.localhost:8443"),
    ("Authelia", "https://auth.techo.localhost:8443"),
    ("Archivos", "https://files.techo.localhost:8443"),
    ("Grafana", "https://grafana.techo.localhost:8443"),
    ("lldap", "http://127.0.0.1:17170"),
    ("Mailpit", "http://127.0.0.1:8025"),
)


class Application:
    def __init__(self, root: Path, environment=None):
        self.paths = Paths(root)
        self.environment = os.environ if environment is None else environment
        self.reload()

    def reload(self) -> None:
        self.settings = load_settings(self.paths, self.environment)
        self.compose = Compose(self.settings)
        self.tunnel = Tunnel(self.paths)

    def initialize(self, quiet=False) -> None:
        created, removed = credentials.initialize(self.paths)
        self.reload()
        if created:
            print(f"Generado: {', '.join(created)}")
        if removed:
            print(f"Eliminado porque ya no se usa: {', '.join(removed)}")
        if not created and not removed and not quiet:
            print("Todo estaba generado; no se cambió ningún secreto.")

    def targets(self, options) -> tuple:
        model = self.compose.model()
        targets, empty = plan_targets(model, options.services, options.profile)
        for profile in empty:
            print(f"Aviso: el perfil {profile} todavía no tiene servicios.")
        return model, targets

    def build_targets(self, model: dict, targets: List[str]) -> None:
        for service in buildable(model, targets):
            print(f"Construyendo {service}", flush=True)
            self.compose.run(["--profile", "*", "build", service])

    def start(self, model: dict, targets: List[str]) -> None:
        jobs = standalone_jobs(model, targets)
        awaited = [name for name in targets if name not in jobs]
        result = self.compose.run(
            ["up", "--detach", "--no-build", "--wait", "--wait-timeout", str(WAIT_SECONDS)] + awaited,
            check=False,
        )
        if result.returncode != 0:
            raise StackError("algún servicio no quedó sano; revisa techo-stack status y techo-stack logs")
        for job in jobs:
            if self.compose.run(["run", "--rm", "--no-deps", job], check=False).returncode != 0:
                raise StackError(f"la tarea {job} falló; revisa su salida")

    def open_tunnel(self, model: Optional[dict] = None) -> bool:
        if not self.settings.ssh_host:
            return False
        model = model or self.compose.model()
        return self.tunnel.open(self.settings.ssh_host, published_tcp_ports(model))

    def command_init(self, arguments: List[str]) -> int:
        parser("init").parse_args(arguments)
        self.initialize()
        return 0

    def command_build(self, arguments: List[str]) -> int:
        options = selection_parser("build").parse_intermixed_args(arguments)
        self.initialize(quiet=True)
        model = self.compose.model()
        if options.services and not options.profile:
            plan_targets(model, options.services, [])
            targets = options.services
        else:
            targets = self.targets(options)[1]
        self.build_targets(model, targets)
        return 0

    def command_up(self, arguments: List[str]) -> int:
        selection = selection_parser("up")
        selection.add_argument("--no-build", action="store_true")
        options = selection.parse_intermixed_args(arguments)
        self.initialize(quiet=True)
        if self.settings.docker_context and not self.settings.ssh_host:
            print("Aviso: hay contexto de Docker y no hay TECHO_SSH_HOST; no se abrirá túnel.")
        model, targets = self.targets(options)
        if not options.no_build:
            self.build_targets(model, targets)
        self.start(model, targets)
        if self.open_tunnel(model):
            print("Túnel SSH abierto.")
        print("Stack arriba.")
        print_urls()
        return 0

    def command_down(self, arguments: List[str]) -> int:
        down = parser("down")
        down.add_argument("-v", "--volumes", action="store_true")
        options = down.parse_args(arguments)
        if self.tunnel.close():
            print("Túnel SSH cerrado.")
        command = ["--profile", "*", "down", "--remove-orphans"]
        if options.volumes:
            command.append("--volumes")
        self.compose.run(command)
        return 0

    def command_status(self, arguments: List[str]) -> int:
        parser("status").parse_args(arguments)
        self.compose.run(["--profile", "*", "ps", "--all"])
        if not self.settings.ssh_host:
            print("Túnel: no se usa (TECHO_SSH_HOST vacío).")
        elif self.tunnel.active():
            print("Túnel: abierto.")
        else:
            print("Túnel: cerrado.")
        print_urls()
        return 0

    def command_logs(self, arguments: List[str]) -> int:
        logs = parser("logs")
        logs.add_argument("services", nargs="*")
        logs.add_argument("-f", "--follow", action="store_true")
        logs.add_argument("--tail", default="200")
        options = logs.parse_intermixed_args(arguments)
        command = ["--profile", "*", "logs", "--tail", options.tail]
        if options.follow:
            command.append("--follow")
        return self.compose.run(command + options.services, check=False).returncode

    def command_tunnel(self, arguments: List[str]) -> int:
        tunnel = parser("tunnel")
        tunnel.add_argument("action", nargs="?", default="open", choices=("open", "close", "status"))
        action = tunnel.parse_args(arguments).action
        if action == "close":
            print("Túnel SSH cerrado." if self.tunnel.close() else "No había túnel abierto.")
            return 0
        if action == "status":
            active = self.tunnel.active()
            print(f"Túnel abierto, puertos: {active['ports']}" if active else "Túnel cerrado.")
            return 0 if active else 1
        if not self.settings.ssh_host:
            print("TECHO_SSH_HOST está vacío: con Docker local no hace falta túnel.")
            return 0
        opened = self.open_tunnel()
        print("Túnel SSH abierto." if opened else "El túnel ya estaba abierto.")
        return 0

    def command_certificate(self, arguments: List[str]) -> int:
        parser("certificate").parse_args(arguments)
        certificate.extract(self.compose, self.paths)
        print(certificate.instructions(str(self.paths.root_certificate)))
        return 0

    def command_smoke(self, arguments: List[str]) -> int:
        smoke = parser("smoke")
        smoke.add_argument("--only", action="append", default=[])
        options = smoke.parse_args(arguments)
        self.initialize(quiet=True)
        from techo_stack.smoke.runner import run_smoke

        opened = self.open_tunnel()
        try:
            certificate.extract(self.compose, self.paths)
            return run_smoke(self.settings, self.compose, options.only)
        finally:
            if opened:
                self.tunnel.close()

    def command_demo(self, arguments: List[str]) -> int:
        demo = parser("demo")
        demo.add_argument("action", nargs="?", default="load", choices=("load", "json"))
        action = demo.parse_args(arguments).action
        try:
            from techo_stack.demo import dataset
        except ImportError as error:
            raise StackError(f"el generador necesita Faker ({error}); instala requirements-test.txt") from error
        if action == "json":
            print(dataset.render_json())
            return 0
        self.initialize(quiet=True)
        from techo_stack.demo.loader import load_demo
        from techo_stack.smoke.context import SmokeContext
        from techo_stack.smoke.outcome import CheckFailed, CheckSkipped

        opened = self.open_tunnel()
        try:
            certificate.extract(self.compose, self.paths)
            context = SmokeContext(self.settings, self.compose)
            try:
                load_demo(context, dataset.build_demo_dataset())
            except (CheckFailed, CheckSkipped) as error:
                raise StackError(f"no se cargaron los datos de demostración: {error}") from error
            finally:
                problems = context.clean_up()
            for problem in problems:
                print(f"Limpieza: {problem}", file=sys.stderr)
            return 1 if problems else 0
        finally:
            if opened:
                self.tunnel.close()

    def dispatch(self, command: str, arguments: List[str]) -> int:
        handler = getattr(self, f"command_{command}", None)
        if handler is None:
            print(USAGE, file=sys.stderr)
            return 2
        return handler(arguments)


def parser(command: str) -> argparse.ArgumentParser:
    return argparse.ArgumentParser(prog=f"techo-stack {command}")


def selection_parser(command: str) -> argparse.ArgumentParser:
    selection = parser(command)
    selection.add_argument("services", nargs="*")
    selection.add_argument("--profile", action="append", default=[], metavar="PERFIL",
                           help=", ".join(PROFILES))
    return selection


def print_urls() -> None:
    for label, url in URLS:
        print(f"  {label}: {url}")


def main(argv: List[str], root: Path) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0 if argv else 2
    try:
        return Application(root).dispatch(argv[0], argv[1:])
    except (StackError, KeyError) as error:
        message = error.args[0] if error.args else error
        print(f"Error: {message}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
