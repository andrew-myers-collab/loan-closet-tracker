import unittest

from loancloset import core
from helpers import T0, new_db, ready_item, state, steps, to_needs_cleaning


class StepTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        self.addCleanup(self.db.close)

    def test_steps_belong_to_the_return(self):
        to_needs_cleaning(self.db)
        core.clean(self.db, T0, "W-001", steps()[:2])
        loan_id = self.db.execute("SELECT MAX(loan_id) FROM loans").fetchone()[0]
        rows = self.db.execute("SELECT DISTINCT loan_id FROM steps WHERE kind='clean'"
                               " AND done_date = ? AND loan_id IS NOT NULL",
                               (T0.isoformat(),)).fetchall()
        self.assertEqual(rows, [(loan_id,)])

    def test_old_cycle_steps_do_not_count(self):
        to_needs_cleaning(self.db)  # the intake steps are already in the table
        new, done, total, st = core.clean(self.db, T0, "W-001", steps()[:1])
        self.assertEqual((new, done, total, st), (1, 1, 4, "needs_cleaning"))
        with self.assertRaises(core.RuleError) as e:
            core.inspect(self.db, T0, "W-001", True)
        self.assertEqual(e.exception.code, "CLO002")

    def test_unknown_step_lists_valid_ones(self):
        to_needs_cleaning(self.db)
        with self.assertRaises(core.RuleError) as e:
            core.clean(self.db, T0, "W-001", ["wipe frame and handles", "paint"])
        self.assertEqual(e.exception.code, "CLO006")
        for s in steps():
            self.assertIn(s, e.exception.message)
        # Nothing was saved: the valid step in the same call was not recorded.
        self.assertEqual(core.progress(self.db, "W-001"), "0 of 4 steps done")

    def test_duplicate_step_is_ignored(self):
        to_needs_cleaning(self.db)
        core.clean(self.db, T0, "W-001", [steps()[0]])
        new, done, _, _ = core.clean(self.db, T0, "W-001", [steps()[0], steps()[0]])
        self.assertEqual((new, done), (0, 1))
        count = self.db.execute("SELECT COUNT(*) FROM steps WHERE kind='clean'"
                                " AND name = ? AND loan_id = (SELECT MAX(loan_id) FROM loans)",
                                (steps()[0],)).fetchone()[0]
        self.assertEqual(count, 1)

    def test_inspect_needs_all_steps(self):
        to_needs_cleaning(self.db)
        core.clean(self.db, T0, "W-001", steps()[:3])
        with self.assertRaises(core.RuleError) as e:
            core.inspect(self.db, T0, "W-001", True)
        self.assertEqual(e.exception.code, "CLO002")
        self.assertIn(steps()[3], e.exception.message)
        self.assertEqual(state(self.db, "W-001"), "needs_cleaning")

    def test_failed_inspect_and_repair(self):
        to_needs_cleaning(self.db)
        core.clean(self.db, T0, "W-001", steps())
        core.inspect(self.db, T0, "W-001", False, "wheel does not turn")
        self.assertEqual(state(self.db, "W-001"), "needs_repair")
        with self.assertRaises(core.RuleError):
            core.clean(self.db, T0, "W-001", steps()[:1])  # no cleaning during repair
        core.repair(self.db, T0, "W-001")
        core.inspect(self.db, T0, "W-001", True)
        self.assertEqual(state(self.db, "W-001"), "ready")
        details = [r[0] for r in self.db.execute(
            "SELECT detail FROM events WHERE item_id='W-001' ORDER BY event_id")]
        self.assertIn("inspection failed: wheel does not turn", details)


if __name__ == "__main__":
    unittest.main()
