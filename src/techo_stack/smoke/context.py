from __future__ import annotations

import time
from typing import Callable, List, Optional

from techo_stack.compose import Compose
from techo_stack.settings import Settings
from techo_stack.smoke.outcome import CheckFailed
from techo_stack.smoke.web import Browser

PORTAL = "https://portal.techo.localhost:8443"
ADMIN = "https://admin.techo.localhost:8443"
AUTH = "https://auth.techo.localhost:8443"
FILES = "https://files.techo.localhost:8443"
GRAFANA = "https://grafana.techo.localhost:8443"
PORTAL_APPLICATIONS = ("web", "portal-api")
ADMIN_APPLICATIONS = ("admin", "admin-api")


class SmokeContext:
    def __init__(self, settings: Settings, compose: Compose):
        self.settings = settings
        self.compose = compose
        self.ca_file = str(settings.paths.root_certificate)
        self.model = compose.model()
        self.cleanups: List[Callable[[], None]] = []
        self.temporary_user = None
        self.temporary_outsider = None
        self.temporary_session: Optional[Browser] = None
        self.outsider_session: Optional[Browser] = None
        self.second_factor_session: Optional[Browser] = None
        self.outsider_second_factor_session: Optional[Browser] = None

    def value(self, name: str) -> str:
        return self.settings.require(name)

    def browser(self) -> Browser:
        return Browser(self.ca_file)

    def exec(self, service: str, arguments, input_data=None, check=True, environment=None, timeout=60):
        command = ["exec", "-T"]
        for key, value in (environment or {}).items():
            command += ["--env", f"{key}={value}"]
        result = self.compose.run(
            command + [service] + list(arguments),
            capture=True,
            check=False,
            input_data=input_data,
            timeout=timeout,
        )
        if check and result.returncode != 0:
            detail = result.stderr.decode("utf-8", "replace").strip()
            raise CheckFailed(f"falló un comando en {service} ({result.returncode}): {detail[:400]}")
        return result

    def running_services(self) -> List[str]:
        return [item["Service"] for item in self.compose.containers() if item.get("State") == "running"]

    def add_cleanup(self, action: Callable[[], None]) -> None:
        self.cleanups.append(action)

    def clean_up(self) -> List[str]:
        problems = []
        while self.cleanups:
            action = self.cleanups.pop()
            try:
                action()
            except Exception as error:
                problems.append(str(error))
        return problems


def eventually(action: Callable[[], object], seconds: float, pause: float = 2.0):
    deadline = time.monotonic() + seconds
    while True:
        try:
            result = action()
            if result:
                return result
            failure = CheckFailed("no se cumplió la condición a tiempo")
        except (CheckFailed, OSError, ValueError) as error:
            failure = error
        if time.monotonic() > deadline:
            raise failure
        time.sleep(pause)
