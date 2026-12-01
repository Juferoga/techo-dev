import json
import re
import unittest

from tests import ROOT
from tests.config.repository import CONTRACT_COPY, names_in, table_rows
from techo_stack.smoke.queues import QUEUES

CONFIG = (ROOT / "images" / "queue" / "elasticmq.conf").read_text(encoding="utf-8")
MAIN_QUEUE = re.compile(
    r"^  (techo-[a-z-]+) \{\n    defaultVisibilityTimeout = \d+ seconds\n    deadLettersQueue \{\n"
    r'      name = "([a-z-]+)"\n      maxReceiveCount = (\d+)\n    \}\n  \}',
    re.MULTILINE,
)


class QueueConfigurationTest(unittest.TestCase):
    def setUp(self):
        self.main = {name: (dead, int(count)) for name, dead, count in MAIN_QUEUE.findall(CONFIG)}
        self.dead = set(re.findall(r"^  (techo-[a-z-]+-dlq) \{\}", CONFIG, re.MULTILINE))

    def test_queues_are_exactly_the_destinations_of_the_routes(self):
        routes = json.loads((CONTRACT_COPY / "rutas.json").read_text(encoding="utf-8"))
        destinations = {queue for targets in routes.values() for queue in targets}
        self.assertEqual(set(self.main), destinations)
        self.assertEqual(set(QUEUES), destinations)

    def test_queues_match_the_messaging_contract(self):
        text = (CONTRACT_COPY / "mensajeria.md").read_text(encoding="utf-8")
        listed = {names_in(row[0])[0] for row in table_rows(text, "Cola")}
        self.assertEqual(set(self.main), listed)

    def test_each_queue_has_its_dead_letter_queue_after_five_attempts(self):
        for name, policy in self.main.items():
            self.assertEqual(policy, (f"{name}-dlq", 5), name)
        self.assertEqual(self.dead, {f"{name}-dlq" for name in self.main})


if __name__ == "__main__":
    unittest.main()
