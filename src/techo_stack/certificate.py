from __future__ import annotations

import os

from techo_stack.compose import Compose
from techo_stack.credentials import ensure_private_directory
from techo_stack.errors import StackError
from techo_stack.settings import Paths

PUBLIC_MODE = 0o644


def extract(compose: Compose, paths: Paths) -> str:
    result = compose.run(
        ["exec", "-T", "caddy", "cat", "/public/root.crt"], capture=True, check=False
    )
    content = result.stdout.decode("ascii", "replace")
    if result.returncode != 0 or "BEGIN CERTIFICATE" not in content:
        raise StackError("no se pudo leer el certificado; confirma que caddy esté arriba")
    if "PRIVATE KEY" in content:
        raise StackError("el contenido recibido incluye una llave privada y no se guardará")
    ensure_private_directory(paths.local_directory)
    paths.root_certificate.write_text(content, encoding="ascii")
    os.chmod(str(paths.root_certificate), PUBLIC_MODE)
    return content


def instructions(path: str) -> str:
    return f"""Certificado raíz de Caddy guardado en:
  {path}

Este comando no lo instala. Si quieres que tu navegador confíe en los sitios de Techo,
hazlo tú con una de estas opciones y revisa antes de qué archivo se trata.

macOS (llavero de inicio de sesión, pide tu confirmación):
  security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db "{path}"
  Para quitarlo: security remove-trusted-cert "{path}"

Linux (Debian o Ubuntu):
  sudo cp "{path}" /usr/local/share/ca-certificates/techo-caddy.crt
  sudo update-ca-certificates

Firefox usa su propio almacén: Ajustes, Certificados, Ver certificados, Autoridades, Importar.

Solo para curl, sin instalar nada:
  curl --cacert "{path}" --resolve auth.techo.localhost:8443:127.0.0.1 https://auth.techo.localhost:8443/api/health

El certificado cambia si borras los volúmenes con techo-stack down -v. En ese caso quita el anterior
y repite estos pasos."""
