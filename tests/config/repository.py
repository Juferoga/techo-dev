import os
import re
import unittest
from pathlib import Path

from tests import ROOT

try:
    import yaml
except ImportError:
    yaml = None

CONTRACT_COPY = ROOT / "contract"
requires_yaml = unittest.skipIf(yaml is None, "PyYAML no está instalado; corre la etapa test del Dockerfile")


def load_yaml(path: Path):
    text = re.sub(r"\{\{.*?\}\}", "plantilla", path.read_text(encoding="utf-8"))
    return yaml.safe_load(text)


def compose_files():
    return [ROOT / "compose.yaml"] + sorted((ROOT / "compose").glob("*.yaml"))


def merged_compose():
    merged = {"services": {}, "volumes": {}, "secrets": {}, "configs": {}}
    for included in load_yaml(ROOT / "compose.yaml")["include"]:
        document = load_yaml(ROOT / included)
        for section, content in merged.items():
            content.update(document.get(section) or {})
    return merged


def table_rows(text: str, header_start: str):
    rows, inside = [], False
    for line in text.splitlines():
        if line.startswith(f"| {header_start} |"):
            inside = True
            continue
        if inside:
            if not line.startswith("|"):
                break
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if not set(cells[0]) <= {"-", " "}:
                rows.append(cells)
    return rows


def names_in(cell: str):
    return re.findall(r"`([^`]+)`", cell)


def contract_directory():
    configured = os.environ.get("TECHO_CONTRACTS_DIR")
    candidate = Path(configured) if configured else ROOT.parent.parent / "contratos"
    return candidate if (candidate / "reglas.md").is_file() else None
