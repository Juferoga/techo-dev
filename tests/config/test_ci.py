import re
import unittest

from tests import ROOT
from tests.config.repository import CONTRACT_COPY, load_yaml, names_in, requires_yaml

WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
PRODUCTION_TAG = "v*"


def contract_triggers():
    text = (CONTRACT_COPY / "ci.md").read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if line.startswith("- Disparadores"))
    return names_in(line)


def contract_environments():
    text = (CONTRACT_COPY / "variables.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if line.startswith("| `APP_ENV` |"))
    local, *deployed = names_in(row.split("|")[3])
    return deployed


class EnvironmentTest(unittest.TestCase):
    def promotion_tags(self):
        return contract_triggers()[2:-1]

    def test_every_deployed_environment_has_its_promotion_tag(self):
        self.assertEqual(contract_environments(), ["dev", "staging", "prod"])
        expected = [PRODUCTION_TAG if name == "prod" else f"{name}-{PRODUCTION_TAG}"
                    for name in contract_environments()]
        self.assertEqual(self.promotion_tags(), expected)

    def test_readme_names_the_promotion_tags_of_the_contract(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        line = next(line for line in readme.splitlines() if line.startswith("| El CI corre en"))
        self.assertEqual(re.findall(r"`([a-z-]*v\*)`", line), self.promotion_tags())


@requires_yaml
class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.workflow = load_yaml(WORKFLOW)

    def test_triggers_match_the_contract(self):
        push, branch, *tags, pull_request = contract_triggers()
        triggers = self.workflow[True]
        self.assertEqual(set(triggers), {push, pull_request})
        self.assertEqual(triggers[push], {"branches": [branch], "tags": tags})
        self.assertIsNone(triggers[pull_request])

    def test_calls_the_python_workflow_with_minimum_permissions(self):
        job = self.workflow["jobs"]["ci"]
        self.assertEqual(job["uses"], "Juferoga/techo-ci/.github/workflows/python.yml@main")
        self.assertEqual(job["with"], {"build-runtime": False})
        self.assertEqual(self.workflow["permissions"], {"contents": "read"})


if __name__ == "__main__":
    unittest.main()
