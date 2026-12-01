import unittest
from unittest import mock

from techo_stack.smoke import observability
from techo_stack.smoke.outcome import CheckFailed


class Response:
    def __init__(self, status, body):
        self.status = status
        self.body = body
        self.text = str(body)

    def json(self):
        return self.body


def frame(columns):
    fields = [{"name": name, "type": kind} for name, kind, _ in columns]
    return {"schema": {"fields": fields}, "data": {"values": [values for _, _, values in columns]}}


def board(*panels):
    return {"dashboard": {"title": "Tablero", "panels": [
        {"title": title, "datasource": {"uid": "techo-postgres"}, "targets": [{"refId": "A", "rawSql": "select 1"}]}
        for title in panels]}}


def grafana(answers):
    def call(context, method, path, body=None):
        if method == "GET":
            return answers["board"]
        return answers["query"].pop(0)
    return call


class DescribeFrameTest(unittest.TestCase):
    def test_a_single_number_is_shown_alone(self):
        text, nonzero, rows = observability.describe_frame(frame([("unidades", "number", [3])]))
        self.assertEqual((text, nonzero, rows), ("3", True, 1))

    def test_labels_and_many_columns_are_named(self):
        text, nonzero, _ = observability.describe_frame(frame([
            ("estado", "string", ["Libre", "Arrendada"]), ("unidades", "number", [3, 1.5])]))
        self.assertEqual(text, "Libre: unidades=3; Arrendada: unidades=1.50")
        self.assertTrue(nonzero)

    def test_zeros_and_nulls_are_not_data(self):
        self.assertFalse(observability.describe_frame(frame([("cuentas", "number", [0])]))[1])
        text, nonzero, _ = observability.describe_frame(frame([("segundos", "number", [None])]))
        self.assertEqual((text, nonzero), ("sin dato", False))


class BusinessDashboardsTest(unittest.TestCase):
    def run_with(self, query_results):
        answers = {"board": Response(200, board("Panel uno")), "query": list(query_results)}
        with mock.patch.object(observability, "grafana_admin", grafana(answers)):
            return observability.panel_samples(mock.Mock(), "techo-occupancy")

    def result(self, values):
        return Response(200, {"results": {"A": {"frames": [frame([("unidades", "number", values)])]}}})

    def test_a_panel_with_values_is_reported_with_its_sample(self):
        samples = self.run_with([self.result([4])])
        self.assertEqual(samples, [("Tablero", "Panel uno", "4", True)])

    def test_a_query_error_fails_with_the_panel_name(self):
        error = Response(200, {"results": {"A": {"error": "permission denied", "frames": []}}})
        with self.assertRaisesRegex(CheckFailed, "Panel uno.*permission denied"):
            self.run_with([error])

    def test_a_missing_dashboard_fails(self):
        answers = {"board": Response(404, {}), "query": []}
        with mock.patch.object(observability, "grafana_admin", grafana(answers)):
            with self.assertRaisesRegex(CheckFailed, "falta el tablero"):
                observability.panel_samples(mock.Mock(), "techo-occupancy")

    def test_empty_panels_tell_how_to_load_the_demo_data(self):
        empty = [("Mora", "Cuentas vencidas", "0", False)]
        with mock.patch.object(observability, "panel_samples", return_value=empty):
            with self.assertRaisesRegex(CheckFailed, "Mora / Cuentas vencidas.*demo load"):
                observability.business_dashboards(mock.Mock())

    def test_filled_panels_pass(self):
        filled = [("Mora", "Cuentas vencidas", "9", True)]
        with mock.patch.object(observability, "panel_samples", return_value=filled):
            self.assertIn("3 tableros y 3 paneles", observability.business_dashboards(mock.Mock()))


if __name__ == "__main__":
    unittest.main()
