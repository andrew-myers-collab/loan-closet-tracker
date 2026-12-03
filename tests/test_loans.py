import unittest
from datetime import date

from loancloset import config, core
from helpers import new_db, ready_item


class LoanTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        self.addCleanup(self.db.close)
        ready_item(self.db)

    def loan(self):
        return self.db.execute("SELECT out_date, due_date, borrower FROM loans").fetchone()

    def test_due_date_is_out_date_plus_days(self):
        core.checkout(self.db, date(2026, 3, 2), "W-001", "B-017", 10)
        self.assertEqual(self.loan(), ("2026-03-02", "2026-03-12", "B-017"))

    def test_overdue_edges(self):
        core.checkout(self.db, date(2026, 3, 2), "W-001", "B-017", 10)  # due Mar 12
        self.assertEqual(core.overdue_loans(self.db, date(2026, 3, 12)), [])  # due today
        self.assertEqual(core.overdue_loans(self.db, date(2026, 3, 11)), [])
        late = core.overdue_loans(self.db, date(2026, 3, 13))
        self.assertEqual([r["item_id"] for r in late], ["W-001"])

    def test_days_overdue(self):
        core.checkout(self.db, date(2026, 3, 2), "W-001", "B-017", 10)
        late = core.overdue_loans(self.db, date(2026, 4, 1))
        self.assertEqual(late[0]["days_overdue"], 20)

    def test_returned_loan_is_not_overdue(self):
        core.checkout(self.db, date(2026, 3, 2), "W-001", "B-017", 10)
        core.return_item(self.db, date(2026, 5, 1), "W-001")
        self.assertEqual(core.overdue_loans(self.db, date(2026, 6, 1)), [])

    def test_borrower_pattern(self):
        good = ["B-017", "B017", "W-123456", "Z-999"]
        bad = ["b-017", "B-17", "B-1234567", "BB-017", "B-017\n", "Ann", "", "B-01a"]
        for i, code in enumerate(good):
            item = f"G-{i}"
            ready_item(self.db, item)
            core.checkout(self.db, date(2026, 3, 2), item, code)
        for code in bad:
            with self.assertRaises(core.RuleError, msg=code) as e:
                core.checkout(self.db, date(2026, 3, 2), "W-001", code)
            self.assertEqual(e.exception.code, "CLO007")

    def test_default_and_custom_days_and_month_end(self):
        self.assertEqual(config.LOAN_DAYS, 60)
        due = core.checkout(self.db, date(2026, 1, 31), "W-001", "B-017")
        self.assertEqual(due, date(2026, 4, 1))  # Jan 31 + 60 days
        core.return_item(self.db, date(2026, 2, 1), "W-001")
        core.clean(self.db, date(2026, 2, 1), "W-001", core.checklists()["walker"]["clean"])
        core.inspect(self.db, date(2026, 2, 1), "W-001", True)
        due = core.checkout(self.db, date(2026, 2, 28), "W-001", "B-017", 1)
        self.assertEqual(due, date(2026, 3, 1))
        with self.assertRaises(ValueError):
            core.checkout(self.db, date(2026, 3, 1), "W-001", "B-017", 0)


if __name__ == "__main__":
    unittest.main()
