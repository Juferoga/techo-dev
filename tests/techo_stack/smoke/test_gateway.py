import unittest

from techo_stack.smoke.directory import TemporaryUser
from techo_stack.smoke.gateway import SPOOFED, identity_problems, parse_echo
from techo_stack.smoke.outcome import CheckFailed

MEMBER = TemporaryUser("ana", "x", "ana@techo.test", "Ana Prueba", ("inquilinos", "admins"))
OUTSIDER = TemporaryUser("leo", "x", "leo@techo.test", "Leo Prueba", ())


def headers_for(user, **extra):
    headers = {"remote-user": [user.name], "remote-email": [user.email],
               "remote-name": [user.display_name]}
    if user.groups:
        headers["remote-groups"] = ["admins,inquilinos"]
    headers.update({name.replace("__", "."): value for name, value in extra.items()})
    return headers


class EchoTest(unittest.TestCase):
    def test_keeps_every_line_with_its_spelling_separator(self):
        payload = parse_echo("techo-echo 8101\nGET /a/b?c=1 HTTP/1.1\n"
                             "Remote-User: uno\nremote-user: dos\nRemote_User: tres\n")
        self.assertEqual((payload["port"], payload["path"]), ("8101", "/a/b"))
        self.assertEqual(payload["headers"], {"remote-user": ["uno", "dos"], "remote_user": ["tres"]})

    def test_rejects_an_answer_from_somewhere_else(self):
        with self.assertRaises(CheckFailed):
            parse_echo("Not Found")


class IdentityTest(unittest.TestCase):
    def test_accepts_only_what_authelia_says(self):
        self.assertEqual(identity_problems(headers_for(MEMBER), MEMBER), [])
        self.assertEqual(identity_problems(headers_for(OUTSIDER), OUTSIDER), [])

    def test_every_kind_of_forgery_is_a_problem(self):
        for name in ("remote-extra", "remote_user", "remote__groups", "x-api-key", "x_api_key",
                     "x__api__key"):
            with self.subTest(name):
                found = identity_problems(headers_for(MEMBER, **{name: ["intruso"]}), MEMBER)
                self.assertEqual(len(found), 1, found)

    def test_repeated_or_replaced_values_are_a_problem(self):
        for values in (["ana", "intruso"], ["intruso"]):
            headers = headers_for(MEMBER)
            headers["remote-user"] = values
            self.assertEqual(len(identity_problems(headers, MEMBER)), 1)

    def test_a_user_without_groups_cannot_receive_forged_ones(self):
        headers = headers_for(OUTSIDER)
        headers["remote-groups"] = ["admins"]
        self.assertEqual(len(identity_problems(headers, OUTSIDER)), 1)

    def test_missing_identity_is_a_problem(self):
        self.assertEqual(len(identity_problems({}, MEMBER)), 4)

    def test_forgeries_cover_case_underscore_dot_and_repetition(self):
        names = [name for name, _ in SPOOFED]
        self.assertGreater(names.count("Remote-User"), 1)
        self.assertGreater(names.count("X-Api-Key"), 1)
        for spelling in ("REMOTE-USER", "remote-user", "Remote_User", "Remote.User", "x-api-key",
                         "X_Api_Key", "X-Api_Key", "X.Api.Key"):
            self.assertIn(spelling, names)


if __name__ == "__main__":
    unittest.main()
