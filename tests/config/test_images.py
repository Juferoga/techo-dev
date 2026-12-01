import re
import unittest

from tests import ROOT
from tests.config.repository import CONTRACT_COPY, merged_compose, names_in, requires_yaml, table_rows


def contract_images():
    text = (CONTRACT_COPY / "versiones.md").read_text(encoding="utf-8")
    return {names_in(row[1])[0] for row in table_rows(text, "Uso")}


def base_images(dockerfile):
    stages, bases = set(), []
    for line in dockerfile.read_text(encoding="utf-8").splitlines():
        match = re.match(r"FROM\s+(\S+)(?:\s+AS\s+(\S+))?", line)
        if match:
            if match.group(1) not in stages and match.group(1) != "scratch":
                bases.append(match.group(1))
            if match.group(2):
                stages.add(match.group(2))
    return bases


def version_of(image):
    return re.match(r"v?(\d+(?:\.\d+)*)", image.rsplit(":", 1)[1]).group(1)


class DockerfileTest(unittest.TestCase):
    def dockerfiles(self):
        return [ROOT / "Dockerfile"] + sorted((ROOT / "images").glob("*/Dockerfile"))

    def test_every_base_image_has_the_exact_contract_version(self):
        allowed = contract_images()
        for path in self.dockerfiles():
            for image in base_images(path):
                with self.subTest(path=str(path.relative_to(ROOT)), image=image):
                    self.assertIn(image, allowed)

    def test_root_dockerfile_has_a_test_stage_that_runs_the_tests(self):
        text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        stage = text.split("AS test\n", 1)[1]
        self.assertIn("RUN python -m unittest discover", stage)

    def test_dockerfiles_have_no_syntax_directive(self):
        for path in self.dockerfiles():
            self.assertNotIn("syntax=", path.read_text(encoding="utf-8"))


@requires_yaml
class ImageNameTest(unittest.TestCase):
    def test_compose_images_are_exact_and_own_images_follow_their_base(self):
        allowed = contract_images()
        for name, body in merged_compose()["services"].items():
            image = body["image"]
            with self.subTest(name):
                self.assertNotIn("latest", image)
                if image.endswith(":dev"):
                    self.assertEqual(image, f"techo/{name}:dev")
                    self.assertTrue(body["build"]["context"].startswith("../../../"))
                elif image.startswith("techo/"):
                    self.assertEqual(image.split(":")[0], f"techo/{name}")
                    dockerfile = ROOT / "images" / name / "Dockerfile"
                    self.assertEqual(body["build"]["context"], f"../images/{name}")
                    self.assertEqual(image.split(":")[1], version_of(base_images(dockerfile)[-1]))
                else:
                    self.assertIn(image, allowed)
                    self.assertNotIn("build", body)


if __name__ == "__main__":
    unittest.main()
