import shutil
import subprocess
import tempfile
from pathlib import Path

from tests import ROOT
from techo_stack.settings import Paths

FAKE_KEY = "llave-de-prueba\n"


def temporary_paths(test_case) -> Paths:
    folder = Path(tempfile.mkdtemp(prefix="techo-test-"))
    test_case.addCleanup(shutil.rmtree, str(folder), True)
    shutil.copy(str(ROOT / ".env.example"), str(folder / ".env.example"))
    return Paths(folder)


class RecordingRunner:
    def __init__(self, results=None, stdout=b""):
        self.calls = []
        self.options = []
        self.results = results or (lambda command: 0)
        self.stdout = stdout

    def __call__(self, command, **options):
        self.calls.append(list(command))
        self.options.append(options)
        return subprocess.CompletedProcess(command, self.results(command), self.stdout, b"")


MODEL = {
    "services": {
        "caddy": {"build": {}, "ports": [{"published": "8443", "protocol": "tcp"}]},
        "postgres": {"build": {}, "ports": [{"published": "5432", "protocol": "tcp"}]},
        "mailpit": {},
        "loki": {"build": {}, "profiles": ["tools"]},
        "alloy": {
            "build": {},
            "profiles": ["tools"],
            "depends_on": {"loki": {}},
            "ports": [
                {"published": "12345", "protocol": "tcp"},
                {"published": "1514", "protocol": "udp"},
            ],
        },
        "grafana": {"build": {}, "profiles": ["tools"], "depends_on": {"caddy": {}}},
        "migrations": {
            "build": {},
            "profiles": ["services", "integrations"],
            "restart": "no",
            "depends_on": {"postgres": {"condition": "service_healthy"}},
        },
        "bot": {
            "build": {},
            "profiles": ["integrations"],
            "restart": "unless-stopped",
            "depends_on": {"migrations": {"condition": "service_completed_successfully"}},
            "ports": [{"published": "8301", "protocol": "tcp"}],
        },
    }
}
