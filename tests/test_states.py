import random
import unittest
from datetime import timedelta

from loancloset import core
from helpers import T0, new_db, ready_item, state, steps, to_needs_cleaning


class StateTests(unittest.TestCase):
    def setUp(self):
        self.db = new_db()
        self.addCleanup(self.db.close)

    def test_checkout_ready_to_on_loan(self):
        ready_item(self.db)
        core.checkout(self.db, T0, "W-001", "B-017")
        self.assertEqual(state(self.db, "W-001"), "on_loan")

    def test_return_to_needs_cleaning(self):
        to_needs_cleaning(self.db)
        self.assertEqual(state(self.db, "W-001"), "needs_cleaning")

    def test_clean_complete_to_needs_inspection(self):
        to_needs_cleaning(self.db)
        core.clean(self.db, T0, "W-001", steps())
        self.assertEqual(state(self.db, "W-001"), "needs_inspection")

    def test_inspect_pass_to_ready(self):
        to_needs_cleaning(self.db)
        core.clean(self.db, T0, "W-001", steps())
        core.inspect(self.db, T0, "W-001", True)
        self.assertEqual(state(self.db, "W-001"), "ready")

    def test_inspect_fail_then_repair_back_to_cleaning_complete(self):
        to_needs_cleaning(self.db)
        core.clean(self.db, T0, "W-001", steps())
        core.inspect(self.db, T0, "W-001", False, "leg is bent")
        self.assertEqual(state(self.db, "W-001"), "needs_repair")
        core.repair(self.db, T0, "W-001")
        self.assertEqual(state(self.db, "W-001"), "needs_inspection")

    def test_blocked_checkout_clo001_and_clo007(self):
        to_needs_cleaning(self.db)
        with self.assertRaises(core.RuleError) as e:
            core.checkout(self.db, T0, "W-001", "B-018")
        self.assertEqual(e.exception.code, "CLO001")
        self.assertIn("W-001 is waiting for cleaning", e.exception.message)
        ready_item(self.db, "W-002")
        with self.assertRaises(core.RuleError) as e:
            core.checkout(self.db, T0, "W-002", "bob")
        self.assertEqual(e.exception.code, "CLO007")

    def test_blocked_clo002_clo003_clo004_clo006(self):
        to_needs_cleaning(self.db)
        with self.assertRaises(core.RuleError) as e:
            core.inspect(self.db, T0, "W-001", True)
        self.assertEqual(e.exception.code, "CLO002")
        with self.assertRaises(core.RuleError) as e:
            core.return_item(self.db, T0, "W-001")
        self.assertEqual(e.exception.code, "CLO003")
        with self.assertRaises(core.RuleError) as e:
            core.checkout(self.db, T0, "NOPE", "B-017")
        self.assertEqual((e.exception.code, e.exception.exit_code), ("CLO004", 2))
        with self.assertRaises(core.RuleError) as e:
            core.add(self.db, T0, "X-1", "sofa")
        self.assertEqual(e.exception.code, "CLO004")
        with self.assertRaises(core.RuleError) as e:
            core.clean(self.db, T0, "W-001", ["polish"])
        self.assertEqual(e.exception.code, "CLO006")

    def test_retire_from_every_state_but_on_loan(self):
        # retire from needs_cleaning, needs_inspection, needs_repair, ready
        to_needs_cleaning(self.db, "A-1")
        core.retire(self.db, T0, "A-1", "worn out")
        to_needs_cleaning(self.db, "A-2")
        core.clean(self.db, T0, "A-2", steps())
        core.retire(self.db, T0, "A-2", "worn out")
        to_needs_cleaning(self.db, "A-3")
        core.clean(self.db, T0, "A-3", steps())
        core.inspect(self.db, T0, "A-3", False, "bent")
        core.retire(self.db, T0, "A-3", "worn out")
        ready_item(self.db, "A-4")
        core.retire(self.db, T0, "A-4", "worn out")
        for i in ("A-1", "A-2", "A-3", "A-4"):
            self.assertEqual(state(self.db, i), "retired")
        # CLO005: on loan cannot retire
        ready_item(self.db, "A-5")
        core.checkout(self.db, T0, "A-5", "B-017")
        with self.assertRaises(core.RuleError) as e:
            core.retire(self.db, T0, "A-5", "worn out")
        self.assertEqual(e.exception.code, "CLO005")

    def test_damaged_return_still_needs_cleaning_after_repair(self):
        ready_item(self.db)
        core.checkout(self.db, T0, "W-001", "B-017")
        core.return_item(self.db, T0, "W-001", "damaged")
        self.assertEqual(state(self.db, "W-001"), "needs_repair")
        core.repair(self.db, T0, "W-001")
        self.assertEqual(state(self.db, "W-001"), "needs_cleaning")
        core.clean(self.db, T0, "W-001", steps())
        self.assertEqual(state(self.db, "W-001"), "needs_inspection")

    def test_every_transition_pair_matches_the_table(self):
        # Each pair is allowed only if the table lists it.
        for a in core.STATES:
            for b in core.STATES:
                self.db.execute("DELETE FROM events")
                self.db.execute("DELETE FROM items")
                self.db.execute("INSERT INTO items VALUES ('Z-1','walker','',?)", (a,))
                item = core.get_item(self.db, "Z-1")
                if b in core.ALLOWED[a]:
                    core._move(self.db, T0, item, b, "x")
                    self.assertEqual(state(self.db, "Z-1"), b)
                else:
                    with self.assertRaises(core.RuleError):
                        core._move(self.db, T0, item, b, "x")
                    self.assertEqual(state(self.db, "Z-1"), a)

    def test_ready_only_after_a_passing_inspection(self):
        # Table check: only needs_inspection leads to ready.
        sources = {a for a, to in core.ALLOWED.items() if "ready" in to}
        self.assertEqual(sources, {"needs_inspection"})
        # Random use of every action: each event into ready is a passing inspection.
        rng = random.Random(7)
        for i in ("R-1", "R-2", "R-3"):
            core.add(self.db, T0, i, "walker")
        names = steps()
        day = T0
        for _ in range(600):
            day += timedelta(days=1)
            i = rng.choice(("R-1", "R-2", "R-3"))
            acts = [
                lambda: core.checkout(self.db, day, i, "B-100"),
                lambda: core.return_item(self.db, day, i, rng.choice(["ok", "damaged"])),
                lambda: core.clean(self.db, day, i, rng.sample(names, rng.randint(1, 4))),
                lambda: core.inspect(self.db, day, i, rng.random() < 0.6, "bent"),
                lambda: core.repair(self.db, day, i),
                lambda: core.retire(self.db, day, i, "old") if rng.random() < 0.02 else None,
            ]
            try:
                rng.choice(acts)()
            except core.RuleError:
                pass
        rows = self.db.execute(
            "SELECT from_state, detail FROM events WHERE to_state = 'ready'").fetchall()
        self.assertTrue(rows)
        for frm, detail in rows:
            self.assertEqual((frm, detail), ("needs_inspection", "inspection passed"))
        # The item state always equals the last event.
        for i in ("R-1", "R-2", "R-3"):
            last = self.db.execute("SELECT to_state FROM events WHERE item_id = ?"
                                   " ORDER BY event_id DESC LIMIT 1", (i,)).fetchone()[0]
            self.assertEqual(state(self.db, i), last)


if __name__ == "__main__":
    unittest.main()
