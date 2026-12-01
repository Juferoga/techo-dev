from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Mapping

PROJECT_NAME = "techo"
PROFILES = ("apps", "apis", "services", "integrations", "tools")
CONTEXT_VARIABLE = "TECHO_DOCKER_CONTEXT"
SSH_HOST_VARIABLE = "TECHO_SSH_HOST"


@dataclass(frozen=True)
class Paths:
    root: Path

    @property
    def compose_file(self) -> Path:
        return self.root / "compose.yaml"

    @property
    def env_file(self) -> Path:
        return self.root / ".env"

    @property
    def env_example(self) -> Path:
        return self.root / ".env.example"

    @property
    def local_directory(self) -> Path:
        return self.root / ".local"

    @property
    def secrets_directory(self) -> Path:
        return self.local_directory / "secrets"

    @property
    def root_certificate(self) -> Path:
        return self.local_directory / "caddy-root.crt"

    @property
    def tunnel_state(self) -> Path:
        return self.local_directory / "tunnel.json"


def parse_env(text: str) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


@dataclass(frozen=True)
class Settings:
    paths: Paths
    values: Mapping[str, str]

    @property
    def docker_context(self) -> str:
        return self.values.get(CONTEXT_VARIABLE, "").strip()

    @property
    def ssh_host(self) -> str:
        return self.values.get(SSH_HOST_VARIABLE, "").strip()

    def require(self, name: str) -> str:
        value = self.values.get(name, "")
        if not value:
            raise KeyError(f"falta la variable {name} en .env")
        return value


def load_settings(paths: Paths, environment: Mapping[str, str]) -> Settings:
    values: Dict[str, str] = {}
    for source in (paths.env_example, paths.env_file):
        if source.is_file():
            values.update(parse_env(source.read_text(encoding="utf-8")))
    for key in list(values):
        if key in environment:
            values[key] = environment[key]
    return Settings(paths=paths, values=values)
