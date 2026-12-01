import unittest

from techo_stack.smoke.context import eventually
from techo_stack.smoke.identity import one_time_code
from techo_stack.smoke.outcome import CheckFailed, CheckSkipped, expect
from techo_stack.smoke.runner import CHECKS, execute, select


class FakeContext:
    def __init__(self, problems=()):
        self.cleaned = False
        self.problems = list(problems)

    def clean_up(self):
        self.cleaned = True
        return self.problems


def passing(context):
    return "bien"


def failing(context):
    expect(False, "mal")


def skipped(context):
    raise CheckSkipped("no aplica")


class RunnerTest(unittest.TestCase):
    def run_checks(self, checks, context=None):
        context = context or FakeContext()
        lines = []
        code = execute(context, checks, write=lines.append)
        return code, lines, context

    def test_success_and_skip_return_zero(self):
        code, lines, context = self.run_checks([("a", "uno", passing), ("a", "dos", skipped)])
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1], "Resultado: 1 correctas, 0 con falla, 1 omitidas")
        self.assertTrue(context.cleaned)

    def test_one_failure_does_not_stop_the_rest(self):
        code, lines, _ = self.run_checks([("a", "uno", failing), ("a", "dos", passing)])
        self.assertEqual(code, 1)
        self.assertIn("FALLA    a: uno. CheckFailed: mal", lines)
        self.assertEqual(lines[-1], "Resultado: 1 correctas, 1 con falla, 0 omitidas")

    def test_cleanup_problems_fail_the_run(self):
        code, _, _ = self.run_checks([("a", "uno", passing)], FakeContext(["quedó algo"]))
        self.assertEqual(code, 1)

    def test_every_required_area_is_covered(self):
        groups = {check[0] for check in CHECKS}
        self.assertEqual(groups, {"contenedores", "postgres", "lldap", "authelia", "caddy",
                                  "colas", "s3", "recorrido", "observabilidad", "grafana"})
        self.assertEqual({check[0] for check in select(CHECKS, ["s3"])}, {"s3"})


class HelperTest(unittest.TestCase):
    def test_reads_the_code_from_the_registration_mail(self):
        text = "Hola\n\nUsa este codigo:\n\n  AB12CD34  \n\nGracias"
        self.assertEqual(one_time_code(text), "AB12CD34")
        with self.assertRaises(CheckFailed):
            one_time_code("sin codigo")

    def test_eventually_retries_until_true_or_reports(self):
        attempts = []

        def third_time():
            attempts.append(1)
            return len(attempts) == 3

        self.assertTrue(eventually(third_time, 1, 0))
        with self.assertRaises(CheckFailed):
            eventually(lambda: False, 0, 0)


if __name__ == "__main__":
    unittest.main()
