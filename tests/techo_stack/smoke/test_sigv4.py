import unittest
from datetime import datetime, timezone

from techo_stack.smoke.sigv4 import presign


class PresignTest(unittest.TestCase):
    def test_matches_the_published_aws_example(self):
        url = presign(
            "GET", "https://examplebucket.s3.amazonaws.com", "/test.txt",
            "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            expires=86400, now=datetime(2013, 5, 24, tzinfo=timezone.utc),
        )
        self.assertTrue(url.endswith(
            "X-Amz-Signature=aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404"))

    def test_signature_depends_on_the_host_that_will_be_used(self):
        moment = datetime(2026, 1, 1, tzinfo=timezone.utc)
        signatures = {
            presign("GET", endpoint, "/techo-files/a", "k", "s", now=moment).rsplit("=", 1)[1]
            for endpoint in ("http://s3:9000", "https://files.techo.localhost:8443")
        }
        self.assertEqual(len(signatures), 2)


if __name__ == "__main__":
    unittest.main()
