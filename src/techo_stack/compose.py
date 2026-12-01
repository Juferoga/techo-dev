from __future__ import annotations

import json
import os
import subprocess
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from techo_stack.credentials import secret_environment
from techo_stack.errors import StackError
from techo_stack.settings import PROJECT_NAME, PROFILES, Settings

IGNORED_VARIABLES = ("COMPOSE_FILE", "COMPOSE_PROFILES", "COMPOSE_PROJECT_NAME", "COMPOSE_ENV_FILES")


def docker_prefix(settings: Settings) -> List[str]:
    if settings.docker_context:
        return ["docker", "--context", settings.docker_context]
    return ["docker"]


def compose_prefix(settings: Settings) -> List[str]:
    command = docker_prefix(settings) + [
        "compose",
        "--project-name",
        PROJECT_NAME,
        "--project-directory",
        str(settings.paths.root),
        "--file",
        str(settings.paths.compose_file),
    ]
    if settings.paths.env_file.is_file():
        command += ["--env-file", str(settings.paths.env_file)]
    return command


def process_environment(settings: Settings, base: Mapping[str, str]) -> Dict[str, str]:
    environment = {key: value for key, value in base.items() if key not in IGNORED_VARIABLES}
    environment.update(settings.values)
    environment.update(secret_environment(settings.paths))
    return environment


class Compose:
    def __init__(self, settings: Settings, runner=subprocess.run):
        self.settings = settings
        self.runner = runner

    def _execute(
        self,
        command: Sequence[str],
        capture: bool,
        check: bool,
        input_data: Optional[bytes],
        timeout: Optional[int],
    ):
        options: Dict[str, object] = {"env": process_environment(self.settings, os.environ)}
        if capture:
            options["capture_output"] = True
        if input_data is not None:
            options["input"] = input_data
        if timeout is not None:
            options["timeout"] = timeout
        try:
            result = self.runner(list(command), **options)
        except FileNotFoundError as error:
            raise StackError("no se encontró el comando docker") from error
        if check and result.returncode != 0:
            detail = ""
            if capture:
                detail = ": " + result.stderr.decode("utf-8", "replace").strip()
            raise StackError(f"falló docker (código {result.returncode}){detail}")
        return result

    def run(self, arguments: Sequence[str], capture=False, check=True, input_data=None, timeout=None):
        return self._execute(
            compose_prefix(self.settings) + list(arguments), capture, check, input_data, timeout
        )

    def docker(self, arguments: Sequence[str], capture=True, check=True, input_data=None, timeout=None):
        return self._execute(
            docker_prefix(self.settings) + list(arguments), capture, check, input_data, timeout
        )

    def model(self) -> dict:
        result = self.run(["--profile", "*", "config", "--format", "json"], capture=True)
        return json.loads(result.stdout.decode("utf-8"))

    def containers(self) -> List[dict]:
        result = self.run(["--profile", "*", "ps", "--all", "--format", "json"], capture=True)
        return parse_json_lines(result.stdout.decode("utf-8"))


def parse_json_lines(text: str) -> List[dict]:
    stripped = text.strip()
    if not stripped:
        return []
    if stripped.startswith("["):
        return json.loads(stripped)
    return [json.loads(line) for line in stripped.splitlines() if line.strip()]


def core_services(model: dict) -> List[str]:
    return sorted(name for name, body in model["services"].items() if not body.get("profiles"))


def plan_targets(
    model: dict, names: Iterable[str], profiles: Iterable[str]
) -> Tuple[List[str], List[str]]:
    services = model["services"]
    requested = list(names)
    selected_profiles = list(profiles)
    unknown_profiles = [profile for profile in selected_profiles if profile not in PROFILES]
    if unknown_profiles:
        raise StackError(
            f"perfil desconocido: {', '.join(unknown_profiles)}. Perfiles: {', '.join(PROFILES)}"
        )
    unknown = [name for name in requested if name not in services]
    if unknown:
        raise StackError(
            f"servicio desconocido: {', '.join(unknown)}. Servicios: {', '.join(sorted(services))}"
        )
    targets = set(core_services(model)) | set(requested)
    empty_profiles: List[str] = []
    for profile in selected_profiles:
        members = {
            name for name, body in services.items() if profile in (body.get("profiles") or [])
        }
        if not members:
            empty_profiles.append(profile)
        targets |= members
    pending = list(targets)
    while pending:
        current = pending.pop()
        for dependency in services[current].get("depends_on") or {}:
            if dependency not in targets:
                targets.add(dependency)
                pending.append(dependency)
    return sorted(targets), empty_profiles


def buildable(model: dict, targets: Iterable[str]) -> List[str]:
    return [name for name in targets if "build" in model["services"][name]]


def one_shot(body: dict) -> bool:
    return body.get("restart") == "no"


def standalone_jobs(model: dict, targets: Iterable[str]) -> List[str]:
    services = model["services"]
    selected = list(targets)
    awaited = {
        dependency
        for name in selected
        for dependency, rule in (services[name].get("depends_on") or {}).items()
        if rule.get("condition") == "service_completed_successfully"
    }
    return [name for name in selected if one_shot(services[name]) and name not in awaited]


def published_tcp_ports(model: dict) -> List[int]:
    ports = set()
    for body in model["services"].values():
        for port in body.get("ports") or []:
            if port.get("protocol", "tcp") == "tcp" and port.get("published"):
                ports.add(int(port["published"]))
    return sorted(ports)
