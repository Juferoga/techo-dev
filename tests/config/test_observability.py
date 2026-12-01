import json
import unittest

from tests import ROOT
from tests.config.repository import load_yaml, merged_compose, requires_yaml
from techo_stack.smoke.observability import APPLICATION_JOBS, DASHBOARD, DATASOURCES, JOBS

IMAGES = ROOT / "images"


@requires_yaml
class ObservabilityTest(unittest.TestCase):
    def datasources(self):
        path = IMAGES / "grafana" / "provisioning" / "datasources" / "datasources.yaml"
        return {item["uid"]: item for item in load_yaml(path)["datasources"]}

    def test_prometheus_scrapes_only_services_that_exist(self):
        jobs = load_yaml(IMAGES / "prometheus" / "prometheus.yml")["scrape_configs"]
        self.assertEqual({job["job_name"] for job in jobs}, set(JOBS) | set(APPLICATION_JOBS))
        services = set(merged_compose()["services"])
        for job in jobs:
            for target in job["static_configs"][0]["targets"]:
                self.assertIn(target.split(":")[0], services)

    def test_every_application_with_metrics_is_scraped_on_its_own_port(self):
        applications = merged_compose()["services"]
        jobs = {job["job_name"]: job["static_configs"][0]["targets"]
                for job in load_yaml(IMAGES / "prometheus" / "prometheus.yml")["scrape_configs"]}
        for name in APPLICATION_JOBS:
            self.assertEqual(jobs[name], [f"{name}:{applications[name]['environment']['PORT']}"])
        self.assertFalse({"web", "admin"} & set(jobs))

    def test_health_dashboard_shows_every_application(self):
        dashboard = json.loads(
            (IMAGES / "grafana" / "dashboards" / "infrastructure-health.json").read_text(encoding="utf-8"))
        panel = next(item for item in dashboard["panels"] if item["id"] == 10)
        self.assertEqual(panel["targets"][0]["expr"], 'up{job=~"' + "|".join(APPLICATION_JOBS) + '"}')
        identifiers = [item["id"] for item in dashboard["panels"]]
        self.assertEqual(len(identifiers), len(set(identifiers)))

    def test_datasources_are_provisioned_with_the_read_only_user(self):
        sources = self.datasources()
        self.assertEqual(set(sources), set(DATASOURCES))
        postgres = sources["techo-postgres"]
        self.assertEqual(postgres["user"], "grafana_reader")
        self.assertEqual(postgres["secureJsonData"]["password"], "$GRAFANA_DB_PASSWORD")

    def test_health_dashboard_uses_only_provisioned_datasources(self):
        dashboard = json.loads(
            (IMAGES / "grafana" / "dashboards" / "infrastructure-health.json").read_text(encoding="utf-8"))
        self.assertEqual(dashboard["uid"], DASHBOARD)
        used = {panel["datasource"]["uid"] for panel in dashboard["panels"]}
        self.assertEqual(used, set(DATASOURCES))


if __name__ == "__main__":
    unittest.main()
