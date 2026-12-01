import json
import unittest

from techo_stack.demo.dataset import (
    CAMPUSES, CATEGORIES, PRIORITIES, build_demo_dataset, render_json,
)

CAMPUS_CODES = {"INGENIERIA", "MACARENA", "TECNOLOGICA", "VIVERO", "ASAB", "BOSA"}
UNIT_STATUSES = {"AVAILABLE", "LEASED", "UNDER_REPAIR"}
REQUEST_STATUSES = {"OPEN", "ASSIGNED", "IN_PROGRESS", "CLOSED", "CANCELLED"}


class DemoDatasetTest(unittest.TestCase):
    def test_generation_is_deterministic_for_the_same_seed(self):
        first = build_demo_dataset(seed=42, count=3)
        second = build_demo_dataset(seed=42, count=3)
        self.assertEqual(first, second)

    def test_only_fake_emails_and_toy_identifiers_are_generated(self):
        data = json.loads(render_json(seed=20261201, count=4))
        self.assertEqual(len(data["buildings"]), 4)
        self.assertEqual(len(data["leases"]), 4)
        for person in data["people"]:
            self.assertTrue(person["email"].endswith("@techo.test"))
            self.assertTrue(person["documentNumber"].startswith("99000"))
            self.assertTrue(person["phone"].startswith("300000"))
        for building in data["buildings"]:
            self.assertIn("(ficticio)", building["address"])

    def test_values_are_accepted_by_the_admin_api(self):
        data = build_demo_dataset()
        self.assertTrue({campus for campus, _, _ in CAMPUSES} <= CAMPUS_CODES)
        self.assertTrue({item["campus"] for item in data["buildings"]} <= CAMPUS_CODES)
        self.assertTrue({item["status"] for item in data["units"]} <= UNIT_STATUSES)
        self.assertTrue({item["type"] for item in data["units"]} <= {"ROOM", "STUDIO", "APARTMENT"})
        self.assertTrue({item["category"] for item in data["maintenanceRequests"]} <= set(CATEGORIES))
        self.assertTrue({item["priority"] for item in data["maintenanceRequests"]} <= set(PRIORITIES))
        for lease in data["leases"]:
            self.assertTrue(1 <= lease["paymentDay"] <= 28)

    def test_every_unit_state_and_request_state_is_represented(self):
        data = build_demo_dataset()
        self.assertEqual({item["status"] for item in data["units"]}, UNIT_STATUSES)
        self.assertEqual({item["targetStatus"] for item in data["maintenanceRequests"]}, REQUEST_STATUSES)
        closed = [item["hoursOpen"] for item in data["maintenanceRequests"] if item["targetStatus"] == "CLOSED"]
        self.assertGreater(len(set(closed)), 1)

    def test_every_lease_and_request_points_to_a_leased_unit_and_a_known_person(self):
        data = build_demo_dataset()
        leased = {item["code"] for item in data["units"] if item["status"] == "LEASED"}
        people = {item["userId"]: item["group"] for item in data["people"]}
        self.assertEqual({item["unitCode"] for item in data["leases"]}, leased)
        for item in data["leases"]:
            self.assertEqual(people[item["tenantUserId"]], "inquilinos")
            self.assertEqual(people[item["ownerUserId"]], "propietarios")
        for item in data["maintenanceRequests"]:
            self.assertIn(item["unitCode"], leased)
            self.assertEqual(people[item["technicianUserId"]], "tecnicos")
        self.assertEqual(len({item["description"] for item in data["maintenanceRequests"]}),
                         len(data["maintenanceRequests"]))

    def test_the_payment_profiles_leave_paid_partial_and_overdue_accounts(self):
        profiles = {item["paymentProfile"] for item in build_demo_dataset()["leases"]}
        self.assertEqual(profiles, {"UP_TO_DATE", "PARTIAL", "DELINQUENT"})


if __name__ == "__main__":
    unittest.main()
