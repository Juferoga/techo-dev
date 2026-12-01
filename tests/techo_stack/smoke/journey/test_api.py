import json
import unittest

from techo_stack.smoke.journey.api import Api, evidence, require_files_host
from techo_stack.smoke.outcome import CheckFailed
from techo_stack.smoke.web import Response

PROBLEM = "application/problem+json"


def response(status, body, content_type="application/json", **headers):
    pairs = [("Content-Type", content_type)] + [(key.replace("_", "-"), value)
                                                 for key, value in headers.items()]
    return Response("https://portal.techo.localhost:8443/api/x", status, pairs,
                    json.dumps(body).encode("utf-8"))


class FakeBrowser:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def request(self, method, url, headers=None, body=None):
        self.requests.append((method, url, headers, body))
        return self.responses.pop(0)


class ApiTest(unittest.TestCase):
    def client(self, *responses):
        browser = FakeBrowser(*responses)
        return Api(browser, "https://portal.techo.localhost:8443", "inquilino.demo"), browser

    def test_an_unexpected_status_reports_request_response_and_request_id(self):
        client, _ = self.client(response(500, {"code": "INTERNAL_ERROR"}, X_Request_Id="abc"))
        with self.assertRaises(CheckFailed) as failure:
            client.post("/payments", {"amount": 5})
        message = str(failure.exception)
        for part in ("inquilino.demo", "POST https://portal.techo.localhost:8443/api/payments",
                     '"amount": 5', "respondió 500", "INTERNAL_ERROR", "X-Request-Id abc"):
            self.assertIn(part, message)

    def test_signatures_never_reach_the_report(self):
        text = evidence("PUT", "https://files.techo.localhost:8443/a?X-Amz-Signature=secreta", None,
                        response(403, {}))
        self.assertNotIn("secreta", text)

    def test_a_rejection_must_be_a_problem_document(self):
        client, _ = self.client(response(404, {"code": "NOT_FOUND"}, PROBLEM))
        self.assertEqual(client.rejected("GET", "/leases/1", 404), {"code": "NOT_FOUND"})
        client, _ = self.client(response(404, {"error": "x"}))
        with self.assertRaises(CheckFailed):
            client.rejected("GET", "/leases/1", 404)

    def test_items_walks_every_page(self):
        client, browser = self.client(response(200, {"items": [1, 2], "total": 3}),
                                      response(200, {"items": [3], "total": 3}))
        self.assertEqual(client.items("/leases"), [1, 2, 3])
        self.assertTrue(browser.requests[1][1].endswith("/api/leases?page=1&size=100"))

    def test_items_stops_on_an_empty_page(self):
        client, _ = self.client(response(200, {"items": [], "total": 9}))
        self.assertEqual(client.items("/invoices?status=PAID"), [])

    def test_presigned_urls_must_use_the_files_host(self):
        require_files_host("https://files.techo.localhost:8443/techo-files/a?x=1")
        for url in ("http://s3:9000/techo-files/a", "https://portal.techo.localhost:8443/a"):
            with self.subTest(url), self.assertRaises(CheckFailed):
                require_files_host(url)


if __name__ == "__main__":
    unittest.main()
