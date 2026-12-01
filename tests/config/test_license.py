import hashlib
import unittest

from tests import ROOT

GPL_VERSION_2_SHA256 = "8177f97513213526df2cf6184d8ff986c675afb514d4e68a404010521b880643"


class LicenseTest(unittest.TestCase):
    def test_license_is_the_complete_official_text_of_the_gpl_version_2(self):
        digest = hashlib.sha256((ROOT / "LICENSE").read_bytes()).hexdigest()
        self.assertEqual(digest, GPL_VERSION_2_SHA256)

    def test_readme_declares_the_license(self):
        section = (ROOT / "README.md").read_text(encoding="utf-8").split("\n## Licencia\n", 1)[1]
        self.assertIn("(LICENSE)", section)
        self.assertIn("`GPL-2.0-only`", section)


if __name__ == "__main__":
    unittest.main()
