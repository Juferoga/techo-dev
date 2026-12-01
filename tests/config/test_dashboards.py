import json
import re
import unittest

from tests import ROOT
from techo_stack.smoke.observability import BUSINESS_DASHBOARDS

DASHBOARDS = ROOT / "images" / "grafana" / "dashboards"
ALLOWED_SCHEMAS = {"contracts", "payments", "maintenance"}
PERSONAL_COLUMNS = ("user_id", "email", "document", "phone", "full_name", "description", "closing_notes",
                    "reference", "idempotency", "response_body", "address")
FILES = {
    "techo-occupancy": "business-occupancy.json",
    "techo-delinquency": "business-delinquency.json",
    "techo-maintenance-times": "business-maintenance.json",
}


def load(name):
    return json.loads((DASHBOARDS / name).read_text(encoding="utf-8"))


def queries(dashboard):
    return [(panel["title"], target["rawSql"]) for panel in dashboard["panels"] for target in panel["targets"]]


class BusinessDashboardsTest(unittest.TestCase):
    def test_the_three_dashboards_are_provisioned_files(self):
        self.assertEqual(set(FILES), set(BUSINESS_DASHBOARDS))
        for uid, name in FILES.items():
            dashboard = load(name)
            self.assertEqual(dashboard["uid"], uid)
            self.assertFalse(dashboard["editable"])
            self.assertTrue(dashboard["panels"])

    def test_every_panel_reads_from_the_postgres_source_and_ids_do_not_repeat(self):
        for name in FILES.values():
            dashboard = load(name)
            identifiers = [panel["id"] for panel in dashboard["panels"]]
            self.assertEqual(len(identifiers), len(set(identifiers)))
            for panel in dashboard["panels"]:
                self.assertEqual(panel["datasource"]["uid"], "techo-postgres")
                for target in panel["targets"]:
                    self.assertEqual(target["datasource"]["uid"], "techo-postgres")
                    self.assertTrue(target["rawQuery"])

    def test_queries_only_select_from_the_three_business_schemas(self):
        for name in FILES.values():
            for title, sql in queries(load(name)):
                with self.subTest(panel=title):
                    self.assertTrue(sql.lstrip().lower().startswith("select"))
                    self.assertNotRegex(sql.lower(), r"\b(insert|update|delete|drop|alter|create|grant)\b")
                    tables = re.findall(r"\b(?:from|join)\s+([a-z_]+)\.[a-z_]+", sql)
                    self.assertTrue(tables)
                    self.assertTrue(set(tables) <= ALLOWED_SCHEMAS, tables)

    def test_panels_show_aggregates_never_personal_columns(self):
        for name in FILES.values():
            for title, sql in queries(load(name)):
                with self.subTest(panel=title):
                    self.assertFalse([word for word in PERSONAL_COLUMNS if word in sql.lower()])
                    self.assertNotIn("select *", sql.lower())

    def test_the_interface_is_in_spanish(self):
        titles = {"techo-occupancy": "Ocupación de unidades", "techo-delinquency": "Mora de cobros",
                  "techo-maintenance-times": "Tiempos de mantenimiento"}
        for uid, name in FILES.items():
            dashboard = load(name)
            self.assertEqual(dashboard["title"], titles[uid])
            for panel in dashboard["panels"]:
                self.assertRegex(panel["title"], r"^[A-ZÁÉÍÓÚÑ][a-záéíóúñ ]")

    def test_the_occupancy_dashboard_counts_the_three_unit_states(self):
        sql = " ".join(sql for _, sql in queries(load("business-occupancy.json")))
        for status in ("AVAILABLE", "LEASED", "UNDER_REPAIR"):
            self.assertIn(f"'{status}'", sql)

    def test_the_delinquency_dashboard_counts_overdue_accounts_and_their_amount(self):
        titles = {panel["title"] for panel in load("business-delinquency.json")["panels"]}
        self.assertTrue({"Cuentas vencidas", "Monto vencido"} <= titles)
        sql = " ".join(sql for _, sql in queries(load("business-delinquency.json")))
        self.assertIn("status = 'OVERDUE'", sql)
        self.assertIn("total_amount - paid_amount", sql)

    def test_the_maintenance_dashboard_measures_open_to_closed_and_counts_by_state(self):
        sql = " ".join(sql for _, sql in queries(load("business-maintenance.json")))
        self.assertIn("closed_at - created_at", sql)
        self.assertIn("percentile_cont", sql)
        self.assertIn("group by status", sql)


class HealthDashboardTest(unittest.TestCase):
    def test_the_functions_have_their_own_panels(self):
        expressions = " ".join(target["expr"] for panel in load("infrastructure-health.json")["panels"]
                               for target in panel["targets"] if "expr" in target)
        self.assertIn("techo_receipts_processed_total", expressions)
        self.assertIn("reminders_runs_total", expressions)
        self.assertIn("reminders_events_published_total", expressions)
        self.assertIn("reminders_http_requests_total", expressions)

    def test_panels_do_not_overlap(self):
        taken = set()
        for panel in load("infrastructure-health.json")["panels"]:
            place = panel["gridPos"]
            cells = {(column, row) for column in range(place["x"], place["x"] + place["w"])
                     for row in range(place["y"], place["y"] + place["h"])}
            self.assertFalse(taken & cells, panel["title"])
            taken |= cells


if __name__ == "__main__":
    unittest.main()
