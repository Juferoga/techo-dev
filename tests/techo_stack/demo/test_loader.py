import datetime
import unittest
from unittest import mock

from techo_stack.demo import loader
from techo_stack.smoke.outcome import CheckFailed

IDENTIFIER = "4d61a32b-bce8-459b-ab23-9e1c6b758710"


class FakeApi:
    def __init__(self, listing=None):
        self.listing = listing or {}
        self.calls = []

    def items(self, path):
        return self.listing.get(path, [])

    def post(self, path, body=None, statuses=(200, 201), headers=None):
        self.calls.append(("post", path, body))
        return {"id": f"nuevo-{len(self.calls)}", "version": 1, "created": 1}

    def put(self, path, body, statuses=(200,)):
        self.calls.append(("put", path, body))
        return {"id": "reparacion", "version": 2}

    def delete(self, path):
        self.calls.append(("delete", path, None))


def sent(api, verb):
    return [call for call in api.calls if call[0] == verb]


class CalendarTest(unittest.TestCase):
    def test_months_back_crosses_the_year(self):
        self.assertEqual(loader.months_back(datetime.date(2026, 2, 10), 3), datetime.date(2025, 11, 1))
        self.assertEqual(loader.months_back(datetime.date(2026, 12, 1), 0), datetime.date(2026, 12, 1))

    def test_periods_run_from_the_oldest_to_the_current_month(self):
        self.assertEqual(loader.periods_since(datetime.date(2026, 12, 1), 3),
                         ["2026-09", "2026-10", "2026-11", "2026-12"])

    def test_names_are_split_for_the_directory(self):
        self.assertEqual(loader.name_parts("Ana Maria Gomez"), ("Ana", "Maria Gomez"))
        self.assertEqual(loader.name_parts("Ana"), ("Ana", "Ana"))


class SettlementTest(unittest.TestCase):
    def invoice(self, period="2026-10", pending=1000, paid=0):
        return {"period": period, "pendingAmount": pending, "paidAmount": paid}

    def test_a_tenant_up_to_date_pays_every_past_invoice_in_full_but_not_the_current_one(self):
        self.assertEqual(loader.settle_amount("UP_TO_DATE", self.invoice(), False, "2026-12"), 1000)
        self.assertEqual(loader.settle_amount("UP_TO_DATE", self.invoice("2026-12"), False, "2026-12"), 0)

    def test_a_partial_tenant_pays_half_of_the_oldest_invoice_only(self):
        self.assertEqual(loader.settle_amount("PARTIAL", self.invoice(), True, "2026-12"), 500)
        self.assertEqual(loader.settle_amount("PARTIAL", self.invoice(), False, "2026-12"), 0)

    def test_a_delinquent_tenant_pays_nothing(self):
        self.assertEqual(loader.settle_amount("DELINQUENT", self.invoice(), True, "2026-12"), 0)

    def test_nothing_is_paid_twice(self):
        self.assertEqual(loader.settle_amount("UP_TO_DATE", self.invoice(pending=0, paid=1000), False, "2026-12"), 0)
        self.assertEqual(loader.settle_amount("PARTIAL", self.invoice(pending=500, paid=500), True, "2026-12"), 0)


class EnsureTest(unittest.TestCase):
    DATASET = {
        "buildings": [{"code": "ED-01", "name": "Residencia Uno", "campus": "VIVERO", "address": "Calle (ficticio)",
                       "ownerUserId": "propietario.demo.01"}],
        "units": [
            {"buildingCode": "ED-01", "code": "ED-01-101", "type": "ROOM", "bedrooms": 1, "areaSqm": 20,
             "monthlyRent": 700000, "status": "LEASED"},
            {"buildingCode": "ED-01", "code": "ED-01-102", "type": "ROOM", "bedrooms": 1, "areaSqm": 18,
             "monthlyRent": 600000, "status": "UNDER_REPAIR"},
        ],
        "leases": [{"unitCode": "ED-01-101", "tenantUserId": "inquilino.demo.01", "startMonthsAgo": 3,
                    "paymentDay": 5, "monthlyRent": 700000, "guarantorName": "Persona Ficticia"}],
    }

    def test_an_existing_building_is_reused(self):
        api = FakeApi({"/buildings": [{"id": "b1", "name": "Residencia Uno"}]})
        found = loader.ensure_buildings(api, self.DATASET)
        self.assertEqual(found["ED-01"]["id"], "b1")
        self.assertEqual(api.calls, [])

    def test_a_new_building_is_created_for_its_owner(self):
        api = FakeApi()
        loader.ensure_buildings(api, self.DATASET)
        body = sent(api, "post")[0][2]
        self.assertEqual((body["ownerUserId"], body["campus"]), ("propietario.demo.01", "VIVERO"))

    def test_only_new_units_in_repair_change_their_status(self):
        buildings = {"ED-01": {"id": "b1"}}
        api = FakeApi()
        loader.ensure_units(api, self.DATASET, buildings)
        self.assertEqual(len(sent(api, "post")), 2)
        self.assertEqual(sent(api, "put")[0][2], {"status": "UNDER_REPAIR", "version": 1})
        existing = FakeApi({"/units": [{"id": "u1", "buildingId": "b1", "code": "ED-01-101"},
                                       {"id": "u2", "buildingId": "b1", "code": "ED-01-102"}]})
        loader.ensure_units(existing, self.DATASET, buildings)
        self.assertEqual(existing.calls, [])

    def test_a_unit_with_an_active_lease_gets_no_second_one(self):
        units = {"ED-01-101": {"id": "u1"}}
        api = FakeApi({"/leases?status=ACTIVE": [{"id": "l1", "unitId": "u1"}]})
        found = loader.ensure_leases(api, self.DATASET, units, datetime.date(2026, 12, 1))
        self.assertEqual(found["ED-01-101"]["id"], "l1")
        self.assertEqual(api.calls, [])

    def test_a_new_lease_starts_three_months_back_and_is_activated(self):
        units = {"ED-01-101": {"id": "u1"}}
        api = FakeApi()
        loader.ensure_leases(api, self.DATASET, units, datetime.date(2026, 12, 15))
        draft, activation = sent(api, "post")
        self.assertEqual((draft[2]["startDate"], draft[2]["endDate"]), ("2026-09-01", "2027-09-01"))
        self.assertTrue(activation[1].endswith("/activation"))


class BillingTest(unittest.TestCase):
    def test_only_the_unpaid_past_invoices_of_each_profile_are_paid(self):
        dataset = {"leases": [
            {"unitCode": "A", "tenantUserId": "t1", "startMonthsAgo": 2, "paymentProfile": "UP_TO_DATE"},
            {"unitCode": "B", "tenantUserId": "t2", "startMonthsAgo": 2, "paymentProfile": "DELINQUENT"},
        ]}
        invoices = [{"id": f"i{number}", "period": f"2026-{number + 9:02d}", "pendingAmount": 100, "paidAmount": 0}
                    for number in range(3)]
        console = FakeApi({"/invoices?leaseId=la": invoices, "/invoices?leaseId=lb": invoices})
        tenant = FakeApi()
        with mock.patch.object(loader, "portal", return_value=tenant):
            result = loader.bill_leases(None, console, dataset, {"A": {"id": "la"}, "B": {"id": "lb"}},
                                        datetime.date(2026, 12, 1))
        self.assertEqual(result["payments"], 3)
        self.assertEqual([call[2]["invoiceId"] for call in sent(tenant, "post")], ["i0", "i1", "i2"])
        evaluations = [call for call in console.calls if call[1].endswith("overdue-evaluation")]
        self.assertEqual(len(evaluations), 2)


class MaintenanceTest(unittest.TestCase):
    def test_a_closed_request_goes_through_every_step_and_an_open_one_stays_open(self):
        console, technician, tenant = FakeApi(), FakeApi(), FakeApi()
        created = {"id": IDENTIFIER}
        request = {"tenantUserId": "t", "technicianUserId": "x", "targetStatus": "CLOSED"}
        with mock.patch.object(loader, "portal", side_effect=lambda context, name: {"t": tenant, "x": technician}[name]), \
                mock.patch.object(loader, "attach") as attach:
            loader.advance_request(None, console, request, created)
            self.assertEqual([call[1].rsplit("/", 1)[1] for call in console.calls], ["assignment"])
            self.assertEqual([call[1].rsplit("/", 1)[1] for call in technician.calls], ["start", "closure"])
            attach.assert_called_once()
            console.calls.clear()
            loader.advance_request(None, console, dict(request, targetStatus="OPEN"), created)
            self.assertEqual(console.calls, [])
            loader.advance_request(None, console, dict(request, targetStatus="CANCELLED"), created)
            self.assertEqual(sent(tenant, "delete")[0][1], f"/maintenance-requests/{IDENTIFIER}")

    def test_dates_are_moved_back_in_one_transaction(self):
        result = mock.Mock(returncode=0)
        with mock.patch.object(loader.postgres, "query", return_value=result) as query:
            context = mock.Mock()
            context.value.return_value = "clave"
            loader.backdate(context, [(IDENTIFIER, 30)])
        sql = query.call_args[0][3]
        self.assertTrue(sql.startswith("begin;") and sql.endswith("commit;"))
        self.assertIn("make_interval(hours => 30)", sql)
        self.assertEqual(query.call_args[0][1], "techo_owner")

    def test_an_unexpected_identifier_never_reaches_the_database(self):
        with mock.patch.object(loader.postgres, "query") as query:
            with self.assertRaises(CheckFailed):
                loader.backdate(mock.Mock(), [("1'; drop table x; --", 3)])
        query.assert_not_called()

    def test_a_failed_update_is_reported(self):
        result = mock.Mock(returncode=1, stderr=b"error")
        with mock.patch.object(loader.postgres, "query", return_value=result):
            context = mock.Mock()
            context.value.return_value = "clave"
            with self.assertRaisesRegex(CheckFailed, "fechas"):
                loader.backdate(context, [(IDENTIFIER, 3)])


if __name__ == "__main__":
    unittest.main()
