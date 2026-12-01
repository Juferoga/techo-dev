import re
import unittest

from tests import ROOT
from techo_stack.settings import Paths

PROJECT_OUTPUT = {".env", ".env.*", "!.env.example", ".local/", "__pycache__/", "*.pyc"}
SYSTEM_AND_EDITOR_FILES = {".DS_Store", "._*", "Thumbs.db", "*~", "*.swp", "*.swo"}
LOCAL_ONLY_FILES = (".env", ".env.tmp", ".local/caddy-root.crt", ".local/tunnel.json",
                    ".local/secrets/authelia_oidc_private_key", ".git/config",
                    "src/techo_stack/__pycache__/cli.cpython-312.pyc",
                    "tests/__pycache__/__init__.cpython-312.pyc")
WHOLE_CONTEXT = "."


def lines_of(path):
    return path.read_text(encoding="utf-8").splitlines()


def expression(pattern):
    tokens = re.split(r"(\*\*/|\*|\?)", pattern)
    wildcards = {"**/": "(?:.*/)?", "*": "[^/]*", "?": "[^/]"}
    return "".join(wildcards.get(token, re.escape(token)) for token in tokens)


def matches(pattern, path):
    parts = path.split("/")
    prefixes = ["/".join(parts[:length]) for length in range(1, len(parts) + 1)]
    return any(re.fullmatch(expression(pattern), prefix) for prefix in prefixes)


def enters_context(rules, path):
    included = True
    for rule in rules:
        if matches(rule.lstrip("!"), path):
            included = rule.startswith("!")
    return included


def copied_sources(dockerfile):
    sources = []
    for line in lines_of(dockerfile):
        instruction, *arguments = line.split() or [""]
        if instruction in ("COPY", "ADD") and not any(item.startswith("--from") for item in arguments):
            paths = [item for item in arguments if not item.startswith("--")]
            sources.extend(paths[:-1])
    return sources


def files_under(folder):
    candidates = [folder] if folder.is_file() else folder.rglob("*")
    return [path for path in candidates if path.is_file() and "__pycache__" not in path.parts]


def image_contexts():
    return sorted(path.parent for path in (ROOT / "images").glob("*/Dockerfile"))


class GitIgnoreTest(unittest.TestCase):
    def test_names_only_project_output_and_common_system_and_editor_files(self):
        lines = lines_of(ROOT / ".gitignore")
        self.assertEqual(sorted(lines), sorted(PROJECT_OUTPUT | SYSTEM_AND_EDITOR_FILES))

    def test_everything_the_command_writes_is_the_env_file_or_lives_in_the_local_folder(self):
        paths = Paths(ROOT)
        self.assertEqual(paths.env_file.relative_to(ROOT).parts, (".env",))
        for written in (paths.local_directory, paths.secrets_directory, paths.root_certificate,
                        paths.tunnel_state):
            self.assertEqual(written.relative_to(ROOT).parts[0], ".local", str(written))


class DockerIgnoreTest(unittest.TestCase):
    def test_every_build_context_is_an_allow_list(self):
        for context in [ROOT] + image_contexts():
            with self.subTest(str(context.relative_to(ROOT))):
                first, *allowed = lines_of(context / ".dockerignore")
                self.assertEqual(first, "*")
                self.assertTrue(allowed)
                for rule in allowed:
                    self.assertTrue(rule.startswith("!"), rule)

    def test_each_image_context_receives_exactly_what_its_dockerfile_copies(self):
        self.assertTrue(image_contexts())
        for context in image_contexts():
            with self.subTest(context.name):
                needed = set()
                for source in copied_sources(context / "Dockerfile"):
                    found = files_under(context / source)
                    self.assertTrue(found, f"{context.name} no tiene {source}")
                    needed |= {path.relative_to(context).as_posix() for path in found}
                rules = lines_of(context / ".dockerignore")
                available = {path.relative_to(context).as_posix() for path in files_under(context)}
                self.assertEqual({path for path in available if enters_context(rules, path)}, needed)
                for rule in rules[1:]:
                    self.assertTrue(any(matches(rule[1:], path) for path in needed), rule)

    def test_root_context_receives_what_the_test_stage_reads(self):
        self.assertEqual(copied_sources(ROOT / "Dockerfile"), ["requirements-test.txt", WHOLE_CONTEXT])
        rules = lines_of(ROOT / ".dockerignore")
        expected = [ROOT / name for name in (".dockerignore", ".env.example", ".gitignore",
                                             ".github/workflows/ci.yml", "Dockerfile",
                                             "LICENSE", "PATRONES.md", "README.md",
                                             "bin/techo-stack",
                                             "compose.yaml", "requirements-test.txt")]
        for folder in ("compose", "contract", "images", "src", "tests"):
            expected.extend(files_under(ROOT / folder))
        for path in expected:
            relative = path.relative_to(ROOT).as_posix()
            self.assertTrue(path.is_file(), relative)
            self.assertTrue(enters_context(rules, relative), relative)

    def test_local_files_stay_out_of_every_build_context(self):
        for context in [ROOT] + image_contexts():
            rules = lines_of(context / ".dockerignore")
            for path in LOCAL_ONLY_FILES:
                with self.subTest(context=str(context.relative_to(ROOT)), path=path):
                    self.assertFalse(enters_context(rules, path))


if __name__ == "__main__":
    unittest.main()
