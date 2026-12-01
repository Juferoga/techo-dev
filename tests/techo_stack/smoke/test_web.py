import socket
import threading
import unittest

from techo_stack.smoke.web import Browser, parse_cookie, send


class CookieTest(unittest.TestCase):
    def test_domain_cookie_reaches_subdomains_over_https_only(self):
        cookie, expired = parse_cookie(
            "s=1; domain=techo.localhost; path=/; HttpOnly; secure", "auth.techo.localhost")
        self.assertFalse(expired)
        self.assertTrue(cookie.matches("https", "portal.techo.localhost", "/"))
        self.assertFalse(cookie.matches("http", "portal.techo.localhost", "/"))
        self.assertFalse(cookie.matches("https", "otrotecho.localhost", "/"))

    def test_host_cookie_stays_on_its_host_and_path(self):
        cookie, _ = parse_cookie("g=1; Path=/login", "grafana.techo.localhost")
        self.assertTrue(cookie.matches("https", "grafana.techo.localhost", "/login/generic_oauth"))
        self.assertFalse(cookie.matches("https", "grafana.techo.localhost", "/loginx"))
        self.assertFalse(cookie.matches("https", "auth.techo.localhost", "/login"))

    def test_expired_cookies_are_detected(self):
        self.assertTrue(parse_cookie("s=1; Max-Age=0", "a")[1])
        self.assertTrue(parse_cookie("s=1; Expires=Thu, 01 Jan 1970 00:00:00 GMT", "a")[1])
        self.assertTrue(parse_cookie("s=; Path=/", "a")[1])


class RequestRecorder:
    def __init__(self):
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(1)
        self.port = self.server.getsockname()[1]
        self.received = b""
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        connection, _ = self.server.accept()
        with connection:
            while b"\r\n\r\n" not in self.received:
                self.received += connection.recv(4096)
            connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

    def lines(self):
        self.thread.join(5)
        self.server.close()
        return self.received.decode("ascii").split("\r\n")


class WireTest(unittest.TestCase):
    FORGED = [("Remote-User", "uno"), ("Remote-User", "dos"), ("remote-user", "tres"),
              ("Remote_User", "cuatro"), ("REMOTE.USER", "cinco")]

    def assert_sent_untouched(self, lines):
        for name, value in self.FORGED:
            self.assertIn(f"{name}: {value}", lines)

    def test_repeated_headers_and_spellings_reach_the_wire_untouched(self):
        recorder = RequestRecorder()
        send("GET", f"http://ejemplo.localhost:{recorder.port}/", self.FORGED)
        self.assert_sent_untouched(recorder.lines())

    def test_browser_keeps_them_too(self):
        recorder = RequestRecorder()
        Browser("sin-uso").get(f"http://ejemplo.localhost:{recorder.port}/", self.FORGED)
        lines = recorder.lines()
        self.assert_sent_untouched(lines)
        self.assertIn("Accept: text/html", lines)
        self.assertEqual(sum(line.startswith("Host:") for line in lines), 1)


if __name__ == "__main__":
    unittest.main()
