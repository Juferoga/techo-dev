import datetime
import unittest
from unittest import mock

from techo_stack.smoke.journey import mailbox
from techo_stack.smoke.journey.billing import invoice_of
from techo_stack.smoke.journey.delivery import expected_mail
from techo_stack.smoke.journey.leasing import formatted_money, period, previous_month, schedule
from techo_stack.smoke.journey.saga import check_pdf
from techo_stack.smoke.journey.sessions import stored_totp_secret
from techo_stack.smoke.journey.state import Journey, needs
from techo_stack.smoke.outcome import CheckFailed, CheckSkipped

ADDRESS = "inquilino.demo@techo.test"
EXPORT = (
    "otpauth://totp/Techo:smoke.1?algorithm=SHA1&secret=UNOUNOUNO&digits=6\n"
    "otpauth://totp/Techo:admin.demo?algorithm=SHA1&secret=DOSDOSDOS&digits=6\n"
    "Successfully exported 2 TOTP configurations\n"
)


class Context:
    pass


class StateTest(unittest.TestCase):
    def test_a_step_is_skipped_when_an_earlier_one_did_not_finish(self):
        context = Context()
        with self.assertRaisesRegex(CheckSkipped, "lease"):
            needs(context, "lease")
        context.journey.lease = {"id": "1"}
        self.assertIs(needs(context, "lease"), context.journey)

    def test_every_run_has_its_own_mark(self):
        self.assertNotEqual(Journey().tag, Journey().tag)


class TotpTest(unittest.TestCase):
    def test_reuses_only_the_secret_of_that_user(self):
        self.assertEqual(stored_totp_secret(EXPORT, "admin.demo"), "DOSDOSDOS")
        self.assertIsNone(stored_totp_secret(EXPORT, "tecnico.demo"))
        self.assertIsNone(stored_totp_secret("Successfully exported 0 TOTP", "admin.demo"))


class CalendarTest(unittest.TestCase):
    def test_periods_cross_the_year(self):
        self.assertEqual(period(previous_month(datetime.date(2027, 1, 15))), "2026-12")

    def test_money_is_written_as_in_the_mail(self):
        self.assertEqual(formatted_money(1234567), "$1.234.567")


class ScheduleTest(unittest.TestCase):
    def test_the_reminder_invoice_always_falls_within_the_next_five_days(self):
        day = datetime.date(2026, 1, 1)
        for _ in range(730):
            plan = schedule(day)
            with self.subTest(day=day):
                self.assertTrue(0 <= (plan.due - day).days <= 5)
                self.assertTrue(1 <= plan.payment_day <= 28)
                self.assertEqual(plan.reminder_period, period(plan.due))
                self.assertLess(plan.lease_start.replace(day=plan.payment_day), day)
            day += datetime.timedelta(days=1)

    def test_the_older_invoice_is_always_overdue_and_the_period_crosses_the_year(self):
        plan = schedule(datetime.date(2026, 12, 28))
        self.assertEqual((plan.overdue_period, plan.reminder_period), ("2026-12", "2027-01"))
        self.assertEqual(plan.payment_day, 1)
        plan = schedule(datetime.date(2026, 12, 1))
        self.assertEqual((plan.overdue_period, plan.reminder_period, plan.payment_day),
                         ("2026-11", "2026-12", 3))


class ReceiptFileTest(unittest.TestCase):
    NUMBER = "TECHO-2026-000042"
    PAYMENT = "4d61a32b-bce8-459b-ab23-9e1c6b758710"

    def pdf(self, body=None):
        text = body or f"Numero {self.NUMBER}\nPago {self.PAYMENT}\n" + "x" * 400
        return f"%PDF-1.4\n{text}\n%%EOF\n".encode("ascii")

    def test_a_complete_pdf_of_that_payment_passes(self):
        check_pdf(self.pdf(), self.NUMBER, self.PAYMENT)

    def test_anything_else_is_rejected(self):
        broken = (b"<html>no</html>" + b"x" * 500, self.pdf().replace(b"%%EOF", b"corte"),
                  self.pdf("corto"), self.pdf("Numero TECHO-2026-000001 " + self.PAYMENT + "x" * 400))
        for content in broken:
            with self.subTest(content[:20]), self.assertRaises(CheckFailed):
                check_pdf(content, self.NUMBER, self.PAYMENT)


class InvoiceTest(unittest.TestCase):
    def test_exactly_one_invoice_per_lease_and_period(self):
        invoices = [{"leaseId": "a", "period": "2026-12"}, {"leaseId": "b", "period": "2026-12"}]
        self.assertIs(invoice_of(invoices, "a", "2026-12"), invoices[0])
        with self.assertRaises(CheckFailed):
            invoice_of(invoices + invoices, "a", "2026-12")


class ExpectedMailTest(unittest.TestCase):
    def test_every_event_with_a_producer_reaches_each_of_its_recipients(self):
        state = Journey()
        recipients = {}
        for event, address, _, _, _ in expected_mail(state):
            recipients.setdefault(event, set()).add(address.split(".")[0])
        both = {"inquilino", "propietario"}
        self.assertEqual(recipients, {
            "lease.created": both, "invoice.issued": {"inquilino"},
            "invoice.overdue": {"inquilino"}, "payment.registered": both,
            "receipt.ready": {"inquilino"}, "rent.reminder-due": {"inquilino"},
            "maintenance.created": {"propietario"},
            "maintenance.assigned": {"tecnico", "inquilino"}, "maintenance.closed": both,
        })

    def test_the_mail_of_this_run_names_its_receipt_numbers_and_its_rent(self):
        state = Journey(
            rent=1200000,
            payments=[{"payment": {"amount": 1}, "receipt": {"number": "TECHO-2026-000007"}},
                      {"payment": {"amount": 2}, "receipt": {"number": "TECHO-2026-000008"}}],
        )
        entries = expected_mail(state)
        ready = [containing for event, _, _, _, containing in entries if event == "receipt.ready"]
        self.assertEqual(ready, ["TECHO-2026-000007", "TECHO-2026-000008"])
        reminder = [entry for entry in entries if entry[0] == "rent.reminder-due"]
        self.assertEqual([(entry[2], entry[4]) for entry in reminder],
                         [("Recordatorio de pago de tu arriendo", "$1.200.000")])

    def test_overdue_and_payment_mail_use_actual_totals_with_late_fee(self):
        state = Journey(
            rent=1200000,
            overdue_invoice={"totalAmount": 1248000},
            payments=[{"payment": {"amount": 1200000}}, {"payment": {"amount": 1248000}}],
        )
        by_event = {}
        for event, address, _, count, containing in expected_mail(state):
            by_event.setdefault(event, []).append((address.split(".")[0], count, containing))
        self.assertEqual(by_event["invoice.overdue"], [("inquilino", 1, "$1.248.000")])
        self.assertEqual(by_event["payment.registered"], [
            ("inquilino", 1, "$1.200.000"),
            ("propietario", 1, "$1.200.000"),
            ("inquilino", 1, "$1.248.000"),
            ("propietario", 1, "$1.248.000"),
        ])


class MailboxTest(unittest.TestCase):
    def message(self, text, html=None):
        return {"Subject": "Aviso", "Text": text,
                "HTML": mailbox.ACADEMIC_NOTICE if html is None else html}

    def test_the_notice_must_close_the_text_and_appear_in_the_html(self):
        notice = mailbox.ACADEMIC_NOTICE
        mailbox.check_notice(ADDRESS, self.message(f"Hola\n\n{notice}\r\n"))
        for broken in (self.message("Hola"), self.message(f"{notice}\n\nHola"),
                       self.message(notice, html="<p>Hola</p>")):
            with self.subTest(broken), self.assertRaises(CheckFailed):
                mailbox.check_notice(ADDRESS, broken)

    def test_older_mail_does_not_count(self):
        listed = [{"ID": "viejo", "Subject": "Aviso"}, {"ID": "nuevo", "Subject": "Aviso"}]
        state = Journey(mail_seen={ADDRESS: {"viejo"}})
        full = self.message(f"$5\n\n{mailbox.ACADEMIC_NOTICE}")
        with mock.patch.object(mailbox, "search", return_value=listed), \
                mock.patch.object(mailbox, "read", return_value=full):
            self.assertEqual(len(mailbox.expect_mail(None, state, ADDRESS, "Aviso", 1, "$5", 0)), 1)
            with self.assertRaisesRegex(CheckFailed, "1 de 2"):
                mailbox.expect_mail(None, state, ADDRESS, "Aviso", 2, "$5", 0)


if __name__ == "__main__":
    unittest.main()
