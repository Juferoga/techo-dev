import re
import unittest

from tests import ROOT

DOCUMENTS = ("README.md", "PATRONES.md")
EXTERNAL_OR_BIBLIOGRAPHY = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+|[^)\s]*referencias\.md[^)\s]*)\)")
IDENTIFIER = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)+")
OWN_DECISIONS = ("https://github.com/Juferoga/techo/blob/main/arquitectura/referencias.md"
                 "#25-decisiones-propias-del-proyecto")


def citations():
    return [(name, label, address) for name in DOCUMENTS
            for label, address in EXTERNAL_OR_BIBLIOGRAPHY.findall(
                (ROOT / name).read_text(encoding="utf-8"))]


class CitationTest(unittest.TestCase):
    def test_every_source_is_linked_with_its_bibliography_identifier(self):
        self.assertTrue(citations())
        for name, label, _ in citations():
            with self.subTest(document=name, label=label):
                self.assertIsNotNone(IDENTIFIER.fullmatch(label))

    def test_each_identifier_always_has_the_same_address(self):
        addresses = {}
        for _, label, address in citations():
            if not label.startswith("DP-"):
                addresses.setdefault(label, set()).add(address)
        self.assertEqual({label: found for label, found in addresses.items() if len(found) > 1}, {})

    def test_own_decisions_link_their_section_of_the_bibliography(self):
        own = [address for _, label, address in citations() if label.startswith("DP-")]
        self.assertTrue(own)
        self.assertEqual(set(own), {OWN_DECISIONS})

    def test_no_identifier_is_left_without_a_link(self):
        for name in DOCUMENTS:
            text = (ROOT / name).read_text(encoding="utf-8")
            bracketed = re.findall(rf"\[{IDENTIFIER.pattern}\](?!\()", text)
            self.assertEqual(bracketed, [], name)


if __name__ == "__main__":
    unittest.main()
