from __future__ import annotations

import base64
import hashlib
import os
import secrets
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Tuple

from techo_stack.errors import StackError
from techo_stack.settings import Paths, parse_env

PRIVATE_MODE = 0o600
PRIVATE_DIRECTORY_MODE = 0o700
PBKDF2_ITERATIONS = 310000

RANDOM_SECRETS = (
    "authelia_session_secret",
    "authelia_storage_key",
    "authelia_oidc_hmac_secret",
    "lldap_jwt_secret",
    "lldap_key_seed",
    "grafana_admin_password",
    "grafana_secret_key",
)
OIDC_CLIENT_SECRETS = (
    "oidc_grafana_client_secret",
    "oidc_alb_portal_client_secret",
    "oidc_alb_admin_client_secret",
)
OIDC_CLIENT_SECRET_PATTERN = "oidc_*_client_secret*"
OIDC_PRIVATE_KEY = "authelia_oidc_private_key"


def secret_names() -> List[str]:
    names = list(RANDOM_SECRETS)
    names.append(OIDC_PRIVATE_KEY)
    for name in OIDC_CLIENT_SECRETS:
        names.extend((name, f"{name}_hash"))
    return names


def environment_name(secret_name: str) -> str:
    return f"TECHO_SECRET_{secret_name.upper()}"


def adapted_base64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii").rstrip("=").replace("+", ".")


def pbkdf2_digest(password: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> str:
    derived = hashlib.pbkdf2_hmac("sha512", password.encode("utf-8"), salt, iterations)
    return f"$pbkdf2-sha512${iterations}${adapted_base64(salt)}${adapted_base64(derived)}"


def generate_rsa_key() -> str:
    try:
        result = subprocess.run(
            ["openssl", "genrsa", "2048"], check=True, capture_output=True, text=True
        )
    except FileNotFoundError as error:
        raise StackError("no se encontró openssl, necesario para la llave OIDC") from error
    except subprocess.CalledProcessError as error:
        raise StackError(f"openssl no pudo generar la llave OIDC: {error.stderr}") from error
    return result.stdout


def write_private_file(path: Path, content: str) -> None:
    temporary = path.with_name(f"{path.name}.tmp")
    if temporary.exists():
        temporary.unlink()
    descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_MODE)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.chmod(str(temporary), PRIVATE_MODE)
    os.replace(str(temporary), str(path))


def ensure_private_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(str(path), PRIVATE_DIRECTORY_MODE)


def ensure_env_file(paths: Paths) -> List[str]:
    example = paths.env_example.read_text(encoding="utf-8")
    if not paths.env_file.exists():
        write_private_file(paths.env_file, example)
        return [".env"]
    os.chmod(str(paths.env_file), PRIVATE_MODE)
    current = paths.env_file.read_text(encoding="utf-8")
    present = parse_env(current)
    missing = [(key, value) for key, value in parse_env(example).items() if key not in present]
    if not missing:
        return []
    if current and not current.endswith("\n"):
        current += "\n"
    current += "".join(f"{key}={value}\n" for key, value in missing)
    write_private_file(paths.env_file, current)
    return [f".env: {key}" for key, _ in missing]


def has_content(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def ensure_secrets(paths: Paths, rsa_generator: Callable[[], str] = generate_rsa_key) -> List[str]:
    ensure_private_directory(paths.local_directory)
    ensure_private_directory(paths.secrets_directory)
    created: List[str] = []

    def create(name: str, content: str) -> None:
        write_private_file(paths.secrets_directory / name, content)
        created.append(name)

    for name in RANDOM_SECRETS:
        if not has_content(paths.secrets_directory / name):
            create(name, secrets.token_hex(32))
    if not has_content(paths.secrets_directory / OIDC_PRIVATE_KEY):
        create(OIDC_PRIVATE_KEY, rsa_generator())
    for name in OIDC_CLIENT_SECRETS:
        plain = paths.secrets_directory / name
        digest = paths.secrets_directory / f"{name}_hash"
        renewed = not has_content(plain)
        if renewed:
            create(name, secrets.token_hex(32))
        if renewed or not has_content(digest):
            value = plain.read_text(encoding="utf-8")
            create(digest.name, pbkdf2_digest(value, secrets.token_bytes(16)))
    for name in secret_names():
        os.chmod(str(paths.secrets_directory / name), PRIVATE_MODE)
    return created


def remove_unused_client_secrets(paths: Paths) -> List[str]:
    expected = set(secret_names())
    removed: List[str] = []
    for path in sorted(paths.secrets_directory.glob(OIDC_CLIENT_SECRET_PATTERN)):
        if path.name not in expected:
            path.unlink()
            removed.append(path.name)
    return removed


def read_secret(paths: Paths, name: str) -> str:
    path = paths.secrets_directory / name
    if not has_content(path):
        raise StackError(f"falta el secreto {name}; ejecuta techo-stack init")
    return path.read_text(encoding="utf-8")


def secret_environment(paths: Paths) -> Dict[str, str]:
    return {
        environment_name(name): (paths.secrets_directory / name).read_text(encoding="utf-8")
        for name in secret_names()
        if has_content(paths.secrets_directory / name)
    }


def initialize(paths: Paths) -> Tuple[List[str], List[str]]:
    created = ensure_env_file(paths) + ensure_secrets(paths)
    return created, remove_unused_client_secrets(paths)
