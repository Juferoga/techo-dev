import unittest

from techo_stack.smoke.totp import totp

RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


class TotpTest(unittest.TestCase):
    def test_rfc_6238_vectors(self):
        self.assertEqual(totp(RFC_SECRET, 59, digits=8), "94287082")
        self.assertEqual(totp(RFC_SECRET, 1111111109, digits=8), "07081804")
        self.assertEqual(totp(RFC_SECRET, 20000000000, digits=8), "65353130")

    def test_six_digits_by_default(self):
        self.assertEqual(totp(RFC_SECRET.lower(), 59), "287082")


if __name__ == "__main__":
    unittest.main()
