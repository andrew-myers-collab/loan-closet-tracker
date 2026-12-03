import csv
import os
import re
import tempfile
import unittest
from datetime import date

from loancloset import core, sample
from helpers import new_db, ready_item


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = core.connect(":memory:")
        sample.build(cls.db)
        cls.addClassCleanup(cls.db.close)

    def test_status_counts_reconcile_to_item_count(self):
        total = self.db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        self.assertEqual(total, 14)
        counts = core.state_counts(self.db)
        self.assertEqual(sum(sum(c.values()) for c in counts.values()), total)
        lines = core.status_lines(self.db, sample.DEMO_TODAY)
        category_lines = [l for l in lines if re.match(r"^[a-z ]+: \d", l)]
        numbers = sum(int(n) for l in category_lines for n in re.findall(r"(\d+) ", l))
        self.assertEqual(numbers, total)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM loans").fetchone()[0], 20)

    def test_history_text(self):
        lines = core.history_lines(self.db, "W-004")
        self.assertEqual(lines[-1], "Feb 16: lent to B-017, due Apr 17")
        self.assertTrue(lines[0].startswith("Dec 01: added"))
        dates = [l[:6] for l in lines]
        self.assertEqual(dates, sorted(dates, key=lambda s: ("Dec", "Jan", "Feb", "Mar").index(s[:3])
                                       if s[:3] in ("Dec", "Jan", "Feb", "Mar") else 9))

    def test_overdue_list_order_oldest_due_first(self):
        rows = core.overdue_loans(self.db, sample.DEMO_TODAY)
        self.assertEqual([(r["item_id"], r["days_overdue"]) for r in rows],
                         [("W-004", 45), ("W-009", 10)])
        self.assertEqual(core.overdue_summary(self.db, sample.DEMO_TODAY),
                         "Overdue: W-004 with B-017, 45 days. W-009 with B-022, 10 days.")

    def test_export_columns_and_borrower_flag(self):
        with tempfile.TemporaryDirectory() as d:
            core.export(self.db, d)
            with open(os.path.join(d, "loans.csv"), newline="") as f:
                header = next(csv.reader(f))
            self.assertEqual(header, ["loan_id", "item_id", "out_date", "due_date", "back_date"])
            with open(os.path.join(d, "events.csv"), encoding="utf-8") as f:
                text = f.read()
            self.assertNotIn("B-017", text)
            self.assertIn("2026-02-16", text)  # ISO dates in CSV
            core.export(self.db, d, with_borrowers=True)
            with open(os.path.join(d, "loans.csv"), newline="") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0][2], "borrower")
            self.assertEqual(len(rows), 21)
            with open(os.path.join(d, "items.csv"), newline="") as f:
                self.assertEqual(next(csv.reader(f)), ["item_id", "category", "note", "state"])

    def test_no_personal_columns_in_database(self):
        banned = ("name", "phone", "address", "email", "health", "diagnosis", "dob")
        for (table,) in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'"
                                        " AND name NOT LIKE 'sqlite_%'").fetchall():
            cols = [r[1] for r in self.db.execute(f"PRAGMA table_info({table})")]
            if table == "steps":
                self.assertEqual(cols, ["step_id", "item_id", "loan_id", "kind", "name",
                                        "done_date"])  # 'name' here is a step name
                continue
            for c in cols:
                for b in banned:
                    self.assertNotIn(b, c, f"{table}.{c}")
        self.assertEqual([r[1] for r in self.db.execute("PRAGMA table_info(loans)")],
                         ["loan_id", "item_id", "borrower", "out_date", "due_date", "back_date"])
        self.assertEqual([r[1] for r in self.db.execute("PRAGMA table_info(items)")],
                         ["item_id", "category", "note", "state"])


if __name__ == "__main__":
    unittest.main()
