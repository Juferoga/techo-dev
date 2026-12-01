import io
import re
import string
import tokenize
import unittest

from tests import ROOT

ALLOWED_CHARACTERS = set(string.ascii_letters + string.digits + string.punctuation + " \t\n"
                         + "áéíóúüñÁÉÍÓÚÜÑ¿¡")
CONTAINER_FOLDERS = {"app", "bin", "certificates", "contracts", "data", "dev",
                     "docker-entrypoint-initdb.d", "etc", "loki", "opt", "public", "run", "sbin",
                     "tmp", "usr", "var"}
ROUTE_PREFIXES = {"a", "api", "Api", "API", "fake", "invoices", "leases", "login", "maintenance-requests", "payments",
                  "ruta", "techo-files", "units", "uploads"}
ABSOLUTE_PATH = re.compile(r"(?<![\w.\-/}$)\]>*+?\\~])/([A-Za-z_][\w.\-]*)(?=/)")
SKIPPED_FOLDERS = {".git", ".local", "__pycache__", "contract"}
HASH_COMMENTS = {".yaml", ".yml", ".sh", ".conf", ".txt", ".example"}
OTHER_COMMENTS = {".sql": "--", ".alloy": "//"}
HASH_FILES = {"Dockerfile", "Caddyfile", ".gitignore", ".dockerignore", "techo-stack"}


def repository_files():
    for path in sorted(ROOT.rglob("*")):
        relative = path.relative_to(ROOT)
        if path.is_file() and not SKIPPED_FOLDERS & set(relative.parts) and relative.name != ".env":
            yield path


def comment_lines(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    if lines and lines[0].startswith("#!"):
        lines[0] = ""
    marker = OTHER_COMMENTS.get(path.suffix)
    if marker is None and (path.suffix in HASH_COMMENTS or path.name in HASH_FILES):
        marker = "#"
    if marker is None:
        return []
    return [number for number, line in enumerate(lines, 1) if line.strip().startswith(marker)]


def python_comments(path):
    text = path.read_text(encoding="utf-8")
    tokens = tokenize.generate_tokens(io.StringIO(text).readline)
    return [token.start[0] for token in tokens
            if token.type == tokenize.COMMENT
            and not (token.start[0] == 1 and token.string.startswith("#!"))]


class StyleTest(unittest.TestCase):
    def test_there_are_no_comments(self):
        for path in repository_files():
            is_python = path.suffix == ".py" or path.name == "techo-stack"
            found = python_comments(path) if is_python else comment_lines(path)
            self.assertEqual(found, [], f"comentarios en {path.relative_to(ROOT)}")

    def test_text_only_uses_ascii_and_spanish_letters(self):
        for path in repository_files():
            found = sorted({hex(ord(character))
                            for character in set(path.read_text(encoding="utf-8")) - ALLOWED_CHARACTERS})
            self.assertEqual(found, [], f"caracteres en {path.relative_to(ROOT)}")

    def test_absolute_paths_belong_to_a_container_or_to_a_route(self):
        known = CONTAINER_FOLDERS | ROUTE_PREFIXES
        for path in repository_files():
            first_folders = set(ABSOLUTE_PATH.findall(path.read_text(encoding="utf-8")))
            self.assertEqual(sorted(first_folders - known), [], str(path.relative_to(ROOT)))


if __name__ == "__main__":
    unittest.main()
